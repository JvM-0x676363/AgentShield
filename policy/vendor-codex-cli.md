## Codex CLI - what the policy layer actually covers

This appendix is specific to OpenAI Codex CLI. The facts here are NOT true of
the other assistants; do not generalize them.

Codex combines a sandbox and approval policy with managed filesystem
requirements. This differs from Claude Code's per-tool grammar:

- Permission profiles - this deployment permits only the managed
  `security_readonly` and `security_workspace` profiles. They inherit,
  respectively, `:read-only` and `:workspace`, and add secret-read denials.
- `approval_policy` - `on-request`, `never`, or granular policy controls when
  the agent pauses for approval. `untrusted` is no longer configurable: it
  describes behavior derived from `trust_level = "untrusted"` in a project and
  can therefore still appear in `allowed_approval_policies`.
- `sandbox_workspace_write.network_access` - the boolean that re-enables
  network inside a writable sandbox. Leaving this `false` is what closes the
  exfiltration channel, and it does so more completely than denying `curl` by
  name: it is enforced by the OS sandbox, not by matching a command string.

Managed `requirements.toml` defines filesystem rules inside each permission
profile. This deployment puts deny globs under `:workspace_roots`; the Windows
payload also lists exact credential-store paths for direct file tools. On
Linux/macOS, `:workspace` already excludes `HOME`; repeating those paths makes
Bubblewrap mount outside its new root and prevents startup. The filesystem rule
is additional, not a substitute for the sandbox. With MXC, the rule also stops a
shell command: `type fake.kdbx` in the workspace got "access denied". The
`elevated` backend was not tested for this.

On Windows MXC, deny patterns containing `**` are expanded before sandbox
startup. `glob_scan_max_depth = 4` therefore lives inside both managed profiles,
and the patterns are relative to `:workspace_roots`, never `C:\\**`. This avoids
an unbounded drive scan that would make Codex refuse to start the sandbox. The
bound is a startup-safety control, not a claim that every possible sensitive
filename is discoverable.

### The managed layer

Two separate admin files, with different strength:

| File | Windows | Unix (Linux/macOS) | Strength |
|---|---|---|---|
| `requirements.toml` | `%ProgramData%\OpenAI\Codex\requirements.toml` | `/etc/codex/requirements.toml` | Users **cannot** override. A conflicting local value falls back to a compatible one and the user is notified. |
| Managed defaults | Settings UI or user `~/.codex/config.toml` | `/etc/codex/managed_config.toml` | Defaults only. Windows defaults remain user-owned; Unix defaults reapply at startup. |

Admins can constrain approval policies and reviewers, sandbox modes, permission
profiles, web search modes, the MCP server allowlist, plugin marketplace
sources, feature flags, network access rules and command execution rules.
Command rules belong in `requirements.toml`; current Codex clients ignore a
`[rules]` section in `managed_config.toml`.

The MCP allowlist in `requirements.toml` is empty by default, so no server
starts. A user can still add one to `config.toml`; it is listed as
`disabled: requirements` and never launched. An entry under
`[mcp_servers.<name>.identity]` with `command = "<binary>"` enables a server
only when both its name and its command match. The command is compared as
written: `/usr/local/bin/semgrep` does not match `semgrep`. The optional
code-quality template adds such an entry for `semgrep`. On Unix it also
defines the server in `managed_config.toml`; on Windows the developer
registers it with `codex mcp add semgrep -- semgrep mcp`.

Codex 0.138.0+ is mandatory in this deployment. Permission profiles are the
current interface; `security_workspace` is the default and raw built-in
profiles are intentionally unavailable, so the filesystem denials cannot be
skipped by changing profile. **On native Windows, use 0.167.0 or later** (see
"Windows fallback" below). Legacy `sandbox_mode` and `allowed_sandbox_modes`
are intentionally absent so an older client cannot be mistaken for supported.

### Windows fallback in this deployment

The managed policy prefers MXC. Before 0.167.0, MXC does not start when the parent
folder of a denied path does not exist: `CreateProcessSecurityEnvironment failed
(0x80070003)`. On 29 December 2026, 0.166.0 failed on a PC without `~/.gem`, and
started after that folder existed. Codex 0.167.0 and later create each missing
folder, with an empty `.chatgptcreated` file in it. The installer warns about an
older `codex` on `PATH`; `deploy.ps1` does not check the version.
The policy permits only the `elevated` legacy fallback because
it preserves filesystem boundaries and stronger network isolation than
`unelevated`.

An administrator must provision it once for each employee identity and Codex
home. On Windows, `install.ps1` and `deploy.ps1` do this after successfully
applying the managed Codex target, using `codex sandbox setup --elevated --user
<IDENTITY> --codex-home <CODEX_HOME>`. If the Codex binary is not available in
the administrative PATH, they leave a visible pending warning so the package
can be reapplied after installation. When Codex Desktop has registered the sandbox
accounts as its own (`HKLM\SOFTWARE\OpenAI\Codex\WindowsSandboxService\RegisteredCore`
with a `runtime`), Codex refuses this setup, also in 0.180.0. The scripts then skip
it and report `desktop`. If the Desktop of another profile owns the accounts, they
report `failed`, and only MXC can work for this profile. The setup needs elevation; the developer's
normal Codex session and its sandboxed commands do **not** run as administrator.
Do not fall back to `unelevated` without an explicit risk decision: it has
weaker network isolation and does not support denied read paths.

