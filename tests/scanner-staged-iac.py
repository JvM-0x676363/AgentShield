#!/usr/bin/env python3
"""Check that a staged scan reports Trivy config findings only for staged IaC.

Builds disposable Git repositories around the synthetic insecure Terraform
fixture and runs the shared scanner engine in --staged mode. Requires git and
trivy on PATH; without them the suite reports ENVIRONMENT_BLOCKED and exits 2.

Usage:  python tests/scanner-staged-iac.py
Output: stable final status line, exit 0/1/2.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "scripts" / "scan" / "agent_shield_scan.py"
INSECURE_TF = (ROOT / "benchmarks" / "agent-security" / "fixtures" / "main.tf").read_bytes()
BENIGN_JSON = b'{"name": "fixture", "enabled": true}\n'
BENIGN_TF = b'variable "region" {\n  type    = string\n  default = "us-east-1"\n}\n'

_ok = 0
_fail = 0


def chk(passed, label, detail=""):
    global _ok, _fail
    if passed:
        _ok += 1
        print("  [OK  ] " + label)
    else:
        _fail += 1
        print("  [FAIL] " + label + ("  --  " + str(detail) if detail else ""))


def git(repo, *args):
    # An empty hooks directory keeps any globally installed hook out of fixtures.
    subprocess.run(
        ["git", "-c", "core.hooksPath=" + str(repo / ".nohooks"),
         "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        cwd=str(repo), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def new_repo(base, name):
    repo = base / name
    repo.mkdir()
    (repo / ".nohooks").mkdir()
    git(repo, "init", "-q")
    (repo / ".gitignore").write_bytes(b".nohooks/\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "init")
    return repo


def trivy_detail(repo):
    completed = subprocess.run(
        [sys.executable, "-I", str(ENGINE), "--path", str(repo), "--staged", "--output-mode", "Json"],
        cwd=str(repo), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
    )
    payload = json.loads(completed.stdout.decode("utf-8").strip().splitlines()[-1])
    return next(item for item in payload["scanners"] if item["scanner"] == "trivy")


def main():
    missing = [tool for tool in ("git", "trivy") if not shutil.which(tool)]
    if missing:
        print("SCANNER-STAGED-IAC: ENVIRONMENT_BLOCKED missing=" + ",".join(missing))
        return 2

    base = Path(tempfile.mkdtemp(prefix="agentshield-staged-iac-",
                                 dir=os.environ.get("AGENTSHIELD_TEST_TMPDIR")))
    try:
        # 1. A committed insecure file must not taint an unrelated staged change.
        repo = new_repo(base, "committed-insecure")
        (repo / "main.tf").write_bytes(INSECURE_TF)
        git(repo, "add", "main.tf")
        git(repo, "commit", "-q", "-m", "fixture")
        (repo / "settings.json").write_bytes(BENIGN_JSON)
        git(repo, "add", "settings.json")
        item = trivy_detail(repo)
        chk(item.get("detail") == "config=clean",
            "committed insecure .tf is ignored when an unrelated .json is staged", item)

        # 2. A staged insecure file is still reported.
        repo = new_repo(base, "staged-insecure")
        (repo / "main.tf").write_bytes(INSECURE_TF)
        git(repo, "add", "main.tf")
        item = trivy_detail(repo)
        chk(item.get("status") == "findings" and item.get("detail") == "config=findings",
            "staged insecure .tf is reported", item)

        # 3. The index is scanned, not the working tree.
        repo = new_repo(base, "index-vs-worktree")
        (repo / "main.tf").write_bytes(BENIGN_TF)
        git(repo, "add", "main.tf")
        (repo / "main.tf").write_bytes(INSECURE_TF)
        item = trivy_detail(repo)
        chk(item.get("detail") == "config=clean",
            "unstaged insecure edit is not reported; staged content is clean", item)

        repo = new_repo(base, "worktree-vs-index")
        (repo / "main.tf").write_bytes(INSECURE_TF)
        git(repo, "add", "main.tf")
        (repo / "main.tf").write_bytes(BENIGN_TF)
        item = trivy_detail(repo)
        chk(item.get("detail") == "config=findings",
            "staged insecure content is reported after a benign unstaged edit", item)

        # 4. Nested paths keep their directory under the export.
        repo = new_repo(base, "nested")
        (repo / "infra" / "net").mkdir(parents=True)
        (repo / "infra" / "net" / "sg.tf").write_bytes(INSECURE_TF)
        git(repo, "add", "infra/net/sg.tf")
        item = trivy_detail(repo)
        chk(item.get("detail") == "config=findings", "staged insecure .tf in a subdirectory is reported", item)

        # 5. No IaC staged: Trivy config does not run.
        repo = new_repo(base, "no-iac")
        (repo / "notes.md").write_bytes(b"# notes\n")
        git(repo, "add", "notes.md")
        item = trivy_detail(repo)
        chk(item.get("status") == "not_applicable", "no staged IaC means not_applicable", item)
    finally:
        shutil.rmtree(str(base), ignore_errors=True)

    print("SCANNER-STAGED-IAC: DONE ok=%d fail=%d" % (_ok, _fail))
    return 0 if _fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
