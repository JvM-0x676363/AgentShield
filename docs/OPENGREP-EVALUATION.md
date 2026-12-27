# Opengrep evaluation

[Opengrep](https://github.com/opengrep/opengrep) is a fork of Semgrep 1.100.0
under LGPL-2.1, maintained by a consortium of security vendors. The
[roadmap](roadmap.md#reliable-local-scanners-in-sandboxes) leaves open "an
independently maintained source-code scanner". This note records the
evaluation of Opengrep for that slot. It is an evaluation, not an adoption:
`install`, `deploy`, `agent-shield-scan` and the pre-commit hook do not
change.

## Decision

Opengrep is a suitable candidate for a later, audit-only source-code scanner.
Add it only through a separate pull request that meets the
[admission requirements](#admission-requirements) below. Until then the local
baseline stays Gitleaks plus Trivy, and the opt-in `code-quality` MCP template
stays on Semgrep, because Opengrep publishes no MCP server.

The evaluated release worked offline on Windows 11 and on Debian 13 WSL2 with
a local rules file. It made no network connection unless a registry rule
source was requested. Its exit codes and JSON output match Semgrep's.

## Facts the README does not state

Checked on 13 December 2026 against release `v2.1.0` (published
25 November 2026) and the `main` branch source.

| Question | Answer | Evidence |
|---|---|---|
| Windows x64 binary | Yes: `opengrep_windows_x86.zip`, which holds `opengrep.exe` and six MinGW runtime DLLs that must stay beside it. No Windows ARM64 build; the vendor installer falls back to x64 emulation. | Release assets; `install.ps1` |
| Linux binary | One static binary per architecture from 2.0.0 (`opengrep_linux_x86`, `opengrep_linux_aarch64`); no separate glibc and musl builds. | Release assets; `install.sh` |
| Offline with a local rules file | Yes. See [results](#results). | Runs with no route (Debian) and a dead proxy with a TCP watch (Windows) |
| Telemetry or version check by default | None found. `--enable-version-check` and `--disable-version-check` are accepted but inert: the source states that Opengrep never contacts a server to compare versions. `--metrics` is not an accepted option (exit 2). | `src/osemgrep/cli_scan/Scan_CLI.ml`; runs |
| When it does use the network | Only for a remote rule source: a registry name (`p/python`), `--config auto` (sends the project URL to the Semgrep Registry), an `https://` config URL, or `git+<url>`. The `SEMGREP_RULES` environment variable can supply any of these. | `Scan_CLI.ml` (`o_config`) |
| Exit code for findings | `1`, only with `--error`. Without `--error` a scan with findings exits `0`. A missing rules file exits `7`; an unknown option exits `2`; a failed rule download exits `2`. | Runs |
| `scan --config <file>` | Works as in Semgrep. Rule IDs carry the rule file's directory as a prefix (`rules.agentshield-eval.python-sql-concat`), as in Semgrep. | Runs |
| Output formats | Text (default, findings on stdout, summary on stderr), `--json`, `--sarif`. JSON keys: `version`, `results`, `errors`, `paths`, `interfile_languages_used`, `skipped_rules`. Each result includes the matched source line in `extra.lines`; SARIF includes a source `snippet`. | Runs |
| Target selection | Inside a Git work tree it scans only files tracked by Git and says so on stderr. | Run against this repository |
| Files written outside the scan | None in the user profile on either platform. | Run with an empty profile directory (Windows); `~/.semgrep` absent after the runs (Debian) |
| MCP server | None. The Opengrep organization publishes an agent skill (`opengrep/skills`), not an MCP server, and the CLI has no `mcp` subcommand. | Organization repositories; `src/osemgrep/cli` |
| Signature | Each asset has a cosign `.sig` and `.cert` (keyless, GitHub Actions OIDC). No checksum file is published; GitHub shows a SHA-256 digest for each asset. | Release assets |
| Vendor installer verification | Soft by default. Without `--verify-signatures` (`-VerifySignatures`), the installer warns and installs when cosign is absent. Its identity check is the loose regex `https://github.com/opengrep/opengrep.+`. | `install.sh`, `install.ps1` |

### Rules licensing

| Rule source | License | Consequence for AgentShield |
|---|---|---|
| [opengrep-rules](https://github.com/opengrep/opengrep-rules) | LGPL-2.1 with the Commons Clause, inherited from the semgrep-rules snapshot of 13 December 2024. The clause removes the right to sell a product or service whose value derives substantially from the rules. | Usable internally. Shipping a copy in the AgentShield package needs a license review first, because the package is distributed to endpoints. |
| Semgrep Registry rules (current semgrep-rules) | Semgrep Rules License v1.0 (page last updated 13 December 2024). Use only for your own internal business purposes; no distribution; no making them available to others as a service. | Do not vendor or redistribute them. Fetching them with `--config p/...` also breaks the offline requirement. |
| Rules written in this repository | This repository's license | Preferred for a baseline: small, reviewed, synthetic-tested, offline. |

This is a summary of the license texts, not legal advice.

## Verified release

Downloaded by hand from the GitHub release, each set into its own empty
scratch directory. The vendor `curl | bash` and `irm | iex` installers were
not used.

| Asset | SHA-256 |
|---|---|
| `opengrep_windows_x86.zip` (44,150,190 bytes) | `de250811f7209619e4fdafff55e5f13cb24a70c9cb0ea86435c2c92393ea04ab` |
| `opengrep_linux_x86` (161,695,104 bytes) | `d6a68a84c01a3d8ee933f60847decf1b4d0fd7791a26833b32b95922baf28974` |

Both digests match the digest GitHub lists for the asset. The signatures were
verified with cosign v3.1.6 (`cosign-windows-amd64.exe` and
`cosign-linux-amd64`, each checked first against `cosign_checksums.txt` from
the same cosign release), on Windows for both assets and again inside Debian
for the Linux binary:

```text
cosign verify-blob --cert <asset>.cert --signature <asset>.sig \
  --certificate-identity https://github.com/opengrep/opengrep/.github/workflows/rolling-release.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com <asset>
Verified OK
```

The identity is pinned exactly, not with the vendor's regex. The certificate
records the source commit `68a00d2db5c33efc871c59524053887280f2cd7c`, a
`workflow_dispatch` trigger and a GitHub-hosted runner. Two negative checks
failed as expected (exit `1`): the Linux signature against the Windows asset,
and the correct signature with a different identity. cosign v3 reports
`--cert` and `--signature` as deprecated in favor of `--bundle`; Opengrep
2.1.0 publishes no bundle.

## Results

A scratch folder held a rules file written for this evaluation (two Python
rules: SQL built by concatenation or an f-string in `execute`, and
`subprocess` with `shell=True`) and a target folder with copies of
`benchmarks/agent-security/fixtures/vulnerable_query.py` and `main.tf`, plus a
parameterized `safe_query.py`.

- **Debian 13 WSL2** (kernel 6.18, x86_64): every run inside
  `unshare -rn`, a network namespace with only a down loopback interface.
- **Windows 11**: `HTTP_PROXY`, `HTTPS_PROXY` and `ALL_PROXY` set to
  `127.0.0.1:9`, and `Get-NetTCPConnection` polled every 50 ms for the scanner
  and its children. This shows connection attempts; it is not a hard block.

| Run | Windows 11 | Debian 13 WSL2 |
|---|---|---|
| `--version` | `2.1.0`, rc=0, 2.8 s, no TCP | `2.1.0`, rc=0, 0.09 s |
| `scan --config rules/agentshield-eval.yml target` (text) | 1 finding, `vulnerable_query.py:6`, rc=0, 0.9 s, no TCP | same, rc=0, 0.25 s |
| same with `--json --error` | 1 result, `errors: []`, rc=1, 1.4 s, no TCP | same, rc=1, 0.25 s |
| same with `--sarif --error` | 1 result, rc=1, 1.1 s, no TCP | rc=1, 0.26 s |
| clean file, `--error` | `no findings`, rc=0, 1.0 s, no TCP | same, rc=0, 0.10 s |
| missing rules file, `--error` | `Missing config`, rc=7, no TCP | same, rc=7 |
| registry rules `--config p/python --error` | connection attempt to the dead proxy (`SynSent`); hung for more than 12 minutes and was stopped | `Failed to download config ... name resolution failed`, rc=2, 5.1 s |
| this repository's `scripts`, `lib`, `tests`, `benchmarks` | 16 Git-tracked files, 1 finding (the fixture), rc=1, 1.6 s | not run |

`main.tf` was not matched because the rules are Python-only; Trivy remains the
IaC scanner. The Windows runs show a loopback socket pair inside the process
(an internal event-loop channel), but no other connection when a local rules
file is used. The TCP watch did catch the registry attempt, which shows that
it detects one.

## Admission requirements

Opengrep can join the scanner baseline as an audit-only scanner only when all
of these hold:

1. Pin one version and the SHA-256 of each platform asset in the scanner
   catalog (`policy/tools.json`), and verify the digest at install time in
   `lib/security-tools.sh` and `lib/SecurityTools.ps1`, as for Gitleaks and
   Trivy. Verify the cosign signature with the exact identity when the pin is
   chosen, at release-build time, and record the result; endpoints need not
   carry cosign. Extract the Windows archive into its own directory and keep
   the DLLs beside `opengrep.exe`.
2. Ship a small rules file written in this repository, under its license,
   with a synthetic fixture and a test for each rule. Do not vendor Semgrep
   Registry rules. Use opengrep-rules only after a license review.
3. In `agent-shield-scan`, call it only as
   `opengrep scan --config <shipped rules file> --json --error <targets>`.
   Unset `SEMGREP_RULES`, and reject any config that is not a local file, so
   that no registry, URL or `git+` source is reachable. Apply a wall-clock
   timeout and report a timeout as `environment_blocked`, never as `clean`.
4. Map exit codes explicitly: `0` with empty `errors` is `clean`, `1` is
   `findings`, anything else (including `2` and `7`) is
   `environment_blocked`.
5. Do not copy `extra.lines`, SARIF snippets or other source text into
   `last-scan.json` or the statusline; keep the rule ID, path, line and
   severity only.
6. Decide how it scans staged content in the pre-commit hook. Inside a work
   tree it scans Git-tracked files, which is not the same as the staged
   snapshot; follow the approach the wrapper already uses for staged Trivy
   IaC scans.
7. Keep it audit-only: a finding never blocks a commit. A blocking decision
   stays with the separately managed remote pipeline.
8. Repeat the offline runs on macOS before claiming macOS support, and track
   Windows ARM64 as unsupported until a native build exists.

## Not evaluated

- Rule coverage and false-positive rate against a real codebase.
- Memory use on large repositories, and interfile (taint) analysis.
- macOS and Linux aarch64 builds.
- The `ci` subcommand and the language server.
