"""Durable agent sessions and their single worker-ownership boundary."""

from uuid import uuid4
from psycopg.types.json import Jsonb
from . import database as db
from .. import config


class SessionBusy(ValueError):
    pass


def create(c, deadline, *, retained=False):
    return c.execute(
        "INSERT INTO agent_sessions(deadline,retained) VALUES(%s,%s) RETURNING *",
        (deadline, retained),
    ).fetchone()


def claim(c, session_id):
    row = c.execute(
        """UPDATE agent_sessions SET lease=%s,lease_until=LEAST(deadline,now()+interval '300 seconds')
        WHERE id=%s AND delivered IS NULL AND (deadline IS NULL OR deadline>now())
          AND (lease IS NULL OR lease_until<=now()) RETURNING *""",
        (str(uuid4()), session_id),
    ).fetchone()
    if row is None:
        raise SessionBusy("Session is busy or no longer executable")
    return row


def owned(c, session):
    row = c.execute(
        """SELECT id FROM agent_sessions WHERE id=%s AND activation=%s AND lease=%s
        AND lease_until>now() AND (deadline IS NULL OR deadline>now()) AND delivered IS NULL FOR UPDATE""",
        (session["id"], session["activation"], session["lease"]),
    ).fetchone()
    if row is None:
        raise SessionBusy("Session ownership expired")
    return row


def save(session, state, extra=None):
    with db.connect() as c:
        owned(c, session)
        c.execute(
            """UPDATE agent_sessions SET history=%s,changed=clock_timestamp(),
            lease_until=LEAST(deadline,now()+interval '300 seconds') WHERE id=%s""",
            (Jsonb(state), session["id"]),
        )
        if extra:
            extra(c)


def acknowledge(c, session):
    owned(c, session)
    c.execute(
        """UPDATE agent_sessions SET delivered=clock_timestamp(),lease=NULL,lease_until=NULL,
        changed=clock_timestamp() WHERE id=%s""",
        (session["id"],),
    )


def next_activation(c, session_id, deadline):
    """Start another request only after the retained session's prior result was consumed."""
    row = c.execute(
        """UPDATE agent_sessions SET activation=gen_random_uuid(),deadline=%s,
        history=jsonb_build_object('messages',COALESCE(history->'messages','[]'::jsonb),'summary',COALESCE(history->>'summary',''),'covered',COALESCE((history->>'covered')::int,0)),
        delivered=NULL,lease=NULL,lease_until=NULL,changed=clock_timestamp()
        WHERE id=%s AND retained AND delivered IS NOT NULL RETURNING *""",
        (deadline, session_id),
    ).fetchone()
    if row is None:
        raise SessionBusy("Session must be retained and its previous result consumed")
    return row


def cleanup():
    """Bound each sweep; retained sessions are never removed by temporary cleanup."""
    retention = max(0, int(config.get("AGENT_FAILED_RETENTION_SECONDS", "86400")))
    with db.connect() as c:
        if not c.execute("SELECT pg_try_advisory_xact_lock(730513) ok").fetchone()[
            "ok"
        ]:
            return 0
        c.execute("""WITH expired AS (
          SELECT id FROM agent_sessions WHERE deadline<=now()
            AND delivered IS NULL AND (lease IS NULL OR lease_until<=now())
          ORDER BY deadline LIMIT 100 FOR UPDATE SKIP LOCKED)
          UPDATE agent_sessions s SET history=CASE WHEN s.retained THEN s.history || '{"status":"failed","reply":null}'::jsonb ELSE '{"status":"failed"}'::jsonb END,delivered=now(),
            lease=NULL,lease_until=NULL,changed=clock_timestamp()
          FROM expired e WHERE s.id=e.id""")
        return c.execute(
            """WITH obsolete AS (
          SELECT id FROM agent_sessions WHERE NOT retained AND delivered IS NOT NULL
            AND (lease IS NULL OR lease_until<=now())
            AND (history->>'status'='complete' OR delivered<=now()-%s*interval '1 second')
          ORDER BY delivered LIMIT 100 FOR UPDATE SKIP LOCKED)
          DELETE FROM agent_sessions s USING obsolete o WHERE s.id=o.id""",
            (retention,),
        ).rowcount
