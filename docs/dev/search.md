# Search

Self-hosted Meilisearch provides collection-wide document search. PostgreSQL remains the authoritative store and continues to serve feed browsing, timelines, bookmarks, and structured filters.

## Engine choice

Search covers English/Chinese text, long RSS articles, and asynchronous summaries across all stored items. Selection criteria include query latency, update cost, index lag, recovery, and resource use.

Meilisearch supplies multilingual indexing, filtering, prefixes, and snippets through a small HTTP integration. PostgreSQL full-text search remains a viable alternative; short-query behavior makes pg_trgm less suitable for document retrieval.

| Engine | Strength | Cost or mismatch |
| --- | --- | --- |
| PostgreSQL FTS + GIN | Existing database; transactional indexing and filters | Chinese analysis needs explicit configuration |
| PostgreSQL pg_trgm + GIN | Indexed LIKE/ILIKE with little deployment change | Short queries can lack usable trigrams; substring semantics differ from token search |
| PGroonga | Multilingual indexing inside PostgreSQL | Extension/tokenizer maintenance; partial matching needs configuration |
| SQLite FTS5 | Embedded indexing, ranking, snippets, phrases | A second store still needs synchronization and writer ownership |
| **Meilisearch — selected** | Ready-made document retrieval and highlighting | Separate service, asynchronous updates, resource limits, upgrades/rebuilds |
| Elasticsearch/OpenSearch | Extensive analyzers and search capabilities | Larger configuration and operational surface |
| Pagefind | Search bundle built from HTML | Static builds differ from continuous native-client ingestion |

## Comparable practices

