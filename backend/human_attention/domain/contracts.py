from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import StrEnum
from typing import Annotated, Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SourceKind(StrEnum):
    GITHUB = "github"
    ARXIV = "arxiv"
    TIMELINE = "wallpaper"
    RSS = "rss"
    GOOGLE_NEWS = "google_news"
    TELEGRAM = "telegram"
    REDDIT = "reddit"
    X = "x"
    HACKER_NEWS = "hacker_news"


class SourceConfig(BaseModel):
    enabled: bool = True
    topics: str = ""
    name: str = ""
    url: str = ""
    category_how: str = ""
    query_mode: str = "auto"
    trending: bool = False
    trending_period: str = "daily"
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

    @field_validator("published", mode="before")
    @classmethod
    def source_timestamp(cls, value):
        if not isinstance(value, str):
            return None
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return stamp.astimezone(timezone.utc).isoformat() if stamp.tzinfo else None
        except ValueError:
            return None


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
    rating: int | None = Field(default=None, ge=0, le=5)


class Settings(BaseModel):
    enabled: bool
    topics: str = Field(default="", max_length=300)
    category_how: str = ""
    query_mode: Literal["auto", "categories", "keywords"] = "auto"
    trending: bool = False
    trending_period: Literal["daily", "weekly", "monthly"] = "daily"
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
    source: str | None = None


class CollectionSettings(BaseModel):
    revision: int = Field(ge=1)
    daily_limit: int = Field(ge=0, le=100000)
    manual_batch: int = Field(ge=0, le=100000)
    weights: dict[str, Annotated[int, Field(ge=1, le=1000)]] = Field(
        default_factory=dict
    )


class FeedFilter(BaseModel):
    sources: list[SourceKind] = Field(default_factory=list)
    minimum: int = Field(default=0, ge=0, le=100)
    unscored: bool = True
    rating: int = Field(default=0, ge=0, le=5)

    def matches(self, row):
        quality = (row.get("evaluation") or {}).get("quality")
        return (
            (not self.sources or row.get("source_kind") in self.sources)
            and (self.unscored if quality is None else quality >= self.minimum)
            and (row.get("rating") is None or row["rating"] >= self.rating)
        )


class SearchRequest(BaseModel):
    query: str = Field(default="", max_length=200, examples=["neural network"])
    filters: FeedFilter = Field(default_factory=FeedFilter)
    saved: bool = False
    cursor: str | None = None


class ChatTitle(BaseModel):
    model_config = {"str_strip_whitespace": True}

    title: str = Field(min_length=1, max_length=120)


class ChatMessage(BaseModel):
    model_config = {"str_strip_whitespace": True}

    request_id: UUID
    text: str = Field(min_length=1)
    references: list[str] = Field(default_factory=list)
