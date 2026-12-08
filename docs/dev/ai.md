# AI processing

| Task | Model | Result | Guidance and tools |
| --- | --- | --- | --- |
| Quality | System-1 | Quality 0–100 | Scoring prompt only |
| Summarization | General model | Summary sentences | Prompt, skill text, optional tools (disabled by default) |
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
| Job identity | One analysis_jobs row per (item, task); general-model batches link to a stable agent session |
| Concurrency | Two worker lanes, each with its own HTTP client |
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
- General-task request_options accepts endpoint-supported generation fields, defaulting to empty. The application owns model, messages, tools, tool_choice, and stream.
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

The database supplies durable state; memory holds the working copy. Session operations are internal backend interfaces.

### Limits

| Setting | Default | Scope |
| --- | --- | --- |
| AI_TASKS.<task>.allow_tools | Empty for summarization; configured searches for discovery | Tools must also be enabled and have required credentials |
| AI_TASKS.<task>.max_tool_calls | 0 for summarization; AI_SEARCH_CALLS for discovery | Executed tool calls per activation, including failed executions |
| AGENT_MAX_REQUESTS | 8 | Model requests including the final reply; interrupted requests remain counted |
| AGENT_HISTORY_CHARS | 120000 | Serialized conversation size |
| AGENT_TOOL_RESULT_CHARS | 16000 | Each tool-result message |
| AGENT_TIMEOUT_SECONDS | 300 | Activation lifetime, capped by the job deadline |
| AGENT_CLEANUP_SECONDS | 600 | Interval between cleanup sweeps, at most 100 records per operation |
| AGENT_FAILED_RETENTION_SECONDS | 86400 | Failed temporary-session retention after acknowledgement or abandonment |

Model requests use at most 90 seconds, shortened to the remaining activation time. Tools retain their adapter timeouts; the loop checks the deadline before and after each call and accepts no late result. Large tool results are marked as truncated. Limits are captured with the job configuration.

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
