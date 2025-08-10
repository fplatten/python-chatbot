# weather_server.py

import json
import sys
import requests
import datetime

def get_weather(city):
    """
    Fetches weather data from the Open-Meteo API for a given city.
    The Open-Meteo API requires latitude and longitude, so we use a geocoding API first.
    """
    geocoding_url = "https://geocoding-api.open-meteo.com/v1/search"
    geocoding_params = {"name": city, "count": 1}

    try:
        geo_response = requests.get(geocoding_url, params=geocoding_params)
        geo_response.raise_for_status()
        geo_data = geo_response.json()

        if not geo_data or "results" not in geo_data or not geo_data["results"]:
            return f"Could not find coordinates for {city}. Please try a different city name."

        latitude = geo_data["results"][0]["latitude"]
        longitude = geo_data["results"][0]["longitude"]

        weather_url = "https://api.open-meteo.com/v1/forecast"
        weather_params = {
            "latitude": latitude,
            "longitude": longitude,
            "current_weather": "true"
        }

        weather_response = requests.get(weather_url, params=weather_params)
        weather_response.raise_for_status()
        weather_data = weather_response.json()
        
        current_weather = weather_data.get("current_weather")
        if not current_weather:
             return f"No current weather data available for {city}."
        
        temp = current_weather["temperature"]
        weathercode = current_weather["weathercode"]
        description = get_weather_description(weathercode)
        
        return f"The current weather in {city} is {description} with a temperature of {temp}°C."

    except requests.exceptions.HTTPError as err:
        return f"An HTTP error occurred: {err}"
    except requests.exceptions.RequestException as err:
        return f"An error occurred while connecting to the weather service: {err}"

def get_weather_description(weathercode):
    """
    Maps Open-Meteo weather codes to human-readable descriptions.
    """
    codes = {
        0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
        45: "Fog", 48: "Depositing rime fog", 51: "Drizzle: Light",
        53: "Drizzle: Moderate", 55: "Drizzle: Dense intensity",
        56: "Freezing Drizzle: Light", 57: "Freezing Drizzle: Dense intensity",
        61: "Rain: Slight", 63: "Rain: Moderate", 65: "Rain: Heavy intensity",
        66: "Freezing Rain: Light", 67: "Freezing Rain: Heavy intensity",
        71: "Snow fall: Slight", 73: "Snow fall: Moderate",
        75: "Snow fall: Heavy intensity", 77: "Snow grains",
        80: "Rain showers: Slight", 81: "Rain showers: Moderate",
        82: "Rain showers: Violent", 85: "Snow showers: Slight",
        86: "Snow showers: Heavy", 95: "Thunderstorm: Slight or moderate",
        96: "Thunderstorm with slight hail", 99: "Thunderstorm with heavy hail"
    }
    return codes.get(weathercode, "Unknown weather condition")

def get_datetime():
    """
    Gets the current date and time.
    """
    now = datetime.datetime.now()
    return f"The current date and time is {now.strftime('%Y-%m-%d %H:%M:%S')}."


def main():
    """
    Main function to run the MCP server.
    It reads messages from stdin and writes responses to stdout.
    """
    try:
        for line in sys.stdin:
            message = json.loads(line)
            method = message.get("method")
            message_id = message.get("id")

            if method == "initialize":
                response = {
                    "jsonrpc": "2.0",
                    "id": message_id,
                    "result": {
                        "capabilities": {"tools": True},
                        "tools": [
                            {
                                "name": "get_weather",
                                "description": "Get the current weather for a specified city or town.",
                                "input_schema": {
                                    "type": "object",
                                    "properties": {"city": {"type": "string"}},
                                    "required": ["city"]
                                }
                            },
                            {
                                "name": "get_datetime",
                                "description": "Get the current date and time.",
                                "input_schema": {
                                    "type": "object",
                                    "properties": {},
                                    "required": []
                                }
                            }
                        ]
                    }
                }
                print(json.dumps(response))
                sys.stdout.flush()

            elif method == "callTool":
                tool_name = message["params"]["name"]
                tool_arguments = message["params"]["arguments"]

                if tool_name == "get_weather":
                    city = tool_arguments.get("city")
                    weather_data = get_weather(city)
                    tool_result = {
                        "jsonrpc": "2.0", "id": message_id, "result": {"contents": [{"kind": "text", "value": weather_data}]}
                    }
                    print(json.dumps(tool_result))
                    sys.stdout.flush()
                elif tool_name == "get_datetime":
                    date_time_data = get_datetime()
                    tool_result = {
                        "jsonrpc": "2.0", "id": message_id, "result": {"contents": [{"kind": "text", "value": date_time_data}]}
                    }
                    print(json.dumps(tool_result))
                    sys.stdout.flush()
    except Exception as e:
        sys.stderr.write(f"An unexpected error occurred: {e}\n")
        sys.stderr.flush()

if __name__ == "__main__":
    main()
