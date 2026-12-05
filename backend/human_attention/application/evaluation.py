from ..adapters import ai
from ..persistence import evaluations
from .retry import retry


def evaluate_once(client):
    model = ai.identity()
    if model == "off":
        return False
    row = evaluations.claim(model)
    if row is None:
        return False
    result, failure = None, None
    try:
        result = ai.evaluate(
            client,
            row["data"],
            row["config"].get("topics") or "Content from my subscribed feeds",
        )
    except Exception as exc:
        failure = retry(exc, row["attempts"])
    evaluations.finish(
        row, result.model_dump() if result is not None else None, failure
    )
    return True
