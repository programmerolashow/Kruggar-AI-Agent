# Kruggar — Database Design (PostgreSQL)

Conventions: UUID primary keys, `timestamptz` everywhere, JSONB for structured payloads, and
`user_id` on every user-owned row (so isolation filters never need a join). Feature configuration
lives in DB columns. Env vars hold only secrets and infrastructure (DB URL, keys).

Migrations are file-first (`services/core/migrations/versions`) and applied with `pnpm db:migrate`.
Applied migration files are frozen. Any change is a new file. Grants and tightenings never share a
migration.

## Phase 1 tables (migrations `0001_phase1_core`, `0002_default_model_gpt55`, `0003_default_model_gemini`)

| Table | Purpose | Key columns |
|---|---|---|
| `users` | Account | `email` (unique, lower-cased), `password_hash` (argon2id), `display_name`, `disabled_at` |
| `user_settings` | Per-user feature config | `timezone`, `llm_model`, `auto_approved_tools` (JSONB list, category 2 only), `memory_enabled` |
| `sessions` | Refresh-token sessions | `refresh_token_hash` (sha256, unique), `expires_at`, `revoked_at`, `user_agent`, `ip` |
| `conversations` | Chat threads | `title` |
| `messages` | Model-visible history (also the pause/resume state) | `seq` (unique per conversation), `role` ∈ user/assistant/tool, `content`, `tool_calls` JSONB, `tool_call_id`, `task_id` |
| `tasks` | One per instruction | `instruction`, `status` ∈ understanding/planning/awaiting_permission/awaiting_confirmation/executing/verifying/completed/failed/cancelled, `summary`, `error`, `completed_at` |
| `task_steps` | One per tool call | `seq`, `tool_name`, `tool_call_id`, `arguments`, `risk_level` (1–3), `status` ∈ pending/awaiting_confirmation/executing/verifying/succeeded/failed/blocked/declined/cancelled, `result`, `verified`, `verification_detail`, `error`, `approved_at` |
| `confirmations` | Human approval gate | `step_id` (unique), `summary`, `status` ∈ pending/approved/declined/expired, `requires_step_up`, `expires_at`, `decided_at` |
| `memories` | Long-term, user-approved memory | `kind` ∈ preference/fact/routine/contact/project, `content_ciphertext` (Fernet), `source` ∈ user_explicit/assistant_saved, `last_used_at` |
| `audit_events` | Append-only audit | `actor` ∈ user/assistant/system/device, `action`, `target_type`, `target_id`, `detail` JSONB, `ip` |

## Planned tables, not yet migrated

| Phase | Table | Purpose |
|---|---|---|
| 2 | `connected_accounts` | `provider` (google/microsoft), `external_account_id`, `email`, `scopes` text[], `status` |
| 2 | `oauth_tokens` | `account_id`, `access_token_ciphertext`, `refresh_token_ciphertext`, `expires_at` |
| 2 | `reminders` | `due_at`, `text`, `channel`, `delivered_at` (delivered by workers) |
| 3 | `devices` | `name`, `type`, `os`, `os_version`, `public_key` (Ed25519), `agent_version`, `status`, `last_seen_at`, `revoked_at` |
| 3 | `device_pairings` | `code_hash`, `expires_at`, `consumed_at`, `device_id` |
| 3 | `device_capabilities` | `device_id`, `capability` (e.g. `desktop.app.launch`), `available` |
| 3 | `permission_grants` | `user_id`, `subject_type` (device/account), `subject_id`, `capability`, `granted_at`, `revoked_at`. Read by `PermissionChecker` |
| 3 | `device_commands` | `device_id`, `step_id`, `envelope`, `nonce` (unique), `status`, `sent_at`, `acked_at`, `result` |
| 6 | `monitors` | User-configured proactive watchers (source, rule, schedule, enabled) |
| 6 | `notifications` | `kind`, `title`, `body`, `read_at`, `delivered_channels` |

## Notes

* `messages.content` is not encrypted at the application level in slice 1 (it relies on host
  at-rest encryption). Memory and OAuth tokens are encrypted. Encrypting message content is
  tracked for Phase 2 once Gmail bodies start flowing through history.
* Memory search decrypts the user's memories in-process and ranks them by keyword overlap. Per-user
  volume is small (hundreds of rows). Semantic search (pgvector over encrypted-at-rest embeddings)
  comes in Phase 6.
