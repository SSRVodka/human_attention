import json
import logging
import time
from . import agent
from .. import tools as tool_adapter
from ...observability import event
from .tasks import credential
from ... import config


def chat(h, context, messages, tools=None, *, task="summarization", timeout=90):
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
        timeout=min(90, max(0.001, timeout)),
    )
    response.raise_for_status()
    choice = response.json()["choices"][0]
    reason = choice.get("finish_reason")
    normalized = {"stop": "final", "tool_calls": "tools"}.get(reason)
    if normalized is None:
        # Log the protocol reason, never the response text.
        event(
            logging.getLogger(__name__),
            "model_completion_rejected",
            reason=str(reason)[:80],
        )
        raise ValueError("Model did not return a valid completion reason")
    return choice["message"], normalized


def activate(
    h,
    context,
    messages,
    *,
    task,
    kinds=(),
    history=None,
    deadline=None,
    transform=None,
    activation_id=None,
    session_id=None,
):
    settings = context["tasks"][task]
    max_calls = max(
        0,
        int(
            settings.get(
                "max_tool_calls",
                context.get("search_calls", 3) if task == "discovery" else 0,
            )
        ),
    )
    limits = context.get("agent_limits", agent.DEFAULT_LIMITS)
    history = history if history is not None else agent.History()
    start = time.monotonic()
    try:
        if not history.expires:
            history.expires = min(
                time.time() + limits["timeout_seconds"], deadline or float("inf")
            )
        if not history.requests and history.status == "running":
            for message in messages:
                history.append(message, limits["history_chars"])
            if max_calls:
                history.append(
                    {
                        "role": "user",
                        "content": f"This activation allows at most {max_calls} tool calls across all tools. Use them selectively. When tools are unavailable, return the final reply from existing evidence.",
                    },
                    limits["history_chars"],
                )
        definitions, routes = (
            tool_adapter.catalog(
                settings.get("allow_tools", settings.get("tools", [])), kinds
            )
            if max_calls and history.status == "running"
            else ([], {})
        )

        def invoke(name, arguments):
            value = tool_adapter.invoke(routes[name], arguments, h)
            return transform(name, value) if transform else value

        return agent.run(
            history,
            lambda messages, definitions, timeout: chat(
                h, context, messages, definitions, task=task, timeout=timeout
            ),
            invoke,
            definitions,
            max_calls=max_calls,
            deadline=deadline,
            **limits,
        )
    except BaseException:
        if history.status == "running":
            history.finish("failed")
        raise
    finally:
        event(
            logging.getLogger(__name__),
            "activation_finished",
            task=task,
            activation=str(activation_id) if activation_id else None,
            session=str(session_id) if session_id else None,
            outcome=history.status,
            calls=history.calls,
            model_requests=history.requests,
            elapsed_ms=round((time.monotonic() - start) * 1000),
        )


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
    response = activate(
        h,
        context,
        [
            {
                "role": "system",
                "content": task["prompt"] + "\n" + task.get("skill", ""),
            },
            {"role": "user", "content": json.dumps(inputs, ensure_ascii=False)},
        ],
        task="summarization",
        kinds=rows[0].get("kinds", ()),
        deadline=min(
            (r["deadline"].timestamp() for r in rows if r.get("deadline")), default=None
        ),
        history=rows[0].get("history"),
        session_id=rows[0].get("agent_session"),
        activation_id=rows[0].get("activation", rows[0].get("lease")),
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
