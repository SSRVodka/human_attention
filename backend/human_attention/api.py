from contextlib import asynccontextmanager
from datetime import datetime
from uuid import UUID

from fastapi import FastAPI, Request, Query
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .domain.contracts import (
    ApplicationError,
    Feedback,
    Refresh,
    Settings,
    Subscription,
    ProviderSettings,
    CollectionSettings,
)
from .persistence import database
from .application import collection, feed, media, subscriptions


@asynccontextmanager
async def lifespan(app):
    database.initialize()
    yield


app = FastAPI(title="Human Attention", lifespan=lifespan)


@app.exception_handler(ApplicationError)
async def application_error(request: Request, exc: ApplicationError):
    return JSONResponse(status_code=exc.status, content={"detail": exc.message})


@app.get("/feed")
def get_feed(
    cursor: str | None = None,
    start_day: str | None = None,
    minimum: int = Query(0, ge=0, le=100),
    unscored: bool = True,
):
    return feed.page(cursor, start_day, minimum, unscored)


@app.get("/timeline")
def timeline(minimum: int = Query(0, ge=0, le=100), unscored: bool = True):
    return feed.timeline(minimum, unscored)


@app.patch("/items/{item_id:path}")
def feedback(item_id: str, body: Feedback):
    return feed.feedback(item_id, body)


@app.get("/saved")
def saved():
    return feed.saved()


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
