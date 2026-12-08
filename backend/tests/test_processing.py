from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json

import pytest
from fastapi.testclient import TestClient

from human_attention.api import app
from human_attention.adapters import ai, sources, tools
from human_attention.adapters.ai import tasks, general
from human_attention.application import collection, evaluation, feed
from human_attention.domain.contracts import ContentItem, FetchResult
from human_attention.persistence import database as db, pipeline


def setup(monkeypatch, kind="rss", mode="off", count=3, stamps=None):
    monkeypatch.setenv("SYSTEM1_ENABLED", str(mode == "openjev"))
    monkeypatch.setenv("LLM_ENABLED", str(mode == "general"))
    monkeypatch.setenv("AI_SEARCH_CALLS", "0")
    client = TestClient(app)
    if kind == "rss":
        client.put("/providers/rss", json={"enabled": True})
        source = client.post(
            "/subscriptions", json={"name": "News", "url": "https://example.org/rss"}
        ).json()["id"]
    else:
        source = kind
    with db.connect() as c:
        c.execute(
            "UPDATE sources SET config=jsonb_set(config,'{enabled}',to_jsonb(id=%s))",
            (source,),
        )

    def fetch(src, cursor, h):
        return FetchResult(
            [
                ContentItem.model_validate(
                    sources.item(
                        source,
                        n,
                        "article",
                        f"Item {n}",
                        f"https://example.org/{n}",
                        "Original abstract",
                        published=stamps[n] if stamps else None,
                    )
                )
                for n in range(count)
            ],
            None,
            True,
        )

    monkeypatch.setattr(sources, "fetch", fetch)
    return client, source


def drain():
    for _ in range(20):
        if not collection.collect_once(None):
            return
    pytest.fail("Collection did not finish")


@pytest.mark.parametrize("mode", ["off", "openjev", "general"])
@pytest.mark.parametrize("kind", ["rss", "arxiv", "github", "wallpaper"])
@pytest.mark.parametrize("trigger", ["manual", "scheduled"])
def test_publication_matrix(monkeypatch, mode, kind, trigger):
    client, source = setup(monkeypatch, kind, mode)
    collection.authorize("run", trigger, collection.today())
    drain()
    needs = (mode == "openjev" and kind == "rss") or (
        mode == "general" and kind in ("rss", "arxiv") and trigger == "scheduled"
    )
    assert len(feed.page()["items"]) == (0 if needs and trigger == "scheduled" else 3)
    with db.connect() as c:
        assert c.execute("SELECT count(*) n FROM analysis_jobs").fetchone()["n"] == (
            3 if needs else 0
        )
    monkeypatch.setattr(
        ai,
        "analyze",
        lambda h, rows: {
            r["item"]: {"quality": 12, "summary": ["Summary."]} for r in rows
        },
    )
    while evaluation.evaluate_once(None):
        pass
    cards = feed.page()["items"]
    assert len(cards) == 3 and all(r["text"] == "Original abstract" for r in cards)
    assert not pipeline.activity()["busy"]
    if needs and mode == "openjev":
        assert all(
            r["evaluation"]["quality"] == 12 for r in cards
        )  # No server score filtering.


def test_news_age_undated_dedup_and_legacy_immutable(monkeypatch):
    now = datetime.now(timezone.utc)
    stamps = [(now - timedelta(days=30)).isoformat(), now.isoformat(), None]
    client, source = setup(monkeypatch, stamps=stamps)
    collection.authorize("first", "manual", collection.today())
    drain()
    assert len(feed.page()["items"]) == 2
    with db.connect() as c:
        c.execute("UPDATE items SET collection_day=collection_day-1")

    def changed(src, cursor, h):
        return FetchResult(
            [
                ContentItem.model_validate(
                    sources.item(
                        source,
                        2,
                        "article",
                        "Replacement",
                        "https://example.org/moved",
                        "Changed",
                    )
                )
            ],
            None,
            True,
        )

    monkeypatch.setattr(sources, "fetch", changed)
    collection.authorize("again", "manual", collection.today())
    drain()
    cards = feed.page()["items"]
    assert len(cards) == 2 and all(
        r["legacy"] and r["text"] == "Original abstract" for r in cards
    )
    assert any(r["published"] is None for r in cards)


