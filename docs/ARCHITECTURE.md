# Kruggar — Technical Architecture

Status: v0.1 (Phase 1, slice 1). Owner: engineering. Last updated 2026-12-13.

## 1. What Kruggar is

Kruggar is a personal agent, not a chatbot. One account holds one **brain** (Kruggar Core) in the
cloud, a set of **connected accounts** (Google, Microsoft, …) and a set of **paired device agents**
(Windows, Android, macOS, iOS). The brain turns an instruction into a plan of tool calls. It routes
each call to the right executor: a cloud integration, a device agent, or a built-in tool. It gates
each call on permissions and risk, executes it, **verifies the result independently**, and reports
back.

```
            ┌──────────────────── Kruggar Control Center (Next.js web, mobile UIs) ───────────────┐
            │  chat + voice · task timeline · confirmations · devices · accounts · memory · audit  │
            └───────────────────────────────┬──────────────────────────────────────────────────────┘
                                            │ HTTPS (REST) + WebSocket (task/stream events)
┌───────────────────────────────────────────▼──────────────────────────────────────────────────────┐
│ KRUGGAR CORE  (Python 3.12+ · FastAPI · SQLAlchemy async · PostgreSQL · Redis)                    │
│                                                                                                   │
│  Intelligence layer      Orchestration layer           Policy layer           Data layer         │
│  ─ LLM provider adapter  ─ task state machine          ─ permission checker   ─ users/sessions    │
│  ─ prompt + context      ─ tool registry               ─ risk policy (1/2/3)  ─ conversations     │
│  ─ memory retrieval      ─ executor + timeouts         ─ confirmations        ─ tasks/steps       │
│                          ─ verifier                    ─ step-up auth         ─ memories (enc.)   │
│                          ─ pause/resume                ─ audit log            ─ devices, grants   │
│                                                                                                   │
│  Connect (integrations)              Device hub                                                   │
│  ─ OAuth 2.0 token vault (enc.)      ─ pairing (QR / one-time code)                               │
│  ─ Google: Gmail, Calendar, …        ─ per-device Ed25519 identity                                │
│  ─ Microsoft Graph (later)           ─ outbound WebSocket from agents (no inbound ports)          │
│                                      ─ signed command envelopes, capability registry              │
└────────────┬───────────────────────────────────────┬──────────────────────────────────────────────┘
             │ Google / Microsoft APIs                 │ WSS (agent dials out)
             ▼                                         ▼
     Cloud services                   ┌──────────────┬──────────────┬──────────────┬──────────────┐
                                      │ Windows agent│ Android agent│ macOS agent  │ iOS app      │
                                      │ C# / .NET    │ Kotlin       │ Swift        │ Swift        │
                                      └──────────────┴──────────────┴──────────────┴──────────────┘
```

## 2. Technology choices (with reasons)

| Component | Choice | Why |
|---|---|---|
| Core API | **Python + FastAPI**, async SQLAlchemy 2 | Best LLM/voice ecosystem; async suits long LLM calls and WebSockets. |
| Orchestration | **Custom state machine** (not LangGraph) | We need a persisted pause/resume for confirmations, an independent verify step, and per-call risk gating. A ~400-line explicit loop is easier to audit and test than a framework graph. We can revisit if we need parallel branches. |
| LLM | **Provider adapter**; Gemini (via its OpenAI-compatible endpoint, thought signatures persisted on tool calls) | The model sits behind one `LLMProvider` interface. The model name is a DB column (`user_settings.llm_model`), not an env var. |
| Database | **PostgreSQL** (JSONB, UUID) | Relational integrity for users, devices, grants and tasks. |
| Queue / pub-sub | **Redis** (arq workers + pub/sub) | Background tasks, retries, fan-out of task events to WebSocket nodes. Arrives in slice 3. |
| Realtime | **WebSockets** | Device agents dial out to Core, so this works behind NAT with no open inbound ports. |
| Web | **Next.js + TypeScript** | Control Center. Rounded-full buttons, no shadows, Solar icons. |
| Windows agent | **C# / .NET 8** | UI Automation, `LockWorkStation`, Shell APIs and a Windows Service host are first-class here. |
| Android | **Kotlin** (native) | Accessibility, NotificationListener, foreground services and intents need native code. |
| iOS / macOS | **Swift** | App Intents and Shortcuts on iOS; Accessibility and NSWorkspace on macOS. |
| STT / TTS | Whisper-compatible STT, OpenAI TTS (adapter) | Server-side for quality. On-device wake word (see PLATFORM_LIMITS). |
| Wake word | Porcupine (Picovoice) or openWakeWord, on device | Wake-word detection must run locally. Streaming the mic to the cloud is unacceptable. |
| Browser automation | Playwright, run by the desktop agent | Uses the user's machine and sessions. Never a shared cloud browser holding user cookies. |
| Migrations | Alembic, invoked by `pnpm db:migrate` | File-first. Applied files are frozen. |

## 3. Service boundaries

* **core** (`services/core`): the only component that talks to the LLM, holds OAuth tokens and
  decides what runs. It is stateless across requests, with all state in Postgres.
* **workers** (slice 3): the same codebase run as arq workers. They run long tasks, retries,
  proactive monitors and reminder delivery.
* **device agents** (`agents/*`): thin executors. They hold no LLM and no cloud tokens. They accept
  only signed commands for capabilities the user granted *on that device*, execute them locally,
  and return a result plus their own verification evidence.
* **web** (`apps/web`): a pure client of the core API.

