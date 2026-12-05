from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def category(kind):
    return {"arxiv": "literature", "github": "projects", "wallpaper": "random"}.get(
        kind, "news"
    )


def fresh(row, kind, days=7, allow_undated=True, now=None):
    if category(kind) != "news":
        return True
    if not row.get("published"):
        return allow_undated
    try:
        stamp = datetime.fromisoformat(row["published"].replace("Z", "+00:00"))
        stamp = stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp
        return stamp >= (now or datetime.now(timezone.utc)) - timedelta(days=days)
    except (ValueError, TypeError):
        return allow_undated


def needs_analysis(mode, kind):
    return (
        category(kind) == "news"
        if mode == "openjev"
        else mode == "general" and category(kind) in ("news", "literature")
    )


def local_day(zone, now=None):
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(zone)).date()
