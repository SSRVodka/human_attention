"""Client view of a conversation turn; provider messages remain unchanged."""

import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


SENSITIVE = re.compile(
    r"secret|password|authorization|cookie|credential|api.?key|access.?token|refresh.?token",
    re.I,
)
URL = re.compile(r'https?://[^\s<>"\\\]\)]+')


def public_url(value):
    try:
        parts = urlsplit(value)
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return ""
    host = parts.netloc.rsplit("@", 1)[-1]
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query)
        if not SENSITIVE.search(k) and k.lower() != "token"
    ]
    return urlunsplit(
        (parts.scheme, host, parts.path, urlencode(query), parts.fragment)
    )


def public_value(value):
    if isinstance(value, dict):
        return {
            k: "[redacted]"
            if SENSITIVE.search(k) or k.lower() == "token"
            else public_value(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [public_value(v) for v in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return URL.sub(lambda m: public_url(m[0]), value)
        if isinstance(parsed, (dict, list)):
            return public_value(parsed)
    return value


def detail(value, limit):
    cleaned = public_value(value)
    text = (
        cleaned
        if isinstance(cleaned, str)
        else json.dumps(cleaned, ensure_ascii=False, indent=2)
    )
    return text[:limit] + ("\n… (preview truncated)" if len(text) > limit else "")


def source_urls(value):
    if isinstance(value, dict):
        for key, entry in value.items():
            if key in {"url", "link"} and isinstance(entry, str):
                url = public_url(entry)
                if url:
                    yield url
            elif isinstance(entry, (dict, list)):
                yield from source_urls(entry)
    elif isinstance(value, list):
        for entry in value:
            yield from source_urls(entry)


def present_turn(position, messages, status=None, progress=None):
    user = messages[0]
    status = status or user.get("_outcome") or "complete"
    progress = progress if progress is not None else user.get("_partial", {})
    activity, calls, content = [], {}, ""
    for index, message in enumerate(messages[1:], position + 1):
        role = message.get("role")
        if role == "assistant":
            reasoning = message.get("reasoning_content") or message.get("reasoning")
            if isinstance(reasoning, str) and reasoning:
                activity.append(
                    {"id": f"thinking-{index}", "kind": "thinking", "text": reasoning}
                )
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                item = {
                    "id": call["id"],
                    "kind": "tool",
                    "name": function.get("name", "Tool"),
                    "arguments": detail(function.get("arguments", ""), 4000),
                    "status": "running"
                    if progress.get("tool_id") == call["id"]
                    else "pending",
                }
                activity.append(item)
                calls[call["id"]] = item
            if message.get("content"):
                if message.get("tool_calls"):
                    activity.append(
                        {
                            "id": f"note-{index}",
                            "kind": "note",
                            "text": message["content"],
                        }
                    )
                else:
                    content = message["content"]
        elif role == "tool" and message.get("tool_call_id") in calls:
            item = calls[message["tool_call_id"]]
            result = public_value(message.get("content", ""))
            error = result.get("error") if isinstance(result, dict) else None
            item.update(
                status="interrupted"
                if error and "Interrupted tool exchange" in str(error)
                else "failed"
                if error
                else "complete",
                result=detail(result, 16000),
            )
            item["sources"] = list(dict.fromkeys(source_urls(result)))[:20]
    for item in calls.values():
        if item["status"] in {"pending", "running"} and status not in {
            "pending",
            "running",
        }:
            item["status"] = "interrupted"
    if status != "complete":
        # Ignore streaming text only when its assistant message is already committed.
        offset = progress.get("position", position + len(messages)) - position
        committed = (
            0 <= offset < len(messages) and messages[offset].get("role") == "assistant"
        )
        if not committed:
            if progress.get("reasoning"):
                activity.append(
                    {
                        "id": f"thinking-{progress.get('position', position + len(messages))}",
                        "kind": "thinking",
                        "text": progress["reasoning"],
                    }
                )
            if progress.get("text"):
                content = progress["text"]
    reply = {
        "role": "assistant",
        "content": content,
        "_activity": activity,
        "_status": status,
    }
    if progress.get("error") and status == "failed":
        reply["_error"] = progress["error"]
    return [
        {
            "position": position,
            "message": {
                "role": "user",
                "content": user.get("content", ""),
                "_refs": user.get("_refs", []),
            },
        },
        {"position": position + 1, "message": reply},
    ]
