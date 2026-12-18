# Documentation

Documentation for pyintellicenter.

| Document | Description |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | How the project is structured and why |
| [USAGE.md](USAGE.md) | Usage guide and examples |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Common problems and fixes |
| [DEVELOPMENT.md](DEVELOPMENT.md) | Development environment and workflow |
| [CAPTURE.md](CAPTURE.md) | Read-only capture and replay tool for sanitized panel evidence, with a command per issue |

## Reference

| Document | Description |
|---|---|
| [API.md](API.md) | Detailed API reference for all public classes and functions |
| [PENTAIR_APP_LOCAL_PROTOCOL.md](PENTAIR_APP_LOCAL_PROTOCOL.md) | Decompiled Android app evidence for local discovery, WebSocket messages, subscriptions, and equipment actions |
| [APK_REVERSE_ENGINEERING.md](APK_REVERSE_ENGINEERING.md) | Reproduce APK/Hermes analysis, trace evidence, and avoid decompiler interpretation errors |
| [ADVANCED_CONFIGURATION.md](ADVANCED_CONFIGURATION.md) | Advanced-setting schema gaps, device evidence and partial-save reconciliation requirements |
| [ALERT_PREFERENCES.md](ALERT_PREFERENCES.md) | Alert-preference evidence gaps, readback requirements and metadata/offline policy |
| [FDR_EVENTS.md](FDR_EVENTS.md) | Offline typed FDR observations and local/HA evidence gates |
| [SCHEDULE_MANAGEMENT.md](SCHEDULE_MANAGEMENT.md) | Schedule evidence gaps, capture requirements and mutation delivery contract |
| [LIGHT_COLOR_STATE.md](LIGHT_COLOR_STATE.md) | Commanded `USE` semantics, restart detectability, and Color Sync recovery for individually driven lights |
| [GROUP_CONFIGURATION.md](GROUP_CONFIGURATION.md) | Read-only group planning, static request evidence, and commissioning gates |
| [STORED_HISTORY.md](STORED_HISTORY.md) | History evidence, capture requirements, and bounded retrieval acceptance contract |
| [INTELLIBLUE.md](INTELLIBLUE.md) | Purifier evidence gates and proposed association contract for consumers |
| [ACCESS_CAPABILITIES.md](ACCESS_CAPABILITIES.md) | Local permission, cloud account and physical-remote boundaries, redaction and capture contract |
| [FIRMWARE_UPDATES.md](FIRMWARE_UPDATES.md) | Typed firmware observations, the disabled install lifecycle and its device evidence matrix |
| [LIGHT_GROUP_ACTIONS.md](LIGHT_GROUP_ACTIONS.md) | Light-group action capabilities, Color Sync lifecycle and capture diagnostics |
| [FIELD_RECEIPTS.md](FIELD_RECEIPTS.md) | Per-field receipt age and provenance for freshness decisions |

---

> Internal design notes, session logs, and process artifacts live in
> [`claude/`](claude/) and are not part of the user-facing documentation.
