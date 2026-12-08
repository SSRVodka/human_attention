from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json

import pytest

from human_attention.adapters.ai import agent, general
from human_attention.application import collection, evaluation, feed
from human_attention.persistence import (
    agent_sessions as store,
    database as db,
    pipeline,
)
from test_processing import setup, drain


def deadline():
    return datetime.now(timezone.utc) + timedelta(minutes=10)


def new_session(retained=False):
    with db.connect() as c:
        return store.create(c, deadline(), retained=retained)


def claim(id):
    with db.connect() as c:
        return store.claim(c, id)


def history(session):
    return agent.History.restore(
        session["history"],
        retained=session["retained"],
        checkpoint=lambda state: store.save(session, state),
    )


def expire_owner(id):
    with db.connect() as c:
        c.execute(
            "UPDATE agent_sessions SET lease_until=now()-interval '1 second' WHERE id=%s",
            (id,),
        )


def test_multiple_sessions_and_retained_activations():
    one, two = new_session(True), new_session()

    def compete(_):
        try:
            return claim(one["id"])
        except store.SessionBusy:
            return None

    with ThreadPoolExecutor(2) as pool:
        winners = [s for s in pool.map(compete, range(2)) if s]
    assert len(winners) == 1
    first = winners[0]
    other = claim(two["id"])
    h = history(first)
    h.append({"role": "user", "content": "Remember the first request"}, 5000)
    h.append({"role": "assistant", "content": "First reply"}, 5000)
    h.requests, h.calls = 2, 1
    h.finish("complete", {"role": "assistant", "content": "First reply"})
    assert history(other).messages == []
    with db.connect() as c:
        with pytest.raises(store.SessionBusy):
            store.next_activation(c, one["id"], deadline())
        store.acknowledge(c, first)
        next_row = store.next_activation(c, one["id"], deadline())
    assert next_row["activation"] != first["activation"]
    next_session = claim(one["id"])
    resumed = history(next_session)
    assert len(resumed.messages) == 2 and resumed.requests == resumed.calls == 0
    resumed.append({"role": "user", "content": "Second request"}, 5000)

    def model(messages, tools, timeout):
        assert messages[0]["content"] == "Remember the first request"
        assert messages[-1]["content"] == "Second request"
        return {"role": "assistant", "content": "Second reply"}, "final"

    agent.run(resumed, model, None, [], max_calls=0, **agent.DEFAULT_LIMITS)
    with db.connect() as c:
        store.acknowledge(c, next_session)
    store.cleanup()
    with db.connect() as c:
        assert (
            c.execute(
                "SELECT history FROM agent_sessions WHERE id=%s", (one["id"],)
            ).fetchone()["history"]["messages"][-1]["content"]
            == "Second reply"
        )


def test_uncertain_exchange_recovery_and_stale_owner():
    session = claim(new_session()["id"])
    h = history(session)
    h.messages = [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "uncertain",
                    "type": "function",
                    "function": {"name": "search", "arguments": "{}"},
                }
            ],
        }
    ]
    h.calls = h.requests = 1
    h.save()  # Crash before IO, or after IO but before its result was persisted.
    expire_owner(session["id"])
    recovered = claim(session["id"])
    with pytest.raises(store.SessionBusy):
        h.save()
    h = history(recovered)

    def model(messages, tools, timeout):
        assert (
            messages[-1]["tool_call_id"] == "uncertain"
            and "Interrupted" in messages[-1]["content"]
        )
        assert not tools
        return {"role": "assistant", "content": "Recovered"}, "final"

    agent.run(
        h,
        model,
        lambda *_: pytest.fail("Replayed uncertain tool"),
        [{"type": "function", "function": {"name": "search"}}],
        max_calls=1,
        **agent.DEFAULT_LIMITS,
    )
    assert h.calls == 1 and h.requests == 2
    with db.connect() as c:
        with pytest.raises(store.SessionBusy):
            store.acknowledge(c, session)
        store.acknowledge(c, recovered)
    assert store.cleanup() == 1


def test_summary_batch_reply_delivery_survives_rollback(monkeypatch):
    setup(monkeypatch, mode="general", count=3)
    collection.authorize("batch", "scheduled", collection.today())
    drain()
    rows = pipeline.claim_analysis()
    original_session = rows[0]["session"]
    ids = {r["item"] for r in rows}
    reply = {
        "role": "assistant",
        "content": json.dumps(
            {"results": [{"id": id, "summary": ["Saved reply."]} for id in ids]}
        ),
    }
    h = history(original_session)
    h.requests = 1
    h.finish("complete", reply)
    acknowledge = store.acknowledge

    def fail_commit(*_):
        raise RuntimeError("Simulated process exit before commit")

    monkeypatch.setattr(store, "acknowledge", fail_commit)
    with pytest.raises(RuntimeError):
        pipeline.finish_analysis(
            rows, {id: {"summary": ["Saved reply."]} for id in ids}, None
        )
    assert not feed.page()["items"]
    monkeypatch.setattr(store, "acknowledge", acknowledge)
    expire_owner(original_session["id"])
    resumed = pipeline.claim_analysis()
    assert {r["item"] for r in resumed} == ids
    assert all(
        r["attempts"] == 1 and r["agent_session"] == original_session["id"]
        for r in resumed
    )
    # Release this inspection claim, then exercise the real worker/result handler.
    expire_owner(original_session["id"])
    monkeypatch.setattr(
        general,
        "chat",
        lambda *_args, **_kwargs: pytest.fail("Repeated completed model request"),
    )
    assert evaluation.evaluate_once(None)
    assert len(feed.page()["items"]) == 3
    assert store.cleanup() == 1
    assert len(feed.page()["items"]) == 3


def test_cleanup_retention_and_protected_delivery(monkeypatch):
    retained = claim(new_session(True)["id"])
    active = claim(new_session()["id"])
    pending = claim(new_session()["id"])
    failed = claim(new_session()["id"])
    abandoned = new_session()
    history(pending).finish("complete", {"role": "assistant", "content": "Undelivered"})
    history(failed).finish("failed")
    with db.connect() as c:
        store.acknowledge(c, failed)
        c.execute(
            "UPDATE agent_sessions SET deadline=now()-interval '1 second' WHERE id=%s",
            (abandoned["id"],),
        )
    assert store.cleanup() == 0
    with db.connect() as c:
        assert (
            c.execute(
                "SELECT history FROM agent_sessions WHERE id=%s", (abandoned["id"],)
            ).fetchone()["history"]["status"]
            == "failed"
        )
    monkeypatch.setenv("AGENT_FAILED_RETENTION_SECONDS", "0")
    assert store.cleanup() == 2
    with db.connect() as c:
        remaining = {r["id"] for r in c.execute("SELECT id FROM agent_sessions")}
    assert remaining == {retained["id"], active["id"], pending["id"]}
