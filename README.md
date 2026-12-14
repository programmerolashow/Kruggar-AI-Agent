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

Not built yet: workers/WebSocket streaming (1.3), voice (1.4), reminders (1.5),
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
pnpm core:serve
```

API overview (`/docs` serves the OpenAPI UI):
`POST /v1/auth/{register,login,refresh,logout,step-up}` · `GET/PATCH /v1/me/settings` ·
`POST/GET /v1/conversations` · `POST /v1/conversations/{id}/messages` · `GET /v1/tasks[/{id}]` ·
`POST /v1/tasks/{id}/cancel` · `GET /v1/confirmations` · `POST /v1/confirmations/{id}/decision` ·
`GET/POST/DELETE /v1/memories` · `GET /v1/audit` · `GET /v1/tools`

## Control Center web (`apps/web`, slice 1.2)

Next.js 16 app: sign-in/register, chat with inline approval cards (password step-up for critical
steps), task timeline, approvals, memory manager, audit log.

```bash
pnpm install
pnpm core:serve          # core on :8000
pnpm web:dev             # http://localhost:3000  (or: pnpm web:build && pnpm web:start)
```

The browser never holds core tokens. `/api/auth/*` route handlers call core and keep the access and
refresh tokens in httpOnly cookies (refresh scoped to `/api/auth`); `/api/core/*` forwards to core's
`/v1` with the access token attached. On a 401 the browser refreshes through one shared request, because
core treats a reused refresh token as theft and revokes every session. Point the app at another core
with `KRUGGAR_CORE_URL` (see `apps/web/.env.example`).

## Adding a tool

Subclass `kruggar.tools.base.Tool`. Declare `name`, `description`, `risk` (1/2/3), a pydantic
`Args` model and `requires` grants. Implement `run()` and `verify()`. `verify()` must check the
effect independently (read it back). It must not echo `run()`'s claim. Register it in
`tools/registry.py`.