def test_manual_analysis_busy_atomic_ack_midnight_and_reference_rating(monkeypatch):
    client, source = setup(monkeypatch, mode="general", count=1)
    request = "00000000-0000-4000-8000-000000000001"
    assert client.post(
        "/refresh", json={"request_id": request, "source": source}
    ).json()["accepted"]
    with ThreadPoolExecutor(2) as pool:
        rejected = list(
            pool.map(
                lambda n: collection.authorize(str(n), "manual", collection.today()),
                range(2),
            )
        )
    assert all(not r["accepted"] for r in rejected)
    drain()
    card = feed.page()["items"][0]
    assert card["can_analyze"] and card["evaluation"] is None
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: evaluation.request(card["id"]), range(2)))
    with db.connect() as c:
        assert c.execute("SELECT count(*) n FROM analysis_jobs").fetchone()["n"] == 1
    assert not collection.authorize("busy", "manual", collection.today())["accepted"]
    since = datetime.now(timezone.utc)
    monkeypatch.setattr(
        ai,
        "analyze",
        lambda h, rows: {
            r["item"]: {"quality": 75, "summary": ["Summary."]} for r in rows
        },
    )
    with db.connect() as c:
        c.execute("UPDATE items SET collection_day=collection_day-1")
    assert evaluation.evaluate_once(
        None
    )  # Already started work completes after rollover.
    result = feed.updates(since)["items"][0]
    assert result["id"] == card["id"] and result["legacy"] and result["can_analyze"]
    assert client.patch("/items/" + card["id"], json={"rating": 4}).status_code == 200
    exported = json.loads(client.get("/ratings/export").text.strip())
    assert exported["score"] == 4 and exported["content"]["title"] == "Item 0"
    assert exported["analysis"]["summary"]["result"]["summary"] == ["Summary."]


def test_partial_batch_retries_and_deadline_release(monkeypatch):
    _, source = setup(monkeypatch, mode="general", count=2)
    collection.authorize("run", "scheduled", collection.today())
    drain()
    seen = []

    def analyze(h, rows):
        seen.append([r["item"] for r in rows])
        return (
            {rows[0]["item"]: {"quality": 80, "summary": []}} if len(seen) == 1 else {}
        )

    monkeypatch.setattr(ai, "analyze", analyze)
    for _ in range(3):
        evaluation.evaluate_once(None)
        with db.connect() as c:
            c.execute("UPDATE analysis_jobs SET due=now()")
    assert len(seen[0]) == 2 and len(seen[1]) == len(seen[2]) == 1
    with db.connect() as c:
        assert (
            c.execute(
                "SELECT count(DISTINCT activation) n FROM agent_sessions WHERE delivered IS NOT NULL"
            ).fetchone()["n"]
            == 3
        )
    assert len(feed.page()["items"]) == 2
    assert sum(r["evaluation"] is None for r in feed.page()["items"]) == 1
    assert not pipeline.activity()["busy"]
    collection.authorize("timeout", "manual", collection.today())
    with db.connect() as c:
        c.execute("UPDATE pipeline_runs SET deadline=now()-interval '1 second'")
    assert not pipeline.activity()["busy"]


def test_stale_analysis_lease_and_config_snapshot(monkeypatch):
    setup(monkeypatch, mode="general", count=1)
    collection.authorize("run", "scheduled", collection.today())
    drain()
    first = pipeline.claim_analysis()
    monkeypatch.setenv("SYSTEM1_ENABLED", "true")
    monkeypatch.setenv("LLM_ENABLED", "false")
    with db.connect() as c:
        c.execute("UPDATE agent_sessions SET lease_until=now()-interval '1 second'")
    second = pipeline.claim_analysis()
    assert second[0]["context"]["mode"] == "general"
    pipeline.finish_analysis(first, {first[0]["item"]: {"quality": 99}}, None)
    assert feed.page()["items"] == []
    pipeline.finish_analysis(
        second, {second[0]["item"]: {"quality": 20, "summary": []}}, None
    )
    assert feed.page()["items"][0]["evaluation"]["summary"] == []


