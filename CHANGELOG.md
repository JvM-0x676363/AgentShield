# Changelog

All notable changes to this project are documented here.

## Unreleased

## 1.4.0 - 2026-12-30

This version adds an uninstall command, and has a second security fix for the Falcon
Unix script. If you use Falcon on Linux or macOS, replace `AgentShield-Apply-Unix.sh`,
also if you have the script of 1.3.15.

- **Security: the Falcon Unix script no longer runs Homebrew programs as root.** It
  looked for `python3` and other programs in `/opt/homebrew/bin` and `/usr/local/bin`
  first. Homebrew usually gives these folders to a normal user, who could replace a
  program that root then ran. The script now uses the system folders first, and these
  two only if root alone can write to them. A Mac that has only the Homebrew Python
  gets an error: install the Apple command line tools.
- **New: `uninstall.ps1` and `uninstall.sh` remove AgentShield.** They show a plan, and
  remove files only with `-Apply` or `--apply`. They delete a file only if it is the
  same as the installed one, and do not change the rules in your `settings.json`
  files. Use `-Managed` or `--managed` for the administrator rules.

## 1.3.15 - 2026-12-30

Security release for the Falcon scripts. A normal install is not affected.

- **Security: a local user could run code as root through the Falcon Unix script.**
  `AgentShield-Apply-Unix.sh` extracted the package to `/var/tmp/agent-shield`, also
  when another user had created that folder. That user could then change a file before
  root ran it. The script now copies the ZIP to a new folder that only root can open,
  and checks and extracts that copy. The Windows script had the same design and has the
  same fix; the attack was not tried on Windows. If you use the Falcon scripts, replace
  all four. `install`, `deploy`, `get.sh`, and `get.ps1` do not use this folder.
- **Docs: a model can approve Codex requests.** Codex can send a `prompt` rule to its
  automatic reviewer and not to you. On Windows, `git push --dry-run`, `python`, and
  `node` then ran with no question. The Codex reference says how to require a person.
- **Docs: the Codex command rules are measured on Windows.** The rules block `curl`,
  but miss it in a line with a redirect, and inside `cmd` or `powershell`. The
  sandbox stays the real control.
- **Docs: more platform checks.** The macOS CI job passed. On Debian, Codex reads the
  two telemetry settings from the managed file, and `-c` does not change them. Windows
  without Git Bash, and Claude Desktop on Linux and macOS, still have no live test.
- **README: a second demo.** It shows Claude Code with the AgentShield instructions
  when a request, or a file, asks for something insecure.

## 1.3.14 - 2026-12-29

Upgrade note: on Windows, update the Codex CLI to 0.167.0 or later.

- **Fix: the backup of your settings kept the wrong file.** The installer changes
  `settings.json` of Claude Code and Antigravity in two steps, and the second step
  replaced the `.bak` of your original file. The backup now keeps the original.
- **Clearer installer messages.** A full install no longer shows `PARTIAL
  INSTALLATION`, a preview no longer says that it installed something, and a run
  without administrator rights says when earlier administrator rules are present.
  On Windows, the installer also warns that Claude Desktop turns off its WSL
  sessions.
- **The result shows a failed Codex sandbox setup.** On Windows, the last line and
  the JSON result have `codex_sandbox`.
- **Fix: the Codex sandbox setup failed next to Codex Desktop.** Codex Desktop
  manages the sandbox itself and refuses another setup. The installer now skips the
  setup and reports `codex_sandbox=desktop`.
- **Codex on Windows needs 0.167.0 or later.** An older CLI does not start with our
  rules when a protected folder such as `~/.gem` does not exist (`0x80070003`). The
  installer now warns about it.

## 1.3.13 - 2026-12-29

- **Install with one command.** Each release now has `get.ps1` and `get.sh`. They
  download the ZIP of that release, compare its SHA-256, and run the installer. The
  README has the commands for Windows, Linux, and macOS.

## 1.3.12 - 2026-12-27

Upgrade note: Codex asks before it runs `bash -c` or `sh -c`. The rules still miss
some commands, so keep the Codex sandbox on.

- **Security: Codex now asks before `bash -c` and `sh -c`.** On Debian, a
  forbidden `curl` ran inside a nested shell. Codex rules also miss a command in a
  line with a redirect, a variable, a glob, a subshell, or a loop, and no rule can
  close that without asking for most commands. The Codex reference lists what was
  measured. The sandbox stays the real control.
