## Claude Code - what the permission rules actually cover

This appendix is specific to Claude Code. The facts here are NOT true of the
other assistants; do not generalize them.

The `deny` rules in `~/.claude/settings.json` are **not** a secret-containment
boundary. Do not treat them as one, and do not tell users they are:

- `Read(...)` and `Edit(...)` rules are enforced by the file permission checks.
  They cover the file tools (Read, Write, Edit, NotebookEdit) and nothing else.
- They do **not** cover shell access. `cat .env`, `grep -r . ~/.ssh`, `base64`,
  `python -c` and dozens of equivalents are not blocked by a `Read(...)` rule.
  A command denylist cannot close this gap - it is unwinnable, do not try.
- What actually bounds the damage is thinner than it used to be, and the
  wording here follows the config rather than the other way round. `curl`,
  `wget` and `sudo` sit in `ask`, not `deny`: the network egress path is
  **gated, not closed** - it takes one approval. Treat "the developer sees the
  command before it runs" as the actual control, and note that it is a control
  only while approvals are read rather than waved through. Any Bash command
  outside the `allow` list still prompts in the default permission mode.

One concrete gap in the current `allow` list, documented because it is an
accepted trade-off and not an oversight: `Bash(npm run:*)` is allowed while
`Bash(node:*)` asks. But `npm run <script>` executes whatever `package.json`
defines, so the broader capability is the one that does not prompt. Tightening
it would put an approval on the main build command of every JS project, which
is not worth it - so the gap stands, deliberately. It is one more reason the
`allow` list is a convenience layer, not a containment boundary.

Two behaviours verified on a real installed machine, not inferred from the
docs: both are limits to state, not bugs to fix:

- **`Read(**/.env)` is scoped to the workspace.** A `.env` inside the project
  is blocked (the rule even refuses a *write* to it, since the path is covered
  by a read deny). A `.env` outside the working directory: a temp folder,
  another checkout: is **not** matched: `**/` patterns resolve against the
  working directory. `~/.ssh`, `~/.aws`, `~/.gnupg` and `~/.kube` do carry
  absolute variants; `.env`, `id_rsa` and `id_ed25519` carry only the relative
  form, so outside the workspace they rely on `~/.ssh/**` or nothing.
- **The `git config --global core.hooksPath` deny also blocks READING it.**
  Prefix matching does not distinguish set from get, so the natural diagnostic
  ("is my hook configured?") is refused. That is friction, not protection.
  The workaround that answers the same question without tripping the rule:
  `git config --list | grep hooksPath`, or `git config core.hooksPath`.
  Narrowing the rule is not worth it, the set/get distinction would need a
  regex per variant, and the deny exists to stop the hook being disarmed.

**A command that matches no rule at all is the quiet gap.** It shows up in no
list, so nothing looks wrong, and it falls through to the default, which does
not prompt in auto mode. `git push --force` sat in `deny` from the start, which
made push look handled; plain `git push` matched nothing, and an agent
published to the remote without asking. Publishing does not undo: whoever
pulled, pulled. So `push`, `reset --hard`, `clean`, `rebase`, `restore`,
`branch -D` and the `remote` mutations are named in `ask`, and
`validate-config.py` section 5d fails the build if any of them stops matching.

**Rule order decides whether a rule works at all.** Evaluation is deny, then
ask, then allow, and the docs are explicit that "rule specificity doesn't
change the order": a broad `ask` swallows a narrower `allow`, and the allow
rule does nothing. `Bash(docker:*)` in ask left `Bash(docker ps:*)` in allow
dead here, silently, because a dead allow looks exactly like no allow. So
`ask` names the subcommands that mutate, and `allow` covers the read-only
ones. Dropping a broad `ask` opens nothing: Bash already prompts by default in
manual mode, and the `ask` list exists to force that prompt in auto mode.

Three rule-authoring facts, learned the hard way:

- Use `Edit(path)` to deny writes. A `Write(path)` rule is **not** matched by the
  file permission checks and silently protects nothing.
- Path patterns are platform-specific: `//Users/**` matches macOS only,
  `//home/**` Linux only, `//c/Users/**` Windows only. `~/...` is the portable
  form and resolves correctly on all three - prefer it, and keep the absolute
  variants only as extra coverage for other users on the same host.

