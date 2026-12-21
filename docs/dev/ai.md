# AI processing

| Task | Model | Result | Guidance and tools |
| --- | --- | --- | --- |
| Quality | System-1 | Quality 0–100 | Scoring prompt only |
| Summarization | General model | Summary sentences | Prompt, skill text, optional tools (disabled by default) |
| Discovery | General model | Additional eligible items | Prompt, skill text, and available allow_tools |
| Chat | General model | Text reply in a retained conversation | Prompt, skill text, read_card and configured tools |

## Refresh behavior

| Trigger | Processing | Publication |
| --- | --- | --- |
| Scheduled refresh | Score news and summarize news/literature with enabled modules; then run discovery within configured allowances | Publish after initial jobs finish or exhaust retries, followed by discovered items |
| Manual refresh | Score news with System-1 when enabled; summaries require an explicit request | Publish immediately and apply scores as they arrive |
| Summary button | Summarize or regenerate any stored card, including legacy cards | Retain the previous summary until a replacement succeeds |

Scoring and summarization can run in parallel. With both modules disabled, content publishes directly. Exhausted scoring leaves the score absent; failed summaries leave the source text visible.

## Jobs and publication

Collection checks freshness and identity before creating jobs, saving model calls on duplicates. [Collection](collection.md) defines publication timing.

| Mechanism | Rule |
| --- | --- |
| Job identity | One analysis_jobs row per (item, task); general-model batches link to a stable agent session |
| Concurrency | Quality and summary lanes plus CHAT_WORKERS conversation lanes (default 2); each operation owns its HTTP client |
| Configuration | Run settings captured once; recovery preserves batch membership, instructions, endpoint/task settings, and counters without storing credentials |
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
- General-task request_options accepts endpoint-supported generation fields, defaulting to empty. The application owns model, messages, tools, tool_choice, stream, and output-token fields; use output_tokens for the latter.
- DeepSeek thinking options are independent of the search provider. allow_tools is filtered by enabled adapters/servers and available credentials before reaching the model.

## Agent sessions

A session owns conversation history; an activation is one request through its final reply or terminal failure. The agent loop manages both through a shared history component. Summarization and discovery use temporary sessions; retained sessions support subsequent requests through the same internal interface.

```mermaid
flowchart LR
    Jobs[Job scheduler] --> Loop[Agent loop]
    Loop <--> History[History in memory]
    History <--> Store[Session store]
    Store <--> DB[(agent_sessions)]
    Loop <--> Model[Model adapter]
    Loop <--> Tools[Tool adapters]
    Loop --> Reply[Final reply]
    Reply --> Commit[Validate and commit results]
    Commit --> Ack[Acknowledge delivery]
    Ack --> Store
```

| Component | Responsibility |
| --- | --- |
| Agent loop | Assemble context, exchange messages, execute tools, enforce limits, and manage history |
| History component | Own the working copy of messages and counters; save progress, restore interrupted exchanges, and apply retention policy |
| Session store | Persist history and activation identity; guard writes and result delivery with one ownership lease per session |
| Job scheduler | Bind jobs to sessions and claim available work; preserve summary batch membership across recovery |
| Task handlers | Prepare instructions, validate final replies, and commit summaries or admitted items with delivery acknowledgement |

Multiple sessions have independent histories. Each session allows one active activation; different sessions can run within worker capacity. Summarization and discovery share the session store. System-1 retains its existing job execution path.

### Execution and recovery

| Event | Behavior |
| --- | --- |
| New activation | Capture inputs and create a temporary session, or begin the next activation of an acknowledged retained session |
| Model/tool call | Persist usage and intent before external IO; save the response before the next model turn |
| Worker restart | Reclaim the session after ownership expires; recover history, counters, deadline, and batch membership |
| Uncertain tool outcome | Append an interruption result instead of replaying the call; any replacement call consumes remaining budget |
| Final reply | Persist the reply for delivery; clear intermediate messages only for temporary sessions |
| Result commit | Commit validated results and acknowledge delivery in one transaction; repeated delivery cannot publish twice |
| Terminal failure | End the activation; unresolved jobs may start a fresh activation within the existing retry limit |
| Retained session | Preserve messages across acknowledged activations; reset activation counters and deadline for the next request |

OpenAI-compatible stop completes a reply; tool_calls continues execution. Missing, truncated, filtered, or inconsistent completion reasons fail the activation. Structured-output validation belongs to the task handler.

An empty toolset takes the single-request path. Otherwise, permitted tools run sequentially and every call receives a result or bounded error. Failed executions consume allowance; unavailable tools and malformed arguments are rejected. The loop reserves its last allowed model request for a final reply without tools.

Instructions remain fixed during an activation; its initial budget is stated once outside the system prompt. Recovery preserves usage, while a fresh retry receives a new activation identity and budget. Oversized tool output is marked as truncated; exceeding the total history limit ends the activation without deleting instructions or breaking exchanges.

### Persistence and cleanup

| Record | Lifetime |
| --- | --- |
| agent_sessions | Authoritative history, current activation, counters, deadline, ownership, and delivery status |
| Summary job links | Stable for the activation; detached when result handling commits so unresolved items can form a new retry batch |
| discovery_jobs | Scheduling and bounded admission evidence; agent history and call counters live only in agent_sessions |
| Successful temporary session | Eligible for deletion after result acknowledgement |
| Failed or abandoned temporary session | Eligible after terminalization and the configured retention period |
| Retained session | Excluded from automatic deletion; expiry ends its activation while preserving history |

