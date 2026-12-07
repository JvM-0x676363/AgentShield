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
References: NIST SSDF SP 800-218 (PO.3, PO.5, PS.1, PW.8);
OWASP ASVS (V1, V2, V7, V14); OWASP Secure Coding with AI.
Vendor docs: <official URL>
Scope: mandatory baseline; optional templates cannot weaken it.
```

Optional templates add their risk level, the need for explicit selection, and
the access limits they preserve.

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

1. **Codex with no default MCP (high priority):** create a candidate
   `requirements.toml` profile with no MCP server configured, and validate it
   in WSL or a disposable environment. Approval requires confirming that Codex
   starts, starts no MCP by default, and refuses an unlisted server. Until
   then, the current Semgrep allowlist remains the managed boundary; it does
   not install or start the server by itself.

   The candidate is
   policy/codex-requirements-unix-no-mcp-candidate.toml (not yet on `main`).
   It matches the active Unix baseline except that it has no mcp_servers
   table. Only an administrator may run the test, in a disposable WSL instance
   or with a confirmed local backup:

       # In WSL, inside the AgentShield checkout.
       sudo install -D -m 0600 /etc/codex/requirements.toml \
         /etc/codex/requirements.toml.agentshield-backup
       sudo install -m 0644 policy/codex-requirements-unix-no-mcp-candidate.toml \
         /etc/codex/requirements.toml

       # The temporary directory preserves the user's configuration.
       candidate_home="$(mktemp -d)"
       trap 'rm -rf "$candidate_home"' EXIT
       CODEX_HOME="$candidate_home" codex mcp list
       CODEX_HOME="$candidate_home" codex mcp add rejected-probe -- /usr/bin/true
       CODEX_HOME="$candidate_home" codex mcp list

       # Restore the active policy immediately after collecting the exit codes.
       sudo install -m 0644 /etc/codex/requirements.toml.agentshield-backup \
         /etc/codex/requirements.toml

   Approve only if Codex starts with the candidate, the first listing contains
   no MCP, and adding rejected-probe fails because of managed policy. Do not
   share personal configuration output, credentials, or user paths.
2. **WSL and the Windows sandbox:** run installation, deployment, and the
   detectors in WSL; record the result of the elevated Windows fallback
   without weakening it to `unelevated`.

### Product evolution

3. **Deployment profiles:** implement `strict`, `balanced`, and `developer`
   only after their privilege differences are defined, tested, and documented.
4. **Plugin templates:** keep plugins disabled by default; create
   `PluginTemplate` only when an integration's provenance, version, and
   permissions have been reviewed.
5. **Per-vendor MCP templates:** the `code-quality` template is already opt-in
   for Claude and Antigravity. Add Codex only after the empty-allowlist
   validation and a TOML merge strategy that does not touch the developer's
   `config.toml`.

### Ongoing maintenance

6. Check vendors' current versions and official semantics before changing
   profiles, sandboxing, precedence, or permissions.
7. On every change, update payload, policy, documentation, and tests; run
   `python tests/validate-config.py`, `python tests/parity-behavior.py`, and
   `git diff --check`.

## Completed in this review

- Reviewed Git, dependencies, Docker/Kubernetes, infrastructure, network, and
  arbitrary execution, with the aim of blocking real risk while preserving
  productivity.
- Dependency audits without automatic remediation are standardized allowlist
  entries across Claude, Codex, and Antigravity.
- MCPs were moved out of the baseline into opt-in templates for the vendors
  that offer a safe configuration; plugins stay disabled by default.
- NIST/OWASP references were added to the headers of the central policy and
  documentation sources, and duplicated documentation was fixed.

## Proposed profile contract

| Control | `strict` | `balanced` (default) | `developer` |
| --- | --- | --- | --- |
| Secrets, credentials, and sensitive runtime data | block | block | block |
| Sandbox and network | sandbox; network closed | sandbox; network closed | sandbox; network closed |
| Bypass, elevation, and execution outside the sandbox | block | block | block |
| Remote Git, infrastructure, and installations | confirm | confirm | confirm |
| Local inspection and reviewed scanners | confirm when the vendor has no safe allow | allow when supported | allow when supported |
| Known local build/test commands | confirm | allow per the current allowlist | allow per the current allowlist |

`developer` does not lower the security baseline. Its only goal is to avoid
redundant prompts where the vendor already has a precise allowlist and the
command involves no network, privilege, publishing, infrastructure, or access
to sensitive data. Any additional profile must pass the same validators and
cannot replace the protected Codex profiles.

## Technical state for resuming

The native Windows environment failed to create Codex processes:

```text
CreateProcessWithLogonW failed: 267
```

and, in earlier sandbox attempts:

```text
windows sandbox failed: helper_unknown_error: setup refresh had errors
```

Working around this by manually changing global configuration is not safe.
Resume preferably in WSL, with the repository mounted and Codex working. After
that, run the project's validations before considering any change complete.
