# Platform support

| Platform | Installer/deployer | Current status |
|---|---|---|
| Windows | PowerShell `scripts/windows/install.ps1` / `scripts/windows/deploy.ps1` | MXC validated on two CLI endpoints; Desktop thread startup remains open |
| Linux | `scripts/unix/install.sh` / `scripts/unix/deploy.sh` | Supported |
| macOS | `scripts/unix/install.sh` / `scripts/unix/deploy.sh` | Payload and automated validation supported; [smoke test pending](MACOS-SMOKE-TEST.md) |
| Windows with WSL | Independent Windows and WSL sessions | Supported and validated |

**macOS evidence.** On 30 December 2026, the CI job passed on macOS 26.7.3 (ARM
runner): the validator, the comparison of the two engines, the rollback test, the
dry-runs of `install.sh` and `deploy.sh`, and the package and `get.sh` tests. The job
wrote no configuration, installed no scanner, and started no agent. So the smoke
test on a Mac stays pending.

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

## Claude Desktop

| Part of Claude Desktop | Instructions | Managed rules |
|---|---|---|
| Code tab, local session | Yes | Yes |
| Code tab, WSL session | The files in the distribution | The files in the distribution |
| Code tab, SSH or cloud session | The files on that host | The files on that host; none on a cloud host |
| Chat | No | No |

The Code tab runs Claude Code, so a local session reads the same `CLAUDE.md`
and managed settings as the CLI. Checked on Windows on 27 December 2026: in a
Code tab session, the managed deny rule refused a write to `~/.zprofile`, and
the managed telemetry variables were set. The vendor also says that a Cowork
session on the machine reads the deployed policy. That is not tested here.

**Terminal panel.** With the managed rules, Claude cannot run commands in the
Terminal panel, because they deny the PowerShell tool. Claude uses Bash instead.
Checked on Windows on 27 December 2026. In the code of Claude Desktop 20.10192.1,
this check has no condition for the operating system, so expect the same on Linux
and macOS. The app was not started there. See the
[Claude Code reference](../policy/vendor-claude-code.md).

**WSL sessions on Windows.** Claude Desktop turns off its WSL sessions when
`C:\Program Files\ClaudeCode\managed-settings.json` exists. The AgentShield
managed layer writes that file. The CLI in a WSL terminal still works. To turn
the sessions on, an administrator does these steps:

1. Install AgentShield in the distribution. A WSL session does not read the
   Windows rules by default.
2. Set the value `disableWslSessions` to `0` (`REG_DWORD`) under
   `HKLM\SOFTWARE\Policies\Claude`.

AgentShield does not set this value, and the steps are not tested here. See the
[vendor guide](https://code.claude.com/docs/en/admin-setup#wsl-sessions-in-claude-code-desktop).

## Claude Code shell on Windows

Claude Code needs Git Bash, which is part of Git for Windows. AgentShield denies
the PowerShell tool, because the `Bash()` rules do not apply to it. The Windows
installer shows a warning when it does not find Git Bash. Without Git Bash,
Claude Code has no shell tool.

Checked on Windows on 27 December 2026 with Claude Code 2.1.353: with
`CLAUDE_CODE_USE_POWERSHELL_TOOL=1`, the session had the PowerShell tool. With
the managed rules installed, it did not. A machine without Git Bash is not
tested: Claude Code finds an installed Git Bash also when `PATH` and `ProgramFiles`
do not show it, so the test needs a clean machine.

In Git Bash, Claude Code can still start `powershell`, `pwsh`, or `cmd`. Each one
needs approval, also to run a `.ps1` script.

In auto mode, Claude Code can also refuse to start PowerShell and not ask. It
tells the model which tools are denied, and the model can treat `powershell` in
Bash as a way around the denied tool. Both results were seen on Windows on
27 December 2026 with the managed rules installed. If this occurs, run the
script in your own terminal. Manual mode is not tested.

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
