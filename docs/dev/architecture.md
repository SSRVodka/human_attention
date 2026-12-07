# Architecture

Arrows show calls. Entry points invoke application services; adapters translate outbound requests.

```mermaid
flowchart LR
    C[Flutter and integrations] --> H[HTTP handlers]
    W[Background job runners] --> A[Application services]
    H --> A
    A --> D[Domain rules]
    A --> P[Persistence]
    A --> S[Source adapters]
    A --> I[Model adapters]
    A --> X[Search adapter]
    P --> DB[(PostgreSQL)]
    S --> U[Content providers]
    I --> M[Inference endpoints]
    X --> E[(Meilisearch)]
```

| Module | Responsibility | Boundary |
| --- | --- | --- |
| `api.py`, `responses.py` | HTTP validation, dispatch, responses, and public schemas | Application calls; no SQL or collection work |
| `worker.py` | Run collection, inference, and indexing jobs | Scheduling and polling; application services own workflow |
| `application/` | Coordinate collection, evaluation, discovery, feed, subscriptions, media, and search | Policy and adapter/persistence calls; no SQL |
| `domain/` | Typed contracts, identity, ordering, budgets, and task eligibility | Pure rules; no network, database, or framework dependencies |
| `adapters/sources/` | Fetch providers and normalize content/catalogs | Injected HTTP client in; FetchResult out |
| `adapters/ai/` | Call OpenJev/OpenAI-compatible endpoints and validate results | Model protocol only; no publication or database writes |
| `adapters/search.py` | Translate search/index operations to Meilisearch HTTP | Engine-specific requests |
| `persistence/` | Queries, claims, admission, publication, and other atomic changes | Owns SQL, psycopg, and schema.sql |

Background job runners control when work executes; model adapters control how inference endpoints are called. Runners invoke application services, which call the model adapters.

Network requests run outside database transactions. Dependency tests keep SQL and psycopg inside persistence. Extend the existing services rather than adding parallel implementations or generic CRUD layers.

## Storage and identity

PostgreSQL owns content, subscriptions, budgets, jobs, feedback, and cached previews. Startup initializes missing structures from `persistence/schema.sql` and preserves data. Meilisearch holds a rebuildable search index.

| Record | Meaning |
| --- | --- |
| Item | Stable ID, canonical URL, content hash, first-admission time/day, and feedback |
| item_origins | Provider identities and subscriptions that refer to the item |
| item_urls | Canonical URL aliases retained as links change |

URL normalization removes known tracking parameters and normalizes host casing/default ports while preserving meaningful queries and fragments, including Timeline IDs. Similar titles or rewritten copies at unrelated URLs remain separate items.

Duplicate admission adds origins and aliases while preserving the first payload, analysis, feedback, and collection day. The owning source supplies the display payload; disabling it can transfer ownership to another enabled origin. Removing a subscription hides unshared discovery content and retains bookmarks.

## Extension points

Register source adapters and their provider kinds in the domain registry. Provider kind is independent of subscription ID. Collection services own freshness, deduplication, budgets, and publication.

The app and integrations share HTTP routes and application services. Response schemas preserve extensible provider fields. See [HTTP API](api.md) for compatibility and polling rules.
