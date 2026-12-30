"""Checks the built ZIP archives and, with --install, dry-runs the installer from one
and from the get.sh or get.ps1 file beside it. It then runs the Falcon scripts with a
harmless package, in a staging folder that another user prepared.

Usage: python tests/package-layout.py <dist folder> [--install]
Build first with scripts/windows/build-package.ps1 -IncludeShell -IncludeFalconTemplates.

Tests from a source checkout cannot see a broken archive: entry names with a
backslash gave a ZIP that installed on Windows and not on Linux.
"""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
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
        run = subprocess.run([sys.executable, str(ROOT / "tests/uninstall.py"), "--root", folder],
                             capture_output=True, text=True, errors="replace", timeout=600)
        check(run.returncode == 0 and "UNINSTALL: DONE fail=0" in run.stdout,
              "the uninstaller of the extracted ZIP removes only the AgentShield files",
              "" if run.returncode == 0 else (run.stdout + run.stderr)[-1500:])


def run_get(package, script, folder, *arguments):
    """Runs get.sh or get.ps1 with a downloader that copies `package`. No network."""
    folder = Path(folder)
    temp = folder / "temp"
    temp.mkdir()
    env = dict(os.environ, AS_TEST_PACKAGE=str(package), AS_TEST_LOG=str(folder / "url.txt"),
               TMPDIR=str(temp), TEMP=str(temp), TMP=str(temp))
    options = dict(env=env, cwd=str(folder), capture_output=True, timeout=120)
    if script.suffix == ".sh":
        stub = folder / "bin" / "curl"
        stub.parent.mkdir()
        stub.write_text('#!/bin/sh\nfor a; do last=$a; [ "$prev" = -o ] && out=$a; prev=$a; done\n'
                        'echo "$last" > "$AS_TEST_LOG"\ncp "$AS_TEST_PACKAGE" "$out"\n', newline="\n")
        stub.chmod(0o755)
        env["PATH"] = str(stub.parent) + os.pathsep + env["PATH"]
        run = subprocess.run(["bash", "-s", "--"] + list(arguments), input=script.read_bytes(), **options)
    else:
        wrapper = folder / "run.ps1"
        wrapper.write_text(
            "function Invoke-WebRequest { param($Uri, $OutFile, [switch]$UseBasicParsing)\n"
            "  [IO.File]::WriteAllText($env:AS_TEST_LOG, $Uri); [IO.File]::Copy($env:AS_TEST_PACKAGE, $OutFile) }\n"
            "$code = [IO.File]::ReadAllText('%s')\n"
            "try { & ([scriptblock]::Create($code)) %s } catch { Write-Host $_; exit 1 }\n"
            % (str(script).replace("'", "''"), " ".join(arguments)))
        run = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(wrapper)],
                             **options)
    output = (run.stdout + run.stderr).decode("utf-8", "replace")
    log = folder / "url.txt"
    url = log.read_text().strip() if log.exists() else ""
    return run.returncode, output, url, [p.name for p in temp.iterdir() if p.name.startswith("agentshield")]


def check_get(dist, package):
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    version = re.search(r"(?m)^## (\d+\.\d+\.\d+) - ", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")).group(1)
    for name in ("get.sh", "get.ps1"):
        text = (dist / name).read_text(encoding="utf-8") if (dist / name).exists() else ""
        check("'%s'" % digest in text and "'%s'" % version in text and "<AGENTSHIELD_" not in text,
              "%s holds version %s and the hash of %s" % (name, version, package.name))
    windows = os.name == "nt"
    script = dist / ("get.ps1" if windows else "get.sh")
    preview = ["-DryRun", "-SkipTools", "-SkipVSCode", "-Only", "claude,codex"] if windows else \
        ["--dry-run", "--skip-tools", "--skip-vscode", "--only", "claude,codex"]
    with tempfile.TemporaryDirectory() as folder:
        code, output, url, left = run_get(package, script, folder, *preview)
        good = code == 0 and "status=success" in output and "dry_run=1" in output
        check(good, "%s verifies the package and passes the options to the installer" % script.name,
              "" if good else "rc=%d %s" % (code, output[-400:]))
        check(url.endswith("/releases/download/v%s/agent-shield.zip" % version) and url.startswith("https://github.com/"),
              "%s downloads the package of its own version" % script.name, url)
        check(not left, "%s removes its temporary folder" % script.name, left or "")
    with tempfile.TemporaryDirectory() as folder:
        changed = Path(folder) / "changed.zip"
        changed.write_bytes(package.read_bytes() + b"x")
        code, output, _, left = run_get(changed, script, folder, *preview)
        check(code != 0 and "SHA-256 does not match" in output and "AGENTSHIELD: RESULT" not in output and not left,
              "%s refuses a changed package and runs nothing" % script.name)
    with tempfile.TemporaryDirectory() as folder:
        source = ROOT / ("scripts/windows/get.ps1" if windows else "scripts/unix/get.sh")
        code, output, url, _ = run_get(package, source, folder, *preview)
        check(code != 0 and "no release data" in output and not url,
              "the repository copy of %s refuses to run" % script.name)
    if not windows:
        with tempfile.TemporaryDirectory() as folder:
            half = Path(folder) / "half.sh"
            half.write_bytes(script.read_bytes().rsplit(b'main "$@"', 1)[0])
            _, _, url, _ = run_get(package, half, folder, *preview)
            check(not url, "a get.sh that stops halfway runs nothing")


def falcon_package(path, label):
    """A package whose detector only records where it ran, and says it is compliant."""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Test-AgentShieldManaged.sh",
                         'd="$(cd "$(dirname "$0")" && pwd)"\n'
                         'printf "%%s\\n" %s "$d" "$(ls -ld "$(dirname "$d")" | cut -c1-10)" > "$AS_TEST_LOG"\n'
                         "python3 -c pass\n"
                         "echo '{\"compliant\": true}'\n" % label)
        archive.writestr("Test-AgentShieldManaged.ps1",
                         "$acl = [IO.Directory]::GetAccessControl((Split-Path $PSScriptRoot)).Sddl\n"
                         "[IO.File]::WriteAllLines($env:AS_TEST_LOG, [string[]]@('%s', $PSScriptRoot, $acl))\n"
                         "'{\"compliant\": true}'\n" % label)