| Product or reference | Observed practice | Applicable lesson |
|---|---|---|
| [Miniflux search implementation](https://raw.githubusercontent.com/miniflux/v2/main/internal/storage/entry_query_builder.go) | Queries PostgreSQL document vectors with websearch_to_tsquery; uses relevance and publication time in ordering. | Search can share the reader’s database. |
| [FreshRSS database guidance](https://freshrss.github.io/FreshRSS/en/admins/DatabaseConfig.html) | Uses ILIKE and documents optional pg_trgm GIN indexes for title/content, including storage and insertion tradeoffs. | Measure index storage and insertion cost. |
| [Karakeep deployment and operations](https://docs.karakeep.com/administration/troubleshooting/) | Deploys Meilisearch with its application/workers; documents indexing memory limits, pinned engine versions, and upgrades/rebuilding. | Include engine maintenance in deployment. |
| [SQLite FTS5](https://www.sqlite.org/fts5.html) | Provides embedded full-text indexing, tokenizers, ranking, highlighting, and snippets. | Reuse engine primitives. |
| [Pagefind](https://pagefind.app/docs/) | Produces a static search bundle from generated HTML and provides search UI components. | Match indexing to the content lifecycle. |
| [Elastic full-text overview](https://www.elastic.co/docs/solutions/search/full-text/how-full-text-works) | Analyzes text into tokens, builds an inverted index, and analyzes queries before retrieval and ranking. | Use established token indexes and ranking. |

Supporting references: [PostgreSQL text search](https://www.postgresql.org/docs/17/textsearch-intro.html), [pg_trgm](https://www.postgresql.org/docs/17/pgtrgm.html), [PGroonga substring configuration](https://pgroonga.github.io/reference/operators/like.html), [Meilisearch indexes](https://www.meilisearch.com/docs/resources/internals/indexes), [prefix semantics](https://www.meilisearch.com/docs/resources/internals/prefix), [asynchronous tasks](https://www.meilisearch.com/docs/capabilities/indexing/tasks_and_batches/async_operations), and [engine limits](https://www.meilisearch.com/docs/resources/help/known_limitations).

## Index and query contract

One document per item uses a deterministic engine-safe ID mapped to the application ID. Index title, full source text, and AI summary independently of LLM input truncation. Filter/sort fields cover provider, visibility, bookmarks, nullable ratings/quality, image exclusions, and publication date.

Queries use language-aware tokens, final-term prefixes, and configured typo handling, with all query terms required. Results sort by publication date descending, undated last, then item ID. Matching uses the engine's token semantics.

`FeedFilter` owns the effective filter contract (`sources`, `minimum`, `unscored`, `rating`). Client switches preserve draft values; disabled controls serialize neutral thresholds. PostgreSQL applies the same semantics to feed pages, timeline dates, and Saved; incoming annotations are also filtered by the client. Saved scope retains bookmarks from disabled sources.

```mermaid
sequenceDiagram
    participant P as PostgreSQL
    participant W as Search worker
    participant M as Meilisearch
    P->>P: Commit item change and pending revision together
    W->>P: Read up to 100 pending items and current state
    W->>M: Submit document replacements or deletions
    M-->>W: Task ID
    W->>M: Wait for task completion
    alt Task succeeded
        W->>P: Acknowledge only the submitted revisions
        Note over P,W: Newer revisions remain pending
    else Failed or interrupted
        Note over P,W: Durable work remains for retry
    end
```

Triggers cover item reassignment/deletion, publication readiness, AI results, source settings, and feedback. Read markers and AI lease-only changes create no work. One advisory lock serializes writers. The loop waits one second between busy batches and five seconds when idle or retrying. Startup seeds a missing index once; ordinary restarts resume pending work. Explicit rebuilds are described in [Search maintenance](operations.md#search-maintenance).

Search stores up to 1,000 matching IDs and engine excerpts in a PostgreSQL session for one hour. Pages contain 20 positions; current database eligibility is rechecked, so removals can leave short pages without shifting captured positions. Search sessions are pruned when another search begins. Queries reject more than 200 characters or 10 conservatively counted words/Chinese characters instead of letting the engine discard terms.

Source text is indexed as nested 6,000-character sections with 200-character overlap. This keeps token positions within the engine's per-attribute limit, retains the tail of long RSS articles, and protects terms crossing section boundaries. All sections belong to one item document; the index does not create duplicate hits. Highlight excerpts are plain text with private-use start/end markers, rendered as styled spans rather than HTML.

The shared filter editor uses source chips, a numeric AI score, and a star threshold. Search copies page filters, uses the server SEARCH_DEBOUNCE_MS value from /status (default 300 ms, bounded to 0–2000 ms), cancels stale response application with a generation counter, and uses compact text-only results. Neither search nor filtering initiates collection, AI analysis, or image loading. Closing the dialog retains the underlying scroll controllers.

Newly eligible items appear after indexing catches up; PostgreSQL checks suppress stale or removed hits. Search outages return 503 while browsing, collection, and feedback remain available. Rebuilds derive the index from PostgreSQL while durable notifications retain concurrent changes.

Meilisearch is the only search engine. Local search HTTP bypasses outbound proxies; keep its administrative key server-side, pin the engine version, and preserve the index volume. Rebuilds use a maintenance window. Synchronization uses the PostgreSQL pending-item table and a single worker loop.

## Capacity measurements (2026-12-07)

Measured on an Intel Core i9-13900H (20 logical CPUs), 32 GiB RAM, local SSD, Linux x64; disposable PostgreSQL 17 and Meilisearch 1.16.0. Engine indexing budget was 512 MiB. The benchmark container had the host memory ceiling; deployment adds a 1 GiB container limit and two indexing threads. These are synthetic capacity observations, with a separate limited-resource deployment smoke check.

Corpus: deterministic English technical vocabulary plus Chinese news terms, about 1,750–1,800 characters per item on average, 1% long RSS-like bodies, and one 560,017-character article. Initial loading used batches of 1,000; concurrent updates used batches of 100 with AI-summary, bookmark, and rating changes. One item remains one document. No source or model requests were made.

| Measurement | 10,000 items | 100,000 items |
|---|---|---|
| Observed elapsed through indexing checkpoint (seconds) | 4.48 | 53.91 |
| Mean body characters | 1798 | 1748 |
| Longest body characters | 560017 | 560017 |
| Memory including disposable test index | 364.7MiB / 31.08GiB | 389.1MiB / 31.08GiB |
| Disk including disposable test index | 84.9 MiB | 538.5 MiB |
| Warm query median / p95 | 154.71 / 191.15 ms | 128.42 / 1682.95 ms |
| Common query p95 during updates | 178.85 ms | 180.77 ms |
| 100-document update task completion | 0.41–0.42 s | 0.41–0.42 s |

Warm query samples covered English, Chinese, a prefix, rare long-tail terms, common terms, and a no-match conjunction. First-query samples were 3–243 ms at 10k and 2–1,687 ms at 100k. The 100k p95 is dominated by the query matching the tails of 1,000 long articles and generating all snapshot excerpts; common queries took about 130–180 ms.

Indexing checkpoints include intervening measurements, so the 100k elapsed value is an upper bound on indexing time rather than pure ingestion throughput (at least 1,850 items/s in this bulk fixture).

A separate 100k-row PostgreSQL fixture measured the application path: initial snapshot and first page median 201 ms, maximum of ten samples 212 ms; subsequent 20-position page median 31 ms, maximum 38 ms. Engine-only timing includes HTTP/JSON/highlight generation; application timing adds snapshot persistence and current-visibility hydration.

Process restart recovered 100,000 indexed documents in 0.62 s; the first common query afterward took 352 ms. This is process-cold with the OS page cache warm; disk-cold latency was not measured. Long-tail and all-term fixtures passed. Durable worker tests covered failed tasks, restart/rebuild, concurrent revisions, publication eligibility, deletion, AI changes, and source reassignment.

Production worker cadence adds up to five seconds of idle detection and one second between busy batches to the measured engine task time.
