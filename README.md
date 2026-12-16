# Kruggar

A cross-platform personal AI agent: one brain (Kruggar Core) plus connected accounts plus paired
device agents. Start with the design docs:

| Doc | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System design, stack and reasons, execution pipeline, security model, pairing protocol |
| [docs/DATABASE.md](docs/DATABASE.md) | Live schema (migration 0001) and planned tables |
| [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) | Google / Microsoft integration strategy and scopes |
| [docs/PLATFORM_LIMITS.md](docs/PLATFORM_LIMITS.md) | What Android / iOS / Windows / macOS allow, and our supported alternatives |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Phased plan and current slice |

## Current state: Phase 1, slice 1.1 (core API)

What works (`services/core`) and is covered by the test suite:

* Auth: register, login, refresh-token rotation with reuse detection, logout, step-up re-auth, auth rate limiting.
* Conversations, with a task created per instruction and a step per tool call.
* Orchestrator: plan → grants check → risk gate (confirmation / step-up) → execute (timeout) → **independent verify** → report.
* Pause and resume on confirmation, decline, supersede-on-new-message and cancel.
* Encrypted long-term memory: model tools (`memory_save`, `memory_search`, `memory_forget`) plus a user CRUD API, with relevant memories injected into context.
* Audit log; per-user settings (timezone, model, auto-approved category-2 tools).

Slice 1.3 (workers): with `KRUGGAR_REDIS_URL` set, a message or decision queues the task for an
arq worker and returns at once (`status: queued`); progress, streamed reply text, retries and
confirmations arrive over a WebSocket. Without Redis everything runs inline as before.

Slice 1.4 (voice): the chat page has a push-to-talk mic. Speech is transcribed in the browser
(Web Speech API) and sent with `channel: "voice"`. Core then asks the model for a short, plain-text
reply, and the page reads the streamed reply aloud a sentence at a time. Pressing the mic again
stops speech (barge-in). The mic only shows where the browser supports recognition (Chromium,
Safari).

Not built yet: reminders (1.5),
Google (Phase 2), device agents (Phases 3+).

## Core service

```bash
cd services/core
python -m venv .venv && .venv/Scripts/activate      # (source .venv/bin/activate on macOS/Linux)
pip install -e ".[dev]"
python -m pytest -q                                   # unit/integration tests (SQLite)
```

Deploying to staging needs the env vars in `services/core/.env.example`, then:

```bash
pnpm db:migrate          # applies migrations/versions/* (file-first; applied files are frozen)
pnpm infra:up            # Redis via docker compose (task queue + events)
pnpm core:serve          # API
pnpm core:worker         # arq worker (run one or more)
```

Workers: `python -m arq kruggar.worker.WorkerSettings`. One drive per task at a time (Redis lock,
renewed while held). Transient LLM failures (timeouts, 429, 5xx) retry with backoff
(5/10/20/40/60s, 6 tries). A worker that starts re-queues tasks left active; a step that was
mid-execution when a worker died is failed, not re-run. Cancel aborts the job, then waits for the
lock before writing. Live events: `POST /v1/ws-ticket` (60s ticket), then `ws://<core>/v1/ws?ticket=…`.
The Redis worker tests (`tests/test_worker.py`) are skipped if Redis isn't up.
Use `127.0.0.1`, not `localhost`, in `KRUGGAR_REDIS_URL` on Windows.

API overview (`/docs` serves the OpenAPI UI):
`POST /v1/auth/{register,login,refresh,logout,step-up}` · `GET/PATCH /v1/me/settings` ·
`POST/GET /v1/conversations` · `POST /v1/conversations/{id}/messages` · `GET /v1/tasks[/{id}]` ·
`POST /v1/tasks/{id}/cancel` · `POST /v1/ws-ticket` · `WS /v1/ws` · `GET /v1/confirmations` · `POST /v1/confirmations/{id}/decision` ·
`GET/POST/DELETE /v1/memories` · `GET /v1/audit` · `GET /v1/tools`

## Control Center web (`apps/web`, slice 1.2)

Next.js 16 app: sign-in/register, chat with inline approval cards (password step-up for critical
steps), task timeline, approvals, memory manager, audit log.

```bash
pnpm install
pnpm core:serve          # core on :8000 (+ pnpm core:worker if KRUGGAR_REDIS_URL is set)
pnpm web:dev             # http://localhost:3000  (or: pnpm web:build && pnpm web:start)
```

The browser never holds core tokens. `/api/auth/*` route handlers call core and keep the access and
refresh tokens in httpOnly cookies (refresh scoped to `/api/auth`); `/api/core/*` forwards to core's
`/v1` with the access token attached. On a 401 the browser refreshes through one shared request, because
core treats a reused refresh token as theft and revokes every session. Point the app at another core
with `KRUGGAR_CORE_URL` (see `apps/web/.env.example`).

## Deploying to Cloudflare

**Web** (`apps/web`) runs on Cloudflare Workers through OpenNext: https://kruggar-web.olanrewajuillias.workers.dev

```sh
cd apps/web
npx wrangler login            # once
pnpm cf:deploy                # opennextjs-cloudflare build + deploy (keeps dashboard vars)
```

- On Windows, turn on Developer Mode first (Settings → System → For developers): the build creates symlinks.
  Building in place overwrites `apps/web/.next`, so stop a running `next start` first, or build in a separate clone.
- `KRUGGAR_CORE_URL` in `wrangler.jsonc` must point at the deployed core (https). Until it does, sign-in fails.
- `cacheComponents` / `partialPrefetching` are off because OpenNext 1.21 doesn't fully support them yet.

**Core** (`services/core/Dockerfile`) is one image with `KRUGGAR_ROLE=api | worker | all`. The plan is Cloudflare
Containers (Workers Paid plan) running `all`, with a cron trigger that restarts it if Cloudflare stops it,
and Redis on Upstash (fixed plan; arq polls about twice a second). Not deployed yet. To check the image locally:

```sh
cd services/core
docker build --platform linux/amd64 -t kruggar-core .
docker run --env-file <unquoted env file> -e KRUGGAR_ROLE=all -p 8000:8000 kruggar-core
```

## Adding a tool

Subclass `kruggar.tools.base.Tool`. Declare `name`, `description`, `risk` (1/2/3), a pydantic
`Args` model and `requires` grants. Implement `run()` and `verify()`. `verify()` must check the
effect independently (read it back). It must not echo `run()`'s claim. Register it in
`tools/registry.py`.
