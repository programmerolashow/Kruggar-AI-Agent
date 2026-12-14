# Kruggar — Operating-System Restrictions and Supported Alternatives

Kruggar never bypasses OS security. Where a platform forbids an action, we use the closest
supported alternative and tell the user plainly.

## Android

| Want | Reality | Kruggar does |
|---|---|---|
| Always-on "Hey Kruggar" | Needs a foreground service with a persistent notification and the `FOREGROUND_SERVICE_MICROPHONE` type. Android 14+ forbids starting mic foreground services from the background. Battery optimizations apply. | Opt-in foreground service running an on-device wake-word engine. The mic never streams until the wake word fires. A visible notification is mandatory. |
| Launch apps | `PackageManager.getLaunchIntentForPackage`. Android 11+ needs `<queries>` or `QUERY_ALL_PACKAGES` (Play-restricted). | Declare `<queries>` for launcher intents. |
| Toggle Bluetooth / Wi-Fi | Apps targeting Android 13+ cannot toggle Bluetooth. Wi-Fi toggling has been blocked since Android 10. | Open the system Settings Panel (`Settings.Panel.ACTION_WIFI`, Bluetooth settings) for a one-tap toggle. |
| Read notifications | `NotificationListenerService`, granted by the user in Settings. | Supported. The user chooses which apps are forwarded to Core. |
| Lock phone | `DevicePolicyManager.lockNow()` needs device admin, or `AccessibilityService.performGlobalAction(GLOBAL_ACTION_LOCK_SCREEN)` (API 28+). | Accessibility global action, with a clear disclosure. |
| Unlock phone | Not possible for third-party apps. | Never attempted. Kruggar prompts the user to unlock. |
| Control other apps' UI | Accessibility services can, but Google Play restricts this to genuine accessibility use and requires a prominent disclosure and a declaration form. | Use intents and deep links first. Accessibility is an opt-in, sideload or enterprise "power mode", with Play policy review before release. |
| Locate phone | Location permission + foreground service. Google's Find My Device is a separate product. | Ring the phone at full volume and report its last location if the user granted location. |
| Bank apps | They block accessibility and screenshots, by design. | Open the app only. Never automate inside it. |

## iOS / iPadOS

| Want | Reality | Kruggar does |
|---|---|---|
| Wake word in the background | Not allowed for third-party apps. "Hey Siri" is reserved. | Expose App Intents so "Hey Siri, ask Kruggar …" works. Push-to-talk in the app and widget. |
| Launch other apps | Only by URL scheme or universal link, with a user-visible transition. | Deep links where apps publish them. |
| System toggles | No API. | Shortcuts automations the user installs. Open Settings otherwise. |
| Read notifications | No API. | Not offered. |
| Lock device | No API. | Not offered. |
| Background execution | Short, OS-scheduled windows. | Push notifications to wake the app for queued commands. Commands needing UI wait for the user. |

## Windows

| Want | Reality | Kruggar does |
|---|---|---|
| Launch apps / folders | Shell `ShellExecute`, Start menu AppIDs. | Supported. |
| Lock PC | `LockWorkStation()` (user32). | Supported. Unlocking is never done (Windows Hello / credential provider only). |
| UI automation | UI Automation (UIA) works in the user's session. The agent must run in the interactive session, not as a Session-0 service. | Two parts: a per-user tray process (UIA, apps, clipboard, screenshots) and an optional service for updates. |
| Elevated actions | UAC prompts cannot be clicked by automation (secure desktop). | The user must approve UAC themselves. Kruggar asks them. |
| File search | Windows Search index (`SystemIndex` via OLE DB) or a filesystem walk. | Use the index, then fall back to a scoped walk. |
| Notifications | `UserNotificationListener` needs package identity (MSIX) and user consent. | Ship as MSIX. Opt-in. |
| PowerShell | Powerful and dangerous. | Never pass raw model text to PowerShell. Only fixed, parameterized commands bound to declared capabilities. |

## macOS

Accessibility (AX) and Screen Recording need explicit user grants in System Settings. AppleScript
or Apple Events control of other apps needs per-app Automation consent. Locking uses a supported
call (`CGSession -suspend` equivalent, or the screen-lock shortcut through accessibility). The app
is notarized and runs as a login item with a menu bar UI.

## Cross-cutting

* Same Wi-Fi or same Google account ≠ authorization. Only an explicit pairing plus user-granted
  capabilities authorizes a device.
* Local network discovery (mDNS) may be used only to *find* a device for pairing. Commands still
  require the paired key.
* Google restricted scopes (Gmail read/modify) need a CASA assessment for public apps. In
  "Testing" mode a project is limited to 100 test users, and refresh tokens expire after 7 days.
