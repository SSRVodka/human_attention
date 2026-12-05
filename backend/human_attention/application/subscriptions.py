from urllib.parse import urlsplit
from ..domain.contracts import ApplicationError
from ..adapters import sources, ai
from ..persistence import subscriptions as store
from . import collection


def status():
    result = store.status(ai.identity())
    result["collection"] = collection.config()
    for row in result["sources"]:
        row["capabilities"] = sources.REGISTRY[row["kind"]].capabilities
    return result


def save_subscription(body, source=None):
    config = body.model_dump()
    config["name"], config["url"] = body.name.strip(), body.url.strip()
    try:
        parts = urlsplit(config["url"])
        valid = (
            parts.scheme in ("https", "http")
            and parts.hostname
            and not parts.username
            and not parts.password
        )
        _ = parts.port
    except ValueError:
        valid = False
    if not config["name"] or not valid:
        raise ApplicationError(
            400, "Enter a name and an HTTP(S) feed URL without embedded credentials"
        )
    return store.save(config, source)


def options(source):
    kind = store.get(source)["kind"]
    if kind == "github":
        return {
            "suggestions": [
                "machine-learning",
                "developer-tools",
                "artificial-intelligence",
                "rust",
                "flutter",
                "linux",
            ]
        }
    if kind == "rss":
        return {}
    try:
        return {**sources.choices(kind), "filters_available": True}
    except Exception:
        raise ApplicationError(503, "Category catalog unavailable; try again")


def settings(source, body):
    kind = store.get(source)["kind"]
    if kind == "rss":
        raise ApplicationError(400, "Use subscription settings for RSS")
    if kind != "wallpaper" and not body.topics.strip():
        raise ApplicationError(400, "Enter topics")
    if kind == "wallpaper" and (body.topics or body.category_how):
        catalog = options(source)
        if body.topics not in {
            "",
            *(r["id"] for r in catalog["what"]),
        } or body.category_how not in {"", *(r["id"] for r in catalog["how"])}:
            raise ApplicationError(400, "Select a category from the menu")
    if kind == "arxiv" and body.query_mode == "categories":
        valid = {r["id"] for r in options(source)["categories"]}
        if any(t.strip() not in valid for t in body.topics.split(",")):
            raise ApplicationError(400, "Select arXiv categories from the menu")
    return store.save(body.model_dump(), source, kind)


def remove(source):
    return store.remove(source)
