"""Exercise MCP opt-in selection against real manifests and synthetic user files."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


SERVER = {"command": "semgrep", "args": ["mcp"], "env": {"SEMGREP_RULES": "p/default"}}
DESTINATIONS = {
    "claude-code-quality": ".claude.json",
    "antigravity-code-quality": ".gemini/config/mcp_config.json",
    "claude-desktop-code-quality": "AppData/Roaming/Claude/claude_desktop_config.json",
}


def prepare(repo, fixture):
    targets = fixture / "targets"
    targets.mkdir(parents=True)
    for target in DESTINATIONS:
        shutil.copyfile(repo / "targets" / (target + ".json"), targets / (target + ".json"))
    # A successful default run must still apply an ordinary user target.
    baseline = {
        "id": "baseline", "label": "Fixture marker", "scope": "user",
        "tool": "fixture", "selectors": ["baseline"], "requires_admin": False,
        "enforcement": {"windows": "advisory", "linux": "advisory"},
        "files": [{"strategy": "overwrite", "format": "json", "payload": {"active": True},
                   "dest": {os: "${HOME}/baseline.json" for os in ("windows", "linux")}}],
    }
    (targets / "baseline.json").write_text(json.dumps(baseline), encoding="ascii")


def run_case(repo, fixture, home, engine, platform, selection, ps):
    original = {"theme": "fixture", "mcpServers": {"existing": {"command": "fixture-only"}}}
    for dest in DESTINATIONS.values():
        path = home / dest
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(original), encoding="ascii")

    if engine == "python":
        command = [sys.executable, "-B", str(repo / "lib/apply_targets.py"), "--root", str(fixture),
                   "--scope", "user", "--home", str(home), "--os", platform]
        option = "--only"
    else:
        command = [ps, "-NoProfile", "-File", str(repo / "lib/ApplyTargets.ps1"),
                   "-Root", str(fixture), "-Scope", "user", "-TargetHome", str(home), "-OsKey", platform]
        option = "-Only"
    if selection is not None:
        command += [option, selection]
    def invoke(args):
        result = subprocess.run(args, capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, (engine, platform, selection, result.returncode,
                                        (result.stdout + result.stderr)[-800:])

    def snapshot():
        return {p.relative_to(home): p.read_bytes() if p.is_file() else None
                for p in home.rglob("*")}

    before = snapshot()
    invoke(command + (["--dry-run"] if engine == "python" else ["-DryRun"]))
    assert snapshot() == before, (engine, platform, selection, "dry-run wrote files")
    invoke(command)
    verify(home, original, engine, platform, selection)
    invoke(command)
    verify(home, original, engine, platform, selection)
    print(f"PASS {engine} {platform} {selection!r}: dry-run, apply, reapply")


def verify(home, original, engine, platform, selection):
    assert json.loads((home / "baseline.json").read_text(encoding="utf-8-sig")) == {"active": True}
    for target, dest in DESTINATIONS.items():
        expected = json.loads(json.dumps(original))
        if selection == "all,template-code-quality" and (platform == "windows" or target != "claude-desktop-code-quality"):
            expected["mcpServers"]["semgrep"] = SERVER
        actual = json.loads((home / dest).read_text(encoding="utf-8-sig"))
        assert actual == expected, (engine, platform, selection, target)



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    repo = parser.parse_args().repo.resolve()
    ps = shutil.which("pwsh") or shutil.which("powershell")
    if not ps:
        raise SystemExit("ENVIRONMENT_BLOCKED: PowerShell required for parity")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        fixture = root / "fixture"
        prepare(repo, fixture)
        # The Windows layout needs a Windows host; the CI Windows job covers it.
        platforms = ("windows", "linux") if os.name == "nt" else ("linux",)
        for engine in ("python", "powershell"):
            for platform in platforms:
                for selection in (None, "all", ", ,", "all,template-code-quality"):
                    home = root / engine / platform / (selection or "omitted")
                    run_case(repo, fixture, home, engine, platform, selection, ps)
