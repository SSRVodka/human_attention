from .. import config as runtime
from ..persistence import feed as store
from ..adapters import ai, sources


def page(cursor=None):
    return store.page(
        cursor,
        ai.identity(),
        float(runtime.get("AI_THRESHOLD", ".5")),
        sources.image_exclusions(),
    )


def updates(since):
    return store.updates(
        since,
        ai.identity(),
        float(runtime.get("AI_THRESHOLD", ".5")),
        sources.image_exclusions(),
    )


def feedback(item, body):
    return store.feedback(item, body.saved, body.disliked, body.viewed)


def saved():
    return store.saved()
