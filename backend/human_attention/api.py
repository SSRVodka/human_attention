from contextlib import asynccontextmanager
import logging
import time
from uuid import uuid4
from .observability import configure, event, failure

from datetime import datetime
from uuid import UUID

from fastapi import FastAPI, Request, Query, Depends
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .domain.contracts import (
    ApplicationError,
    FeedFilter,
    SourceKind,
    SearchRequest,
    Feedback,
    Refresh,
    Settings,
    Subscription,
    ProviderSettings,
    CollectionSettings,
)
from .persistence import database
from .application import collection, feed, media, subscriptions


log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    configure()
    database.initialize()
    event(log, "api_started")
    yield
    event(log, "api_stopped")


app = FastAPI(title="Human Attention", lifespan=lifespan)


@app.middleware("http")
async def request_log(request, call_next):
    start = time.monotonic()
    rid = uuid4().hex
    try:
        response = await call_next(request)
    except Exception as exc:
        failure(log, "api_failed", exc, request_id=rid, method=request.method)
        response = JSONResponse(
            status_code=500, content={"detail": "Internal error", "request_id": rid}
        )
    elapsed = round((time.monotonic() - start) * 1000)
    route = getattr(request.scope.get("route"), "path", "unmatched")
    event(
        log,
        "api_request",
        level=logging.WARNING
        if response.status_code >= 400 or elapsed >= 1000
        else logging.DEBUG,
        limited=response.status_code >= 400 or elapsed >= 1000,
        request_id=rid,
        method=request.method,
        route=route,
        status=response.status_code,
        elapsed_ms=elapsed,
    )
    response.headers["X-Request-ID"] = rid
    return response


@app.exception_handler(ApplicationError)
async def application_error(request: Request, exc: ApplicationError):
    return JSONResponse(status_code=exc.status, content={"detail": exc.message})


def filter_params(
    sources: list[SourceKind] = Query(default=[]),
    minimum: int = Query(0, ge=0, le=100),
    unscored: bool = True,
    rating: int = Query(0, ge=0, le=5),
):
    return FeedFilter(
        sources=sources, minimum=minimum, unscored=unscored, rating=rating
    )


@app.get("/feed")
def get_feed(
    cursor: str | None = None,
    start_day: str | None = None,
    filters: FeedFilter = Depends(filter_params),
):
    return feed.page(cursor, start_day, filters=filters)


@app.get("/timeline")
def timeline(filters: FeedFilter = Depends(filter_params)):
    return feed.timeline(filters=filters)


@app.post("/search")
def search(body: SearchRequest):
    from .application import search

    return search.query(body)


@app.patch("/items/{item_id:path}")
def feedback(item_id: str, body: Feedback):
    return feed.feedback(item_id, body)


@app.get("/saved")
def saved(filters: FeedFilter = Depends(filter_params)):
    return feed.saved(filters)


@app.get("/status")
def status():
    return subscriptions.status()


@app.put("/sources/{source}")
def settings(source: str, body: Settings):
    return subscriptions.settings(source, body)


@app.post("/subscriptions")
def add_subscription(body: Subscription):
    return subscriptions.save_subscription(body)


@app.put("/subscriptions/{source}")
def edit_subscription(source: str, body: Subscription):
    return subscriptions.save_subscription(body, source)


@app.delete("/subscriptions/{source}")
def remove_subscription(source: str):
    return subscriptions.remove(source)


@app.get("/sources/{source}/options")
def options(source: str):
    return subscriptions.options(source)


@app.post("/refresh")
def refresh(body: Refresh):
    return collection.authorize(
        str(body.request_id), "manual", collection.today(), body.source
    )


@app.get("/refresh/{request_id}")
def refresh_status(request_id: UUID):
    return collection.results(str(request_id))


@app.get("/updates")
def updates(since: datetime):
    return feed.updates(since)


@app.get("/items/{item_id:path}/thumbnail")
def thumbnail(item_id: str, retry: bool = False):
    body, mime, key = media.thumbnail(item_id, retry)
    return Response(body, media_type=mime, headers={"ETag": key})


@app.get("/items/{item_id:path}/original")
def original(item_id: str):
    chunks, mime, headers = media.original(item_id)
    return StreamingResponse(chunks, media_type=mime, headers=headers)


@app.put("/providers/{kind}")
def provider_settings(kind: str, body: ProviderSettings):
    return subscriptions.provider_settings(kind, body.enabled)


@app.post("/items/{item_id:path}/analysis")
def analyze(item_id: str):
    from .application import evaluation

    return evaluation.request(item_id)


@app.get("/ratings/export")
def export_ratings():
    import json
    from .application.feed import export_ratings

    return Response(
        "".join(
            json.dumps(row, default=str, ensure_ascii=False) + "\n"
            for row in export_ratings()
        ),
        media_type="application/x-ndjson",
    )


@app.put("/collection-settings/{kind}")
def collection_settings(kind: str, body: CollectionSettings):
    return subscriptions.collection_settings(kind, body)
