from .tasks import credential
from ...domain.pipeline import quality_score


def analyze(h, rows):
    row = rows[0]
    context, data = row["context"], row["input"]
    payload = {
        "model": context["model"],
        "state": (data["title"] + "\n" + data.get("text", ""))[
            : context["input_chars"]
        ],
        "questions": {
            "quality": {
                "type": "score",
                "instructions": context["tasks"]["quality"]["prompt"]
                + " Interests: "
                + data["interests"],
                "criteria": [
                    "No useful information",
                    "Low usefulness",
                    "Moderately useful",
                    "Highly useful",
                    "Exceptional substance and novelty",
                ],
            }
        },
    }
    headers = (
        {"Authorization": "Bearer " + credential(context)}
        if credential(context)
        else {}
    )
    response = h.post(
        context["base"].rstrip("/") + "/systemone",
        json=payload,
        headers=headers,
        timeout=90,
    )
    response.raise_for_status()
    raw = response.json()["answers"]["quality"]
    return {
        row["item"]: {
            "quality": quality_score(float(raw["score"]) * 25),
            "provider_result": raw,
        }
    }
