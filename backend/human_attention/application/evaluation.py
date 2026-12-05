from ..adapters import ai
from ..adapters.ai.tasks import context
from ..persistence import pipeline
from .collection import today


def request(item):
    return pipeline.request_analysis(item, today(), context())


def evaluate_once(client):
    rows = pipeline.claim_analysis()
    if not rows:
        from .discovery import discover_once

        return discover_once(client)
    results, error = {}, None
    try:
        results = ai.analyze(client, rows)
    except Exception as exc:
        error = type(exc).__name__ + "; analysis attempt failed"
    pipeline.finish_analysis(rows, results, error)
    return True
