"""MF0 /api/v1/generations: full tool round-trip, following the documented flow.

Step 1 asks the model for the row count of T100 and receives a structured tool call.
Step 2 returns a fake tool result (48217 rows) in `messages`, OpenAI format, exactly as the
MF0 documentation describes it: the assistant turn carries `content: null` plus `tool_calls`,
the next turn is `role: "tool"` with the matching `tool_call_id`, and `prompt` is omitted
because it is optional once `messages` is supplied. The round-trip worked when the final
answer contains 48217: the model cannot know that number any other way.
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
ROWS = 48217
QUESTION = "How many rows does table T100 currently have on SAP system A4H, client 001? Use the available tool."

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


class Probe:
    def __init__(self, key, model):
        self.key, self.model = key, model

    def clean(self, text):
        return str(text).replace(self.key, "[redacted]")

    def request(self, url, payload=None):
        headers = {"X-API-Key": self.key}
        data = None
        if payload is not None:
            headers.update({"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())})
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        with urlopen(Request(url, data=data, headers=headers), timeout=60) as response:
            return json.load(response)

    def generate(self, extra):
        """POST a generation, poll it to the end and return the generation object."""
        payload = {"model": self.model, "maxTokens": 512, **extra}
        generation = self.request(URL, payload).get("generation") or {}
        generation_id = generation.get("id")
        if not generation_id:
            raise ValueError("No generation.id in response")
        print("  Generation ID:", generation_id, flush=True)
        deadline = time.monotonic() + 120
        while str(generation.get("status", "")).lower() not in FINAL:
            if time.monotonic() >= deadline:
                raise TimeoutError("Generation did not finish within 120 seconds.")
            time.sleep(1)
            generation = self.request(URL + "/" + quote(generation_id, safe="")).get("generation") or {}
        print("  Status:", generation.get("status"), flush=True)
        return generation


def tool_result_text(arguments):
    return json.dumps({"system": arguments.get("system"), "client": arguments.get("client"),
                       "table": arguments.get("table"), "row_count": ROWS})


def continuation(call, arguments):
    """Request body for step 2 - the documented way to return a tool result."""
    return {
        "messages": [
            {"role": "user", "content": QUESTION},
            {"role": "assistant", "content": None, "tool_calls": [{
                "id": call["id"],
                "type": "function",
                "function": {"name": call["function"]["name"], "arguments": call["function"]["arguments"]},
            }]},
            {"role": "tool", "tool_call_id": call["id"], "content": tool_result_text(arguments)},
        ],
        "tools": [TOOL],
    }


def main():
    print("MF0 tool RESULT probe: step 1 tool call, step 2 return the result in messages")
    model = input("MF0 model ID [claude-sonnet-5-5]: ").strip() or "claude-sonnet-5-5"
    key = input("MF0 API key (visible): ").strip()
    if not TOKEN.fullmatch(key):
        print("Enter only the MF0 API key.", file=sys.stderr)
        return 1
    probe = Probe(key, model)

    print(f"\n== Step 1: tool call ({model})", flush=True)
    try:
        generation = probe.generate({"prompt": QUESTION, "tools": [TOOL]})
    except HTTPError as error:
        print(f"MF0 returned HTTP {error.code}: {probe.clean(error.read().decode('utf-8', 'replace'))[:1500]}", file=sys.stderr)
        return 1
    except (URLError, TimeoutError, ValueError, TypeError) as error:
        print("Step 1 failed:", probe.clean(error), file=sys.stderr)
        return 1
    result = generation.get("result") or {}
    calls = result.get("tool_calls") if isinstance(result, dict) else None
    if not calls:
        print("No tool_calls in step 1, cannot test returning a result:")
        print(probe.clean(json.dumps(generation, ensure_ascii=False, indent=2)))
        return 1
    call = calls[0]
    arguments = json.loads(call["function"]["arguments"] or "{}")
    print("  Tool call:", call["function"]["name"], json.dumps(arguments), f"(id {call['id']})")
    print(f"  Fake tool result to return: {tool_result_text(arguments)}")

    body = continuation(call, arguments)
    print("\n== Step 2: return the tool result (messages, OpenAI format)", flush=True)
    print("  Request messages:", json.dumps(body["messages"], ensure_ascii=False))
    try:
        generation = probe.generate(body)
    except HTTPError as error:
        print(f"  HTTP {error.code}: {probe.clean(error.read().decode('utf-8', 'replace'))[:1500]}", file=sys.stderr)
        return 1
    except (URLError, TimeoutError, ValueError, TypeError) as error:
        print("  Step 2 failed:", probe.clean(error), file=sys.stderr)
        return 1

    result = generation.get("result") or {}
    text = (result.get("text") if isinstance(result, dict) else str(result)) or ""
    again = result.get("tool_calls") if isinstance(result, dict) else None
    print("  finishReason:", result.get("finishReason") if isinstance(result, dict) else None)
    print("  Text:", text.strip() or "(empty)")
    if again:
        print("  New tool_calls:", json.dumps(again, ensure_ascii=False))
    if generation.get("error"):
        print("  Error:", probe.clean(json.dumps(generation["error"], ensure_ascii=False)))

    print("\n== Verdict")
    if re.search(r"48[,.\s ]?217", text):
        print(f"  WORKS: the final answer uses the returned tool result ({ROWS}).")
        return 0
    if again:
        print("  The model called the tool again - it did not see the result.")
    else:
        print(f"  The answer does not contain {ROWS} - the tool result was not used.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
