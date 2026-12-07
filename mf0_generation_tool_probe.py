import json
import sys
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from mf0_tool_probe import TOKEN


# Exactly as in the MF0 documentation example for POST /api/v1/generations.
TOOL = {
    "type": "function",
    "function": {
        "name": "add_numbers",
        "description": "Add two numbers",
        "parameters": {
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
    },
}


URL = "https://www.mf0.ai/api/v1/generations"


def request_json(url, key, payload=None):
    headers = {"X-API-Key": key}
    data = None
    if payload is not None:
        headers.update({"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())})
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=data, headers=headers)
    with urlopen(request, timeout=60) as response:
        return response.status, json.load(response)


def run(key, model):
    payload = {
        "model": model,
        "prompt": "Use add_numbers to add 17 and 25",
        "maxTokens": 128,
        "tools": [TOOL],
    }
    try:
        status, body = request_json(URL, key, payload)
        print(f"POST HTTP {status}", flush=True)
        generation = body.get("generation") or {}
        generation_id = generation.get("id")
        if not generation_id:
            raise ValueError("No generation.id in response: " + json.dumps(body, ensure_ascii=False))
        print("Generation ID:", generation_id, flush=True)
        deadline = time.monotonic() + 120
        while str(generation.get("status", "")).lower() not in {
            "succeeded", "success", "completed", "complete", "done", "failed", "expired", "cancelled", "canceled", "rejected"
        }:
            if time.monotonic() >= deadline:
                raise TimeoutError("Generation did not finish within 120 seconds.")
            time.sleep(1)
            status, body = request_json(URL + "/" + quote(generation_id, safe=""), key)
            generation = body.get("generation") or {}
            print(f"GET HTTP {status}, status: {generation.get('status', 'unknown')}", flush=True)
        print("Generation result:", json.dumps(generation, ensure_ascii=False).replace(key, "[redacted]"))
        result = generation.get("result") or {}
        calls = result.get("tool_calls") if isinstance(result, dict) else None
        if calls:
            print("Structured tool calls found. The result above shows their format.")
            return 0
        print("No structured tool_calls found in generation.result.")
        return 1
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace").replace(key, "[redacted]")
        print(f"MF0 returned HTTP {error.code}: {detail[:1500]}", file=sys.stderr)
    except (URLError, TimeoutError, ValueError, TypeError) as error:
        print("Test failed:", str(error).replace(key, "[redacted]"), file=sys.stderr)
    return 1


def main():
    model = input("MF0 model ID [claude-haiku-4-5]: ").strip() or "claude-haiku-4-5"
    key = input("MF0 API key (visible): ").strip()
    if not TOKEN.fullmatch(key):
        print("Enter only the MF0 API key.", file=sys.stderr)
        return 1
    return run(key, model)


if __name__ == "__main__":
    sys.exit(main())
