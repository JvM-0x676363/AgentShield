# Security decisions and pending work for AI agents

> Continuity record, last reviewed on 27 December 2026.
>
> This document holds the project's architecture decisions and pending work.
> Do not include secrets, credentials, tokens, private keys, output from
> sensitive commands, or details of personal environments.

## Objective

Maintain a reusable security baseline for AI-assisted development. The policy
must block real risks, ask for confirmation on moderate-risk actions or actions
with an external effect, and keep local, predictable work productive.

## Confirmed decisions

### Layered structure

The configuration follows three layers:

1. **Mandatory baseline**: controls that templates or user preferences cannot
   weaken. These cover secret protection, sandboxing, least privilege, bypass
   blocking, closed-by-default networking, and control of external tools.
2. **Repository rules**: safe, project-specific commands and workflows, such
   as tests, lint, build, and approved scanners.
3. **Optional integration templates**: MCPs and plugins selected explicitly
   during installation or deployment.

No template may reduce the restrictions of the mandatory baseline.

### MCPs and plugins

Because this is an open-source project, MCPs and plugins are not assumed to be
part of any specific corporate environment.

- Default: no MCP and no plugin enabled.
- Templates have explicit allowlists, minimal scope, and risk documentation.
- Integrations with cloud, Kubernetes, databases, publishing, remote Git, or
  messaging must start in confirmation mode (`ask`/`prompt`).
- Templates may not grant access to credentials, production, or unrestricted
  network.
- A template must record its vendor, minimum version, official source,
  requested permissions, and risk level.

### Explicit selection at deployment

Installers and deployments should accept a profile and optional templates, for
example:

```text
Profile: strict | balanced | developer
McpTemplate: none | code-quality | <future-template>
PluginTemplate: none | <future-template>
```

The design must include a preview mode (`-WhatIf`/`--dry-run`), validation
before writing, a safe backup of the file being replaced, and fail-closed
handling of invalid values. User input must not be interpolated into commands.

### Normative references in files

Baselines and templates carry short references in their header, not on every
line. The intended pattern is:

```text
Security baseline: least privilege, explicit approval and deny-by-default.
References: NIST SSDF SP 800-218 (<practices for this file>);
OWASP ASVS 5.0; OWASP Top 10 for Agentic Applications 2026.
Scope: mandatory baseline; optional templates cannot weaken it.
```

Optional templates add their risk level, the need for explicit selection, and
the access limits they preserve.

`policy/core-runtime.md`, `policy/policy.json` (its `references` key), and the
three Codex TOML files carry these headers, and `validate-config.py` checks
that each one keeps them in its header. ASVS is cited without chapter
numbers: the earlier draft used ASVS 4.0.3 numbering (V1, V2, V7, V14), which
points at different chapters in ASVS 5.0, the edition the playbook uses. The
`Vendor docs:` line is not added yet; add one only with a verified official
URL.

### Criteria for deny, ask/prompt, and allow

| Category | Default decision |
| --- | --- |
| Secrets, keys, `.env`, certificates, and cloud credentials | block |
| Bypassing sandbox, TLS, authentication, hooks, or review | block |
| Administrative elevation and persistent global configuration | ask for confirmation |
| Installing/updating dependencies and running hooks | ask for confirmation |
| Network, downloads, external URLs, and new MCPs | ask for confirmation; use an allowlist where possible |
| Deploy, publishing, infrastructure, Terraform, Kubernetes, and Docker | ask for confirmation |
| Destructive Git | ask for confirmation or block, depending on irreversibility |
| Search, diff, known local lint/test/build, and approved scanners | allow, limited to the workspace |

Avoid generic rules when they cancel out specific ones. In particular,
Antigravity's rule precedence is `deny` > `ask` > `allow`, so a generic `ask`
can override a specific permission.

## Technical references to maintain

- NIST SSDF SP 800-218: hardening, least privilege, protection of code and
  configuration, and environment management.
- OWASP ASVS: architecture, authentication, logging, and data/network
  protection controls, as applicable to the context.
- OWASP Secure Coding with AI Cheat Sheet: tool provenance, prompt-injection
  protection, and the principle of least agency.
- Official permission documentation for Codex, Claude Code, and Google
  Antigravity, used to validate syntax and precedence before any change.

## Consolidated backlog

### Validate before distributing

1. **Codex empty MCP allowlist: runtime evidence: done on 7 December 2026.**
   Since #11, `policy/codex-requirements.toml` and
   `policy/codex-requirements-unix.toml` ship an explicit, empty
   `[mcp_servers]` table, and `validate-config.py` fails if either file names
   a server. Keeping the table present is what keeps MCP governance
   specified.

   The runtime evidence comes from a disposable Ubuntu 24.04 WSL2
   distribution (WSL 3.0.5, Codex CLI 0.174.0) with the managed layer applied
   as root. The hash of `/etc/codex/requirements.toml` matched the source.
   Under a temporary `CODEX_HOME`:
   - The first listing showed no MCP server.
   - `codex mcp add` accepted the probe into the user configuration.
   - The second listing showed the probe as
     `disabled: requirements (/etc/codex/requirements.toml)`.

   A launch check confirmed it: with the managed file, a marker-writing server
   did not start during `codex exec`. With the file moved aside, the same
   server started. The procedure is in `docs/WSL-CODEX-RUNTIME-TEST.md`.
   Native Windows was not part of this run.
