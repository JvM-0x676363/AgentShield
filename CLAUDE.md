# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

AgentShield distributes security baselines (instructions, permission rules,
MCP config, managed enforcement, an audit-only pre-commit scanner) to coding
agents: Claude Code, Claude Desktop, Codex CLI, Antigravity, and VS Code, on
Windows, Linux, macOS, and WSL.

Claude Code loads `.claude/rules/` automatically, so that guidance is not
repeated here:
- `.claude/rules/agent-shield-repo.md`: the maintenance rules for this repo
  (PowerShell 5.1 limits, `set -euo pipefail` idioms, byte parity between the
  engines, `superseded_by`, the `remove` strategy, and how to write validator
  checks so they don't produce false negatives).
- `.claude/rules/agent-shield-runtime.md`: **generated** from `policy/`. Never
  edit it by hand.

Claude Code does not load `AGENTS.md` on its own. Its contributor rules,
shared with Codex, are imported here:

@AGENTS.md

## Commands

Run these from the repo root. The validators use only the Python standard library.

```bash
python tests/validate-config.py                     # cross-file checks; must report 0 FAIL
python tests/validate-config.py --sync-claude-rule  # regenerate .claude/rules/agent-shield-runtime.md from policy/
python tests/validate-config.py --check-tools       # also checks scanner binaries on PATH (not in CI)
python tests/parity-behavior.py [--quiet]           # runs both engines on synthetic manifests, compares bytes on disk
powershell -NoProfile -File tests/parity-json.ps1   # JSON serialization parity (PowerShell engine)
git diff --check
```

These are required after changing `policy/`, `targets/`, installers, engines,
or validators. If the environment needs a workspace-local temp directory, set
`AGENTSHIELD_TEST_TMPDIR`.

Narrower suites, one file each:

```bash
node --test tests/hooks/secret-write-guard.test.cjs        # likewise for the other tests/hooks/*.test.cjs
powershell -NoProfile -File tests/hooks/runtime-preflight-windows.test.ps1
python tests/rollback-created-file.py                      # Unix/WSL rollback receipts
powershell -NoProfile -File tests/rollback-windows.ps1     # Windows rollback; uses tmp/
powershell -NoProfile -File tests/detector-codex-requirements.ps1  # detector: Codex template fragment and profile marker
python tests/mcp-template-selection.py
python tests/uninstall.py [--direct]                       # install and uninstall in a temporary folder
python tests/package-layout.py dist --install              # built ZIPs: names, hashes, dry-run from the ZIP
python tests/scanner-staged-iac.py                         # staged Trivy scope; needs git + trivy
cd hooks/claude/native && go test ./...                    # native hook prototype
bash tests/simulate-all.sh                                 # Tier 2: drives real agent CLIs, needs model credentials
```

Use `validate-config.py` to validate the source tree.
`tests/verify-install.py --expect-managed` checks what was actually written on
an endpoint after a rollout.

Dry-run an install, or list the targets:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install.ps1 -ListTargets
powershell -ExecutionPolicy Bypass -File .\scripts\windows\deploy.ps1 -DryRun -SkipTools -SkipVSCode
```
```bash
python3 lib/apply_targets.py --root . --scope user --home <dir> --only claude-code --dry-run
```

Build the release (this is what CI does):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\build-package.ps1 -OutDir .\dist -Force -IncludeShell -IncludeFalconTemplates -IncludeGpo
```

CI (`.github/workflows/validate.yml`) runs on pull requests, weekly, and on
demand, not after a merge. Windows runs the validator (which includes behavioral
and JSON parity), a whitespace check, the package build, and the hook, detector,
and rollback tests. Ubuntu, and macOS outside pull requests, run `bash -n`, the
validator, the rollback test, and dry-runs of `install.sh` and `deploy.sh`. Keep one command in each
`pwsh` step: only the last exit code counts. `main` requires linear history.

## Architecture

**Data, not code, defines what gets installed.** Each `targets/*.json`
manifest declares one target: its scope (`user`, applied per profile, or
`machine`, which needs admin), `selectors` for `--only`, the per-OS `dest`,
a `strategy` (`overwrite`, `merge-permission-lists`, `merge-mcp`,
`merge-missing-keys`, `md-block`, `remove`), and a payload (`payload`,
`payload_lines`, `payload_file[_by_os]`, `payload_by_os`, or `compose` from
`policy/` files). `targets/README.md` documents the schema. Installers contain
no per-tool logic. They iterate over the manifests.

**There are two engines, and their output must match byte for byte.**
`lib/apply_targets.py` (Unix) and `lib/ApplyTargets.ps1` (Windows) implement
the same strategies. A change to strategy behavior goes into both files and
must still pass `parity-behavior.py` and `parity-json.ps1`.

**Entry points** wrap the engines:
- `scripts/{windows,unix}/install.*`: interactive, single user. It applies the
  machine scope first, then the user scope, so that `superseded_by` can see
  the managed files.
- `deploy.*`: fleet use (Intune, RTR, SCCM). It needs `-Force`, enumerates
  profiles, and ends with a stable `AGENTSHIELD:` result line.
- `Test-AgentShieldManaged.*`: detection.
- `uninstall.*` → `lib/uninstall.py`: removal, on every OS. It imports the Python
  engine to know what each manifest writes, and never edits merged settings.
- `agent-shield-scan.*` → `scripts/scan/agent_shield_scan.py`: the shared
  scanner (Gitleaks and Trivy; Semgrep is not part of the baseline and exists
  only as the opt-in `code-quality` MCP template). `hooks/pre-commit`
  calls it.
- `scripts/rollback/` and `lib/*receipt*`: rollback receipts. This is
  experimental and source-checkout only.

**`policy/` holds the intent:**
- `core-runtime.md`: the always-loaded baseline, capped at 4,000 characters by
  the validator. Keep it vendor-neutral.
- `core-guidelines.md` and `security-review-playbook.md`: on-demand reference.
- `vendor-<tool>.md`: product-specific facts. `vendor-<tool>-pointer.md` is a
  short pointer composed into the deployed context files.
- `policy.json` / `tools.json`: coverage and scanner metadata.
- `codex-*.toml`: Codex `requirements.toml` and managed defaults.

**`tests/validate-config.py` is the contract between all of these.** It
cross-checks manifests ↔ policy ↔ installers ↔ docs ↔ packaging: selector
groups, the permission superset invariant between managed and user scope,
coverage of the generated runtime rule, the documentation inventory, and
numeric claims in the docs. Shared constants live in `tests/checks/constants.py`.
When you add a strategy, selector group, entry point, or doc claim, the
validator usually needs a matching update.

Everything else is outside the endpoint payload:
- `integrations/`: Falcon RTR workflows, VS Code GPO, Bitbucket, a
  `claude-mods` plugin. These are operator assets and go in the separate
  `agent-shield-integrations.zip`. Never stage them on endpoints.
- `hooks/claude/`: undeployed prototypes (Node write guard, Go native guard).
- `benchmarks/`: synthetic security fixtures and a scorecard harness.
- `tmp/`, `dist/`, `.worktrees/`: gitignored scratch, build output, and worktrees.

Docs index: `docs/README.md`. Script arguments: `docs/SCRIPT-REFERENCE.md`.
Platform limits: `docs/PLATFORMS.md`.
