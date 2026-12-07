from copy import deepcopy
import json
import time

import httpx
import pytest

from human_attention.adapters.ai import agent, general


@pytest.fixture(autouse=True)
def database():
    """Activation unit tests need no database."""


DEFINITIONS = [{"type": "function", "function": {"name": "search"}}]
LIMITS = dict(
    max_calls=2,
    max_requests=4,
    history_chars=5000,
    result_chars=500,
    timeout_seconds=30,
)
FINAL = {"role": "assistant", "content": "Final reply"}


def call(id="a", name="search", arguments='{"query":"test"}'):
    return {
        "id": id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def test_history_budget_multiple_calls_and_cleanup():
    saved, executed, requests = [], [], []
    history = agent.History(
        messages=[{"role": "system", "content": "Stable instructions"}],
        checkpoint=lambda s: saved.append(deepcopy(s)),
    )
    calls = [
        call("bad", arguments="{"),
        call("unknown", name="other"),
        call("a"),
        call("b"),
        call("extra"),
    ]

    def model(messages, definitions, timeout):
        requests.append(deepcopy(messages))
        assert messages[0]["content"] == "Stable instructions"
        if len(requests) == 1:
            return {"role": "assistant", "tool_calls": calls}, "tools"
        assert not definitions
        results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        assert len(results) == len(calls)
        assert "Invalid" in results[0]["error"] and "permitted" in results[1]["error"]
        assert results[2]["truncated"] and "failed" in results[3]["error"]
        assert "exhausted" in results[4]["error"]
        return {**FINAL, "reasoning_content": "temporary reasoning"}, "final"

    def tool(name, arguments):
        assert saved[-1]["calls"] == len(executed) + 1
        executed.append(name)
        if len(executed) == 2:
            raise RuntimeError("secret detail")
        return {"text": "x" * 2000}

    assert agent.run(history, model, tool, DEFINITIONS, **LIMITS) == FINAL
    assert history.messages == [] and history.calls == 2 and history.requests == 2
    assert saved[-1]["status"] == "complete" and saved[-1]["reply"] == FINAL
    assert len(requests[1][-1]["content"]) <= LIMITS["result_chars"]
    resumed = agent.History.restore(saved[-2])
    assert (
        agent.run(resumed, lambda *_: (FINAL, "final"), None, DEFINITIONS, **LIMITS)
        == FINAL
    )
    assert resumed.calls == 2


def test_restart_resolves_uncertain_calls_without_replaying():
    history = agent.History(
        messages=[{"role": "assistant", "tool_calls": [call()]}],
        calls=1,
        requests=1,
        expires=time.time() + 20,
    )
    saved = []
    history.checkpoint = lambda s: saved.append(deepcopy(s))

    def model(messages, definitions, timeout):
        assert messages[-1]["tool_call_id"] == "a"
        assert "Interrupted" in messages[-1]["content"]
        return FINAL, "final"

    def tool(*args):
        pytest.fail("Uncertain call replayed")

    assert agent.run(history, model, tool, DEFINITIONS, **LIMITS) == FINAL
    resumed = agent.History.restore(saved[-1])
    assert agent.run(resumed, tool, tool, DEFINITIONS, **LIMITS) == FINAL
    assert resumed.calls == 1 and resumed.requests == 2


@pytest.mark.parametrize(
    "mode",
    [
        "unexpected",
        "malformed_final",
        "invalid_loop",
        "oversized",
        "deadline",
        "cancel",
    ],
)
def test_terminal_failures_clear_history(mode):
    history = agent.History(messages=[{"role": "user", "content": "Question"}])
    limits = dict(LIMITS)
    if mode == "deadline":
        history.expires = time.time() - 1
    if mode == "oversized":
        history.messages[0]["content"] *= 1000
    if mode == "unexpected":
        limits["max_calls"] = 0

    def model(*args):
        if mode == "cancel":
            raise KeyboardInterrupt()
        if mode == "malformed_final":
            return {
                "role": "assistant",
                "content": "Partial",
                "tool_calls": [call()],
            }, "final"
        return {"role": "assistant", "tool_calls": [call(arguments="bad")]}, "tools"

    with pytest.raises((ValueError, TimeoutError, KeyboardInterrupt)):
        agent.run(history, model, lambda *_: None, DEFINITIONS, **limits)
    assert history.status == "failed" and history.messages == []
    assert history.requests <= limits["max_requests"]


def test_independent_activations_and_empty_tools():
    first, second = agent.History(), agent.History()
    first.append({"role": "user", "content": "First"}, 500)
    second.append({"role": "user", "content": "Second"}, 500)

    def model(messages, definitions, timeout):
        assert not definitions
        return {"role": "assistant", "content": messages[0]["content"]}, "final"

    assert agent.run(first, model, None, [], **LIMITS)["content"] == "First"
    assert second.messages[0]["content"] == "Second"
    assert agent.run(second, model, None, [], **LIMITS)["content"] == "Second"
    assert (
        first.messages == second.messages == []
        and first.requests == second.requests == 1
    )


@pytest.mark.parametrize(
    "reason", ["stop", "tool_calls", "length", "content_filter", None, "other"]
)
def test_completion_reason_adapter(reason):
    context = {
        "model": "test",
        "base": "https://example.org",
        "credential": "TEST_UNUSED_KEY",
    }
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={"choices": [{"finish_reason": reason, "message": FINAL}]}
            )
        )
    ) as client:
        if reason in ("stop", "tool_calls"):
            assert (
                general.chat(client, context, [])[1]
                == {"stop": "final", "tool_calls": "tools"}[reason]
            )
        else:
            with pytest.raises(ValueError, match="completion reason"):
                general.chat(client, context, [])
