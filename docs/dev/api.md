# HTTP API

The Flutter app and integrations use the same unversioned routes. FastAPI serves interactive documentation at `/docs`, a reference view at `/redoc`, and the machine-readable schema at `/openapi.json`.

## Compatibility and access

| Contract | Rule |
| --- | --- |
| Read surface | /feed, /timeline, /updates, /saved, /search |
| Schemas | responses.py defines responses; domain contracts define filters and search requests |
| Compatibility | Preserve field meanings/types, status codes, and cursors; optional fields may be added |
| Consumers | Ignore unknown fields; IDs/cursors are opaque, provider names/activity labels extensible |
| Breaking changes | Document a transition before removing old behavior |
| Access | Shared instance state; protect both read and mutation routes with the trusted network or authenticated reverse proxy |

The reverse proxy can restrict integrations to read routes. Provider credentials stay server-side; instance access does not distinguish individual viewers.

## Read routes

| Method and route | Input | Response and behavior |
| --- | --- | --- |
| `GET /feed` | Optional `cursor`, `start_day`, and filters below | Up to 20 cards, continuation cursor, `exhausted`, `watermark`, activity, current collection day, and AI identity. |
| `GET /timeline` | Filters | All eligible collection dates, newest first, with `earlier` for undated entries. Independent of feed pagination. |
| `GET /updates` | Required ISO timestamp `since` | Changed visible cards, new watermark, activity, and current collection day. Unpaginated and unfiltered. |
| `GET /saved` | Filters | All matching bookmarks, including bookmarks from disabled sources. Unpaginated. |
| `POST /search` | JSON `query`, `filters`, `saved`, or continuation `cursor` | Up to 20 result positions with excerpts, continuation cursor, indexing state, and result-window metadata. The POST only searches stored data. |

Read requests never authorize source collection, AI analysis, or thumbnail loading. Feed and search pagination may store query-session state. Media endpoints fetch lazily and are separate from these read routes.

| Filter | Default and meaning |
| --- | --- |
| sources | All providers; repeat GET parameters or supply a JSON array. Values are provider kinds, not subscription IDs |
| minimum | 0; minimum AI quality, range 0–100 |
| unscored | true; include missing AI scores |
| rating | 0; minimum user stars, range 0–5. Unrated items always pass |

```sh
curl --get "$API/feed" --data-urlencode 'sources=rss' --data-urlencode 'sources=github' --data-urlencode 'rating=3'
curl --get "$API/timeline" --data-urlencode 'sources=rss'
curl --get "$API/updates" --data-urlencode "since=$WATERMARK"
curl "$API/search" -H 'Content-Type: application/json' --data '{"query":"neural network","filters":{"sources":["arxiv"],"minimum":70,"unscored":true,"rating":3},"saved":false}'
curl "$API/search" -H 'Content-Type: application/json' --data '{"cursor":"OPAQUE_CURSOR_FROM_PREVIOUS_RESPONSE"}'
```

Set `API` to the instance URL. Forward any reverse-proxy authentication separately. Shell variables in these examples are placeholders, not server configuration keys.

## Cards

| Fields | Meaning |
| --- | --- |
| id, source, source_kind, kind | Stable item ID, subscription ID, provider kind, content kind |
| title, url, text | Source title, link, and full stored text |
| published, collection_day | Nullable source publication time; first-admission date in the server time zone |
| saved, viewed, disliked, rating | Feedback; disliked is retained for compatibility; null rating differs from zero |
| evaluation | Nullable analysis, including quality and summary sentences; additional fields may appear |
| analysis_state, can_analyze, legacy | Analysis state/capability and collection-day age |
| batch, refresh_id | Collection work associated with arrival |
| stars, language, image, original, image_provider | Optional provider-specific fields; preserve when storing complete responses |

Annotations and additional origins retain the item ID. Encode the entire ID as one URL component; IDs can contain slashes. Display missing publication times as unknown.

## Feed pagination and update polling

```mermaid
sequenceDiagram
    participant C as Consumer
    participant A as API
    C->>A: GET /feed with filters
    A-->>C: Cards, cursor, watermark
    opt Browse older content
        C->>A: GET /feed with returned cursor
        A-->>C: Next page, cursor, exhausted
    end
    loop While active, about every 10 seconds
        C->>A: GET /updates with last applied watermark
        A-->>C: Changed visible cards and new watermark
        C->>C: Upsert by ID, apply filters, then save watermark
    end
    Note over C,A: Re-read feed/Saved to reconcile removals
```

| Rule | Behavior |
| --- | --- |
| Feed cursor | Opaque; retains original filters/start day for 24 hours. Start without a cursor to change scope or recover from expiry. |
| Page replay | Preserves membership and overlays current annotations; newly ineligible items can disappear. |
| End of feed | exhausted describes the currently stored query; an empty page retains a retryable cursor. |
| Update boundary | Inclusive timestamps can repeat items; upsert by ID. Apply consumer filters locally. |
| Watermark | Advance only after applying the response; use the server value rather than the client clock. |

