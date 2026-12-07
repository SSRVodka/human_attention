import logging
import time
from ..observability import event, failure, recovered

import hashlib
import json
from datetime import datetime
from email.utils import parsedate_to_datetime

from .. import config
from ..adapters.ai.general import chat
from ..adapters import tools
from ..domain.identity import canonical
from ..domain.pipeline import fresh, quality_score
from ..persistence import discovery


log = logging.getLogger(__name__)


def discover_once(h):
    row = discovery.claim()
    if row is None:
        return False
    start = time.monotonic()
    context = row["context"]
    task = context["tasks"]["discovery"]
    messages, evidence = row["transcript"], row["evidence"]
    outcome, admitted = "continued", 0
    try:
        if not messages:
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
                {
                    "role": "user",
                    "content": json.dumps(seeds, ensure_ascii=False)[:20000],
                },
                {
                    "role": "user",
                    "content": f"This run allows at most {context['search_calls']} search calls across all tools. Use them selectively; stop early if further searches add little value.",
                },
            ]
        # Older queued jobs captured the task allowlist under "tools".
        definitions, routes = (
            tools.catalog(task.get("allow_tools", task.get("tools", [])), row["kinds"])
            if row["calls"] < context["search_calls"]
            else ([], {})
        )
        if not definitions and not evidence:
            discovery.finish(row, messages, evidence, items=[])
            event(
                log,
                "discovery_step_finished",
                request_id=row["request"],
                outcome="no_tools",
                admitted=0,
                calls=row["calls"],
                elapsed_ms=round((time.monotonic() - start) * 1000),
            )
            return True
        if not definitions:
            messages.append(
                {
                    "role": "user",
                    "content": 'Search is finished. Return the final JSON from existing evidence, or {"items":[]} if nothing qualifies.',
                }
            )
        message = chat(h, context, messages, definitions, task="discovery")
        calls = message.get("tool_calls", [])
        if calls and definitions:
            call = calls[0]
            function = call["function"]
            if function["name"] not in routes or not discovery.reserve_call(row):
                raise ValueError("Tool budget or permission denied")
            message["tool_calls"] = [call]
            messages.append(message)
            result = tools.invoke(
                routes[function["name"]], json.loads(function["arguments"]), h
            )
            additions = tools.evidence(result)
            for entry in additions:
                entry["tool"] = function["name"]
                entry["text"] = str(entry["text"])[:4000]
            evidence = (evidence + additions)[:90]
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(additions, ensure_ascii=False)[:16000],
                }
            )
            discovery.finish(row, messages, evidence)
        else:
            available = {canonical(e["url"]): e for e in evidence}
            accepted = []
            for candidate in json.loads(message.get("content") or "{}").get(
                "items", []
            ):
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
                                dt = datetime.fromisoformat(
                                    stamp.replace("Z", "+00:00")
                                )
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
            discovery.finish(row, messages, evidence, items=accepted)
            outcome, admitted = "completed", len(accepted)
        recovered(log, "discovery_failed")
    except Exception as exc:
        outcome = "failed"
        failure(log, "discovery_failed", exc, request_id=row["request"])
        discovery.finish(
            row, messages, evidence, error=type(exc).__name__ + "; discovery stopped"
        )
    event(
        log,
        "discovery_step_finished",
        request_id=row["request"],
        calls=row["calls"],
        outcome=outcome,
        admitted=admitted,
        elapsed_ms=round((time.monotonic() - start) * 1000),
    )
    return True
