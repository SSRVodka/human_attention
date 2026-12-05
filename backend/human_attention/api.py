from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

from . import db, feed, models, sources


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
        return {"items": [{**r["data"], "saved": True} for r in c.execute("SELECT data FROM items WHERE saved ORDER BY fetched DESC LIMIT 500")]}


@app.get("/status")
def status():
    with db.connect() as c:
        rows = c.execute("SELECT id,config,success,error FROM sources ORDER BY id").fetchall()
        for row in rows:
            row["capabilities"] = sources.CAPABILITIES[row["id"]]
            row["jobs"] = c.execute("SELECT operation,due,attempts,exhausted FROM jobs WHERE source=%s", (row["id"],)).fetchall()
            row["count"] = c.execute("SELECT count(*) AS n FROM items WHERE source=%s", (row["id"],)).fetchone()["n"]
        pending = c.execute("SELECT count(*) AS n FROM evaluations WHERE model=%s AND result IS NULL", (models.identity(),)).fetchone()["n"]
        return {"sources": rows, "ai": models.identity(), "pending_evaluations": pending}


class Settings(BaseModel):
    enabled: bool
    topics: str = Field(min_length=1, max_length=300)
    interval: int = Field(ge=60, le=86400)
    account_id: str | None = None


@app.put("/sources/{source}")
def settings(source: str, body: Settings):
    if source not in sources.CAPABILITIES or not any(t.strip() for t in body.topics.split(",")):
        raise HTTPException(400, "Select a known source and enter topics")
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        previous = c.execute("SELECT config FROM sources WHERE id=%s FOR UPDATE", (source,)).fetchone()["config"]
        changed = previous["topics"] != body.topics
        c.execute("UPDATE sources SET config=%s,version=version+%s WHERE id=%s", (Jsonb(body.model_dump()), int(changed), source))
        if changed:
            c.execute("UPDATE jobs SET cursor=NULL,exhausted=false,attempts=0,due=now() WHERE source=%s", (source,))
        else:
            c.execute("UPDATE jobs SET due=least(due,now()+%s*interval '1 second') WHERE source=%s AND attempts=0", (body.interval, source))
    return {"ok": True}
