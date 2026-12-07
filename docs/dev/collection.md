# Collection

## Content categories

| Category | Sources | Freshness and ordering |
| --- | --- | --- |
| News | RSS, Telegram, X, Reddit, Google News, Hacker News | Configurable seven-day window; undated items allowed by default; deduplicate all arrivals |
| Literature | arXiv | Prefer recent publications within the source |
| Projects | GitHub | Prefer recent publications within the source |
| Random | Timeline images | Random selection |

## Processing flow

```mermaid
flowchart TD
    S[Scheduled local-time slot] --> Q[Allocate provider budget and subscription shares]
    M[Manual refresh UUID] --> Q
    Q --> B[Consume staged overflow, then fetch within attempt limits]
    B --> D[Check freshness and deduplicate]
    D --> T[Atomically admit content and save cursor]
    T --> K{Trigger}
    K -->|Manual| P[Publish immediately]
    P --> C[Score news if System-1 is enabled]
    K -->|Scheduled| A[Run eligible scoring and summary jobs]
    A --> R[Publish when jobs finish or exhaust retries]
    R --> L[Optional bounded LLM discovery]
    L --> E[Validate evidence, freshness, and identity before admission]
```

Categories with no enabled analysis publish directly. Sources publish independently; later annotations update the same cards.

## Triggers and admission

| Concern | Rule |
| --- | --- |
| Collection trigger | Manual refresh or configured scheduled time only; browsing, startup, settings edits, and media requests do not fetch sources |
| Schedule | IANA time zone; missed slots are not backfilled; repeated DST local times share one request identity |
| Manual request | POST /refresh accepts a UUID request_id; reuse it after network failure. GET /refresh/{id} reports source state and collected/pending/filtered counts |
| Busy gate | Collection, analysis, or discovery blocks another refresh; overlapping scheduled slots are skipped |
| Client feedback | Pull spinner ends on acknowledgement; phase badge follows ongoing work |

A source run owns its cursor through a 90-second lease and token. Fetch outside transactions, then verify the lease/token, source version, enabled state, local day, and quota before admission.

Content, aliases, origins, overflow, cursor, and run state commit atomically. Expired claims retry; stale results cannot commit. Settings changes invalidate old-configuration claims. Short admission/publication locks serialize feed watermarks without holding locks during upstream requests.

### Buffers and retries

- Store overflow and cursor together in source_buffers; consume overflow first on the next authorized run.
- Text runs allow five upstream attempts; Timeline defaults to ten. Retry-After and persisted backoff remain within that bound.
- Persist an exhausted-buffer reset before fetching; retries must not restore stale exhaustion.
- Exhausted attempts produce a terminal error. Clients inherit the standard proxy environment.

## Provider budgets

provider_budgets stores each provider's scheduled daily limit, manual batch, weight map, default weight, and edit revision. Server defaults initialize missing rows; saved client settings take precedence thereafter.

PUT /collection-settings/{kind} uses optimistic concurrency: stale revisions return 409 and prompt a reload. This revision protects settings writes, independently of source versions and AI content.

| Allocation | Rule |
| --- | --- |
| Scheduled slot k of N | Available = floor(daily_limit × k / N) minus scheduled admissions that local day, across settings revisions |
| Unused capacity | Carries to later slots that day; the next day starts a new allowance |
| Manual refresh | Separate per-request batch; never consumes scheduled allowance |
| Provider scope | All enabled subscriptions share the budget; GitHub Trending and topics share one adapter allowance |
| Subscription shares | Weighted integer allocation accounts for same-day admissions of the same trigger type; date-based ties balance rounding |
| Exhaustion/failure | Redistribute unspent capacity to remaining eligible subscriptions before ending the request |
| Admission cost | Duplicates and stale content cost zero; later AI rejection does not refund admission |
| Targeted refresh | The selected subscription receives its provider's manual batch |

Under the collection lock, authorization snapshots inputs in collection_allocations and assigns shares to collection_runs. Settings edits leave existing snapshots unchanged. Adapter attempt bounds and pipeline deadlines still apply; HTTP runs outside the allocation transaction.

