from ... import config as runtime

from . import general, openjev
from ...domain.contracts import EvaluationResult

PROVIDERS = {"general": general.evaluate, "openjev": openjev.evaluate}


def identity():
    provider = runtime.get("AI_PROVIDER", "off")
    return "off" if provider == "off" else provider + ":" + runtime.get("AI_MODEL", "")


def evaluate(h, data, interests) -> EvaluationResult:
    provider = runtime.required("AI_PROVIDER")
    # Character ceiling is explicit configuration; model token limits are validated at integration.
    limit = int(runtime.get("AI_INPUT_CHARS", "1800"))
    full = data["title"] + "\n" + data["text"]
    content = full[:limit]
    base = runtime.required("AI_BASE_URL").rstrip("/")
    headers = (
        {"Authorization": "Bearer " + runtime.required("AI_API_KEY")}
        if runtime.get("AI_API_KEY")
        else {}
    )
    model = runtime.required("AI_MODEL")
    result = PROVIDERS[provider](h, base, headers, model, content, interests)
    return EvaluationResult.model_validate({**result, "truncated": len(full) > limit})
