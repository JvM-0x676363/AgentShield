# `targets/` application manifests

Each manifest describes one target: destination, format, merge strategy, and
payload. Installers do not contain per-tool configuration blocks; they iterate
these manifests.

This prevents duplicated platform logic across multiple installers. The
configuration validator exists because manifest/installer drift is a real
deployment risk.

## Targets

| Target id | Label | Scope | Tool group |
|---|---|---|---|
| `antigravity` | Antigravity (Google) | user | `antigravity` |
| `claude-code` | Claude Code CLI | user | `claude` |
| `claude-managed` | Claude Code managed-settings | machine | `claude`, `managed` |
| `codex-managed` | Codex CLI requirements | machine | `codex`, `managed` |
| `codex-user` | Codex CLI user config | user | `codex` |
| `vscode` | VS Code settings | user | `vscode` |

## Schema

| Field | Required | Description |
|---|---:|---|
| `id` | Yes | Unique identifier matching the filename. |
| `label` | Yes | Text displayed by installers. |
| `tool` | Yes | `policy/policy.json` coverage key. |
| `scope` | Yes | `user` iterates profiles; `machine` applies once. |
| `requires_admin` | Yes | Machine targets require `true`; user targets require `false`. |
| `selectors` | Yes | Short names accepted by `--only`, in addition to `id`. |
| `enforcement` | Yes | Per platform: `hard` or `advisory`. |
| `files[]` | Yes | File specifications described below. |
| `preflight[]` | No | Warning-only checks. |

## `files[]`

| Field | Description |
|---|---|
| `dest` | `windows`/`linux`/`darwin` map. An omitted OS skips the target. |
| `format` | `json`, `toml`, or `markdown`. |
| `strategy` | One of the strategies below. |
| `payload` | Literal JSON payload. |
| `payload_lines` | TOML/text line array, avoiding a TOML writer. |
| `payload_file` | Literal content from a file in `policy/`. |
| `payload_file_by_os` | OS-specific payload file map. |
| `compose` | `policy/` paths concatenated for Markdown. |
| `append_if_selected` | `overwrite` only. List of `{"selectors": [...], "fragment": "policy/..."}`. Each fragment whose selectors `--only` names is appended once, after a blank line. Selectors must belong to optional templates, so `all` never adds a fragment. |
| `profile_patch` | Inline JSON `payload` only. Keyed by `strict` or `developer` (`balanced` is the payload as written). Each holds `remove`/`add` (dotted path to a list, items) and `set` (dotted path to a scalar, value). Applied by both engines before the strategy; an `add` item already present or a `remove` item missing fails the target. See [docs/DEPLOYMENT-PROFILES.md](../docs/DEPLOYMENT-PROFILES.md). |
| `command_regex_by_os` | Antigravity only, inline JSON `payload`. Maps an OS (`windows`, `linux`, `darwin`) to dotted paths of rule lists. On that OS, after `profile_patch`, both engines rewrite each `command(x)` to `command(regex:x( .*)?)`, escaping regex characters in `x`; `command(*)`, existing `regex:` rules and non-command rules are kept. Needed on Windows, where Antigravity matches command rules against the whole line. A missing path, a non-list, or a rule repeated after the rewrite fails the target. |
| `home_path_rules_by_os` | Antigravity only, inline JSON `payload`. Maps an OS to dotted paths of rule lists. On that OS, after the command rewrite, both engines write each `read_file(~/x)` and `write_file(~/x)` as `read_file(<HOME>/x)`, with the target HOME and `/` separators; other rules are kept. Needed on every OS: CLI 1.5.30 on Windows and 1.6.0 on Linux do not expand `~` in these rules. A missing HOME, a missing path, a non-list, or a rule repeated after the rewrite fails the target. |
| `command_regex_any_position` | With `command_regex_by_os`. Dotted paths, a subset of the `command_regex_by_os` paths, whose rules get the any-position form instead: `command(regex:(.*[;&\|({])?\s*(?i:prog(\.exe)?) args([\s;&\|)}].*)?)`. The program name matches in any case and with `.exe`; the arguments keep their case, so `git branch -D` does not match `-d`. The rule then also matches `x` after `;`, `&`, `\|`, `(` or `{`, so a chained line such as `git status; curl x` cannot pass a deny or ask rule. Antigravity uses it for `deny` and `ask`; `allow` keeps the start-only form. A non-list, a repeat, or a path outside `command_regex_by_os` fails the target. |
| `stricter_list_wins` | `merge-permission-lists` only. The `lists` names, strictest first (`["deny", "ask", "allow"]`). After the merge, both engines drop from each list every string rule that a stricter list holds, including rules the user added, and report `-N duplicates`. A merge that removes a rule writes no append-only rollback receipt. Needed for Antigravity, whose CLI lets `allow` win over an identical `ask` rule. Fewer than two names, an unknown name, or a repeat fails the target. |
| `omitted_at_zero` | `merge-missing-keys` only. Keys the client drops from its file while they hold their zero value (`false`, `""`, `0`), as Go's `omitempty` does. The installer still writes them; `verify-install.py` reads an absent key as the zero value the payload wrote. Each key must be in the payload with a zero value. |
| `backup` | Creates `.bak` before modification when applicable. A rerun that would write identical bytes changes nothing, so the backup of a user edit survives. |

## Strategies

| Strategy | Behavior |
|---|---|
| `overwrite` | Replaces a file owned entirely by AgentShield. Skips the write, backup and receipt when the file already holds the payload. |
| `merge-permission-lists` | Merges `deny`/`ask`/`allow` arrays under the configured key. |
| `merge-mcp` | Merges only the MCP server key. |
| `merge-missing-keys` | Adds missing keys without overwriting user values. |
| `md-block` | Updates a marker-delimited Markdown block idempotently. |
| `remove` | Deletes a destination whose presence changes product behavior. Requires a rationale in `$comment`. |

## Important behavior

`managed-mcp.json` is removed rather than written because its presence enables
exclusive enterprise MCP configuration in Claude Code. Stopping future writes
does not remove a file that was already deployed.

No target writes `~/.codex/config.toml`: duplicate TOML keys are parse errors.
AgentShield uses `requirements.toml` for Codex enforcement. On Linux and macOS,
it also owns `/etc/codex/managed_config.toml` for defaults. Current Windows
clients ignore `~/.codex/managed_config.toml`; Windows defaults stay in the
Settings UI or developer-owned `config.toml`, which the installer does not edit.

## Selectors

A target is selected when `--only` matches its `id` or an entry in `selectors`.
The `tool` field is not a selector. Current conventions are:

| Selector | Purpose |
|---|---|
| `<id>` | Select one target. |
| `claude`, `codex`, `antigravity`, `vscode` | Tool groups. |
| `managed` | Every machine-scope enforcement target. |
| `all` | Reserved engine default; manifests must not declare it. |

When adding an agent, add its tool selector and `managed` when the target has
machine scope.

## Instruction delivery

Context files such as `CLAUDE.md`, `AGENTS.md`, and `GEMINI.md` use `md-block`
and `compose`. The full security review playbook is delivered with `overwrite`
and is read only for reviews; it must not be composed into every prompt.

## Optional code-quality targets

The `template-code-quality` selector (alias `mcp-semgrep`) enables claude-code-quality,
claude-desktop-code-quality and antigravity-code-quality. It also appends the
Codex fragments declared by `codex-managed` through `append_if_selected`: the
`semgrep` allowlist entry in `requirements.toml`, and on Unix the server
definition in `managed_config.toml`. The default all selection skips optional
targets and fragments. To verify a deployment that opted in, use
`verify-install.py --only all,template-code-quality`.