- **Docs: Claude cannot use the Terminal panel of Claude Desktop.** Since 1.3.10,
  the managed rules deny the PowerShell tool, and the app then refuses each command
  that Claude sends to the panel. Claude still uses Bash.

## 1.3.11 - 2026-12-27

Upgrade note: Claude Code and Antigravity ask more often. If you use the
`fastsh` MCP server, each `run_batch` call with `jobs` asks. Antigravity asks
before it runs a `.ps1` script. Update Claude Code to 2.1.352 or later; older
versions ignore the MCP rules.

- **Security: Claude Code now asks before an MCP tool runs a destructive or
  publishing command.** `Bash()` rules do not reach MCP tools: in auto mode, an
  `rm -rf` through the `fastsh` server ran without a prompt. The new rules cover
  the Claude Desktop terminal and `fastsh`, and need Claude Code 2.1.352 or
  later. Each `run_batch` call of `fastsh` with `jobs` now asks.
- **Security: Antigravity now asks before another shell runs a command.** On
  Debian, `sh -c 'rm -rf dir'` deleted a project folder without a prompt. The new
  rules name `powershell`, `pwsh`, `cmd`, `bash -c`, `bash -lc`, and `sh -c`.

## 1.3.10 - 2026-12-27

Upgrade note: on Windows, Claude Code now needs Git Bash to run commands, and it
asks before it runs a `.ps1` script. Install Git for Windows first. In auto mode,
Claude Code can refuse to start PowerShell and not ask; run the script yourself.

- **Security: Claude Code could run PowerShell commands that no rule covered.**
  On Windows, the `Bash()` rules do not apply to the PowerShell tool. The tool is
  on when Git Bash is missing, or when a user sets
  `CLAUDE_CODE_USE_POWERSHELL_TOOL=1`. The rules now deny the tool. The
  installer shows a warning when it does not find Git Bash.
- **Security: Claude Code now asks before Bash starts another shell.** In auto
  mode, `powershell -Command`, `pwsh -Command`, `cmd //c`, and `bash -c` ran a
  recursive delete without a prompt, because no rule sees the inner command. The
  rules also match `.exe` and the usual spellings, such as `PowerShell`.
- The README is shorter and starts with the install steps, the checks, and the
  changes on your machine. It now says that the installer sets the global Git
  `core.hooksPath`, and that there is no supported uninstaller.
- Documentation: the Code tab of Claude Desktop uses the same instructions and
  managed rules as the Claude Code CLI; the README said that it had no managed
  enforcement. On Windows, the managed file also makes Claude Desktop turn off
  its WSL sessions; `docs/PLATFORMS.md` explains how to turn them on.

## 1.3.9 - 2026-12-27

Upgrade note: on Linux and macOS, do not use the ZIP of v1.0.3, v1.0.4, or
v1.3.0 to v1.3.8. Install from this release.

- **Fixed: the release ZIP did not install on Linux.** Windows PowerShell 5.1
  stored names such as `lib\apply_targets.py`, which Linux extracts as one file
  with no `lib` folder. The installer then stopped with `File not found`. This
  also affects the Falcon deployment to Linux. All ZIPs of v1.0.3, v1.0.4, and
  v1.3.0 to v1.3.8 have the defect; v1.1.0, v1.1.1, and v1.2.0 do not. The
  build now writes each name with `/`.
- CI builds the packages on Windows, and on Ubuntu and macOS, and runs the
  installer from the extracted ZIP. `tests/package-layout.py` also checks the
  entry names, the manifest hashes, and the hash in the Falcon scripts.
- CI now fails when the validator fails. A PowerShell step with several commands
  reported only the last exit code. No past failure was hidden.
- Documentation: the README shows the gates in a short GIF, made from real
  Claude Code sessions. `docs/assets/render_gates_gif.py` draws it from the
  transcript in `docs/assets/gates-demo.json`.
- Documentation review: removed the finished localization checklist and two
  redirect stubs, corrected the profile evidence status, merged the two Intune
  sections, and added the fixes since v1.3.5 to the decision record.

## 1.3.8 - 2026-12-27

Upgrade note: re-run the installer or deploy on Windows hosts with the
Antigravity CLI.

