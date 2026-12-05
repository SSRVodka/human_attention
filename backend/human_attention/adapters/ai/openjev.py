from ...domain.contracts import Decision


def evaluate(h, base, headers, model, content, interests):
    payload = {
        "model": model,
        "state": content,
        "questions": {
            "relevant": {
                "type": "noul",
                "instructions": "Is this relevant to these interests: " + interests,
            }
        },
    }
    response = h.post(base + "/systemone", json=payload, headers=headers)
    response.raise_for_status()
    raw = response.json()["answers"]["relevant"]
    result = Decision(relevance=raw["noul"]).model_dump()
    result["provider_result"] = raw
    return result
