"""The single source registration point; collection depends on SourceAdapter."""

from dataclasses import dataclass
from typing import Callable

from ...domain.contracts import (
    ContentItem,
    FetchResult,
    Source,
    SourceKind,
    SourceAdapter,
)
from . import (
    arxiv,
    github,
    rss,
    timeline,
    google_news,
    telegram,
    reddit,
    x,
    hacker_news,
)
from .catalog import choices as choices
from .common import (
    client as client,
    image_allowed as image_allowed,
    image_exclusions as image_exclusions,
    item as item,
    omit_denied_previews as omit_denied_previews,
)


@dataclass(frozen=True)
class Adapter:
    parse: Callable
    capabilities: tuple[str, ...]

    def fetch(
        self, source: Source, operation: str, cursor: dict | None, client
    ) -> FetchResult:
        if operation not in self.capabilities:
            raise ValueError("Unsupported source operation")
        rows, next_cursor, exhausted, *diagnostics = self.parse(
            source.id,
            operation,
            source.config.model_dump(),
            cursor,
            source.device,
            client,
        )
        return FetchResult(
            [ContentItem.model_validate(row) for row in rows],
            next_cursor,
            exhausted,
            diagnostics[0] if diagnostics else [],
        )


REGISTRY: dict[SourceKind, SourceAdapter] = {
    SourceKind.GITHUB: Adapter(github.fetch, ("latest", "history", "search")),
    SourceKind.ARXIV: Adapter(arxiv.fetch, ("latest", "history", "search")),
    SourceKind.TIMELINE: Adapter(timeline.fetch, ("random",)),
    SourceKind.RSS: Adapter(rss.fetch, ("latest", "history")),
    SourceKind.GOOGLE_NEWS: Adapter(google_news.fetch, ("latest", "history")),
    SourceKind.TELEGRAM: Adapter(telegram.fetch, ("latest", "history")),
    SourceKind.REDDIT: Adapter(reddit.fetch, ("latest", "history")),
    SourceKind.X: Adapter(x.fetch, ("latest", "history")),
    SourceKind.HACKER_NEWS: Adapter(hacker_news.fetch, ("latest", "history")),
}


def fetch(source: Source, cursor: dict | None, client) -> FetchResult:
    adapter = REGISTRY[source.kind]
    operation = "random" if "random" in adapter.capabilities else "history"
    return adapter.fetch(source, operation, cursor, client)