def test_discovery_tools_budget_evidence_and_no_recursion(monkeypatch):
    setup(monkeypatch, mode="general", count=1)
    monkeypatch.setenv("AI_SEARCH_CALLS", "1")

    def catalog(allowed, kinds):
        assert "deepseek_search" in allowed
        return (
            [{"type": "function", "function": {"name": "search"}}],
            {"search": ("fake", "search")},
        )

    monkeypatch.setattr(tools, "catalog", catalog)
    monkeypatch.setattr(
        tools,
        "invoke",
        lambda *args: {
            "results": [
                {
                    "url": "https://news.example/new",
                    "title": "Evidence title",
                    "content": "Evidence content",
                }
            ]
        },
    )
    calls = []

    def chat(h, context, messages, definitions=None, *, task, timeout):
        assert task == "discovery"
        instruction = context["tasks"]["discovery"]
        assert messages[0]["content"] == instruction["prompt"] + "\n" + instruction.get(
            "skill", ""
        )
        assert "at most 1 tool calls" in messages[2]["content"]
        if not definitions:
            assert any(m.get("tool_calls") for m in messages)
            assert any(m["role"] == "tool" for m in messages)
        assert "url" in json.loads(messages[1]["content"])[0]
        calls.append(definitions)
        if definitions:
            return {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call1",
                        "type": "function",
                        "function": {"name": "search", "arguments": '{"query":"AI"}'},
                    }
                ],
            }, "tools"
        return {
            "role": "assistant",
            "content": json.dumps(
                {
                    "items": [
                        {
                            "url": "https://news.example/new",
                            "title": "Generated title",
                            "category": "news",
                            "quality": 90,
                        },
                        {
                            "url": "https://invented.example/no",
                            "title": "Invented",
                            "category": "news",
                            "quality": 99,
                        },
                    ]
                }
            ),
        }, "final"

    monkeypatch.setattr(general, "chat", chat)
    monkeypatch.setattr(
        ai,
        "analyze",
        lambda h, rows: {r["item"]: {"quality": 80, "summary": []} for r in rows},
    )
    collection.authorize("daily", "scheduled", collection.today())
    drain()
    for _ in range(5):
        evaluation.evaluate_once(None)
    assert len(calls) == 2
    cards = feed.page()["items"]
    assert len(cards) == 2 and any(r["title"] == "Evidence title" for r in cards)
    recommended = next(r for r in cards if r["title"] == "Evidence title")
    assert (
        recommended["evaluation"]["recommended"]
        and "quality" not in recommended["evaluation"]
    )
    assert not pipeline.activity()["busy"]
    with db.connect() as c:
        job = c.execute(
            "SELECT s.history,d.evidence FROM discovery_jobs d JOIN agent_sessions s ON s.id=d.agent_session"
        ).fetchone()
        assert (
            job["history"]["calls"] == 1
            and job["history"]["messages"] == job["evidence"] == []
        )


def test_skills_scoped_and_partial_result_validation(monkeypatch):
    monkeypatch.setattr(
        tasks.config,
        "section",
        lambda _: {
            "quality": {"skill": "must not reach Jev", "allow_tools": ["search"]},
            "discovery": {"allow_tools": []},
        },
    )
    assert set(tasks.context()["tasks"]["quality"]) == {"prompt"}
    assert tasks.context()["tasks"]["discovery"]["allow_tools"] == []
    assert "tools" not in tasks.context()["tasks"]["discovery"]
    with pytest.raises(ValueError):
        from human_attention.domain.pipeline import quality_score

        quality_score(120)
    with pytest.raises(ValueError):
        general.validate({"quality": 80, "summary": ["Sentence."] * 6})


