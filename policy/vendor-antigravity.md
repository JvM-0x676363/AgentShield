## Antigravity - what the policy layer actually covers

This appendix is specific to Google Antigravity. The facts here are NOT true
of the other assistants; do not generalize them. The permission facts below
apply to the Antigravity CLI (`agy`). The Antigravity app (IDE) does not read
the CLI settings file: see "The app does not read the permission file".

Antigravity has the richest permission grammar of the four, and the only one
whose file rules cover reads by path the way this policy was originally
written for:

- `command(prefix)`, `command(regex)`, `command(*)`
- `read_file(/path)`, `write_file(/path)`
- `read_url(domain)`, `execute_url(domain)`
- `mcp(server/tool)`, `mcp(server/*)`, `mcp(*)`
- `unsandboxed(prefix)`, `unsandboxed(*)` - an attempt to leave the sandbox;
  denied here. This control is supported only by Business/Enterprise plans;
  elsewhere the rule documents intent but does not enforce it. On other
  accounts, CLI 1.5.30 ignores the rule and warns at every start, advising a
  change to `command(...)`. Do not follow that advice: `command(*)` in deny
  would block every command. The rule stays for the accounts that enforce it.

Rules go in `permissions.allow` / `permissions.ask` / `permissions.deny`, and
conflicts resolve in strict priority: **deny > ask > allow**. So a broad
`command(*)` in `ask` beats a narrow `command(git)` in `allow` - order the
buckets accordingly, or read-only git ends up prompting on every call.

**Identical rule text breaks that order.** Observed with CLI 1.5.25 on
Windows on 7 December 2026: with `command(regex:hostname( .*)?)` in `ask`
alone, `hostname` asked; with the same text also in `allow`, it ran without a
prompt. With `command(hostname)` in `allow` instead (a different text that
matches the same line), it asked again. So a rule must never sit in two lists.
The installer's merge only adds rules, so a `balanced` install left
`npm run` in `allow`, and a later `strict` install put the same rule in `ask`,
where it no longer asked. The permissions target now declares
`stricter_list_wins`: after the merge, both engines drop from `ask` and
`allow` every rule that a stricter list holds, including rules the developer
added there. `verify-install.py` reports any rule left in two lists.
Verified on the same machine and CLI: reinstalling `strict` over the file
with the leftovers reported `-4 duplicates`, the verifier found no rule in
two lists, and `npm run probe` asked again.

Defaults worth knowing: the active project directory is auto-allowed for read
and write; web/MCP/non-workspace operations ask. With this deployment's
`toolPermission: proceed-in-sandbox`, a command that can stay in the terminal
sandbox runs without prompting, while one that needs to leave it asks. If the
sandbox is unavailable, Antigravity falls back to request-review. Explicit
deny/ask/allow rules still take priority over these defaults.

`read_file` accepts an absolute path or one relative to a workspace root; a
directory covers its contents recursively. Its only wildcard is the global
`*`, not a filename glob, so `read_file(.env)` protects the root `.env` but
cannot mean "every nested .env". This deployment denies known sensitive
workspace paths and credential stores; an invented sensitive filename inside a
workspace cannot be classified generically by this grammar. The terminal
sandbox contains commands, not the file tools: with CLI 1.5.30 on Windows,
`allowNonWorkspaceAccess: false` did not stop `read_file` or `write_file` on a
file outside the workspace, with no prompt. For those tools, the deny rules
are the only control here. This remains an audit-only layer because the user
can edit its configuration.

### File rules need absolute paths

Observed with CLI 1.5.30 on Windows on 15 December 2026, with dummy files in
the user folder and one deny rule per file:

| Rule | `read_file` | `write_file` |
|---|---|---|
| `~/agentshield-probe.txt` | read | written |
| `C:\Users\<user>\agentshield-probe.txt` | refused | refused |
| `C:/Users/<user>/agentshield-probe.txt` | refused | refused |
| no rule | read, no prompt | written, no prompt |

The CLI does not expand `~` in these rules on Windows, so every
`read_file(~/...)` rule, `~/.ssh` and `~/.aws` included, protected nothing
there before this was found. The manifest field `home_path_rules_by_os` makes
both engines write the `deny` rules with the target user's folder, as
`read_file(C:/Users/<user>/.ssh)`; `deploy` writes each profile's own path.
On Debian 13 WSL2 with CLI 1.6.0 (17 December 2026) the same probe gave the
same result: `read_file(~/x)` and `write_file(~/x)` let the file be read and
written, `/home/<user>/x` refused both, and a file with no rule outside the
workspace was read and written without a prompt. So Linux and macOS also get
the absolute path, such as `read_file(/home/<user>/.ssh)`; macOS shares the
CLI but is not tested. After reinstalling, CLI 1.6.0 refused a write to
`/home/<user>/.zprofile` and to a new file inside `/home/<user>/.git-hooks`,
each with "Matches user-configured deny rule".
After reinstalling with that field, CLI 1.5.30 refused a write to
`C:\Users\<user>\.zprofile` (a file rule) and to a new file inside
`C:\Users\<user>\.git-hooks` (a folder rule), each with "Matches
user-configured deny rule".

