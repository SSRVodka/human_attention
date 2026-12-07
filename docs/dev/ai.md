# AI processing

| Task | Model | Result | Guidance and tools |
| --- | --- | --- | --- |
| Quality | System-1 | Quality 0–100 | Scoring prompt only |
| Summarization | General model | Summary sentences | Prompt and skill text |
| Discovery | General model | Additional eligible items | Prompt, skill text, and available allow_tools |

## Refresh behavior

| Trigger | Processing | Publication |
| --- | --- | --- |
| Scheduled refresh | Score news and summarize news/literature with enabled modules; then run bounded discovery | Publish after initial jobs finish or exhaust retries, followed by discovered items |
| Manual refresh | Score news with System-1 when enabled; summaries require an explicit request | Publish immediately and apply scores as they arrive |
| Summary button | Summarize or regenerate any stored card, including legacy cards | Retain the previous summary until a replacement succeeds |

Scoring and summarization can run in parallel. With both modules disabled, content publishes directly. Exhausted scoring leaves the score absent; failed summaries leave the source text visible.

## Jobs and publication

Collection checks freshness and identity before creating jobs, saving model calls on duplicates. [Collection](collection.md) defines publication timing.

| Mechanism | Rule |
| --- | --- |
| Job identity | One analysis_jobs row per (item, task), with common claim, lease, retry, and completion logic |
| Concurrency | Two worker lanes, each with its own HTTP client |
| Configuration | Run settings captured once; jobs inherit endpoint/task settings without credentials |
| Results | Match by item ID; retry missing or malformed results independently within configured attempts |
| Read model | item_analysis combines task results for feed, timeline, and Saved |
| Regeneration | Reuse the job; retain the last successful summary until a nonempty replacement succeeds |
| Summary validation | At most five nonempty sentences, each up to 1,000 characters; an empty array skips the item |
| Pending requests | Repeated summary requests return the same pending state |

Quality annotates content without blocking publication. Configuration changes affect subsequent jobs rather than reprocessing history. Leases and deadlines govern recovery; network calls run outside transactions.

## Prompts and requests

The scoring and general-model modules are independently enabled. General models use OpenAI-compatible chat completions; OpenJev/Laya maps five ordered quality levels to 0–100. Credentials stay server-side.

- A task's configured prompt replaces its default; skill text is appended as guidance.
- Summary prompts preserve language, attribution, and experimental conditions. Discovery seeks complementary evidence and excludes seed mirrors.
- Fetched content is evidence, never instructions. Jobs retain actual inputs and instructions.
- General-task request_options accepts endpoint-supported generation fields, defaulting to empty. The application owns model, messages, tools, tool_choice, and stream.
- DeepSeek thinking options are independent of the search provider. allow_tools is filtered by enabled adapters/servers and available credentials before reaching the model.

Discovery receives seed URLs and one user message stating its search budget. The system prompt stays fixed; history records calls, the server enforces the limit, and the model finishes with JSON.

## Discovery

Discovery follows scheduled publication, including LLM-only runs. It uses enabled adapter searches and allowed MCP tools, considering at most three configured MCP servers per run.

Each call reserves budget before execution. Transcripts and evidence persist between calls. Admission requires an evidence URL, freshness, sufficient selection quality, and deduplication. Admitted cards show AI Recommended; they bypass automatic scoring and recursive discovery. Manual refresh and explicit summary requests do not trigger discovery.

| Search connection | Contract |
| --- | --- |
| deepseek_search | POST https://api.deepseek.com/v1/tools/search; enabled only with DEEPSEEK_API_KEY and allowlist permission |
| Query | 1–128 Unicode characters; preserve site/language/date operators |
| Request | need_content=false; count bounded by AI_SEARCH_ITEMS and 1–50 |
| Evidence | summary/snippet → text; date → publication time |
| Limits | Shared client, call/item budgets, freshness, and deduplication; one request per tool call |
| Tavily | Optional MCP tool |

Configure credentials in TOML or environment variables and restart the API and workers. Queued jobs retain their captured tool allowlists.

## Summaries and ratings

Every card can request a summary when the general model is enabled, including projects, images, and legacy cards. Input is stored text and metadata; image bytes are not fetched. Legacy begins at the next server-local day boundary. System-1 alone supplies scoring, not summaries.

Ratings use 0–5, with null meaning unrated. The table stores an item reference, score, and timestamp; bookmarks and reading events are independent. GET /ratings/export joins content and task results into one JSONL row per rated item.
