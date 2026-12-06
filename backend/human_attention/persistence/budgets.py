"""Shared provider settings, daily usage, and immutable run allocation inputs."""

from psycopg.types.json import Jsonb

from .. import config
from ..domain.budgets import distribute
from ..domain.contracts import ApplicationError, SourceKind
from . import database as db


def initialize(c):
    for kind in SourceKind:
        c.execute(
            """INSERT INTO provider_budgets(kind,daily_limit,manual_batch,default_weight)
            VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (kind, max(0, int(config.get("INITIAL_DAILY_PROVIDER_LIMIT", "100"))),
             max(0, int(config.get("INITIAL_MANUAL_PROVIDER_BATCH", "10"))),
             max(1, int(config.get("INITIAL_SUBSCRIPTION_WEIGHT", "1")))),
        )


def list_settings(day):
    with db.connect() as c:
        rows = c.execute("SELECT * FROM provider_budgets ORDER BY kind").fetchall()
        for row in rows:
            subscriptions = c.execute(
                """SELECT id,config FROM sources WHERE kind=%s
                AND NOT COALESCE((config->>'removed')::boolean,false) ORDER BY id""",
                (row["kind"],),
            ).fetchall()
            row["subscriptions"] = [
                {"id": s["id"], "name": s["config"].get("name") or s["id"],
                 "enabled": s["config"]["enabled"],
                 "weight": row["weights"].get(s["id"], row["default_weight"])}
                for s in subscriptions
            ]
            row["scheduled_used"] = c.execute(
                """SELECT COALESCE(sum(r.collected),0) n FROM collection_runs r
                JOIN sources s ON s.id=r.source WHERE s.kind=%s AND r.day=%s
                AND r.kind='scheduled'""", (row["kind"], day)
            ).fetchone()["n"]
        return rows


def save(kind, body):
    with db.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        current = c.execute("SELECT * FROM provider_budgets WHERE kind=%s", (kind,)).fetchone()
        if not current:
            raise ApplicationError(404, "Unknown provider")
        if current["revision"] != body.revision:
            raise ApplicationError(409, "Collection settings changed on another client. Reload and try again.")
        available = {s["id"] for s in c.execute(
            """SELECT id FROM sources WHERE kind=%s
            AND NOT COALESCE((config->>'removed')::boolean,false)""", (kind,)
        )}
        if not body.weights.keys() <= available:
            raise ApplicationError(409, "Subscriptions changed. Reload and try again.")
        c.execute(
            """UPDATE provider_budgets SET daily_limit=%s,manual_batch=%s,
            weights=%s,revision=revision+1 WHERE kind=%s""",
            (body.daily_limit, body.manual_batch, Jsonb(body.weights), kind),
        )
    return {"ok": True}


def allocate(c, request, trigger, day, fraction, source=None):
    rows = c.execute("SELECT * FROM provider_budgets ORDER BY kind").fetchall()
    allocations = {}
    for row in rows:
        enabled = c.execute(
            """SELECT id FROM sources WHERE kind=%s AND (config->>'enabled')::boolean
            AND (%s::text IS NULL OR id=%s) ORDER BY id""", (row["kind"], source, source)
        ).fetchall()
        if not enabled:
            continue
        weights = {s["id"]: row["weights"].get(s["id"], row["default_weight"]) for s in enabled}
        prior = {s["source"]: s["n"] for s in c.execute(
            """SELECT r.source,sum(r.collected)::int n FROM collection_runs r
            JOIN sources s ON s.id=r.source WHERE s.kind=%s AND r.day=%s AND r.kind=%s
            GROUP BY r.source""", (row["kind"], day, trigger)
        )}
        total = row["manual_batch"] if trigger == "manual" else max(
            0, row["daily_limit"] * fraction[0] // fraction[1] - sum(prior.values())
        )
        c.execute(
            """INSERT INTO collection_allocations(request,provider,budget,weights,prior)
            VALUES(%s,%s,%s,%s,%s)""",
            (request, row["kind"], total, Jsonb(weights), Jsonb(prior)),
        )
        allocations.update(distribute(total, weights, prior, str(day)))
    return allocations


def redistribute(c, day):
    from .collection import request_limit

    pools = c.execute(
        """SELECT a.* FROM collection_allocations a JOIN pipeline_runs p USING(request)
        JOIN collection_requests q USING(request) WHERE NOT p.done AND p.deadline>now() AND q.day=%s""", (day,)
    ).fetchall()
    for pool in pools:
        rows = c.execute(
            """SELECT r.*,s.config,b.staged,b.exhausted FROM collection_runs r
            JOIN sources s ON s.id=r.source LEFT JOIN source_buffers b ON b.source=r.source
            WHERE r.request=%s AND s.kind=%s""", (pool["request"], pool["provider"])
        ).fetchall()
        eligible = [r for r in rows if r["state"] in ("pending", "complete")
                    and r["config"]["enabled"]
                    and (r["staged"] or r["calls"] == 0 or
                         (not r["exhausted"] and r["calls"] < request_limit(pool["provider"])))]
        reserved = sum(max(0, r["budget"] - r["collected"]) for r in rows if r["state"] == "pending")
        spare = pool["budget"] - sum(r["collected"] for r in rows) - reserved
        if spare <= 0 or not eligible:
            continue
        weights = {r["source"]: pool["weights"][r["source"]] for r in eligible}
        spent = {r["source"]: pool["prior"].get(r["source"], 0) +
                 (r["budget"] if r["state"] == "pending" else r["collected"]) for r in eligible}
        for source, extra in distribute(spare, weights, spent, str(day)).items():
            if extra:
                c.execute(
                    """UPDATE collection_runs SET budget=GREATEST(budget,collected)+%s,
                    state='pending' WHERE request=%s AND source=%s""",
                    (extra, pool["request"], source),
                )