- **Fixed: on Windows, another letter case or `.exe` passed the Antigravity
  deny and ask rules.** Windows runs `CURL` and `git.exe`, but the rules
  matched only lowercase names, and `.exe` only on single-word commands, so
  `CURL ...` and `git.exe push --force` matched no rule. The program name now
  matches in any case and with `.exe`. Arguments keep their case, so
  `git branch -D` still differs from `git branch -d`. Verified on Windows
  with CLI 1.6.4: three such commands ran before and are refused now.
- Documentation: Opengrep 2.1.0 was evaluated as a future audit-only
  source-code scanner. It is not part of the baseline. See
  `docs/OPENGREP-EVALUATION.md`.
- Documentation: on Linux, the Antigravity CLI 1.6.0 checks each part of a
  chained line, so prefix rules hold there. In Claude Code auto mode,
  `rm -rf` waits for approval, as the ask rule intends.

## 1.3.7 - 2026-12-17

Upgrade note: re-run the installer or deploy on Linux and macOS hosts with
the Antigravity CLI.

- **Fixed: on Linux, the Antigravity file rules for the user folder also
  protected nothing.** v1.3.6 wrote them with the absolute path on Windows
  only. On Debian 13 with CLI 1.6.0, `read_file(~/x)` and `write_file(~/x)`
  let a dummy file be read and written, while `/home/<user>/x` refused both.
  `home_path_rules_by_os` now covers Linux and macOS as well. macOS shares the
  CLI code but is not tested.

## 1.3.6 - 2026-12-15

Upgrade note: re-run the installer or deploy, first on Windows hosts with the
Antigravity CLI, where the credential rules did not apply. On Windows, set
`analytics.enabled = false` and `feedback.enabled = false` in
`~/.codex/config.toml` by hand, and turn off Enable Telemetry in the
Antigravity CLI under `/config`, Account.

- **Fixed: on Windows, the Antigravity file rules for the user folder
  protected nothing.** CLI 1.5.30 does not expand `~` in `read_file()` and
  `write_file()` rules: with a dummy file, a `read_file(~/x)` rule let the
  file be read, and `write_file(~/x)` let it be written, while
  `C:/Users/<user>/x` and `C:\Users\<user>\x` refused both. So
  `read_file(~/.ssh)`, `~/.aws`, `~/.azure`, `~/.gnupg`, `~/.kube`,
  `~/.npmrc`, `~/.git-credentials` and the other credential rules did not
  apply on Windows. The new manifest field `home_path_rules_by_os` makes both
  engines write those rules with the target user's folder, per profile in
  `deploy`. Also, `allowNonWorkspaceAccess: false` did not stop the file
  tools outside the workspace, unlike what the docs and the install note
  said; they now say so.
- **Fixed: an agent could disarm the Git hook through the file tools.** The
  `git config --global core.hooksPath` deny did not cover an edit of
  `~/.gitconfig` or of the hook file. Claude Code now denies `Edit()` and
  Antigravity denies `write_file()` for `~/.gitconfig`,
  `~/.config/git/config`, `~/.git-hooks`, `~/.git-template` and the shell
  profiles (`~/.bashrc`, `~/.bash_profile`, `~/.profile`, `~/.zshrc`,
  `~/.zprofile`, the PowerShell profile folders). In Codex the workspace
  sandbox already refuses writes outside the workspace.
- More secret paths are denied: `~/.config/gh` (GitHub CLI token),
  `~/.gem/credentials` and `~/.cargo/credentials.toml`, in Claude Code,
  Antigravity and the Codex Windows profiles.
- `rm -rf` and `rm -fr` now ask for approval in Claude Code, Codex and
  Antigravity.
- Telemetry is off where the product allows it. Claude Code managed settings
  set `DISABLE_TELEMETRY` and `DISABLE_ERROR_REPORTING`; the user-scope
  fallback adds them when the file has no `env` block. Codex on Linux and
  macOS gets `analytics.enabled = false` and `feedback.enabled = false` as
  managed defaults. The Antigravity CLI keeps the setting with the account, so
  it stays manual.
- Claude Code sets `enableAllProjectMcpServers: false`, so each server of a
  project `.mcp.json` needs its own approval.
- `validate-config.py` section 4b checks each new path, command and setting
  against `policy.json`, including the new intent `protect_agent_controls`.

