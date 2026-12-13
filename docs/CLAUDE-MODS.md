# Claude Mods evaluation

Claude Mods extend Claude Code through TypeScript functions packaged in a
plugin. They can observe, replace, or wrap events such as tool calls,
permission prompts, and interface rendering. They run with the same machine
access as Claude Code; they do not add a sandbox boundary. See Anthropic's
[Mods overview](https://claude.com/resources/articles/claude-code-mods) for
the current vendor behavior.

## Decision

AgentShield does not install, enable, or distribute executable Claude Mods by
default. Managed permissions, sandboxing, reviewed instructions, local scans,
and the CI gate remain the security controls. A Mod is optional application
code. Do not present it as enforcement.

This keeps the default deployment small and avoids silently expanding the code
that can access a developer workstation. It also preserves the current
behavior for Claude Desktop, which does not run Code-specific hooks or
subagents in a normal chat.

## Candidate: security posture panel

The first useful candidate is a **read-only, on-demand panel** for Claude Code.
It renders the most recent sanitized `last-scan.json` record already written by
the Git hook. It must not run scanners, inspect repositories, access
credentials, make network requests, modify files, or approve or deny
permissions.

That adds detail, not a new decision point. The existing statusline remains the
portable, at-a-glance signal. The Mod is an optional detail pane opened by the
user with `/agentshield`.

## Where the panel can run

The panel does not run on an endpoint that has the AgentShield managed layer.
Every profile sets `allowManagedHooksOnly: true`, and under that key Claude
Code loads no hooks from a plugin that the user installs. The panel is
hooks only, so `/agentshield` does not exist there. `claude plugin test`
refuses for the same reason. Another user profile on the same machine does
not help: the managed settings apply to the whole machine.

Claude Code can run a plugin under that key only when the organization seats
it: `enabledPlugins` and `extraKnownMarketplaces` in managed settings, from a
remote marketplace. That makes the panel part of the managed deployment,
which this document rejects. Do not do it, and do not relax
`allowManagedHooksOnly` for the panel.

So the panel serves hosts without the managed layer: a single user who
installs only the user scope, or a test machine.

## Candidate triage

The following decisions apply to the current AgentShield baseline. They are
not a recommendation to install anything from a marketplace.

| Candidate | Additional authority | Decision | Reason |
|---|---|---|---|
| Read-only security posture pane | Read a bounded, local scan-state record and open a local UI pane | Prototype candidate | Shows scanner detail on demand without changing an agent decision. |
| Scan runner or scan-on-save Mod | Starts child processes | Reject | Duplicates the scanner runner and turns a display extension into code execution. |
| Permission approval or denial Mod | Intercepts a security decision | Reject | A plugin is not a trustworthy enforcement boundary and can conflict with managed policy. |
| Prompt-rewrite or output-redaction Mod | Changes model context or tool results | Reject | It can hide evidence, weaken instructions, or introduce an unreviewable context path. |
| Tool-call audit logger | Reads conversation and command events | Defer | The useful version needs a defined data-retention and privacy model first. |
| Third-party marketplace Mod | Varies by plugin | Reject | Provenance, dependency, and runtime behavior are outside the AgentShield release review. |

Only the posture panel is eligible for a local prototype. It remains an
optional convenience feature, not an AgentShield deployment target.

## Prototype contract: posture panel

The local prototype is in
[`integrations/claude-mods`](../integrations/claude-mods). It targets Claude
Code 2.1.287 or later. It was structure-checked with Claude Code 2.1.316 and
tested with 2.1.346. The
installed client's generated declarations remain authoritative for its exact
version. Its complete contract is:

- Read only the fixed local scan-state path already used by the statusline:
  `~/.git-hooks/last-scan.json`. It may read only `HOME` or `USERPROFILE` to
  derive that path.
- Accept a small JSON document only when `schema_version` is `1` and `runner`
  is `agent-shield-scan`; treat missing, malformed, oversized, or unexpected
  input as `scan unavailable`.
- Register only the user-invoked `/agentshield` command, which opens the local
  pane. Render only text from the panel's own fixed tables, selected by the
  record's fixed values: the overall and scanner states, the timestamp and its
  age, the scope, the duration, the Trivy part states, and a reason for each
  fixed detail code. An unknown value shows `Detail not recognized.` or is
  left out; it is never copied to the screen. Do not render paths, command
  arguments, finding details, source content, or raw tool output.
- Do not make network requests. Do not run a child process or write a file.
- Do not enumerate directories or import code dynamically.
- Do not rewrite prompts or change a permission result.
- Install only from a reviewed local artifact through an explicit user action.
  Uninstalling the plugin must restore the standard Claude Code behavior with
  no retained configuration or data.

The source uses only the vendor session, command, and UI-render events. Its
`$` API calls are only `$.clock.now`, `$.command.register`, `$.env.get`,
`$.fs.read`, `$.ui.open`, and `$.ui.resolve`. It does not intercept tools or permissions.

The bundled synthetic tests cover clean, findings, blocked and not-applicable
records, the Trivy part states, a scan older than 7 days, and an unknown value
that must not reach the screen. They also cover malformed JSON, a record from
another runner, and a valid record larger than 8 KiB. Each test checks that
the panel read the fixed state path, once. `validate-config.py` fails when
the scanner writes a state or a fixed detail code that the panel's tables do
not hold.

Run the tests on a host without the managed layer (see above). Do not weaken
the managed policy to run them.

## Evaluation result

Run on 13 December 2026 in Debian 13 on WSL, with no managed settings and
Claude Code 2.1.346:

- `claude plugin validate` passed. It reports the six `$` calls above and
  the environment reads `HOME` and `USERPROFILE`.
- The tests had never run before: on the Windows host, the managed layer
  refused them. In Debian they failed, and the cause was in the tests. The
  environment stub read the wrong field, so the panel never read the state
  file, and the three fail-closed tests passed for that reason only. The
  tests now pass, and 7 mutations of the panel (the size limit, the runner
  check, the scanner states, an unknown value shown, the Trivy part check,
  the scope, the age limit) each make a test fail.
- The first version showed `trivy: not_applicable`, which the scanner
  writes for a commit with no IaC or dependency file, as `not recorded`.
- In a real session, the first version of `/agentshield` showed the clean and
  findings states as expected.

Against the evaluation order below: steps 1 to 3 pass on a host without the
managed layer. For step 4, the first version showed little beyond the
statusline. The current version adds the Trivy part states, the reason for a
blocked scanner with the next step, the scope, the duration, and a warning
for a scan older than 7 days. The panel stays a local prototype, outside
`install` and `deploy`.

## Evaluation order

1. Confirm the installed Claude Code version and the vendor event API in an
   isolated, non-production profile.
2. Validate the no-dependency local prototype against synthetic scan-state
   fixtures only.
3. Verify that malformed input fails closed to an unavailable display. Verify
   that the Mod cannot change a tool or permission outcome.
4. Confirm it complements the existing statusline rather than duplicating it.
   If it does not improve visibility materially, do not ship it.
5. If it passes, publish source and tests in a separate opt-in package. Do not
   add it to `install` or `deploy`.

## Admission requirements for an optional Mod

AgentShield can offer a Mod as an opt-in plugin only when all of these
conditions are true:

1. Pin the supported Claude Code version range and document the tested event
   API. Treat vendor API changes as a compatibility event.
2. Keep all source in this repository, with no generated or downloaded
   runtime code and no package install scripts. If the Mod needs a build,
   lock and review every build dependency.
3. Prohibit network clients, child processes, shell calls, and dynamic
   imports. Prohibit permission approvals and prompt rewrites. Prohibit writes
   outside the plugin's own temporary build output.
4. Add tests that prove that the Mod reads only a synthetic scan-state record.
   Add tests that prove that malformed input shows a safe unavailable state.
5. Make installation explicit and reversible. Never install from a third-party
   marketplace or through a remote installer as part of AgentShield deploy.
6. On managed Team or Enterprise environments with a custom load order, keep
   Anthropic's `sec-default` Mod. The vendor requires it.

## Non-goals

- Replacing Claude Code's approval, sandbox, or managed-settings controls.
- Automatically approving a tool call, network request, dependency install, or
  permission request.
- Collecting conversation content, source code, commands, or scanner output.
- Supporting unreviewed third-party Mods through AgentShield.
