from .. import config as runtime
from urllib.parse import urlsplit
import re
from ..domain.providers import NAMES, LANGUAGES, COUNTRIES, HN_FEEDS
from ..domain.contracts import ApplicationError
from ..adapters import sources, ai
from ..persistence import subscriptions as store
from . import collection


def status():
    result = store.status(ai.identity())
    result["collection"] = collection.config()
    result["search"] = {
        "debounce_ms": max(0, min(2000, int(runtime.get("SEARCH_DEBOUNCE_MS", "300"))))
    }
    from ..persistence import budgets

    result["collection"]["providers"] = budgets.list_settings(collection.today())
    from ..persistence.pipeline import activity

    result["activity"] = activity()
    result["providers"] = [
        {
            **row,
            "name": NAMES[row["kind"]],
            "ready": not runtime.provider_unavailable(row["kind"]),
            "setup": runtime.provider_unavailable(row["kind"]),
        }
        for row in store.providers()
    ]
    result["subscription_options"] = {
        "languages": LANGUAGES,
        "countries": COUNTRIES,
        "hacker_news_feeds": HN_FEEDS,
    }
    for row in result["sources"]:
        row["capabilities"] = sources.REGISTRY[row["kind"]].capabilities
    return result


def save_subscription(body, source=None):
    config = body.model_dump(exclude={"kind"})
    kind = body.kind
    if kind not in NAMES:
        raise ApplicationError(400, "Select a subscription provider")
    if source and store.get(source)["kind"] != kind:
        raise ApplicationError(400, "Subscription provider cannot be changed")
    config["name"], config["url"] = body.name.strip(), body.url.strip()
    config["target"] = body.target.strip()
    if not config["name"]:
        raise ApplicationError(400, "Enter a subscription name")
    if kind == "rss":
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
        if not valid:
            raise ApplicationError(
                400, "Enter an HTTP(S) feed URL without embedded credentials"
            )
    elif kind == "hacker_news":
        config["target"] = config["target"] or "top"
        if config["target"] not in HN_FEEDS:
            raise ApplicationError(400, "Select a Hacker News feed from the menu")
    elif kind == "google_news":
        if body.language not in LANGUAGES or body.country not in COUNTRIES:
            raise ApplicationError(400, "Select a language and country from the menu")
        config["mode"] = "search"
    elif kind in ("telegram", "reddit", "x"):
        target = config["target"]
        if target.startswith(("https://", "http://")):
            parts = urlsplit(target)
            hosts = {
                "telegram": {"t.me", "telegram.me"},
                "reddit": {"reddit.com", "www.reddit.com", "old.reddit.com"},
                "x": {"x.com", "twitter.com", "www.x.com", "www.twitter.com"},
            }
            if parts.hostname not in hosts[kind] or parts.username or parts.password:
                raise ApplicationError(400, "Enter a supported platform account URL")
            segments = [p for p in parts.path.split("/") if p]
            if kind == "reddit" and len(segments) >= 2:
                config["mode"] = "subreddit" if segments[0] == "r" else "user"
                target = segments[1]
            else:
                target = segments[-1] if segments else ""
        if kind == "reddit":
            if target.startswith(("r/", "u/")):
                config["mode"] = "subreddit" if target.startswith("r/") else "user"
                target = target[2:]
            if config["mode"] not in ("subreddit", "user"):
                raise ApplicationError(400, "Select subreddit or user")
        if (
            kind == "telegram"
            or (kind == "x" and config["mode"] != "search")
            or kind == "reddit"
        ):
            target = target.lstrip("@")
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", target):
                raise ApplicationError(400, "Enter a valid channel or account name")
        config["target"] = target
    if kind != "rss" and not config["target"]:
        raise ApplicationError(400, "Enter a search, channel, or account")
    if kind == "x" and config["mode"] not in ("account", "search"):
        raise ApplicationError(400, "Select account or search")
    return store.save(config, source, kind)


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
    if kind in NAMES:
        return {}
    try:
        return {**sources.choices(kind), "filters_available": True}
    except Exception:
        raise ApplicationError(503, "Category catalog unavailable; try again")


def settings(source, body):
    kind = store.get(source)["kind"]
    if kind in NAMES:
        raise ApplicationError(400, "Use subscription settings")
    if (
        kind != "wallpaper"
        and not body.topics.strip()
        and not (kind == "github" and body.trending)
    ):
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


def provider_settings(kind, enabled):
    return store.set_provider(kind, enabled)


def collection_settings(kind, body):
    from ..persistence import budgets

    return budgets.save(kind, body)
