# Deployment profiles: design

Status: **design only**. None of this is implemented yet. It defines the
privilege differences that backlog item 3 in
[decisions-and-pending-work.md](decisions-and-pending-work.md) requires
before any profile ships.

## Profiles

| Profile | Purpose |
|---|---|
| `balanced` | The current baseline, unchanged. It is the default. |
| `strict` | Fewer commands run without a prompt, and the network egress path is closed. |
| `developer` | The same lists as `balanced`, but developers may add their own allow rules in Claude Code. |

Selection is a single value per run: `-Profile` in the PowerShell entry
points and `--profile` in the shell and Python entry points.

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
`balanced` the egress path takes one approval; in `strict` it is closed. This
matches Codex, which already forbids both, and Antigravity, which already
denies them.

What `developer` changes: with `allowManagedPermissionRulesOnly` set to
`false`, Claude Code also reads permission rules from user, project, and local
settings. Rules from every scope are evaluated together, deny first, then ask,
then allow. A developer's `allow` rule therefore cannot override a managed
`deny` or `ask`. It only stops the prompt for a command that no managed rule
matches. Bypass mode stays disabled, and hooks still come only from the
managed file.

What `developer` does not change: the deny and ask lists, hook control,
the managed status line, and the guidance files.

### Antigravity (user scope)

| Control | `strict` | `balanced` | `developer` |
|---|---|---|---|
| `allow` list | balanced minus `command(npm run)`, `command(npm test)` | baseline | baseline |
| `ask` list | balanced + `command(npm run)`, `command(npm test)` | baseline | baseline |
| `toolPermission`, sandbox, workspace limits | unchanged | baseline | unchanged |

Antigravity already denies `curl` and `wget`, and it has no cloud reads in
`allow`. Antigravity has no managed layer, so `developer` has nothing to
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

VS Code settings do not vary by profile. Optional templates (`McpTemplate`
and, later, `PluginTemplate`) are chosen separately and apply on top of any
profile. A template cannot weaken the profile's deny or ask lists.

## Invariants the validator will enforce

1. **Ordering.** For each target and tool:
   - `deny(strict) ⊇ deny(balanced) = deny(developer)`;
   - `ask(strict) ∪ deny(strict) ⊇ ask(balanced)`, so a command can move
     from `ask` to `deny` but never leaves both lists;
   - `allow(strict) ⊆ allow(balanced) = allow(developer)`.
2. **Managed superset, per profile.** Within each profile, the managed deny
   and ask lists stay a superset of the user-scope lists. This is the existing
   invariant, now checked three times.
3. **Developer changes one key.** The `developer` managed settings differ
   from `balanced` only in `allowManagedPermissionRulesOnly`.
   `disableBypassPermissionsMode` and `allowManagedHooksOnly` are identical
   in all three profiles.
4. **Codex is profile-independent.** Codex payloads have no profile
   overrides.
5. **Each override is checked against a broken case.** Following
   `.claude/rules/agent-shield-repo.md`, each new check is shown to `[FAIL]`
   when its defect is reintroduced.

## Implementation outline

- **Manifest.** A new optional field `profile_patch`, read by both engines,
  is applied to a JSON payload before the strategy runs:

  ```json
  "profile_patch": {
    "strict": {
      "remove": { "permissions.allow": ["Bash(npm run:*)"] },
      "add":    { "permissions.ask":   ["Bash(npm run:*)"] }
    },
    "developer": {
      "set": { "permissions.allowManagedPermissionRulesOnly": false }
    }
  }
  ```

  - **Operations:** `remove` and `add` act on lists. `set` acts on scalars.
  - **Fail-closed checks:** the run fails if an `add` item is already
    present, or a `remove` item is missing, so a stale patch cannot pass
    silently.
  - **Unknown names:** a profile name not in the fixed set fails the
    validator.
- **Engines.** The patch logic goes in both `lib/apply_targets.py` and
  `lib/ApplyTargets.ps1`. `tests/parity-behavior.py` gets one scenario per
  profile and compares the bytes written.
- **Entry points.** `install.*` and `deploy.*` accept the profile and pass
  it to the engine. The value goes in the `AGENTSHIELD:` result line and in
  the plan printed by `-DryRun`/`--dry-run`. Backups and idempotent rewrites
  work exactly as they do today.
- **Detection.** The installer writes the applied profile to a marker file
  next to the managed settings:
  - Windows: `C:\Program Files\ClaudeCode\agentshield-profile`
  - Linux: `/etc/claude-code/agentshield-profile`
  - macOS: `/Library/Application Support/ClaudeCode/agentshield-profile`

  `Test-AgentShieldManaged.*` and `tests/verify-install.py --expect-managed`
  read the marker and compare the managed settings with that profile. A
  missing marker means `balanced`; an unknown value fails detection. A local
  administrator can edit the marker, just as they can edit the managed
  settings. Both are corrected by the scheduled reapply.
- **Switching profiles.** Running again with another profile rewrites the
  same files. The overwrite and merge strategies already keep the
  previous-content backup. Moving from `strict` to `balanced` relaxes
  controls, so the deploy log records it as a weakening, with the old and
  new profile names.

## Tests before shipping

- Validator: the invariants above, plus schema checks for `profile_patch`.
- Parity: each profile on each engine, with byte comparison.
- Dry runs: `install.ps1 -Profile strict -DryRun` and the Unix equivalent
  show the changed lists.
- **Runtime evidence, recorded with the client version:**
  - **Claude Code, `developer`:** a user `allow` rule stops the prompt for an
    unmatched command but not for a managed `ask` command.
  - **Claude Code, `strict`:** `curl` is refused, and `npm run` prompts.
  - **Antigravity, `strict`:** `npm run` prompts.

## Open questions

- **Developer on shared machines.** Should `developer` be refused on hosts
  where the developer is a local administrator? There, the lock is the only
  thing that stops self-granted rules, and dropping it removes the last
  difference between managed and self-service configuration.
- **Per-user profiles.** The managed layer is machine-wide, so one profile
  per machine is the only consistent model. Per-user profiles would need a
  managed layer per user, and none of the supported clients has one.