Updates return the current state of visible changed cards. There are no deletion records, delivery acknowledgements, retention offsets, or pages; old watermarks can produce large responses.

Re-read feed/Saved after reconnects, settings changes, removals, or feedback changes to reconcile membership. A separate content store needs a fresh paginated scan for reconciliation.

Delivery uses polling. [WebSub](https://www.w3.org/TR/websub/) is a separate hub-based subscription protocol with verification and callback delivery; it is not part of this API contract.

## Search sessions

The [search design](search.md) describes matching, ordering, and index synchronization. A query captures at most 1,000 matching IDs and excerpts for one hour. `window_count` counts captured positions, not all matches; `capped` indicates that the window filled. Empty queries return an empty result without `window_count`. A continuation cursor uses the original query scope; send a new request without it to change filters.

PostgreSQL rechecks eligibility on every page. Removed or newly filtered items can leave a short page, so follow the returned cursor rather than testing the item count. A null cursor ends the window. `indexing` indicates pending synchronization; rerun the query to include later arrivals or AI annotations.

Excerpts are plain text with `U+E000` and `U+E001` around matched spans. Parse these markers into styled text or strip them. Do not render excerpts as HTML.

## Errors

| Status | Meaning | Consumer action |
| --- | --- | --- |
| 400 | Invalid date/cursor or unsupported query length/term count | Correct input; treat cursors as opaque. |
| 410 | Feed/search session expired or missing | Start a fresh request without a cursor. |
| 422 | Request type, required field, enum, or range failed validation | Inspect the structured `detail` list. |
| 503 | Search engine unavailable | Retry later; stored feed browsing remains available. |
| 500 | Unexpected backend failure | Record the `X-Request-ID` header for troubleshooting. |

Application errors use `{"detail":"message"}`; unexpected errors also include `request_id`. Validation errors use FastAPI's structured `detail` list. Responses carry `X-Request-ID`. Retrying a read creates no collection request or model job, although retrying an initial feed/search request can create a new pagination session.

## Other application routes

OpenAPI also lists settings, subscriptions, refresh, feedback, analysis, ratings export, and media routes. Their inputs are described by the generated schema; the read contract above defines the integration surface.

Manual refresh uses a client-generated UUID `request_id`; reuse it when retrying `POST /refresh` after a network failure and inspect `GET /refresh/{request_id}` for progress. It consumes the separate manual allowance. `PUT /collection-settings/{kind}` requires the current revision and returns 409 for a stale edit. `POST /items/{id}/analysis` requests AI work; thumbnail and original routes may fetch upstream bytes.

These operations should be called deliberately, not as part of read polling.

## Conversations

Chat shares the configured backend and retained sessions across clients. One session permits one active activation; different sessions run independently within CHAT_WORKERS capacity. These endpoints use the same deployment access controls as the rest of the API.

| Method and path | Contract |
| --- | --- |
| GET /chat/status | enabled plus a configuration detail when unavailable |
| GET /chat/sessions | 50 sessions, newest first; pass opaque cursor as before |
| POST /chat/sessions | Create a retained conversation; returns id and title |
| GET /chat/sessions/{id} | Activation ID, status, current turn, partial progress, final reply, counters, and changed timestamp |
| PATCH /chat/sessions/{id} | Rename with title (1–120 characters) |
| DELETE /chat/sessions/{id} | Remove history and revoke worker ownership |
| GET /chat/sessions/{id}/messages | Up to 20 complete turns (40 display messages), oldest first within each page; pass the opaque returned cursor as before |
| POST /chat/sessions/{id}/messages | request_id (UUID), text, and references (card IDs); retries reuse the UUID; competing requests return 409 |
| POST /chat/sessions/{id}/stop | Stop the current activation and revoke its ownership |
| GET /chat/sessions/{id}/events | SSE snapshots of persisted state; replace by activation/status rather than appending text; deleted event ends a removed session |

Each row has a stable `position` and `message`. Assistant display messages add `_activity`, `_status`, and optional `_error`; `_activity` contains ordered thinking, note, and tool entries. Tool entries include ID, name, status, arguments, bounded result preview, and source URLs. Credential fields are redacted. `current` contains the latest user/assistant pair with streamed text and reasoning merged in; clients replace these positions on each snapshot. This projection is separate from the provider transcript and preserves complete exchanges across pagination and compaction.

| GET /items/{id}/card | Read one stored card, including cards outside the loaded feed |

States are pending, running, complete, stopped, and failed. A stream begins with the latest snapshot, then emits changes and heartbeats. Disconnecting leaves backend execution active; reconnecting reads current state. Partial text remains labeled after failure or Stop and is never published as a final reply. Completed turns and tool results remain in the session transcript; session deletion removes them together.

The server resolves reference labels and rejects missing cards. Tools retrieve stored text only when needed. Request IDs prevent duplicate user turns even after their reply completes. Clients keep drafts until send acknowledgement and restore their own selected conversation locally.

Conversation event streams check the session change timestamp before reconstructing a turn. Pending/running replies check every 0.5 seconds; completed or stopped conversations check every five seconds. Unchanged sessions emit keepalives; deleted sessions emit a deletion event and close.
