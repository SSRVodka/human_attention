"""Chat request preparation and read views over the shared session store."""

from psycopg.types.json import Jsonb
from . import database as db, agent_sessions as sessions
from ..domain.contracts import ApplicationError
from ..domain.conversation import present_turn


FIELDS = "id,title,activation,history->>'status' status,progress,changed"


def get(c, id, lock=False, columns="*"):
    row = c.execute(
        f"SELECT {columns} FROM agent_sessions WHERE id=%s AND retained AND context IS NOT NULL"
        + (" FOR UPDATE" if lock else ""),
        (id,),
    ).fetchone()
    if row is None:
        raise ApplicationError(404, "Conversation not found")
    return row


def listing(before=None):
    import json
    from datetime import datetime
    from uuid import UUID

    stamp, id = None, None
    if before:
        try:
            stamp, id = json.loads(before)
            stamp, id = datetime.fromisoformat(stamp), UUID(id)
        except (ValueError, TypeError):
            raise ApplicationError(400, "Invalid conversation cursor") from None
    with db.connect() as c:
        rows = c.execute(
            """SELECT id,title,history->>'status' status,changed FROM agent_sessions
            WHERE retained AND context IS NOT NULL
            AND (%s::timestamptz IS NULL OR (changed,id)<(%s,%s))
            ORDER BY changed DESC,id DESC LIMIT 51""",
            (stamp, stamp, id),
        ).fetchall()
    return {
        "sessions": rows[:50],
        "cursor": json.dumps([rows[49]["changed"].isoformat(), str(rows[49]["id"])])
        if len(rows) > 50
        else None,
    }


def create(context):
    with db.connect() as c:
        row = sessions.create(c, None, retained=True)
        c.execute(
            "UPDATE agent_sessions SET context=%s,history=%s,delivered=now() WHERE id=%s",
            (Jsonb(context), Jsonb({"messages": [], "status": "complete"}), row["id"]),
        )
        return {"id": row["id"], "title": row["title"]}


def rename(id, title):
    with db.connect() as c:
        get(c, id, True, columns="id")
        c.execute(
            "UPDATE agent_sessions SET title=%s,changed=clock_timestamp() WHERE id=%s",
            (title, id),
        )
    return {"ok": True}


def delete(id):
    with db.connect() as c:
        get(c, id, True, columns="id")
        c.execute("DELETE FROM agent_sessions WHERE id=%s", (id,))
    return {"ok": True}


def submit(id, request_id, context, prepare):
    with db.connect() as c:
        row = get(c, id, True)
        messages = row["history"].get("messages", [])
        if any(m.get("_request_id") == str(request_id) for m in messages):
            return {"activation": str(request_id), "accepted": True}
        if row["delivered"] is None:
            raise ApplicationError(
                409, "This conversation is busy. Wait for its reply or stop it."
            )
        state = prepare(row, c)
        c.execute(
            """UPDATE agent_sessions SET activation=%s,context=%s,history=%s,progress='{}',
            deadline=NULL,delivered=NULL,lease=NULL,lease_until=NULL,changed=clock_timestamp() WHERE id=%s""",
            (request_id, Jsonb(context), Jsonb(state), id),
        )
    return {"activation": str(request_id), "accepted": True}


def references(c, ids):
    rows = (
        c.execute(
            "SELECT id,data->>'title' title,url,source FROM items WHERE id=ANY(%s)",
            (ids,),
        ).fetchall()
        if ids
        else []
    )
    by_id = {r["id"]: r for r in rows}
    if any(id not in by_id for id in ids):
        raise ApplicationError(
            404, "A referenced card is no longer available. Remove it and try again."
        )
    return [by_id[id] for id in dict.fromkeys(ids)]


def view(c, id, before=None, limit=21):
    row = c.execute(
        f"""SELECT {FIELDS},history->>'requests' model_requests,history->>'calls' tool_calls,
        COALESCE((WITH entries AS (
            SELECT n,m,max(CASE WHEN m->>'role'='user' AND m ? '_request_id' THEN n END)
                OVER (ORDER BY n) AS turn
            FROM jsonb_array_elements(history->'messages') WITH ORDINALITY AS t(m,n)
        ) SELECT jsonb_agg(page) FROM (
            SELECT turn,jsonb_agg(m ORDER BY n) messages FROM entries
            WHERE turn IS NOT NULL AND (%s::bigint IS NULL OR turn<%s)
            GROUP BY turn ORDER BY turn DESC LIMIT %s
        ) page), '[]'::jsonb) turns
        FROM agent_sessions WHERE id=%s AND retained AND context IS NOT NULL""",
        (before, before, limit, id),
    ).fetchone()
    if row is None:
        raise ApplicationError(404, "Conversation not found")
    return row


