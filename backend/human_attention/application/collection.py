from contextlib import nullcontext
import logging
import time
from ..observability import event, failure as log_failure, recovered

from .. import config as runtime
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..adapters import sources
from ..domain.contracts import ContentItem
from ..persistence import collection as store
from .retry import retry


log = logging.getLogger(__name__)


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
    }


def today(now=None):
    return (
        (now or datetime.now(timezone.utc))
        .astimezone(ZoneInfo(config()["timezone"]))
        .date()
    )


def authorize(request, kind, day, source=None, slot=None):
    settings = config()
    times = settings["times"]
    if slot is None:
        slot = datetime.now(ZoneInfo(settings["timezone"])).strftime("%H:%M")
    fraction = (sum(t <= slot for t in times), len(times)) if times else (1, 1)
    from ..adapters.ai.tasks import context

    result = store.authorize(request, kind, day, fraction, context(), source)
    event(
        log,
        "collection_authorized",
        request_id=request,
        kind=kind,
        source=source,
        accepted=result.get("accepted"),
    )
    return result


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
                f"scheduled:{local.date()}:{local:%H:%M}",
                "scheduled",
                local.date(),
                slot=local.strftime("%H:%M"),
            )
        minute += timedelta(minutes=1)


def collect_once(client=None):
    run = store.claim(today())
    if run is None:
        store.publish()
        return False
    start = time.monotonic()
    result = None
    failure = None
    with nullcontext(client) if client is not None else sources.client() as client:
        if run.fetch:
            try:
                result = sources.fetch(run.source, run.cursor, client)
            except Exception as exc:
                failure = retry(exc, run.attempts)
                log_failure(
                    log,
                    "source_fetch_failed",
                    exc,
                    source=run.source.id,
                    run=run.id,
                    attempt=run.attempts + 1,
                    retry_seconds=failure[1],
                )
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
        if not failure:
            if result:
                sources.omit_denied_previews(result.items, client)
            else:
                staged = [ContentItem.model_validate(row) for row in run.staged]
                sources.omit_denied_previews(staged, client)
                run.staged = [row.model_dump() for row in staged]
    stats = store.finish(run, result, failure, today())
    if not failure:
        recovered(log, "source_fetch_failed", source=run.source.id)
    event(
        log,
        "collection_batch_finished",
        source=run.source.id,
        run=run.id,
        fetched=len(result.items) if result else 0,
        outcome="retry_or_failed" if failure else "processed",
        elapsed_ms=round((time.monotonic() - start) * 1000),
        **(stats or {}),
    )
    store.publish()
    return True


def results(request):
    return store.results(request)
