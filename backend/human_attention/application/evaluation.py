from ..adapters import ai
from ..adapters.ai.tasks import context
from ..persistence import pipeline


def request(item):
    return pipeline.request_analysis(item, context())


def evaluate_once(client, task=None):
    rows = pipeline.claim_analysis(task)
    if not rows:
        if task == "quality":
            return False
        from .discovery import discover_once

        return discover_once(client)
    results, error = {}, None
    try:
        results = ai.analyze(client, rows)
    except Exception as exc:
        error = type(exc).__name__ + "; analysis attempt failed"
    pipeline.finish_analysis(rows, results, error)
    return True