def messages(id, before=None):
    with db.connect() as c:
        row = view(c, id, before)
        rows = row["turns"]
    page = rows[:20]
    result = []
    for turn in reversed(page):
        current = turn["messages"][0].get("_request_id") == str(row["activation"])
        result.extend(
            present_turn(
                turn["turn"],
                turn["messages"],
                row["status"] if current else None,
                row["progress"] if current else None,
            )
        )
    return {"messages": result, "cursor": page[-1]["turn"] if len(rows) > 20 else None}


def state(id, since=None):
    with db.connect() as c:
        if since is not None and str(get(c, id, columns="changed")["changed"]) == since:
            return None
        row = view(c, id, limit=1)
        current = row.pop("turns")
        row["current"] = (
            present_turn(
                current[0]["turn"],
                current[0]["messages"],
                row["status"],
                row["progress"],
            )
            if current
            else []
        )
        # Clients consume the public turn projection, never raw model/tool payloads.
        row["progress"] = {
            k: v
            for k, v in row["progress"].items()
            if k in {"text", "reasoning", "tool", "error"}
        }
        row["reply"] = (
            {"role": "assistant", "content": row["current"][-1]["message"]["content"]}
            if row["status"] == "complete" and row["current"]
            else None
        )
        return row


def stop(id):
    with db.connect() as c:
        row = get(c, id, True)
        if row["delivered"] is None:
            state = row["history"]
            state["status"] = "stopped"
            state["reply"] = None
            c.execute(
                """UPDATE agent_sessions SET history=%s,delivered=now(),lease=NULL,lease_until=NULL,
                changed=clock_timestamp() WHERE id=%s""",
                (Jsonb(state), id),
            )
    return {"ok": True}


def claim():
    with db.connect() as c:
        row = c.execute("""SELECT id FROM agent_sessions WHERE retained AND context IS NOT NULL AND delivered IS NULL
            AND (deadline IS NULL OR deadline>now()) AND (lease IS NULL OR lease_until<=now())
            ORDER BY changed,id LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
        if not row:
            return None
        session = sessions.claim(c, row["id"])
        session["kinds"] = [
            r["kind"]
            for r in c.execute(
                "SELECT DISTINCT kind FROM sources WHERE (config->>'enabled')::boolean"
            )
        ]
        return session


def progress(session, value):
    with db.connect() as c:
        sessions.owned(c, session)
        c.execute(
            """UPDATE agent_sessions SET progress=%s,changed=clock_timestamp(),
            lease_until=LEAST(deadline,now()+interval '300 seconds') WHERE id=%s""",
            (Jsonb(value), session["id"]),
        )


def finish(session, error=None):
    with db.connect() as c:
        sessions.owned(c, session)
        if error:
            c.execute(
                "UPDATE agent_sessions SET history=jsonb_set(history,'{status}','\"failed\"'),progress=progress || %s WHERE id=%s",
                (Jsonb({"error": error}), session["id"]),
            )
        sessions.acknowledge(c, session)


def read_card(session, args):
    id = args.get("id")
    fields = args.get("fields", ["metadata", "summary"])
    if not isinstance(fields, list) or any(
        f not in ("metadata", "summary", "text") for f in fields
    ):
        return {"error": "fields must contain metadata, summary, or text"}
    offset = max(0, int(args.get("offset", 0)))
    length = max(1, min(8000, int(args.get("length", 4000))))
    with db.connect() as c:
        row = get(c, session["id"])
        allowed = {
            ref["id"]
            for m in row["history"].get("messages", [])
            for ref in m.get("_refs", [])
        }
        if id not in allowed:
            return {"error": "Card is not referenced in this conversation"}
        card = c.execute(
            "SELECT i.data,a.result FROM items i LEFT JOIN item_analysis a ON a.item=i.id WHERE i.id=%s",
            (id,),
        ).fetchone()
    if not card:
        return {"error": "Card is no longer available", "id": id}
    data = card["data"]
    result = {"id": id}
    if "metadata" in fields:
        result.update(
            {
                key: data.get(key)
                for key in ("title", "url", "author", "published", "source")
            }
        )
    if "summary" in fields:
        result["summary"] = (card["result"] or {}).get("summary", [])
    if "text" in fields:
        text = str(data.get("text") or "")
        result.update(
            text=text[offset : offset + length],
            offset=offset,
            next_offset=offset + length if offset + length < len(text) else None,
        )
    return result
