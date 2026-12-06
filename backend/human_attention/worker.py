from concurrent.futures import ThreadPoolExecutor
import logging
import time
from datetime import datetime, timezone
from .persistence import database
from .application import evaluation
from .adapters import sources


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    database.initialize()
    import argparse
    from .application import collection

    parser = argparse.ArgumentParser()
    parser.add_argument("--role", choices=["collection", "ai"], default="collection")
    role = parser.parse_args().role
    previous = datetime.now(timezone.utc)
    if role == "ai":
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(ai_loop, ("quality", "summary")))
        return
    with sources.client() as h:
        while True:
            now = datetime.now(timezone.utc)
            collection.schedule(previous, now)
            previous = now
            worked = collection.collect_once(h)
            time.sleep(3 if worked else 5)


def ai_loop(task):
    with sources.client() as h:
        while True:
            worked = evaluation.evaluate_once(h, task)
            time.sleep(3 if worked else 5)


if __name__ == "__main__":
    main()
