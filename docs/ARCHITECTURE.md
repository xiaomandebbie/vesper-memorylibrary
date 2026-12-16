# Architecture

## Request flow

```text
Browser
  ├─ /login, /setup, /invite           Flask auth / invitation pages
  ├─ /proto/home.html                  3D home shelf shell (iframe)
  │    └─ /proto/shelf.html            Three.js scene
  │         └─ /proto/js/shelf-books.js generated shelf metadata
  ├─ /proto/float.html                  memory manuals, "查看聊天原句"
  ├─ /chats                             chat transcript postcard
  ├─ /admin (馆长日志)                  owner-only curator log
  └─ /api/...                           search, bookmarks, activity, updates
```

`app.py` owns authentication, routes, CSRF, settings, invitations, sealing, activity logs, and the chat-admin endpoints.

`prototype_data.py` builds JSON-serializable payloads for the 3D home page:

- approved memories and their covers, tags, annotations, notes and history
- daily surfacing picks
- reader profiles
- countdown events and visualization stats
- `TAG_GRAPH`: keyword/tag co-occurrence nodes and edges for the second visualization page

The daily heart list uses a connection-aware weighted pick: each memory's human-set weight is multiplied by a normalized value derived from the mean co-occurrence strength of its tags. The graph is rebuilt from the current approved memories on every payload build, so new keywords enter the network automatically.

## Memory growth and feedback

`memories.weight` is the human-adjustable 1–10 baseline. Three counters (`view_count`, `search_count`, `feedback_score`) feed a derived effective weight:

- views and search hits use logarithmic growth, so frequent activity has diminishing returns;
- feedback scores add or subtract a small amount;
- a memory also inherits a share of the growth of first-degree related memories sharing a tag;
- the total auto correction is capped, and the effective weight is clamped to 1–10.

`apply_activity_weights()` computes this in the prototype payload, while `effective_activity_weights()` provides the same map to the server-rendered memory library and daily picks. The chat results page posts relevance feedback to `/api/chat-feedback`; linked memories are found through `source_ref.source_message_ids`. Feedback is also written to the activity log.

## Progressive payloads

The home page requests `memory-library-data.js?detail=summary`. In this mode the payload omits each memory's `story`, `notes`, `annotations`, and `history`; the server also skips the annotation and history queries. The full story and notes are loaded when a memory is opened in the floating reader. Opening the home memory library fetches `/api/memory-search-index` lazily so full-story search still works without putting all stories into the initial payload.

The keyword network layout runs in `prototype/js/graph-layout-worker.js`. The worker imports the local D3 force modules, runs the same 80-tick simulation, and posts node coordinates back to the main thread. The canvas renders after coordinates arrive; browsers without Worker support fall back to the synchronous layout.

## Host isolation

For a subdomain deployment, three independent controls should be enabled:

- the reverse proxy exposes only the exact subdomain with its own certificate and does not share the apex vhost;
- `ALLOWED_HOSTS` rejects any request whose Host is not in the configured list, even if it reaches the app directly;
- `SESSION_COOKIE_NAME` uses a `__Host-` prefix and `SESSION_COOKIE_SECURE=1`, so the browser confines the cookie to that exact HTTPS host with no Domain attribute.

Flask already sets `SESSION_COOKIE_HTTPONLY` and `SESSION_COOKIE_SAMESITE=Lax`; no `Domain` is configured by default.

## PWA

`prototype/manifest.webmanifest` is served from the domain root (scope `/`) with `display: standalone`, `start_url: /`, theme colors matching the library, and normal plus maskable icons under `prototype/assets/icons/`. The home and login pages link the manifest and include the iOS standalone metadata and apple-touch-icon.

`prototype/sw.js` is served at `/sw.js` with root scope. It caches only static files under `/proto/css/`, `/proto/assets/` (excluding videos), and `/proto/js/` (excluding the dynamic `memory-library-data.js` and `shelf-books.js`); API, login, HTML, and chat requests are left to the network. Existing home-screen shortcuts created before the manifest was added need to be removed and re-added once.

`chat_search.py` reads the separate `chat.db`, provides FTS5 keyword retrieval and optional semantic ranking with cached embeddings. `chat_stats.py` also reads `chat.db` only, and writes the small visualization payload.

## Data directories

| Path | Contents | Git |
| --- | --- | --- |
| `data/memory.db` | users, memories, tags, annotations, revisions, settings, invites, activity | ignored |
| `data/chat.db` | chat meta, messages, chunks, FTS5 index, optional embeddings | ignored |
| `data/chat_stats.json` | precomputed visualization payload | ignored |
| `data/uploads/` | uploaded memory images | ignored |
| `data/memory_candidates/` | optional AI extraction output | ignored |

The default demo seed uses fully synthetic data. Real chat exports and embedding API keys are supplied only through local environment files and are never committed.

## Memory payload

The home page receives one JSON object through `/proto/js/memory-library-data.js`. The current shape is intentionally straightforward:

```text
TODAY
PROFILES
COUNTDOWN
CHAT_STATS
MEMORIES
SURFACING
BOOKS
REAL
```

`MEMORIES` is the largest field. A good next optimization is to return only summaries at first and fetch the complete story/annotations/history when a memory is opened.

## Chat index

The import script creates a single-talker chat index:

```text
chat_meta       session labels and counts
chat_messages   normalized messages
chat_chunks     overlapping context chunks
chat_chunks_fts FTS5 trigram index
```

Searches return chunks plus their nearby messages. A memory can point to a chat chunk through its `source_ref` JSON:

```json
{
  "source_message_ids": [1, 2, 3],
  "source_excerpt": "an exact excerpt",
  "title_en": "English title",
  "short_title": "Short title",
  "short_title_en": "Short English title"
}
```

## Optional AI

`SILICONFLOW_API_KEY` is the only AI credential consumed by the app. Without it:

- the UI remains fully usable;
- semantic chat search is disabled and keyword search is used;
- memory and chat pages continue to work.

No API key is stored in the repository.

## Demo seed

`scripts/seed_demo.py` creates both databases plus `chat_stats.json`. It uses generic names, synthetic messages, synthetic memories and clearly example annotations. The synthetic chat includes one memory source reference so the “查看聊天原句” flow can be exercised immediately.

## WeChat / desktop updater

The updater is optional and intentionally isolated in `scripts/`:

1. decrypt local WeChat databases using your own external tooling;
2. rebuild `data/chat.db`;
3. upload/import on a server over SSH;
4. run the embedding/extraction/candidate pipeline;
5. restart the Flask service.

All hostnames and paths are supplied by environment variables. No production host or account is embedded in the repository.
