"""Test native install/deploy CLI selector forwarding at the engine preflight."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


# The simulated engine records its input and rejects preflight, before user
# discovery and deployment. No machine or user target can be applied.
PS_ENGINE = """param([string]$Root, [string]$Scope, [string[]]$Only, [switch]$DryRun)
if ($Scope -ne 'machine' -or -not $DryRun) { exit 1 }
[IO.File]::AppendAllText((Join-Path $Root 'selection.txt'), ($Only -join ',') + [Environment]::NewLine)
exit 2
"""
PY_ENGINE = """import sys
from pathlib import Path
args = sys.argv[1:]
if '--dry-run' not in args or args[args.index('--scope') + 1] != 'machine':
    sys.exit(1)
root = Path(args[args.index('--root') + 1])
with (root / 'selection.txt').open('a', encoding='ascii') as record:
    print(args[args.index('--only') + 1], file=record)
sys.exit(2)
"""


def prepare(repo, root, windows):
    platform = "windows" if windows else "unix"
    ext = "ps1" if windows else "sh"
    for runner in ("install", "deploy"):
        script = f"{runner}.{ext}"
        shutil.copyfile(repo / "scripts" / platform / script, root / script)
    (root / "targets").mkdir()
    for name in ("policy/core-guidelines.md", "policy/policy.json", "policy/tools.json",
                 "hooks/pre-commit", "scripts/scan/agent_shield_scan.py",
                 "lib/SecurityTools.ps1",
                 "lib/CodexSandboxProfile.ps1", "lib/rollback_receipt.py"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    (root / "lib/ApplyTargets.ps1").write_text(PS_ENGINE, encoding="ascii")
    (root / "lib/apply_targets.py").write_text(PY_ENGINE, encoding="ascii")
    (root / "lib/security-tools.sh").write_bytes(b"ensure_codex_sandbox_prereqs_unix() { return 0; }\n")


def check(root, runner, shell, windows, args, expected):
    marker = root / "selection.txt"
    marker.unlink(missing_ok=True)
    if windows:
        cmd = [shell, "-NoProfile", "-NonInteractive", "-File", f"./{runner}.ps1",
               "-DryRun", "-SkipTools", "-SkipVSCode"]
        if runner == "deploy":
            cmd.extend(["-LogPath", str(root / "deploy.log")])

    else:
        cmd = [shell, f"./{runner}.sh", "--dry-run", "--skip-tools", "--skip-vscode"]
    cmd.extend(args)

    def snapshot():
        return {p.relative_to(root): p.read_bytes() if p.is_file() else None
                for p in root.rglob("*")}

    before = snapshot() if expected is None else None
    env = os.environ.copy()
    env.pop("SUDO_USER", None)
    profile = root.parent / "profile"
    profile.mkdir(exist_ok=True)
    env.update(HOME=str(profile), USERPROFILE=str(profile), APPDATA=str(profile),
               PATH=str(Path(sys.executable).parent) + os.pathsep + env["PATH"])
    result = subprocess.run(cmd, cwd=root, env=env, capture_output=True, timeout=45)
    actual = marker.read_text(encoding="ascii").splitlines() if marker.exists() else []
    if expected is None:
        if result.returncode == 0 or actual or snapshot() != before:
            raise AssertionError(f"{runner} {args}: invalid input reached preflight or wrote files")
        print(f"PASS {runner} {args}: rejected before preflight")
        return
    if result.returncode != 2 or not actual or any(value != expected for value in actual):
        raise AssertionError(f"{runner} {args!r}: exit={result.returncode}, selector={actual!r}, "
                             f"expected exit=2 and selector={expected!r}")
    print(f"PASS {runner} {args or '(omitted)'} -> {expected}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    repo = parser.parse_args().repo.resolve()
    windows = os.name == "nt"
    shell = (shutil.which("pwsh") or shutil.which("powershell")) if windows else shutil.which("bash")
    if not shell:
        raise SystemExit("ENVIRONMENT_BLOCKED: native shell unavailable")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "package"
        root.mkdir()
        prepare(repo, root, windows)
        for runner in ("install", "deploy"):
            template = "-McpTemplate" if windows else "--mcp-template"
            only = "-Only" if windows else "--only"
            cases = [
                ([], "all"),
                ([template, "none"], "all"),
                ([template, "code-quality"], "all,template-code-quality"),
                ([template], None),
                ([template, "unknown"], None),
                ([template, "code-quality", only, "codex"], None),
            ]
            if not windows:
                cases.extend([(["--mcp-template=code-quality"], "all,template-code-quality"),
                              (["--mcp-template="], None)])
            for args, expected in cases:
                check(root, runner, shell, windows, args, expected)