2. **WSL and the Windows sandbox:** WSL2 is already recorded as validated in
   `docs/WINDOWS-SANDBOX.md`; Part A of `docs/WSL-CODEX-RUNTIME-TEST.md`
   refreshes that evidence for the current engines. What stays open is native
   Windows: automatic fallback to `elevated` after an MXC startup failure, and
   the Codex Desktop new-thread failure. Record both without weakening the
   sandbox to `unelevated` (Part B of the runbook). Errors seen so far on
   native Windows, kept as evidence:

   ```text
   CreateProcessWithLogonW failed: 267
   windows sandbox failed: helper_unknown_error: setup refresh had errors
   ```

   Do not work around them by changing global Codex configuration by hand.

2b. **Antigravity app coverage: answered, 8 December 2026.** The app (IDE)
   does not read `~/.gemini/antigravity-cli/settings.json`; app 2.38.0 ran
   `curl --version`, which that file denies in every profile. The official
   documentation places the app's permissions in its settings UI and names no
   file or managed layer for them. The permissions, sandbox, and workspace
   keys therefore reach the CLI only, and `policy/vendor-antigravity.md`
   gives the manual app setup. Checked on 8 December 2026: the app does read
   `~/.gemini/GEMINI.md` (a probe token in that file came back in the app's
   reply), and it starts the servers in `~/.gemini/config/mcp_config.json`
   (the app's language server ran `semgrep` and `trivy`). So only the
   permission keys miss the app. Revisit if Antigravity documents a settings
   file or an admin layer for the app permissions.

### Product evolution

3. **Deployment profiles: implemented.** `-PolicyProfile` / `--policy-profile`
   selects `strict`, `balanced` (default), or `developer`, as defined in
   [DEPLOYMENT-PROFILES.md](DEPLOYMENT-PROFILES.md). `developer` is allowed on
   hosts where the developer is a local administrator: AgentShield serves both
   individual developers and companies. Released in v1.3.0; the rules lock
   that `strict` and `balanced` rely on works from v1.3.1. Runtime evidence
   on Windows: all four steps of the procedure pass in Claude Code 2.1.337,
   and `strict` passes in the Antigravity CLI 1.5.25. Runtime evidence on
   Linux: all three profiles pass on Debian 13 WSL2 with Claude Code 2.1.337
   and the Antigravity CLI 1.5.26. Still open: macOS runs.
4. **Plugin templates:** keep plugins disabled by default. Create
   `PluginTemplate` only for an integration that meets every point below:
   - **Source:** the vendor's official distribution or source reviewed in
     this repository. Deployment never installs from a third-party
     marketplace or through a remote installer.
   - **Version:** a pinned version or content digest, plus the tested client
     version range. Any update is a new review.
   - **Capability inventory:** every command, hook, MCP server, network
     destination, file path, and child process the plugin adds.
   - **Minimum permissions:** no access to credentials, production, or
     unrestricted network. Cloud, Kubernetes, database, publishing, remote
     Git, and messaging actions start in `ask`/`prompt`.
   - **Baseline preservation:** tests show that the managed deny and ask
     lists, hooks, and sandbox settings are unchanged with the template
     applied, and `validate-config.py` fails if they are not.
   - **Dry-run and rollback:** the change shows up in the installer's
     dry-run, and removal is covered by a receipt or by a documented
     manual-review step (see the rollback section of `docs/roadmap.md`).
   - **Documented risk:** the manifest `$comment` states the risk level, what
     the plugin executes, and its preconditions, as
     `targets/claude-code-quality.json` does.
   - **Explicit selection:** `optional_template: true` and a dedicated
     `template-*` selector, never selected by `all`. An unknown template
     value fails closed.

   A Claude Mod must also meet the admission requirements in
   `docs/CLAUDE-MODS.md`.
5. **Per-vendor MCP templates: Codex done.** The `code-quality` template now
   covers Codex as well as Claude and Antigravity. When it is selected,
   `codex-managed` appends a `semgrep` allowlist entry to `requirements.toml`
   through `append_if_selected`. On Linux and macOS it also defines the server
   in `/etc/codex/managed_config.toml`. Windows Codex ignores that file, so the
   developer registers the server once with `codex mcp add semgrep -- semgrep
   mcp`. AgentShield still never writes `config.toml`. A disposable WSL run
   with Codex 0.174.0 confirmed the identity rule: a server starts only when
   both its name and its command match the allowlist entry, and the
   managed_config.toml definition starts only while the entry is present.

### Ongoing maintenance

6. Check vendors' current versions and official semantics before changing
   profiles, sandboxing, precedence, or permissions.
7. On every change, update payload, policy, documentation, and tests; run
   `python tests/validate-config.py`, `python tests/parity-behavior.py`, and
   `git diff --check`.

## Completed in this review

Closed backlog items, kept for their decisions:

- **Claude Code rules lock was in the wrong place (fixed in v1.3.1).** The
  `balanced` control of the profile procedure showed Claude Code 2.1.337
  applying a user-level deny under `allowManagedPermissionRulesOnly: true`.
  The key sat inside `permissions`, which Claude Code ignores without a
  warning; the documented key is top-level. The detector, status line,
  profile patch, and validator all read the same wrong path, so every check
  passed. Validator checks now fail on a nested copy.
- **Antigravity: an identical rule in ask and allow does not ask.** A
  controlled test with `hostname` on CLI 1.5.25 (Windows): ask alone asked,
  the same text in allow too ran without a prompt, and a different allow text
  matching the same line asked. The merge only adds rules, so `strict` after
  `balanced` left `npm run` in both lists. The manifest field
  `stricter_list_wins` makes both engines drop a rule from any list milder
  than one that holds it; validator section 7b3 guards it. Verified on
  Windows: reinstalling `strict` removed the 4 leftover duplicates, and
  `npm run probe` asked again. On Debian 13 WSL2 with CLI 1.5.26,
  reinstalling `strict` removed 2 duplicates, the prefix rules for `npm run`
  and `npm test`, and `npm run probe` asked. Not yet run on macOS.
- **Antigravity CLI on Windows needs full-line rules (fixed in v1.3.0).** CLI
  1.5.25 ran `curl --version` despite `command(curl)` in deny, because Windows
  shells match the whole line. The manifest field `command_regex_by_os` makes
  both engines write `command(regex:x( .*)?)` on Windows after the profile
  patch; validator section 7b2 guards it.
- **Antigravity CLI omits `allowNonWorkspaceAccess` at false.** The CLI
  declares the setting with Go's `omitempty`, so it drops the key whenever it
  is `false`, the documented default; CLI 1.5.25 removed it at startup.
  Access is unchanged. The installer still writes the key, and
  `verify-install.py` reads its absence as `false` through the manifest field
  `omitted_at_zero`.
- **Antigravity home file rules protected nothing (fixed in v1.3.6 and
  v1.3.7).** The CLI does not expand `~` in `read_file()` and `write_file()`,
  on Windows or on Linux, so `~/.ssh` and the other credential rules did not
  apply. The manifest field `home_path_rules_by_os` makes both engines write
  the absolute user folder. macOS gets the same form and is not tested.
- **Antigravity command rules on Windows missed chained lines, other letter
  case and `.exe` (fixed in v1.3.5 and v1.3.8).** `git status; curl x`,
  `CURL x` and `git.exe push --force` matched no rule and ran in the sandbox.
  The manifest field `command_regex_any_position` covers all three for deny
  and ask rules. On Linux, the CLI checks each part of a chained line.
- **Hook and shell files, telemetry and project MCP servers (v1.3.6).** The
  file tools can no longer edit the Git hook settings or the shell profiles.
  `rm -rf` asks, telemetry is off where the product allows it, and Claude
  Code does not approve project MCP servers in bulk.
- **Opengrep evaluated, not adopted (27 December 2026).** See
  [OPENGREP-EVALUATION.md](OPENGREP-EVALUATION.md) for the admission
  requirements.
- **Dependency-audit allowlist: decided narrower than the draft.** The
  `allow_dependency_audits` intent allows `npm audit` and asks for
  `npm audit fix` in Claude Code and Antigravity; `validate-config.py`
  enforces both. `pnpm`, `yarn`, and `bun` stay under a whole-tool ask, since
  a subcommand list would stop prompting for `publish` and other mutating
  subcommands in auto mode and flags such as `pnpm audit --fix` can appear
  anywhere in the line. Codex gets no allow rule (`requirements.toml` has only
  `prompt` and `forbidden`, and the audit needs network the sandbox closes),
  and `pip install` stays forbidden there.
- **NIST/OWASP reference headers.** See "Normative references in files".
- **Rollback roadmap.** `docs/roadmap.md` has a "Cross-platform uninstall and
  rollback" section with the draft's acceptance criteria.
- **Plugin template admission checklist.** Now part of item 4.
- Reviewed Git, dependencies, Docker/Kubernetes, infrastructure, network, and
  arbitrary execution, with the aim of blocking real risk while preserving
  productivity.
- MCPs were moved out of the baseline into opt-in templates for the vendors
  that offer a safe configuration; plugins stay disabled by default.
