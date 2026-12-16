# Kruggar: Remaining Work (updated 2026-12-15)

## Where things stand
- **Phase 1 slice 1.1 (core API) is built.** 25 tests pass locally.
- **Staging DB (Neon, the URL in `services/core/.env`) is migrated to `0002_default_model_gpt55`.**
  - The live schema matches the ORM models; this was checked with alembic `compare_metadata` against Postgres 18.
- **Asyncpg now accepts Neon's raw URL** (`kruggar/db.py: normalize_db_url`).
  - `sslmode` and `channel_binding` are removed and TLS is passed as `ssl=True`.
  - Pooler hosts get statement caching off and unique prepared-statement names.
- **Staging smoke test results:** registration, conversations and tasks write to Neon correctly. Every chat turn fails at OpenAI, which is the blocker below.
- **Decisions made:**
  - This Neon DB is the staging DB.
  - Kruggar keeps its own auth. The `neon_auth` schema in the project is unused and can be turned off in the Neon console.
- **Default model is now `gpt-5.5`.** OpenAI deprecated `gpt-5` (it now returns 404). The default is one constant, `models.DEFAULT_LLM_MODEL`, plus the server default from migration 0002. Users can change it with `PATCH /v1/me/settings`.
- Nothing is committed yet.

## Update 2026-12-14: switched to Gemini
- The LLM provider is now Gemini (`kruggar/agent/gemini_provider.py`, OpenAI-compatible endpoint). The OpenAI provider has been removed.
- Env var `KRUGGAR_GEMINI_API_KEY` replaces `KRUGGAR_OPENAI_API_KEY`. Default model is `gemini-4-hydrogen` (migration `0003_default_model_gemini`, which also moves users off `gpt-*` ids).
- Gemini thought signatures (`extra_content` on tool calls) are stored with the assistant message and replayed. Without them, multi-step tool calls fail with a 400.
- Staging Neon has **not** been migrated to 0003 yet.
- The OpenAI credits blocker below no longer applies.

## Update 2026-12-14: slice 1.2 (web Control Center) built
- `apps/web` (Next.js 16): sign-in/register, chat with inline approval cards, task timeline, approvals, memory manager, audit log.
- Tokens live in httpOnly cookies behind `/api/auth/*`; `/api/core/*` forwards to core. Refresh is single-flight in the browser (core revokes all sessions when a refresh token is reused).
- Staging Neon is at `0003_default_model_gemini` (head); `alembic current` checked 2026-12-14.
- Walked against core + staging Neon with screenshots: register, chat → `memory_save` (verified), task timeline, memory list, forget → approval card → approve → resumed and deleted, approvals history, audit trail, sign out, wrong-password error, sign in.
- **Not walked: password step-up.** No risk-3 (critical) tool exists yet, so the step-up card path is untested in a browser.
- `next dev` crashes on this Windows machine (Turbopack can't spawn its CSS worker, `0xc0000142`); the walk used `pnpm web:build && pnpm web:start`.
- Gemini is slow and flaky from here: turns took 20s to 3 minutes, and one returned 503. Slice 1.3 (workers + streaming) is what fixes the UX of long turns.
- Confirmation summaries from core are raw tool calls (`memory_forget({"memory_id": ...})`). Core should write a human sentence; small core change.

## Update 2026-12-15: slice 1.3 (workers + live events) built
- Redis in `docker-compose.yml` (`pnpm infra:up`); `KRUGGAR_REDIS_URL=redis://127.0.0.1:6379/0` in core `.env`.
- Orchestrator split: `start_task` / `apply_decision` record; `drive` does the work and is safe to re-run. `kruggar/runner.py` dispatches inline (no Redis) or to arq (`kruggar/worker.py`).
- Events (`kruggar/events.py`) publish only after commit; `/v1/ws` forwards them. Reply text streams from Gemini as `reply.delta`.
- Migration `0004_task_status_queued` adds the `queued` status. **Staging Neon is at 0004** (checked 2026-12-15). The old CHECK was named `ck_tasks_ck_tasks_status` (naming convention applied twice in 0001); 0004 replaces it with `ck_tasks_status`.
- Verified live against staging Neon + real Gemini: streaming reply, parallel tool calls over streaming (thought signatures OK), task finished while the API was killed, worker hard-killed mid-job then recovered by a new worker (~45s), browser walk (streaming bubble, Queued/Thinking status, Cancel aborts the job).
- Tests: 47 (6 need Redis and skip without it).
- Known follow-ups:
  - The WS ticket sits in the URL, so uvicorn's access log records it. It lives 60s and is reusable within that; make it single-use (jti in Redis) or turn off access logs for `/v1/ws`.
  - The Tasks and Approvals pages don't listen to events yet; only Chat does.
  - Auth rate limiting is still in-process; move it to Redis now that Redis exists.

## Update 2026-12-16: slice 1.4 (voice) built
- STT and TTS run in the browser (Web Speech API, `apps/web/src/lib/voice.ts`). No new keys or server audio path.
- Core: `channel` on messages/tasks (migration `0005_task_channel`, **staging Neon at 0005**). Voice turns get spoken-reply prompt rules.
- Web: mic button, interim transcript, reply spoken sentence by sentence as it streams, approval prompts spoken, barge-in on mic press.
- Walked on core + staging + real Gemini with a stubbed SpeechRecognition and a spy on speechSynthesis (automation can't drive a real mic): "hey kruggar are you there" → "Hey! Yes, I'm here." / "What can I help you with?" spoken as two utterances; mic press cancelled speech. **Not yet tried with a real microphone and speakers**; please try it in Chrome.
- Gemini took 150s on that turn. Latency, not voice, is now the main UX problem; consider a faster default model for voice turns (a user_settings column).
- Also fixed: a hydration warning caused by an extension attribute on <body>; the chat status rolling back to "Queued" when events beat the POST response.

## Blocker (you, superseded by the Gemini switch)
- **The OpenAI account has no credits.** Every model returns `429 You have no credits remaining`. Add credits at platform.openai.com/settings/organization/billing.
  - Alternative: Neon AI Gateway (the project is on aws-us-east-2, which is supported). That needs a provider adapter.
- **Rotate the secrets** that were written into `.env.example` and shown in the chat: the OpenAI key and the Neon DB password.

## Next tasks, in order
1. **After credits are added, rerun the smoke test:**
   `cd services/core && .venv/Scripts/python scripts/smoke_staging.py`
   - Expected results: a reply to "are you there"; `memory_save` succeeded with verified=true; `memory_forget` pauses for confirmation, then gets deleted after approval.
2. **Commit** on a feature branch. Never commit `.env`.
3. ~~Slice 1.2: web Control Center~~ done (see above). Follow-ups: ~~human-readable confirmation summaries in core~~ done 2026-12-15; walk step-up once a critical tool exists.
4. **Then follow `docs/ROADMAP.md`:** ~~1.3 Redis workers and WebSocket~~ done, ~~1.4 voice~~ done, 1.5 reminders, Phase 2 Google.
5. **Choose where core will be hosted** so staging checks can run there instead of on this machine.
