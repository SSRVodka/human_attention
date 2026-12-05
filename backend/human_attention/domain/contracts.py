from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field


class SourceKind(StrEnum):
    GITHUB = "github"
    ARXIV = "arxiv"
    TIMELINE = "wallpaper"
    RSS = "rss"
    GOOGLE_NEWS = "google_news"
    TELEGRAM = "telegram"
    REDDIT = "reddit"
    X = "x"


class SourceConfig(BaseModel):
    enabled: bool = True
    topics: str = ""
    name: str = ""
    url: str = ""
    category_how: str = ""
    query_mode: str = "auto"
    image_api: int = 3
    interval: int = 1800
    removed: bool = False
    target: str = ""
    mode: str = "account"
    language: str = "en"
    country: str = "US"
    sort: str = "new"
    time_filter: str = "day"


class Source(BaseModel):
    id: str
    kind: SourceKind
    config: SourceConfig
    version: int = 1
    device: str = ""


class ContentItem(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    source: str
    kind: str
    title: str
    url: str
    text: str = ""
    author: str = ""
    published: str | None = None


@dataclass
class FetchResult:
    items: list[ContentItem]
    cursor: dict | None
    exhausted: bool
    diagnostics: list[str] = field(default_factory=list)


@dataclass
class CollectionRun:
    id: int
    source: Source
    day: date
    token: str
    cursor: dict | None
    staged: list[dict[str, Any]]
    exhausted: bool
    fetch: bool
    attempts: int


class SourceAdapter(Protocol):
    capabilities: tuple[str, ...]

    def fetch(
        self, source: Source, operation: str, cursor: dict | None, client: Any
    ) -> FetchResult: ...


class Decision(BaseModel):
    relevance: float = Field(ge=0, le=1)
    labels: list[str] = Field(default_factory=list)
    explanation: str | None = None


class EvaluationResult(Decision):
    truncated: bool = False
    provider_result: dict | None = None


class ApplicationError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message
        super().__init__(message)


from typing import Literal
from uuid import UUID


class Feedback(BaseModel):
    saved: bool | None = None
    disliked: bool | None = None
    viewed: bool = False


class Settings(BaseModel):
    enabled: bool
    topics: str = Field(default="", max_length=300)
    category_how: str = ""
    query_mode: Literal["auto", "categories", "keywords"] = "auto"
    image_api: int = 3
    interval: int = Field(ge=60, le=86400)
    account_id: str | None = None


class Subscription(BaseModel):
    kind: SourceKind = SourceKind.RSS
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(default="", max_length=2048)
    enabled: bool = True
    topics: str = Field(default="", max_length=300)
    target: str = Field(default="", max_length=300)
    mode: Literal["account", "search", "subreddit", "user"] = "account"
    language: str = "en"
    country: str = "US"
    sort: Literal["new", "hot", "top", "controversial"] = "new"
    time_filter: Literal["hour", "day", "week", "month", "year", "all"] = "day"


class ProviderSettings(BaseModel):
    enabled: bool


class Refresh(BaseModel):
    request_id: UUID
