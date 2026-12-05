from .. import config as runtime
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..adapters import sources
from ..persistence import collection as store
from .retry import retry


def config():
    times = sorted(
        set(
            t.strip()
            for t in runtime.get("COLLECTION_TIMES", "").split(",")
            if t.strip()
        )
    )
    for value in times:
        datetime.strptime(value, "%H:%M")
    return {
        "timezone": runtime.get("COLLECTION_TIMEZONE", "Asia/Shanghai"),
        "times": times,
        "daily_limit": int(runtime.get("SCHEDULED_SOURCE_BATCH", "20")),
        "manual_batch": int(runtime.get("MANUAL_SOURCE_BATCH", "10")),
    }


def today(now=None):
    return (
        (now or datetime.now(timezone.utc))
        .astimezone(ZoneInfo(config()["timezone"]))
        .date()
    )


def authorize(request, kind, day, source=None):
    settings = config()
    name = "SCHEDULED_SOURCE_BATCH" if kind == "scheduled" else "MANUAL_SOURCE_BATCH"
    default = settings["daily_limit" if kind == "scheduled" else "manual_batch"]
    budgets = {
        s["id"]: max(
            0,
            int(
                runtime.get(
                    f"{name}_{s['id'].upper()}",
                    runtime.get(f"{name}_{s['kind'].upper()}", str(default)),
                )
            ),
        )
        for s in store.enabled_sources()
        if source is None or s["id"] == source
    }
    from ..adapters.ai.tasks import context

    return store.authorize(request, kind, day, budgets, context())


def schedule(previous, now):
    # Observe crossings only while running; startup never catches up missed slots.
    settings = config()
    zone = ZoneInfo(settings["timezone"])
    minute = previous.astimezone(timezone.utc).replace(
        second=0, microsecond=0
    ) + timedelta(minutes=1)
    while minute <= now:
        local = minute.astimezone(zone)
        if local.strftime("%H:%M") in settings["times"]:
            authorize(
                f"scheduled:{local.date()}:{local:%H:%M}", "scheduled", local.date()
            )
        minute += timedelta(minutes=1)


def collect_once(client):
    run = store.claim(today())
    if run is None:
        store.publish()
        return False
    result = None
    failure = None
    if run.fetch:
        try:
            result = sources.fetch(run.source, run.cursor, client)
        except Exception as exc:
            failure = retry(exc, run.attempts)
            if run.source.kind == "x":
                failure = (
                    failure[0].replace(
                        "retry scheduled", "check Apify before manually retrying"
                    ),
                    failure[1],
                )
    if run.source.kind == "wallpaper":
        run.staged = [
            r
            for r in run.staged
            if sources.image_allowed(r.get("image_provider", ""), r.get("image", ""))
        ]
        if result:
            result.items = [
                r
                for r in result.items
                if sources.image_allowed(
                    getattr(r, "image_provider", ""), getattr(r, "image", "")
                )
            ]
    store.finish(run, result, failure, today())
    store.publish()
    return True


def results(request):
    return store.results(request)
