from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

from . import collection, db, feed, models, sources
from datetime import datetime
from uuid import UUID
from typing import Literal
import os


@asynccontextmanager
async def lifespan(app):
    db.initialize()
    yield


app = FastAPI(title="Attention", lifespan=lifespan)


@app.get("/feed")
def get_feed(cursor: str | None = None):
    return feed.page(cursor)


class Feedback(BaseModel):
    saved: bool | None = None
    disliked: bool | None = None
    viewed: bool = False


@app.patch("/items/{item_id}")
def feedback(item_id: str, body: Feedback):
    with db.connect() as c:
        row = c.execute("""UPDATE items SET saved=COALESCE(%s,saved),disliked=COALESCE(%s,disliked),
          seen=CASE WHEN %s THEN now() ELSE seen END WHERE id=%s RETURNING id""", (body.saved, body.disliked, body.viewed, item_id)).fetchone()
        if not row:
            raise HTTPException(404, "Item not found")
    return {"ok": True}


@app.get("/saved")
def saved():
    with db.connect() as c:
        return {"items": [{**r["data"], "saved": True, "collection_day": str(r["collection_day"]) if r["collection_day"] else None} for r in c.execute("SELECT data,collection_day FROM items WHERE saved ORDER BY fetched DESC LIMIT 500")]}


@app.get("/status")
def status():
    with db.connect() as c:
        rows = c.execute("SELECT id,config,success,error FROM sources ORDER BY id").fetchall()
        for row in rows:
            row["capabilities"] = sources.CAPABILITIES[row["id"]]
            row["jobs"] = c.execute("SELECT kind AS operation,due,attempts,state FROM collection_runs WHERE source=%s ORDER BY id DESC LIMIT 3", (row["id"],)).fetchall()
            row["count"] = c.execute("SELECT count(*) AS n FROM items WHERE source=%s", (row["id"],)).fetchone()["n"]
        pending = c.execute("SELECT count(*) AS n FROM evaluations WHERE model=%s AND result IS NULL", (models.identity(),)).fetchone()["n"]
        return {"sources": rows, "ai": models.identity(), "pending_evaluations": pending, "collection": collection.config()}


class Settings(BaseModel):
    enabled: bool
    topics: str = Field(default="", max_length=300)
    category_how: str = ""
    query_mode: Literal["auto", "categories", "keywords"] = "auto"
    image_api: int = 3
    interval: int = Field(ge=60, le=86400)
    account_id: str | None = None


@app.put("/sources/{source}")
def settings(source: str, body: Settings):
    if source not in sources.CAPABILITIES or (source != "wallpaper" and not any(t.strip() for t in body.topics.split(","))):
        raise HTTPException(400, "Select a known source and enter topics")
    if source == "wallpaper" and (body.topics or body.category_how):
        catalog = source_options(source)
        if body.topics not in {"", *(r['id'] for r in catalog['what'])} or body.category_how not in {"", *(r['id'] for r in catalog['how'])}:
            raise HTTPException(400, "Select a category from the menu")
    if source == "arxiv" and body.query_mode == "categories":
        valid = {r['id'] for r in source_options(source)['categories']}
        if any(t.strip() not in valid for t in body.topics.split(',')):
            raise HTTPException(400, "Select arXiv categories from the menu")
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        previous = c.execute("SELECT config FROM sources WHERE id=%s FOR UPDATE", (source,)).fetchone()["config"]
        changed = previous["topics"] != body.topics or previous.get("category_how", "") != body.category_how or previous.get("query_mode", "auto") != body.query_mode
        c.execute("UPDATE sources SET config=%s,version=version+%s WHERE id=%s", (Jsonb(body.model_dump()), int(changed), source))
        if changed:
            c.execute("DELETE FROM source_buffers WHERE source=%s", (source,))
            c.execute("UPDATE items SET profile=profile+1 WHERE source=%s", (source,))
    return {"ok": True}


class Refresh(BaseModel):
    request_id: UUID


@app.post('/refresh')
def refresh(body: Refresh):
    request = str(body.request_id)
    collection.authorize(request, 'manual', collection.today())
    return collection.results(request)


@app.get('/refresh/{request_id}')
def refresh_status(request_id: UUID):
    return collection.results(str(request_id))


@app.get('/updates')
def updates(since: datetime):
    return feed.updates(since)


@app.get('/sources/{source}/options')
def source_options(source: str):
    if source not in sources.CAPABILITIES:
        raise HTTPException(404, "Unknown source")
    if source == 'github':
        return {'suggestions': ['machine-learning', 'developer-tools', 'artificial-intelligence', 'rust', 'flutter', 'linux']}
    try:
        return {**sources.choices(source), 'filters_available': True}
    except Exception:
        raise HTTPException(503, "Category catalog unavailable; try again")


@app.get('/items/{item_id}/thumbnail')
def thumbnail(item_id: str, retry: bool = False):
    from . import media
    return media.thumbnail(item_id, retry)


@app.get('/items/{item_id}/original')
def original(item_id: str):
    from . import media
    return media.original(item_id)