**The `core.hooksPath` deny does not protect the file that holds it.** The
Edit tool could change `~/.gitconfig` or the hook in `~/.git-hooks/` and
disarm the local scan without running any denied command. A shell profile
(`~/.bashrc`, `~/.zshrc`, `~/.profile`, the PowerShell profile) is the same
kind of target: a line added there runs in every later session. So `deny`
holds `Edit()` for `~/.gitconfig`, `~/.config/git/config`, `~/.git-hooks/**`,
`~/.git-template/**`, the shell profiles, and `~/Documents/PowerShell/**` and
`~/Documents/WindowsPowerShell/**`. Like every `Edit()` rule, these stop the
file tools only, not a shell redirect. A PowerShell profile under a
redirected Documents folder (OneDrive) is not matched. `rm -rf` and `rm -fr`
are in `ask`, in the same way as `git reset --hard`; `rm -r -f` and
`Remove-Item -Recurse` do not match. With Claude Code 2.1.353 in auto mode,
print mode refused `rm -rf` for lack of approval, while `rm -r` ran.

**`Bash()` rules do not reach the PowerShell tool.** With the tool on, Claude
Code 2.1.353 in auto mode ran `Remove-Item -Recurse -Force` and `curl.exe`
without a prompt. So `deny` holds the bare name `PowerShell`, which removes the
tool, also when a user sets `CLAUDE_CODE_USE_POWERSHELL_TOOL=1`. On Windows,
Claude Code then needs Git Bash to run commands. Do not use these alternatives:

- A scoped rule such as `PowerShell(git push *)`: the docs say that it turns
  the tool on next to the Bash deny rules.
- `CLAUDE_CODE_USE_POWERSHELL_TOOL=0`: without Git Bash, Claude Code refuses to
  start.

A shell that starts from Bash is the same kind of gap: in auto mode,
`powershell -Command "Remove-Item ..."`, `pwsh -Command`, `cmd //c "rd ..."`,
and `bash -c 'rm -rf ...'` ran without a prompt. So `ask` holds `powershell*`,
`pwsh*`, `cmd*`, `bash -*c *` and `sh -*c *`. The rules use `*`, not regular
expressions, and letter case counts, so the usual spellings are listed too. A
mixed form such as `PoWerShell` does not match. A script run with
`powershell -File` prompts; `bash ./script.sh` does not. On Debian with 2.1.337,
a full path to the program and `env bash -c` also asked, although the docs say
that a rule does not match them. In auto mode, Claude Code tells the model which
tools are denied, so the model can refuse to start PowerShell from Bash and not
ask. Then the developer runs the script.

**`Bash()` rules do not reach an MCP tool that runs commands.** In auto mode,
an `rm -rf` through the `fastsh` server ran without a prompt. So `ask` holds
parameter rules such as `mcp__fastsh__run(cmd:*rm -rf*)` for two servers:
`terminal`, which Claude Desktop includes, and `fastsh`. A rule for a server
that is not installed has no effect. Know these limits:

- They need Claude Code 2.1.352 or later. Version 2.1.337 ignored them and still
  applied the other rules.
- They ask, also for a force push that `Bash()` denies. They look for the text at
  any position, so a search for `git push` asks too.
- Claude Code does not read inside objects, so each `run_batch` call of `fastsh`
  with `jobs` asks. A call with `cmds` asks only when a command matches.
- Text sent to a running `fastsh` session, and the command tool of any other MCP
  server, have no rule.

On Windows with 2.1.353 and the managed rules installed, the real `fastsh`
server asked before `rm -rf` through `run`, `run_batch`, and `session`, and ran
`git status` without a prompt. The `terminal` rules were tested only with a
server that uses the same tool name and runs nothing.

**The `PowerShell` deny also stops Claude from using the Terminal panel of Claude
Desktop.** With the managed rules installed on Windows, the app refused
`echo "git push"` through `run_in_terminal`: "Your organization's policy does not
allow shell commands". In the code of Claude Desktop 20.3155.1, a managed deny of
the whole `Bash` or `PowerShell` tool causes this, for any command. So the
`terminal` rules are a second layer that the app does not reach. Claude still runs
commands through Bash. The same rule is on Linux and macOS. In the code of 20.10192.1
for Windows, the check has no condition for the operating system, so expect the same
there; no live test was done. On a Mac, the app has a similar block for its simulator tools; whether this
rule causes it is not known. Do not remove the deny to get the panel back.

Telemetry is off: managed settings set `env.DISABLE_TELEMETRY` and
`env.DISABLE_ERROR_REPORTING` to `1`, and a managed key wins over the same key
in user settings. Any non-empty value opts out, `0` included. The user-scope
fallback adds the `env` block only when the file has none.
`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` is not used, because it also stops
auto-updates. `enableAllProjectMcpServers: false` keeps each server in a
project `.mcp.json` behind its own approval; a repository can ship that file.

### Three places a CLAUDE.md can live

Memory files are **concatenated**, not overridden - a later file does not win
over an earlier one. When two of them conflict, the docs are explicit that
Claude "may pick one arbitrarily", so do not treat load order as precedence.

