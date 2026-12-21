from contextlib import nullcontext
import logging
import time
from ..adapters import sources
from ..observability import event, failure, recovered

from ..adapters import ai
from ..adapters.ai.tasks import context
from ..persistence import pipeline, agent_sessions
from ..adapters.ai.agent import History


log = logging.getLogger(__name__)


def request(item):
    return pipeline.request_analysis(item, context())


def evaluate_once(client=None, task=None):
    rows = pipeline.claim_analysis(task)
    if not rows:
        if task == "quality":
            return False
        from .discovery import discover_once

        return discover_once(client)
    start = time.monotonic()
    fields = dict(
        task=task,
        request_id=rows[0]["request"],
        job=rows[0]["lease"],
        attempt=max(r["attempts"] for r in rows),
        items=len(rows),
    )
    results, error = {}, None
    try:
        session = rows[0].get("session")
        if session:
            rows[0]["history"] = History.restore(
                session["history"],
                retained=session["retained"],
                checkpoint=lambda state: agent_sessions.save(session, state),
            )
        with nullcontext(client) if client is not None else sources.client() as client:
            results = ai.analyze(client, rows)
    except Exception as exc:
        error = type(exc).__name__ + "; analysis attempt failed"
        failure(log, "analysis_failed", exc, **fields)
    pipeline.finish_analysis(rows, results, error)
    if not error:
        recovered(log, "analysis_failed", task=task)
    event(
        log,
        "analysis_batch_finished",
        **fields,
        completed=len(results),
        retry_seconds=min(60, 2 ** fields["attempt"])
        if len(results) < len(rows)
        else 0,
        outcome="retry"
        if len(results) < len(rows)
        and any(r["attempts"] < r["context"]["attempts"] for r in rows)
        else "failed"
        if len(results) < len(rows)
        else "completed",
        elapsed_ms=round((time.monotonic() - start) * 1000),
    )
    return True
