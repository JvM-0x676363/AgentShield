"""Installs into a temporary user folder, uninstalls, and checks that only our files left.

Usage: python tests/uninstall.py [--root <package or repository folder>] [--direct]
--direct starts lib/uninstall.py and not the .ps1 or .sh entry point.
It changes no file outside a temporary folder. The machine rules are tested with
their destinations moved to that folder.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(sys.argv[sys.argv.index("--root") + 1] if "--root" in sys.argv
            else Path(__file__).resolve().parents[1]).resolve()
WINDOWS = os.name == "nt"
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "lib"))
import apply_targets as engine  # noqa: E402
import uninstall  # noqa: E402
failures = 0


def check(condition, label, detail=""):
    global failures
    failures += not condition
    print("  [%s] %s%s" % ("OK  " if condition else "FAIL", label, "" if condition else "  --  %s" % (detail,)))


def tree(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in Path(folder).rglob("*") if p.is_file()}


def environment(home):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    return env


def run(home, *options):
    """Runs the entry point of this system, as a user does."""
    name = "uninstall.ps1" if WINDOWS else "uninstall.sh"
    entry = ROOT / name if (ROOT / name).is_file() else ROOT / "scripts" / ("windows" if WINDOWS else "unix") / name
    names = {"--apply": "-Apply", "--show-rules": "-ShowRules"}
    command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(entry)] if WINDOWS \
        else ["bash", str(entry)]
    options = [names[o] if WINDOWS else o for o in options] if "--direct" not in sys.argv else list(options)
    if "--direct" in sys.argv:
        command = [sys.executable, str(ROOT / "lib/uninstall.py")]
    done = subprocess.run(command + options, env=environment(home),
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    return done.returncode, done.stdout + done.stderr


def git(home, *arguments):
    return subprocess.run(["git", "config", "--file", str(home / ".gitconfig"), *arguments], env=environment(home),
                          capture_output=True, text=True).stdout.strip()


def install(home):
    done = subprocess.run([sys.executable, str(ROOT / "lib/apply_targets.py"), "--root", str(ROOT), "--scope", "user",
                           "--home", str(home)], env=environment(home), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    check(done.returncode == 0, "the test installation completes", done.stdout[-300:])
    hooks, template = home / ".git-hooks", home / ".git-template" / "hooks"
    hooks.mkdir()
    template.mkdir(parents=True)
    hook = (ROOT / "hooks/pre-commit").read_bytes().replace(b"\r", b"")
    (hooks / "pre-commit").write_bytes(hook)
    (template / "pre-commit").write_bytes(hook)
    shutil.copy(ROOT / "scripts/scan/agent_shield_scan.py", hooks / "agent-shield-scan.py")
    (hooks / "last-scan.json").write_text("{}")
    git(home, "core.hooksPath", str(hooks))
    git(home, "init.templateDir", str(template.parent))


def user_files(folder):
    home = Path(folder).resolve() / "home"
    (home / ".codex").mkdir(parents=True)
    (home / ".claude").mkdir()
    mine = "# My rules\r\n\r\nWrite in English. \u00e9\r\n".encode("utf-8")
    (home / ".codex/AGENTS.md").write_bytes(mine)
    settings = home / ".claude/settings.json"
    settings.write_text(json.dumps({"permissions": {"deny": ["Read(mine)"]}, "model": "mine"}))
    git(home, "user.name", "Someone")
    install(home)
    (home / ".git-hooks/old-version").mkdir()
    (home / ".git-hooks/old-version/rules.yml").write_text("old")
    installed = tree(home)

    code, output = run(home)
    check(code == 0 and "status=plan" in output and tree(home) == installed, "the plan changes nothing", output[-300:])
    code, output = run(home, "--show-rules")
    check("permissions.deny: Read(**/.env)" in output and "Read(mine)" not in output,
          "--show-rules lists our rules and not the user's", output[-300:])

    code, output = run(home, "--apply")
    left = tree(home)
    check(code == 0 and "status=removed" in output and "failed=0" in output, "the removal completes", output[-400:])
    check(left.get(".codex/AGENTS.md", b"").replace(b"\r", b"").rstrip() == mine.replace(b"\r", b"").rstrip(),
          "the user's text in AGENTS.md stays, and our block is gone", left.get(".codex/AGENTS.md"))
    check(left.get(".claude/settings.json") == installed[".claude/settings.json"], "the merged settings do not change")
    expected = {n for n in installed if n.endswith((".json", ".bak")) and not n.startswith(".git")}
    expected |= {".gitconfig", ".codex/AGENTS.md", ".git-hooks/old-version/rules.yml"}
    check(set(left) == expected, "every other AgentShield file is gone", sorted(set(left) ^ expected))
    check(not git(home, "core.hooksPath") and not git(home, "init.templateDir") and
          git(home, "user.name") == "Someone", "only our Git settings are gone")
    check((home / ".git-hooks/old-version/rules.yml").exists(), "a folder that is not ours stays, and does not keep the hook setting")
    shutil.rmtree(home / ".git-hooks/old-version")
    (home / ".git-hooks").rmdir()
    check(not (home / ".git-template").exists(), "the empty template folder is gone")
    left = tree(home)
    code, output = run(home, "--apply")
    check(code == 0 and "planned=0" in output and tree(home) == left, "a second run finds nothing to remove", output[-300:])


def changed_files(folder):
    home = Path(folder).resolve() / "home"
    home.mkdir()
    install(home)
    note = home / ".codex/security-review-playbook.md"
    note.write_text("my notes")
    (home / ".git-hooks/pre-push").write_text("#!/bin/sh\n")
    broken = home / ".gemini/GEMINI.md"
    marker = b"<!-- security-team-block -->"
    broken.write_bytes(broken.read_bytes().replace(marker, b"", 1))
    outside = home / "outside.md"
    if not WINDOWS:
        linked = home / ".gemini/vendor-antigravity.md"
        shutil.move(str(linked), str(outside))
        linked.symlink_to(outside)
    kept = broken.read_bytes()
    code, output = run(home, "--apply")
    check(code == 0 and note.read_text() == "my notes", "a file that the user changed stays", output[-300:])
    check((home / ".git-hooks/pre-push").exists() and git(home, "core.hooksPath") and
          not (home / ".git-hooks/pre-commit").exists(), "the hook setting stays while the user has another hook")
    check(broken.read_bytes() == kept, "a file with a damaged block does not change")
    if not WINDOWS:
        check(outside.exists() and (home / ".gemini/vendor-antigravity.md").is_symlink(), "a link is not followed or removed")


def machine_files(folder):
    """Every profile, with and without the optional template, comes off completely."""
    folder, os_key = Path(folder).resolve(), engine.current_os()
    expand, admin = engine.expand, engine.is_admin

    def moved(template, home, key):
        path = expand(template, home, key)
        return str(folder / Path(path).relative_to(Path(path).anchor))
    engine.expand, engine.is_admin = moved, lambda: True
    try:
        for profile in engine.PROFILES:
            for selected in uninstall.OPTIONAL_SELECTORS:
                engine.PROFILE = profile
                engine.SELECTED = set(selected)
                for target in engine.load_all_targets(str(ROOT)):
                    if target["scope"] == "machine":
                        engine.apply_target(target, str(ROOT), "", os_key, False)
                written = len(tree(folder))
                report = uninstall.Report(True)
                uninstall.uninstall_targets(str(ROOT), "machine", "", os_key, report, False)
                left = [n for n in tree(folder) if not n.endswith(".bak")]
                check(written and not left and not report.failed,
                      "machine rules, %s, %d selector(s): all removed" % (profile, len(selected)), left)
        engine.PROFILE = "balanced"
        for target in engine.load_all_targets(str(ROOT)):
            if target["id"] == "claude-managed":
                engine.apply_target(target, str(ROOT), "", os_key, False)
        settings = next(folder.rglob("managed-settings.json"))
        settings.write_text("{}")
        uninstall.uninstall_targets(str(ROOT), "machine", "", os_key, uninstall.Report(True), False)
        check(settings.exists() and (settings.parent / "statusline-security.py").exists(),
              "changed managed settings stay, with the status line that they use")
    finally:
        engine.expand, engine.is_admin = expand, admin


def main():
    for part in (user_files, changed_files, machine_files):
        with tempfile.TemporaryDirectory() as folder:
            part(folder)
    if not WINDOWS and os.geteuid() != 0:
        real = os.geteuid
        os.geteuid = lambda: 0
        sys.argv = ["uninstall.py", "--apply", "--home", str(Path.home())]
        try:
            check(uninstall.main() == 2, "root refuses to change the folder of another user")
        finally:
            os.geteuid = real
    print("UNINSTALL: DONE fail=%d" % failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
