# Developer documentation

Human Attention is a personal information feed for Android, Linux, and Windows. A Flutter client reads a shared FastAPI backend; PostgreSQL stores content and application state, and Meilisearch indexes text.

| Document | Contents |
| --- | --- |
| [Architecture](architecture.md) | Module boundaries, identity, persistence, and extension points |
| [Collection](collection.md) | Scheduling, quotas, subscriptions, providers, and admission |
| [AI](ai.md) | Scoring, summaries, discovery, prompts, and tools |
| [Client and media](client.md) | Feed layout, navigation, ratings, previews, and downloads |
| [Search](search.md) | Engine choice, industry comparisons, index synchronization, and capacity measurements |
| [Operations](operations.md) | Configuration, process roles, Compose, test fixtures, and logging |
| [HTTP API](api.md) | Unversioned routes, schemas, examples, pagination, polling, and compatibility |

Start with the repository [README](../../README.md) for installation and release builds. Configuration keys and placeholders are listed in [server.example.toml](../../backend/server.example.toml).
