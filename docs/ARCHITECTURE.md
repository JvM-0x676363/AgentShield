# Architecture and policy model

AgentShield uses defense in depth. It has three layers. Developers can change
the first layer. Only an administrator can change the second layer. The
organization controls the third layer on the server.

| Layer | Purpose | Strength |
|---|---|---|
| User configuration | Instructions, editor integration, audit hooks | Advisory; users can change it |
| Managed configuration | Product-specific settings and Codex requirements | Product-dependent enforcement |
| Remote CI/CD | Organization-managed review, SAST, secret scanning, dependency and release gates | Authoritative when configured by the organization |

```mermaid
flowchart TB
    subgraph endpoint["Developer endpoint"]
        user["User configuration<br/>~/.claude, ~/.codex, ~/.gemini, VS Code<br/><i>advisory: the developer can edit it</i>"]
        managed["Managed configuration<br/>Program Files, ProgramData, /etc<br/><i>enforced: needs administrator rights</i>"]
        hook["Pre-commit hook<br/><i>audit only: it never blocks</i>"]
    end
    subgraph server["Organization server"]
        ci["Remote CI/CD gates<br/><i>authoritative: blocks the merge</i>"]
    end
    managed -->|"overrides"| user
    user --> hook
    hook -->|"push"| ci
```

The manifests in `targets/` tell what to install. `policy/` holds the intent,
the runtime guidance, the vendor notes, and the payloads. The PowerShell
engine and the Python engine apply the same contract on Windows and on Unix.
Parity tests compare the bytes that the two engines write.

The pre-commit hook only audits. It gives fast local feedback. It does not
replace a remote gate that blocks.

## Install flow

The installer applies the machine scope first and the user scope second. A
user target that declares `superseded_by` can then see the managed file and
skip its own copy. Thus the agent does not load the same guidance two times.

```mermaid
flowchart LR
    entry["install.ps1 / install.sh<br/>deploy.ps1 / deploy.sh"] --> engine["Engine<br/>ApplyTargets.ps1 / apply_targets.py"]
    engine --> machine["1. Machine scope<br/>claude-managed, codex-managed<br/><i>needs administrator</i>"]
    machine --> user["2. User scope<br/>claude-code, codex-user,<br/>antigravity, vscode"]
    user --> extras["3. Scanners, VS Code extensions,<br/>global Git hook"]
    machine -. "managed CLAUDE.md exists" .-> skip["user CLAUDE.md block<br/>removed (superseded_by)"]
```

## Engine pipeline

Each file entry in a manifest goes through the same steps in both engines. If
a step finds an error, the target fails and the engine writes nothing.

```mermaid
flowchart LR
    m["Manifest file entry"] --> os["Select the OS<br/>dest, payload_by_os"]
    os --> p["profile_patch<br/>strict / balanced / developer"]
    p --> r["command_regex_by_os<br/>Antigravity on Windows"]
    r --> h["home_path_rules_by_os<br/>Antigravity: ~ becomes the user folder"]
    h --> s["Strategy<br/>overwrite, md-block, remove,<br/>merge-permission-lists,<br/>merge-mcp, merge-missing-keys"]
    s --> d["stricter_list_wins<br/>one list per rule"]
    d --> w["Write the file<br/>backup or rollback receipt"]
```

## Where the installer writes

The diagram shows the Windows paths. The Linux and macOS paths are in the
manifests and in [PLATFORMS.md](PLATFORMS.md).

```mermaid
flowchart TB
    inst["AgentShield installer"]
    subgraph machine["Machine scope (administrator)"]
        cm["C:\Program Files\ClaudeCode\<br/>managed-settings.json, CLAUDE.md,<br/>agentshield-profile.json, statusline-security.py,<br/>vendor-claude-code.md, security-review-playbook.md<br/><i>managed-mcp.json is removed</i>"]
        cx["C:\ProgramData\OpenAI\Codex\<br/>requirements.toml"]
    end
    subgraph userscope["User scope (each profile)"]
        cl["~/.claude/<br/>settings.json, CLAUDE.md,<br/>vendor and reference files"]
        co["~/.codex/<br/>AGENTS.md, vendor and reference files"]
        ag["~/.gemini/<br/>GEMINI.md, antigravity-cli/settings.json,<br/>vendor and reference files"]
        vs["%APPDATA%\Code\User\settings.json"]
        gh["~/.git-hooks/pre-commit<br/>git config core.hooksPath"]
    end
    inst --> machine
    inst --> userscope
```

## Package layout

```text
agent-shield/
├── policy/
│   ├── brand-identity.md
│   ├── codex-managed-defaults.toml
│   ├── codex-requirements.toml
│   ├── codex-requirements-unix.toml
│   ├── codex-template-code-quality-defaults.toml
│   ├── codex-template-code-quality-requirements.toml
│   ├── core-guidelines.md
│   ├── core-runtime.md
│   ├── policy.json
│   ├── security-review-playbook.md
│   ├── tools.json
│   ├── vendor-antigravity.md
│   ├── vendor-antigravity-pointer.md
│   ├── vendor-claude-code.md
│   ├── vendor-claude-code-pointer.md
│   ├── vendor-codex-cli.md
│   └── vendor-codex-cli-pointer.md
├── targets/
│   ├── README.md
│   ├── antigravity-code-quality.json
│   ├── claude-code-quality.json
│   ├── claude-desktop-code-quality.json
│   ├── antigravity.json
│   ├── claude-code.json
│   ├── claude-managed.json
│   ├── codex-managed.json
│   ├── codex-user.json
│   └── vscode.json
├── lib/
│   ├── ApplyTargets.ps1
│   ├── CodexSandbox.ps1
│   ├── CodexSandboxProfile.ps1
│   ├── RollbackReceipt.ps1
│   ├── SecurityTools.ps1
│   ├── apply_targets.py
│   ├── git_config_receipt.py
│   ├── rollback_receipt.py
│   ├── security-tools.sh
│   └── uninstall.py
├── scripts/      Windows, Unix, and scanner entry points
├── hooks/        audit hook and installed scanner launcher
├── statusline/   Claude Code status line
├── integrations/ operator assets: Falcon RTR, VS Code GPO, Bitbucket, Claude Mod
├── rollback-payloads/  known earlier payloads for the rollback pilot
├── tests/        source, parity, and endpoint verification
├── benchmarks/   synthetic security evaluation fixtures
└── docs/         architecture, operations, platform, and roadmap material
```

For deployment commands and post-install verification, see
[OPERATIONS.md](OPERATIONS.md).

## Distribution artifacts

`scripts/windows/build-package.ps1` creates a deployment archive with the
name `agent-shield.zip`. It contains only the endpoint runtime payloads. MDM
or RTR sends this file to the endpoints. `-IncludeShell` adds the Linux and
macOS runtime to the same archive.

`-IncludeFalconTemplates` and `-IncludeGpo` create a second archive,
`agent-shield-integrations.zip`. It contains the operator workflow templates
with sanitized mock fixtures, the Falcon RTR custom scripts and schemas, and
the GPO files. Do not put this archive on an endpoint.

```mermaid
flowchart LR
    src["Source checkout"] --> build["build-package.ps1"]
    build --> a["agent-shield.zip<br/><i>endpoint payload</i>"]
    build --> b["agent-shield-integrations.zip<br/><i>operator assets only</i>"]
    a -->|"SHA-256 embedded in"| b
    a --> ep["Endpoints<br/>MDM, Intune, RTR, SCCM"]
    b --> op["Operator workstation<br/>Falcon, GPO"]
```
