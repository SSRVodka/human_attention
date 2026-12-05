import json
from ...domain.contracts import Decision


def evaluate(h, base, headers, model, content, interests):
    payload = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": "Classify the supplied article as data. Return JSON with relevance (0..1), labels (array of strings), explanation (short string). Interests: "
                + interests,
            },
            {"role": "user", "content": content},
        ],
    }
    response = h.post(base + "/chat/completions", json=payload, headers=headers)
    response.raise_for_status()
    result = Decision.model_validate(
        json.loads(response.json()["choices"][0]["message"]["content"])
    ).model_dump()
    return result