def test_mcp_allowlist_credentials_and_evidence(monkeypatch):
    from types import SimpleNamespace

    servers = {
        "search": {
            "enabled": True,
            "token_env": "TEST_SEARCH_TOKEN",
            "tools": ["find", "forbidden"],
        }
    }
    monkeypatch.setattr(tools.config, "section", lambda name: servers)
    monkeypatch.delenv("TEST_SEARCH_TOKEN", raising=False)
    seen = []

    async def remote(server, name=None, arguments=None):
        seen.append(name)
        return [
            SimpleNamespace(
                name="find", description="Search", inputSchema={"type": "object"}
            ),
            SimpleNamespace(name="forbidden", description="Other", inputSchema={}),
        ]

    monkeypatch.setattr(tools, "remote", remote)
    assert tools.catalog(["search__find"], [])[0] == [] and seen == []
    monkeypatch.setenv("TEST_SEARCH_TOKEN", "test-only")
    definitions, routes = tools.catalog(["search__find", "local_github"], ["github"])
    assert set(routes) == {"search__find", "local_github"}
    assert len(definitions) == 2 and seen == [None]
    rows = tools.evidence(
        {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(
                        {
                            "results": [
                                {
                                    "url": "https://example.org/article",
                                    "title": "Article",
                                }
                            ]
                        }
                    ),
                }
            ]
        }
    )
    assert rows[0]["url"] == "https://example.org/article"


def test_deepseek_search_credentials_request_and_evidence(monkeypatch):
    import httpx

    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    assert tools.catalog(["deepseek_search"], []) == ([], {})
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only")
    assert tools.catalog([], []) == ([], {})
    definitions, routes = tools.catalog(["deepseek_search"], [])
    assert (
        definitions[0]["function"]["parameters"]["properties"]["query"]["maxLength"]
        == 128
    )
    monkeypatch.setenv("AI_SEARCH_ITEMS", "7")
    query = "机器学习 site:arxiv.org after:2026-12-01"
    stamp = "2026-12-06T00:00:00+00:00"

    def respond(request):
        assert str(request.url) == "https://api.deepseek.com/v1/tools/search"
        assert request.headers["authorization"] == "Bearer test-only"
        assert json.loads(request.content) == {
            "query": query,
            "count": 7,
            "need_content": False,
        }
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://example.org/news",
                        "title": "News",
                        "summary": "Model evidence",
                        "snippet": "Short preview",
                        "date": stamp,
                    },
                    {
                        "url": "https://example.org/undated",
                        "snippet": "Fallback",
                        "date": None,
                    },
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        result = tools.invoke(routes["deepseek_search"], {"query": query}, h)
    evidence = tools.evidence(result)
    assert evidence[0] == {
        "url": "https://example.org/news",
        "title": "News",
        "text": "Model evidence",
        "published": stamp,
    }
    assert evidence[1]["text"] == "Fallback" and evidence[1]["published"] is None


def test_deepseek_search_invalid_queries_empty_results_and_http_errors(monkeypatch):
    import httpx

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only")
    calls = []
    status = 200

    def respond(request):
        calls.append(request)
        return httpx.Response(status, json={"results": []})

    with httpx.Client(transport=httpx.MockTransport(respond)) as h:
        for query in ("", "   ", "x" * 129, None):
            with pytest.raises(ValueError):
                tools.invoke(("deepseek", "search"), {"query": query}, h)
        assert calls == []
        assert tools.invoke(("deepseek", "search"), {"query": "test"}, h) == []
        for status in (401, 402, 429, 503):
            with pytest.raises(httpx.HTTPStatusError):
                tools.invoke(("deepseek", "search"), {"query": "test"}, h)
        assert len(calls) == 5  # No hidden retries consume extra search calls.


