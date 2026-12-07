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

## Agent activations

An activation begins with a user or framework request and ends with a final model reply or a terminal error. Summarization and discovery use the same loop; their instructions, tools, and result handlers differ.

```mermaid
flowchart LR
    Task[Task instructions and tools] --> Loop[Agent loop]
    Loop <--> History[History and checkpoints]
    Loop --> Model[Model adapter]
    Model --> Reason{Completion reason}
    Reason -->|tool calls| Tools[Tool adapters]
    Tools --> Loop
    Reason -->|stop| Reply[Final reply]
    Reply --> Validate[Task validation and publication]
    Reason -->|truncated or invalid| Error[Terminal error]
```

| Component | Responsibility |
| --- | --- |
| Agent loop | Advance the activation, enforce budgets and deadlines, execute tools sequentially, and manage history through its history component |
| History | Own ordered messages, counters, expiry, and status; append exchanges, checkpoint progress, and clear intermediate messages on termination |
| Model adapter | Translate OpenAI-compatible finish_reason values: stop completes a reply; tool_calls continues the loop; other reasons fail the activation |
| Task services | Build instructions, select tools, validate outputs, and admit or publish results |
| Checkpoint callback | Store activation progress under the existing job lease; the loop has no database dependency |

No tools means one model request. With tools enabled, the loop retains messages and tool results across turns. Every requested tool call receives a matching result or bounded error; failed executions consume an allowance. Unknown tools and malformed arguments are rejected without execution. The backend enforces the call budget, reserves the last permitted model request for a final reply without tools, and rejects further tool requests at that point.

The initial budget appears once in a user message. System instructions stay unchanged throughout the activation. Tool output is bounded before entering history; exceeding the total history limit ends the activation rather than removing instructions or breaking tool exchanges.

### History lifecycle

| Event | Behavior |
| --- | --- |
| Start | Create isolated history from the supplied messages; no prior activation is automatically included |
| Model/tool request | Reserve usage before external IO; checkpoint when a callback is configured |
| Tool result | Append the matching result and checkpoint the exchange |
| Worker restart | Discovery resumes its checkpoint and consumed budget; unresolved calls receive an interruption result rather than being replayed |
| Final reply | Clear intermediate history; keep the reply available for result handling |
| Failure, cancellation, or expiry | Clear temporary history and stop; log the outcome without conversation text |
| Job completion | Remove discovery checkpoints and temporary evidence after admission; retain validated results and required provenance |

Summarization uses the history component in memory. Discovery supplies a database checkpoint callback for recovery; both use the same loop. A completed reply is checkpointed until admission commits, so a restart between those steps does not repeat the model request. A fresh summary retry starts another activation under AI_MAX_ATTEMPTS; its budgets reset, while discovery budgets survive checkpoint recovery. Worker leases cover the activation window, and job deadlines still apply.

Future chat can retain history across activations by composing a different retention policy with the history component. Current activations discard intermediate history and provide no long-term-memory storage or retrieval.

### Limits

| Setting | Default | Scope |
| --- | --- | --- |
| AI_TASKS.<task>.allow_tools | Empty for summarization; configured searches for discovery | Tools must also be enabled and have required credentials |
| AI_TASKS.<task>.max_tool_calls | 0 for summarization; AI_SEARCH_CALLS for discovery | Executed tool calls per activation, including failed executions |
| AGENT_MAX_REQUESTS | 8 | Model requests including the final reply; interrupted requests remain counted |
| AGENT_HISTORY_CHARS | 120000 | Serialized conversation size |
| AGENT_TOOL_RESULT_CHARS | 16000 | Each tool-result message |
| AGENT_TIMEOUT_SECONDS | 300 | Activation lifetime, capped by the job deadline |

Model requests use at most 90 seconds, shortened to the remaining activation time. Tools retain their adapter timeouts; the loop checks the deadline before and after each call and accepts no late result. Large tool results are marked as truncated. Limits are captured with the job configuration.

## Discovery

Discovery follows scheduled publication, including LLM-only runs. It uses enabled adapter searches and allowed MCP tools, considering at most three configured MCP servers per run.

The loop checkpoints usage before each tool execution and saves history and evidence after results. Admission requires an evidence URL, freshness, sufficient selection quality, and deduplication. Admitted cards show AI Recommended; they bypass automatic scoring and recursive discovery. Manual refresh and explicit summary requests do not trigger discovery.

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
