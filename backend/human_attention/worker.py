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
    with sources.client() as h:
        while True:
            now = datetime.now(timezone.utc)
            if role == "collection":
                collection.schedule(previous, now)
                previous = now
                worked = collection.collect_once(h)
            else:
                worked = evaluation.evaluate_once(h)
            time.sleep(3 if worked else 5)


if __name__ == "__main__":
    main()
