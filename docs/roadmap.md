# Maturity roadmap

This roadmap describes planned work. An item becomes an active control only
after the team implements it, tests it, and documents it as a control.

## Platform validation

| Work item | Next evidence |
|---|---|
| macOS smoke test | Run the [macOS procedure](MACOS-SMOKE-TEST.md) on an approved Mac and record the OS, tool versions and check outcomes. |
| Scanner coverage on macOS | Run the [scanner benchmark](../benchmarks/agent-security/README.md) on a Mac. Record findings on the synthetic fixture and distinguish unavailable tools from successful scans. Windows and Linux/WSL passed on 13 December 2026 (see below). |
| Windows Desktop thread startup | Verify whether a new thread starts on the previously affected endpoint. Track this separately from the [successful CLI MXC pilots](WINDOWS-SANDBOX.md). |
| Automatic MXC fallback (deferred) | On an approved test VM, establish whether a failed MXC startup leads to a successful run under the permitted elevated legacy backend. The earlier run with MXC disabled exercised a different starting condition. |

Each release build checks that both Falcon apply scripts embed the digest of
the deployment ZIP. Tenant workflow execution remains a
deployment-specific check. See the [Falcon mock and pilot procedure](../integrations/falcon-rtr/README.md).

## Approved offline dependencies

Provide a corporate wheelhouse or internal package repository with approved,
pinned artifacts and verified hashes. Publish provenance, license, and
accepted-advisory metadata for direct and transitive dependencies. Require
hash-locked installs through the approved source and define promotion,
revocation, and vulnerability-refresh processes.

Outcome: a dependency request still requires human approval, but installation
does not require broad access to public registries.

## Reliable local scanners in sandboxes

`agent-shield-scan` provides a local Gitleaks and Trivy baseline. It scans
Trivy IaC and dependency surfaces, reports
`clean`, `findings`, `not_applicable`, or `environment_blocked`, and is invoked
by the Git hook.

This repository validates the scanner wrapper and package; it does not run the
local scanner baseline as a blocking gate. A separately managed remote pipeline
must own any blocking decision, its rules, and its Trivy database lifecycle.
Remaining work: validate the wrapper on macOS, and add an independently
maintained source-code scanner through normal pull requests.

Opengrep, the LGPL-2.1 fork of Semgrep, was evaluated for that source-code
scanner on 13 December 2026. See
[OPENGREP-EVALUATION.md](OPENGREP-EVALUATION.md). Release 2.1.0 was downloaded
by hand, and its cosign signatures were verified against the exact release
workflow identity. On Windows 11 and Debian 13 WSL2 it ran offline with a
local rules file. It reported the SQL concatenation in `vulnerable_query.py`
and exited `1` with `--error`. It made no network connection unless a
registry rule source was requested. It is a candidate for a later audit-only
scanner with a pinned version, a verified digest and rules written in this
repository. It is not part of the baseline. The opt-in `code-quality` MCP
template stays on Semgrep, because Opengrep publishes no MCP server.

On 13 December 2026, the scanner benchmark passed on Windows 11 and on
Debian 13 WSL2, with no network access during the scans:

| Platform | Gitleaks | Trivy | Wrapper |
|---|---|---|---|
| Windows 11 | 8.30.1: 1 finding, `Secret: REDACTED`, rc=1 | 0.76.1: 1 HIGH in `main.tf:9`, rc=1 | `findings`, rc=1, Trivy `config=findings` |
| Debian 13 WSL2 | 8.30.1: 1 finding, `Secret: REDACTED`, rc=1 | 0.74.0: 1 HIGH in `main.tf:9`, rc=1 | `findings`, rc=1, Trivy `config=findings` |

On Debian, `install_security_tools_unix` downloaded the pinned versions and
verified their SHA-256 before the run. The Windows host had Trivy 0.76.1
from an earlier install, not the 0.74.0 pin. Both installers skip a scanner
that is already on `PATH`. They now compare its version with the pin and
report a difference as a `[WARN]` line and in the `deploy` result's
`scanner_version_mismatch`, but they leave the binary in place.

## Reproducible agent benchmarks

The secure-development journey now includes a versioned JSON report shape and
local scorecard. You can compare Codex, Claude Code, and Claude Desktop
results when you record the prompts, the fixture revision, the platform, the
sandbox, and the agent version. The scorecard does not infer evidence. A human
reviewer still scores each control from the sanitized conversation record.
Automated collection remains deferred until an external runner can enforce the
isolation and evidence requirements in
[BENCHMARK-RUNNER-CONTRACT.md](BENCHMARK-RUNNER-CONTRACT.md). Do not run an
agent CLI directly from a benchmark helper as a substitute for that boundary.