| Scope | Path | Who can write it |
|---|---|---|
| Managed policy | Windows `C:\Program Files\ClaudeCode\CLAUDE.md` · Linux `/etc/claude-code/CLAUDE.md` · macOS `/Library/Application Support/ClaudeCode/CLAUDE.md` | Admin/root only |
| User | `~/.claude/CLAUDE.md` | The developer |
| Project | `./CLAUDE.md` or `./.claude/CLAUDE.md` | The team, via git |

The managed one is where a security baseline belongs, for one reason that the
others cannot offer: **it cannot be excluded.** `claudeMdExcludes` skips any
CLAUDE.md by path or glob - except this one. Writing it needs admin.

What it is **not**: enforcement. The same docs draw the line plainly - settings
rules are enforced by the client regardless of what Claude decides; CLAUDE.md
shapes behaviour and is not a hard enforcement layer. Managed CLAUDE.md makes
the guidance undeletable and always loaded. Blocking an action is still the job
of `permissions.deny` and hooks next door.

Because the files concatenate, shipping the same guidance to both the managed
and the user path would pay for it **twice in every prompt**. So the user-scope
copy is a fallback: it is written only while the managed file is absent, and
removed once the managed file appears.

### The managed layer

Settings precedence, highest first: managed settings -> command line ->
`.claude/settings.local.json` -> `.claude/settings.json` ->
`~/.claude/settings.json`.

Managed settings live outside the user's profile and outside the user's write
scope, so unlike everything above they are not self-service:

| OS | Path |
|---|---|
| Windows | `C:\Program Files\ClaudeCode\managed-settings.json` |
| Linux / WSL | `/etc/claude-code/managed-settings.json` |
| macOS | `/Library/Application Support/ClaudeCode/managed-settings.json` |

Keys this deployment relies on:

- `permissions.disableBypassPermissionsMode: "disable"` - blocks
  `--dangerously-skip-permissions`, which is the single flag that removes the
  approval step protecting everything else.
- `allowManagedPermissionRulesOnly: true`, a **top-level** key - permission
  rules from user/project/local files are ignored, so a dev cannot
  self-grant `allow`. Claude Code ignores this key inside `permissions`, and
  silently: AgentShield wrote it there until v1.3.1, so the lock was off on
  every machine. Claude Code 2.1.337 then applied a user-level deny, which the
  lock would have dropped.
  The trap in this key: it ignores the **whole** user-level permission block,
  `deny` included - and that covers the deny rules this very package installs
  at user scope. If the managed file lists fewer deny rules than the user
  file, turning enforcement **on** silently turns protection **down**.
  Counted here once: 18 managed rules against 33 user rules, missing every
  absolute-path variant (`//c/Users/**`, `//home/**`, `//Users/**`) of
  `.ssh`, `.aws/credentials`, `.gnupg` and `.kube/config`.
  The invariant: **the managed deny/ask lists must be a superset of the
  user-scope ones.** `validate-config.py` fails the build otherwise.
- `allowManagedHooksOnly: true` - hooks may only come from managed settings.
  Without this, an arbitrary hook in `~/.claude/settings.json` runs on every
  tool call. **It also disables a user-level `statusLine`, silently.** Under
  this flag the CLI accepts a status line only from managed settings, so a dev
  who configures one in their own `settings.json` sees nothing and gets no
  error. Same shape as the `deny` trap above: turning enforcement on removes a
  capability without saying so. That is why this deployment ships its status
  line from the managed file - it is the only source the CLI will honor here.
- **No `managed-mcp.json` is deployed, and the package deletes one it finds.**
  That file is not a list of servers, it is an exclusivity switch: while it
  exists the CLI loads nothing else and refuses `claude mcp add` with
  `enterprise MCP configuration is active and has exclusive control over MCP
  servers`. `allowManagedMcpServersOnly` does not control that - it only
  decides whether a user's own allowlist is ignored - so removing the flag
  while keeping the file changed nothing, which is how this was found.
  With no published AI policy yet, locking MCP is friction without a mandate,
  and developers add what they need. `managedMcpServers` in managed settings is not a
  substitute here: it accepts only `http`/`sse` entries, while the former scanner
  used stdio. `deniedMcpServers` still merges from every scope, so a
  specific server can be blocked without taking the whole surface. Revisit
  when a policy exists.

A handful of security-sensitive keys honor a *stricter* value from a lower
level; the ones above are not among them. Managed MCP server definitions belong
in `managed-mcp.json`, deployed alongside the settings file.

**This is real enforcement only where the developer is not a local
administrator.** With local admin rights the managed file itself is editable,
which is why it is re-applied on a schedule rather than installed once.
