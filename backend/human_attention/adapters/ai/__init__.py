import json
import os

from . import general, openjev
from ...domain.contracts import EvaluationResult

PROVIDERS = {"general": general.evaluate, "openjev": openjev.evaluate}


def identity():
    provider = os.getenv("AI_PROVIDER", "off")
    return "off" if provider == "off" else provider + ":" + os.getenv("AI_MODEL", "")


def evaluate(h, data, interests) -> EvaluationResult:
    provider = os.environ["AI_PROVIDER"]
    # Character ceiling is explicit configuration; model token limits are validated at integration.
    limit = int(os.getenv("AI_INPUT_CHARS", "1800"))
    full = data["title"] + "\n" + data["text"]
    content = full[:limit]
    base = os.environ["AI_BASE_URL"].rstrip("/")
    headers = (
        {"Authorization": "Bearer " + os.environ["AI_API_KEY"]}
        if os.getenv("AI_API_KEY")
        else {}
    )
    model = os.environ["AI_MODEL"]
    result = PROVIDERS[provider](h, base, headers, model, content, interests)
    return EvaluationResult.model_validate({**result, "truncated": len(full) > limit})
