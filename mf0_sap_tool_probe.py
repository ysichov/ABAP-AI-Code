"""MF0 /api/v1/generations tool-call probe with a tool the model cannot answer by itself.

The model is asked for the row count of an SAP table on a named system. It has no way to
know that number, so a correct answer requires a structured tool call to get_table_row_count.
"""
import json
import re
import sys
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


URL = "https://www.mf0.ai/api/v1/generations"
TOKEN = re.compile(r"[A-Za-z0-9._~+/\-]+=*")
FINAL = {"succeeded", "success", "completed", "complete", "done", "failed", "expired", "cancelled", "canceled", "rejected"}

TOOL = {
    "type": "function",
    "function": {
        "name": "get_table_row_count",
        "description": "Return the current number of rows in an SAP database table on a given SAP system.",
        "parameters": {
            "type": "object",
            "properties": {
                "system": {"type": "string", "description": "SAP system ID, e.g. A4H"},
                "client": {"type": "string", "description": "SAP client, e.g. 001"},
                "table": {"type": "string", "description": "Database table name, e.g. MARA"},
            },
            "required": ["system", "table"],
        },
    },
}

PROMPT = "How many rows does table T100 currently have on SAP system A4H, client 001? Use the available tool."


def request_json(url, key, payload=None):
    headers = {"X-API-Key": key}
    data = None
    if payload is not None:
        headers.update({"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())})
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    with urlopen(Request(url, data=data, headers=headers), timeout=60) as response:
        return response.status, json.load(response)


def run(key, model):
    payload = {"model": model, "prompt": PROMPT, "maxTokens": 256, "tools": [TOOL]}
    print("Model:", model, flush=True)
    try:
        status, body = request_json(URL, key, payload)
        print(f"POST HTTP {status}", flush=True)
        generation = body.get("generation") or {}
        generation_id = generation.get("id")
        if not generation_id:
            raise ValueError("No generation.id in response: " + json.dumps(body, ensure_ascii=False))
        print("Generation ID:", generation_id, flush=True)
        deadline = time.monotonic() + 120
        while str(generation.get("status", "")).lower() not in FINAL:
            if time.monotonic() >= deadline:
                raise TimeoutError("Generation did not finish within 120 seconds.")
            time.sleep(1)
            status, body = request_json(URL + "/" + quote(generation_id, safe=""), key)
            generation = body.get("generation") or {}
            print(f"GET HTTP {status}, status: {generation.get('status', 'unknown')}", flush=True)
        print("Generation result:", json.dumps(generation, ensure_ascii=False, indent=2).replace(key, "[redacted]"))
        result = generation.get("result") or {}
        calls = result.get("tool_calls") if isinstance(result, dict) else None
        if not calls:
            print("\nNo structured tool_calls in generation.result.")
            print("Text answer:", (result.get("text") if isinstance(result, dict) else result) or "(empty)")
            return 1
        print("\nStructured tool calls:")
        for call in calls:
            function = call.get("function") or {}
            arguments = function.get("arguments")
            try:
                arguments = json.loads(arguments) if isinstance(arguments, str) else arguments
            except json.JSONDecodeError:
                pass
            print(f"  {function.get('name')} {json.dumps(arguments, ensure_ascii=False)}  (id {call.get('id')})")
        print("finishReason:", result.get("finishReason"))
        return 0
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace").replace(key, "[redacted]")
        print(f"MF0 returned HTTP {error.code}: {detail[:1500]}", file=sys.stderr)
    except (URLError, TimeoutError, ValueError, TypeError) as error:
        print("Test failed:", str(error).replace(key, "[redacted]"), file=sys.stderr)
    return 1


def main():
    model = input("MF0 model ID [claude-sonnet-5-5]: ").strip() or "claude-sonnet-5-5"
    key = input("MF0 API key (visible): ").strip()
    if not TOKEN.fullmatch(key):
        print("Enter only the MF0 API key.", file=sys.stderr)
        return 1
    return run(key, model)


if __name__ == "__main__":
    sys.exit(main())
