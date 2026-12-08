"""Conversation ownership, references, streaming, and bounded context."""

from copy import deepcopy
from uuid import uuid4
import json
from threading import Event

import httpx
import pytest
from tokenizers import Tokenizer, models

from human_attention import config
from human_attention.adapters.ai import agent, general, tasks
from human_attention.adapters.ai.context import Context, tokenizer, wire_messages
from human_attention.application import chat, collection
from human_attention.persistence import chat as store, agent_sessions, database as db
from test_processing import setup, drain


@pytest.fixture
def configured(monkeypatch, tmp_path):
    settings = tmp_path / "server.toml"
    settings.write_text("")
    monkeypatch.setenv("HUMAN_ATTENTION_CONFIG", str(settings))
    tokenfile = tmp_path / "tokenizer.json"
    Tokenizer(models.WordLevel({"[UNK]": 0}, unk_token="[UNK]")).save(str(tokenfile))
    context = {
        **tasks.context(),
        "mode": "general",
        "model": "test",
        "base": "https://model.test/v1",
        "credential": "TEST_KEY",
        "tool_calls": None,
    }
    context["tasks"]["chat"].update(
        context_tokens=8192, output_headroom=1024, tokenizer=str(tokenfile)
    )
    monkeypatch.setattr(chat, "configuration", lambda: deepcopy(context))
    return context


def test_chat_lifecycle_references_and_idempotency(configured, monkeypatch):
    client, source = setup(monkeypatch)
    collection.authorize("items", "manual", collection.today())
    drain()
    with db.connect() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM items ORDER BY id")]
    id = str(chat.create()["id"])
    second = str(chat.create()["id"])
    request = str(uuid4())
    payload = {"request_id": request, "text": "Read this card", "references": [ids[0]]}
    assert client.post(f"/chat/sessions/{id}/messages", json=payload).status_code == 200
    assert client.post(f"/chat/sessions/{id}/messages", json=payload).status_code == 200
    assert (
        client.post(
            f"/chat/sessions/{id}/messages",
            json={**payload, "request_id": str(uuid4())},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/chat/sessions/{second}/messages",
            json={**payload, "request_id": str(uuid4()), "references": []},
        ).status_code
        == 200
    )
    assert len(store.messages(id)["messages"]) == 2
    assert store.read_card({"id": id}, {"id": ids[1]})["error"]
    excerpt = store.read_card(
        {"id": id}, {"id": ids[0], "fields": ["text"], "length": 5}
    )
    assert excerpt["text"] == "Origi" and excerpt["next_offset"] == 5
    assert "title" not in excerpt
    assert client.get(f"/items/{ids[0]}/card").json()["id"] == ids[0]
    requests = []

    def model(h, context, messages, definitions=None, **kwargs):
        requests.append(deepcopy(messages))
        kwargs["check_active"]()
        if len(requests) == 1:
            assert "_refs" not in wire_messages(messages)[-1]
            assert "Original abstract" not in json.dumps(messages)
            assert definitions[0]["function"]["name"] == "read_card"
            return {
                "role": "assistant",
                "reasoning_content": "Read the attached source first.",
                "tool_calls": [
                    {
                        "id": "read",
                        "type": "function",
                        "function": {
                            "name": "read_card",
                            "arguments": json.dumps(
                                {"id": ids[0], "fields": ["text", "metadata"]}
                            ),
                        },
                    }
                ],
            }, "tools"
        kwargs["progress"]({"text": "Answer", "tool": None})
        return {
            "role": "assistant",
            "content": "Answer",
            "reasoning_content": "The source supports this answer.",
        }, "final"

    monkeypatch.setattr(general, "chat", model)
    assert chat.run_once(None)
    assert store.state(id)["status"] == "complete"
    assert "Original abstract" in requests[-1][-1]["content"]
    assert len(store.messages(id)["messages"]) == 2
    reply = store.messages(id)["messages"][-1]["message"]
    assert [a["kind"] for a in reply["_activity"]] == ["thinking", "tool", "thinking"]
    assert reply["_activity"][1]["status"] == "complete"
    assert requests[-1][-2]["reasoning_content"] == "Read the attached source first."
    assert store.state(id)["current"][-1]["message"] == reply
    assert store.state(second)["status"] == "pending"
    store.stop(second)
    assert store.state(second)["status"] == "stopped"
    assert store.state(id)["status"] == "complete"
    assert agent_sessions.cleanup() == 0
    assert client.post(f"/chat/sessions/{id}/messages", json=payload).status_code == 200
    assert store.state(id)["status"] == "complete"
    assert (
        client.patch(f"/chat/sessions/{id}", json={"title": "Research"}).status_code
        == 200
    )
    assert store.state(id)["title"] == "Research"
    assert client.delete(f"/chat/sessions/{id}").status_code == 200
    assert client.get(f"/chat/sessions/{id}").status_code == 404


