import json
import re
import sys
from mf0_schema_probe import API_KEY, URL, read_generation, request_json
import time
from urllib.parse import quote
from urllib.error import HTTPError, URLError


SCHEMA = {
    "type": "object",
    "properties": {
        "language": {"type": "string", "enum": ["uk"]},
        "items": {"type": "array", "minItems": 3, "maxItems": 3, "items": {
            "type": "object", "properties": {
                "id": {"type": "string"}, "translation": {"type": "string"},
                "part_of_speech": {"type": "string", "enum": ["noun", "verb", "adjective"]},
                "alternatives": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
                "quality": {"type": "object", "properties": {
                    "confidence": {"type": "integer", "minimum": 0, "maximum": 100},
                    "needs_context": {"type": "boolean"}},
                    "required": ["confidence", "needs_context"], "additionalProperties": False},
            }, "required": ["id", "translation", "part_of_speech", "alternatives", "quality"],
            "additionalProperties": False}},
    }, "required": ["language", "items"], "additionalProperties": False,
}
ITEMS = [{"id": "A1", "text": "risk"}, {"id": "B2", "text": "approve"},
         {"id": "C3", "text": "available"}]


def validate(data):
    errors = []
    if not isinstance(data, dict) or set(data) != {"language", "items"}:
        return ["Root must contain only language and items."]
    if data["language"] != "uk":
        errors.append("language must be uk")
    items = data["items"]
    if not isinstance(items, list) or len(items) != 3:
        return errors + ["items must contain exactly three entries"]
    ids = []
    for index, item in enumerate(items, 1):
        prefix = f"items[{index}]"
        if not isinstance(item, dict) or set(item) != {"id", "translation", "part_of_speech", "alternatives", "quality"}:
            errors.append(prefix + " has missing or extra fields")
            continue
        ids.append(item["id"])
        if not isinstance(item["translation"], str) or not item["translation"].strip():
            errors.append(prefix + ".translation must be nonempty text")
        if item["part_of_speech"] not in ("noun", "verb", "adjective"):
            errors.append(prefix + ".part_of_speech is invalid")
        if not isinstance(item["alternatives"], list) or len(item["alternatives"]) > 2 or not all(isinstance(x, str) for x in item["alternatives"]):
            errors.append(prefix + ".alternatives must contain at most two strings")
        quality = item["quality"]
        if not isinstance(quality, dict) or set(quality) != {"confidence", "needs_context"}:
            errors.append(prefix + ".quality has missing or extra fields")
        elif type(quality["confidence"]) is not int or not 0 <= quality["confidence"] <= 100 or type(quality["needs_context"]) is not bool:
            errors.append(prefix + ".quality has invalid values")
    if sorted(ids, key=str) != ["A1", "B2", "C3"]:
        errors.append("item IDs must be A1, B2 and C3 exactly once")
    return errors


def run(key, model):
    prompt = ("Translate these English interface labels into Ukrainian. Preserve each id. "
              "Return only valid JSON without Markdown, matching this schema: "
              + json.dumps(SCHEMA) + "\nInput: " + json.dumps(ITEMS))
    try:
        generation = read_generation(request_json(URL, key, {"model": model, "prompt": prompt, "maxTokens": 1200}, timeout=60))
        generation_id = generation.get("id")
        if not generation_id:
            raise ValueError("No generation.id returned")
        print("Generation:", generation_id, flush=True)
        deadline = time.monotonic() + 120
        while generation.get("status", "").lower() not in {"succeeded", "success", "completed", "complete", "done", "failed", "cancelled", "canceled", "expired", "rejected"}:
            if time.monotonic() >= deadline:
                raise TimeoutError("Generation timed out")
            time.sleep(1)
            generation = read_generation(request_json(URL + "/" + quote(generation_id, safe=""), key))
            print("Status:", generation.get("status"), flush=True)
        if generation.get("status", "").lower() not in {"succeeded", "success", "completed", "complete", "done"}:
            raise ValueError("Generation ended: " + str(generation.get("status")))
        result = generation.get("result") or {}
        text = result.get("text") if isinstance(result, dict) else None
        if not isinstance(text, str):
            raise ValueError("Missing generation.result.text")
        print("Response:\n" + text.replace(key, "[redacted]"))
        raw = text.strip()
        fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", raw, flags=re.IGNORECASE | re.DOTALL)
        if fenced:
            print("Response is wrapped in a Markdown code block; checking its JSON contents.")
            raw = fenced.group(1)
        data = json.loads(raw)
        errors = validate(data)
        if errors:
            print("Validation failed:\n" + "\n".join(errors))
            return 1
        print("Validation passed: JSON matches the requested structure and input IDs.")
        return 0
    except HTTPError as error:
        print(f"MF0 HTTP {error.code}: " + error.read().decode("utf-8", errors="replace").replace(key, "[redacted]")[:1500], file=sys.stderr)
    except (URLError, TimeoutError, ValueError, TypeError) as error:
        print("Test failed:", str(error).replace(key, "[redacted]"), file=sys.stderr)
    return 1


def main():
    model = input("MF0 model ID [claude-haiku-4-5]: ").strip() or "claude-haiku-4-5"
    key = input("MF0 API key (visible): ").strip()
    if not API_KEY.fullmatch(key):
        print("Enter only the MF0 API key.", file=sys.stderr)
        return 1
    return run(key, model)


if __name__ == "__main__":
    sys.exit(main())
