# Platform support

| Platform | Installer/deployer | Current status |
|---|---|---|
| Windows | PowerShell `scripts/windows/install.ps1` / `scripts/windows/deploy.ps1` | MXC validated on two CLI endpoints; Desktop thread startup remains open |
| Linux | `scripts/unix/install.sh` / `scripts/unix/deploy.sh` | Supported |
| macOS | `scripts/unix/install.sh` / `scripts/unix/deploy.sh` | Payload and automated validation supported; [smoke test pending](MACOS-SMOKE-TEST.md) |
| Windows with WSL | Independent Windows and WSL sessions | Supported and validated |

## Windows Codex sandbox note

The managed Windows fallback requires the `elevated` sandbox implementation.
Do not weaken it to `unelevated`, disable sandboxing, or run the desktop app
permanently as administrator to work around a startup issue. See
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
expanding the workspace sandbox.

With the `code-quality` MCP template, the managed `requirements.toml` allowlists
`semgrep`, but Windows Codex does not read the managed server definition. Register
the server once with `codex mcp add semgrep -- semgrep mcp`. The allowlist compares
the command as written, so register it as `semgrep`, not as an absolute path.

For an endpoint that previously received the AgentShield Windows default file,
inspect the first line of `~/.codex/managed_config.toml`. If it is the
AgentShield `security-team-block` header, rename the ignored legacy file to a
backup before restarting Codex. Do not rename a file whose origin is unknown.

## Scanner limitation

Gitleaks and Trivy are allowed by the baseline where the relevant agent
supports command allowlists. A missing scanner or offline vulnerability database
is reported as `environment_blocked`. Run the scan through
the platform wrapper described in [the script reference](SCRIPT-REFERENCE.md).
