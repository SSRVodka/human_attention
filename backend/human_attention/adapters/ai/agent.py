"""One activation loop; history owns context and optional recovery checkpoints."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
import json
import time


DEFAULT_LIMITS = {
    "max_requests": 8,
    "history_chars": 120000,
    "result_chars": 16000,
    "timeout_seconds": 300,
}


@dataclass
class History:
    messages: list = field(default_factory=list)
    calls: int = 0
    requests: int = 0
    expires: float = 0
    status: str = "running"
    reply: dict | None = None
    retained: bool = False
    checkpoint: Callable[[dict], None] | None = None

    def __post_init__(self):
        self.messages = deepcopy(self.messages)

    @classmethod
    def restore(cls, state, **kwargs):
        return cls(**state, **kwargs)

    def save(self):
        if self.checkpoint:
            self.checkpoint(
                {
                    "messages": self.messages,
                    "calls": self.calls,
                    "requests": self.requests,
                    "expires": self.expires,
                    "status": self.status,
                    "reply": self.reply,
                }
            )

    def append(self, message, limit):
        if len(json.dumps(self.messages + [message], ensure_ascii=False)) > limit:
            raise ValueError("Activation history limit exceeded")
        self.messages.append(deepcopy(message))

    def finish(self, status, reply=None):
        self.status, self.reply = status, reply
        if not self.retained:
            self.messages.clear()
        self.save()

    def recover(self, limit):
        # A checkpoint may precede execution or follow it before its result was saved.
        # Resolve every unmatched call explicitly; never replay an uncertain operation.
        pending = {}
        for message in self.messages:
            if message["role"] == "tool":
                pending.pop(message["tool_call_id"], None)
            for call in message.get("tool_calls", []):
                pending[call["id"]] = call
        for call_id in pending:
            self.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": '{"error":"Interrupted tool exchange; not replayed"}',
                },
                limit,
            )


def run(
    history,
    request,
    invoke,
    definitions,
    *,
    max_calls,
    max_requests,
    history_chars,
    result_chars,
    timeout_seconds,
    deadline=None,
):
    """Callbacks provide model/tool IO; this loop owns all conversation changes."""
    if history.status == "complete":
        return history.reply
    if history.status != "running":
        raise ValueError("Activation already terminated")
    now = time.time()
    if not history.expires:
        history.expires = min(now + timeout_seconds, deadline or float("inf"))
    allowed = {d["function"]["name"] for d in definitions}

    def check():
        if time.time() >= history.expires:
            raise TimeoutError("Activation deadline exceeded")

    try:
        history.recover(history_chars)
        while True:
            check()
            if history.requests >= max_requests:
                raise ValueError("Activation model-request limit exceeded")
            if len(json.dumps(history.messages, ensure_ascii=False)) > history_chars:
                raise ValueError("Activation history limit exceeded")
            # Reserve the last request for a final reply without tools.
            offered = (
                definitions
                if history.calls < max_calls and history.requests < max_requests - 1
                else []
            )
            history.requests += 1
            history.save()
            message, reason = request(
                history.messages, offered, history.expires - time.time()
            )
            check()
            calls = message.get("tool_calls") or []
            if (
                reason == "final"
                and not calls
                and isinstance(message.get("content"), str)
            ):
                reply = {"role": "assistant", "content": message["content"]}
                if history.retained:
                    history.append(reply, history_chars)
                history.finish("complete", reply)
                return reply
            if reason != "tools" or not calls or not offered:
                raise ValueError(
                    "Invalid activation completion or unexpected tool request"
                )
            ids = [c["id"] for c in calls]
            if any(not isinstance(i, str) or not i for i in ids) or len(
                set(ids)
            ) != len(ids):
                raise ValueError("Invalid tool-call identifiers")
            history.append(message, history_chars)
            for call in calls:
                check()
                function = call["function"]
                name = function["name"]
                try:
                    arguments = json.loads(function["arguments"])
                    if not isinstance(arguments, dict):
                        raise ValueError("Arguments must be an object")
                except (ValueError, TypeError):
                    result = {"error": "Invalid tool arguments"}
                else:
                    if name not in allowed:
                        result = {"error": "Tool is not permitted"}
                    elif history.calls >= max_calls:
                        result = {"error": "Tool-call budget exhausted"}
                    else:
                        history.calls += 1
                        history.save()  # Reserve before external IO, under the storage lease.
                        try:
                            result = invoke(name, arguments)
                        except Exception as exc:
                            result = {
                                "error": type(exc).__name__ + "; tool execution failed"
                            }
                check()
                content = json.dumps(result, ensure_ascii=False)
                if len(content) > result_chars:
                    content = json.dumps(
                        {"truncated": True, "text": content[: result_chars // 2]},
                        ensure_ascii=False,
                    )
                    if len(content) > result_chars:
                        content = '{"error":"Tool result exceeds size limit"}'
                history.append(
                    {"role": "tool", "tool_call_id": call["id"], "content": content},
                    history_chars,
                )
                history.save()
    except BaseException:
        # Process death leaves the most recent checkpoint for recovery; normal
        # failures/cancellation remove temporary history through the same component.
        history.finish("failed")
        raise
