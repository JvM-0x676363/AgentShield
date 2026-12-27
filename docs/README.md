# AgentShield documentation

| Document | Purpose |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Policy model, install flow, engine pipeline, and where the installer writes |
| [INSTRUCTION-LAYERS.md](INSTRUCTION-LAYERS.md) | Settings precedence, rule order, and how context files load |
| [DEPLOYMENT-PROFILES.md](DEPLOYMENT-PROFILES.md) | The strict, balanced, and developer profiles, with runtime evidence |
| [OPERATIONS.md](OPERATIONS.md) | Manual, Intune, and CrowdStrike RTR deployment |
| [SCRIPT-REFERENCE.md](SCRIPT-REFERENCE.md) | Arguments of each script |
| [PLATFORMS.md](PLATFORMS.md) | Platform support, paths per OS, and known limitations |
| [GIT-GATE-TUNING.md](GIT-GATE-TUNING.md) | Git approval decisions and remaining gates |
| [WINDOWS-SANDBOX.md](WINDOWS-SANDBOX.md) | Windows Codex sandbox incident record |
| [WSL-CODEX-RUNTIME-TEST.md](WSL-CODEX-RUNTIME-TEST.md) | WSL2 runtime test for the Codex MCP allowlist, and open Windows sandbox items |
| [MACOS-SMOKE-TEST.md](MACOS-SMOKE-TEST.md) | Non-destructive macOS runtime validation procedure |
| [ROLLBACK-KNOWN-PAYLOADS.md](ROLLBACK-KNOWN-PAYLOADS.md) | Rollback receipts for known AgentShield payloads |
| [CLAUDE-MODS.md](CLAUDE-MODS.md) | Optional, local-only Claude Mods evaluation |
| [OPENGREP-EVALUATION.md](OPENGREP-EVALUATION.md) | Opengrep as a future audit-only source-code scanner |
| [decisions-and-pending-work.md](decisions-and-pending-work.md) | Decisions and the open backlog |
| [roadmap.md](roadmap.md) | Planned improvements that are not active controls |
| [BENCHMARK-RUNNER-CONTRACT.md](BENCHMARK-RUNNER-CONTRACT.md) | Isolation requirements for future benchmark automation |
| [LOCALIZATION.md](LOCALIZATION.md) | English-only migration checklist |

```mermaid
flowchart LR
    new["New to AgentShield"] --> arch["ARCHITECTURE"] --> layers["INSTRUCTION-LAYERS"] --> prof["DEPLOYMENT-PROFILES"]
    ops["Deploying"] --> opsd["OPERATIONS"] --> ref["SCRIPT-REFERENCE"] --> plat["PLATFORMS"]
    maint["Maintaining"] --> dec["decisions-and-pending-work"] --> road["roadmap"]
```

All maintained documentation in this repository is in English. The prose
follows ASD-STE100 Simplified Technical English where practical. It uses
short sentences, active voice, and one instruction in each procedural step.
It uses the same term for the same thing.
