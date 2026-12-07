# Security decisions and pending work for AI agents

> Continuity record, 28 November 2026.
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

2b. **Antigravity app coverage: finding, 7 December 2026.** The app (IDE)
   does not read `~/.gemini/antigravity-cli/settings.json`; app 2.38.0 ran
   `curl --version`, which that file denies in every profile. The official
   documentation places the app's permissions in its settings UI and names no
   file or managed layer for them. The permissions, sandbox, and workspace
   keys therefore reach the CLI only, and `policy/vendor-antigravity.md`
   gives the manual app setup. Still open: whether the app reads
   `~/.gemini/GEMINI.md` and `~/.gemini/config/mcp_config.json`. Revisit if
   Antigravity documents a settings file or an admin layer for the app.
2c. **Antigravity CLI on Windows: finding, 7 December 2026.** In Windows
   shells the CLI matches command rules against the whole line (CLI 1.5.8+),
   so the prefix rules in `targets/antigravity.json` do not catch commands
   with arguments: CLI 1.5.25 ran `curl --version` despite `command(curl)` in
   deny, and refused it with `command(regex:curl( .*)?)`. **Fixed:** the
   manifest field `command_regex_by_os` makes both engines rewrite the
   Antigravity command rules to full-line regex on Windows, after the profile
   patch. Validator section 7b2 checks the wiring and the Windows render.
   Verified with CLI 1.5.25 under `strict`.
2d. **Antigravity CLI drops `allowNonWorkspaceAccess`: open.** The installer
   writes `allowNonWorkspaceAccess: false`, and CLI 1.5.25 removes the key
   when it rewrites `settings.json` at startup, so `verify-install.py`
   reports it missing after every CLI launch. The documented default is off,
   so access is probably unchanged. Find out whether the CLI drops keys at
   their default or no longer knows this key, then adjust the target or the
   verifier.

### Product evolution

3. **Deployment profiles: implemented.** `-PolicyProfile` / `--policy-profile`
   selects `strict`, `balanced` (default), or `developer`, as defined in
   [DEPLOYMENT-PROFILES.md](DEPLOYMENT-PROFILES.md). `developer` is allowed on
   hosts where the developer is a local administrator: AgentShield serves both
   individual developers and companies. Runtime evidence on real clients is
   still pending.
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

### Drafted in an unmerged workspace, now resolved on `main`

These were written in a local working tree that was never merged. A review on
7 December 2026 confirmed that `main` did not contain them. Each was then
resolved in its own pull request, as recorded below.

8. **Dependency-audit allowlist across vendors: decided, narrower than the
   draft.** The `allow_dependency_audits` intent in `policy/policy.json` allows
   `npm audit` and asks for `npm audit fix` in Claude Code (user and managed)
   and Antigravity; `validate-config.py` enforces both. The rest of the draft
   was rejected:
   - `pnpm`, `yarn`, and `bun` stay under a whole-tool ask. The draft replaced
     it with a subcommand list, which would stop prompting for `publish`,
     `remove`, and other mutating subcommands in auto mode, and an allow rule
     under the whole-tool ask would be dead. Flags such as `pnpm audit --fix`
     can also appear anywhere in the command, which prefix rules cannot catch.
   - Codex gets no allow rule: `requirements.toml` accepts only `prompt` and
     `forbidden`, and the audit needs network that the managed sandbox closes.
   - `pip install` stays forbidden in Codex; the draft had relaxed it to
     prompt.
9. **NIST/OWASP reference headers: done.** See "Normative references in
   files". The SSDF practices cited per file are PO.5, PS.1, PW.4 and PW.5
   for the runtime baseline, PO.5 and PS.1 for the Codex requirements, and
   PO.3, PO.5 and PW.8 for the Codex managed defaults.
10. **Rollback roadmap: done.** `docs/roadmap.md` now has a "Cross-platform
    uninstall and rollback" section. It points to the receipt coverage in
    `docs/SCRIPT-REFERENCE.md` instead of repeating it, and keeps the draft's
    acceptance criteria.
11. **Plugin template admission checklist: done.** The criteria are now
    part of item 4.

## Completed in this review

- Reviewed Git, dependencies, Docker/Kubernetes, infrastructure, network, and
  arbitrary execution, with the aim of blocking real risk while preserving
  productivity.
- MCPs were moved out of the baseline into opt-in templates for the vendors
  that offer a safe configuration; plugins stay disabled by default.
