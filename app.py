# app.py

import os
import uuid
import openai
import json
import requests
import sys
import subprocess
from flask import Flask, request, Response, render_template, session
from dotenv import load_dotenv

# Load environment variables from a .env file for secrets
load_dotenv()

# Create a Flask application instance
app = Flask(__name__)

# --- Configuration ---
app.secret_key = os.getenv("FLASK_SECRET_KEY", "your-secret-key-that-should-be-more-secure")
openai.api_key = os.getenv("OPENAI_API_KEY")

if not openai.api_key:
    raise ValueError("OPENAI_API_KEY environment variable is not set.")

client = openai.OpenAI()

chat_history = {}
MAX_MESSAGES = 100

# Path to the standalone weather server script
WEATHER_SERVER_PATH = "weather_server.py"

# --- Tool Definitions (for the LLM) ---
# We still provide the tool definition to the LLM so it knows to ask for the weather.
tools = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get the current weather for a specified city or town.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "The name of the city or town to get the weather for."
                    }
                },
                "required": ["city"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_datetime",
            "description": "Get the current date and time.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    }
]

# --- Helper Function for Subprocess Communication ---
def call_mcp_tool(tool_name, arguments):
    """
    Runs a tool server as a subprocess and communicates with it using the MCP.
    """
    try:
        # Start the MCP server as a subprocess
        process = subprocess.Popen(
            [sys.executable, WEATHER_SERVER_PATH],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True
        )

        # 1. Send the 'initialize' message
        init_message = {"jsonrpc": "2.0", "id": "1", "method": "initialize", "params": {}}
        process.stdin.write(json.dumps(init_message) + "\n")
        process.stdin.flush()
        
        init_response_line = process.stdout.readline()
        init_response = json.loads(init_response_line)

        # 2. Send the 'callTool' message
        call_tool_message = {
            "jsonrpc": "2.0",
            "id": "2",
            "method": "callTool",
            "params": {"name": tool_name, "arguments": arguments}
        }
        process.stdin.write(json.dumps(call_tool_message) + "\n")
        process.stdin.flush()

        # 3. Read the tool result
        tool_result_line = process.stdout.readline()
        tool_result = json.loads(tool_result_line)

        # Clean up the subprocess
        process.terminate()

        if "result" in tool_result:
            return tool_result["result"]["contents"][0]["value"]
        elif "error" in tool_result:
            return tool_result["error"]["message"]
        else:
            return "Unknown error from the weather server."

    except Exception as e:
        return f"An error occurred while communicating with the weather server: {e}"

# --- API Endpoint ---
@app.route('/')
def serve_frontend():
    if 'chat_id' not in session:
        session['chat_id'] = str(uuid.uuid4())
    return render_template('index.html')

@app.route('/api/stream', methods=['POST'])
def stream_chat_response():
    try:
        data = request.get_json()
        user_prompt = data.get('prompt')
        if not user_prompt:
            return Response(json.dumps({"error": "Missing 'prompt' in request body"}), mimetype='application/json', status=400)

        session_id = session['chat_id']
        if session_id not in chat_history:
            chat_history[session_id] = [{"role": "system", "content": "You are a helpful AI assistant. You have access to a tool to get the current weather and date/time. You should use these tools whenever a user asks about them."}]

        conversation = chat_history[session_id]
        conversation.append({"role": "user", "content": user_prompt})

        if len(conversation) > MAX_MESSAGES:
            conversation = [conversation[0]] + conversation[-MAX_MESSAGES + 1:]

        def generate_stream():
            try:
                stream = client.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=conversation,
                    tools=tools,
                    stream=True
                )

                full_message = ""
                tool_call_message = {}
                current_tool_call_id = None # Keep track of the current tool call ID

                for chunk in stream:
                    delta = chunk.choices[0].delta
                    if delta.tool_calls:
                        for tool_call in delta.tool_calls:
                            # A tool call is split into multiple chunks; use the ID from the first chunk.
                            if tool_call.id:
                                current_tool_call_id = tool_call.id
                                tool_call_message[current_tool_call_id] = {
                                    "id": current_tool_call_id,
                                    "name": tool_call.function.name,
                                    "arguments": ""
                                }
                            if tool_call.function.arguments and current_tool_call_id:
                                tool_call_message[current_tool_call_id]["arguments"] += tool_call.function.arguments
                        continue
                    
                    content = delta.content or ""
                    if content:
                        full_message += content
                        sse_message = f"data: {json.dumps({'text': content})}\n\n"
                        yield sse_message

                if tool_call_message:
                    tool_result_content = "No result from tool."
                    tool_name_to_call = ""
                    for tc_id, tc in tool_call_message.items():
                        tool_name = tc["name"]
                        tool_name_to_call = tool_name
                        if tool_name == "get_weather":
                            try:
                                function_args = json.loads(tc["arguments"])
                                tool_result_content = call_mcp_tool(tool_name, function_args)
                            except json.JSONDecodeError:
                                tool_result_content = "Invalid arguments for tool call."
                        elif tool_name == "get_datetime":
                            tool_result_content = call_mcp_tool(tool_name, {})
                            
                    conversation.append({"role": "assistant", "tool_calls": [
                        {"id": tc_id, "type": "function", "function": {"name": tc["name"], "arguments": tc["arguments"]}} 
                        for tc_id, tc in tool_call_message.items()
                    ]})
                    conversation.append({
                        "tool_call_id": next(iter(tool_call_message)),
                        "role": "tool",
                        "name": tool_name_to_call,
                        "content": tool_result_content
                    })

                    stream_after_tool_call = client.chat.completions.create(
                        model="gpt-4o-mini",
                        messages=conversation,
                        stream=True
                    )
                    
                    assistant_full_response = ""
                    for chunk in stream_after_tool_call:
                        content = chunk.choices[0].delta.content or ""
                        if content:
                            assistant_full_response += content
                            sse_message = f"data: {json.dumps({'text': content})}\n\n"
                            yield sse_message
                            
                    if assistant_full_response:
                        conversation.append({"role": "assistant", "content": assistant_full_response})
                        chat_history[session_id] = conversation

                elif full_message:
                    conversation.append({"role": "assistant", "content": full_message})
                    chat_history[session_id] = conversation
            
            except openai.OpenAIError as e:
                error_message = f"Error during streaming: {str(e)}"
                yield f"data: {json.dumps({'error': error_message})}\n\n"
                print(error_message)

        return Response(generate_stream(), mimetype='text/event-stream')

    except Exception as e:
        error_message = f"An unexpected server error occurred: {str(e)}"
        print(error_message)
        return Response(json.dumps({"error": error_message}), mimetype='application/json', status=500)

if __name__ == '__main__':
    app.run(debug=True, port=5000)