## Source adapters

| Provider | Retrieval | Identity and admission details |
| --- | --- | --- |
| GitHub | Public Trending page: daily/weekly/monthly; topic-tag API search | Trending precedes buffered/topic results. Topic search requires >100 stars and non-archived repositories. Both modes deduplicate against the shared quota |
| arXiv | Category menu or keyword search | Strip paper-version suffixes for identity; retain update metadata |
| Timeline | Random gallery snake/snakemobile v4 batches, seed without cursor | timelineweb header, persistent device ID, anonymous headers; decode thumbnail/original URLs once using provider-based AES-CBC |
| RSS/Atom | User-supplied HTTP(S) feeds parsed by feedparser; 5 MiB response cap | GUID/Atom ID, then URL, then stable content fallback; resolve relative links and convert HTML to text |
| Google News | Public RSS query with language/region settings | Preserve wrapper URLs and publisher metadata; deduplicate by feed IDs/URLs |
| Telegram | Public channel previews | Channel/message IDs and URLs; retain text/captions and count skipped media-only/service messages |
| Reddit | Public subreddit HTML, then JSON; user submissions via JSON | JSON 403/429 falls back to RSS; preserve t3 IDs and post URLs across formats |
| Hacker News | Firebase Top/New/Best/Ask/Show listings | hacker_news:<id> deduplicates overlapping feeds; preserve publication time, story text, and external/discussion URL |
| X | Apify altimis/scweet-compatible HTTP actor; separate account/search subscriptions | APIFY_TOKEN required; cursor retains actor run and dataset state |

Provider-specific rules:

- **GitHub:** Trending permits blank topics and preserves listing order. Topic-only mode requires topics. Unknown dates stay unset; failed or unrecognized Trending responses are errors.
- **Timeline:** Blank categories draw from all available providers. Apply configured provider/host exclusions before admission and discovery.
- **RSS/Atom:** Subscriptions are explicit and editable, disableable, or removable. Read feed content/summary rather than crawling articles. Preserve unknown dates. ETag/Last-Modified requests begin after buffered overflow is consumed.
- **Google News:** Search defaults to one day unless when/after/before overrides it. Wrapper URLs remain unresolved, so direct publisher links can retain separate identities.
- **Telegram/Reddit:** Telegram reads the public preview window. Reddit collects posts, excluding comments. Access/rate-limit errors remain visible.
- **Hacker News:** Snapshot listing IDs in the cursor; fetch 20 details per batch with four concurrent requests and eight-second timeouts. Failed details retain the cursor for retry; null, dead, deleted, and non-story entries are skipped. Linked pages are not crawled.
- **X:** APIFY_ACTOR_ID and APIFY_MAX_ITEMS configure the actor. Launch returns a cursor; later claims poll and read the dataset. Actor execution is capped at 60 seconds, and HTTP fits within the worker lease. Transport errors end the run to avoid repeating billable submissions; inspect Apify before retrying.

### Subscription state

Effective config.enabled combines the provider switch, config.subscription_enabled, removal state, and credential readiness. Persistence materializes it for collection, AI, and feed queries. Updates hold the collection lock and advance source versions to invalidate stale claims.

Initialization reconciles credential readiness while preserving data and unchanged versions. Disabling a provider retains subscriptions/bookmarks. Missing X credentials prevent collection and produce setup guidance in status.

Catalogs are read-only and cached until restart. Settings affect the next authorized pull. Subscription interest text guides classification; blank interests use the subscription content as context.

## Dates

| Date | Meaning |
| --- | --- |
| published | Source publication time, normalized to UTC; displayed in device-local time with a full tooltip |
| Unknown publication | Missing, invalid, or ambiguous dates stay unknown; updates, collection, AI, and cache clocks never substitute |
| GitHub creation | Displayed as Created; undated Trending entries show Publication date unavailable |
| Collection day | Server-local admission date used for headings, quotas, schedules, and legacy transitions |

Image cards and Saved image entries omit dates. Other cards reserve the right edge for publication time and truncate author text within the remaining width. Existing records retain their stored dates.

