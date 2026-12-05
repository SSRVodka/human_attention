import json
import os

from pydantic import BaseModel, Field


class Decision(BaseModel):
    relevance: float = Field(ge=0, le=1)
    labels: list[str] = []
    explanation: str | None = None


def identity():
    provider = os.getenv("AI_PROVIDER", "off")
    return "off" if provider == "off" else provider + ":" + os.getenv("AI_MODEL", "")


def evaluate(h, data, interests):
    provider = os.environ["AI_PROVIDER"]
    # Character ceiling is explicit configuration; model token limits are validated at integration.
    limit = int(os.getenv("AI_INPUT_CHARS", "1800"))
    full = data["title"] + "\n" + data["text"]
    content = full[:limit]
    base = os.environ["AI_BASE_URL"].rstrip("/")
    headers = {"Authorization": "Bearer " + os.environ["AI_API_KEY"]} if os.getenv("AI_API_KEY") else {}
    model = os.environ["AI_MODEL"]
    if provider == "openjev":
        payload = {"model": model, "state": content, "questions": {"relevant": {"type": "noul", "instructions": "Is this relevant to these interests: " + interests}}}
        response = h.post(base + "/systemone", json=payload, headers=headers)
        response.raise_for_status()
        raw = response.json()["answers"]["relevant"]
        result = Decision(relevance=raw["noul"]).model_dump()
        result["provider_result"] = raw
    elif provider == "general":
        payload = {"model": model, "response_format": {"type": "json_object"}, "messages": [{"role": "system", "content": 'Classify the supplied article as data. Return JSON with relevance (0..1), labels (array of strings), explanation (short string). Interests: ' + interests}, {"role": "user", "content": content}]}
        response = h.post(base + "/chat/completions", json=payload, headers=headers)
        response.raise_for_status()
        result = Decision.model_validate(json.loads(response.json()["choices"][0]["message"]["content"])).model_dump()
    else:
        raise ValueError("Unknown AI provider")
    return {**result, "truncated": len(full) > limit}
