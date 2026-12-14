# Kruggar — Integration Strategy

## Principles

1. Official APIs only. No scraping of logged-in sites from the cloud.
2. OAuth 2.0 authorization-code flow with PKCE, `access_type=offline`. Tokens are encrypted at rest.
3. **Incremental consent:** request a scope only when the first tool that needs it is used. The
   model is told "Calendar not connected" (step `blocked`). Control Center shows a Connect button.
4. Each integration tool declares `requires = ["google.calendar.write", …]`. `PermissionChecker`
   maps those to connected-account scopes and device grants.
5. Every write tool implements `verify()` by reading the resource back.

## Google (Phase 2), in priority order

| # | API | Scopes (minimum) | First tools | Risk |
|---|---|---|---|---|
| 1 | Sign-in | `openid email profile` | link account | — |
| 2 | Calendar v3 | `calendar.events`, `calendar.freebusy` | `calendar_list_events`, `calendar_find_free_slots` (freeBusy across attendees), `calendar_create_event` (+ Meet link via `conferenceData`) | read 1, create 2 |
| 3 | Gmail v1 | `gmail.readonly`, later `gmail.compose`/`gmail.send` | `gmail_search`, `gmail_read`, `gmail_triage_urgent`, `gmail_create_draft`, `gmail_send` | read 1, draft 1, send 2 |
| 4 | People | `contacts.readonly` | `contacts_search` (resolves "David and Sarah") | 1 |
| 5 | Drive v3 | `drive.metadata.readonly`, `drive.file` | `drive_search`, `drive_share` | 1 / 2 |
| 6 | Docs v1 | `documents` (only files Kruggar created, via `drive.file`) | `docs_create` | 2 |
| 7 | Tasks v1 | `tasks` | `tasks_list`, `tasks_create` | 1 / 2 |
| 8 | Meet | via Calendar `conferenceData` | — | — |
| 9 | Photos | Library API is restricted to app-created media since 2025. Use the Picker API. | user-picked only | 1 |
| 10 | Maps | Places/Routes API (server key) | `maps_route`, `maps_search` | 1 |

Teammate availability: `freeBusy` returns only calendars the user can see (same Workspace domain,
or calendars shared with them). For external people Kruggar proposes times and sends the invite.
It does not pretend to know their availability.

Email bodies are untrusted input (prompt-injection vector). They enter the model only inside tool
results, and a "reply" can only be sent through the category-2 confirmation gate.

## Microsoft (Phase 6)

Microsoft Graph (Outlook Mail, Calendar, OneDrive, To Do) via MSAL. It uses the same tool
interface, so the planner can pick whichever account holds the data.

## Configuration

Secrets come from env (`KRUGGAR_GOOGLE_CLIENT_ID`, `KRUGGAR_GOOGLE_CLIENT_SECRET`). Redirect URIs
and enabled providers are DB configuration. Setup steps go in `docs/setup/google.md` with Phase 2.
