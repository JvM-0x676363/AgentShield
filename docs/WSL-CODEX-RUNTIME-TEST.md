# WSL and Codex runtime test runbook

This runbook covers backlog items 1 and 2 in
[decisions-and-pending-work.md](decisions-and-pending-work.md). Part A, in a
disposable WSL2 distribution, gives the runtime evidence for the Codex empty
MCP allowlist and refreshes the Unix install, deploy and detector evidence.
Part B records the native Windows sandbox items that are still open.

None of the steps changes a platform status by itself. Keep the bounded
evidence listed in each part, and update `PLATFORMS.md`,
`WINDOWS-SANDBOX.md` or the backlog only after a reviewer accepts it.

## Scope and safety boundary

- Use a new WSL2 distribution created for this test. Do not clone or export
  your everyday distribution: the copy would carry personal files, shell
  history and credentials into the test.
- Work from a source checkout at a known revision. Record the commit hash.
- Do not paste configuration files, environment variables, command history,
  scanner output, or user paths into a ticket or pull request. The evidence
  requested below is limited to versions, exit codes, result fields, and
  yes/no observations.
- Do not weaken the Windows sandbox to `unelevated`, disable sandboxing, or
  run Codex Desktop as administrator to get past a failure. Record the failure
  instead.

## Part A: disposable WSL2 distribution

### 1. Create the distribution

From Windows PowerShell, list what is installed and what can be installed:

```powershell
wsl --list --verbose
wsl --list --online
```

Install a fresh distribution under a name that is clearly disposable. Check
`wsl --help` first: `--name` exists only in recent WSL releases. Without it,
install a distribution you do not already use.

```powershell
wsl --install --distribution Ubuntu-24.04 --name agentshield-probe
```

Create the requested non-root user when prompted. Record the WSL version
(`wsl --version`) and the distribution release (`cat /etc/os-release` inside
it, `VERSION_ID` only).

### 2. Prerequisites inside the distribution

```bash
test "$(id -u)" -ne 0
sudo apt-get update
sudo apt-get install -y git python3 bubblewrap
python3 -c 'import sys; raise SystemExit(sys.version_info[0] != 3)'
```

Install the Codex CLI with the method the vendor currently documents, and
record `codex --version`. Use only an official source.

Clone the reviewed checkout from the Windows drive instead of the network, so
the test runs exactly the revision you reviewed:

```bash
git clone /mnt/<drive>/<path>/AgentShield ~/AgentShield
cd ~/AgentShield
git rev-parse --short HEAD
```

Replace `/mnt/<drive>/<path>` with the location of your Windows checkout.

### 3. Source validation on Linux

```bash
bash -n scripts/unix/install.sh scripts/unix/deploy.sh \
  scripts/unix/agent-shield-scan.sh scripts/unix/Test-AgentShieldManaged.sh
python3 tests/validate-config.py
python3 tests/rollback-created-file.py
python3 tests/parity-behavior.py
```

Expected results:

- `validate-config.py` reports zero failures.
- `rollback-created-file.py` runs its cases here. On Windows it skips them, and
  CI does not run it, so this is its only Linux run. Record the count of
  passed, failed and skipped cases.
- `parity-behavior.py` prints `SKIP powershell-not-found` unless PowerShell is
  installed in the distribution. A skip is not a pass.

### 4. Apply the managed layer, then the user layer

```bash
sudo bash scripts/unix/deploy.sh --force --only managed \
  --skip-tools --skip-vscode --output-mode Json
bash scripts/unix/install.sh --skip-tools --skip-vscode --output-mode Json
```

For each command, record only the final result's `status`, `exit_code`,
`runner`, `scope`, `managed`, and `dry_run` fields.

Run the user install a second time with `--output-mode Console` and count the
per-destination results. With nothing to change, every owned file must report
`unchanged (content identical)` and no `.bak` may be replaced. This checks the
Unix engine against the rerun behavior that was fixed in #43.

### 5. Confirm the active Codex policy and the detectors

Compare the installed requirements file with its source by hash, without
printing either file:

```bash
sha256sum policy/codex-requirements-unix.toml /etc/codex/requirements.toml
bash scripts/unix/Test-AgentShieldManaged.sh --output-mode Json
python3 tests/verify-install.py --expect-managed --output-mode Quiet
```

The two hashes must match. Record the detector's `compliant` value and each
check's name and result, plus the verifier's final OK/WARN/FAIL counts.

### 6. Item 1: the empty MCP allowlist at runtime

Run the probe with a temporary `CODEX_HOME`, so your own Codex configuration is
neither read nor changed:

```bash
probe_home="$(mktemp -d)"
trap 'rm -rf "$probe_home"' EXIT
CODEX_HOME="$probe_home" codex mcp list;  echo "list1_rc=$?"
CODEX_HOME="$probe_home" codex mcp add rejected-probe -- /usr/bin/true;  echo "add_rc=$?"
CODEX_HOME="$probe_home" codex mcp list;  echo "list2_rc=$?"
```

Record:

- the Codex version and the three exit codes;
- whether Codex started with the managed file active;
- whether the first listing showed no MCP server;
- whether `rejected-probe` was refused when added, or was listed but never
  started.

Item 1 passes only if Codex starts with the managed file, the first listing
contains no MCP server, and the probe cannot run because of managed policy. A
probe that is listed and could start is a failure, even if nothing else went
wrong.

### 7. Tear down

Leave the distribution, then remove it from Windows PowerShell. This deletes
the disposable distribution and everything in it, so check the name first:

```powershell
wsl --list --verbose
wsl --unregister agentshield-probe
```

## Part B: native Windows sandbox items still open

WSL2 is already recorded as validated in
[WINDOWS-SANDBOX.md](WINDOWS-SANDBOX.md). The open items are on native Windows:

1. **Automatic fallback after an MXC startup failure.** No safe way to force an
   MXC failure is documented here, and this runbook does not invent one. If an
   endpoint shows an MXC startup failure during normal use, record the Codex
   CLI version, the Windows build, whether Codex fell back to `elevated`, and
   the probe's launcher observation and exit code, using the pilot procedure
   in `WINDOWS-SANDBOX.md`.
2. **Codex Desktop new-thread failure.** On an affected endpoint, with the
   managed policy applied and its hash matching the source, record the Codex
   Desktop and CLI versions, the Windows build, and whether a new thread
   starts. Send the sandbox log only through the private support channel
   described in `WINDOWS-SANDBOX.md`.

## Close the run

Keep the revision, WSL version, distribution release, Codex version, and the
bounded results above. Then update backlog items 1 and 2 with the outcome and
the date. If item 1 passes, item 5 (a Codex MCP template) is unblocked on the
evidence side; it still needs a TOML merge strategy that leaves the
developer's `config.toml` untouched.
