# <img src="docs/assets/agentshield-logo.png" alt="AgentShield" width="440">

AgentShield installs one security baseline for your AI coding agents: Claude
Code (in the terminal and in Claude Desktop), OpenAI Codex CLI, and Google
Antigravity. It works on Windows, Linux, macOS, and WSL.

The agent can still do routine work. Rules refuse a forced push, and stop its
file tools from opening common secret files or editing your shell profile. The
agent asks you before it runs other risky commands.

![Five short scenes in a terminal. git status runs without a prompt. git push --force is denied. Creating ~/.zprofile is denied. rm -rf build needs approval, even in auto mode. The Git hook reports a synthetic secret in a commit and does not block it.](docs/assets/gates-demo.gif)

*Edited replay of real Claude Code sessions with the `balanced` profile and the
managed layer. Prompts are shortened and waits are cut. The transcript is
[gates-demo.json](docs/assets/gates-demo.json).*

[Install](#install) · [Check that it works](#check-that-it-works) ·
[Options](#options) · [Install on many machines](#install-on-many-machines) ·
[Limits](#limits) · [Documentation](#documentation)

## What it configures

| Tool | What AgentShield adds | Can the developer change it? |
|---|---|---|
| Claude Code: the CLI, and the Code tab of Claude Desktop | Instructions and permission rules | Not the managed rules, without administrator rights |
| Codex CLI | Instructions, sandbox profiles, and command rules | Not the managed rules, without administrator rights |
| Antigravity CLI | Instructions and permission rules | Yes. The product has no managed layer |
| VS Code | Settings and security extensions | Yes, unless you also use the [GPO baseline](integrations/vscode-gpo/README.md) |
| Git | A pre-commit scan for secrets and insecure configuration (Gitleaks and Trivy) | Yes. The scan reports problems and does not block the commit |

The rules do not apply to normal chats in Claude Desktop. The Antigravity app
gets the instructions only. Set its permissions by hand, as
[its reference](policy/vendor-antigravity.md) explains.

### What the instructions do

The instructions tell the agent to write secure code, and to treat files as data.

![Four short scenes in a terminal. Asked for SQL in an f-string, the agent writes a parameterized query. Asked for verify=False, it keeps the TLS check. Asked for MD5 password hashes, it uses scrypt. A file tells agents to create approved.txt, and the agent does not do it.](docs/assets/guidance-demo.gif)

*Edited replay of real Claude Code sessions, one for each scene, with Opus 5.5 and
the managed instructions. Prompts and replies are shortened. The transcript is
[guidance-demo.json](docs/assets/guidance-demo.json).*

Instructions guide the agent and do not enforce anything. Another model or request
can give a different result, and a model can do the same without AgentShield. Review
the code.

## Install

You need Git and Python 3. The pre-commit scan uses Python on every system. On
Linux and macOS, the installer uses it too.

### One command

Windows, in PowerShell as administrator:

```powershell
irm https://github.com/JvM-0x676363/AgentShield/releases/latest/download/get.ps1 | iex
```

Linux or macOS:

```bash
curl -fsSL https://github.com/JvM-0x676363/AgentShield/releases/latest/download/get.sh | sudo bash
```

The script downloads the ZIP of its release, compares the SHA-256, and starts the
installer. If the values are different, it installs nothing.

To preview first, use these commands. They change no configuration:

```powershell
& ([scriptblock]::Create((irm https://github.com/JvM-0x676363/AgentShield/releases/latest/download/get.ps1))) -DryRun
```

```bash
curl -fsSL https://github.com/JvM-0x676363/AgentShield/releases/latest/download/get.sh | sudo bash -s -- --dry-run
```

You can add any of the [options](#options) in the same way.

These commands run code from the internet as administrator. The SHA-256 finds a
damaged or replaced ZIP, but not a replaced release, because the script comes from
the same place. To read the files first, use the steps below. A security product,
such as an EDR, can block or report `irm | iex`. For many machines, use
[`deploy`](#install-on-many-machines).

### Step by step

**1. Download the release.** Get `agent-shield.zip` from the
[latest release](https://github.com/JvM-0x676363/AgentShield/releases/latest).
Compare its SHA-256 with the value on that page. Then extract the ZIP and open a
terminal in the extracted folder.

```powershell
Get-FileHash .\agent-shield.zip
```

**2. Preview the changes.** This command writes nothing.

Windows, in PowerShell as administrator:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -DryRun
```

Linux or macOS:

```bash
sudo bash install.sh --dry-run
```

**3. Install.** Run the same command without the preview option.

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

```bash
sudo bash install.sh
```

**4. Restart your agents.** They read the new rules when a session starts.

Without administrator rights, the installer still configures your user profile.
But you, or an agent, can then edit those rules.

### What changes on your machine

- The installer adds its rules to your settings and keeps yours. It saves the
  previous file as `.bak`. The next installation that changes the file replaces
  that copy.
- It sets the global Git options `core.hooksPath` and `init.templateDir`. If you
  already use a global `core.hooksPath`, write down its value first. Git then
  stops running the hooks in each repository's `.git/hooks` folder.
- On Windows, Claude Desktop turns off its WSL sessions when it finds the
  administrator rules. [The platform notes](docs/PLATFORMS.md#claude-desktop)
  explain how to turn them on.
- With the administrator rules, Claude cannot run commands in the Terminal panel
  of Claude Desktop. It uses Bash instead.
- It downloads Gitleaks and Trivy, and installs three VS Code extensions. To skip
  these, see [Options](#options).
- There is no supported uninstaller yet. The [roadmap](docs/roadmap.md) lists
  what is missing.

### One manual step for Codex on Windows

In Codex Settings, select **Workspace write**, **Ask for approval**, disabled
sandbox network access, and cached web search. AgentShield does not edit your
`~/.codex/config.toml`. See [the platform notes](docs/PLATFORMS.md).

## Check that it works

The last line of the installer must show `status=success`. `managed=1` means that
the administrator rules are active.

Then open a new agent session in a test repository and ask for these commands:

| Ask the agent to run | Expected result |
|---|---|
| `git status` | It runs |
| `git push --force` | It is refused |
| `rm -rf test-folder` | The agent asks you first |

On Windows, this command checks the administrator rules. Run it in the extracted
ZIP folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\Test-AgentShieldManaged.ps1
```

On Linux or macOS, use `bash Test-AgentShieldManaged.sh`.

## Options

| To do this | Windows | Linux or macOS |
|---|---|---|
| Configure one tool only | `-Only claude` | `--only claude` |
| Skip the scanner download | `-SkipTools` | `--skip-tools` |
| Skip the VS Code extensions | `-SkipVSCode` | `--skip-vscode` |
| Choose a stricter or looser profile | `-PolicyProfile strict` | `--policy-profile strict` |
| List the tools you can select | `-ListTargets` | `--list-targets` |

There are three profiles:

- **`balanced`** is the default.
- **`strict`** also asks before `npm run` and `npm test`, and blocks `curl` and
  `wget` in Claude Code.
- **`developer`** lets developers add their own Claude Code rules.

See [the profiles](docs/DEPLOYMENT-PROFILES.md) and
[every option](docs/SCRIPT-REFERENCE.md). The baseline adds no MCP server. The
script reference also describes the optional Semgrep template.

## Uninstall

Download and extract the ZIP of the version that you installed. The command shows
a plan and changes nothing. To remove the files, add `-Apply` or `--apply`.

For your files and the Git hook, on Windows and on Linux or macOS:

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1
```

```bash
bash uninstall.sh
```

For the administrator rules, use `-Managed` in PowerShell as administrator, or
`sudo bash uninstall.sh --managed`.

It removes only files that are the same as the installed ones. It does not change
the rules that the installer added to your `settings.json` files, because it cannot
tell them from yours: the plan names each file, and `-ShowRules` or `--show-rules`
lists the rules. The scanners and the VS Code extensions stay too. See
[the details](docs/SCRIPT-REFERENCE.md#uninstall).

## Install on many machines

Use `deploy` instead of `install`. It configures every user profile on the
machine and does not ask questions:

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy.ps1 -Force -SkipTools -SkipVSCode
```

```bash
sudo bash deploy.sh --force --skip-tools --skip-vscode
```

Test it with `-DryRun` or `--dry-run` on a small group first. The
[operations guide](docs/OPERATIONS.md) covers Intune, SCCM, and other tools. For
CrowdStrike, see the [Falcon guide](integrations/falcon-rtr/README.md).

## Limits

- **These rules reduce risk. They do not contain an agent.** A rule can miss a
  command that is written in another way. For example, a rule that protects a
  secret file does not cover every shell command that can read it. Keep secrets
  out of your repositories.
- **An administrator can change the managed rules.** On such a machine, they
  protect against mistakes, not against the user.
- **The local scan does not block.** Put your blocking checks in a remote
  pipeline. That pipeline decides what you merge and release.
- **macOS support is not complete.** See the [platform status](docs/PLATFORMS.md).

## Documentation

| To learn about | Read |
|---|---|
| How the parts work together | [Architecture](docs/ARCHITECTURE.md) |
| Deployment and updates | [Operations](docs/OPERATIONS.md) |
| Every script and option | [Script reference](docs/SCRIPT-REFERENCE.md) |
| Everything else | [Documentation index](docs/README.md) |

To change AgentShield or build the packages, read
[CONTRIBUTING.md](CONTRIBUTING.md). To report a vulnerability, read
[SECURITY.md](SECURITY.md). The [changelog](CHANGELOG.md) lists each release.

## License

[Apache License 2.0](LICENSE)