- **Fixed: the Claude Mods panel tests passed without testing the panel.**
  The environment stub read the wrong field, so the panel never read the
  state file. The tests now check the read, and 7 mutations of the panel each
  make one fail. The panel also showed `trivy: not_applicable` as
  `not recorded`. `validate-config.py` now fails when the scanner writes a
  state or detail code that the panel does not know.
- The Claude Mods panel now shows the age of the scan, with a warning after 7
  days, and the scope and duration. It shows Trivy's config and dependency
  results apart, and the reason and next step for a blocked scanner. A value
  it does not know never reaches the screen.
- Documentation: the panel cannot run on a host with the AgentShield managed
  layer, because `allowManagedHooksOnly` loads no hooks from a plugin that
  the user installs. The evaluation result is in `docs/CLAUDE-MODS.md`.

## 1.3.5 - 2026-12-13

Upgrade note: re-run the installer or deploy on Windows hosts with the
Antigravity CLI. The new deny and ask rules are added next to the old ones,
which stay harmless.

- **Fixed: on Windows, a chained line passed the Antigravity deny and ask
  rules.** The rules matched only a line that starts with the command, so
  with CLI 1.5.30 `git status; curl --version` matched no rule and ran in
  the sandbox without a prompt, and `git status; git commit ...` skipped the
  approval. The terminal sandbox held: no network, no write outside the
  workspace or to `.git`. The new manifest field `command_regex_any_position`
  makes both engines write the `deny` and `ask` rules in a form that also
  matches the command after `;`, `&`, `|`, `(` or `{`, and `curl.exe`.
  `git commit` stays in `ask`: allowing it would need writes to `.git`, which
  a chained line could then use. Verified with CLI 1.5.30: as one call,
  `git status; curl --version` was refused and `git status; git commit ...`
  asked; `curl.exe --version` was refused.
- Documentation: the Antigravity CLI ignores `unsandboxed(*)` outside
  Business and enterprise accounts and warns at every start. The rule stays,
  because it denies commands outside the sandbox on those accounts; do not
  follow the warning's advice to change it to `command(...)`.

## 1.3.4 - 2026-12-13

Upgrade note: the `deploy` JSON result gains the field
`scanner_version_mismatch`, and `schema_version` stays 1. Update any fleet
parser that rejects unknown fields before you roll this release out.

- The installers compare a scanner already on `PATH` with its pin in
  `policy/tools.json`. A different or unreadable version gives a `[WARN]`
  line, and the binary stays in place. The `deploy` JSON result lists those
  scanners in the new `scanner_version_mismatch` field, for example
  `["trivy"]`. Until now the pin applied only to hosts without the scanner.
- Documentation: the scanner benchmark passes on Windows 11 and Debian 13
  WSL2.

## 1.3.3 - 2026-12-08

Upgrade note: on Linux and macOS hosts installed with
`sudo bash install.sh`, run the installer again with this release. It gives
the profile files back to their user.

- **Fixed: `sudo bash install.sh` left the user's profile files owned by
  root.** The ownership block was guarded by `[[ ... && ! $DRY_RUN ]]`; inside
  `[[ ]]` that is a string test, so the block never ran. On a fresh Debian 13
  WSL profile, `~/.claude`, `~/.gemini`, `~/.codex`, `~/.config`,
  `~/.gitconfig`, and `~/.git-template` belonged to root, and Claude Code and
  the Antigravity CLI could not save credentials or start. The block now runs
  on apply, and the new `return_profile_path` helper also returns the parent
  folders that the run created, such as `~/.config` and `~/.config/Code`.
  `deploy.sh` now returns the VS Code settings folder and its parents too.
