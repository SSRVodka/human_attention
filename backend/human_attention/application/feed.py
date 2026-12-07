from ..persistence import feed as store
from ..adapters import ai, sources


def page(cursor=None, start_day=None, minimum=0, unscored=True, filters=None):
    from ..domain.contracts import ApplicationError

    try:
        store.validate_scope(start_day, minimum, unscored)
    except (ValueError, TypeError):
        raise ApplicationError(400, "Invalid feed date or quality filter")
    return store.page(
        cursor,
        ai.identity(),
        sources.image_exclusions(),
        start_day,
        minimum,
        unscored,
        filters,
    )


def timeline(minimum=0, unscored=True, filters=None):
    return store.timeline(sources.image_exclusions(), minimum, unscored, filters)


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


def saved(filters=None):
    return store.saved(filters)


def export_ratings():
    from ..persistence.pipeline import export_ratings as export

    return export()