def test_stop_and_worker_restart(configured, monkeypatch):
    id = chat.create()["id"]
    chat.submit(id, uuid4(), "Question", [])
    shutdown = Event()
    shutdown.set()
    chat.run_once(None, shutdown)
    assert store.state(id)["status"] == "pending"
    with db.connect() as c:
        c.execute(
            "UPDATE agent_sessions SET lease_until=now()-interval '1 second' WHERE id=%s",
            (id,),
        )

    def stopped(*args, **kwargs):
        kwargs["progress"](
            {"text": "Partial reply", "reasoning": "Partial thought", "tool": None}
        )
        store.stop(id)
        return {"role": "assistant", "content": "Late reply"}, "final"

    monkeypatch.setattr(general, "chat", stopped)
    chat.run_once(None)
    assert store.state(id)["status"] == "stopped"
    assert store.state(id)["progress"]["text"] == "Partial reply"
    assert len(store.messages(id)["messages"]) == 2
    chat.submit(id, uuid4(), "Continue", [])
    monkeypatch.setattr(
        general,
        "chat",
        lambda *a, **kw: ({"role": "assistant", "content": "Resumed"}, "final"),
    )
    chat.run_once(None)
    assert store.state(id)["status"] == "complete"
    assert len(store.messages(id)["messages"]) == 4
    previous = store.messages(id)["messages"][1]["message"]
    assert previous["content"] == "Partial reply" and previous["_status"] == "stopped"
    assert previous["_activity"][0]["text"] == "Partial thought"


def test_pagination_same_timestamp(configured):
    for _ in range(53):
        store.create(configured)
    with db.connect() as c:
        c.execute("UPDATE agent_sessions SET changed=now()")
    first = store.listing()
    second = store.listing(first["cursor"])
    assert len(first["sessions"]) == 50 and len(second["sessions"]) == 3
    assert len({r["id"] for r in first["sessions"] + second["sessions"]}) == 53


def test_stream_assembly_usage_and_truncation(configured):
    frames = [
        {"choices": [{"delta": {"reasoning_content": "Check evidence."}}]},
        {"choices": [{"delta": {"content": "Hello "}}]},
        {"choices": [{"delta": {"content": "世界"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 3}},
    ]

    def handler(request):
        payload = json.loads(request.content)
        assert payload["stream"] is True and "response_format" not in payload
        assert payload["max_tokens"] == 100
        return httpx.Response(
            200,
            text="".join("data: " + json.dumps(f) + "\n\n" for f in frames)
            + "data: [DONE]\n\n",
        )

    updates = []
    usage = []
    with httpx.Client(transport=httpx.MockTransport(handler)) as h:
        msg, reason = general.chat(
            h,
            configured,
            [],
            task="chat",
            progress=updates.append,
            usage=usage.append,
            output_limit=100,
        )
        assert msg["content"] == "Hello 世界" and reason == "final"
        assert updates[-1]["text"] == "Hello 世界" and usage[0]["prompt_tokens"] == 20
        assert updates[-1]["reasoning"] == msg["reasoning_content"] == "Check evidence."
        frames[2]["choices"][0]["finish_reason"] = "length"
        with pytest.raises(ValueError, match="completion reason"):
            general.chat(
                h,
                configured,
                [],
                task="chat",
                progress=updates.append,
                output_limit=100,
            )


def test_context_compaction_preserves_transcript_and_pairs(configured):
    manager = Context(configured["tasks"]["chat"], "test")
    # Deterministic size independent of a downloaded vocabulary.
    manager.count = lambda messages, definitions=(): len(json.dumps(messages)) // 4
    manager.window = 4400
    manager.headroom = 400
    manager.input_capacity = 4000
    messages = [{"role": "system", "content": "Stable instruction"}]
    for i in range(5):
        messages.extend(
            [
                {
                    "role": "user",
                    "content": "source " + str(i) + "x" * 1400,
                    "_request_id": str(i),
                    "_refs": [{"id": "card1"}],
                },
                {"role": "assistant", "content": "reply " + str(i) + "y" * 1400},
            ]
        )
    messages.append({"role": "user", "content": "Current", "_request_id": "now"})
    h = agent.History(messages=messages, retained=True)
    original = deepcopy(h.messages)
    checkpoints = []
    h.checkpoint = lambda value: checkpoints.append(deepcopy(value))
    view = manager.prepare(h, [], lambda prompt: "Decisions and referenced card1.")
    assert h.messages == original and h.covered > 1 and len(view) < len(h.messages)
    assert checkpoints[-1]["covered"] == h.covered
    assert (
        view[0]["content"] == "Stable instruction" and view[-1]["content"] == "Current"
    )
    restored = agent.History.restore(checkpoints[-1], retained=True)
    assert manager.view(restored) == view
    with pytest.raises(ValueError, match="Current request"):
        manager.prepare(
            agent.History(
                messages=[
                    messages[0],
                    {"role": "user", "content": "x" * 20000, "_request_id": "big"},
                ]
            ),
            [],
            lambda _: pytest.fail("Recursive compaction"),
        )


def test_compaction_failure_and_tokenizer_config(configured, monkeypatch):
    manager = Context(configured["tasks"]["chat"], "test")
    assert (
        manager.count(
            [{"role": "user", "content": "English 中文 😀"}], [chat.READ_CARD]
        )
        > 0
    )
    assert (
        tokenizer(configured["tasks"]["chat"]["tokenizer"], "test", None)
        is manager.encoder
    )
    with pytest.raises(ValueError, match="tokenizer"):
        tokenizer("auto", "unknown-model-alias")
    with pytest.raises(ValueError, match="context_tokens"):
        Context({}, "test")
    manager.count = lambda messages, definitions=(): len(json.dumps(messages))
    manager.input_capacity = 3000
    h = agent.History(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "x" * 2400, "_request_id": "one"},
            {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "now", "_request_id": "two"},
        ],
        retained=True,
    )
    original = deepcopy(h.messages)
    with pytest.raises(ValueError, match="reduce"):
        manager.prepare(h, [], lambda _: "y" * 2500)
    assert h.covered == 0 and not h.summary and h.messages == original


