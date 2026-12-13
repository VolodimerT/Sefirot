# GENESIS 0.2 · Native LAB
- Update over 0.1 only when signed by the same certificate. Do not uninstall 0.1 as an update step: Android removes app-private data when uninstalling. Export a backup beforehand.
- A new build signed with a different key cannot update the installed LAB app.
- Android 7+ (API 24); supported ABIs arm64-v8a and x86_64. Target SDK 34.
- OpenLigaDB watch is off until explicitly selected. The auto mode discovers only
  Bundesliga season/round, captures observations and shows their status. If the
  second source is not admitted, the app does not turn those observations into
  an automatic real seal or settlement.
- A background job is constrained by Android and is not an always-on service.
  Notifications are optional and are emitted only for a new completed score
  reported by the worker; no alert on retries or mere schedule receipts.
- The analytical panel uses genuine raw output. DC/SOS need compatible frozen
  fits, and insufficient history is disclosed. No automatic model promotion.
- SQLite journal schema is unchanged from 0.1. Verification is for app update
  retaining data, not migration to a new schema. Python storage recovery and
  Android system file-picker recovery are distinct checks.
- OpenLigaDB data: ODbL 1.0, attribution in the app. Respect fair use and don't
  treat a provider observation as independently corroborated.
