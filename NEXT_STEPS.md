# Kruggar: Remaining Work (updated 2026-12-13)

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

## Blocker (you, superseded by the Gemini switch)
- **The OpenAI account has no credits.** Every model returns `429 You have no credits remaining`. Add credits at platform.openai.com/settings/organization/billing.
  - Alternative: Neon AI Gateway (the project is on aws-us-east-2, which is supported). That needs a provider adapter.
- **Rotate the secrets** that were written into `.env.example` and shown in the chat: the OpenAI key and the Neon DB password.

## Next tasks, in order
1. **After credits are added, rerun the smoke test:**
   `cd services/core && .venv/Scripts/python scripts/smoke_staging.py`
   - Expected results: a reply to "are you there"; `memory_save` succeeded with verified=true; `memory_forget` pauses for confirmation, then gets deleted after approval.
2. **Commit** on a feature branch. Never commit `.env`.
3. **Slice 1.2:** web Control Center (Next.js): sign-in, chat, task timeline, confirmation cards, memory manager, audit view.
4. **Then follow `docs/ROADMAP.md`:** 1.3 Redis workers and WebSocket, 1.4 voice, 1.5 reminders, Phase 2 Google.
5. **Choose where core will be hosted** so staging checks can run there instead of on this machine.