@pytest.mark.parametrize("cap", [None, 0, 2])
def test_optional_budgets(configured, cap):
    h = agent.History(retained=True)
    seen = []
    definition = {"type": "function", "function": {"name": "read"}}

    def model(messages, tools, timeout):
        seen.append(tools)
        if tools and len(seen) < 4:
            return {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": str(len(seen)),
                        "type": "function",
                        "function": {"name": "read", "arguments": "{}"},
                    }
                ],
            }, "tools"
        return {"role": "assistant", "content": "Done"}, "final"

    agent.run(
        h,
        model,
        lambda *_: {"text": "large" * 100},
        [definition],
        max_calls=cap,
        **agent.DEFAULT_LIMITS,
    )
    assert h.calls == (3 if cap is None else cap)
    assert h.expires == 0 and h.status == "complete"
    with pytest.raises(ValueError):
        config.budget(-1)
    assert config.budget(None) is None and config.budget(0) == 0


def test_task_budget_override_and_empty_tools(configured, monkeypatch):
    for task in ("chat", "summarization", "discovery"):
        context = deepcopy(configured)
        context["agent_limits"]["max_requests"] = 0
        context["tasks"][task].update(max_requests=1, max_tool_calls=0)
        monkeypatch.setattr(
            general,
            "chat",
            lambda h, c, m, tools, **kw: (
                {"role": "assistant", "content": str(len(tools))},
                "final",
            ),
        )
        assert general.activate(None, context, [], task=task)["content"] == "0"
        context["tasks"][task]["max_requests"] = 0
        with pytest.raises(ValueError, match="model-request"):
            general.activate(None, context, [], task=task)


def test_whole_turn_pagination_and_public_activity(configured):
    from psycopg.types.json import Jsonb
    from human_attention.domain.conversation import present_turn

    id = chat.create()["id"]
    history = []
    for i in range(23):
        history.extend(
            [
                {
                    "role": "user",
                    "content": f"Question {i}",
                    "_request_id": str(uuid4()),
                },
                {
                    "role": "assistant",
                    "reasoning_content": "Find the source.",
                    "tool_calls": [
                        {
                            "id": f"tool-{i}",
                            "function": {
                                "name": "deepseek_search",
                                "arguments": '{"query":"test","api_key":"private"}',
                            },
                        }
                    ],
                },
                {
                    "role": "tool",
                    "tool_call_id": f"tool-{i}",
                    "content": json.dumps(
                        {
                            "url": "https://example.org/?token=secret&q=test",
                            "text": "x" * 20000 + " https://not-a-citation.test",
                            "authorization": "private",
                        }
                    ),
                },
                {
                    "role": "assistant",
                    "content": f"Answer {i}",
                    "reasoning_content": "The result is relevant.",
                },
            ]
        )
    with db.connect() as c:
        c.execute(
            "UPDATE agent_sessions SET history=%s WHERE id=%s",
            (
                Jsonb(
                    {
                        "messages": history,
                        "status": "complete",
                        "covered": 40,
                        "summary": "Earlier context",
                    }
                ),
                id,
            ),
        )
    first = store.messages(id)
    second = store.messages(id, first["cursor"])
    assert len(first["messages"]) == 40 and len(second["messages"]) == 6
    combined = second["messages"] + first["messages"]
    assert len({row["position"] for row in combined}) == 46
    for row in combined[1::2]:
        tool = row["message"]["_activity"][1]
        assert "private" not in json.dumps(tool) and "secret" not in json.dumps(tool)
        assert "preview truncated" in tool["result"] and tool["status"] == "complete"
        assert tool["sources"] == ["https://example.org/?q=test"]
    turn = history[:2]
    active = present_turn(1, turn, "running", {"tool_id": "tool-0"})[-1]["message"]
    assert active["_activity"][1]["status"] == "running"
    stopped = present_turn(1, turn, "stopped", {})[-1]["message"]
    assert stopped["_activity"][1]["status"] == "interrupted"
    failure = turn + [
        {
            "role": "tool",
            "tool_call_id": "tool-0",
            "content": '{"error":"search failed"}',
        }
    ]
    assert present_turn(1, failure)[-1]["message"]["_activity"][1]["status"] == "failed"