@pytest.mark.parametrize("trigger", ["scheduled", "manual"])
def test_independent_modules_parallel_results_and_regeneration(monkeypatch, trigger):
    from threading import Barrier

    client, _ = setup(monkeypatch, mode="general", count=1)
    monkeypatch.setenv("SYSTEM1_ENABLED", "true")
    collection.authorize("both", trigger, collection.today())
    drain()
    with db.connect() as c:
        tasks_present = {r["task"] for r in c.execute("SELECT task FROM analysis_jobs")}
    assert tasks_present == (
        {"quality", "summary"} if trigger == "scheduled" else {"quality"}
    )
    barrier = Barrier(2) if trigger == "scheduled" else None

    def analyze(h, rows):
        if barrier:
            barrier.wait(timeout=5)
        return {
            r["item"]: (
                {"quality": 85}
                if r["task"] == "quality"
                else {"summary": ["First summary."]}
            )
            for r in rows
        }

    monkeypatch.setattr(ai, "analyze", analyze)
    with ThreadPoolExecutor(2) as pool:
        list(
            pool.map(
                lambda task: evaluation.evaluate_once(None, task),
                ("quality", "summary"),
            )
        )
    card = feed.page()["items"][0]
    assert card["evaluation"]["quality"] == 85
    assert card["evaluation"].get("summary") == (
        ["First summary."] if trigger == "scheduled" else None
    )
    with db.connect() as c:
        c.execute("UPDATE items SET collection_day=collection_day-2,saved=true")
    assert feed.saved()["items"][0]["can_analyze"]
    for result in ({"summary": ["Replacement."]}, {"summary": []}, None):
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda _: evaluation.request(card["id"]), range(2)))
        assert all(r["state"] == "pending" for r in replies)
        monkeypatch.setattr(
            ai,
            "analyze",
            lambda h, rows: {r["item"]: result for r in rows} if result else {},
        )
        for _ in range(3):
            evaluation.evaluate_once(None, "summary")
            with db.connect() as c:
                c.execute("UPDATE analysis_jobs SET due=now()")
        value = feed.saved()["items"][0]["evaluation"]
        assert value["quality"] == 85 and value["summary"] == ["Replacement."]
    assert client.patch("/items/" + card["id"], json={"rating": 0}).status_code == 200
    exported = [
        json.loads(line) for line in client.get("/ratings/export").text.splitlines()
    ]
    assert len(exported) == 1 and exported[0]["score"] == 0
    assert set(exported[0]["analysis"]) == {"quality", "summary"}
    monkeypatch.setattr(
        ai, "analyze", lambda *args: pytest.fail("Duplicate invoked AI")
    )
    assert collection.authorize("duplicates", "manual", collection.today())["accepted"]
    drain()
    assert not evaluation.evaluate_once(None)
    with db.connect() as c:
        assert c.execute("SELECT count(*) n FROM discovery_jobs").fetchone()["n"] == 0
        assert c.execute("SELECT count(*) n FROM analysis_jobs").fetchone()["n"] == 2
        assert (
            c.execute(
                "SELECT collected FROM collection_runs WHERE request='duplicates'"
            ).fetchone()["collected"]
            == 0
        )


def test_summary_on_historical_project_and_image(monkeypatch):
    from test_pipeline import seed

    seed(6)
    monkeypatch.setenv("LLM_ENABLED", "true")
    for item in ("github:0", "wallpaper:2"):
        assert evaluation.request(item)["state"] == "pending"
    rows = pipeline.claim_analysis("summary")
    assert {r["item"] for r in rows} == {"github:0", "wallpaper:2"}
    pipeline.finish_analysis(rows, {r["item"]: {"summary": []} for r in rows}, None)
    assert all(r["can_analyze"] for r in feed.page()["items"])


@pytest.mark.parametrize("task", ["summarization", "discovery"])
@pytest.mark.parametrize(
    "options", [{}, {"thinking": {"type": "disabled"}, "temperature": 0.2}]
)
def test_chat_request_options_are_task_scoped(task, options):
    import httpx

    def respond(request):
        payload = json.loads(request.content)
        assert payload["model"] == "compatible-model"
        assert payload["messages"] == [{"role": "user", "content": "test"}]
        assert payload.get("thinking") == options.get("thinking")
        assert payload.get("temperature") == options.get("temperature")
        return httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]},
        )

    context = {
        "base": "https://compatible.example/v1",
        "model": "compatible-model",
        "credential": "UNUSED_TEST_KEY",
        "tasks": {task: {"request_options": options}},
    }
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        general.chat(client, context, [{"role": "user", "content": "test"}], task=task)
        other = "discovery" if task == "summarization" else "summarization"
        context["tasks"] = {other: {"request_options": options}}
        options = {}
        general.chat(client, context, [{"role": "user", "content": "test"}], task=task)


@pytest.mark.parametrize(
    "field", ["model", "messages", "tools", "tool_choice", "stream"]
)
def test_chat_options_cannot_override_application_controls(field):
    context = {
        "model": "model",
        "tasks": {"summarization": {"request_options": {field: "override"}}},
    }
    with pytest.raises(ValueError, match="cannot override"):
        general.chat(None, context, [])


