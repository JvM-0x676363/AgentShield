# Platform support

| Platform | Installer/deployer | Current status |
|---|---|---|
| Windows | PowerShell `scripts/windows/install.ps1` / `scripts/windows/deploy.ps1` | MXC validated on two CLI endpoints; Desktop thread startup remains open |
| Linux | `scripts/unix/install.sh` / `scripts/unix/deploy.sh` | Supported |
| macOS | `scripts/unix/install.sh` / `scripts/unix/deploy.sh` | Payload and automated validation supported; [smoke test pending](MACOS-SMOKE-TEST.md) |
| Windows with WSL | Independent Windows and WSL sessions | Supported and validated |

## Where the installer writes, by OS

`~` is the home folder of each user profile. Machine-scope files need
administrator rights.

| File | Windows | Linux / WSL | macOS |
|---|---|---|---|
| Claude Code managed folder | `C:\Program Files\ClaudeCode\` | `/etc/claude-code/` | `/Library/Application Support/ClaudeCode/` |
| Codex requirements | `C:\ProgramData\OpenAI\Codex\requirements.toml` | `/etc/codex/requirements.toml` | `/etc/codex/requirements.toml` |
| Codex managed defaults | not written (Windows ignores it) | `/etc/codex/managed_config.toml` | `/etc/codex/managed_config.toml` |
| Claude Code user files | `~/.claude/` | `~/.claude/` | `~/.claude/` |
| Codex user files | `~/.codex/` | `~/.codex/` | `~/.codex/` |
| Antigravity CLI files | `~/.gemini/` | `~/.gemini/` | `~/.gemini/` |
| VS Code settings | `%APPDATA%\Code\User\settings.json` | `~/.config/Code/User/settings.json` (also Snap and Flatpak) | `~/Library/Application Support/Code/User/settings.json` |

The manifests in `targets/` are the source of truth for each path.

```mermaid
flowchart LR
    os{"Endpoint OS"} -->|Windows| w["install.ps1 / deploy.ps1<br/>ApplyTargets.ps1"]
    os -->|"Linux, WSL, macOS"| u["install.sh / deploy.sh<br/>apply_targets.py"]
    w --> same["Same manifests, same bytes on disk<br/>(parity tests)"]
    u --> same
```

## Windows Codex sandbox note

The managed Windows fallback requires the `elevated` sandbox implementation.
Do not change it to `unelevated` to work around a startup issue. Do not
disable the sandbox. Do not run the desktop app as administrator all the
time. See
[Windows sandbox follow-up](WINDOWS-SANDBOX.md) for the current
incident record and escalation guidance.

## Windows Codex defaults

Current Windows Codex clients ignore `~/.codex/managed_config.toml`. AgentShield
therefore enforces machine policy with
`%ProgramData%\OpenAI\Codex\requirements.toml` and does not modify the
developer-owned `~/.codex/config.toml`.

Use Codex Settings to select Workspace write, Ask for approval, disabled
sandbox network access, and cached web search. Approve for me is an optional
user choice that routes eligible approvals through automatic review without
expanding the workspace sandbox. To turn telemetry off on Windows, set
`analytics.enabled = false` and `feedback.enabled = false` in
`~/.codex/config.toml` by hand. The managed defaults set both on Linux and
macOS.

With the `code-quality` MCP template, the managed `requirements.toml` allowlists
`semgrep`, but Windows Codex does not read the managed server definition. Register
the server once with `codex mcp add semgrep -- semgrep mcp`. The allowlist compares
the command as written, so register it as `semgrep`, not as an absolute path.

For an endpoint that previously received the AgentShield Windows default file,
inspect the first line of `~/.codex/managed_config.toml`. If it is the
AgentShield `security-team-block` header, rename the ignored legacy file to a
backup before restarting Codex. Do not rename a file whose origin is unknown.

## Scanner limitation

The baseline allows Gitleaks and Trivy where the agent supports command
allowlists. If a scanner or the offline vulnerability database is missing,
the scan reports `environment_blocked`. Run the scan through
the platform wrapper described in [the script reference](SCRIPT-REFERENCE.md).
