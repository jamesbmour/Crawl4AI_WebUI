# Project Structure

Crawl4AI Web UI — a browser-based UI for the [Crawl4AI](https://github.com/unclecode/crawl4ai) library.
React + Vite + Tailwind frontend, FastAPI + SQLite backend, one process serves everything.

## Repository layout

```
crawl4ai_webui/
├── backend/                 # FastAPI app (crawl4ai>=0.7.6,<0.8; Docker runs Python 3.13)
│   ├── app/
│   │   ├── main.py          # FastAPI app, lifespan, router wiring, static serving
│   │   ├── api/             # HTTP route handlers (one module per feature area)
│   │   │   ├── crawl.py     #   crawl job endpoints: single, batch, deep, adaptive
│   │   │   ├── jobs_api.py  #   job listing/detail/SSE stream/artifacts/cancel/delete/export
│   │   │   ├── seed.py      #   URL discovery via AsyncUrlSeeder
│   │   │   ├── extraction.py#   LLM schema generation + offline extraction testing
│   │   │   ├── ask.py       #   LLM Q&A over crawled content (litellm, SSE streaming)
│   │   │   ├── library.py   #   schema library + config profiles CRUD
│   │   │   ├── settings_api.py # app settings (LLM provider config)
│   │   │   ├── collections.py  # collections CRUD + export
│   │   │   ├── schedules.py #   recurring crawl schedules (intervals + cron)
│   │   │   ├── webhooks.py  #   webhook config/testing/delivery history
│   │   │   ├── auth_profiles.py # named auth & session profiles, cookie import
│   │   │   ├── analytics.py # crawl analytics, disk usage, retention/cleanup
│   │   │   ├── keys_api.py  # API key management
│   │   │   └── mcp_server.py# built-in MCP JSON-RPC server at /mcp
│   │   ├── core/            # business logic (no HTTP concerns here)
│   │   │   ├── mapping.py   #   ★ UI options → crawl4ai config objects (single translation point)
│   │   │   ├── runners.py   #   job runner factories that drive crawl4ai per job type
│   │   │   ├── jobs.py      #   in-process job manager, asyncio tasks, SSE fan-out
│   │   │   ├── storage.py   #   SQLite persistence (jobs, results, schemas, profiles)
│   │   │   ├── results.py   #   serialize CrawlResult for API + persist artifacts
│   │   │   ├── crawler_pool.py # shared AsyncWebCrawler pool keyed by BrowserOptions
│   │   │   ├── crawl_attempts.py # retry transient page failures
│   │   │   ├── crawl_streams.py  # keep 0.7.x streaming dispatch scoped to a crawl
│   │   │   ├── scheduler.py # in-process recurring crawl scheduler
│   │   │   ├── settings.py  # app settings at data/settings.json, ensure_dirs(), DB_PATH, ARTIFACTS_DIR
│   │   │   ├── webhooks.py  # outbound delivery (JSON/Slack/Discord, HMAC signing)
│   │   │   └── auth.py      # optional API-key middleware for /api and /mcp
│   │   └── models/
│   │       └── schemas.py   # Pydantic request/response models (mirror frontend config keys)
│   ├── tests/               # pytest suite (asyncio_mode = auto)
│   │   ├── test_api.py
│   │   ├── test_mapping.py
│   │   ├── test_new_features.py
│   │   └── test_startup.py
│   ├── conftest.py          # puts backend/ on sys.path
│   ├── requirements.txt / requirements-dev.txt
│   ├── Dockerfile.vercel    # container entrypoint for Vercel deployment
│   └── pytest.ini
├── frontend/                # React 18 + Vite 5 + TypeScript + Tailwind 3
│   ├── src/
│   │   ├── main.tsx         # entry point
│   │   ├── App.tsx          # HashRouter + nav + route table (single source for pages)
│   │   ├── index.css        # Tailwind entry + custom styles
│   │   ├── lib/
│   │   │   ├── api.ts       # ★ fetch wrapper for all backend calls (ApiError, auth header, prune)
│   │   │   ├── config.ts    # ★ declarative crawl-option definitions (mirrors backend schemas 1:1)
│   │   │   └── codegen.ts   # generates Python/cURL/TS snippets from crawl configs
│   │   ├── pages/           # one page per route
│   │   │   ├── ScrapePage.tsx    # /            single URL crawl
│   │   │   ├── BatchPage.tsx     # /batch       multi-URL batch
│   │   │   ├── DeepCrawlPage.tsx # /deep        deep crawl
│   │   │   ├── AdaptivePage.tsx  # /adaptive    adaptive crawl
│   │   │   ├── DiscoveryPage.tsx # /discovery   URL seeding
│   │   │   ├── ExtractionPage.tsx# /extraction  schema + extraction testing
│   │   │   ├── AskPage.tsx       # /ask         LLM Q&A over results
│   │   │   ├── JobsPage.tsx      # /jobs        job history
│   │   │   ├── JobDetailPage.tsx # /jobs/:jobId job detail + artifacts
│   │   │   ├── SchedulesPage.tsx # /schedules   recurring crawls
│   │   │   ├── SearchPage.tsx    # /search      search crawled content
│   │   │   ├── AnalyticsPage.tsx # /analytics   usage + disk metrics
│   │   │   └── SettingsPage.tsx  # /settings    LLM provider, API keys, webhooks, profiles
│   │   └── components/      # shared UI
│   │       ├── ConfigPanel.tsx   # crawl options form (driven by lib/config.ts)
│   │       ├── ResultTabs.tsx / ResultPreview.tsx # result display
│   │       ├── CrawlProgress.tsx # SSE progress UI
│   │       ├── ExtractionEditor.tsx / CodeEditor.tsx / CodeSnippetModal.tsx
│   │       ├── LinkGraph.tsx     # link graph visualization
│   │       ├── JsonBlock.tsx / Field.tsx / shared.tsx # misc
│   │       ├── useCrawlSettings.ts / useJob.ts # hooks
│   ├── index.html
│   ├── vite.config.ts       # dev proxy: /api and /mcp → http://127.0.0.1:8742
│   ├── tailwind.config.js / postcss.config.js / tsconfig.json
│   └── package.json         # scripts: dev, build (tsc --noEmit && vite build), preview
├── scripts/                 # setup/dev/prod/test shell scripts + .desktop launchers (Linux)
├── data/                    # runtime data — gitignored, created on first run
│   ├── app.db               # SQLite (jobs, results, schemas, profiles)
│   ├── settings.json        # LLM provider config, defaults
│   └── artifacts/           # per-job artifact files (screenshots, HTML, etc.)
├── docs/                    # project documentation (architecture, api-reference, config, …)
├── run.sh                   # ★ primary entry script: setup | dev | prod | backend | test
├── Dockerfile               # full-app image (frontend build + backend serve)
├── vercel.json              # Vercel deployment: frontend service + backend container, /api rewrite
├── AGENTS.md                # agent instructions for this repo
└── README.md                # user-facing docs
```

## Key entry points

| What | Where |
|---|---|
| Backend app | `backend/app/main.py` — `app` (FastAPI), lifespan starts scheduler + opens DB |
| All backend routes | `backend/app/api/*.py`, mounted with `prefix="/api"` in `main.py`; MCP server mounts at `/mcp` without prefix |
| UI → crawl4ai translation | `backend/app/core/mapping.py` — the only place UI options become crawl4ai config |
| Job lifecycle | `backend/app/core/jobs.py` (manager) → `core/runners.py` (per-type runners) → `core/results.py` (serialization) → `core/storage.py` (persistence) |
| Frontend entry | `frontend/src/main.tsx` → `App.tsx` (routes) |
| All frontend → backend calls | `frontend/src/lib/api.ts` |
| Crawl option definitions | `frontend/src/lib/config.ts` (mirrors `backend/app/models/schemas.py` keys 1:1) |
| Runtime data location | `backend/app/core/settings.py` — `DB_PATH`, `ARTIFACTS_DIR`, `data/settings.json` |

## How the pieces talk

- **Dev mode:** Vite dev server on `:5173` proxies `/api` and `/mcp` to the backend on `:8742` (`frontend/vite.config.ts`).
- **Prod mode:** `npm run build` outputs to `frontend/dist/`; FastAPI serves it as static files from `main.py` (`FRONTEND_DIST`), everything on `:8742`.
- **Routing:** frontend uses `HashRouter` (works from any static host); backend REST under `/api/*`; MCP JSON-RPC at `/mcp`.
- **Job flow:** API endpoint creates a job (`core/jobs.py`) → runner task drives crawl4ai (`core/runners.py` via `core/mapping.py` + `core/crawler_pool.py`) → results serialized (`core/results.py`) → stored in SQLite (`core/storage.py`) + artifacts on disk (`data/artifacts/`) → progress streamed to the UI over SSE.

## Commands

All commands run from the repo root:

```bash
./run.sh setup    # one-time: venv, deps, playwright browsers, npm install
./run.sh dev      # backend :8742 (reload) + Vite :5173
./run.sh prod     # build frontend, serve everything from backend :8742
./run.sh backend  # backend only
./run.sh test     # pytest (backend/.venv/bin/python -m pytest tests)
```

- Frontend typecheck/build: `cd frontend && npm run build` (runs `tsc --noEmit` first).
- Backend tests: `cd backend && .venv/bin/python -m pytest tests -q`.
- `scripts/setup.sh`, `scripts/dev.sh`, `scripts/prod.sh`, `scripts/test.sh` are wrappers around the same flows (used by the `.desktop` launchers).

## Conventions worth knowing

- **Config keys mirror 1:1** between `frontend/src/lib/config.ts` and `backend/app/models/schemas.py`. Changing a crawl option means touching both, plus `core/mapping.py`.
- **`backend/app/core/` is HTTP-free**; route handlers live only in `backend/app/api/`.
- **`data/` is gitignored** — it is runtime state (DB, settings, artifacts), never source.
- Tests live only in `backend/tests/`; the frontend has no test suite (typecheck via `tsc --noEmit` is the check).