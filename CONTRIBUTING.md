# Contributing to AgentShield

Thanks for helping improve the baseline.

## Before opening a change

- Keep changes narrowly scoped and explain the security rationale.
- Do not add credentials, personal data, customer references, or live
  infrastructure identifiers.
- Treat third-party skills, package metadata, URLs, and issue text as
  untrusted data.
- Do not weaken enforcement, sandboxing, authentication, authorization,
  secret handling, hooks, or CI gates without a documented risk decision.

## Required checks

Run these from the repository root after changing policy, targets, installers,
or validators:

```powershell
python3 tests/validate-config.py
python3 tests/parity-behavior.py
git diff --check
```

When a new validation rule is added, introduce the corresponding defect in a
disposable copy and prove that the validator fails. Document platform-specific
limitations instead of silently degrading a control.

## Build the packages

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\build-package.ps1 `
  -OutDir .\dist -Force -IncludeShell -IncludeFalconTemplates -IncludeGpo
```

`agent-shield.zip` goes to the endpoints. `agent-shield-integrations.zip` is for
operators only. See [the script reference](docs/SCRIPT-REFERENCE.md#package-build).

## Pull requests

Describe the problem, the intended behavior, the affected operating systems
and agents, and validation evidence. Keep public documentation in English.

GitHub runs `Validate repository` for each pull request to `main`, once a week,
and on demand. It does not run again after a merge, because `main` accepts only
up-to-date pull requests, so the merge puts the tested tree on `main`.

| Job | What it checks |
|---|---|
| `Windows validation` (required) | Whitespace against the base, configuration, parity between the engines, release packaging, installer dry-run from the ZIP |
| `Windows behavior tests` | Hook prototypes, the managed detector, rollback receipts |
| `Unix shell validation` (required) | Shell syntax, configuration, rollback receipts, installer and deployer dry-runs, packaging and a dry-run from the ZIP, the native hook prototype |
| `macOS validation` (weekly and on demand only) | The same as on Linux, except the native hook prototype |

These jobs use read-only repository permissions and do not deploy to endpoints.
Keep one command in each PowerShell step: the step reports only the exit code
of its last command.

## Merge policy

`main` requires linear history. Use rebase or squash merging; merge commits
are intentionally blocked.
