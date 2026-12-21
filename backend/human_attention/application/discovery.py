from contextlib import nullcontext
import logging
import time
from ..adapters import sources
from ..observability import event, failure, recovered

import hashlib
import json
from datetime import datetime
from email.utils import parsedate_to_datetime

from .. import config
from ..adapters.ai.general import activate
from ..adapters.ai.agent import History
from ..adapters import tools
from ..domain.identity import canonical
from ..domain.pipeline import fresh, quality_score
from ..persistence import discovery, agent_sessions


log = logging.getLogger(__name__)


def discover_once(h=None):
    row = discovery.claim()
    if row is None:
        return False
    start = time.monotonic()
    context = row["context"]
    task = context["tasks"]["discovery"]
    evidence = row["evidence"]
    session = row["session"]
    history = History.restore(
        session["history"],
        retained=session["retained"],
        checkpoint=lambda state: agent_sessions.save(
            session, state, lambda c: discovery.save_evidence(c, row, evidence)
        ),
    )
    outcome, admitted = "failed", 0
    try:
        seeds = [
            {
                "title": r["data"]["title"],
                "url": r["data"].get("url", ""),
                "external": r["data"].get("external", ""),
                "summary": r["result"].get("summary"),
                "interests": r["config"].get("topics", ""),
            }
            for r in row["seeds"]
        ]
        messages = [
            {
                "role": "system",
                "content": task["prompt"] + "\n" + task.get("skill", ""),
            },
            {"role": "user", "content": json.dumps(seeds, ensure_ascii=False)},
        ]

        def collect_evidence(name, result):
            nonlocal evidence
            additions = tools.evidence(result)
            for entry in additions:
                entry["tool"] = name
                entry["text"] = str(entry["text"])[:4000]
            evidence = (evidence + additions)[:90]
            return additions

        with nullcontext(h) if h is not None else sources.client() as h:
            message = activate(
                h,
                context,
                messages,
                task="discovery",
                kinds=row["kinds"],
                history=history,
                deadline=row["deadline"].timestamp() if row["deadline"] else None,
                transform=collect_evidence,
                activation_id=str(session["activation"]),
                session_id=session["id"],
            )
        available = {canonical(e["url"]): e for e in evidence}
        accepted = []
        for candidate in json.loads(message.get("content") or "{}").get("items", []):
            try:
                url = canonical(candidate["url"])
                source = available.get(url)
                score = quality_score(candidate["quality"])
                category = candidate["category"]
                if (
                    not source
                    or category not in ("news", "literature", "projects")
                    or score < context["search_threshold"]
                ):
                    continue
                stamp = source.get("published")
                if stamp:
                    try:
                        try:
                            dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                        except ValueError:
                            dt = parsedate_to_datetime(stamp)
                        stamp = dt.isoformat() if dt.tzinfo else None
                    except (ValueError, TypeError):
                        stamp = None
                item = {
                    "url": url,
                    "title": source.get("title") or candidate["title"],
                    "text": source.get("text") or candidate.get("text", ""),
                    "published": stamp,
                    "category": category,
                    "quality": score,
                    "source_name": "AI discovery",
                    "kind": "article",
                    "author": "",
                    "provenance": {"tool": source["tool"], "url": url},
                    "external": hashlib.sha256(url.encode()).hexdigest(),
                }
                kind = {"news": "rss", "literature": "arxiv", "projects": "github"}[
                    category
                ]
                if fresh(
                    item,
                    kind,
                    int(config.get("NEWS_MAX_AGE_DAYS", "7")),
                    config.get("NEWS_ALLOW_UNDATED", "true").lower() == "true",
                ):
                    accepted.append(item)
            except (KeyError, ValueError, TypeError):
                continue
        discovery.finish(row, items=accepted)
        outcome, admitted = "completed", len(accepted)
        recovered(log, "discovery_failed")
    except Exception as exc:
        outcome = "failed"
        failure(log, "discovery_failed", exc, request_id=row["request"])
        discovery.finish(row, error=type(exc).__name__ + "; discovery stopped")
    event(
        log,
        "discovery_step_finished",
        request_id=row["request"],
        calls=history.calls,
        outcome=outcome,
        admitted=admitted,
        elapsed_ms=round((time.monotonic() - start) * 1000),
    )
    return True
