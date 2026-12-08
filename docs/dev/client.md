# Client and media

| Location | Responsibility |
| --- | --- |
| `app/lib/main.dart`, `app.dart` | Startup, dependency assembly, app shell and generated theme. |
| `data/` | HTTP transport, typed response parsing, and repository operations. |
| `features/feed/feed_controller.dart` | Loaded items, pagination, refresh identity, watermarks, incoming mixing, and feedback. Testable without mounting widgets. |
| `features/feed/feed_screen.dart` | Navigation, viewport/layout, focus, reading timers, and anchor restoration. |
| `features/feed/content_card.dart`, `timeline_rail.dart` | Card and date-rail presentation, with callbacks for actions. |
| `features/chat/` | Conversation state, streamed snapshots, local drafts, reference picker, and responsive panel. |
| `features/settings/` | Settings controller, source/subscription forms, connection settings and appearance preferences. |
| `features/media/` | Viewport-gated previews and native original-download interaction. |

State uses ChangeNotifier/Listenable with injected repositories. data/ owns HTTP and response decoding; source configuration/catalog maps stay with their forms. Presentation owns scroll controllers, RenderBox measurements, focus, and BuildContext.

HTTP JSON requests have a 30-second header timeout and a 30-second body inactivity timeout. Search and card-reference queries cancel their connections when superseded or dismissed.

## Feed ordering and updates

| Event | Behavior |
| --- | --- |
| Initial paging | Persist selected pages for 24-hour replay; exclude delivered IDs; collection days newest first |
| Within a day | Randomly interleave sources, avoiding adjacent repetitions when alternatives exist; prefer recent papers/projects within each source |
| New refresh | Insert above previous refreshes |
| Later batch from that refresh | Mix into its loaded cards while preserving existing relative order |
| Annotation update | Replace fields in place; retain order and reading anchor |
| Empty update | Leave widgets and scroll position unchanged |
| Filter change | Start a fresh query and reload dates; include unscored cards by default and filter incoming annotations too |

The active client polls stored updates every ten seconds. Pull-to-refresh and the refresh icon share the explicit manual collection operation.

## Scrolling and timeline

Mounted card elements register with the feed and unregister on deactivation. One geometry pass selects the reading anchor and checks visibility; a one-shot timer records cards that stay at least half visible for one second. Stationary feeds stop checking once those cards are recorded. Tracking uses Flutter element/layout APIs and does not depend on masonry renderer internals.

CustomScrollView and SliverMasonryGrid provide equal-width, variable-height cards: target 360 logical pixels per column, one column on phones. Mount visible slivers plus a 250-pixel layout buffer; check thumbnail visibility independently.

flutter_staggered_grid_view is pinned to commit 4a05682cecca1a49c376add0e280a813986c5c7f (0.8.0-dev.3). Release 0.7.0 loses column offsets across mixed-height day grids and can rewind the viewport. Dependency updates must preserve day-boundary scrolling, pagination, lazy mounting, and anchors.

| Condition | Behavior |
| --- | --- |
| Focus loss | Keep cards and scroll offset; pause reading feedback and update polling |
| Hidden/paused/detached | Suppress new media requests |
| Reading event | At least half the card visible continuously for one second |
| Anchor reflow | Keep at least 32 pixels of the anchor card visible |
| Date selection | Scroll existing history; extend the same cursor for unloaded dates |
| Concurrent navigation | Share the in-flight page request; cancel obsolete targets with a navigation token |

Discover, Saved cards and Saved list use separate PageStorage identities for scroll positions; switching tabs preserves Discover’s offset.

GET /timeline supplies all eligible collection dates independently of loaded pages. Annotation changes refresh this index; browsing older days retains newer arrivals. Earlier represents undated entries.

| Timeline control | Behavior |
| --- | --- |
| Available feed width <1,000 px | Horizontal TimelineStrip on every OS |
| Wider feed | Vertical TimelineRail |
| Show/Hide | Shared device-local timelineVisible preference removes either orientation |
| Year menu | Move the strip only; year follows its first visible date |
| Day selection | Call jumpToDay and highlight the active feed date |
| Month labels | Group boundaries and first visible day |
| Horizontal swipe | Move dates without navigating or collecting content |

The strip uses fixed-extent ListView.builder cells sized for text scale. Trailing space lets the final date align after the year menu. Feed changes reveal the selected date except during a horizontal gesture or momentum.

## Saved and cards

Saved remembers Cards/List mode locally. Its fixed SavedHeading sits above the mode selector, outside either scrolling subtree. Both modes share headings and empty-state wording.

The list uses lazy SliverList rows grouped newest-first by collection month, with independent collapse controls and a continuous left line. Rows open sources and remove bookmarks. Desktop inset is at least 48 logical pixels; list width is capped at 960. Card columns use the actual inset; phone spacing stays compact.

| Card element | Presentation |
| --- | --- |
| Source | Centralized in source_identity.dart; distinct provider icons; Google News uses its platform name |
| Author/date | Right-aligned publication date occupies up to 55% of the row, then wraps; author/language uses the remainder with a 12-pixel gap |
| Summary | AI Summary subheading below source text and divider; source text and summary each collapse to five lines and expand on overflow |
| Score | System-1 quality or AI Recommended at top-right |
| Rating | Shared dialog with five star targets and explicit 0 stars; commit once on selection, dismiss unchanged; null is unrated |

Feed and Saved share rating controls and annotation updates, including active rating filters. UI copy uses short labels and ordinary punctuation; source text remains unchanged. Budget labels are Daily limit, Per manual refresh, and Subscription weights; manual batches are extra and weights describe proportional shares.

## Conversations and shortcuts