Remaining work: build a privacy-preserving aggregate report only after there
are enough repeated runs to define meaningful trend thresholds.

## Claude Mods

Claude Mods are optional executable extensions, not a control boundary. The
initial evaluation and admission criteria are in
[CLAUDE-MODS.md](CLAUDE-MODS.md). A read-only security-posture panel is
available as a local prototype using the existing sanitized scan-state
record. It was evaluated on 13 December
2026 in Debian on WSL. It cannot run where the managed layer sets
`allowManagedHooksOnly`, so it serves only hosts without that layer.
AgentShield does not deploy a Mod.

## Antigravity local commits

Keep `git commit` in Ask. Decided on 13 December 2026 after a Windows run
with CLI 1.5.30: chained lines such as `git status; git commit ...` matched no
rule and ran without a prompt, and only the terminal sandbox stopped the
commit, because it refuses writes to `.git`. An Allow rule for `git commit`
needs those writes, so a chained line would then change the repository
without approval. The deny and ask rules now also match chained commands
(see `policy/vendor-antigravity.md`). Before considering an opt-in Allow
rule again, test the candidate permission policy in a disposable Git
repository and isolated user profile on Windows, Linux, and macOS. Record the
CLI version, effective rules, actual tool decisions, and whether Git changed
the fixture. Ordinary commits must run without approval; `--no-verify`, `-n`,
`--amend`, and push must never run automatically. An agent response without a
tool event is not evidence of the permission decision.

## Cross-platform uninstall and rollback

Current state: experimental and partial. Installers run from a source checkout
can record receipts with `-ExperimentalReceiptDir` or
`--experimental-receipt-dir`, and `scripts/windows/rollback.ps1` and
`scripts/unix/rollback.sh` preview or apply them. The release ZIP carries the
receipt libraries the engines load, but not the rollback entry points.
[SCRIPT-REFERENCE.md](SCRIPT-REFERENCE.md) documents the receipt coverage, the
`manual_review` and `receipt_incomplete` markers, and the operator procedure.
[ROLLBACK-KNOWN-PAYLOADS.md](ROLLBACK-KNOWN-PAYLOADS.md) gives the rule to
restore a known earlier AgentShield payload. Pre-existing hook and
scanner files, noncanonical JSON, and most changes to existing files remain
manual-review items, so a successful batch is not a complete uninstall.

Uninstall is now a separate command: see
[SCRIPT-REFERENCE.md](SCRIPT-REFERENCE.md#uninstall). It uses no receipt. It compares
the files with the content of its own version, and leaves merged settings in place.
It covers one user, or the machine rules, in each run. The criteria below stay open
for rollback, for all user profiles in one run, and for merged settings.

Rollback becomes a supported operation only when it meets these criteria:

- Separate uninstall, which removes AgentShield-owned changes, from rollback,
  which restores a selected earlier deployment.
- Record ownership, prior state, and applied hashes for each change. Installs
  without that provenance go to manual review; do not guess at them.
- Keep state bounded to one run and to the destinations it selected. Never
  archive a whole profile. A byte-for-byte backup of prior content first needs
  a storage and retention design that an administrator manages. A stored copy
  never gives authority to overwrite later user edits.
- Restore only when the current state matches the recorded deployment;
  otherwise report a conflict. Preserve unrelated settings and user edits.
- Cover managed machine files, selected user profiles, guidance blocks, merged
  settings, Git hooks and configuration, scanner payloads, and operator
  integrations. Do not remove pre-existing tools, shared dependencies, or
  extensions, and do not delete whole agent configuration directories. Sandbox
  provisioning reversal is vendor-specific and tracked separately.
- Removing managed controls requires an explicit administrator action and is
  never an automatic workaround for a failing install.
- Support target selection, dry-run, non-interactive runs, `Json` and `Quiet`
  output, stable exit codes, and sanitized logs for MDM, Intune, and Falcon
  RTR. Repeated runs must be safe and partial failures reported. Validate
  bounded paths, reject symlink and reparse-point escapes, and protect the
  receipt directory with a restrictive ACL on Windows.
- Handle WSL per distribution.
- Before the release ships rollback entry points, test install and uninstall,
  and upgrade and rollback, on Windows, Linux, and macOS. Include multiple
  users, WSL, missing receipts, customized files, and interrupted deployments.
