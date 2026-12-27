"""Checks the built ZIP archives and, with --install, dry-runs the installer from one.

Usage: python tests/package-layout.py <dist folder> [--install]
Build first with scripts/windows/build-package.ps1 -IncludeShell -IncludeFalconTemplates.

Tests from a source checkout cannot see a broken archive: entry names with a
backslash gave a ZIP that installed on Windows and not on Linux.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

APPLY_SCRIPTS = ("AgentShield-Apply-Windows.ps1", "AgentShield-Apply-Unix.sh")
failures = 0


def check(condition, label, detail=""):
    global failures
    failures += not condition
    print("  [%s] %s%s" % ("OK  " if condition else "FAIL", label, "  --  %s" % detail if detail else ""))


def check_archive(path):
    with zipfile.ZipFile(path) as archive:
        # orig_filename is the stored name; zipfile rewrites filename on Windows.
        names = [info.orig_filename for info in archive.infolist()]
        bad = [n for n in names if "\\" in n or n.startswith("/") or ".." in n.split("/")]
        check(not bad, "%s: every entry name is a relative path with /" % path.name, bad[:3] or len(names))
        check(len(names) == len(set(names)), "%s: no entry is repeated" % path.name)
        if bad:
            return
        listed = {}
        for line in archive.read("MANIFEST.txt").decode("utf-8").splitlines():
            if line and not line.startswith("#"):
                digest, name = line.split("  ", 1)
                listed[name] = digest
        check(set(listed) == set(names) - {"MANIFEST.txt"}, "%s: the manifest lists every file" % path.name,
              sorted(set(listed) ^ (set(names) - {"MANIFEST.txt"}))[:3] or "")
        wrong = [n for n, d in listed.items() if n in names and hashlib.sha256(archive.read(n)).hexdigest() != d]
        check(not wrong, "%s: the manifest hashes match" % path.name, wrong[:3] or "")


def check_embedded_hash(package, integrations):
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    with zipfile.ZipFile(integrations) as archive:
        for script in APPLY_SCRIPTS:
            name = next((n for n in archive.namelist() if n.endswith("/" + script)), None)
            check(name is not None and digest in archive.read(name).decode("utf-8"),
                  "%s embeds the hash of %s" % (script, package.name))


def check_install(package):
    with tempfile.TemporaryDirectory() as folder:
        with zipfile.ZipFile(package) as archive:
            archive.extractall(folder)
        if os.name == "nt":
            command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "install.ps1",
                       "-DryRun", "-SkipTools", "-SkipVSCode"]
        else:
            command = ["bash", "install.sh", "--dry-run", "--skip-tools", "--skip-vscode"]
        run = subprocess.run(command, cwd=folder, capture_output=True, text=True, errors="replace", timeout=120)
        result = [l for l in run.stdout.splitlines() if "AGENTSHIELD: RESULT" in l]
        good = run.returncode == 0 and bool(result) and "status=success" in result[-1] and "dry_run=1" in result[-1]
        check(good, "the installer runs from the extracted ZIP",
              "" if good else "rc=%d %s" % (run.returncode, (run.stdout + run.stderr)[-400:]))


def main():
    dist = Path(sys.argv[1])
    package, integrations = dist / "agent-shield.zip", dist / "agent-shield-integrations.zip"
    check_archive(package)
    check_archive(integrations)
    check_embedded_hash(package, integrations)
    if "--install" in sys.argv[2:]:
        check_install(package)
    print("PACKAGE-LAYOUT: DONE fail=%d" % failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
