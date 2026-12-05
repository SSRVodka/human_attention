from .. import config as runtime
from uuid import uuid4
from psycopg.types.json import Jsonb
from . import database as db, identity
from ..domain.contracts import ApplicationError
from ..domain.providers import NAMES


def get(source):
    with db.connect() as c:
        row = c.execute(
            "SELECT * FROM sources WHERE id=%s AND NOT COALESCE((config->>'removed')::boolean,false)",
            (source,),
        ).fetchone()
        if not row:
            raise ApplicationError(404, "Source not found")
        return row


def save(config, source=None, kind="rss"):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        if kind in NAMES:
            provider = c.execute(
                "SELECT enabled FROM providers WHERE kind=%s", (kind,)
            ).fetchone()
            config["subscription_enabled"] = config["enabled"]
            config["enabled"] = bool(
                provider
                and provider["enabled"]
                and config["enabled"]
                and not runtime.provider_unavailable(kind)
            )
        if (
            kind == "rss"
            and c.execute(
                "SELECT 1 FROM sources WHERE id<>%s AND kind='rss' AND config->>'url'=%s AND NOT COALESCE((config->>'removed')::boolean,false)",
                (source or "", config["url"]),
            ).fetchone()
        ):
            raise ApplicationError(409, "This feed is already subscribed")
        if source is None:
            source = kind + "_" + uuid4().hex
            c.execute(
                "INSERT INTO sources(id,kind,config) VALUES(%s,%s,%s)",
                (source, kind, Jsonb(config)),
            )
        else:
            previous = c.execute(
                "SELECT * FROM sources WHERE id=%s AND kind=%s FOR UPDATE",
                (source, kind),
            ).fetchone()
            if not previous or previous["config"].get("removed"):
                raise ApplicationError(404, "Source not found")
            changed = any(
                previous["config"].get(k, "") != config.get(k, "")
                for k in (
                    "url",
                    "topics",
                    "category_how",
                    "query_mode",
                    "target",
                    "mode",
                    "language",
                    "country",
                    "sort",
                    "time_filter",
                )
            )
            c.execute(
                "UPDATE sources SET config=%s,version=version+%s,error=NULL WHERE id=%s",
                (
                    Jsonb(config),
                    int(
                        changed
                        or previous["config"].get("enabled") != config["enabled"]
                    ),
                    source,
                ),
            )
            if changed:
                c.execute("DELETE FROM source_buffers WHERE source=%s", (source,))
                c.execute(
                    "UPDATE items SET profile=profile+1 WHERE source=%s", (source,)
                )
            if kind in NAMES:
                c.execute(
                    "UPDATE items SET data=jsonb_set(data,'{source_name}',%s) WHERE source=%s",
                    (Jsonb(config["name"]), source),
                )
            identity.reassign(c)
    return {"id": source, "ok": True}


def remove(source):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        if not c.execute(
            'UPDATE sources SET config=config || \'{"enabled":false,"removed":true}\'::jsonb WHERE id=%s AND kind=ANY(%s) RETURNING id',
            (source, list(NAMES)),
        ).fetchone():
            raise ApplicationError(404, "Subscription not found")
        c.execute("DELETE FROM source_buffers WHERE source=%s", (source,))
        identity.reassign(c)
    return {"ok": True}


def status(model):
    with db.connect() as c:
        rows = c.execute(
            "SELECT id,kind,config,success,error FROM sources WHERE NOT COALESCE((config->>'removed')::boolean,false) ORDER BY id"
        ).fetchall()
        for row in rows:
            row["jobs"] = c.execute(
                "SELECT kind AS operation,due,attempts,state FROM collection_runs WHERE source=%s ORDER BY id DESC LIMIT 3",
                (row["id"],),
            ).fetchall()
            row["count"] = c.execute(
                "SELECT count(DISTINCT item) n FROM item_origins WHERE source=%s",
                (row["id"],),
            ).fetchone()["n"]
        pending = c.execute(
            """SELECT count(*) n FROM evaluations e JOIN items i ON i.id=e.item
          JOIN sources s ON s.id=e.source WHERE e.model=%s AND e.result IS NULL AND e.hash=i.hash
          AND e.profile=s.version AND (s.config->>'enabled')::boolean""",
            (model,),
        ).fetchone()["n"]
        return {"sources": rows, "ai": model, "pending_evaluations": pending}


def providers():
    with db.connect() as c:
        return c.execute("SELECT kind,enabled FROM providers ORDER BY kind").fetchall()


def synchronize(c, kind):
    """Materialize effective enablement so every consumer sees the same policy."""
    c.execute(
        """UPDATE sources s SET config=s.config || jsonb_build_object(
          'subscription_enabled',COALESCE((s.config->>'subscription_enabled')::boolean,(s.config->>'enabled')::boolean),
          'enabled',p.enabled AND %s AND NOT COALESCE((s.config->>'removed')::boolean,false)
            AND COALESCE((s.config->>'subscription_enabled')::boolean,(s.config->>'enabled')::boolean)),
          version=s.version+CASE WHEN (s.config->>'enabled')::boolean IS DISTINCT FROM
            (p.enabled AND %s AND NOT COALESCE((s.config->>'removed')::boolean,false)
             AND COALESCE((s.config->>'subscription_enabled')::boolean,(s.config->>'enabled')::boolean)) THEN 1 ELSE 0 END
          FROM providers p WHERE s.kind=p.kind AND p.kind=%s""",
        (
            not runtime.provider_unavailable(kind),
            not runtime.provider_unavailable(kind),
            kind,
        ),
    )


def set_provider(kind, enabled):
    if kind not in NAMES:
        raise ApplicationError(404, "Provider not found")
    if enabled and runtime.provider_unavailable(kind):
        raise ApplicationError(400, runtime.provider_unavailable(kind))
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        c.execute("UPDATE providers SET enabled=%s WHERE kind=%s", (enabled, kind))
        synchronize(c, kind)
        identity.reassign(c)
    return {"ok": True}