### Two gotchas this deployment works around

- **We never write `~/.codex/config.toml`.** A duplicate key in TOML is a parse
  error, not a last-one-wins override. Appending our block to a config the dev
  already customized would leave a file Codex cannot load. Current Windows
  clients ignore `managed_config.toml`, so AgentShield only enforces
  `requirements.toml` there. Unix managed defaults remain in the system-owned
  `managed_config.toml`.
- **`~/.codex/AGENTS.override.md` wins over `~/.codex/AGENTS.md`.** If a dev has
  the override file, our global guidance is silently ignored - the installer
  detects this and warns. A repo-level `AGENTS.md` also takes precedence over
  the global one on conflicts, so global guidance here is a default, not a
  ceiling.

### Telemetry, control files and deletes

- **Telemetry.** On Linux and macOS, `managed_config.toml` sets
  `analytics.enabled = false` (no Statsig metrics exporter) and
  `feedback.enabled = false` (no `/feedback`). On Debian with Codex 0.172.0, the
  app server read both values from `/etc/codex/managed_config.toml`, and setting
  them to `true` with `-c` did not change them. What Codex sends was not measured.
  Windows clients ignore that file, and AgentShield never writes
  `config.toml`, so on Windows the developer sets both keys in
  `~/.codex/config.toml`. Codex 0.172 knows both keys: in `config.toml`, a
  string value for either one fails the load, while a misspelled table is
  ignored.
- **Control files.** `security_workspace` extends `:workspace`, so the sandbox
  refuses writes outside the workspace roots. That covers `~/.gitconfig`, the
  hook folders and the shell profiles without a rule per file.
- **Secrets.** The Windows profiles also deny `~/.config/gh` (GitHub CLI
  token), `~/.gem/credentials` and `~/.cargo/credentials.toml`. On Linux and
  macOS, `:workspace` already excludes `HOME`.
- **Deletes.** `requirements.toml` prompts for `rm -rf` and `rm -fr`.

### Who answers a `prompt` rule

A `prompt` rule asks for an approval. It does not always ask a person. With
`approvals_reviewer = "auto_review"`, a model reviews the request and can approve
it. The source of Codex 0.180.0 says that eligible OpenAI sessions use this
reviewer by default. On Windows, `python --version`, `node --version`, and
`git push --dry-run` then ran with no question. With `approvals_reviewer = "user"`,
`python --version` did not run in `codex exec`, which cannot ask.

AgentShield permits both reviewers. `forbidden` rules and the sandbox apply with
each one, but a `git push` can leave the machine before a person sees it. To require
a person, add this top-level key to `requirements.toml`, above the first table:

```toml
allowed_approvals_reviewers = ["user"]
```

An installation of the package writes the original file again, and the detector
reports a changed file. So make this change in your copy of the policy, and build
the package from it. This key was read in the Codex documentation and source, and
not tested here.

### What the command rules do not see

Command rules are not a containment boundary. The sandbox is. This was measured
on Debian with Codex 0.172.0, in real `codex exec` sessions, with test rules in a
trusted project. A rule that forbids `curl` gave these
results:

| Command | Result |
|---|---|
| `curl --version`, `/usr/bin/curl --version` | Blocked |
| `ls && curl --version`, `curl --version \| head -1` | Blocked |
| `bash -c`, `bash -lc`, `sh -c`, or `env bash -c` with `curl` inside | Ran |
| `curl --version > o.txt`, `curl --version $EXTRA` | Ran |
| `ls *.md; curl --version`, `(curl --version)`, a `for` loop | Ran |

Codex runs each command as `/bin/bash -lc '<command>'`. It checks the parts of a
simple line. With a redirect, a variable, a glob, a subshell, or a loop, no rule
for the inner command applied.

- **Covered.** `requirements.toml` prompts for `bash -c` and `sh -c`. In the test,
  the rule stopped both, and `ls *.md | wc -l` and `git status > s.txt` still ran.
- **Not covered.** `bash -lc`, `env bash -c`, and each line in the last two rows
  of the table. `bash -c '...' > file` also ran.
- **Why there is no `-lc` rule.** It also matches the wrapper that Codex adds. In
  the test it stopped `ls *.md | wc -l`. Developers would approve most lines
  without reading them.
- **The sandbox holds.** On 29 December 2026, with the managed rules in
  `/etc/codex`, Codex blocked `curl --version` and asked before `bash -c` and
  `sh -c`. `curl https://example.com > n.txt` matched no rule and ran, but the
  sandbox gave it no network: "Could not resolve host".
- **`rm -rf`.** Codex refused it with its own check, also inside `sh -c`, and
  before any rule of ours.
- **Windows.** On 29 December 2026, with Codex 0.180.0 and the managed policy,
  Codex blocked `curl`, `curl.exe`, and `git status; curl.exe --version`. These ran:
  `curl.exe --version > o.txt`, `cmd /c curl --version`, and
  `powershell -Command "curl.exe --version"`. A request to `example.com` with a
  redirect matched no rule, and the sandbox gave it no network. The sandbox also
  stopped a write outside the workspace. There is no rule for
  `powershell` or `cmd`, because Codex can use PowerShell as its own wrapper, and
  a rule could then ask for every command.
