import json
import os

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

BASE_URL = "https://proxy.ai-delivery.ru/v1/chat/completions"
TOKEN = str(os.getenv("QWEN_TOKEN"))

class Candidate(BaseModel):
    original: str
    offer: str

class Candidates(BaseModel):
    candidates: list[Candidate]

async def qwen_numbers(client: httpx.AsyncClient, message: str, prompt: str) -> Candidates:

    headers = {
        "CONTENT-TYPE": "application/json",
        "AUTHORIZATION": f"Bearer {TOKEN}",
        "ACCEPT": "application/json",
    }

    body = {
        "model": "local",
        "messages": [
            {
                "role": "system",
                "content": prompt
            },
            {
                "role": "user",
                "content": message
            },
        ],
        "reasoning_effort": "high",
        "temperature": 0,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "phone_candidates",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "candidates": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "original": {"type": "string"},
                                    "offer": {"type": "string"},
                                },
                                "required": ["original", "offer"],
                                "additionalProperties": False,
                            },
                        },
                    },
                    "required": ["candidates"],
                    "additionalProperties": False,
                },
            },
        }
    }

    response = await client.post(BASE_URL, headers=headers, json=body)

    response.raise_for_status()

    result = response.json()["choices"][0]["message"]["content"]

    return json.loads(result)

    