def test_module_input_limits_are_independent(monkeypatch):
    from human_attention.domain.pipeline import analysis_contexts

    monkeypatch.setenv("SYSTEM1_ENABLED", "true")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("SYSTEM1_INPUT_CHARS", "1800")
    monkeypatch.setenv("LLM_INPUT_CHARS", "4000")
    contexts = {c["task"]: c for c in analysis_contexts(tasks.context())}
    assert contexts["quality"]["input_chars"] == 1800
    assert contexts["summary"]["input_chars"] == 4000


def test_summary_uses_shared_activation_with_optional_tools(monkeypatch):
    setup(monkeypatch, mode="general", count=1)
    snapshot = tasks.context()
    snapshot["tasks"]["summarization"].update(
        allow_tools=["local_github"], max_tool_calls=1
    )
    # Explicit analysis captures the same configured behavior.
    collection.authorize("manual", "manual", collection.today())
    drain()
    card = feed.page()["items"][0]
    pipeline.request_analysis(card["id"], snapshot)
    seen = []
    monkeypatch.setattr(
        tools,
        "catalog",
        lambda *_: (
            [{"type": "function", "function": {"name": "lookup"}}],
            {"lookup": "route"},
        ),
    )
    monkeypatch.setattr(tools, "invoke", lambda *_: {"text": "Supporting detail"})

    def chat(h, context, messages, definitions=None, **kwargs):
        seen.append(json.loads(json.dumps(messages)))
        if len(seen) == 1:
            assert definitions
            return {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "one",
                        "type": "function",
                        "function": {"name": "lookup", "arguments": "{}"},
                    }
                ],
            }, "tools"
        assert not definitions and messages[-1]["role"] == "tool"
        return {
            "role": "assistant",
            "content": json.dumps(
                {"results": [{"id": card["id"], "summary": ["Supported summary."]}]}
            ),
        }, "final"

    monkeypatch.setattr(general, "chat", chat)
    assert evaluation.evaluate_once(None)
    assert feed.page()["items"][0]["evaluation"]["summary"] == ["Supported summary."]
    assert seen[0][0] == seen[1][0]


def test_discovery_checkpoint_lease_recovery_and_expiry(monkeypatch):
    from human_attention.persistence import discovery, agent_sessions
    from human_attention.adapters.ai.agent import History

    setup(monkeypatch, mode="general", count=1)
    monkeypatch.setenv("AI_SEARCH_CALLS", "1")
    collection.authorize("checkpoint", "scheduled", collection.today())
    drain()
    rows = pipeline.claim_analysis()
    pipeline.finish_analysis(rows, {r["item"]: {"summary": []} for r in rows}, None)
    first = discovery.claim()
    history = History(
        messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "lost", "function": {"name": "search", "arguments": "{}"}}
                ],
            }
        ],
        calls=1,
        requests=1,
    )
    history.checkpoint = lambda state: agent_sessions.save(
        first["session"],
        state,
        lambda c: discovery.save_evidence(
            c, first, [{"url": "https://example.org/evidence"}]
        ),
    )
    history.save()
    with db.connect() as c:
        c.execute("UPDATE agent_sessions SET lease_until=now()-interval '1 second'")
    second = discovery.claim()
    assert second["session"]["history"]["calls"] == 1
    assert second["evidence"][0]["url"].endswith("evidence")
    with pytest.raises(ValueError, match="ownership expired"):
        history.save()
    recovered = History.restore(second["session"]["history"])
    recovered.recover(5000)
    assert recovered.messages[-1]["tool_call_id"] == "lost"
    discovery.finish(
        first, items=[]
    )  # A stale worker cannot publish or clear a new lease.
    with db.connect() as c:
        assert (
            c.execute("SELECT state FROM discovery_jobs").fetchone()["state"]
            == "pending"
        )
        c.execute("UPDATE pipeline_runs SET deadline=now()-interval '1 second'")
    pipeline.activity()
    with db.connect() as c:
        job = c.execute("SELECT * FROM discovery_jobs").fetchone()
        assert job["state"] == "failed" and job["evidence"] == []