| Interaction | Behavior |
| --- | --- |
| AI button / upward swipe beginning on it | Open a conversation panel when general AI is enabled; ordinary feed gestures stay unchanged |
| Wide window | Right-edge panel with a fixed header and bottom composer |
| Narrow window | Bottom panel above the keyboard; drag its handle to resize |
| Session control beside composer | Create, switch, rename, or confirm deletion; show other sessions' execution state |
| Leading # | Search stored cards using current filters and the server typing delay; select by touch or arrow keys and Enter |
| Reference chip | Open stored card text; remove a draft reference with its close button |
| Desktop Enter / Shift+Enter | Send / newline |
| Composer | Starts at two lines and grows to six; desktop Enter sends, Shift+Enter inserts a newline. Send requires message text; attachments and active reference searches do not qualify |
| Assistant reply | Selectable Markdown; wide tables/code scroll horizontally; links open externally and image links require a click |
| Activity | Collapsed Thinking and tool rows above each answer; expand arguments, bounded results, and source links |
| Stop | Cancel backend execution; closing the panel keeps execution active |

Conversation drafts and selected references are stored locally per backend and session. Stream snapshots carry the current turn and replace its partial output and activity by stable position. History pages contain complete turns, keeping tool calls and reasoning attached to their answer. Refresh the session list when opening the panel or picker and after session edits; no background list polling. Closing the panel or switching sessions closes the event-stream socket immediately, including during idle reads. Interrupted streams reconnect and clear their connection notice after the next snapshot. Different devices can use separate sessions concurrently.

The Markdown renderer uses a small Material compatibility wrapper to inherit the app palette, text metrics, and selection toolbar. User messages remain plain text. Thinking sections appear only when returned by the provider.

Desktop Settings records, disables, or resets Open search (Ctrl+F) and Toggle AI conversation (Ctrl+J). Duplicate bindings, bare typing keys, and standard copy/paste editing combinations are rejected. Bindings are device-local and apply immediately; other dialogs retain focus. Search inherits Discover/Saved filters and scope; closing either panel preserves feed position.

## Header and appearance

Measure “human attention”, then “attention”, at the current text scale. Reserve 24 pixels for the icon, 10 before the title, and 12 before the badge. Hide text that does not fit. Below 360 pixels, use 12-pixel horizontal padding; below 400, constrain the badge to retain controls at 320 pixels and enlarged text.

The status badge uses theme container colors and a centered icon/label. It distinguishes Connecting, AI off, and active phases; its tooltip separates scoring and summary provider/model status.

Device-local shared_preferences stores theme mode, preset/custom accent, timeline visibility, Saved view, and backendUrl. ColorScheme.fromSeed generates both light/dark palettes and the scaffold surface. Custom edits apply only on Apply; appearance changes retain feed state and scroll position. Startup restores backendUrl before loading; API_URL supplies its initial default.

## Previews

Collection stores image URLs. News adapters select at most one preview from their existing response:

| Provider | Preview candidates |
| --- | --- |
| RSS | Media thumbnail, image content/enclosure, then inline image |
| Telegram | Photo wrapper |
| Reddit | Preview resolution up to 1,000 pixels, then listing thumbnail |
| X | Photo media, including Scweet image_links; small CDN variant when available |
| Google News | Feed image if present; otherwise text only |

Preview selection neither crawls article pages nor refetches history to backfill images. Compact Saved lists skip image loading.

### Access checks

Before admission, stream a GET for each distinct news preview using the collection client outside transactions. Close the body unread. Each request has a three-second timeout; stop starting probes after twenty seconds per batch. Originals and wallpapers are excluded, and probes create no cache entries.

| Outcome | Action |
| --- | --- |
| HTTP 401/403 | Remove the news preview; retain article text and publication metadata |
| Other failure or unchecked URL | Retain for lazy loading |
| Buffered news | Apply the same policy when admitted |
| Lazy-load 401/403 | Clear the preview and advance the publication change timestamp so clients receive text-only content |
| Wallpaper failure | Retain explicit retry |

### Thumbnail cache

GET /items/{id}/thumbnail resolves the stored URL. A per-key session advisory lock coalesces cache misses without holding a transaction during HTTP.

| Limit | Value |
| --- | --- |
| Input | 20 MiB and 20 megapixels |
| Preview | Preserve aspect ratio; at most 1,000 pixels per edge; WebP quality 82 |
| Smaller supported input | Retain original bytes when smaller than the encoded preview |
| Storage | thumbnail_cache with configurable LRU budget, default 1 GiB |
| Failure | Cache until explicit retry; never fetch the original as a fallback |

## Original downloads

GET /items/{id}/original fetches only the stored original URL on explicit download, streaming unchanged bytes with a filename. Dart downloads to a temporary file with progress, invokes human_attention/downloads, and removes the temporary file on success, cancellation, or error. Originals stay outside the preview cache.

| Platform | Native save handling |
| --- | --- |
| Android | ACTION_CREATE_DOCUMENT |
| Linux | GTK save dialog |
| Windows | IFileSaveDialog with filesystem paths and overwrite confirmation; UTF-8 → UTF-16 paths; copy unchanged bytes |

Windows cancellation returns false; save failures return a platform error. Item routes preserve slashes in source identities: encode the whole ID as one URI component; handlers receive the decoded stored ID.

## Text actions

ItemContextMenu wraps cards and Saved entries. Right-click/long-press offers Copy link, Copy content (title plus full stored text), Copy AI summary (disabled when absent), and Select.

Select opens a scrollable SelectionArea panel with native selection controls, separate from feed gestures and lazy loading. Clipboard actions leave navigation and AI untouched.