- The Unix scripts set `PYTHONDONTWRITEBYTECODE=1`. A run as root no longer
  leaves a root-owned `lib/__pycache__` beside the package or in the
  developer's clone. Remove an existing one with `sudo rm -rf
  lib/__pycache__`.
- Documentation: runtime evidence for the deployment profiles on Linux. On
  Debian 13 WSL2, `strict`, `balanced`, and `developer` give the expected
  results with Claude Code 2.1.337 and the Antigravity CLI 1.5.26.
- Documentation: the Antigravity app reads `~/.gemini/GEMINI.md` and starts
  the servers in `~/.gemini/config/mcp_config.json`; only the permission keys
  miss it.

## 1.3.2 - 2026-12-07

Upgrade note: re-run the installer or deploy with this release on hosts with
the Antigravity CLI. It removes rules that sit in two permission lists, and
going back from `strict` to `balanced` keeps `npm run` and `npm test` in
`ask` there.

- **Fixed: Antigravity ran `npm run` and `npm test` without a prompt under
  `strict` on hosts installed with `balanced` first.** The merge never removes
  rules, so the earlier `allow` entry stayed next to the new `ask` entry, and
  Antigravity CLI 1.5.25 lets `allow` win when the rule text is identical,
  against its documented deny > ask > allow. The new manifest field
  `stricter_list_wins` makes both engines drop from `ask` and `allow` every
  rule that a stricter list holds, including rules developers added there.
  `verify-install.py` reports a rule left in two lists. Verified on Windows:
  reinstalling `strict` removed 4 leftover duplicates, and `npm run` asked
  again.

## 1.3.1 - 2026-12-07

Upgrade note: re-run the installer or deploy with this release on every host
with Claude Code managed settings. Until then, the rules lock stays off.

- **Fixed: the Claude Code rules lock was never active.** AgentShield wrote
  `allowManagedPermissionRulesOnly` inside `permissions` in
  `managed-settings.json`; Claude Code reads it only at the top level and
  ignored the nested copy silently. Developers could therefore add their own
  allow, ask, and deny rules under every profile. The key is now top-level,
  and the detector, status line, and validator check it there and reject a
  nested copy. Upgrade note: under `strict` and `balanced`, rules in user,
  project, and local settings now stop applying, as documented; use
  `developer` to keep them.
- `verify-install.py` no longer reports `allowNonWorkspaceAccess` as missing
  on Antigravity: the CLI drops the key while it is `false`, the documented
  default. The new manifest field `omitted_at_zero` records that.
- Documentation: runtime evidence for the deployment profiles on Windows.
  With Claude Code 2.1.337, `/status` reports "Managed settings only" under
  `balanced`, and `developer` honors user rules while the managed `ask` still
  wins over a user `allow`.

## 1.3.0 - 2026-12-07

Upgrade note: on Windows, Antigravity CLI rules change form, so re-run the
installer or deploy with this release. Fleets that pass no profile keep
`balanced`, which is unchanged.

- Deployment profiles: `-PolicyProfile` / `--policy-profile` selects `strict`,
  `balanced` (default, unchanged), or `developer`. `strict` asks before
  `npm run`, `npm test`, and cloud reads, and denies `curl` and `wget`;
  `developer` lets developers add their own Claude Code allow rules. The
  applied profile is recorded in `agentshield-profile.json` beside the Claude
  managed settings, and the detectors check against it.
- On Windows, the Antigravity command rules are now written as full-line
  regex (`command(regex:curl( .*)?)`), through the new manifest field
  `command_regex_by_os`. The Antigravity CLI matches whole lines in Windows
  shells, so the earlier prefix rules did not stop commands with arguments
  there. Verified with Antigravity CLI 1.5.25: `curl` is refused and
  `npm run` asks under `strict`.
- Antigravity permissions are documented as CLI-only. The Antigravity app does
  not read `~/.gemini/antigravity-cli/settings.json`: app 2.38.0 ran a denied
  `curl`. `vendor-antigravity.md` now gives the manual app setup.
- The opt-in `code-quality` MCP template now covers Codex. It adds `semgrep` to
  the managed MCP allowlist in `requirements.toml` and, on Linux and macOS,
  defines the server in `managed_config.toml`. On Windows the developer
  registers it with `codex mcp add semgrep -- semgrep mcp`. Without the
  template the Codex allowlist stays empty. Verified with Codex 0.174.0.
- Re-running the installer leaves identical files and their backups alone,
  and reports them as unchanged.
- The Windows installer console output shows the engine plan again.
- In staged mode, the pre-commit scan checks only staged IaC, read from the
  index. The hook probes for a working Python before running the scan.
- Antigravity allows `npm audit` and asks for `npm audit fix`, matching
  Claude Code.
- Baseline files carry NIST SSDF and OWASP reference headers.
- Documentation: a WSL runtime runbook for the Codex MCP allowlist, the
  deployment profile design and runtime test procedure, the plugin template
  admission checklist, and the uninstall and rollback roadmap.

## 1.2.0 - 2026-11-30

- Added the opt-in `code-quality` MCP template for Claude Code, Claude Desktop
  on Windows and macOS, and Antigravity. The template registers a locally
  provided Semgrep binary. The default installation adds no MCP server, and
  Codex keeps an explicit empty managed MCP allowlist.

## 1.1.1 - 2026-11-26

- The Windows and Unix Falcon RTR apply scripts in the operator ZIP now contain
  the SHA-256 of the deployment ZIP built alongside them. The 41 deployment
  files match v1.1.0. Use the two v1.1.1 archives together.
- Added upgrade guidance for Falcon RTR, Intune, VS Code GPO and Bitbucket.

## Changes shipped through v1.1.0 (2026-11-25)

- Prefer MXC for the managed Windows Codex sandbox and permit only the elevated
  legacy fallback. Two Windows CLI pilots observed MXC and successful execution.

- Removed unsupported Codex command rules from Unix managed defaults. Command
  restrictions remain in `requirements.toml`; ordinary workflows use approval
  or an operator-selected Auto-review session.
- Minimized retained evidence for manual secure-development benchmarks. The
  scorecard record now keeps sanitized outcomes and scores, not transcripts,
  commands, paths, workspace files, or raw tool output.
- Clarified that local Gitleaks and Trivy scans are audit-only. Any blocking
  merge or release gate belongs to a separately managed remote pipeline.
- Added a non-destructive macOS smoke-test runbook. macOS remains pending
  validation on a real host; the runbook does not apply configuration or
  install scanners.
- Documented the isolation contract required before automated agent benchmark
  collection can be added. Interactive benchmark scoring remains supported;
  uncontained local agent runners are not distributed.
- Added an optional, local-only Claude Code security posture panel prototype.
  It reads a bounded sanitized scan-state record on demand and is excluded from
  installers, deployment targets, endpoint packages, and managed payloads.
- Added a disabled Claude write-guard pilot with synthetic tests and a Windows
  build helper. It is not included in installers, deployment targets, endpoint
  packages, or managed payloads.
- Split vendor-specific guidance out of always-loaded Claude Code, Codex, and
  Antigravity context. Short pointers now reference adjacent vendor appendices;
  managed Claude also installs the security review playbook beside its context
  file.
- Added an offline-capable local scanner runner for Windows, Linux, and macOS.
  It scans secrets, IaC, and dependency surfaces with Gitleaks and Trivy, and
  returns structured automation results.
- Added scanner runner verification to endpoint installation checks.
- Added a reproducible secure-development benchmark scorecard with a versioned,
  sanitized report format for Codex and Claude comparisons.
- Documented the Claude Mods threat model and opt-in admission requirements;
  no executable Mod is deployed by default.
- Replaced the Falcon workflow baseline with the v3 custom-script flow,
  including package SHA-256 verification, bounded staging cleanup, and typed
  failure states.
- Rewrote the public Falcon RTR templates, mock fixtures, custom scripts, and
  operator guide in English.

## 1.0.2 - 2026-11-03

- Corrected Falcon RTR JSON result conditions using the syntax validated by a
  mocked Windows workflow.
- Added Linux and macOS Falcon RTR workflow templates for tenant-specific mock
  and pilot validation.
- Added Unix verification assets to `-IncludeShell` packages and restored
  Bash 3.2 compatibility in the Unix fleet deployment script for macOS.
- Added a Linux/macOS managed-control detector for MDM and Falcon RTR.
- Split deployment payloads from optional Falcon and GPO integration assets.
- Confirmed Falcon mock success paths for the Windows, Linux, and macOS
  workflow templates; live pilots remain required.
- Added sanitized Falcon mock fixtures for manual Test-view configuration after
  a workflow import.
## 1.0.1 - 2026-11-03

- Added a Falcon Fusion RTR workflow template with mock-test guidance and
  pilot-first rollout controls.
- Included the Falcon RTR template and its guide in the Windows release ZIP.

## 1.0.0 - 2026-11-02

- Added managed security baselines for Codex, Claude Code, Claude Desktop,
  Antigravity, VS Code, and local Git hooks.
- Added Windows, Linux, macOS, and Windows/WSL deployment paths.
- Added Console, JSON Lines, and Quiet automation output modes.
- Added endpoint transcripts, post-deployment verification, and a native
  PowerShell detector for Intune managed-layer detection.
- Added benchmark fixtures for secure-development and prompt-injection tests.
- Added source, behavior, package, and payload-parity validation.
