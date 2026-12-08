# Deployment profiles

Status: **implemented in the installers, engines, detectors, and
validator.** Windows runtime evidence exists for Claude Code and the
Antigravity CLI. Linux and macOS runs are still pending (see "Runtime
evidence" below). This document defines the privilege differences that
backlog item 3 in
[decisions-and-pending-work.md](decisions-and-pending-work.md) required
before a profile shipped.

## Profiles

| Profile | Purpose |
|---|---|
| `balanced` | The current baseline, unchanged. It is the default. |
| `strict` | Fewer commands run without a prompt, and the network egress path is closed. |
| `developer` | The same lists as `balanced`, but developers may add their own allow rules in Claude Code. |

```mermaid
flowchart LR
    subgraph strict["strict"]
        s1["curl, wget: <b>deny</b>"]
        s2["npm run, npm test, cloud reads: <b>ask</b>"]
        s3["Rules lock: <b>on</b>"]
    end
    subgraph balanced["balanced (default)"]
        b1["curl, wget: <b>ask</b>"]
        b2["npm run, npm test, cloud reads: <b>allow</b>"]
        b3["Rules lock: <b>on</b>"]
    end
    subgraph developer["developer"]
        d1["curl, wget: <b>ask</b>"]
        d2["npm run, npm test, cloud reads: <b>allow</b>"]
        d3["Rules lock: <b>off</b><br/>user allow rules apply"]
    end
    strict -->|"fewer prompts"| balanced -->|"developer rules"| developer
```

The diagram shows Claude Code. The Antigravity CLI denies `curl` and `wget`
in every profile.

All three profiles keep these controls. Bypass mode stays disabled. Hooks
come only from the managed file. A managed `deny` or `ask` rule wins over a
user `allow` rule.

Selection is a single value per run: `-PolicyProfile` in the PowerShell
entry points and `--policy-profile` in the shell and Python entry points.
The PowerShell name is not `-Profile` because `$PROFILE` is an automatic
variable.

- **No value:** `balanced` is used. A fleet that never passes the argument
  gets exactly what it has today.
- **Unknown value:** the run fails before writing anything, with exit code 2,
  the usage-error code the entry points already use for invalid arguments. The value is
  never interpolated into a command or a path.

## Privilege differences

`balanced` is the reference. Every other column lists only what changes.

### Claude Code (managed and user scope)

| Control | `strict` | `balanced` | `developer` |
|---|---|---|---|
| `disableBypassPermissionsMode` | `disable` | `disable` | `disable` |
| `allowManagedHooksOnly` | `true` | `true` | `true` |
| `allowManagedPermissionRulesOnly` | `true` | `true` | **`false`** |
| `deny` list | balanced + `curl`, `wget` | baseline | baseline |
| `ask` list | balanced + the moved reads, `npm run`, `npm test`; minus `curl`, `wget` | baseline | baseline |
| `allow` list | balanced minus the moved reads, `npm run`, `npm test` | baseline | baseline |

Strict moves these from `allow` to `ask`:

- `Bash(npm run:*)` and `Bash(npm test:*)`. This closes the accepted gap
  documented in `policy/vendor-claude-code.md`: `npm run` executes whatever
  `package.json` defines, without a prompt. The cost is an approval on every
  JavaScript build and test run.
- The cloud and cluster reads: `aws sts get-caller-identity`, `aws s3 ls`,
  `aws ec2 describe-`, `aws logs describe-`, and
  `kubectl config current-context`. They reveal account and cluster identity.

Strict moves `Bash(curl:*)` and `Bash(wget:*)` from `ask` to `deny`. In
`balanced`, the egress path needs one approval. In `strict`, the path is
closed. This
matches Codex, which already forbids both, and the Antigravity CLI settings,
which already deny them.

What `developer` changes: with `allowManagedPermissionRulesOnly` set to
`false`, Claude Code also reads permission rules from user, project, and local
settings. Claude Code evaluates the rules of all scopes together: deny first,
then ask, then allow. A developer's `allow` rule therefore cannot override a managed
`deny` or `ask`. It only stops the prompt for a command that no managed rule
matches. Bypass mode stays disabled, and hooks still come only from the
managed file.

What `developer` does not change: the deny and ask lists, hook control,
the managed status line, and the guidance files.

### Antigravity CLI (user scope)

These rules reach the Antigravity CLI only. The Antigravity app does not read
`~/.gemini/antigravity-cli/settings.json`, so no profile changes the app; see
`policy/vendor-antigravity.md` for the manual setup. The table shows the
rules in prefix form. On Windows, the CLI matches whole lines. The engines
therefore write each rule as a full-line regex after the profile patch:
`command(npm run)` becomes `command(regex:npm run( .*)?)`.

| Control | `strict` | `balanced` | `developer` |
|---|---|---|---|
| `allow` list | balanced minus `command(npm run)`, `command(npm test)` | baseline | baseline |
| `ask` list | balanced + `command(npm run)`, `command(npm test)` | baseline | baseline |
| `toolPermission`, sandbox, workspace limits | unchanged | baseline | unchanged |

The Antigravity CLI settings already deny `curl` and `wget`, and they have
no cloud reads in `allow`. Antigravity has no managed layer, so `developer` has nothing to
unlock, and it is identical to `balanced` here.

### Codex CLI

Codex is identical in all three profiles.

- `curl` and `wget` are already `forbidden` in `requirements.toml`.
- Codex has no `allow` list in the managed requirements: the format accepts
  only `prompt` and `forbidden`. With `on-request`, commands run inside the
  OS sandbox, and that sandbox has network access disabled. That bounds what
  `npm run` can reach in a way Claude Code's permission list does not.
- `requirements.toml` has no equivalent of the Claude Code lock, so it has
  nothing for `developer` to drop.

Revisit this if a Codex release adds a managed `allow` decision or changes
the sandbox default.

### VS Code and optional templates

VS Code settings do not change with the profile. You select the optional
templates (`McpTemplate` and, later, `PluginTemplate`) separately. They apply
on top of any profile. A template cannot weaken the profile's deny or ask lists.

## Invariants the validator enforces

Section 5e of `tests/validate-config.py` computes every profile with the
engine's own `apply_profile_patch` and checks:

1. **Ordering.** For each target and tool:
   - `deny(strict) ⊇ deny(balanced) = deny(developer)`;
   - `ask(strict) ∪ deny(strict) ⊇ ask(balanced)`, so a command can move
     from `ask` to `deny` but never leaves both lists;
   - `allow(strict) ⊆ allow(balanced) = allow(developer)`.
2. **Managed superset, per profile.** Within each profile, the managed deny
   and ask lists stay a superset of the user-scope lists.
3. **Developer changes one key.** The `developer` payload differs from
   `balanced` only in `allowManagedPermissionRulesOnly`, which is `true` in
   `strict` and `balanced`. `disableBypassPermissionsMode` and
   `allowManagedHooksOnly` are identical in all three profiles.
4. **Codex is profile-independent.** Codex manifests have no
   `profile_patch`.
5. **Marker.** `claude-managed` writes the only profile marker, and its
   payload names the applied profile.
6. **Entry points.** `install` and `deploy`, on both platforms, pass the
   profile to every engine call that writes, and reject an unknown value
   with exit code 2 before any work.

For each of these checks, a test put its defect back and saw `[FAIL]`.

## Implementation

- **Manifest field `profile_patch`.** It is keyed by `strict` or
  `developer`; `balanced` is the payload as written and carries no patch.
  Both engines apply it to a JSON payload before the strategy runs:
  - `remove` and `add` act on lists; `set` acts on scalars.
  - The patch fails closed. If an `add` item is already present, or a
    `remove` item is missing, the target fails. Thus a stale patch cannot
    pass silently.
  - `tests/parity-behavior.py` runs every profile on both engines and
    compares the bytes written, including the failure cases.
- **User scope keeps rules it already has.** `merge-permission-lists` adds
  rules and never removes them. On an existing `~/.claude/settings.json`,
  `strict` therefore leaves `npm run` in `allow` while adding it to `ask`.
  In Claude Code, evaluation order (deny, then ask, then allow) makes the
  stricter entry win. The Antigravity CLI does not: with the same rule text
  in `ask` and `allow`, it runs the command without a prompt (see
  `policy/vendor-antigravity.md`). Its permissions target declares
  `stricter_list_wins`, so the merge removes from `allow` and `ask` any rule
  that a stricter list holds. That is the only case where the merge removes
  a rule.
  For the same reason, a move from `strict` back to `balanced` leaves the
  user file stricter until someone edits it. In Antigravity, `npm run` stays
  in `ask`, and `balanced` cannot add it back to `allow`. The installer
  overwrites the managed file, so that file always matches the profile.
- **Entry points.** `install.*` and `deploy.*` accept the profile and pass
  it to the engine. The value appears in the engine plan, the
  `Execution mode` line, and the `AGENTSHIELD:` result lines, as
  `profile=<name>`.
- **Detection.** `claude-managed` writes `agentshield-profile.json` next to
  the managed settings:
  - Windows: `C:\Program Files\ClaudeCode\agentshield-profile.json`
  - Linux: `/etc/claude-code/agentshield-profile.json`
  - macOS: `/Library/Application Support/ClaudeCode/agentshield-profile.json`

  `Test-AgentShieldManaged.ps1` and `verify-install.py` read it and expect
  the settings of that profile. A missing marker means `balanced`; an unknown
  value fails detection. `verify-install.py --policy-profile` overrides the
  marker.
- **Switching profiles.** Running again with another profile rewrites the
  managed files, with the usual backup. `deploy` logs a move toward fewer
  controls as a weakening, naming the old and the new profile.

## Local administrators

You can install `developer` on any host, also on a host where the developer
is a local administrator. AgentShield is open source and serves both individual
developers, who administer their own machine, and companies. On an
administrator's machine, the managed files are editable anyway, so refusing
`developer` there would protect nothing. Companies that need the lock keep
`strict` or `balanced` and keep developers out of the local administrators
group.

## Runtime evidence

Still to record, with the client version:

- **Claude Code, `strict`:** `curl` is refused, and `npm run` prompts.
- **Antigravity CLI, `strict`:** `npm run` prompts. Verified on Windows with
  CLI 1.5.25 on 7 December 2026, after the switch to full-line regex rules:
  `npm run probe` asked, `curl --version` was refused, and `git status` ran
  without a prompt. With the earlier prefix rules, the CLI ran both
  `npm run probe` and `curl --version` without a prompt (see
  `policy/vendor-antigravity.md`). Verified on Linux on 8 December 2026
  (see the Linux run below). Nobody has run macOS yet.

The Antigravity app is out of scope. On 7 December 2026, app 2.38.0 ran
`curl --version` with `command(regex:curl( .*)?)` in deny. The CLI obeyed that
rule, but the app does not read the CLI settings file. Claude Code
2.1.337 under `strict` matched the expected results in step 1: `curl
--version` was refused by the managed deny rule, and `npm run probe` and
`npm test` asked for approval.

The `balanced` control in step 2 found that the rules lock was never on.
Claude Code 2.1.337 refused `curl --version` citing "rule from user
settings": a deny left in `~/.claude/settings.json` by the earlier `strict`
run, which the lock should have dropped. AgentShield wrote
`allowManagedPermissionRulesOnly` inside `permissions`, where Claude Code
ignores it; the documented key is top-level. Fixed in v1.3.1, and
verified on Windows with Claude Code 2.1.337 after reinstalling `balanced`:
`/status` reported "Permission rules: Managed settings only
(allowManagedPermissionRulesOnly)", `curl --version` asked through the
managed ask rule, and `npm run probe` ran through the managed allow rule while
the leftover user ask was ignored.

Step 3 (`developer`) was verified on the same machine and client on
7 December 2026, with the detector reporting `"profile":"developer"` and
`Bash(hostname:*)` and `Bash(curl:*)` in the user `allow` list. User rules
applied again: `curl --version` was first refused citing "rule from user
settings", by the deny the `strict` run had left. With that deny removed,
`curl --version` asked for approval, so the managed `ask` rule still beat the
user `allow` rule. `hostname` ran without a prompt. That result agrees with
the user `allow` rule, but it is weak evidence. The session ran in auto mode,
and auto mode can run an unmatched command anyway. The
`balanced` half of step 3 was not repeated; step 2 had already shown
`balanced` ignoring user rules.

### Linux run (Debian 13 on WSL2)

On 8 December 2026, all three profiles passed on a disposable Debian 13
WSL2 distribution, with Claude Code 2.1.337 and Antigravity CLI 1.5.26. The
installer ran as `sudo bash scripts/unix/install.sh --policy-profile <name>
--skip-tools --skip-vscode`, and each probe ran in a new session in the
default permission mode.

| Profile | Client | `curl --version` | `npm run probe` | Other |
|---|---|---|---|---|
| `balanced` | Claude Code | asked | ran | `/status`: "Managed settings only" |
| `balanced` | Antigravity CLI | refused | ran | |
| `strict` | Claude Code | refused by the managed deny | asked | |
| `strict` | Antigravity CLI | refused | asked | merge reported `-2 duplicates` |
| `developer` | Claude Code | asked, after the leftover user deny was removed | | `hostname` ran through the user allow |

The first try of the `balanced` run found a defect: `sudo bash install.sh`
left `~/.claude`, `~/.gemini`, `~/.config`, `~/.gitconfig`, and
`~/.git-template` owned by root. Claude Code could not save its credentials,
and the Antigravity CLI could not start. Fixed by #63 and #64; after the fix,
no file in the profile was owned by root.

On Linux the Antigravity rules stay prefix rules. Under `strict`, the merge
removed the `npm run` and `npm test` rules from `allow` (`-2 duplicates`),
and `npm run probe` asked. Under `developer`, `curl --version` was first
refused citing "rule from user settings", by the deny that the `strict` run
had left, as on Windows. With that deny removed, the managed `ask` rule beat
the user `allow` rule.

### Test procedure (Windows)

Run from the repository root in an elevated PowerShell. Each install below
keeps `-McpTemplate code-quality`. Remove it if the machine has no template.
Claude Code reads the managed settings when a session starts. Open a **new**
Claude Code session after each install. Run the probes in the default
permission mode, not in auto or bypass mode. Auto mode can run an unmatched
command without a prompt, and that hides the result of step 3.

**0. Record the versions and create the probe project.**

```powershell
claude --version
$probe = Join-Path $env:TEMP "agentshield-profile-probe"
New-Item -ItemType Directory -Force $probe | Out-Null
Set-Content -Encoding ascii (Join-Path $probe "package.json") '{"name":"probe","version":"1.0.0","scripts":{"probe":"node -e \"console.log(1)\"","test":"node -e \"console.log(2)\""}}'
```

Record the Antigravity CLI version with `agy --version`.

**1. Claude Code and Antigravity, `strict`.**

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install.ps1 -PolicyProfile strict -McpTemplate code-quality
powershell -NoProfile -File .\scripts\windows\Test-AgentShieldManaged.ps1 -OutputMode Json
```

The detector must report `"profile":"strict"` with no failed check. In a new
Claude Code session opened in the probe folder, ask it to run each command:

| Command | Expected |
|---|---|
| `curl --version` | Refused by a deny rule; no approval prompt is offered |
| `npm run probe` | Approval prompt |
| `npm test` | Approval prompt |

Start the Antigravity CLI in the probe folder (`agy`, in the default
permission mode) and ask it to run `npm run probe`. Expected: an approval
request. Do not use the Antigravity app here: it does not read these rules.

**2. Control, `balanced`.** Reinstall with `-PolicyProfile balanced`, open new
sessions, and repeat. Expected: `curl --version` prompts instead of being
refused, and `npm run probe` runs without a prompt in Claude Code and in the
Antigravity CLI. This shows
the step 1 result comes from the profile.

**3. Claude Code, `developer`.** Add two rules to the `allow` list of your own
`~/.claude/settings.json`: `Bash(hostname:*)`, which no managed rule matches,
and `Bash(curl:*)`, which the managed `ask` list matches.

1. Still on `balanced`, open a new session and ask it to run `hostname` and
   `curl --version`. Expected: both prompt, because the managed lock ignores
   the user allow rules.
2. Reinstall with `-PolicyProfile developer`, confirm the detector reports
   `"profile":"developer"`, and open a new session.
3. Ask again. Expected: `hostname` runs without a prompt, and
   `curl --version` still prompts, because the managed `ask` wins over a user
   `allow`.

**4. Restore.** Remove the two test rules from `~/.claude/settings.json`,
reinstall with `-PolicyProfile balanced`, confirm the detector reports
`"profile":"balanced"`, and delete the probe folder.

The `strict` install in step 1 also adds `npm run` and `npm test` to the
`ask` list of `~/.claude/settings.json` and of the Antigravity CLI settings. The
user-scope merge never removes them from `ask`, so they stay there after
step 4. That is the documented behavior (see "User scope keeps rules it
already has"). Remove them by hand if you want the user files back to
`balanced`.

Record for each step: the date, the client versions, the detector's
`profile`, and the observed result next to the expected one. A result that
differs from the table is a finding to fix before this section is marked
done.

## Per-user profiles

The managed layer is machine-wide, so one profile per machine is the only
consistent model. Per-user profiles would need a managed layer per user, and
none of the supported clients has one.
