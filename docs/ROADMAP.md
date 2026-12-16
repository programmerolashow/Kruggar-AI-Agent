# Kruggar — Phased Implementation Plan

Each phase ships as small, verifiable slices. Each slice ends with passing tests and a staging check.

## Phase 1 — Core assistant
| Slice | Scope | Done when |
|---|---|---|
| **1.1** ✅ | Core API: auth (register/login/refresh rotation/step-up), conversations, orchestrator (plan → gate → execute → verify), risk policy + confirmations, encrypted memory + memory tools, audit log, migration 0001 | `pytest` green, incl. migration parity test |
| **1.2** ✅ | Control Center web (Next.js): sign-in, chat, task timeline, confirmation cards, memory manager, audit view | Staging walk with screenshots |
| **1.3** ✅ | Redis + arq workers; task events over WebSocket; cancel; retries; streaming replies | Task survives API restart |
| **1.4** ✅ | Voice: push-to-talk in web (STT → orchestrator → TTS), barge-in | "Hey Kruggar, are you there?" → spoken reply |
| 1.5 | Reminders (`reminders` table, worker delivery via web push) | Reminder fires on time on staging |

## Phase 2 — Google ecosystem
2.1 OAuth + token vault + `PermissionChecker` backed by `connected_accounts` · 2.2 Calendar (list,
free/busy, create + Meet, verify) · 2.3 Gmail (search, read, urgent triage, draft, send) · 2.4
Contacts + Drive + Docs + Tasks · 2.5 Multi-step demo: "schedule a meeting with my teammates
tomorrow" end to end with confirmation.

## Phase 3 — Windows agent
3.1 Pairing protocol + `devices`/`permission_grants`/`device_commands` + device WebSocket hub ·
3.2 .NET tray agent: launch app/folder, lock, screenshot, storage report · 3.3 file search +
organize Downloads (category 2, with preview) · 3.4 dev-environment profiles ("open my project").

## Phase 4 — Android agent
Kotlin app: pairing, push-to-talk + opt-in wake word, launch apps, settings panels, notification
listener, lock (accessibility), ring/locate.

## Phase 5 — Cross-device intelligence
Online-aware tool routing, queued commands, cross-device notifications, shared context.

## Phase 6 — Advanced
Proactive monitors, Playwright browser tasks via desktop agent, Microsoft Graph, semantic memory,
smart home (Home Assistant API).

## Phase 7 — Apple
iOS app (App Intents/Shortcuts), macOS agent (AX, NSWorkspace).

## Open decisions / blockers
* **Staging environment does not exist yet.** It needs a Postgres instance, a host for core, and
  `KRUGGAR_*` secrets. Until it exists, verification is limited to automated tests.
* **LLM provider account:** Gemini API key needed (`KRUGGAR_GEMINI_API_KEY`).
* Google Cloud project + OAuth consent screen (Phase 2).
