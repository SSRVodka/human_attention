from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Event
import argparse
import logging
import signal

from .persistence import database, agent_sessions
from . import config
from time import monotonic
from .application import evaluation, collection, search, chat
from .adapters import sources, search as engine
from .observability import configure, event, failure, recovered

log = logging.getLogger("human_attention.worker")
stop = Event()


def main():
    configure()
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--role", choices=["collection", "ai", "search"], default="collection"
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="Rebuild the search index from stored items",
    )
    args = parser.parse_args()
    if args.rebuild and args.role != "search":
        parser.error("--rebuild requires --role search")
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    database.initialize()
    event(log, "worker_started", role=args.role)
    try:
        if args.role == "ai":
            lanes = ["quality", "summary"] + ["chat"] * max(
                1, int(config.get("CHAT_WORKERS", "2"))
            )
            with ThreadPoolExecutor(max_workers=len(lanes)) as pool:
                list(pool.map(ai_loop, lanes))
        elif args.role == "search":
            with engine.client() as h:
                rebuild = args.rebuild
                while not stop.is_set():
                    worked = False
                    try:
                        worked = search.sync_once(h, rebuild)
                        if worked is not None:
                            rebuild = False
                        recovered(log, "indexing_failed")
                        if args.rebuild and worked is False:
                            event(log, "search_rebuild_completed")
                            return
                    except Exception as exc:
                        failure(log, "indexing_failed", exc, retry_seconds=5)
                    stop.wait(1 if worked else 5)
        else:
            previous = datetime.now(timezone.utc)
            with sources.client() as h:
                while not stop.is_set():
                    try:
                        now = datetime.now(timezone.utc)
                        collection.schedule(previous, now)
                        previous = now
                        worked = collection.collect_once(h)
                        recovered(log, "collection_worker_failed")
                    except Exception as exc:
                        failure(log, "collection_worker_failed", exc, retry_seconds=5)
                        worked = False
                    stop.wait(3 if worked else 5)
    finally:
        event(log, "worker_stopped", role=args.role)


def ai_loop(task):
    next_cleanup = 0
    with sources.client() as h:
        while not stop.is_set():
            try:
                if task == "summary" and monotonic() >= next_cleanup:
                    agent_sessions.cleanup()
                    next_cleanup = monotonic() + max(
                        1, int(config.get("AGENT_CLEANUP_SECONDS", "600"))
                    )
                worked = (
                    chat.run_once(h, stop)
                    if task == "chat"
                    else evaluation.evaluate_once(h, task)
                )
                recovered(log, "ai_worker_failed", task=task)
            except Exception as exc:
                failure(log, "ai_worker_failed", exc, task=task, retry_seconds=5)
                worked = False
            stop.wait(
                (0.2 if worked else 0.5) if task == "chat" else (3 if worked else 5)
            )


if __name__ == "__main__":
    main()
