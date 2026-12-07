"""Public read-response schemas; source-specific item fields remain extensible."""

from pydantic import BaseModel, ConfigDict, Field


class Evaluation(BaseModel):
    model_config = ConfigDict(extra="allow")
    quality: float | None = Field(default=None, ge=0, le=100)
    summary: list[str] = Field(default_factory=list)


class Card(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str = Field(
        description="Stable opaque item identity; URL-encode in item routes.",
        examples=["github:owner/repository"],
    )
    source: str = Field(description="Subscription ID, distinct from the provider kind.")
    source_kind: str
    kind: str
    title: str = Field(examples=["Example repository"])
    url: str = Field(examples=["https://github.com/owner/repository"])
    text: str = ""
    author: str = ""
    published: str | None = Field(
        default=None,
        description="Source publication time in UTC, or null when unknown.",
    )
    collection_day: str | None = Field(
        default=None, description="First admission date in the server time zone."
    )
    evaluation: Evaluation | None = None
    rating: int | None = Field(
        default=None,
        ge=0,
        le=5,
        description="Null is unrated; zero is an explicit rating.",
    )
    saved: bool
    disliked: bool
    viewed: bool
    legacy: bool
    can_analyze: bool
    category: str
    analysis_state: str | None = None
    batch: int | None = None
    refresh_id: str | None = None


class Activity(BaseModel):
    busy: bool
    phase: str = Field(
        description="Current activity: idle, collecting, analyzing, or discovering."
    )


class Updates(BaseModel):
    items: list[Card]
    watermark: str = Field(
        description="Server timestamp to pass as since on the next update poll.",
        examples=["2026-12-07T08:00:00+00:00"],
    )
    activity: Activity
    day: str = Field(description="Current date in the server collection time zone.")


class FeedPage(Updates):
    cursor: str = Field(
        description="Opaque continuation cursor, valid for 24 hours. Reuse unchanged."
    )
    exhausted: bool
    ai: str


class Timeline(BaseModel):
    days: list[str] = Field(
        description="Eligible collection dates, newest first; earlier represents undated entries."
    )


class SavedItems(BaseModel):
    items: list[Card]


class SearchHit(Card):
    excerpt: str = Field(
        description="Plain text; U+E000 and U+E001 mark matching spans. Never HTML."
    )


class SearchPage(BaseModel):
    items: list[SearchHit]
    cursor: str | None = Field(
        description="Opaque continuation cursor; null ends the one-hour result session."
    )
    capped: bool = Field(
        description="The 1,000-position window was reached; narrow the query."
    )
    window_count: int | None = Field(
        default=None,
        description="Captured result positions, not the total match count. Omitted for an empty query.",
    )
    indexing: bool = Field(
        description="Committed changes are still waiting to reach the search index."
    )


class Error(BaseModel):
    detail: str
    request_id: str | None = None