def test_chat_search_uses_shared_catalog(configured, monkeypatch):
    from human_attention.adapters import tools

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    configured["tasks"]["chat"].update(
        allow_tools=["read_card", "deepseek_search"], max_tool_calls=1
    )
    id = chat.create()["id"]
    chat.submit(id, uuid4(), "Find the current documentation", [])
    requests = []

    def model(h, context, messages, definitions=None, **kwargs):
        requests.append(deepcopy(messages))
        if len(requests) == 1:
            assert {t["function"]["name"] for t in definitions} == {
                "read_card",
                "deepseek_search",
            }
            return {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "search",
                        "function": {
                            "name": "deepseek_search",
                            "arguments": '{"query":"official documentation"}',
                        },
                    }
                ],
            }, "tools"
        assert not definitions  # One shared tool allowance, then a final answer.
        assert "https://example.org/docs" in messages[-1]["content"]
        return {
            "role": "assistant",
            "content": "[Documentation](https://example.org/docs)",
        }, "final"

    def search(request):
        assert request.url.path == "/v1/tools/search"
        assert request.headers["authorization"] == "Bearer test-key"
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://example.org/docs", "title": "Documentation"}
                ]
            },
        )

    monkeypatch.setattr(general, "chat", model)
    with httpx.Client(transport=httpx.MockTransport(search)) as client:
        chat.run_once(client)
    reply = store.messages(id)["messages"][-1]["message"]
    assert reply["_activity"][0]["sources"] == ["https://example.org/docs"]
    assert "test-key" not in json.dumps(store.state(id), default=str)
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    assert tools.catalog(["deepseek_search"], [])[0] == []


def test_unchanged_stream_skips_history_projection(configured, monkeypatch):
    id = chat.create()["id"]
    initial = store.state(id)
    since = str(initial["changed"])
    original = store.view
    calls = []

    def counted(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "view", counted)
    assert store.state(id, since) is None
    assert calls == []
    with db.connect() as c:
        c.execute(
            "UPDATE agent_sessions SET title='Updated', changed=clock_timestamp() WHERE id=%s",
            (id,),
        )
    assert store.state(id, since)["title"] == "Updated"
    assert len(calls) == 1
    with db.connect() as c:
        c.execute("DELETE FROM agent_sessions WHERE id=%s", (id,))
    from human_attention.domain.contracts import ApplicationError

    with pytest.raises(ApplicationError):
        store.state(id, since)


def test_stream_idle_active_and_deletion(configured, monkeypatch):
    import asyncio
    from human_attention.api import chat_events

    id = chat.create()["id"]
    delays = []

    async def sleep(delay):
        delays.append(delay)

    class Request:
        async def is_disconnected(self):
            return False

    async def check():
        response = await chat_events(id, Request())
        stream = response.body_iterator
        assert (await anext(stream)).startswith("data: ")
        assert await anext(stream) == ": keepalive\n\n"
        with db.connect() as c:
            c.execute(
                "UPDATE agent_sessions SET history=jsonb_set(history,'{status}','\"pending\"'), changed=clock_timestamp() WHERE id=%s",
                (id,),
            )
        assert '"status": "pending"' in await anext(stream)
        assert await anext(stream) == ": keepalive\n\n"
        with db.connect() as c:
            c.execute("DELETE FROM agent_sessions WHERE id=%s", (id,))
        assert (await anext(stream)).startswith("event: deleted")
        await stream.aclose()

    monkeypatch.setattr(asyncio, "sleep", sleep)
    asyncio.run(check())
    assert delays == [5, 5, 0.5, 0.5]