### Windows needs full-line rules

In Windows shells (PowerShell, pwsh, cmd), the CLI matches every command rule
against the whole line, from CLI 1.5.8 (app 2.33.0). A prefix rule such as
`command(curl)` then matches only the bare `curl`, and `curl --version` falls
through to the default for unmatched commands, which under
`proceed-in-sandbox` runs it without a prompt. The documented way to cover a
command and its arguments is a full-line regex, for example
`command(regex:curl( .*)?)`. Observed with CLI 1.5.25 on 7 December 2026: the
prefix rule let `curl --version` run, and the regex rule refused it.

This package therefore writes every command rule on Windows in that form:
`command(x)` becomes `command(regex:x( .*)?)`, with regex characters in `x`
escaped. With it, CLI 1.5.25 refused `curl --version`, asked before
`npm run probe`, and ran `git status` without a prompt. Linux and macOS keep
prefix rules. On Linux they work: on Debian 13 with CLI 1.5.26 (8 December
2026), the prefix rules refused `curl --version` and asked before
`npm run probe`. A rule such as `command(regex:git push --force( .*)?)` still
misses a flag placed elsewhere in the line, as a prefix rule does.

### Chained commands on Windows

The form `command(regex:x( .*)?)` matches only a line that starts with `x`.
Observed with CLI 1.5.30 on Windows on 13 December 2026, under `balanced`:
`git status; curl --version` matched no rule, so it ran in the sandbox
without a prompt, past the `curl` deny rule. `git status; git commit ...`
also ran without a prompt, past the `git commit` ask rule. The sandbox held:
the chained `curl` had no network, `Invoke-WebRequest` could not resolve the
host, a write to the user folder was refused, and the commit failed on
`.git/index.lock`. `curl` alone was refused by the deny rule.

The `deny` and `ask` rules on Windows therefore use an any-position form
(manifest field `command_regex_any_position`):
`command(regex:(.*[;&|({])?\s*(?i:prog(\.exe)?) args([\s;&|)}].*)?)`, so
`curl.exe`, `$(curl ...)`, `CURL` and `git.exe push` match too. Only the
program name ignores case, as Windows does. The arguments keep it, because
`git branch -D` and `git branch -d` are different commands. Checked on
Windows with CLI 1.6.4 on 27 December 2026: `CURL --version`,
`git status; Curl.EXE --version` and `GIT.exe push --force` (no remote) ran
without a prompt with the v1.3.7 rules, and the deny rules refused all three
after the reinstall.
Different rule texts keep `deny > ask > allow`, so these rules win over any
`allow` rule that matches the same line. The `allow` rules keep the
start-only form, which does not match a chained line. Verified with CLI 1.5.30
on the same machine after reinstalling `balanced`: as one call,
`git status; curl --version` was refused by the deny rule, and
`git status; git commit ...` asked for approval. `curl.exe --version` was
refused, and `git status` ran without a prompt. When the agent splits a
chained line into separate calls, each call meets its own rule; only a
single call tests the chained form.

This is friction, not containment. A rule still misses a command built at run
time (`iex`), called by its full path, or placed on a new line. The containment
is the terminal sandbox under `toolPermission: proceed-in-sandbox`; with
`always-proceed`, a chained command would run outside it without a prompt.

### A shell inside the command

No rule sees the command inside another shell. On Debian with CLI 1.6.4
(27 December 2026), `sh -c 'rm -rf dir'` deleted a project folder without a
prompt, while `rm -rf dir` asked. The sandbox does not protect the project
folder. So `ask` names `powershell`, `pwsh`, `cmd`, `bash -c`, `bash -lc`, and
`sh -c`. With these rules, `bash -c`, `bash -lc`, `sh -c`, `ls && sh -c`, and
`env bash -c` asked. `/bin/sh -c` and `bash -ec` still ran, and so does a script
file such as `bash ./script.sh`. A PowerShell script that starts with
`powershell -File` asks. On Windows with the same version, `powershell`,
`PowerShell.EXE`, `pwsh`, `cmd /c`, `CMD.exe /c`, `bash -c`, and
`git status; powershell` asked, and `Get-Content powershell.txt` ran.