The existing summary worker performs bounded cleanup sweeps. Active ownership and undelivered replies within their processing deadline are protected. Expired abandoned activations are terminalized before cleanup, and committed application data remains intact. Sessions awaiting delivery can return their saved final reply without another model call.

The database supplies durable state; memory holds the working copy. Retained conversations expose the [chat HTTP interface](api.md#conversations).

### Budgets and context

Omitted execution budgets impose no application limit. Explicit task settings override explicit server settings; zero gives zero allowance, and negative values are invalid. Existing captured activations keep their original settings.

| Task setting | Server fallback | Scope |
| --- | --- | --- |
| max_tool_calls | AI_SEARCH_CALLS for discovery, otherwise AGENT_MAX_TOOL_CALLS | Executed calls, including failed tools |
| max_requests | AGENT_MAX_REQUESTS | Model requests, including compaction and final reply |
| history_chars | AGENT_HISTORY_CHARS | Serialized working context; retained transcript remains intact |
| result_chars | AGENT_TOOL_RESULT_CHARS | Each tool result; oversized results are marked as truncated |
| timeout_seconds | AGENT_TIMEOUT_SECONDS | Activation duration, further bounded by a configured job deadline |
| output_tokens | AI_OUTPUT_TOKENS | Per-response allowance, within the model's capacity |

AI_INPUT_CHARS (overridden by SYSTEM1_INPUT_CHARS or LLM_INPUT_CHARS) limits each processing excerpt. PIPELINE_TIMEOUT_SECONDS limits scheduled processing duration; AI_SEARCH_ITEMS limits discovery admissions. All are optional. Tool permissions are independent of budgets: an empty allow_tools exposes no tools.

Transport timeouts, ownership leases, cleanup retention, and model capacity are separate controls. Model IO has a 90-second read timeout; the loop checks cancellation/deadlines before and after each call, and during streamed responses. Tools retain their adapter timeouts. AGENT_CLEANUP_SECONDS defaults to 600 and AGENT_FAILED_RETENTION_SECONDS to 86400.

### Retained chat context

AI_TASKS.chat configures the prompt, skill text, allowlist, provider request_options, and context settings. Endpoint aliases need an explicit tokenizer mapping. Tokenizer assets are cached; a local tokenizer file supports fully offline startup.

| Setting | Meaning |
| --- | --- |
| context_tokens | Required endpoint context capacity, including input and output |
| output_headroom | Response space reserved inside that capacity; default 4096 |
| compact_at | Trigger at this fraction of available input space; default 0.8 |
| tokenizer | auto for recognized OpenAI IDs; tiktoken:encoding, hf:repository, or a local tokenizer.json |
| tokenizer_revision | Optional Hugging Face revision |

The token estimate includes message framing, references, tool definitions, and a 10% allowance for endpoint formatting. Logs distinguish estimated input from provider-reported usage. Providers that support streamed usage can enable stream_options.include_usage through request_options.

```mermaid
flowchart LR
    Transcript[(Full transcript)] --> View[System + rolling summary + recent exchanges]
    View --> Count[Estimate tokens]
    Count -->|Fits| Request[Model request]
    Count -->|Threshold reached| Compact[Tool-free summary of older exchanges]
    Compact --> Save[Save summary and boundary together]
    Save --> View
```

Compaction preserves complete tool exchanges, the current request, and recent turns. It uses one bounded request and counts against the activation's model budget. The original transcript stays available through paginated history; failed compaction leaves it unchanged. An oversized current request or an older prefix that cannot fit produces an actionable error.

Card attachments contain IDs, titles, source IDs, and URLs. read_card returns metadata, an existing summary, or a stored-text excerpt (default 4000, maximum 8000 characters) with next_offset. It accepts only cards referenced in the conversation and never fetches the original website. Deleted references return a tool error.

## Discovery

Discovery follows scheduled publication, including LLM-only runs. It uses enabled adapter searches and allowed MCP tools, considering at most three configured MCP servers per run.

The loop saves usage before each tool execution and persists history and admission evidence together after results. Admission requires an evidence URL, freshness, sufficient selection quality, and deduplication. Admitted cards show AI Recommended; they bypass automatic scoring and recursive discovery. Manual refresh and explicit summary requests do not trigger discovery.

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

### Chat search and activity

`AI_TASKS.chat.allow_tools` selects from the shared tool catalog: `read_card`, `deepseek_search`, configured MCP names such as `tavily__tavily_search`, and enabled adapter searches (`local_google_news`, `local_arxiv`, `local_github`). Only configured, allowlisted tools are offered; chat uses its own optional `max_tool_calls` and does not inherit the discovery allowance. Search results supply citation URLs, and failed calls consume the same allowance as successful calls.

Retained history preserves provider-returned reasoning on assistant messages, including final replies and tool-request rounds. Streaming accepts `reasoning_content` or `reasoning`; provider options under `AI_TASKS.chat.request_options` control whether the model returns it. The client receives a public turn projection with collapsible reasoning and tool details, while the model receives the intact protocol messages without client metadata. Partial text and reasoning from a stopped/failed activation remain attached to that turn when the next request starts.