## 4. The execution pipeline

Each user instruction creates a `task`. Each tool call the model makes becomes a `task_step`.

```
understanding → planning → [awaiting_permission] → [awaiting_confirmation] → executing → verifying
                    ▲                                                                       │
                    └──────────────── next model turn with verified tool results ───────────┘
                                                        │
                                        completed │ failed │ cancelled
```

1. **Receive.** The user message is stored and a task is created (`understanding`).
2. **Plan.** The model gets the system policy, the user's approved memories, the recent history and
   the tool schemas (`planning`).
3. **Gate.** For each tool call the orchestrator:
   * validates the arguments against the tool's schema,
   * checks the required grants (connected account, device capability). If any are missing, the
     step is `blocked` and the model is told what the user must connect,
   * applies the risk policy (§5). It pauses with a `confirmation` row if approval is needed.
4. **Execute.** The tool runs with a timeout.
5. **Verify.** Every tool implements `verify()`, an *independent* read-back. For example, re-read
   the created calendar event, or confirm the window process exists. Only `ok && verified` makes a
   step `succeeded`.
6. **Report.** Results are fed back to the model as data, with `verified` flags. The system prompt
   forbids claiming success without a verified result. The loop is capped at 8 model turns.

Pause and resume work because the conversation history itself is the state. The assistant message
that holds the `tool_calls` is persisted, and each tool result is appended when the step finishes.
On approval the orchestrator executes the step and continues the loop. On decline it records
"user declined". If the user sends a new message while a task is paused, the open steps are marked
`cancelled` (superseded), so no unanswered tool call is left dangling.

## 5. Security model

* **Auth:** argon2id passwords. Short-lived JWT access tokens (15 min) carry a session id that is
  checked against the `sessions` table on every request. Refresh tokens are opaque, stored as
  SHA-256 hashes and rotated on each use. Reusing a revoked refresh token revokes all of the user's
  sessions.
* **Step-up auth:** critical (category 3) actions need a fresh password re-entry (5-minute step-up
  token). On devices they need the OS biometric prompt. Kruggar never bypasses OS authentication.
* **Risk categories:** each tool declares a risk level.
  * 1 — low: read-only or trivially reversible. Runs once granted.
  * 2 — sensitive: send, share, delete or change. Needs confirmation unless the user put that tool
    on `user_settings.auto_approved_tools`.
  * 3 — critical: money, credentials, destructive actions, disabling protections. Always needs
    confirmation plus step-up. It can never be auto-approved.
* **Encryption:** TLS in transit. Memory content and OAuth tokens are encrypted at the application
  layer with Fernet (MultiFernet supports key rotation). Postgres is encrypted at rest by the host.
* **Isolation:** every query is scoped by `user_id`. Cross-user reads return 404.
* **Prompt injection:** tool output, email bodies, web pages and memories are labelled untrusted
  data in the prompt. More importantly, *no text can grant authority*: side effects go through the
  risk gate and the grants check no matter what the model was persuaded to do. Device agents
  re-check grants locally.
* **Device trust:** a device is trusted only after explicit pairing (§6). Sharing a Wi-Fi network or
  a Google account grants nothing.
* **Audit:** logins, tool executions, confirmations, memory changes and pairing events all go to
  `audit_events`.
* **Rate limiting:** in-process limiter on auth endpoints in slice 1. It moves to Redis with the
  worker tier.

## 6. Device pairing protocol (Phase 3 design)

1. A signed-in user clicks "Add device" in Control Center. Core creates a `device_pairing` with a
   random 8-character code and a QR payload `{pairing_id, code, core_url}`. It expires in 10 minutes
   and is single-use.
2. The agent, installed on the device, generates an **Ed25519 keypair** in the OS keystore (Windows
   DPAPI/TPM, Android Keystore, Apple Secure Enclave). It submits the code, its public key and its
   capability manifest.
3. Control Center shows "Approve *DESKTOP-ABC (Windows 11)*?" The owner approves and picks which
   capabilities to grant. Core stores the `device` and the `device_grants`.
4. The agent opens `wss://core/v1/devices/connect` and authenticates with a signed challenge.
   Commands go down as envelopes `{command_id, capability, args, issued_at, nonce}` signed by Core's
   key. The agent checks the signature, freshness, nonce uniqueness and its local grant list before
   it executes anything.
5. Revocation in the dashboard deletes the grants, closes the socket and rejects the device key.

## 7. Offline and degraded behaviour

The device registry tracks `last_seen_at` and the live socket state. The planner's tool list holds
only the capabilities of **online** devices, plus queued-capable ones. If the phone is offline, phone
tools are absent and the model is told so. It can then offer the PC or a cloud alternative, or queue
the command for when the device reconnects (opt-in, with expiry).

## 8. Integration strategy

See [INTEGRATIONS.md](INTEGRATIONS.md). Summary: official APIs only, OAuth 2.0 with the smallest
scopes, and incremental consent (ask for `calendar.events` only when the first calendar tool is
needed). Tokens are encrypted in `oauth_tokens`. Google restricted scopes (Gmail read) need a
CASA security assessment before public launch. Personal and test-user use works before that.

## 9. Repository layout

```
docs/                 architecture, database, integrations, platform limits, roadmap
services/core/        FastAPI core (Python): kruggar/, migrations/, tests/
apps/web/             Control Center (Next.js), slice 2
agents/windows/       .NET agent, Phase 3
agents/android/       Kotlin app, Phase 4
package.json          workspace scripts (pnpm db:migrate, test)
```
