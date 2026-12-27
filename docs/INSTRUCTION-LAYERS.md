# Instruction layers

The installer writes a context file for Claude Code, Codex, and Antigravity.
Each context file contains the shared security baseline and a short pointer to
the vendor reference. The installer puts the vendor appendix and the security
review playbook next to each context file. The agent reads them only when a
task needs them. The managed Claude context and the fallback Claude context
use the same composition. This split does not change the managed permissions
or the sandbox controls.

The Code tab of Claude Desktop loads the Claude Code context and the managed
rules, as the CLI does. Normal chats in Claude Desktop and the VS Code extension
settings do not get that enforcement. Contributor guidance for this
repository is separate from the context that the installer deploys.

## How the levels apply

Two different mechanisms decide what an agent does:

- **Settings** (permission rules, hooks, sandbox) go through a precedence
  order. The client enforces them.
- **Context files** (`CLAUDE.md`, `AGENTS.md`, `GEMINI.md`) are concatenated.
  They guide the model. They do not block an action.

### Claude Code settings: highest level first

```mermaid
flowchart TB
    m["1. Managed settings<br/>managed-settings.json<br/><i>administrator only</i>"]
    c["2. Command-line arguments"]
    l["3. Local project<br/>.claude/settings.local.json"]
    p["4. Shared project<br/>.claude/settings.json"]
    u["5. User<br/>~/.claude/settings.json"]
    m --> c --> l --> p --> u
    lock{{"allowManagedPermissionRulesOnly: true<br/>(strict and balanced)"}}
    lock -. "ignores the permission rules of" .-> l
    lock -.-> p
    lock -.-> u
```

When the lock is on, only the managed rules apply. The `developer` profile
turns the lock off. Then the user rules apply too, but a managed `deny` or
`ask` still wins over a user `allow`.

### Permission rule order

Claude Code and the Antigravity CLI document the same order for their rule
lists. The first list that matches decides. Codex uses its approval policy
and sandbox instead of these lists.

```mermaid
flowchart LR
    cmd["Command or file access"] --> d{"Matches deny?"}
    d -- yes --> refuse["Refused"]
    d -- no --> a{"Matches ask?"}
    a -- yes --> prompt["Asks the developer"]
    a -- no --> al{"Matches allow?"}
    al -- yes --> run["Runs without a prompt"]
    al -- no --> def["Client default<br/>(mode-dependent)"]
```

Antigravity CLI 1.5.25 breaks this order in one case. If the same rule text is
in `ask` and in `allow`, the command runs without a prompt. The installer
therefore keeps each Antigravity rule in one list only (`stricter_list_wins`).

### Context files: all levels load together

```mermaid
flowchart TB
    subgraph claude["Claude Code"]
        c1["Managed CLAUDE.md"] --- c2["~/.claude/CLAUDE.md<br/><i>removed when the managed file exists</i>"] --- c3["Project CLAUDE.md"]
    end
    subgraph codex["Codex"]
        x1["~/.codex/AGENTS.md"] --- x2["Repository AGENTS.md<br/><i>wins on conflict</i>"]
    end
    subgraph gemini["Antigravity"]
        g1["~/.gemini/GEMINI.md"] --- g2["Repository GEMINI.md"] --- g3["Directory GEMINI.md<br/><i>closest to cwd wins on conflict</i>"]
    end
```

A later file does not replace an earlier file. The agent sees all of them.
Thus the global baseline is a default, not a ceiling. Only settings and the
remote CI gate enforce a control.

## Generic managed hooks: pending

The default deployment does not contain project names,
organization-specific patterns, or per-project agent maps. A future generic
hook must:

- Keep the existing denials. A secret access must not become an approval
  prompt.
- Report evaluation failures. Test startup failure, timeout, invalid input,
  and missing dependencies on each supported client version.
- Use scripts that an administrator controls and interpreter locations that
  the installer validates.
- Not use shell regex matching as filesystem or network containment.
- Test synthetic fixtures in CI without a second checkout.
- Cover the packaging and the endpoint detection on Windows, Linux, and macOS.

The instruction split does not enable a new hook.
[hooks/claude/README.md](../hooks/claude/README.md) describes the disabled
Claude write-guard pilot. The installers, the deployment targets, the endpoint
packages, and the managed payloads do not contain it. Its configuration
generator accepts only isolated tests. It stays inactive until a reviewed
launcher and live client tests exist.

Each provider adapter needs its own contract and tests before deployment.
Measure the context size separately from the token usage and the cached
billing. Less text alone does not prove the same behavior.
