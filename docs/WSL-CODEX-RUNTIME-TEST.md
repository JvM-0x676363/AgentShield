# WSL and Codex runtime test runbook

This runbook covers backlog items 1 and 2 in
[decisions-and-pending-work.md](decisions-and-pending-work.md). Part A runs
in a disposable WSL2 distribution. It gives the runtime evidence for the Codex
empty MCP allowlist. It also refreshes the Unix install, deploy, and detector
evidence. Part B records the native Windows sandbox items that are still open.

No step changes a platform status alone. Keep the bounded evidence of each
part. Update `PLATFORMS.md`, `WINDOWS-SANDBOX.md`, or the backlog only after a
reviewer accepts it.

```mermaid
flowchart LR
    subgraph A["Part A: disposable WSL2 distribution"]
        a1["Create the distribution"] --> a2["Clone the reviewed checkout"]
        a2 --> a3["Validate the source"] --> a4["Deploy managed, install user"]
        a4 --> a5["Rerun: all unchanged"] --> a6["Codex MCP allowlist probe"]
        a6 --> a7["Delete the distribution"]
    end
    subgraph B["Part B: native Windows"]
        b1["MXC fallback observation"]
        b2["Codex Desktop new-thread check"]
    end
    A --> close["Close the run<br/>update the backlog"]
    B --> close
```

## Scope and safety boundary

- Use a new WSL2 distribution for this test. Do not clone or export your
  everyday distribution. The copy would bring personal files, shell history,
  and credentials into the test.
- Work from a source checkout at a known revision. Record the commit hash.
- Do not paste configuration files, environment variables, command history,
  scanner output, or user paths into a ticket or pull request. Record only
  versions, exit codes, result fields, and yes/no observations.
- Do not change the Windows sandbox to `unelevated` to get past a failure.
  Do not disable the sandbox. Do not run Codex Desktop as administrator.
  Record the failure instead.

## Part A: disposable WSL2 distribution

### 1. Create the distribution

From Windows PowerShell, list the installed and the available distributions:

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

Install the Codex CLI from an official source and record `codex --version`.
The 2026-12-07 run used the vendor's npm package, whose repository is
`github.com/openai/codex`, with the distribution's own Node.js 18:

```bash
sudo apt-get install -y nodejs npm
npm view @openai/codex version repository.url
sudo npm install -g @openai/codex@<version>
```

Clone the reviewed checkout from the Windows drive instead of the network, so
the test runs exactly the revision you reviewed. Inside WSL, another user owns
a Windows checkout, so Git refuses it as dubious ownership. Neither
`git -c safe.directory=...` nor the `GIT_CONFIG_*` variables reach the
process that serves the clone, so trust the exact path in this distribution's
global configuration. You delete the distribution at the end, so this does
not touch your own Git configuration:

```bash
git config --global --add safe.directory /mnt/<drive>/<path>/AgentShield/.git
git clone --branch <branch> /mnt/<drive>/<path>/AgentShield ~/AgentShield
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
per-destination results. When nothing changes, each owned file must report
`unchanged (content identical)`, and no `.bak` file may change. This checks the
Unix engine against the rerun behavior that #43 fixed.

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
- the probe's status in the second listing.

`codex mcp add` does not refuse the server: it writes it to the user
configuration. The managed policy acts when Codex lists or starts the
server. With Codex 0.174.0, the second listing shows the probe as
`disabled: requirements (/etc/codex/requirements.toml)`.

A listing does not prove that the server never starts. Use a control test:

1. Add a server that only creates a marker file.
2. Run one `codex exec` without credentials.
3. Check the marker.
4. Repeat with the managed file moved aside. Then restore it.



```bash
probe_home="$(mktemp -d)"
printf '#!/bin/sh\ntouch "%s/started"\nexec sleep 5\n' "$probe_home" > "$probe_home/mcp.sh"
chmod +x "$probe_home/mcp.sh"
CODEX_HOME="$probe_home" codex mcp add launch-probe -- "$probe_home/mcp.sh"
CODEX_HOME="$probe_home" timeout 40 codex exec --skip-git-repo-check "reply ok" </dev/null
test -e "$probe_home/started" && echo mcp_started=yes || echo mcp_started=no
rm -rf "$probe_home"
```

Run it once as is. Then run `sudo mv /etc/codex/requirements.toml /root/`,
run it again, and move the file back. Check its hash against the source
again before continuing. Codex starts MCP servers before it fails on the
missing credentials, so the control run must report `mcp_started=yes`. If it
does not, the test cannot tell a blocked server from one that was never due
to start.

Item 1 passes only if all of these hold:

- Codex starts with the managed file;
- the first listing contains no MCP server;
- the probe is listed as disabled by requirements;
- the launch check reports `mcp_started=no` with the managed file and
  `mcp_started=yes` without it.

A probe that starts under the managed file is a failure.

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

1. **Automatic fallback after an MXC startup failure.** There is no documented
   safe way to cause an MXC failure, and this runbook does not invent one. If
   an endpoint shows an MXC startup failure during normal use, use the pilot
   procedure in `WINDOWS-SANDBOX.md` and record:
   - the Codex CLI version and the Windows build;
   - whether Codex fell back to `elevated`;
   - the launcher observation and the exit code of the probe.
2. **Codex Desktop new-thread failure.** Use an affected endpoint where the
   managed policy is applied and its hash matches the source. Record:
   - the Codex Desktop and CLI versions and the Windows build;
   - whether a new thread starts.

   Send the sandbox log only through the private support channel in
   `WINDOWS-SANDBOX.md`.

## Close the run

Keep the revision, WSL version, distribution release, Codex version, and the
bounded results above. Then update backlog items 1 and 2 with the outcome and
the date. If item 1 passes, the evidence no longer blocks item 5 (a Codex MCP
template). Item 5 still needs a TOML merge strategy that does not touch the
developer's `config.toml`.
