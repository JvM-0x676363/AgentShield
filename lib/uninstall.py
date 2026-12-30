#!/usr/bin/env python3
"""
Removes what the AgentShield installer wrote. It shows a plan by default.

One program serves Windows, Linux and macOS, and it reads the same manifests as
the installer. It deletes a file only when the bytes equal what this version of
AgentShield writes. Rules that the installer merged into a settings file stay
there, because they carry no mark that tells them from the user's own rules.

Run it as the user for the files in the user folder. Run it with --managed, as
administrator, for the machine files. The two never mix: root does not change a
folder that a normal user controls.

Exit codes:
    0  plan shown, or everything planned was removed
    1  at least one removal failed
    2  usage error, or the wrong account for this scope
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

import apply_targets as engine

OPTIONAL_SELECTORS = ({"all"}, {"all", "template-code-quality"})
STATUS_LINE = "statusline-security.py"
SETTINGS = "managed-settings.json"
NOT_OURS = "someone changed it, or another AgentShield version installed it"


class Report:
    def __init__(self, apply):
        self.apply = apply
        self.removed = self.kept = self.failed = 0

    def remove(self, what, action):
        """Runs action when applying. A failure is counted and does not stop the rest."""
        if self.apply:
            try:
                action()
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.failed += 1
                print(f"  [FAILED]  {what}: {exc}")
                return False
        self.removed += 1
        print(f"  [{'REMOVED' if self.apply else 'REMOVE'}]  {what}")
        return True

    def keep(self, what, reason):
        self.kept += 1
        print(f"  [KEEP]    {what}: {reason}")


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def replace_file(path, content):
    """Replaces the file in one step and keeps its mode, so a failure leaves the old one."""
    descriptor, temporary = tempfile.mkstemp(prefix=".agentshield-", dir=os.path.dirname(path))
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
        shutil.copymode(path, temporary)
        os.replace(temporary, path)
    except OSError:
        os.unlink(temporary)
        raise


def remove_empty_folder(path):
    try:
        os.rmdir(path)
    except OSError:
        pass


def variants(spec, home, os_key):
    """The spec as each deployment profile writes it."""
    base = engine.apply_payload_by_os(spec, home, os_key)
    for profile in engine.PROFILES:
        item = engine.apply_profile_patch(base, profile)
        item = engine.apply_command_regex_by_os(item, os_key)
        yield engine.apply_home_path_rules_by_os(item, os_key, home)


def installed_contents(spec, root, home, os_key):
    return {engine.overwrite_content(item, root, selected).encode("utf-8")
            for item in variants(spec, home, os_key) for selected in OPTIONAL_SELECTORS}


def without_block(data, marker):
    """The file without our marked block, or None when the block is not complete."""
    first = data.find(marker)
    second = data.find(marker, first + len(marker))
    if second < 0:
        return None
    before, after = data[:first], data[second + len(marker):].lstrip(b"\r\n")
    if not after:
        # The installer put one empty line between the user's text and the block.
        for ending in (b"\r\n", b"\n"):
            if before.endswith(ending * 2):
                before = before[:-len(ending)]
                break
    return before + after


def shared_entries(spec, data, home, os_key):
    """Names of the entries in a merged JSON file that equal ours, whoever wrote them."""
    found = []
    parent = spec.get("list_parent")
    for item in variants(spec, home, os_key):
        payload = item["payload"]
        if spec["strategy"] == "merge-permission-lists":
            block = data.get(parent)
            block = block if isinstance(block, dict) else {}
            for name in spec["lists"]:
                present = block.get(name)
                for rule in payload[parent].get(name, []):
                    if isinstance(present, list) and rule in present:
                        found.append(f"{parent}.{name}: {rule}")
        elif spec["strategy"] == "merge-mcp":
            key = spec.get("mcp_key", "mcpServers")
            servers = data.get(key)
            found += [f"{key}: {name}" for name, value in payload[key].items()
                      if isinstance(servers, dict) and servers.get(name) == value]
        else:
            found += [name for name, value in payload.items() if name in data and data[name] == value]
    return list(dict.fromkeys(found))


def uninstall_targets(root, scope, home, os_key, report, show_rules):
    folders, seen, kept_names = [], set(), set()
    shared = {}
    for target in engine.load_all_targets(root):
        if target["scope"] != scope:
            continue
        for spec in target["files"]:
            if os_key not in spec["dest"] or spec["strategy"] == "remove":
                continue
            path = engine.expand(spec["dest"][os_key], home, os_key)
            if not os.path.lexists(path):
                continue
            strategy = spec["strategy"]
            if strategy.startswith("merge-"):
                try:
                    data, ok = engine.load_json_tolerant(path, True)
                except (engine.TargetError, UnicodeDecodeError):
                    data, ok = None, False
                if ok and isinstance(data, dict):
                    shared.setdefault(path, []).extend(shared_entries(spec, data, home, os_key))
                else:
                    shared.setdefault(path, None)
                continue
            if path in seen:
                continue
            seen.add(path)
            if os.path.islink(path) or not os.path.isfile(path):
                kept_names.add(os.path.basename(path))
                report.keep(path, "it is not a regular file")
                continue
            try:
                current = read_bytes(path)
            except OSError as exc:
                report.failed += 1
                print(f"  [FAILED]  {path}: {exc}")
                continue
            if strategy == "md-block":
                marker = spec["marker"].encode("utf-8")
                if marker not in current:
                    continue
                rest = without_block(current, marker)
                if rest is None:
                    report.keep(path, "the AgentShield block has no end marker")
                elif rest.strip():
                    report.remove(f"{path} (only the AgentShield block)",
                                  lambda p=path, r=rest: replace_file(p, r))
                else:
                    report.remove(path, lambda p=path: os.remove(p))
            elif os.path.basename(path) == STATUS_LINE and SETTINGS in kept_names:
                report.keep(path, f"{SETTINGS} stays and uses it")
                continue
            elif current in installed_contents(spec, root, home, os_key):
                report.remove(path, lambda p=path: os.remove(p))
            else:
                kept_names.add(os.path.basename(path))
                report.keep(path, NOT_OURS)
                continue
            folders.append(os.path.dirname(path))
            if os.path.isfile(path + ".bak"):
                report.keep(path + ".bak", "the installer made this copy of an earlier file")
    for path, entries in shared.items():
        if entries is None:
            report.keep(path, "it cannot be read as JSON; look for AgentShield rules in it")
            continue
        entries = list(dict.fromkeys(entries))
        if entries:
            report.keep(path, f"AgentShield entries in this file: {len(entries)}. "
                              "Delete by hand those you do not want")
            if show_rules:
                for entry in entries:
                    print(f"              {entry}")
    if report.apply and scope == "machine":
        for folder in dict.fromkeys(folders):
            remove_empty_folder(folder)


def git_config(config, *arguments):
    environment = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    return subprocess.run(["git", "config", "--file", config, *arguments], env=environment,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)


def same_folder(value, folder, home):
    if value.startswith("~/"):
        value = os.path.join(home, value[2:])
    return os.path.normcase(os.path.normpath(value)) == os.path.normcase(os.path.normpath(folder))


def uninstall_git_hook(root, home, report):
    hooks, template = os.path.join(home, ".git-hooks"), os.path.join(home, ".git-template")
    config = os.path.join(home, ".gitconfig")

    def equals_source(path, source):
        return read_bytes(path).replace(b"\r", b"") == read_bytes(os.path.join(root, source)).replace(b"\r", b"")

    for key, folder, scripts, files in (
            ("core.hooksPath", hooks, hooks,
             (("pre-commit", "hooks/pre-commit"),
              ("agent-shield-scan.py", "scripts/scan/agent_shield_scan.py"), ("last-scan.json", None))),
            ("init.templateDir", template, os.path.join(template, "hooks"), (("pre-commit", "hooks/pre-commit"),))):
        ours = []
        for name, source in files:
            path = os.path.join(scripts, name)
            if not os.path.lexists(path):
                continue
            regular = os.path.isfile(path) and not os.path.islink(path)
            if regular and (source is None or equals_source(path, source)):
                ours.append(path)
            else:
                report.keep(path, NOT_OURS)
        # Another hook needs the Git setting. Git runs only the files at the top of a
        # hooks folder, but it copies the whole template folder. Ignore old copies.
        others = []
        for current, subfolders, names in os.walk(folder):
            subfolders[:] = [n for n in subfolders if n != "__pycache__"] if folder == template else []
            others += [n for n in names if os.path.join(current, n) not in ours and ".bak" not in n]
        value = None
        if os.path.isfile(config):
            try:
                answer = git_config(config, "--get", key)
                value = answer.stdout.rstrip("\r\n") if answer.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                report.keep(f"{config}: {key}", "Git did not run; check this setting by hand")
        if value is not None and same_folder(value, folder, home):
            if others:
                report.keep(f"{config}: {key}", f"{folder} has other files: {', '.join(sorted(others))}")
            else:
                def unset(name=key):
                    done = git_config(config, "--unset", name)
                    if done.returncode != 0:
                        raise ValueError(done.stderr.strip() or f"git config returned {done.returncode}")
                if not report.remove(f"{config}: {key}", unset):
                    continue
        for path in ours:
            report.remove(path, lambda p=path: os.remove(p))
        if report.apply:
            remove_empty_folder(scripts)
            remove_empty_folder(folder)
        left = [n for n in sorted(os.listdir(folder)) if os.path.join(folder, n) not in (*ours, scripts)] \
            if os.path.isdir(folder) else []
        if left:
            report.keep(folder, f"other files are in it: {', '.join(left)}")


def main():
    parser = argparse.ArgumentParser(description="Removes what the AgentShield installer wrote. Shows a plan by default.")
    parser.add_argument("--apply", action="store_true", help="remove the files; without it, only show the plan")
    parser.add_argument("--managed", action="store_true",
                        help="the machine rules of Claude Code and Codex, and no user file; --apply needs administrator rights")
    parser.add_argument("--show-rules", action="store_true",
                        help="list each entry that stays in the merged settings files")
    parser.add_argument("--home", default=os.path.expanduser("~"), help="user folder (default: yours)")
    args = parser.parse_args()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os_key, home = engine.current_os(), os.path.abspath(args.home)

    if args.managed:
        if args.apply and not engine.is_admin():
            print("[ERROR] --managed --apply needs administrator rights. Nothing was changed.", file=sys.stderr)
            return 2
    else:
        if not os.path.isdir(home):
            print(f"[ERROR] not a folder: {home}", file=sys.stderr)
            return 2
        # As root, a link that the user made in this folder could send a deletion elsewhere.
        if os_key != "windows" and os.geteuid() == 0 and os.stat(home).st_uid != 0:
            print("[ERROR] Run this without sudo, as the owner of the folder. "
                  "Use sudo only with --managed. Nothing was changed.", file=sys.stderr)
            return 2

    report = Report(args.apply)
    scope = "machine" if args.managed else "user"
    print(f"AgentShield uninstall: {'machine rules' if args.managed else home}")
    if args.managed:
        uninstall_targets(root, scope, "", os_key, report, args.show_rules)
    else:
        uninstall_git_hook(root, home, report)
        uninstall_targets(root, scope, home, os_key, report, args.show_rules)
    if not args.apply:
        print("\nThis is a plan. Nothing was changed. Add --apply (-Apply on Windows) to remove the files.")
    status = "failed" if report.failed else ("removed" if args.apply else "plan")
    print(f"AGENTSHIELD: UNINSTALL status={status} scope={scope} removed={report.removed if args.apply else 0} "
          f"planned={report.removed} kept={report.kept} failed={report.failed}")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
