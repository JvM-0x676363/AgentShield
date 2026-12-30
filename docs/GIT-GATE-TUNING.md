# Git approval policy

AgentShield permits local `git add` in Claude Code and Antigravity, and local
`git commit` in Claude Code, on Windows, Linux, and macOS. The operator accepted
automatic local commits on native Windows, where Claude Code shell commands
run without its sandbox. A commit may execute repository hooks and Git filters;
review the repository before asking an agent to work in it. The installed
pre-commit scan still runs for ordinary commits. Claude's permission rules
deny the common `--no-verify` and `-n` forms and ask before `--amend`.

| Operation | Claude Code | Antigravity | Codex |
|---|---|---|---|
| Local status, diff, log | Allowed | Allowed | Runs within the selected profile |
| Local add | Allowed | Allowed | Approval or Auto-review required for `.git` write |
| Local commit | Allowed | Approval required | Approval or Auto-review required for `.git` write |
| Push, destructive history and worktree changes | Approval or deny | Approval or deny | Approval or deny |
| Hook bypass and force push patterns | Denied | Direct bypass deny; commits remain in Ask | Forbidden |

On Windows, Claude Code also has a PowerShell tool that `Bash()` rules do not
cover. AgentShield denies the whole tool, so Git commands go through Git Bash.
A command inside `powershell`, `pwsh`, `cmd`, `bash -c`, or `sh -c` needs approval.
The same Git commands need approval through the `terminal` and `fastsh` MCP
servers; other MCP servers that run commands have no rule. With the managed rules,
Claude Desktop also refuses each command that Claude sends to its Terminal panel,
because the PowerShell tool is denied. Antigravity also asks
before these shells run a command. Codex asks before `bash -c` and `sh -c`, but
its rules miss a Git command in a line with a redirect, a variable, or a glob.

Command permissions inspect command text, not Git's parsed arguments. The
Claude patterns cover common bypass flags before or after a commit message.
But these rules are not a complete integrity boundary for every shell
spelling. AgentShield keeps `git commit` in Ask for Antigravity. A chained
line on Windows once skipped that rule, and only the terminal sandbox stopped
the commit. The rules now match chained commands too, but an Allow rule would
need writes to `.git`. [The roadmap](roadmap.md) records the decision and the
tests a future opt-in would need. CI and pull request review stay necessary.

Codex's managed `security_workspace` profile extends `:workspace`, which
protects `.git` as read-only. Current Codex clients accept command rules only
in `requirements.toml`, so AgentShield does not distribute `allow` rules from
Unix managed defaults. An `allow` rule for `git commit` would also run it
outside the sandbox without prompting; removing a `prompt` rule would not make
`.git` writable inside the sandbox. Keep that boundary and use Auto-review for
eligible approval requests when the organization accepts its extra model use.
Auto-review does not make denied actions available; a failed review leaves the
action blocked. If the approval helper fails to start, an administrator must
repair it. AgentShield does not grant broad `.git` writes or unsandboxed Git
execution to work around that failure.

Auto-review can be on already: the source of Codex 0.180.0 says that eligible
OpenAI sessions use it by default. To select it on Windows, Linux, or macOS, choose
**Approve for me** in the Codex desktop permissions control, or start the CLI with
`codex -c approvals_reviewer=auto_review`. To approve each request yourself, choose
**Ask for approval**, or use `approvals_reviewer=user`. To require a person on each
machine, see "Who answers a `prompt` rule" in `policy/vendor-codex-cli.md`. Keep the managed
`security_workspace` profile and interactive `on-request` approval policy.
The reviewer sees all eligible approval requests in that session, not only
Git requests; it may deny a request or fail closed. This option uses additional
model calls. If **Approve for me** is unavailable, check the organization
policy and client support before changing configuration. AgentShield does not
write the developer's `~/.codex/config.toml` or force this setting fleet-wide.

The remaining command gates deserve separate review:

- `git push`, `git clone`, `git fetch` and remote changes can use the network.
  They require Codex approval or Auto-review. A future explicit exception
  needs its own review, because it can run outside the sandbox.
- `git reset --hard`, `git clean`, `git restore`, `git rebase`, branch/tag
  deletion and stash deletion can discard work or alter history. Keep review.
- Python, Node, `npx`, package installation, container execution, cloud and
  infrastructure commands can execute code or expose runtime data. Their
  broad approval gates are intentional. Prefer narrow, reviewed test commands
  rather than changing an entire interpreter to `allow`.

Sources: [Claude permission precedence](https://code.claude.com/docs/en/settings),
[Claude command wildcard rules](https://code.claude.com/docs/en/permissions),
[Claude sandbox platform coverage](https://code.claude.com/docs/en/sandboxing),
[Antigravity command matching](https://antigravity.google/docs/permissions),
[Git commit hook bypass options](https://git-scm.com/docs/git-commit),
[Codex protected paths and Auto-review](https://learn.chatgpt.com/docs/agent-approvals-security),
[Codex Auto-review setup](https://learn.chatgpt.com/docs/sandboxing/auto-review),
[Codex permission profiles](https://learn.chatgpt.com/docs/permissions).
