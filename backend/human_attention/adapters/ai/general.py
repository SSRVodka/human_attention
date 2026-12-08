import json
import logging
import time
from . import agent
from .context import wire_messages
from .. import tools as tool_adapter
from ...observability import event
from .tasks import credential
from ... import config


def chat(
    h,
    context,
    messages,
    tools=None,
    *,
    task="summarization",
    timeout=90,
    progress=None,
    check_active=None,
    usage=None,
    output_limit=None,
):
    settings = context.get("tasks", {}).get(task, {})
    payload = {"model": context["model"], "messages": wire_messages(messages)}
    output = config.budget(
        settings.get(
            "output_tokens",
            context.get("output_tokens", config.get("AI_OUTPUT_TOKENS")),
        )
    )
    if output_limit is not None:
        output = min(output, output_limit) if output is not None else output_limit
    if output == 0:
        raise ValueError("Output-token budget is zero")
    if output is not None:
        payload["max_tokens"] = output
    if tools:
        payload["tools"] = tools
    elif task != "chat":
        payload["response_format"] = {"type": "json_object"}
    options = settings.get("request_options", {})
    if {
        "model",
        "messages",
        "tools",
        "tool_choice",
        "stream",
        "max_tokens",
        "max_completion_tokens",
    } & options.keys():
        raise ValueError("Request options cannot override routing, tools, or streaming")
    payload.update(options)
    headers = (
        {"Authorization": "Bearer " + credential(context)}
        if credential(context)
        else {}
    )
    url = context["base"].rstrip("/") + "/chat/completions"
    timeout = min(90, max(0.001, timeout))
    if progress is None:
        response = h.post(url, json=payload, headers=headers, timeout=timeout)
        response.raise_for_status()
        data = response.json()
        if usage:
            usage(data.get("usage") or {})
        choice = data["choices"][0]
        message, reason = choice["message"], choice.get("finish_reason")
    else:
        payload["stream"] = True
        message, calls, reason = {"role": "assistant", "content": ""}, {}, None
        last = 0
        progress({"text": "", "tool": None})
        with h.stream(
            "POST", url, json=payload, headers=headers, timeout=timeout
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                    continue
                data = json.loads(line[5:])
                if usage and data.get("usage"):
                    usage(data["usage"])
                for choice in data.get("choices", []):
                    if choice.get("index", 0) != 0:
                        continue
                    delta = choice.get("delta") or {}
                    for field in ("content", "reasoning_content", "reasoning"):
                        if delta.get(field):
                            message[field] = message.get(field, "") + delta[field]
                    for part in delta.get("tool_calls", []):
                        call = calls.setdefault(
                            part["index"],
                            {
                                "id": "",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if part.get("id"):
                            call["id"] = part["id"]
                        for field in ("name", "arguments"):
                            call["function"][field] += part.get("function", {}).get(
                                field, ""
                            )
                    reason = choice.get("finish_reason") or reason
                if time.monotonic() - last >= 0.1:
                    if check_active:
                        check_active()
                    progress(
                        {
                            "text": message["content"],
                            "reasoning": message.get("reasoning_content")
                            or message.get("reasoning", ""),
                            "tool": None,
                        }
                    )
                    last = time.monotonic()
        if calls:
            message["tool_calls"] = [calls[i] for i in sorted(calls)]
        progress(
            {
                "text": message["content"],
                "reasoning": message.get("reasoning_content")
                or message.get("reasoning", ""),
                "tool": None,
            }
        )
    normalized = {"stop": "final", "tool_calls": "tools"}.get(reason)
    if normalized is None:
        event(
            logging.getLogger(__name__),
            "model_completion_rejected",
            reason=str(reason)[:80],
        )
        raise ValueError("Model did not return a valid completion reason")
    return message, normalized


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
    local_tools=None,
    progress=None,
    check_active=None,
    context_manager=None,
):
    settings = context["tasks"][task]
    inherited = (
        context.get("search_calls")
        if task == "discovery"
        else context.get("tool_calls")
    )
    max_calls = config.budget(settings.get("max_tool_calls", inherited))
    limits = {
        key: config.budget(settings.get(key, value))
        for key, value in context.get("agent_limits", agent.DEFAULT_LIMITS).items()
    }
    history = history if history is not None else agent.History()
    start = time.monotonic()

    def check():
        if check_active:
            check_active()
        if history.expires and time.time() >= history.expires:
            raise TimeoutError("Activation deadline exceeded")

    try:
        if not history.expires:
            duration = limits["timeout_seconds"]
            history.expires = min(
                [
                    v
                    for v in (
                        time.time() + duration if duration is not None else None,
                        deadline,
                    )
                    if v is not None
                ],
                default=0,
            )
        if not history.requests and history.status == "running":
            for message in messages:
                history.append(
                    message, None if context_manager else limits["history_chars"]
                )
            if max_calls is not None and max_calls > 0:
                history.append(
                    {
                        "role": "user",
                        "_internal": True,
                        "content": f"This activation allows at most {max_calls} tool calls across all tools. Use them selectively. When tools are unavailable, return the final reply from existing evidence.",
                    },
                    None if context_manager else limits["history_chars"],
                )
        allowed = settings.get("allow_tools", settings.get("tools", []))
        definitions, routes = (
            tool_adapter.catalog(allowed, kinds)
            if max_calls != 0 and history.status == "running"
            else ([], {})
        )
        callbacks = {}
        if max_calls != 0:
            for definition, callback in local_tools or []:
                name = definition["function"]["name"]
                if name in allowed:
                    definitions.append(definition)
                    callbacks[name] = callback

        def invoke(name, arguments):
            value = (
                callbacks[name](arguments)
                if name in callbacks
                else tool_adapter.invoke(routes[name], arguments, h)
            )
            return transform(name, value) if transform else value

        def usage(value):
            history.input_tokens += int(value.get("prompt_tokens", 0))
            history.output_tokens += int(value.get("completion_tokens", 0))

        def request(messages, definitions, timeout):
            kwargs = {}
            if progress is not None:
                kwargs.update(
                    progress=lambda value: progress(
                        {**value, "position": len(history.messages) + 1}
                    ),
                    check_active=check,
                    usage=usage,
                )
            if context_manager:
                estimated = context_manager.count(messages, definitions)
                kwargs["output_limit"] = context_manager.headroom
                event(
                    logging.getLogger(__name__),
                    "context_prepared",
                    session=str(session_id),
                    estimated_tokens=estimated,
                )
            return chat(
                h, context, messages, definitions, task=task, timeout=timeout, **kwargs
            )

        def summarize(messages):
            check()
            maximum = limits["max_requests"]
            if maximum is not None and history.requests + 1 >= maximum:
                raise ValueError(
                    "Model-request budget leaves no room for compaction and a reply"
                )
            history.requests += 1
            history.save()
            response, reason = chat(
                h,
                context,
                messages,
                task="chat",
                usage=usage,
                timeout=history.expires - time.time() if history.expires else 90,
                output_limit=min(
                    context_manager.headroom, context_manager.input_capacity // 8
                ),
            )
            check()
            if (
                reason != "final"
                or response.get("tool_calls")
                or not response.get("content")
            ):
                raise ValueError("Compaction did not produce a final summary")
            event(
                logging.getLogger(__name__),
                "context_compacted",
                session=str(session_id),
                model_requests=history.requests,
            )
            return response["content"]

        prepare = (
            (
                lambda definitions: context_manager.prepare(
                    history, definitions, summarize
                )
            )
            if context_manager
            else None
        )
        return agent.run(
            history,
            request,
            invoke,
            definitions,
            max_calls=max_calls,
            deadline=deadline,
            check_active=check,
            prepare=prepare,
            progress=progress,
            **limits,
        )
    except agent.Interrupted:
        raise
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
            input_tokens=history.input_tokens,
            output_tokens=history.output_tokens,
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
