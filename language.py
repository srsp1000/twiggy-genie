"""Interpret free-form follow-ups. This boundary grants no purchase authority."""

import asyncio
import json
import os

import httpx

CATEGORIES = {
    "Desserts": "dessert",
    "Street Food": "street food",
    "South Indian": "south indian",
    "North Indian": "north indian",
    "Chinese": "chinese",
    "Healthy": "healthy",
    "Seafood": "seafood",
    "spicy": "spicy",
    "mild": "mild",
    "cheap": "cheap",
    "fast": "fast",
    "more": "more options",
    "history": "order history",
    "track": "track my order",
    "clarify": "",
}
TOOL = {
    "type": "function",
    "function": {
        "name": "find",
        "description": "Choose a menu category or service",
        "parameters": {
            "type": "object",
            "properties": {"category": {"type": "string", "enum": list(CATEGORIES)}},
            "required": ["category"],
        },
    },
}
slots = asyncio.Semaphore(2)


def endpoint():
    if os.getenv("OPENAI_API_KEY"):
        return os.getenv("GENIE_BASE_URL", "https://api.openai.com/v1").rstrip(
            "/"
        ), os.getenv("GENIE_MODEL", "gpt-4o-mini")
    if os.getenv("GENIE_LOCAL") == "1":
        return "http://127.0.0.1:3182/v1", "Qwen2.5-0.5B-Instruct"
    return None, None


async def route(text, state):
    url, model = endpoint()
    if not url or slots.locked():
        return ""
    headers = {}
    if key := os.getenv("OPENAI_API_KEY"):
        headers["Authorization"] = "Bearer " + key
    messages = [
        {
            "role": "system",
            "content": "You are a food ordering assistant. Classify the user request. Choose the best menu or service.",
        }
    ]
    for question, answer in state.get("conversation", [])[-2:]:
        messages.extend(
            [
                {"role": "user", "content": question[:140]},
                {"role": "assistant", "content": answer[:160]},
            ]
        )
    messages.append({"role": "user", "content": text[:400]})
    try:
        async with (
            slots,
            asyncio.timeout(10),
            httpx.AsyncClient(trust_env=False, timeout=9) as client,
        ):
            response = await client.post(
                url + "/chat/completions",
                headers=headers,
                json={
                    "model": model,
                    "temperature": 0,
                    "max_tokens": 48,
                    "messages": messages,
                    "tools": [TOOL],
                    "tool_choice": "required",
                },
            )
            data = response.raise_for_status().json()
            state["inference"] = {
                "model": model,
                "local": not headers,
                "tokens": data.get("usage", {}).get("total_tokens"),
            }
            calls = data["choices"][0]["message"]["tool_calls"]
            if len(calls) != 1 or calls[0]["function"]["name"] != "find":
                return ""
            params = json.loads(calls[0]["function"]["arguments"])
            if set(params) != {"category"}:
                return ""
            return CATEGORIES[params["category"]]
    except (
        TimeoutError,
        httpx.HTTPError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
    ):
        return ""