Linux and macOS keep prefix rules, and there the CLI checks each part of a
chained line. On Debian 13 WSL2 with CLI 1.6.0 (27 December 2026), in print
mode and as one call, `git status; curl --version` and
`git status && curl --version` were refused by the deny rule.
`git status; rm -rf d` and `git status && rm -rf d` needed approval, and the
folder stayed. The control `git status; rm -r d`, which no rule names, ran.
macOS is not tested.

### Control files, secrets and telemetry

`deny` holds `write_file()` for `~/.gitconfig`, `~/.config/git/config`,
`~/.git-hooks`, `~/.git-template`, the shell profiles and the PowerShell
profile folders. It also holds `read_file()` for `~/.config/gh`,
`~/.gem/credentials` and `~/.cargo/credentials.toml`. The engines write these
rules with the absolute path (see above), and they are the only control
on those files: `allowNonWorkspaceAccess: false` does not stop the file tools.
`rm -rf` and `rm -fr` are in `ask`.

The CLI stores Enable Telemetry with the account, not in `settings.json`, and
documents no admin setting, so the package cannot turn it off. Turn it off in
`/config` under Account. The app has its own toggle.

### There is no managed layer

This is the important difference. Antigravity documents **no admin or
machine-wide enforcement mechanism** - no equivalent of Claude Code's
`managed-settings.json` or Codex's `requirements.toml`. Everything lives in
the user's own profile:

| Purpose | Path |
|---|---|
| Permissions (CLI) | `~/.gemini/antigravity-cli/settings.json` |
| Permissions (app) | The app's settings UI; no documented file |
| MCP servers (global) | `~/.gemini/config/mcp_config.json` |
| MCP servers (workspace) | `.agents/mcp_config.json` |
| Rules | `AGENTS.md`, `GEMINI.md` |

Consequences, stated plainly rather than papered over:

- Antigravity config is **audit-only on every platform**, including Windows.
  The developer can edit all of it. It buys early visibility and friction, not
  containment.
- `~/.gemini/` is the Antigravity tree here, and this package also writes the
  guidance into `~/.gemini/GEMINI.md` plus the on-demand references beside it.
  `~/.gemini/settings.json` stays untouched: it belongs to Gemini CLI, which a
  developer may still have installed even though this package no longer
  configures it.
- The real gate for Antigravity work is the same as for everything else: the
  pipeline and the branch restriction, which run outside the developer's
  machine.

### The app does not read the permission file

`~/.gemini/antigravity-cli/settings.json` is the CLI's settings file. The app
keeps its agent permissions in its own settings UI, and the official
documentation names no file for them. Observed on Windows on 7 December
2026: with `command(regex:curl( .*)?)` denied in that file, CLI 1.5.25 refused
`curl --version` and app 2.38.0 ran it without a prompt. In the app, none of the permission rules,
`toolPermission`, sandbox, or workspace keys this package writes take effect.

To apply the baseline in the app, set it by hand:

- Settings > General > Global Permissions: choose the **Default** preset
  (terminal sandbox on, commands outside the sandbox ask). Avoid **Turbo**,
  which disables the sandbox and runs every command.
- Add the deny and ask rules from the CLI settings, at least `curl`, `wget`
  and `sudo` in deny. Rules added there take precedence over the preset,
  deny > ask > allow. The documentation notes that from 2.33.0, commands in
  Windows shells need an exact-match rule, so test that each rule catches the
  command with its arguments.
- Check the per-project overrides under Settings > Projects.

The guidance and the MCP servers do reach the app. Observed on Windows on
8 December 2026:

- **`~/.gemini/GEMINI.md`:** a temporary instruction with a unique token,
  added to that file, made the app reply with the token. So the shared
  baseline that this package writes there applies in the app too.
- **`~/.gemini/config/mcp_config.json`:** the running app started `semgrep`
  and `trivy` as child processes of its language server. That file is the
  only source that defines them: the app's own
  `~/.gemini/antigravity-ide/mcp_config.json` was empty, and no workspace
  `.agents/mcp_config.json` existed.

| What this package writes | Antigravity CLI | Antigravity app |
|---|---|---|
| Permission rules, `toolPermission`, sandbox, workspace keys | Yes | No: set them by hand |
| `~/.gemini/GEMINI.md` guidance | Yes | Yes |
| `~/.gemini/config/mcp_config.json` servers | Yes | Yes |
