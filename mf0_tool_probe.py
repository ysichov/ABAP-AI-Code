import json
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


URL = "https://www.mf0.ai/api/v1/chat/completions"
TOKEN = re.compile(r"[A-Za-z0-9._~+/\-]+=*")
TOOL = {
    "type": "function",
    "function": {
        "name": "add_numbers",
        "description": "Add two integers and return their sum.",
        "parameters": {
            "type": "object",
            "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
            "required": ["a", "b"],
            "additionalProperties": False,
        },
    },
}


def request_chat(key, model, messages):
    payload = {"model": model, "messages": messages, "tools": [TOOL], "stream": False}
    request = Request(
        URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=120) as response:
        body = json.load(response)
    return body["choices"][0]["message"]


def run(key, model):
    messages = [
        {"role": "system", "content": "Use the provided add_numbers tool to answer. Do not calculate yourself."},
        {"role": "user", "content": "Use the tool to add 137 and 259. Then tell me the result."},
    ]
    try:
        for step in range(1, 5):
            print(f"Request {step} -> {URL}", flush=True)
            message = request_chat(key, model, messages)
            calls = message.get("tool_calls") or []
            if not calls:
                answer = message.get("content")
                if step == 1 or not isinstance(answer, str) or not answer.strip():
                    raise ValueError("The model did not complete a tool call and final response.")
                print("Final answer:", answer.replace(key, "[redacted]"))
                print("Tool round trip completed.")
                return 0
            messages.append(message)
            for call in calls:
                function = call.get("function") or {}
                if function.get("name") != "add_numbers" or not call.get("id"):
                    raise ValueError("The model requested an unknown tool or omitted its call ID.")
                args = json.loads(function.get("arguments", ""))
                if set(args) != {"a", "b"} or any(type(args[x]) is not int for x in ("a", "b")):
                    raise ValueError("The tool arguments must contain two integers a and b.")
                result = args["a"] + args["b"]
                print(f"Tool: add_numbers({args['a']}, {args['b']}) = {result}", flush=True)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps({"sum": result})})
        raise ValueError("The model did not return a final answer after four requests.")
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace").replace(key, "[redacted]")
        print(f"MF0 returned HTTP {error.code}: {detail[:1500]}", file=sys.stderr)
    except (URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as error:
        print(f"Test failed: {str(error).replace(key, '[redacted]')}", file=sys.stderr)
    return 1


def main():
    model = input("MF0 model ID [claude-haiku-5-5]: ").strip() or "claude-haiku-5-5"
    key = input("MF0 API key (visible): ").strip()
    if not TOKEN.fullmatch(key):
        print("Enter only the MF0 API key.", file=sys.stderr)
        return 1
    return run(key, model)


if __name__ == "__main__":
    sys.exit(main())
