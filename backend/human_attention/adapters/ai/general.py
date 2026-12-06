import json
from .tasks import credential
from ... import config


def chat(h, context, messages, tools=None, *, task="summarization"):
    payload = {
        "model": context["model"],
        "messages": messages,
        "max_tokens": max(100, int(config.get("AI_OUTPUT_TOKENS", "3000"))),
    }
    if tools:
        payload["tools"] = tools
    else:
        payload["response_format"] = {"type": "json_object"}
    options = context.get("tasks", {}).get(task, {}).get("request_options", {})
    if {"model", "messages", "tools", "tool_choice", "stream"} & options.keys():
        raise ValueError("Request options cannot override routing, tools, or streaming")
    payload.update(options)
    headers = (
        {"Authorization": "Bearer " + credential(context)}
        if credential(context)
        else {}
    )
    response = h.post(
        context["base"].rstrip("/") + "/chat/completions",
        json=payload,
        headers=headers,
        timeout=90,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]


def validate(raw):
    sentences = raw["summary"]
    if not isinstance(sentences, list) or len(sentences) > 5:
        raise ValueError("Summary must contain at most five sentences")
    if any(not isinstance(v, str) or not v.strip() or len(v) > 1000 for v in sentences):
        raise ValueError("Invalid summary sentence")
    return {"summary": sentences}


def analyze(h, rows):
    context = rows[0]["context"]
    task = context["tasks"]["summarization"]
    inputs = [
        {
            "id": row["item"],
            "title": row["input"]["title"],
            "text": row["input"].get("text", "")[: context["input_chars"]],
            "interests": row["input"]["interests"],
        }
        for row in rows
    ]
    response = chat(
        h,
        context,
        [
            {
                "role": "system",
                "content": task["prompt"] + "\n" + task.get("skill", ""),
            },
            {"role": "user", "content": json.dumps(inputs, ensure_ascii=False)},
        ],
    )
    data = json.loads(response["content"])
    expected = {row["item"] for row in rows}
    results = {}
    duplicates = set()
    for raw in data.get("results", []):
        try:
            key = raw["id"]
            if key not in expected:
                continue
            if key in results:
                duplicates.add(key)
            results[key] = validate(raw)
        except (KeyError, TypeError, ValueError):
            continue
    return {key: value for key, value in results.items() if key not in duplicates}
