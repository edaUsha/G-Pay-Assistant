
import os
from types import SimpleNamespace

from groq import Groq

MODEL_NAME = os.getenv(
    "GROQ_MODEL",
    "openai/gpt-oss-120b"
)

def generate_response(messages, tools=None):

    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY environment variable is not set."
        )

    client = Groq(api_key=api_key)

    request = {
        "model": MODEL_NAME,
        "messages": messages,
        "temperature": 0.2
    }

    if tools:
        request["tools"] = tools
        request["tool_choice"] = "auto"
        request["parallel_tool_calls"] = False

    response = client.chat.completions.create(**request)

    message = response.choices[0].message

    # Preserve the response.message interface
    # currently used by agent.py.
    return SimpleNamespace(message=message)

if __name__ == "__main__":

    response = generate_response([
        {
            "role": "user",
            "content": "Hello! What can you help me with?"
        }
    ])

    print(response.message.content)