from ..persistence import feed as store
from ..adapters import ai, sources


def page(cursor=None):
    return store.page(
        cursor,
        ai.identity(),
        sources.image_exclusions(),
    )


def updates(since):
    return store.updates(
        since,
        ai.identity(),
        sources.image_exclusions(),
    )


def feedback(item, body):
    if body.rating is not None:
        from ..persistence.pipeline import rating

        return rating(item, body.rating)
    return store.feedback(item, body.saved, body.disliked, body.viewed)


def saved():
    return store.saved()


def export_ratings():
    from ..persistence.pipeline import export_ratings as export

    return export()