def check_falcon():
    """Repeats an attack on the staging folder: a prepared folder and a ZIP changed after its check."""
    windows = os.name == "nt"
    if windows:
        import ctypes
        if not ctypes.windll.shell32.IsUserAnAdmin():
            print("  [SKIP] Falcon staging: needs an elevated session, as the script gives the folder to Administrators")
            return
    suffix, shared = ("Windows.ps1", "C:\\Windows\\Temp") if windows else ("Unix.sh", "/var/tmp")
    # The script passes this point only after the hash check and before the extraction.
    anchor = "    Add-Type -AssemblyName System.IO.Compression.FileSystem\n" if windows \
        else "    if command -v unzip >/dev/null 2>&1; then unzip"
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder).resolve()
        base, log = folder / "shared", folder / "ran.txt"
        base.mkdir()
        falcon_package(base / "agent-shield.zip", "GOOD")
        falcon_package(folder / "other.zip", "CHANGED")
        prepared = base / "agent-shield"
        prepared.mkdir()
        (prepared / "mine.txt").write_text("mine")

        # A program folder that a normal user can write to, as Homebrew makes it.
        programs, marker = folder / "programs", folder / "replaced.txt"
        programs.mkdir()
        programs.chmod(0o777)
        fake = programs / "python3"
        fake.write_text('#!/bin/sh\necho ran > "%s"\nexec "%s" "$@"\n' % (marker, sys.executable), newline="\n")
        fake.chmod(0o755)

        def run(name, change=lambda text: text):
            source = ROOT / "integrations/falcon-rtr/rtr-scripts" / ("AgentShield-%s-%s" % (name, suffix))
            script = folder / source.name
            text = source.read_text(encoding="utf-8").replace("'%s'" % shared, "'%s'" % base) \
                .replace("/opt/homebrew/bin", str(programs))
            script.write_text(change(text), encoding="utf-8", newline="\n")
            command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"] if windows else ["bash"]
            done = subprocess.run(command + [str(script)], env=dict(os.environ, AS_TEST_LOG=str(log)),
                                  capture_output=True, text=True, errors="replace", timeout=120)
            return done.stdout + done.stderr

        def attack(text):
            digest = hashlib.sha256((base / "agent-shield.zip").read_bytes()).hexdigest()
            swap = "Copy-Item -LiteralPath '%s' -Destination $zip -Force\n" if windows else "cp '%s' \"$ZIP\"\n"
            check(text.count(anchor) == 1, "Falcon staging: the test finds the point after the hash check")
            return text.replace("<AGENTSHIELD_PACKAGE_SHA256>", digest, 1) \
                .replace(anchor, swap % (folder / "other.zip") + anchor)

        output = run("Apply", attack)
        ran = log.read_text(encoding="utf-8").splitlines() if log.exists() else ["nothing", "", ""]
        good = '"outcome":"already_compliant"' in output and '"cleanup_ok":true' in output
        check(good, "Falcon staging: the apply script completes", "" if good else output[-400:])
        check(ran[0] == "GOOD", "Falcon staging: a ZIP changed after the hash check does not run", ran[0])
        check(ran[1] and Path(ran[1]) != prepared, "Falcon staging: nothing runs from a folder that existed before", ran[1])
        if windows:
            private = set(re.findall(r";;;([^)]+)\)", ran[2])) == {"SY", "BA"} and "D:P" in ran[2]
        else:
            private = ran[2] == "drwx------"
        check(private, "Falcon staging: only the administrator can open the work folder", ran[2])
        if not windows:
            check(not marker.exists(), "Falcon staging: root runs no program from a folder that others can write to")
        left = sorted(p.name for p in base.iterdir())
        check(left == ["agent-shield"], "Falcon staging: the apply script removes its files and no others", left)

        stale = base / ("agentshield-" + "0" * 32 if windows else "agentshield.AbCd1234")
        stale.mkdir()
        (base / "agentshield-notes").mkdir()
        output = run("Cleanup")
        left = sorted(p.name for p in base.iterdir())
        check('"cleanup_ok":true' in output and stale.name not in left and "agentshield-notes" in left,
              "Falcon staging: the cleanup script removes an old work folder", output[-200:])


def main():
    dist = Path(sys.argv[1])
    package, integrations = dist / "agent-shield.zip", dist / "agent-shield-integrations.zip"
    check_archive(package)
    check_archive(integrations)
    check_embedded_hash(package, integrations)
    if "--install" in sys.argv[2:]:
        check_install(package)
        check_get(dist.resolve(), package.resolve())
        check_falcon()
    print("PACKAGE-LAYOUT: DONE fail=%d" % failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
