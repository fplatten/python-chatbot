# Import necessary libraries
import os
import uuid
import openai
import json
from flask import Flask, request, Response, render_template, session
from dotenv import load_dotenv

# Load environment variables from a .env file for secrets
load_dotenv()

# Create a Flask application instance
app = Flask(__name__)

# --- Configuration ---
# Set a secret key for session management. This is REQUIRED for Flask's session object.
# You should generate a complex, random key for production.
app.secret_key = os.getenv("FLASK_SECRET_KEY", "your-secret-key-that-should-be-more-secure")

# Get the OpenAI API key from environment variables.
openai.api_key = os.getenv("OPENAI_API_KEY")

if not openai.api_key:
    raise ValueError("OPENAI_API_KEY environment variable is not set.")

# Initialize the OpenAI client
client = openai.OpenAI()

# In-memory dictionary to store chat history, mapping a session ID to a list of messages.
# NOTE: This is still simple storage for demonstration. For production, use a database.
chat_history = {}
MAX_MESSAGES = 100  # Maximum number of messages to store per conversation

# --- API Endpoint ---
# Define a route to serve the HTML page
@app.route('/')
def serve_frontend():
    """Serves the HTML frontend from a template file and initializes a session."""
    # Check if a chat ID exists in the session. If not, create one.
    # This ensures each client has a unique session managed by the server.
    if 'chat_id' not in session:
        session['chat_id'] = str(uuid.uuid4())
    
    return render_template('index.html')

# Define a route for the API that handles POST requests to '/stream'.
# The endpoint streams the response back to the client.
@app.route('/api/stream', methods=['POST'])
def stream_chat_response():
    """
    Handles a POST request to generate a streaming response from OpenAI's chat model.
    The session ID is now managed by Flask's session object.
    The response is sent as a Server-Sent Event (SSE) stream.
    """
    try:
        data = request.get_json()
        user_prompt = data.get('prompt')
        if not user_prompt:
            return Response(json.dumps({"error": "Missing 'prompt' in request body"}), mimetype='application/json', status=400)

        # Retrieve the session ID from Flask's session object.
        session_id = session['chat_id']

        # Get the chat history for the given session ID.
        # If the session is new, initialize it with a system message.
        if session_id not in chat_history:
            chat_history[session_id] = [{"role": "system", "content": "You are a helpful AI assistant. You remember the user's name and other details from the conversation and use them in your responses."}]

        # Get the specific conversation list for this session
        conversation = chat_history[session_id]
        
        # Append the new user message to the conversation list
        conversation.append({"role": "user", "content": user_prompt})

        # Keep the conversation history within the maximum message limit.
        if len(conversation) > MAX_MESSAGES:
            conversation = [conversation[0]] + conversation[-MAX_MESSAGES + 1:]

        # Create a generator function to stream chunks from OpenAI
        def generate_stream():
            try:
                # The full conversation list is passed to the OpenAI API for each request.
                stream = client.chat.completions.create(
                    model="gpt-4o-mini", # Using a common and efficient model
                    messages=conversation,
                    stream=True
                )

                assistant_full_response = ""
                for chunk in stream:
                    content = chunk.choices[0].delta.content or ""
                    if content:
                        assistant_full_response += content
                        sse_message = f"data: {json.dumps({'text': content})}\n\n"
                        yield sse_message

                # After the stream is complete, update the in-memory chat history
                if assistant_full_response:
                    conversation.append({"role": "assistant", "content": assistant_full_response})
                    chat_history[session_id] = conversation

            except openai.OpenAIError as e:
                error_message = f"Error during streaming: {str(e)}"
                yield f"data: {json.dumps({'error': error_message})}\n\n"
                print(error_message)

        # Return a Flask Response object with the generator and the correct mimetype for SSE
        return Response(generate_stream(), mimetype='text/event-stream')

    except Exception as e:
        error_message = f"An unexpected server error occurred: {str(e)}"
        print(error_message)
        return Response(json.dumps({"error": error_message}), mimetype='application/json', status=500)

# --- Running the Server ---
if __name__ == '__main__':
    app.run(debug=True, port=5000)
