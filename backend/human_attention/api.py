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
    ChatTitle,
    ChatMessage,
)
from .responses import FeedPage, Updates, Timeline, SavedItems, SearchPage, Error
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


app = FastAPI(
    title="Human Attention",
    description=(
        "Unversioned HTTP API for stored content and application controls. "
        "Read endpoints never collect sources or run AI. See docs/dev/api.md for "
        "pagination, polling, compatibility, and deployment access rules."
    ),
    lifespan=lifespan,
    responses={
        500: {
            "model": Error,
            "description": "Internal error; use X-Request-ID for troubleshooting.",
        }
    },
)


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


@app.get(
    "/feed",
    response_model=FeedPage,
    response_model_exclude_unset=True,
    tags=["Content"],
    responses={
        400: {"model": Error, "description": "Invalid date, cursor, or query"},
        410: {"model": Error, "description": "Session expired; start a new query"},
    },
)
def get_feed(
    cursor: str | None = None,
    start_day: str | None = None,
    filters: FeedFilter = Depends(filter_params),
):
    """Read up to 20 stored cards. A cursor retains the original filter scope."""
    return feed.page(cursor, start_day, filters=filters)


@app.get(
    "/timeline",
    response_model=Timeline,
    response_model_exclude_unset=True,
    tags=["Content"],
)
def timeline(filters: FeedFilter = Depends(filter_params)):
    """List all eligible collection dates, independently of loaded feed pages."""
    return feed.timeline(filters=filters)


@app.post(
    "/search",
    response_model=SearchPage,
    response_model_exclude_unset=True,
    tags=["Content"],
    responses={
        400: {"model": Error, "description": "Invalid date, cursor, or query"},
        410: {"model": Error, "description": "Session expired; start a new query"},
        503: {"model": Error, "description": "Search unavailable; retry shortly"},
    },
)
def search(body: SearchRequest):
    """Search stored text and AI summaries; a cursor resumes the captured results."""
    from .application import search

    return search.query(body)


@app.patch("/items/{item_id:path}")
def feedback(item_id: str, body: Feedback):
    return feed.feedback(item_id, body)


@app.get(
    "/saved",
    response_model=SavedItems,
    response_model_exclude_unset=True,
    tags=["Content"],
)
def saved(filters: FeedFilter = Depends(filter_params)):
    """Read all matching bookmarks, including those from disabled subscriptions."""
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


@app.get(
    "/updates",
    response_model=Updates,
    response_model_exclude_unset=True,
    tags=["Content"],
)
def updates(since: datetime):
    """Poll current visible cards changed since a server watermark; this is not an event log."""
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


@app.get("/chat/status", tags=["Conversations"])
def chat_status():
    from .application import chat

    return chat.status()


@app.get("/chat/sessions", tags=["Conversations"])
def chat_sessions(before: str | None = None):
    from .persistence import chat

    return chat.listing(before)


@app.post("/chat/sessions", tags=["Conversations"])
def create_chat():
    from .application import chat

    return chat.create()


@app.patch("/chat/sessions/{session_id}", tags=["Conversations"])
def rename_chat(session_id: UUID, body: ChatTitle):
    from .persistence import chat

    return chat.rename(session_id, body.title.strip())


@app.delete("/chat/sessions/{session_id}", tags=["Conversations"])
def delete_chat(session_id: UUID):
    from .persistence import chat

    return chat.delete(session_id)


@app.get("/chat/sessions/{session_id}", tags=["Conversations"])
def chat_state(session_id: UUID):
    from .persistence import chat

    return chat.state(session_id)


@app.get("/chat/sessions/{session_id}/messages", tags=["Conversations"])
def chat_messages(session_id: UUID, before: int | None = Query(None, ge=1)):
    from .persistence import chat

    return chat.messages(session_id, before)


@app.post("/chat/sessions/{session_id}/messages", tags=["Conversations"])
def send_chat(session_id: UUID, body: ChatMessage):
    from .application import chat

    return chat.submit(session_id, body.request_id, body.text, body.references)


@app.post("/chat/sessions/{session_id}/stop", tags=["Conversations"])
def stop_chat(session_id: UUID):
    from .persistence import chat

    return chat.stop(session_id)


@app.get("/chat/sessions/{session_id}/events", tags=["Conversations"])
async def chat_events(session_id: UUID, request: Request):
    import asyncio
    import json
    from .persistence import chat
    from fastapi.encoders import jsonable_encoder

    initial = await asyncio.to_thread(chat.state, session_id)

    async def events():
        state = initial
        changed = None
        interval = 0.5
        while not await request.is_disconnected():
            try:
                if changed is not None:
                    state = await asyncio.to_thread(chat.state, session_id, changed)
            except ApplicationError:
                yield "event: deleted\ndata: {}\n\n"
                return
            if state is not None:
                changed = str(state["changed"])
                interval = 0.5 if state["status"] in {"pending", "running"} else 5
                yield (
                    "data: "
                    + json.dumps(jsonable_encoder(state), ensure_ascii=False)
                    + "\n\n"
                )
            else:
                yield ": keepalive\n\n"
            await asyncio.sleep(interval)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/items/{item_id:path}/card", tags=["Content"])
def single_card(item_id: str):
    from .persistence import feed

    return feed.single(item_id)
