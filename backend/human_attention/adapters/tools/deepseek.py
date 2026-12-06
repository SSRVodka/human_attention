"""Standalone web search, independent of the model used for discovery."""

from ... import config

DEFINITION = {
    "type": "function",
    "function": {
        "name": "deepseek_search",
        "description": "Search the web. Supports site:, lang:, after: and before: filters.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 128}
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}


def search(client, arguments):
    key = config.required("DEEPSEEK_API_KEY").strip()
    query = arguments.get("query")
    if not key or not isinstance(query, str) or not query.strip() or len(query) > 128:
        raise ValueError("DeepSeek search requires a key and a 1–128 character query")
    count = max(1, min(50, int(config.get("AI_SEARCH_ITEMS", "10"))))
    response = client.post(
        "https://api.deepseek.com/v1/tools/search",
        headers={"Authorization": "Bearer " + key},
        json={"query": query, "count": count, "need_content": False},
        timeout=25,
    )
    response.raise_for_status()
    return [
        {
            "url": row["url"],
            "title": row.get("title", ""),
            "text": row.get("summary") or row.get("snippet") or "",
            "published": row.get("date"),
        }
        for row in response.json()["results"][:count]
    ]
