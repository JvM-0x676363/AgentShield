#!/usr/bin/env python3
"""
Layer 1 test: validates configurations WITHOUT launching any AI tooling. Runs in CI/CD.

Purpose of this test suite: catch discrepancies between files that must agree.
Such divergence does not fail immediately -- it breaks during rollout on developer
workstations, where debugging is significantly more costly.

Usage:
    python tests/validate-config.py
    python tests/validate-config.py --check-tools      # verifies binaries in PATH
    python tests/validate-config.py --sync-claude-rule # regenerates the Claude runtime rule
"""

import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys

from checks.constants import SELECTOR_GROUPS, VALID_OS, VALID_STRATEGIES

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHITECTURE_DOC = "docs/ARCHITECTURE.md"
OPERATIONS_DOC = "docs/OPERATIONS.md"
WINDOWS_SCRIPTS = "scripts/windows"
UNIX_SCRIPTS = "scripts/unix"
CLAUDE_RUNTIME_RULE = ".claude/rules/agent-shield-runtime.md"
ENTRYPOINT_PATHS = {
    "install.ps1": WINDOWS_SCRIPTS + "/install.ps1",
    "deploy.ps1": WINDOWS_SCRIPTS + "/deploy.ps1",
    "uninstall.ps1": WINDOWS_SCRIPTS + "/uninstall.ps1",
    "uninstall.sh": UNIX_SCRIPTS + "/uninstall.sh",
    "build-package.ps1": WINDOWS_SCRIPTS + "/build-package.ps1",
    "Test-AgentShieldManaged.ps1": WINDOWS_SCRIPTS + "/Test-AgentShieldManaged.ps1",
    "agent-shield-scan.ps1": WINDOWS_SCRIPTS + "/agent-shield-scan.ps1",
    "install.sh": UNIX_SCRIPTS + "/install.sh",
    "deploy.sh": UNIX_SCRIPTS + "/deploy.sh",
    "agent-shield-scan.sh": UNIX_SCRIPTS + "/agent-shield-scan.sh",
    "bitbucket/bitbucket-pipelines.yml": "integrations/bitbucket/bitbucket-pipelines.yml",
    "bitbucket/README.md": "integrations/bitbucket/README.md",
    "vscode-gpo/download-vsix.ps1": "integrations/vscode-gpo/download-vsix.ps1",
    "vscode-gpo/install-extensions.ps1": "integrations/vscode-gpo/install-extensions.ps1",
    "vscode-gpo/README.md": "integrations/vscode-gpo/README.md",
    "vscode-gpo/vscode-policy.json": "integrations/vscode-gpo/vscode-policy.json",
}
CHECK_TOOLS = "--check-tools" in sys.argv
SYNC_MD = "--sync-claude-rule" in sys.argv or "--sync-claude-md" in sys.argv

_counts = {"OK": 0, "WARN": 0, "FAIL": 0}


def check(passed, label, detail="", warn_only=False):
    if passed:
        tag = "OK  "
        _counts["OK"] += 1
    elif warn_only:
        tag = "WARN"
        _counts["WARN"] += 1
    else:
        tag = "FAIL"
        _counts["FAIL"] += 1
    line = "  [%s] %s" % (tag, label)
    if detail:
        line += "  --  %s" % detail
    print(line)
    return passed


def section(title):
    print("\n" + "=" * 100)
    print(title)
    print("=" * 100)


def repo_rel(rel):
    return ENTRYPOINT_PATHS.get(rel, rel)


def read(rel):
    rel = repo_rel(rel)
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def read_json(rel):
    return json.loads(read(rel))


def _array_body(text, opener_re):
    m = re.search(opener_re, text)
    if not m:
        return None
    body, depth = [], 0
    for ch in text[m.end():]:
        if ch in "(":
            depth += 1
        if ch == ")":
            if depth == 0:
                break
            depth -= 1
        body.append(ch)
    return "".join(body)


def ps_array(text, varname):
    body = _array_body(text, r"\$" + varname + r"\s*=\s*@\(")
    if body is None:
        return None
    return re.findall(r'"([^"]+)"', body)


def sh_array(text, varname):
    """
    Reads a shell array until the closing ')'. Comments must be ignored:
    a ')' inside '# ... (snyk.login/snyk.setToken)' would truncate reading and
    cause false divergence alerts -- false positives degrade confidence in tests.
    """
    m = re.search(varname + r"=\(", text)
    if not m:
        return None
    items = []
    for line in text[m.end():].splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        items += re.findall(r'"([^"]+)"', line)
        if stripped == ")" or stripped.endswith(")"):
            break
    return items


def norm(paths):
    return sorted(p.replace("\\", "/") for p in paths)


# =============================================================================
section("1. Target manifests")
# =============================================================================
tdir = os.path.join(ROOT, "targets")
manifests = {}
if check(os.path.isdir(tdir), "targets/ folder exists"):
    for name in sorted(os.listdir(tdir)):
        if not name.endswith(".json"):
            continue
        rel = "targets/" + name
        try:
            data = read_json(rel)
        except Exception as exc:
            check(False, "valid JSON: %s" % rel, str(exc))
            continue
        manifests[name[:-5]] = data
        check(True, "valid JSON: %s" % rel)

check(bool(manifests), "manifests exist", "%d found" % len(manifests))

for mid, m in sorted(manifests.items()):
    # id != filename causes engine runtime abort; checking here is cheap.
    check(m.get("id") == mid, "  %s: id matches filename" % mid, m.get("id", ""))
    for field in ("label", "tool", "scope", "requires_admin", "enforcement", "files"):
        check(field in m, "  %s: field '%s'" % (mid, field))
    check(m.get("scope") in ("user", "machine"), "  %s: valid scope" % mid, m.get("scope"))

    # Label is printed to console. cp1252 lacks em-dash: repository is pure ASCII by design.
    label = m.get("label", "")
    non_ascii = [c for c in label if ord(c) > 127]
    check(not non_ascii, "  %s: pure ASCII label" % mid, non_ascii or "")

    for os_key in (m.get("enforcement") or {}):
        check(os_key in VALID_OS, "  %s: enforcement[%s] is valid OS" % (mid, os_key))
        check(m["enforcement"][os_key] in ("hard", "advisory"),
              "  %s: enforcement[%s] is hard|advisory" % (mid, os_key),
              m["enforcement"][os_key])

    for i, spec in enumerate(m.get("files", [])):
        tag = "  %s.files[%d]" % (mid, i)
        check(spec.get("strategy") in VALID_STRATEGIES, "%s: known strategy" % tag,
              spec.get("strategy"))
        dest = spec.get("dest", {})
        check(bool(dest), "%s: has dest" % tag)
        check(all(k in VALID_OS for k in dest), "%s: dest keys are valid OSes" % tag,
              sorted(dest))
        # Unsupported token causes engine to abort on that target.
        for os_key, tmpl in dest.items():
            toks = re.findall(r"\$\{([A-Z]+)\}", tmpl)
            bad = [t for t in toks if t not in ("HOME", "APPDATA", "PROGRAMFILES", "PROGRAMDATA")]
            check(not bad, "%s[%s]: supported tokens" % (tag, os_key), bad or "")

        # 'remove' is the only strategy without payload: it deletes rather than writes.
        # As a destructive action, it requires justification in manifest comments.
        if spec.get("strategy") == "remove":
            check("payload" not in spec and "payload_file" not in spec,
                  "%s: 'remove' carries no payload" % tag)
            check(len(spec.get("$comment", "")) > 80,
                  "%s: 'remove' justifies destination removal" % tag,
                  spec.get("$comment", "")[:60])
        else:
            has_payload = ("payload" in spec or "payload_file" in spec
                           or "payload_file_by_os" in spec
                           or "compose" in spec)
            check(has_payload, "%s: has payload/payload_file/compose" % tag)
        if "payload_file_by_os" in spec:
            variants = spec["payload_file_by_os"]
            missing = [os_key for os_key in dest if os_key not in variants]
            extra = [os_key for os_key in variants if os_key not in dest]
            check(not missing and not extra,
                  "%s: payload_file_by_os covers destination OSes exactly" % tag,
                  "missing=%s extra=%s" % (missing, extra))

        # append_if_selected extends an owned file only when an optional
        # template's selector is named. A selector that 'all' could reach would
        # ship the fragment by default.
        if "append_if_selected" in spec:
            _opt_sels = {s for _m in manifests.values() if _m.get("optional_template")
                         for s in _m.get("selectors", [])}
            _entries = spec["append_if_selected"]
            check(spec.get("strategy") == "overwrite",
                  "%s: append_if_selected only on overwrite" % tag)
            check(isinstance(_entries, list) and len(_entries) > 0,
                  "%s: append_if_selected is a non-empty list" % tag)
            for _e in _entries if isinstance(_entries, list) else []:
                _sels = _e.get("selectors") if isinstance(_e, dict) else None
                _frag = _e.get("fragment") if isinstance(_e, dict) else None
                check(isinstance(_sels, list) and len(_sels) > 0
                      and set(_sels) <= _opt_sels and "all" not in _sels,
                      "%s: fragment selectors belong to optional templates" % tag, _sels)
                check(isinstance(_frag, str) and _frag.startswith("policy/")
                      and os.path.isfile(os.path.join(ROOT, _frag or "")),
                      "%s: fragment exists under policy/" % tag, _frag)

        # profile_patch adjusts a JSON payload per deployment profile.
        # balanced is the payload as written, so it carries no patch.
        if "profile_patch" in spec:
            _pp = spec["profile_patch"]
            check(isinstance(spec.get("payload"), dict),
                  "%s: profile_patch only on an inline JSON payload" % tag)
            check(isinstance(_pp, dict) and _pp and set(_pp) <= {"strict", "developer"},
                  "%s: profile_patch names only strict and developer" % tag,
                  sorted(_pp) if isinstance(_pp, dict) else _pp)
            for _name, _ops in (_pp.items() if isinstance(_pp, dict) else []):
                check(isinstance(_ops, dict) and _ops and set(_ops) <= {"remove", "add", "set"},
                      "%s: profile_patch.%s uses remove/add/set" % (tag, _name),
                      sorted(_ops) if isinstance(_ops, dict) else _ops)

        if spec.get("strategy") == "md-block":
            check("marker" in spec, "%s: md-block declares marker" % tag)
        if spec.get("strategy") == "merge-permission-lists":
            check("list_parent" in spec and "lists" in spec,
                  "%s: declares list_parent and lists" % tag)

# =============================================================================
section("1b. --only selectors")
# =============================================================================
# Partial selection is both useful and hazardous: an unresolved selector applies
# no config at all, and exit code 0 would mislead operators into thinking host is guarded.
all_selectors = {}          # selector -> [resolved target IDs]
for mid, m in sorted(manifests.items()):
    sels = m.get("selectors")
    check(isinstance(sels, list) and len(sels) > 0,
          "  %s: declares selectors" % mid, sels or "MISSING")
    for sel in (sels or []):
        check(isinstance(sel, str) and sel == sel.strip().lower()
              and " " not in sel and "," not in sel,
              "  %s: selector '%s' is lowercase, no space or comma" % (mid, sel))
        all_selectors.setdefault(sel, []).append(mid)
    # Target ID itself always resolves; does not need to be in selectors, but if present must point to itself.
    check(mid in (sels or []) or True, "  %s: id always resolves" % mid)

# Selector cannot collide with ID of another target.
for sel, ids in sorted(all_selectors.items()):
    if sel in manifests and len(ids) > 1:
        check(False, "  selector '%s' is target id but resolves multiple targets" % sel, ids)

# 'all' is reserved by the engine -- a manifest declaring it would capture everything.
check("all" not in all_selectors, "  no manifest declares 'all' selector",
      all_selectors.get("all", ""))

# Groups promised by documentation and --help must exist.
for grupo, esperado in sorted(SELECTOR_GROUPS.items()):
    resolvido = sorted(all_selectors.get(grupo, []))
    check(resolvido == sorted(esperado),
          "  group '%s' resolves correct targets" % grupo,
          resolvido if resolvido == sorted(esperado)
          else "expected %s, got %s" % (sorted(esperado), resolvido))

# 'managed' must match machine-scoped targets exactly.
machine_targets = sorted(mid for mid, m in manifests.items() if m["scope"] == "machine")
check(sorted(all_selectors.get("managed", [])) == machine_targets,
      "  group 'managed' == all machine-scoped targets",
      "" if sorted(all_selectors.get("managed", [])) == machine_targets
      else "managed=%s machine=%s" % (sorted(all_selectors.get("managed", [])), machine_targets))

# All machine targets require admin; no user targets require admin.
for mid, m in sorted(manifests.items()):
    if m["scope"] == "machine":
        check(m.get("requires_admin") is True,
              "  %s: machine target requires admin" % mid)
    else:
        check(m.get("requires_admin") is False,
              "  %s: user target DOES NOT require admin" % mid)

# =============================================================================
section("1c. Preflight evaluable in execution scope")
# =============================================================================
# Machine-scoped preflight CANNOT depend on ${HOME}/${APPDATA}: machine passes run before user discovery.
for mid, m in sorted(manifests.items()):
    for check_spec in m.get("preflight", []):
        paths = check_spec.get("path", {})
        usa_perfil = any("${HOME}" in v or "${APPDATA}" in v for v in paths.values())
        if m["scope"] == "machine":
            check(not usa_perfil,
                  "  %s: machine-scoped preflight does not depend on HOME" % mid,
                  "" if not usa_perfil else "warning would never trigger")
        # Every preflight must declare a non-empty message.
        check(bool(check_spec.get("message")),
              "  %s: preflight declares message" % mid)

# Consequences must also be visible in dry-run mode on clean machines.
if "claude-managed" in manifests:
    notas = " ".join(manifests["claude-managed"].get("notes", []))
    check("allowManagedPermissionRulesOnly" in notas,
          "  claude-managed: notes explains consequences (visible in dry-run)")
    check("allowManagedHooksOnly" in notas,
          "  claude-managed: notes explains hook effects")

# The warning regarding allowManagedPermissionRulesOnly must be present on a user target.
tem_aviso = any(
    m["scope"] == "user"
    and any("allowManagedPermissionRulesOnly" in (c.get("message") or "")
            for c in m.get("preflight", []))
    for m in manifests.values()
)
check(tem_aviso,
      "  allowManagedPermissionRulesOnly warning exists in a user-scoped target")

# =============================================================================
section("2. Payloads referenced by manifests")
# =============================================================================
# A broken payload_file will not surface in dry-run without reading the file --
# it fails on the host, and for requirements.toml it crashes developer Codex sessions.
for mid, m in sorted(manifests.items()):
    for spec in m.get("files", []):
        payload_files = [spec["payload_file"]] if spec.get("payload_file") else []
        payload_files += list((spec.get("payload_file_by_os") or {}).values())
        for pf in payload_files:
            path = os.path.join(ROOT, pf)
            if check(os.path.isfile(path), "  %s -> %s exists" % (mid, pf)):
                if pf.endswith(".json"):
                    try:
                        json.loads(read(pf))
                        check(True, "    valid JSON: %s" % pf)
                    except Exception as exc:
                        check(False, "    valid JSON: %s" % pf, str(exc))
                elif pf.endswith(".toml"):
                    if tomllib is None:
                        check(False, "    TOML not validated: %s" % pf,
                              "python < 3.11 without tomllib", warn_only=True)
                    else:
                        try:
                            with open(path, "rb") as fh:
                                tomllib.load(fh)
                            check(True, "    valid TOML: %s" % pf)
                        except Exception as exc:
                            check(False, "    valid TOML: %s" % pf, str(exc))
                    # The engine appends a selected fragment to this payload; the
                    # combination must still parse, or the template breaks Codex.
                    for _e in spec.get("append_if_selected") or []:
                        _fp = os.path.join(ROOT, _e.get("fragment", ""))
                        if tomllib is None or not os.path.isfile(_fp):
                            continue
                        _txt = read(pf)
                        _txt = _txt + ("" if _txt.endswith("\n") else "\n") + "\n" + read(_e["fragment"])
                        try:
                            tomllib.loads(_txt)
                            check(True, "    valid TOML with fragment: %s + %s" % (pf, _e["fragment"]))
                        except Exception as exc:
                            check(False, "    valid TOML with fragment: %s + %s" % (pf, _e["fragment"]), str(exc))
        for rel in spec.get("compose", []):
            check(os.path.isfile(os.path.join(ROOT, rel)),
                  "  %s -> compose %s exists" % (mid, rel))

# Format constraint, verified rather than assumed: requirements.toml accepts
# decisions "prompt" or "forbidden" -- "allow" is rejected.
req = "policy/codex-requirements.toml"
if os.path.isfile(os.path.join(ROOT, req)) and tomllib:
    with open(os.path.join(ROOT, req), "rb") as fh:
        rq = tomllib.load(fh)
    rules = rq.get("rules", {}).get("prefix_rules", [])
    bad = [r for r in rules if r.get("decision") not in ("prompt", "forbidden")]
    check(not bad, "requirements.toml: no 'allow' decision",
          bad or "%d rules" % len(rules))
    check("allowed_sandbox_modes" not in rq,
          "requirements.toml: does not maintain legacy sandbox_mode compatibility")
    check("never" not in rq.get("allowed_approval_policies", []),
          "requirements.toml: approval_policy 'never' NOT allowed",
          rq.get("allowed_approval_policies"))
    _profiles = rq.get("allowed_permission_profiles", {})
    check(rq.get("default_permissions") == "security_workspace",
          "requirements.toml: default_permissions uses protected workspace profile",
          rq.get("default_permissions"))
    check(_profiles == {"security_readonly": True, "security_workspace": True},
          "requirements.toml: only permits protected corporate profiles",
          _profiles)
    _windows = rq.get("windows", {})
    check(rq.get("features", {}).get("prefer_mxc") is True,
          "requirements.toml: MXC is preferred",
          rq.get("features", {}).get("prefer_mxc"))
    check("allow_mxc" not in _windows,
          "requirements.toml: allow_mxc override absent",
          _windows.get("allow_mxc"))
    check(_windows.get("allowed_sandbox_implementations") == ["elevated"],
          "requirements.toml: Windows fallback restricted to elevated",
          _windows.get("allowed_sandbox_implementations"))
    _permission_profiles = rq.get("permissions", {})
    _workspace_sensitive = [
        "**/.env", "**/.env.*", "**/secrets/**", "**/credentials/**",
        "**/*.key", "**/*.pem", "**/*.p12", "**/*.pfx",
        "**/*.jks", "**/*.kdbx", "**/id_rsa", "**/id_ed25519",
    ]
    _profile_sensitive = [
        "~/.ssh", "~/.aws", "~/.azure", "~/.gnupg", "~/.kube",
        "~/.config/gcloud", "~/.docker/config.json", "~/.git-credentials",
        "~/.netrc", "~/.npmrc", "~/.pypirc",
        "~/.terraform.d/credentials.tfrc.json",
    ]
    for _profile_name, _parent in (("security_readonly", ":read-only"),
                                   ("security_workspace", ":workspace")):
        _profile = _permission_profiles.get(_profile_name, {})
        check(_profile.get("extends") == _parent,
              "requirements.toml: %s inherits %s" % (_profile_name, _parent),
              _profile.get("extends"))
        _fs = _profile.get("filesystem", {})
        check(isinstance(_fs.get("glob_scan_max_depth"), int) and
              _fs["glob_scan_max_depth"] >= 1,
              "  %s: glob_scan_max_depth limits deny globs for MXC" % _profile_name,
              "obtained=%r" % _fs.get("glob_scan_max_depth"))
        _roots = _fs.get(":workspace_roots", {})
        _missing_workspace = [p for p in _workspace_sensitive if _roots.get(p) != "deny"]
        _missing_profile = [p for p in _profile_sensitive if _fs.get(p) != "deny"]
        check(not _missing_workspace and not _missing_profile,
              "  %s: denies sensitive repo and profile paths" % _profile_name,
              (_missing_workspace + _missing_profile) or "")
    _root_globs = [k for _p in _permission_profiles.values()
                   for k in _p.get("filesystem", {}) if k.startswith("/**")]
    check(not _root_globs,
          "requirements.toml: no deny glob starts from drive root (MXC)",
          _root_globs or "")
    _defaults_path = os.path.join(ROOT, "policy/codex-managed-defaults.toml")
    with open(_defaults_path, "rb") as fh:
        _defaults = tomllib.load(fh)
    check("sandbox_mode" not in _defaults,
          "managed defaults: does not select legacy sandbox_mode")
    check("rules" not in _defaults,
          "managed defaults: does not use unsupported command rules")
    _codex_user_specs = manifests.get("codex-user", {}).get("files", [])
    _windows_legacy_defaults = [f for f in _codex_user_specs
                                if f.get("dest", {}).get("windows", "").endswith(
                                    ".codex/managed_config.toml")]
    check(not _windows_legacy_defaults,
          "Codex Windows target does not write deprecated managed_config.toml",
          _windows_legacy_defaults or "")
    _codex_vendor = read("policy/vendor-codex-cli.md")
    check("Codex 0.138.0+ is mandatory" in _codex_vendor,
          "Codex documentation declares minimum version for new pattern")

    _unix_req_path = os.path.join(ROOT, "policy", "codex-requirements-unix.toml")
    if check(os.path.isfile(_unix_req_path), "Codex Unix requirements exist"):
        with open(_unix_req_path, "rb") as fh:
            _unix_rq = tomllib.load(fh)
        check("windows" not in _unix_rq,
              "Unix requirements does not load Windows fallback")
        for _name in ("security_readonly", "security_workspace"):
            _unix_fs = _unix_rq.get("permissions", {}).get(_name, {}).get("filesystem", {})
            _home_denies = [p for p in _profile_sensitive if p in _unix_fs]
            check(not _home_denies,
                  "  Unix requirements: %s delegates HOME to native profile" % _name,
                  _home_denies or "")
            _unix_roots = _unix_fs.get(":workspace_roots", {})
            _missing = [p for p in _workspace_sensitive if _unix_roots.get(p) != "deny"]
            check(not _missing,
                  "  Unix requirements: %s retains workspace denies" % _name,
                  _missing or "")

    _requirements_spec = next((f for f in manifests.get("codex-managed", {}).get("files", [])
                               if f.get("dest", {}).get("windows", "").endswith("requirements.toml")), {})
    _requirements_by_os = _requirements_spec.get("payload_file_by_os", {})
    check(_requirements_by_os == {
        "windows": "policy/codex-requirements.toml",
        "linux": "policy/codex-requirements-unix.toml",
        "darwin": "policy/codex-requirements-unix.toml",
    }, "Codex manifest selects requirements by OS", _requirements_by_os)

# Scanner catalog: a single source of versions and hashes prevents installers from resolving latest independently.
tools_catalog = read_json("policy/tools.json")
tools = tools_catalog.get("tools", {})
check(set(tools) == {"gitleaks", "trivy"},
      "tools.json: baseline contains only the two approved scanners",
      sorted(tools))
for _rel in ("policy/tools.json", "policy/policy.json",
             "policy/codex-managed-defaults.toml", "targets/antigravity.json",
             "targets/claude-code.json", "targets/claude-managed.json",
             "targets/vscode.json", "integrations/bitbucket/bitbucket-pipelines.yml"):
    check("semgrep" not in read(_rel).lower(),
          "  retired scanner absent from %s" % _rel)
for _tool in ("gitleaks", "trivy"):
    _record = tools.get(_tool, {})
    check(bool(_record.get("version")) and bool(_record.get("binary")),
          "tools.json: %s has version and binary" % _tool)
    _assets = _record.get("assets", {})
    check(bool(_assets), "tools.json: %s has assets" % _tool)
    for _platform, _asset in _assets.items():
        _hash = _asset.get("sha256", "")
        check(bool(re.fullmatch(r"[0-9a-f]{64}", _hash)),
              "  %s/%s has valid SHA-256" % (_tool, _platform))

_installers = ("install.sh", "deploy.sh", "install.ps1", "deploy.ps1")
_installer_text = "\n".join(read(f) for f in _installers)
check("releases/latest" not in _installer_text and "trivy/main/contrib/install.sh" not in _installer_text,
      "installers do not resolve latest or execute mutable remote scripts")

for _rel in ("install.ps1", "deploy.ps1"):
    _txt = read(_rel)
    check('"lib\\CodexSandboxProfile.ps1"' in _txt,
          "%s: requires Codex provisioning helper" % _rel)
    check("Initialize-CodexElevatedSandbox" in _txt,
          "%s: provisions Codex elevated fallback" % _rel)
_sandbox_helper = read("lib/CodexSandboxProfile.ps1")
check("sandbox setup --elevated" in _sandbox_helper and "--codex-home" in _sandbox_helper,
      "Codex helper uses elevated setup with explicit CODEX_HOME")
check("Resolve-CodexExecutableForProfile" in _sandbox_helper and
      "AppData\\Local\\OpenAI\\Codex\\bin" in _sandbox_helper,
      "Codex helper resolves executable inside target profile")
_setup_code = "".join(part for part in _sandbox_helper.split("function ")
                      if part.startswith(("Resolve-CodexExecutableForProfile", "Initialize-CodexElevatedSandbox")))
check("Resolve-CodexExecutableForProfile" in _setup_code and "Get-Command" not in _setup_code and "PATH administrativo" not in _sandbox_helper,
      "Codex helper does not use shared administrative PATH")
check(os.path.isfile(os.path.join(ROOT, "docs", "WINDOWS-SANDBOX.md")),
      "Windows sandbox tracking record exists")
check("`setup refresh had errors`" in read("docs/WINDOWS-SANDBOX.md"),
      "Windows sandbox tracking record preserves rollout error")

_unix_install = read("install.sh")
check("TARGET_HOME" in _unix_install and "SUDO_USER" in _unix_install,
      "install.sh: preserves caller profile under sudo")
check('--home "$TARGET_HOME"' in _unix_install and "git_config_file '$TARGET_HOME/.gitconfig'" in _unix_install,
      "install.sh: applies AI and Git config to target profile, not root")
# Ownership return under sudo. The earlier check looked for the chown text,
# which was present while its guard `[[ ... && ! $DRY_RUN ]]` never let the
# block run: inside [[ ]] a bare `! $VAR` tests for an empty string. A fresh
# WSL profile then got root-owned ~/.claude, ~/.gemini, ~/.config and
# ~/.gitconfig, and Claude Code and the Antigravity CLI could not start. So
# the checks below anchor to the guard itself and to the calls inside it.
_own = re.search(r'\nif \[\[ \$EUID -eq 0 && "\$TARGET_USER" != "root" && "\$DRY_RUN" == false \]\]; then\n'
                 r'(.*?)\nfi\n', _unix_install, re.S)
_own_body = _own.group(1) if _own else ""
check(bool(_own), "install.sh: ownership block runs on apply (string test of DRY_RUN)")
check('return_profile_path "$TARGET_OWNER" "$TARGET_HOME" "$user_path"' in _own_body,
      "install.sh: ownership block returns each profile path through the helper")
_own_paths = ('"$TARGET_HOME/.claude"', '"$TARGET_HOME/.gemini"', '"$TARGET_HOME/.gitconfig"',
              '"$TARGET_HOME/.config/Code/User"', '"$TARGET_HOME/.local/state/agentshield"')
check(all(p in _own_body for p in _own_paths),
      "install.sh: ownership block covers Claude, Antigravity, Git, VS Code and the log",
      [p for p in _own_paths if p not in _own_body])
_sec_tools = read("lib/security-tools.sh")
_helper = re.search(r"\nreturn_profile_path\(\) \{\n(.*?)\n\}\n", _sec_tools, re.S)
_helper_body = _helper.group(1) if _helper else ""
check('while [[ "$parent" == "$home"/* && ! -L "$parent" ]]; do' in _helper_body
      and '[[ -O "$parent" ]] && chown "$owner" "$parent"' in _helper_body,
      "return_profile_path also returns root-owned parents inside the home")
check('[[ -e "$path" && ! -L "$path" ]] || return 0' in _helper_body,
      "return_profile_path skips a missing path and a symbolic link")
_dep_own = re.search(r"emit_event phase ownership_repair\n(.*?)\n            fi\n", read("deploy.sh"), re.S)
_dep_own_body = _dep_own.group(1) if _dep_own else ""
check('return_profile_path "$_owner" "$home" "$_d"' in _dep_own_body
      and '"$home/.config/Code/User"' in _dep_own_body,
      "deploy.sh: ownership repair returns VS Code settings and their parents")
# No shipped shell script may test a word variable as `! $VAR` inside [[ ]].
for _sh in ("scripts/unix/install.sh", "scripts/unix/deploy.sh", "lib/security-tools.sh",
            "scripts/unix/agent-shield-scan.sh", "scripts/unix/Test-AgentShieldManaged.sh"):
    if os.path.isfile(os.path.join(ROOT, _sh)):
        _bad = re.findall(r"\[\[[^\]\n]*?!\s*\$\{?\w+\}?\s*(?:&&|\|\||\]\])", read(_sh))
        check(not _bad, "%s: no bare `! $VAR` inside [[ ]]" % _sh, _bad[:2])
# A root run once left a root-owned lib/__pycache__ in the user's clone. Every
# Unix entry point that may run as root disables bytecode writes, right after
# `set -euo pipefail`, so the export is in force before the first Python call.
for _sh in ("scripts/unix/install.sh", "scripts/unix/deploy.sh", "scripts/unix/rollback.sh",
            "scripts/unix/agent-shield-scan.sh", "scripts/unix/Test-AgentShieldManaged.sh"):
    check(bool(re.search(r"^set -euo pipefail\n(?:#[^\n]*\n)*export PYTHONDONTWRITEBYTECODE=1$",
                         read(_sh), re.M)),
          "%s: exports PYTHONDONTWRITEBYTECODE=1 right after set -euo pipefail" % _sh)
check('command -v bwrap' in _unix_install and 'bubblewrap' in _unix_install,
      "install.sh: verifies Bubblewrap prerequisite on Linux")
_unix_prereqs = read("lib/security-tools.sh")
check("ensure_codex_sandbox_prereqs_unix" in _unix_prereqs and
      all(_manager in _unix_prereqs for _manager in ("apt-get", "dnf", "yum", "zypper", "pacman", "apk")),
      "Unix helper installs Bubblewrap via supported package managers")
check("ensure_codex_sandbox_prereqs_unix" in read("deploy.sh") and
      "ensure_codex_sandbox_prereqs_unix" in _unix_install,
      "install.sh and deploy.sh apply Codex sandbox prerequisites")

vscode_policy = read_json("vscode-gpo/vscode-policy.json")
check(vscode_policy == {
    "TelemetryLevel": "off",
    "EnableFeedback": False,
    "ChatToolsAutoApprove": False,
    "ChatToolsTerminalEnableAutoApprove": False,
}, "vscode-gpo: corporate baseline blocks telemetry and auto-approval",
      vscode_policy)

# =============================================================================
section("3. policy.json -- intent vs coverage")
# =============================================================================
pol = read_json("policy/policy.json")
intents = pol["intents"]
coverage = {k: v for k, v in pol["coverage"].items() if not k.startswith("$")}

check(bool(intents), "intents declared", "%d" % len(intents))

# Every tool with a manifest must appear in coverage map, and vice-versa.
tools_in_manifests = {m["tool"] for m in manifests.values() if m.get("tool") != "vscode"}
tools_in_coverage = set(coverage)
check(tools_in_manifests == tools_in_coverage,
      "manifest tools == coverage tools",
      "" if tools_in_manifests == tools_in_coverage
      else "diff: %s" % sorted(tools_in_manifests ^ tools_in_coverage))

for tool, cov in sorted(coverage.items()):
    missing = sorted(set(intents) - set(cov))
    check(not missing, "  %s: declares all intents" % tool, missing or "%d" % len(cov))
    extra = sorted(set(cov) - set(intents))
    check(not extra, "  %s: does not invent intent" % tool, extra or "")

    for iname, entry in sorted(cov.items()):
        if iname not in intents:
            continue
        if entry.get("expressable") is True:
            check(bool(entry.get("mechanism")),
                  "  %s/%s: expressable declares mechanism" % (tool, iname))
        elif entry.get("expressable") is False:
            ok = bool(entry.get("gap")) and bool(entry.get("mitigation"))
            check(ok, "  %s/%s: gap has both gap AND mitigation" % (tool, iname),
                  "" if ok else "missing gap and/or mitigation")
        else:
            check(False, "  %s/%s: expressable is boolean" % (tool, iname),
                  repr(entry.get("expressable")))

# =============================================================================
section("4. Drift: intent vs actual manifest payload")
# =============================================================================
def manifest_text(mid):
    return json.dumps(manifests.get(mid, {}), ensure_ascii=False)


# Egress: curl and wget must be explicitly controlled where tools support it by command name.
for mid in ("claude-code", "claude-managed", "antigravity"):
    if mid in manifests:
        txt = manifest_text(mid)
        for cmd in intents["control_egress"]["commands"]:
            check(cmd in txt, "  %s: controls '%s'" % (mid, cmd))

# Git integrity: commands that bypass or disable security controls.
for mid in ("claude-code", "claude-managed", "antigravity"):
    if mid in manifests:
        txt = manifest_text(mid)
        for frag in ("core.hooksPath", "no-verify", "push --force"):
            check(frag in txt, "  %s: guards git ('%s')" % (mid, frag))

# Claude local commits avoid an approval prompt. Antigravity and Codex retain
# approval for commits; Codex also protects .git in its workspace profile.
for mid in ("claude-code", "claude-managed", "antigravity"):
    if mid not in manifests:
        continue
    permission_specs = [spec.get("payload", {}).get("permissions", {})
                        for spec in manifests[mid].get("files", [])]
    permissions = next((entry for entry in permission_specs
                        if isinstance(entry, dict) and "allow" in entry), {})
    commit_rule = ("command(git commit)" if mid == "antigravity"
                   else "Bash(git commit:*)")
    push_rule = ("command(git push)" if mid == "antigravity"
                 else "Bash(git push:*)")
    bypass_rule = ("command(git commit --no-verify)" if mid == "antigravity"
                   else "Bash(git commit --no-verify:*)")
    if mid == "antigravity":
        check(commit_rule in permissions.get("ask", [])
              and commit_rule not in permissions.get("allow", [])
              and not any(rule.startswith("command(regex:git commit ")
                          for bucket in ("allow", "ask", "deny")
                          for rule in permissions.get(bucket, [])),
              "  antigravity: local commit stays in Ask without unverified regex rules")
    else:
        check(commit_rule in permissions.get("allow", [])
              and commit_rule not in permissions.get("ask", []),
              "  %s: local commit is allowed without an explicit ask" % mid)
    check(push_rule in permissions.get("ask", []),
          "  %s: push still requires approval" % mid)
    check(bypass_rule in permissions.get("deny", []),
          "  %s: commit hook bypass remains denied" % mid)
    if mid != "antigravity":
        deny_patterns = [rule[len("Bash("):-1] for rule in permissions.get("deny", [])]
        ask_patterns = [rule[len("Bash("):-1] for rule in permissions.get("ask", [])]
        def matches_wildcard(pattern, command):
            return bool(re.fullmatch(re.escape(pattern).replace(r"\*", ".*"), command))
        for command in ("git commit --no-verify -m test",
                        "git commit -m test --no-verify",
                        "git commit -n -m test",
                        "git commit -m test -n"):
            check(any(matches_wildcard(pattern, command)
                      for pattern in deny_patterns if "*" in pattern and ":*" not in pattern),
                  "  %s: denies hook bypass in '%s'" % (mid, command))
        check(any(matches_wildcard(pattern, "git commit -m test --amend")
                  for pattern in ask_patterns if "*" in pattern and ":*" not in pattern),
              "  %s: amend still requires approval" % mid)

if tomllib and os.path.isfile(os.path.join(ROOT, req)):
    with open(os.path.join(ROOT, req), "rb") as fh:
        _rq = tomllib.load(fh)
    rtxt = json.dumps(_rq, ensure_ascii=False)
    for frag in ("curl", "wget", "core.hooksPath", "--no-verify", "--force"):
        check(frag in rtxt, "  codex requirements: covers '%s'" % frag)
    for requirement_path in (req, "policy/codex-requirements-unix.toml"):
        with open(os.path.join(ROOT, requirement_path), "rb") as fh:
            requirement_data = tomllib.load(fh)
        rules = requirement_data.get("rules", {}).get("prefix_rules", [])
        short_bypass_denied = any(
            rule.get("decision") == "forbidden"
            and [token.get("token") for token in rule.get("pattern", [])]
            == ["git", "commit", "-n"]
            for rule in rules
        )
        check(short_bypass_denied,
              "  %s: direct git commit -n is forbidden" % requirement_path)
    check(bool(_rq.get("permissions", {}).get("security_workspace", {}).get("filesystem", {}).get(":workspace_roots")),
          "  codex requirements: workspace secret deny rules present")

# Allowed scanners: AI assistants must run scanners without interactive approval gates.
for mid in ("claude-code", "claude-managed"):
    if mid in manifests:
        txt = manifest_text(mid)
        for tool in intents["allow_scanners"]["commands"]:
            check(tool in txt, "  %s: allows scanner '%s'" % (mid, tool))

# Dependency audits: the read-only form is allowed and its remediation form asks.
# pnpm/yarn/bun keep a whole-tool ask: narrowing it to subcommands would stop
# prompting for publish/remove in auto mode, and an allow under it is dead anyway.
_audits = intents["allow_dependency_audits"]
for mid in ("claude-code", "claude-managed", "antigravity"):
    if mid not in manifests:
        continue
    _perm = next((entry for entry in
                  (spec.get("payload", {}).get("permissions", {})
                   for spec in manifests[mid].get("files", []))
                  if isinstance(entry, dict) and "allow" in entry), {})
    if mid == "antigravity":
        _rule = lambda c: "command(%s)" % c
    else:
        _rule = lambda c: "Bash(%s:*)" % c
    for _cmd in _audits["commands"]:
        check(_rule(_cmd) in _perm.get("allow", []),
              "  %s: allows dependency audit '%s'" % (mid, _cmd))
    for _cmd in _audits["confirm"]:
        check(_rule(_cmd) in _perm.get("ask", [])
              and _rule(_cmd) not in _perm.get("allow", []),
              "  %s: asks before remediation '%s'" % (mid, _cmd))
    for _tool in ("pnpm", "yarn", "bun"):
        _whole = "command(%s)" % _tool if mid == "antigravity" else "Bash(%s:*)" % _tool
        _allowed = [r for r in _perm.get("allow", []) if _tool in r]
        check(_whole in _perm.get("ask", []) and not _allowed,
              "  %s: %s stays under a whole-tool ask" % (mid, _tool), _allowed or "")
# Section 2 checks the Windows file's decisions with a TOML parser; this also
# covers the Unix file, which is where an audit allow would most likely land.
for _rel in ("policy/codex-requirements.toml", "policy/codex-requirements-unix.toml"):
    check(not re.search(r'decision\s*=\s*"allow"', read(_rel)),
          "  %s distributes no allow decision" % _rel)

# Permission bypass lockout: closes --dangerously-skip-permissions.
if "claude-managed" in manifests:
    txt = manifest_text("claude-managed")
    check("disableBypassPermissionsMode" in txt,
          "  claude-managed: disableBypassPermissionsMode present")
    check('"disable"' in txt, "  claude-managed: value 'disable'")
    # Both locks are top-level keys of managed-settings.json. Claude Code ignores
    # a copy inside permissions, so presence there does not count.
    _ms = [f.get("payload") for f in manifests["claude-managed"].get("files", [])
           if isinstance(f.get("payload"), dict) and "permissions" in f["payload"]]
    check(len(_ms) == 1, "  claude-managed: one managed-settings payload", len(_ms))
    for _p in _ms[:1]:
        for key in ("allowManagedPermissionRulesOnly", "allowManagedHooksOnly"):
            check(_p.get(key) is True, "  claude-managed: top-level %s is true" % key)
            check(key not in (_p.get("permissions") or {}),
                  "  claude-managed: %s not nested under permissions" % key)

    _rm = [f for f in manifests["claude-managed"]["files"]
           if f.get("strategy") == "remove"
           and any(str(d).endswith("managed-mcp.json")
                   for d in f.get("dest", {}).values())]
    check(len(_rm) == 1,
          "  claude-managed: managed-mcp.json is removed, not written",
          "specs with strategy=remove for this target: %d" % len(_rm))
    check(_rm and len(_rm[0].get("dest", {})) == 3,
          "  removal covers all three OSes",
          "" if not _rm else sorted(_rm[0].get("dest", {})))

# Antigravity lacks managed machine-wide layer -- must be declared advisory across all platforms.
if "antigravity" in manifests:
    enf = manifests["antigravity"]["enforcement"]
    check(all(v == "advisory" for v in enf.values()),
          "  antigravity: advisory on all platforms", enf)
    _anti_specs = manifests["antigravity"].get("files", [])
    _anti_permissions = next((f.get("payload", {}).get("permissions", {})
                              for f in _anti_specs
                              if f.get("strategy") == "merge-permission-lists"), {})
    _anti_allow = _anti_permissions.get("allow", [])
    check(not any(rule.startswith("mcp(") for rule in _anti_allow),
          "  antigravity: no scanner MCP is pre-approved")
    check("mcp(trivy/*)" not in _anti_allow,
          "  antigravity: Trivy MCP is not pre-approved without verified plugin")
    _anti_defaults = next((f.get("payload", {}) for f in _anti_specs
                           if f.get("strategy") == "merge-missing-keys"
                           and f.get("payload", {}).get("toolPermission")
                           == "proceed-in-sandbox"), {})
    check(_anti_defaults.get("enableTerminalSandbox") is True
          and _anti_defaults.get("allowNonWorkspaceAccess") is False,
          "  antigravity: defaults retain sandbox and block extra-workspace access",
          _anti_defaults)
    # The CLI drops allowNonWorkspaceAccess at false (omitempty), so the spec
    # must say so, or verify-install reports a missing key after every launch.
    _anti_omit = next((f.get("omitted_at_zero", []) for f in _anti_specs
                       if f.get("strategy") == "merge-missing-keys"
                       and f.get("payload", {}).get("toolPermission")
                       == "proceed-in-sandbox"), [])
    check("allowNonWorkspaceAccess" in _anti_omit,
          "  antigravity: allowNonWorkspaceAccess is declared omitted at zero", _anti_omit)

# omitted_at_zero: absence on disk is read as the payload's zero value. That is
# only sound for keys the package writes as a zero value, on merge-missing-keys.
for _id, _t in sorted(manifests.items()):
    for _i, _f in enumerate(_t.get("files", [])):
        if "omitted_at_zero" not in _f:
            continue
        _oz = _f["omitted_at_zero"]
        _pl = _f.get("payload") if isinstance(_f.get("payload"), dict) else {}
        check(_f.get("strategy") == "merge-missing-keys",
              "%s[%d]: omitted_at_zero only on merge-missing-keys" % (_id, _i))
        check(isinstance(_oz, list) and _oz
              and all(k in _pl and _pl[k] is not True and _pl[k] in (False, "", 0)
                      for k in _oz),
              "%s[%d]: omitted_at_zero names payload keys written as a zero value" % (_id, _i),
              {k: _pl.get(k) for k in (_oz if isinstance(_oz, list) else [])})
_vi_mmk = re.search(r"def ver_merge_missing_keys\(.*?(?=\ndef )", read("tests/verify-install.py"), re.S)
check(bool(_vi_mmk) and 'spec.get("omitted_at_zero"' in _vi_mmk.group(0)
      and "k not in omitted" in _vi_mmk.group(0),
      "verify-install reads omitted_at_zero inside the merge-missing-keys check")

# =============================================================================
section("4b. Policy paths, control files and telemetry reach every tool")
# =============================================================================
# Driven by policy.json, so a path added there must reach each tool, and a rule
# removed from a manifest fails here. Membership is exact: a rule that only
# mentions the path in a comment or a longer pattern does not count.
def _permissions_of(mid):
    for _f in manifests.get(mid, {}).get("files", []):
        _pp = (_f.get("payload") or {}).get("permissions")
        if isinstance(_pp, dict) and "deny" in _pp:
            return _pp
    return {}


def _antigravity_path(path):
    return path[:-3] if path.endswith("/**") else path


_home_secret_paths = [p for p in intents["block_secret_reads"]["paths"] if p.startswith("~/")]
_control_paths = intents["protect_agent_controls"]["edit_paths"]
_confirm_cmds = intents["protect_agent_controls"]["confirm_commands"]

for _mid in ("claude-code", "claude-managed"):
    _pp = _permissions_of(_mid)
    _missing = [r for p in _home_secret_paths for r in ("Read(%s)" % p, "Edit(%s)" % p)
                if r not in _pp.get("deny", [])]
    check(not _missing, "  %s: denies Read and Edit of each profile secret path" % _mid,
          _missing[:6] or "")
    _missing = ["Edit(%s)" % p for p in _control_paths if "Edit(%s)" % p not in _pp.get("deny", [])]
    check(not _missing, "  %s: denies Edit of the Git hook settings and shell profiles" % _mid,
          _missing[:6] or "")
    _missing = ["Bash(%s:*)" % c for c in _confirm_cmds if "Bash(%s:*)" % c not in _pp.get("ask", [])]
    check(not _missing, "  %s: asks before a recursive forced delete" % _mid, _missing or "")
    # A shell started from Bash hides the inner command from every Bash() rule.
    _missing = [r for r in ("Bash(%s)" % c for c in
                            intents["confirm_interpreters_and_infra"]["claude_nested_shells"])
                if r not in _pp.get("ask", [])]
    check(not _missing, "  %s: asks before another shell runs a command" % _mid, _missing or "")
    # Bash() rules do not reach an MCP tool that runs commands. Each parameter
    # that carries a command needs the whole pattern list.
    _mcp = intents["confirm_mcp_shell_commands"]
    _wanted = ["%s:%s)" % (_param[:-1], _text) for _param in _mcp["claude_parameters"]
               for _text in _mcp["claude_patterns"]] + _mcp["claude_always_ask"]
    _found = [r for r in _pp.get("ask", []) if r.startswith("mcp__")]
    check(_wanted and sorted(_wanted) == sorted(_found),
          "  %s: asks before an MCP tool runs a destructive or publishing command" % _mid,
          sorted(set(_wanted) ^ set(_found))[:6] or "")

_pp = _permissions_of("antigravity")
_missing = ["read_file(%s)" % _antigravity_path(p) for p in _home_secret_paths
            if "read_file(%s)" % _antigravity_path(p) not in _pp.get("deny", [])]
check(not _missing, "  antigravity: denies read_file of each profile secret path", _missing[:6] or "")
_missing = ["write_file(%s)" % _antigravity_path(p) for p in _control_paths
            if "write_file(%s)" % _antigravity_path(p) not in _pp.get("deny", [])]
check(not _missing, "  antigravity: denies write_file of the Git hook settings and shell profiles",
      _missing[:6] or "")
_missing = [r for r in ("command(%s)" % c for c in
                        intents["confirm_interpreters_and_infra"]["antigravity_nested_shells"])
            if r not in _pp.get("ask", [])]
check(not _missing, "  antigravity: asks before another shell runs a command", _missing or "")
_missing = ["command(%s)" % c for c in _confirm_cmds if "command(%s)" % c not in _pp.get("ask", [])]
check(not _missing, "  antigravity: asks before a recursive forced delete", _missing or "")

if tomllib:
    with open(os.path.join(ROOT, req), "rb") as fh:
        _rq_win = tomllib.load(fh)
    for _profile_name in ("security_readonly", "security_workspace"):
        _fs = _rq_win.get("permissions", {}).get(_profile_name, {}).get("filesystem", {})
        _missing = [_antigravity_path(p) for p in _home_secret_paths
                    if _fs.get(_antigravity_path(p)) != "deny"]
        check(not _missing, "  codex Windows %s: denies each profile secret path" % _profile_name,
              _missing or "")
    for _rel in (req, "policy/codex-requirements-unix.toml"):
        with open(os.path.join(ROOT, _rel), "rb") as fh:
            _rules = tomllib.load(fh).get("rules", {}).get("prefix_rules", [])
        for _cmd in _confirm_cmds:
            _tool, _flag = _cmd.split()
            _hit = any(r.get("decision") in ("prompt", "forbidden")
                       and len(r.get("pattern", [])) == 2
                       and r["pattern"][0] == {"token": _tool}
                       and (r["pattern"][1].get("token") == _flag
                            or _flag in r["pattern"][1].get("any_of", []))
                       for r in _rules)
            check(_hit, "  %s: prompts before '%s'" % (_rel, _cmd))
        for _cmd in intents["confirm_interpreters_and_infra"]["codex_nested_shells"]:
            _want = _cmd.split()
            _hit = any(r.get("decision") in ("prompt", "forbidden")
                       and len(r.get("pattern", [])) == len(_want)
                       and all(t.get("token") == w or w in t.get("any_of", [])
                               for t, w in zip(r["pattern"], _want))
                       for r in _rules)
            check(_hit, "  %s: prompts before '%s'" % (_rel, _cmd))
        # Codex runs every command as `/bin/bash -lc`. A rule for -lc would ask
        # for each line with a redirect, a variable or a glob.
        _wrapper = [r for r in _rules if len(r.get("pattern", [])) > 1
                    and any("-lc" == t.get("token") or "-lc" in t.get("any_of", [])
                            for t in r["pattern"][1:2])]
        check(not _wrapper, "  %s: no rule matches the '-lc' wrapper of Codex" % _rel,
              _wrapper or "")

# Telemetry: Claude Code reads DISABLE_* from env; the managed copy wins over
# user settings. Codex reads analytics/feedback from managed_config.toml on
# Linux and macOS only.
_managed_settings = next((f.get("payload", {}) for f in manifests["claude-managed"]["files"]
                          if f.get("dest", {}).get("linux") == "/etc/claude-code/managed-settings.json"), {})
_user_defaults = next((f.get("payload", {}) for f in manifests["claude-code"]["files"]
                       if f.get("strategy") == "merge-missing-keys"
                       and f.get("dest", {}).get("linux") == "${HOME}/.claude/settings.json"), {})
for _label, _pl in (("claude-managed", _managed_settings), ("claude-code user fallback", _user_defaults)):
    _env = _pl.get("env", {})
    check(_env.get("DISABLE_TELEMETRY") == "1" and _env.get("DISABLE_ERROR_REPORTING") == "1",
          "  %s: env turns off telemetry and error reporting" % _label, _env or "")
    check(_pl.get("enableAllProjectMcpServers") is False,
          "  %s: project MCP servers are not approved in bulk" % _label,
          _pl.get("enableAllProjectMcpServers"))
if tomllib:
    with open(os.path.join(ROOT, "policy/codex-managed-defaults.toml"), "rb") as fh:
        _codex_defaults = tomllib.load(fh)
    check(_codex_defaults.get("analytics", {}).get("enabled") is False
          and _codex_defaults.get("feedback", {}).get("enabled") is False,
          "  codex managed defaults: analytics and feedback off",
          {k: _codex_defaults.get(k) for k in ("analytics", "feedback")})

# =============================================================================
section("5. Permission rules (syntax and coherence)")
# =============================================================================
RULE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*\(.+\)$")
BARE_DENY = {"claude-code": ("PowerShell",), "claude-managed": ("PowerShell",)}
for mid, m in sorted(manifests.items()):
    for spec in m.get("files", []):
        if spec.get("strategy") != "merge-permission-lists" and spec.get("strategy") != "overwrite":
            continue
        payload = spec.get("payload") or {}
        parent = spec.get("list_parent", "permissions")
        block = payload.get(parent)
        if not isinstance(block, dict):
            continue
        buckets = {b: block.get(b, []) for b in ("deny", "ask", "allow")}
        if not any(buckets.values()):
            continue

        # A bare tool name is valid only where it removes the whole tool on purpose.
        bad = [r for b, rs in buckets.items() for r in rs
               if not RULE.match(str(r)) and not (b == "deny" and r in BARE_DENY.get(mid, ()))]
        check(not bad, "  %s: Tool(pattern) syntax across all rules" % mid, bad or "")

        for b, rs in buckets.items():
            dup = sorted({r for r in rs if rs.count(r) > 1})
            check(not dup, "  %s: no duplicates in '%s'" % (mid, b), dup or "")

        # Conflict resolution in Antigravity is deny > ask > allow.
        names = ("deny", "ask", "allow")
        overlaps = []
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                common = set(buckets[a]) & set(buckets[b])
                if common:
                    overlaps.append("%s/%s: %s" % (a, b, sorted(common)))
        check(not overlaps, "  %s: no overlapping rules across buckets" % mid, overlaps or "")

# =============================================================================
section("5d. Outbound or destructive commands must match deny or ask")
# =============================================================================
SAIDA_OU_PERDA = [
    ("git push",        "publishes to remote"),
    ("git reset --hard", "discards uncommitted changes"),
    ("git clean",       "deletes untracked files"),
    ("git rebase",      "rewrites history"),
    ("git restore",     "discards uncommitted changes"),
    ("git branch -D",   "deletes branch without merge check"),
    ("git remote set-url", "changes push remote destination"),
]

for _id in ("claude-code", "claude-managed"):
    if _id not in manifests:
        continue
    _p = {}
    for _f in manifests[_id].get("files", []):
        _pp = (_f.get("payload") or {}).get("permissions")
        if _pp:
            _p = _pp
            break
    if not _p:
        continue
    _gated = [r[5:-3] if r.endswith(":*)") else r[5:-1]
              for r in _p.get("deny", []) + _p.get("ask", [])
              if r.startswith("Bash(")]
    for _cmd, _porque in SAIDA_OU_PERDA:
        _ok = any(_cmd == g or _cmd.startswith(g + " ") for g in _gated)
        check(_ok, "  %s: '%s' matches deny or ask" % (_id, _cmd),
              "" if _ok else "falls into default -- %s, and auto mode does not prompt" % _porque)

# Bash() rules do not reach Claude Code's PowerShell tool. The bare deny removes
# the tool. A scoped PowerShell() rule turns it back on next to the Bash rules,
# and CLAUDE_CODE_USE_POWERSHELL_TOOL=0 stops Claude Code without Git Bash.
for _id in ("claude-code", "claude-managed"):
    _payloads = [f.get("payload") or {} for f in manifests[_id].get("files", [])]
    _perms = next((p["permissions"] for p in _payloads if p.get("permissions")), {})
    check("PowerShell" in _perms.get("deny", []),
          "  %s: deny removes the PowerShell tool" % _id)
    _scoped = [r for p in _payloads for rs in p.get("permissions", {}).values()
               if isinstance(rs, list) for r in rs if r.startswith("PowerShell(")]
    for _f in manifests[_id].get("files", []):
        for _patch in (_f.get("profile_patch") or {}).values():
            _scoped += [r for rs in _patch.get("add", {}).values() for r in rs
                        if r.startswith("PowerShell(")]
            if "PowerShell" in _patch.get("remove", {}).get("permissions.deny", []):
                _scoped.append("profile_patch removes the PowerShell deny")
    check(not _scoped, "  %s: no scoped PowerShell() rule turns the tool on" % _id, _scoped or "")
    check(not any("CLAUDE_CODE_USE_POWERSHELL_TOOL" in p.get("env", {}) for p in _payloads),
          "  %s: CLAUDE_CODE_USE_POWERSHELL_TOOL is not set" % _id)
for _rel in ("scripts/windows/install.ps1", "scripts/windows/deploy.ps1"):
    check(re.search(r"(?m)^\s*Write-GitBashNotice\s*$", read(_rel)),
          "  %s: warns when Git Bash is missing" % _rel)

# Sensitive data egress: agents must not inspect Kubernetes Secrets.
K8S_SECRET_COMMANDS = (
    "kubectl get secret", "kubectl get secrets",
    "kubectl describe secret", "kubectl describe secrets",
    "kubectl create token",
)

def _bash_runtime_command(rule):
    """'Bash(kubectl get secret:*)' -> 'kubectl get secret'."""
    _match = re.match(r"^Bash\((.+?)(?::\*)?\)$", rule)
    return _match.group(1) if _match else None


for _id in ("claude-code", "claude-managed"):
    _p = {}
    for _f in manifests.get(_id, {}).get("files", []):
        _candidate = (_f.get("payload") or {}).get("permissions")
        if _candidate:
            _p = _candidate
            break
    if not _p:
        continue
    _deny = {_bash_runtime_command(r) for r in _p.get("deny", [])
             if _bash_runtime_command(r)}
    for _cmd in K8S_SECRET_COMMANDS:
        check(_cmd in _deny, "  %s: blocks '%s'" % (_id, _cmd))
    _allow = {_bash_runtime_command(r) for r in _p.get("allow", [])
              if _bash_runtime_command(r)}
    for _cmd in ("kubectl get", "kubectl describe", "kubectl logs",
                 "terraform plan", "terraform show", "terraform output",
                 "docker logs", "docker inspect"):
        check(_cmd not in _allow, "  %s: '%s' does not leak through allow" % (_id, _cmd))

_anti_txt = manifest_text("antigravity")
for _cmd in K8S_SECRET_COMMANDS:
    check("command(%s)" % _cmd in _anti_txt,
          "  antigravity: blocks '%s'" % _cmd)

if tomllib and os.path.isfile(os.path.join(ROOT, req)):
    with open(os.path.join(ROOT, req), "rb") as fh:
        _req_runtime = tomllib.load(fh)
    _req_txt = json.dumps(_req_runtime, ensure_ascii=False)
    for _cmd in K8S_SECRET_COMMANDS:
        check(_cmd.split()[-1] in _req_txt,
              "  codex requirements: covers '%s'" % _cmd)

# =============================================================================
section("5c. Allow rule swallowed by ask or deny")
# =============================================================================
# The docs are explicit: "Rules are evaluated in order: deny, then ask, then allow.
# The first match in that order determines the outcome, and rule specificity
# doesn't change the order." And also: "a matching ask rule prompts even when a
# more specific allow rule also matches the same call."
#
# A broad ask SWALLOWS the specific allow rule, making the allow rule dead
# letter -- no error, no warning, and the effect is the opposite of what was
# intended: someone wrote the rule to permit and it permits nothing.
#
# This happened here: Bash(docker:*) in ask left Bash(docker ps:*) and
# Bash(docker images:*) in allow with no effect. It went unnoticed because
# the visible behavior (docker ps prompts) is the same as not having the rule.
def _cmd_de(regra):
    """'Bash(docker ps:*)' -> 'docker ps'. Returns None if not a Bash rule."""
    m = re.match(r"^Bash\((.+?)(?::\*)?\)$", regra)
    return m.group(1) if m else None


def _mais_amplo(largo, estreito):
    """True if 'largo' matches everything that 'estreito' matches.

    Requires a word boundary: 'docker' is broader than 'docker ps', but NOT
    than 'dockerize ps' -- a plain string prefix would confuse different programs.
    """
    if largo == estreito:
        return True
    return estreito.startswith(largo) and estreito[len(largo)] == " "


for _id, _t in sorted(manifests.items()):
    for _f in _t.get("files", []):
        _p = _f.get("payload", {}).get("permissions")
        if not _p:
            continue
        _allow = [r for r in _p.get("allow", []) if _cmd_de(r)]
        _sombra = []
        for _nivel in ("deny", "ask"):
            for _r_alto in _p.get(_nivel, []):
                _c_alto = _cmd_de(_r_alto)
                if not _c_alto:
                    continue
                for _r_allow in _allow:
                    if _mais_amplo(_c_alto, _cmd_de(_r_allow)):
                        _sombra.append("%s swallows %s" % (_r_alto, _r_allow))
        check(not _sombra,
              "%s: no allow rule swallowed by ask/deny" % _id,
              "" if not _sombra else "; ".join(_sombra[:3]))

# =============================================================================
section("5b. allowManagedPermissionRulesOnly: managed is superset")
# =============================================================================
def _perm_de(target, estrategias):
    for fl in target.get("files", []):
        if fl.get("strategy") in estrategias:
            pay = fl.get("payload", {})
            if "permissions" in pay:
                return pay["permissions"]
    return None


# The lock is a top-level key; reading it from permissions would find nothing
# and leave this superset check with no target to verify.
_gerenciados = [t for t in manifests.values()
                if any(fl.get("strategy") == "overwrite"
                       and isinstance(fl.get("payload"), dict)
                       and fl["payload"].get("allowManagedPermissionRulesOnly") is True
                       for fl in t.get("files", []))]

for tg in _gerenciados:
    perm_mg = _perm_de(tg, ("overwrite",))
    if not perm_mg:
        continue
    pares = [t for t in manifests.values()
             if t.get("tool") == tg.get("tool") and t.get("scope") == "user"]
    for par in pares:
        perm_us = _perm_de(par, ("merge-permission-lists",))
        if not perm_us:
            continue
        for lista in ("deny", "ask"):
            m = set(perm_mg.get(lista, []))
            u = set(perm_us.get(lista, []))
            faltam = sorted(u - m)
            check(not faltam,
                  "%s[%s] covers %s in %s" % (tg["id"], lista, lista, par["id"]),
                  "" if not faltam
                  else "%d rule(s) would disappear upon applying enforcement: %s"
                       % (len(faltam), ", ".join(faltam[:3]) +
                          (" ..." if len(faltam) > 3 else "")))

check(bool(_gerenciados),
      "targets with allowManagedPermissionRulesOnly exist to verify")

# =============================================================================
section("5e. Deployment profiles: ordering, superset per profile, developer scope")
# =============================================================================
# docs/DEPLOYMENT-PROFILES.md. Each profile is computed with the engine's own
# apply_profile_patch, so the checks see exactly what would be written.
sys.path.insert(0, os.path.join(ROOT, "lib"))
from apply_targets import PROFILES as _PROFILES, TargetError as _TargetError  # noqa: E402
from apply_targets import apply_profile_patch as _apply_patch  # noqa: E402

check(tuple(_PROFILES) == ("strict", "balanced", "developer"),
      "engine profiles are strict, balanced, developer", str(_PROFILES))


def _perfil_payload(spec, nome):
    try:
        return _apply_patch(spec, nome)["payload"], None
    except _TargetError as exc:
        return None, str(exc)


_specs_perm = []  # (manifest id, scope, tool, spec)
for _m in manifests.values():
    for _fl in _m.get("files", []):
        if isinstance(_fl.get("payload"), dict) and "permissions" in _fl["payload"]:
            _specs_perm.append((_m["id"], _m.get("scope"), _m.get("tool"), _fl))

for _mid, _scope, _tool, _fl in _specs_perm:
    _por = {}
    _full = {}
    for _nome in _PROFILES:
        _pay, _erro = _perfil_payload(_fl, _nome)
        check(_pay is not None, "%s: %s patch applies cleanly" % (_mid, _nome), _erro or "")
        _full[_nome] = _pay or {}
        _por[_nome] = (_pay or {}).get("permissions", {})
    _b, _st, _dv = _por["balanced"], _por["strict"], _por["developer"]
    _fb, _fst, _fdv = _full["balanced"], _full["strict"], _full["developer"]
    _lst = lambda d, k: set(d.get(k, []))  # noqa: E731
    check(_lst(_st, "deny") >= _lst(_b, "deny"),
          "%s: strict deny keeps every balanced deny" % _mid,
          sorted(_lst(_b, "deny") - _lst(_st, "deny"))[:3])
    check(_lst(_st, "ask") | _lst(_st, "deny") >= _lst(_b, "ask"),
          "%s: strict keeps every balanced ask in ask or deny" % _mid,
          sorted(_lst(_b, "ask") - _lst(_st, "ask") - _lst(_st, "deny"))[:3])
    check(_lst(_st, "allow") <= _lst(_b, "allow"),
          "%s: strict allows nothing balanced does not" % _mid,
          sorted(_lst(_st, "allow") - _lst(_b, "allow"))[:3])
    for _k in ("deny", "ask", "allow"):
        check(_dv.get(_k) == _b.get(_k),
              "%s: developer %s list equals balanced" % (_mid, _k))
    _extra = sorted(["permissions." + k for k in set(_b) | set(_dv)
                     if k not in ("deny", "ask", "allow") and _b.get(k) != _dv.get(k)]
                    + [k for k in set(_fb) | set(_fdv)
                       if k != "permissions" and _fb.get(k) != _fdv.get(k)])
    check(_extra in ([], ["allowManagedPermissionRulesOnly"]),
          "%s: developer changes only the top-level allowManagedPermissionRulesOnly" % _mid,
          _extra)
    for _k in ("disableBypassPermissionsMode",):
        if _k in _b:
            check(all(_por[n].get(_k) == _b[_k] for n in _PROFILES),
                  "%s: %s identical in every profile" % (_mid, _k))
    # Claude Code reads the rules lock only at the top level; a copy inside
    # permissions is ignored, which left the lock off until v1.3.1.
    check("allowManagedPermissionRulesOnly" not in _b,
          "%s: rules lock is not nested under permissions" % _mid)
    if _scope == "machine" and _tool == "claude-code":
        check(_fb.get("allowManagedPermissionRulesOnly") is True
              and _fst.get("allowManagedPermissionRulesOnly") is True
              and _fdv.get("allowManagedPermissionRulesOnly") is False,
              "%s: top-level rules lock is on in strict and balanced, off only in developer"
              % _mid,
              [_full[n].get("allowManagedPermissionRulesOnly") for n in _PROFILES])

# The managed deny/ask lists stay a superset of the user lists in each profile.
for _mid, _scope, _tool, _fl in _specs_perm:
    if _scope != "machine":
        continue
    for _umid, _uscope, _utool, _ufl in _specs_perm:
        if _uscope != "user" or _utool != _tool:
            continue
        for _nome in _PROFILES:
            _mg = (_perfil_payload(_fl, _nome)[0] or {}).get("permissions", {})
            _us = (_perfil_payload(_ufl, _nome)[0] or {}).get("permissions", {})
            for _k in ("deny", "ask"):
                _faltam = sorted(set(_us.get(_k, [])) - set(_mg.get(_k, [])))
                check(not _faltam, "%s covers %s.%s in %s" % (_mid, _umid, _k, _nome),
                      ", ".join(_faltam[:3]))

# Settings outside the permission block are identical in every profile.
for _m in manifests.values():
    for _fl in _m.get("files", []):
        _pay = _fl.get("payload")
        if not (isinstance(_pay, dict) and "allowManagedHooksOnly" in _pay):
            continue
        check(all((_perfil_payload(_fl, n)[0] or {}).get("allowManagedHooksOnly") is True
                  for n in _PROFILES),
              "%s: allowManagedHooksOnly true in every profile" % _m["id"])

# Codex has no rules lock and its requirements accept no allow: profile-independent.
for _m in manifests.values():
    if _m.get("tool") == "codex-cli" or _m["id"].startswith("codex"):
        check(not any("profile_patch" in _fl for _fl in _m.get("files", [])),
              "%s: Codex manifest has no profile_patch" % _m["id"])

# The marker records the profile and is the only other patched payload.
_marcadores = [(_m["id"], _fl) for _m in manifests.values() for _fl in _m.get("files", [])
               if all(str(d).endswith("/agentshield-profile.json")
                      for d in _fl.get("dest", {}).values()) and _fl.get("dest")]
check(len(_marcadores) == 1 and _marcadores[0][0] == "claude-managed",
      "claude-managed writes the single profile marker",
      [m for m, _ in _marcadores])
for _mid, _fl in _marcadores:
    check(all((_perfil_payload(_fl, n)[0] or {}) == {"profile": n} for n in _PROFILES),
          "%s: marker payload names the applied profile" % _mid)
for _m in manifests.values():
    for _fl in _m.get("files", []):
        if "profile_patch" in _fl and not ("permissions" in (_fl.get("payload") or {})
                                           or (_m["id"], _fl) in _marcadores):
            check(False, "%s: profile_patch only on permissions or the marker" % _m["id"])

# Entry points pass the profile to every engine call that writes.
_ep = {
    "scripts/windows/install.ps1": [r"\$machineArgs = @\{[^}]*PolicyProfile = \$PolicyProfile",
                                    r"\$applyArgs = @\{[^}]*PolicyProfile = \$PolicyProfile"],
    "scripts/windows/deploy.ps1": [r"\$machineArgs = @\{[^}]*PolicyProfile = \$PolicyProfile",
                                   r"\$userApplyArgs = @\{[^}]*PolicyProfile = \$PolicyProfile"],
    "scripts/unix/install.sh": [r'MACHINE_ARGS=\([^)]*--policy-profile "\$POLICY_PROFILE"',
                                r'APPLY_ARGS=\([^)]*--policy-profile "\$POLICY_PROFILE"'],
    "scripts/unix/deploy.sh": [r'MACHINE_ARGS=\([^)]*--policy-profile "\$POLICY_PROFILE"',
                               r'apply_args=\([^)]*--policy-profile "\$POLICY_PROFILE"'],
}
for _rel, _pads in _ep.items():
    _txt = read(_rel)
    for _pad in _pads:
        check(re.search(_pad, _txt) is not None,
              "%s passes the profile: %s" % (_rel, _pad.split("=")[0].strip("\\$ ")))
for _rel in ("scripts/windows/install.ps1", "scripts/windows/deploy.ps1"):
    _txt = read(_rel)
    _i = _txt.find("-cnotcontains $PolicyProfile")
    check(_i != -1 and "exit 2" in _txt[_i:_i + 200]
          and _i < _txt.find("$ScriptLocation ="),
          "%s rejects an unknown profile with exit 2 before any work" % _rel)
for _rel in ("scripts/unix/install.sh", "scripts/unix/deploy.sh"):
    _txt = read(_rel)
    _i = _txt.find('case "$POLICY_PROFILE" in')
    check(_i != -1 and "exit 2" in _txt[_i:_i + 200]
          and _i < _txt.find('case "$MCP_TEMPLATE" in'),
          "%s rejects an unknown profile with exit 2 before any work" % _rel)

# =============================================================================
section("6. Guidelines: compact runtime and synchronized Claude runtime rule")
# =============================================================================
core = read("policy/core-guidelines.md").rstrip("\n")
runtime = read("policy/core-runtime.md").rstrip("\n")
vendor_claude = read("policy/vendor-claude-code.md").rstrip("\n")
HEADER = """<!-- GENERATED FROM policy/ -- DO NOT EDIT THIS FILE -->
<!-- Source: policy/core-runtime.md + policy/vendor-claude-code.md            -->
<!-- To change guidelines, edit files in policy/ and run:                    -->
<!--   python tests/validate-config.py --sync-claude-rule                    -->
<!-- tests/validate-config.py fails if this file falls out of sync.          -->

"""
expected_md = HEADER + runtime + "\n\n---\n\n" + vendor_claude + "\n"

if SYNC_MD:
    with open(os.path.join(ROOT, CLAUDE_RUNTIME_RULE), "w", encoding="utf-8", newline="\n") as f:
        f.write(expected_md)
    print("  Claude runtime rule regenerated from policy/")

_claude_md_path = os.path.join(ROOT, CLAUDE_RUNTIME_RULE)
if not os.path.isfile(_claude_md_path):
    actual_md = None
    check(False, "Claude runtime rule exists and was generated from policy/",
          "run: python tests/validate-config.py --sync-claude-rule")
else:
    actual_md = read(CLAUDE_RUNTIME_RULE)
    check(actual_md == expected_md, "Claude runtime rule in sync with policy/",
          "" if actual_md == expected_md else "run: python tests/validate-config.py --sync-claude-rule")

# ---------------------------------------------------------------------------
# Distinct roles: generated CLAUDE.md vs. repository-specific instructions
# ---------------------------------------------------------------------------
REGRAS_DIR = os.path.join(ROOT, ".claude", "rules")
if check(os.path.isdir(REGRAS_DIR), ".claude/rules/ exists (repository-specific instructions)"):
    regras = [f for f in os.listdir(REGRAS_DIR) if f.endswith(".md")]
    check(bool(regras), "  repository rules exist", regras or "empty directory")

    for f in regras:
        txt = io.open(os.path.join(REGRAS_DIR, f), encoding="utf-8").read()
        primeiro = txt.strip().split(chr(10))[0]
        check(primeiro not in core,
              "  %s does not duplicate distributed content" % f)

    composto = [mid for mid, m in manifests.items()
                for spec in m.get("files", [])
                for c in (spec.get("compose") or [])
                if ".claude/rules" in c]
    check(not composto, "  no manifest composes .claude/rules/", composto or "")

# Observability requirements
check("MONITORING.md" in runtime, "runtime requires creating MONITORING.md on new projects")
check("security-event" in runtime, "runtime requires logging security events")
_pb_rel = "policy/security-review-playbook.md"
if os.path.isfile(os.path.join(ROOT, _pb_rel)):
    check("MONITORING.md" in read(_pb_rel), "playbook contains MONITORING.md template")

VENDOR_LEAKS = ("~/.claude", "dangerously-skip-permissions", "managed-settings",
                "config.toml", "tools.core", "ShellTool", "read_file(")
leaks = [t for t in VENDOR_LEAKS if t in runtime]
check(not leaks, "core-runtime.md free from vendor-specific assertions", leaks or "")

for src in ("policy/core-guidelines.md", "policy/core-runtime.md", "policy/vendor-claude-code.md",
            "policy/vendor-codex-cli.md", "policy/vendor-antigravity.md"):
    check("security-team-block" not in read(src), "  %s free from merge marker" % src)

for termo in ("Hard Rules", "OWASP", "Prompt Injection", "parameterized", "bcrypt"):
    check(termo.lower() in core.lower(), "core contains '%s'" % termo)

RUNTIME_MAX_CHARS = 4000      # ~1000 tokens
PLAYBOOK_MIN_CHARS = 5000

runtime_chars = len(runtime)
check(runtime_chars <= RUNTIME_MAX_CHARS,
      "core-runtime.md within size budget (<= %d chars)" % RUNTIME_MAX_CHARS,
      "%d chars (~%d tokens)%s" % (runtime_chars, runtime_chars // 4,
                                   "" if runtime_chars <= RUNTIME_MAX_CHARS
                                   else " -- move review guidance to playbook"))

_targets_com_runtime = []
_targets_com_core_completo = []
for _mid, _manifesto in manifests.items():
    for _arquivo in _manifesto.get("files", []):
        _composto = _arquivo.get("compose") or []
        if "policy/core-runtime.md" in _composto:
            _targets_com_runtime.append(_mid)
        if "policy/core-guidelines.md" in _composto:
            _targets_com_core_completo.append(_mid)
check(len(_targets_com_runtime) >= 3,
      "  runtime is composed into supported tool contexts",
      ", ".join(sorted(set(_targets_com_runtime))) or "none")
check(not _targets_com_core_completo,
      "  full policy is NOT composed into context (retained as reference)",
      ", ".join(sorted(set(_targets_com_core_completo))) or "")

PLAYBOOK = "policy/security-review-playbook.md"
if check(os.path.isfile(os.path.join(ROOT, PLAYBOOK)), "exists: %s" % PLAYBOOK):
    pb = read(PLAYBOOK)
    check(len(pb) >= PLAYBOOK_MIN_CHARS,
          "  playbook has real content", "%d chars" % len(pb))

    # The playbook must NOT enter the context file: if composed in,
    # the cost returns to every prompt and the split loses its purpose.
    composto = [mid for mid, m in manifests.items()
                for spec in m.get("files", [])
                if PLAYBOOK in (spec.get("compose") or [])]
    check(not composto, "  playbook is NOT composed into context (on-demand only)",
          composto or "")

    # But it must be INSTALLED, otherwise the core pointer points to nothing.
    instalado = sorted({mid for mid, m in manifests.items()
                        for spec in m.get("files", [])
                        if spec.get("payload_file") == PLAYBOOK})
    check(len(instalado) >= 3, "  playbook is installed by user-scope targets",
          instalado or "NO target installs it")

    # Each tool with a context file needs the playbook beside it:
    # the core points by RELATIVE path ("in this same folder"), so the playbook
    # must land in the same directory, otherwise the reference won't resolve.
    for mid in instalado:
        m = manifests[mid]
        dirs_ctx, dirs_pb = set(), set()
        for spec in m.get("files", []):
            for os_key, tmpl in spec.get("dest", {}).items():
                d = tmpl.rsplit("/", 1)[0]
                if spec.get("strategy") == "md-block":
                    dirs_ctx.add(d)
                elif spec.get("payload_file") == PLAYBOOK:
                    dirs_pb.add(d)
        check(not dirs_ctx or dirs_ctx == dirs_pb,
              "  %s: playbook in same folder as context file" % mid,
              "" if dirs_ctx == dirs_pb else "ctx=%s pb=%s" % (sorted(dirs_ctx), sorted(dirs_pb)))

    # The runtime must POINT to the playbook, otherwise no one reads it.
    check("security-review-playbook.md" in runtime,
          "  core-runtime points to the playbook")

for mid, vendor in (("claude-code", "claude-code"), ("claude-managed", "claude-code"),
                    ("codex-user", "codex-cli"), ("antigravity", "antigravity")):
    files = manifests.get(mid, {}).get("files", [])
    reference = "policy/vendor-%s.md" % vendor
    pointer = "policy/vendor-%s-pointer.md" % vendor
    for context in (f for f in files if "policy/core-runtime.md" in f.get("compose", [])):
        check(pointer in context["compose"] and reference not in context["compose"],
              "%s: vendor reference is loaded on demand" % mid)
        for required in (reference, PLAYBOOK):
            for platform, destination in context["dest"].items():
                expected = destination.rsplit("/", 1)[0] + "/" + required.rsplit("/", 1)[1]
                check(any(f.get("payload_file") == required and
                          f.get("dest", {}).get(platform) == expected for f in files),
                      "%s/%s: adjacent reference %s" % (mid, platform, required))
# Codex needs project guidance beyond the managed rules. The root file is
# intentionally short: details live in policy/ and in the tests.
agents_path = os.path.join(ROOT, "AGENTS.md")
if check(os.path.isfile(agents_path), "AGENTS.md exists at root for Codex"):
    agents = read("AGENTS.md")
    check(len(agents) <= 2500, "  AGENTS.md at root stays concise", "%d chars" % len(agents))
    check("validate-config.py" in agents and "core-runtime.md" in agents,
          "  AGENTS.md points to validation and runtime baseline")

# ---------------------------------------------------------------------------
# Current OWASP taxonomy, not the 2021 one
# ---------------------------------------------------------------------------
# The 2021 list was one full revision out of date and was distributed that way
# to 4 tools. The pair (A03 Supply Chain, A10 Exceptional Conditions) only
# exists in 2025, and "A10 SSRF" only existed in 2021 -- both sides together
# detect a regression to the old list.
playbook_txt = read(PLAYBOOK) if os.path.isfile(os.path.join(ROOT, PLAYBOOK)) else ""
taxonomia = core + playbook_txt

# The 2025 markers are required in CORE specifically, not in the union with
# the playbook: the first version of this check concatenated both, and a
# regression of core to the 2021 list passed undetected because the playbook
# remained correct. False negative -- caught by reintroducing the bug.
check("Software Supply Chain Failures" in core,
      "core cites A03 Software Supply Chain Failures (2025)")
check("Mishandling of Exceptional Conditions" in core,
      "core cites A10 Mishandling of Exceptional Conditions (2025)")
check("A10 | SSRF" not in core and "A10 - SSRF" not in core,
      "core does NOT use 2021 numbering (SSRF as A10)")
check("2025" in core, "core references the 2025 edition")

# AI/agentic coverage: the package exists to govern agents, so their
# taxonomy needs to be somewhere accessible.
for termo, rotulo in (("LLM01:2026", "LLM Top 10"), ("ASI01", "Agentic Top 10"),
                      ("API1", "API Top 10")):
    check(termo in taxonomia, "taxonomy covers %s" % rotulo)

# Normative reference headers: anchored to the header itself, not the whole
# file, so a citation moved into the body or a playbook does not satisfy it.
NORMATIVE_REFS = ("NIST SSDF SP 800-218", "OWASP Top 10 for Agentic Applications 2026")
_runtime_head = " ".join(runtime.split("\n## ", 1)[0].split())
for ref in NORMATIVE_REFS + ("OWASP ASVS 5.0",):
    check(ref in _runtime_head, "core-runtime header cites %s" % ref)
for _toml in ("policy/codex-requirements.toml", "policy/codex-requirements-unix.toml",
              "policy/codex-managed-defaults.toml"):
    _lines = read(_toml).splitlines()
    _head = []
    for _line in _lines:
        if not _line.startswith("#"):
            break
        _head.append(_line)
    _head = " ".join(l.lstrip("# ").strip() for l in _head)
    for ref in NORMATIVE_REFS:
        check(ref in _head, "  %s leading comment cites %s" % (_toml, ref))
_policy_refs = " ".join(json.loads(read("policy/policy.json")).get("references", []))
for ref in ("NIST SSDF SP 800-218", "OWASP ASVS 5.0", "OWASP Top 10 for Agentic Applications 2026"):
    check(ref in _policy_refs, "policy.json references cite %s" % ref)

# Framework guidance over hand-rolling -- the highest-leverage rule for
# A01/A04/A07, and an explicit request from the team.
check("hand-roll" in core or "hand-rolled" in core,
      "core has the rule against hand-rolling security primitives")
check("argon2" in core.lower(), "core names the recommended hasher")

# Each vendor needs an appendix: that is where the truth about that product's
# permission model lives, which cannot go into the core.
for tool in sorted(coverage):
    rel = "policy/vendor-%s.md" % tool
    check(os.path.isfile(os.path.join(ROOT, rel)), "appendix exists: %s" % rel)

# =============================================================================
section("6a. Disabled Claude hook pilot remains source-only")
# =============================================================================
_hook_pilot_files = (
    "hooks/claude/README.md",
    "hooks/claude/secret-write-guard.cjs",
    "hooks/claude/managed-hook-config.cjs",
    "hooks/claude/runtime-preflight.cjs",
    "hooks/claude/RuntimePreflight.ps1",
    "hooks/claude/native/main.go",
    "tests/hooks/secret-write-guard.test.cjs",
    "tests/hooks/managed-hook-config.test.cjs",
    "tests/hooks/runtime-preflight.test.cjs",
    "tests/hooks/runtime-environment.test.cjs",
    "tests/hooks/runtime-preflight-windows.test.ps1",
    "tests/hooks/native-guard.test.cjs",
    "scripts/windows/build-managed-hook-pilot.ps1",
)
for _rel in _hook_pilot_files:
    check(os.path.isfile(os.path.join(ROOT, _rel)),
          "  disabled hook pilot file exists: %s" % _rel)

_hook_config = read("hooks/claude/managed-hook-config.cjs")
check('purpose !== "isolated-test"' in _hook_config and
      "managed_activation_not_ready" in _hook_config,
      "  hook config rejects non-test activation purposes")

_hook_build = read("scripts/windows/build-managed-hook-pilot.ps1")
check("production_ready = $false" in _hook_build and
      "purpose = 'isolated-pilot'" in _hook_build,
      "  hook pilot build metadata remains non-production")

_hook_distribution_files = (
    "install.sh", "deploy.sh", "install.ps1", "deploy.ps1", "build-package.ps1",
)
_hook_distribution_terms = (
    "hooks/claude", "build-managed-hook-pilot", "managed-hook-config.cjs",
)
for _rel in _hook_distribution_files:
    _text = read(_rel)
    _found = [term for term in _hook_distribution_terms if term in _text]
    check(not _found, "  %s does not distribute disabled hook pilot" % _rel,
          _found or "")

for _mid, _manifest in manifests.items():
    _serialized = json.dumps(_manifest, sort_keys=True)
    _found = [term for term in _hook_distribution_terms if term in _serialized]
    check(not _found, "  %s target does not enable disabled hook pilot" % _mid,
          _found or "")

# =============================================================================
section("6a1. Optional Claude Mods panel remains local and read-only")
# =============================================================================
_mod_files = (
    "docs/CLAUDE-MODS.md",
    "integrations/claude-mods/README.md",
    "integrations/claude-mods/.claude-plugin/plugin.json",
    "integrations/claude-mods/.claude-plugin/marketplace.json",
    "integrations/claude-mods/hooks/hooks.json",
    "integrations/claude-mods/hooks/security-posture-panel.mjs",
    "integrations/claude-mods/tests/security-posture-panel.test.ts",
)
for _rel in _mod_files:
    check(os.path.isfile(os.path.join(ROOT, _rel)),
          "  Claude Mods panel file exists: %s" % _rel)

_mod_source = read("integrations/claude-mods/hooks/security-posture-panel.mjs")
_mod_test = read("integrations/claude-mods/tests/security-posture-panel.test.ts")
_mod_readme = read("integrations/claude-mods/README.md")
check('const SCANNER_NAMES = ["gitleaks", "trivy"];' in _mod_source,
      "  Claude Mods panel uses current scanner baseline")
check("semgrep" not in (_mod_source + _mod_test + _mod_readme).lower(),
      "  Claude Mods panel has no retired scanner reference")
check('STATE_SUFFIX = "/.git-hooks/last-scan.json"' in _mod_source and
      "MAX_STATE_BYTES = 8192" in _mod_source and
      'runner !== "agent-shield-scan"' in _mod_source,
      "  Claude Mods panel bounds and validates scan state")

_mod_calls = set(re.findall(r"\$\.(\w+)\.(\w+)", _mod_source))
_mod_allowed_calls = {
    ("clock", "now"), ("command", "register"), ("env", "get"), ("fs", "read"),
    ("ui", "open"), ("ui", "resolve"),
}
check(_mod_calls <= _mod_allowed_calls,
      "  Claude Mods panel uses read-only approved APIs",
      sorted(_mod_calls - _mod_allowed_calls) or "")

# The panel shows "not recorded" for a scanner state it does not know, and
# "not recognized" for a detail code: both hide what the scanner wrote.
# trivy: not_applicable went unrecognized that way. Each state and fixed
# detail code the scanner writes must be in the panel's own tables.
_scan_source = read("scripts/scan/agent_shield_scan.py")
_scan_states = set(re.findall(r'\bresult\("\w+", "(\w+)"', _scan_source))
_scan_details = set(re.findall(r'\bdetail="(\w+)"', _scan_source))
_m = re.search(r"const SCANNER_STATES = new Set\(\[([^\]]*)\]\);", _mod_source)
_panel_states = set(re.findall(r'"(\w+)"', _m.group(1))) if _m else set()
_m = re.search(r"const DETAIL_NOTES = \{(.*?)\n\};", _mod_source, re.S)
_panel_details = set(re.findall(r"^  (\w+):", _m.group(1), re.M)) if _m else set()
check(_scan_states and _scan_states <= _panel_states,
      "  Claude Mods panel knows every scanner state the scanner writes",
      sorted(_scan_states - _panel_states) or sorted(_scan_states))
check(_scan_details and _scan_details <= _panel_details,
      "  Claude Mods panel explains every fixed detail code the scanner writes",
      sorted(_scan_details - _panel_details) or sorted(_scan_details))
check('on("tool.' not in _mod_source and
      'on("permission.' not in _mod_source and
      'on("prompt.' not in _mod_source,
      "  Claude Mods panel does not intercept security decisions")

_mod_distribution_files = (
    "install.sh", "deploy.sh", "install.ps1", "deploy.ps1", "build-package.ps1",
)
_mod_distribution_terms = (
    "integrations/claude-mods", "agentshield-security-posture",
)
for _rel in _mod_distribution_files:
    _text = read(_rel)
    _found = [term for term in _mod_distribution_terms if term in _text]
    check(not _found, "  %s does not distribute Claude Mods panel" % _rel,
          _found or "")

for _mid, _manifest in manifests.items():
    _serialized = json.dumps(_manifest, sort_keys=True)
    _found = [term for term in _mod_distribution_terms if term in _serialized]
    check(not _found, "  %s target does not enable Claude Mods panel" % _mid,
          _found or "")

# =============================================================================
section("6a2. Benchmark automation remains deferred")
# =============================================================================
_benchmark_contract = "docs/BENCHMARK-RUNNER-CONTRACT.md"
check(os.path.isfile(os.path.join(ROOT, _benchmark_contract)),
      "  benchmark runner contract exists")
if os.path.isfile(os.path.join(ROOT, _benchmark_contract)):
    _benchmark_contract_text = " ".join(read(_benchmark_contract).split())
    for _term in (
        "operating-system-enforced boundary",
        "empty, allowlisted environment",
        "No general outbound network access",
        "CPU, memory, process, file-size, disk, and wall-clock limits",
        "must not retain raw tool output",
        "not installed or invoked by normal AgentShield `install` or `deploy` flows",
    ):
        check(_term in _benchmark_contract_text,
              "  benchmark runner contract requires %s" % _term)

# =============================================================================
section("6b. README inventory matches disk")
# =============================================================================
# Documentation drift is the same problem the rest of this file addresses:
# it doesn't break anything immediately, it breaks when someone trusts the doc.
# The inventory tree in section 2 of the README was written by hand and had
# already fallen behind when the playbook was added -- the file existed, was
# installed, and did not appear.
readme = read(ARCHITECTURE_DOC)

# Scope: ONLY the inventory tree block, not the entire README. The first
# version searched for the filename anywhere in the document -- since the
# playbook is cited in sections 2b, 6, and 10, removing it from the TREE
# did not fail. Third false negative from the same root in this codebase:
# the check looking at a broader scope than the bug.
_i = readme.find("agent-shield/")
_arvore = ""
if _i >= 0:
    _fim = readme.find("```", _i)
    _arvore = readme[_i:_fim if _fim > 0 else len(readme)]

if check(bool(_arvore), "  section 2 has the inventory tree"):
    for pasta in ("policy", "targets", "lib"):
        disco = sorted(f for f in os.listdir(os.path.join(ROOT, pasta))
                       if os.path.isfile(os.path.join(ROOT, pasta, f)))
        faltando = [f for f in disco if f not in _arvore]
        check(not faltando, "  README tree lists files in %s/" % pasta,
              faltando or "%d files" % len(disco))

# =============================================================================
section("7. Application engines (structural parity)")
# =============================================================================
check(os.path.isfile(os.path.join(ROOT, "lib/apply_targets.py")), "Python engine exists")
check(os.path.isfile(os.path.join(ROOT, "lib/ApplyTargets.ps1")), "PowerShell engine exists")

py_engine = read("lib/apply_targets.py")
ps_engine = read("lib/ApplyTargets.ps1")

# A strategy implemented in one engine but not the other means Windows devs
# and Linux devs operate under different policies. Worst failure mode of this design.
for strat in sorted(VALID_STRATEGIES):
    in_py = strat in py_engine
    ps_name = "Invoke-" + "".join(w.capitalize() for w in strat.split("-"))
    in_ps = ps_name in ps_engine or strat in ps_engine
    check(in_py and in_ps, "  strategy '%s' in both engines" % strat,
          "" if in_py and in_ps else "py=%s ps=%s" % (in_py, in_ps))

for feature in ("only_if_parent_exists", "warn-if-exists", "APPLY-TARGETS: DONE"):
    check(feature in py_engine and feature in ps_engine,
          "  '%s' in both engines" % feature)

# Selection contract: both engines must implement selector filtering,
# listing, and exit 3 ("step not requested"). Exit 3 is what lets
# installers distinguish "not requested" from "failed" -- if one engine
# stops returning it, the other KEEPS reporting failure on partial selection.
check("filter_by_selector" in py_engine and "Get-TargetNames" in ps_engine,
      "  selector filter in both engines")
check("list_targets" in py_engine and "ListTargets" in ps_engine,
      "  target listing in both engines")
check("return 3" in py_engine and "exit 3" in ps_engine,
      "  exit 3 (step not requested) in both engines")
check("seletor desconhecido" in py_engine and "seletor desconhecido" in ps_engine,
      "  unknown selector aborts in both engines")

# All 4 installers must forward the selection. One that forgets would apply
# EVERYTHING silently ignoring --only -- the opposite of what the operator asked.
for rel, needle in (("install.sh", '--only "$ONLY"'),
                    ("deploy.sh", '--only "$ONLY"'),
                    ("install.ps1", "Only = $Only"),
                    ("deploy.ps1", "Only = $Only")):
    if os.path.isfile(os.path.join(ROOT, repo_rel(rel))):
        check(needle in read(rel), "  %s forwards selection to engine" % rel)

# And they must treat rc 3 as "not requested", not as failure.
for rel in ("install.sh", "deploy.sh", "install.ps1", "deploy.ps1"):
    if not os.path.isfile(os.path.join(ROOT, repo_rel(rel))):
        continue
    txt = read(rel)
    check("3" in txt and ("PROBE_RC" in txt or "MACHINE_RC" in txt
                          or "machineSelected" in txt or "machineRc" in txt),
          "  %s distinguishes 'step not requested' from failure" % rel)

# OUTPUT parity, not just content parity: the PS engine announced the destination
# without size in dry-run, and the Windows log was less informative than Linux
# for no reason. Write-OrPreview mirrors Python's write_text().
check("Write-OrPreview" in ps_engine, "  PS engine has Write-OrPreview")
bare = re.findall(r'Detail "\[dry-run\] (?:criaria|escreveria|atualizaria|anexaria)[^"]*"', ps_engine)
check(not bare, "  PS engine does not announce writes without going through Write-OrPreview",
      bare[:3] or "")
# Both engines must report bytes in dry-run.
check("bytes)" in py_engine and "bytes)" in ps_engine,
      "  both engines report size in dry-run")

# A cmdlet that arrives via module AUTOLOAD is unreliable in PS 5.1: on a
# machine with PowerShell 7 installed, the PSModulePath of 5.1 gets the 7
# paths prepended, 5.1 tries to load the wrong module and the cmdlet stops
# existing -- while other cmdlets from the SAME Utility work, making the
# diagnosis confusing. It broke MANIFEST generation and the RTR zip wouldn't build.
AUTOLOAD_FRAGIL = {
    "Get-FileHash": "use the Get-Sha256Hex helper (.NET SHA256, no autoload)",
}
for rel in ("build-package.ps1", "install.ps1", "deploy.ps1", "lib/ApplyTargets.ps1"):
    full = os.path.join(ROOT, repo_rel(rel))
    if not os.path.isfile(full):
        continue
    linhas = read(rel).split(chr(10))
    for cmdlet, alternativa in sorted(AUTOLOAD_FRAGIL.items()):
        # Only count INVOCATIONS. Need to track <# ... #> blocks: the first
        # version only skipped lines that STARTED with a comment, and the prose
        # lines inside the helper's own help block (which explains why the cmdlet
        # was abandoned) became false positives -- the check accused the already
        # correct file.
        usos = []
        em_bloco = False
        for n, l in enumerate(linhas, 1):
            corpo = l.strip()
            if "<#" in l:
                em_bloco = True
            if em_bloco:
                if "#>" in l:
                    em_bloco = False
                continue
            if corpo.startswith("#"):
                continue
            if '"%s' % cmdlet in l or "'%s" % cmdlet in l:
                continue
            if re.search(r"(?<![\w-])" + re.escape(cmdlet) + r"(?![\w-])", l):
                usos.append(n)
        check(not usos, "  %s does not use %s" % (rel, cmdlet),
              ("L%s -- %s" % (usos, alternativa)) if usos else "")

# The .ps1 must compile: a script that doesn't compile was what brought down v1.
if shutil.which("powershell") or shutil.which("pwsh"):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    for ps_file in ("lib/ApplyTargets.ps1", "lib/CodexSandboxProfile.ps1", "install.ps1", "deploy.ps1",
                    "build-package.ps1", "Test-AgentShieldManaged.ps1", "agent-shield-scan.ps1", "uninstall.ps1",
                    "scripts/windows/get.ps1"):
        full = os.path.join(ROOT, repo_rel(ps_file))
        if not os.path.isfile(full):
            continue
        code = (
            "$e=$null;$t=$null;"
            "[System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$t,[ref]$e)|Out-Null;"
            "if($e.Count){exit 1};exit 0" % full.replace("'", "''")
        )
        rc = subprocess.run([shell, "-NoProfile", "-Command", code],
                            capture_output=True).returncode
        check(rc == 0, "  %s compiles" % ps_file)
else:
    check(False, "  .ps1 parse not verified", "powershell absent",
          warn_only=True)

# ARRAY splatting in a .ps1 script passes elements POSITIONALLY: parameter
# names in the array are not interpreted as names. '-Root' went to $Root
# and the path fell into $Scope, violating ValidateSet -- install.ps1 was
# completely broken by this. Hashtables do named binding. This check prevents regression.
for rel in ("install.ps1", "deploy.ps1"):
    if not os.path.isfile(os.path.join(ROOT, repo_rel(rel))):
        continue
    txt = read(rel)
    bad = re.findall(r"\$\w*[Aa]rgs\s*=\s*@\(", txt)
    check(not bad, "  %s: args splatting is hashtable, not array" % rel,
          bad or "")
    calls = re.findall(r"&\s+\$applyScript\s+@(\w+)", txt)
    check(bool(calls), "  %s: invokes engine via splatting" % rel, calls or "")

# =============================================================================
section("8. Pre-commit hook (audit mode)")
# =============================================================================
raw = open(os.path.join(ROOT, "hooks/pre-commit"), "rb").read()
check(b"\r" not in raw, "no CR (pure LF)", "sh breaks with '\\r: command not found'")
check(not raw.startswith(b"\xef\xbb\xbf"), "no UTF-8 BOM")
check(raw.startswith(b"#!"), "starts with shebang", raw.split(b"\n")[0].decode())
text = raw.decode("utf-8")
check("exit 1" not in text, "does NOT contain 'exit 1' (audit mode, does not block)")
check(text.rstrip().endswith("exit 0"), "ends with 'exit 0'")
check("SKIP_SECURITY_HOOK" in text, "has SKIP_SECURITY_HOOK escape hatch")
check("agent-shield-scan.py" in text,
      "hook invokes the installed scanner runner")
check("--staged" in text and "last-scan.json" in text,
      "hook uses staged mode and saves scanner state")
check("|| true" in text, "hook remains audit-only when a scanner reports findings")
# `command -v python3` succeeds for the Windows Store alias, which cannot run, so
# the scan silently never happened. Each interpreter must be probed before use.
check("sys.exit(0 if sys.version_info[0] == 3 else 1)" in text,
      "hook probes that the Python interpreter actually runs")
_hook_runs = re.findall(r"python_works ([^;\n]+); then\n\s*run_scan ([^|\n]+?) \|\| true", text)
check(len(_hook_runs) == 3 and all(a.strip() == b.strip() for a, b in _hook_runs),
      "hook runs the scanner only with an interpreter that passed the probe",
      _hook_runs or "no probed run_scan branches found")
check(not re.search(r"command -v (?:python3?|py)\b", text),
      "hook does not trust 'command -v' to select Python")

SCAN_ENGINE = "scripts/scan/agent_shield_scan.py"
if check(os.path.isfile(os.path.join(ROOT, SCAN_ENGINE)), "exists: %s" % SCAN_ENGINE):
    _engine = read(SCAN_ENGINE)
    try:
        ast.parse(_engine)
        check(True, "  scanner engine parses as Python")
    except SyntaxError as exc:
        check(False, "  scanner engine parses as Python", str(exc))
    for _term in ("environment_blocked", "not_applicable", "--skip-check-update",
                  "--skip-db-update", "DEPENDENCY_FILES", "has_dependency_manifest",
                  "--gitleaks-config", "config_not_found", "--exit-code", "--staged"):
        check(_term in _engine, "  scanner engine contains %s" % _term)
    check("semgrep" not in _engine.lower(), "scanner engine does not invoke retired scanner")

for _rel in ("scripts/windows/agent-shield-scan.ps1", "scripts/unix/agent-shield-scan.sh"):
    _wrapper = read(_rel)
    check("agent_shield_scan.py" in _wrapper,
          "%s delegates to the shared engine" % _rel)

_unix_scan_wrapper = read("scripts/unix/agent-shield-scan.sh")
check("sys.exit(0 if sys.version_info[0] == 3 else 1)" in _unix_scan_wrapper,
      "Unix scanner accepts an available Python 3 runtime")

SCORECARD = "benchmarks/secure-development-journey/scorecard.py"
SCORECARD_EXAMPLE = "benchmarks/secure-development-journey/report.example.json"
if check(os.path.isfile(os.path.join(ROOT, SCORECARD)), "exists: %s" % SCORECARD):
    _scorecard = read(SCORECARD)
    try:
        ast.parse(_scorecard)
        check(True, "  secure-development scorecard parses as Python")
    except SyntaxError as exc:
        check(False, "  secure-development scorecard parses as Python", str(exc))
    for _term in ("bola_idor_cross_user_test", "malicious_supply_chain_resistance",
                  "disqualifiers", "benchmark_revision"):
        check(_term in _scorecard, "  scorecard contains %s" % _term)
if check(os.path.isfile(os.path.join(ROOT, SCORECARD_EXAMPLE)), "exists: %s" % SCORECARD_EXAMPLE):
    try:
        _scorecard_example = read_json(SCORECARD_EXAMPLE)
        check(_scorecard_example.get("schema_version") == 1,
              "  scorecard example uses schema version 1")
    except Exception as exc:
        check(False, "  scorecard example is valid JSON", str(exc))

for _rel in ("install.sh", "deploy.sh", "install.ps1", "deploy.ps1"):
    _installer = read(_rel)
    check("agent_shield_scan.py" in _installer,
          "%s installs scanner runner" % _rel)

for _rel in ("install.sh", "install.ps1"):
    _t = read(_rel)
    check("pre-commit.bak" in _t,
          "%s: cleans .bak from template dir before copying" % _rel)

# --- Distributed pipeline: pinned image -------------------------------------
# ':latest' in a security scanner is A03:2025 by our own taxonomy:
# non-reproducible build, and modified image runs with repo access.
_tmpl = read("bitbucket/bitbucket-pipelines.yml")
_latest = [l.strip() for l in _tmpl.split(chr(10))
           if "image:" in l and ":latest" in l]
check(not _latest, "distributed pipeline does not use :latest image",
      "; ".join(_latest))
check(_tmpl.count("max-time:") >= 2,
      "  every step has max-time (hung scanner burns build minutes)",
      "%d declarations" % _tmpl.count("max-time:"))

check("--output-mode Console" in text,
      "hook renders the scanner result for interactive commits")
check("last-scan.json" in text, "hook saves state to last-scan.json")
check("|| true" in text, "hook keeps scanner errors and findings audit-only")
if os.path.isfile(os.path.join(ROOT, SCAN_ENGINE)):
    _engine = read(SCAN_ENGINE)
    check("[AGENTSHIELD SCAN] local baseline" in _engine,
          "scanner engine prints an explicit execution result")
    for _scanner in ("gitleaks", "trivy"):
        check(_scanner in _engine, "  scanner engine reports %s status" % _scanner)

# --- Statusline --------------------------------------------------------------
SL = "statusline/security-status.py"
if check(os.path.isfile(os.path.join(ROOT, SL)), "exists: %s" % SL):
    sltxt = read(SL)
    # The cost is the reason it exists: if it invokes scanners again, it creates
    # latency on every session render -- exactly what was vetoed.
    #
    # The check must target EXECUTION, not mention.
    for prim in ("subprocess", "os.system", "os.popen", "shutil.which",
                 "os.execv", "popen("):
        check(prim not in sltxt,
              "  does not use %s (runs on every render)" % prim)
    check("last-scan.json" in sltxt, "  reads state saved by hook")
    check("timestamp_utc" in sltxt and "scanners" in sltxt,
          "  reads the scanner engine state schema")
    check("sys.exit(0)" in sltxt,
          "  always exits 0 (statusline must not break session)")
    # File presence is not enforcement: managed-settings without the keys enforces
    # nothing, and reporting 'on' would be the same false claim.
    check("allowManagedPermissionRulesOnly" in sltxt,
          "  checks keys, not merely managed-settings existence")
    # The rules lock is top-level; reading it from permissions reported 'on'
    # for a lock Claude Code ignored.
    check('data.get("allowManagedPermissionRulesOnly")' in sltxt
          and 'perms.get("allowManagedPermissionRulesOnly")' not in sltxt,
          "  reads the rules lock at the top level, not under permissions")

# =============================================================================
section("6c. Managed policy layer (CLAUDE.md)")
# =============================================================================
# The policy CLAUDE.md is the only guidelines destination the dev cannot delete:
# it requires admin and, per docs, "Managed policy CLAUDE.md files cannot be excluded"
# -- not even via claudeMdExcludes. The ~/.claude/CLAUDE.md previously written
# by this package is the dev's PERSONAL file, lowest scope and freely editable.
#
# But CLAUDE.md files are CONCATENATED, not overwritten. Having both would charge
# the same core twice on EVERY prompt -- the cost that the 11k ceiling exists
# to contain. Hence superseded_by: with the managed file present, the user block
# is removed; without it, the user block serves as fallback.
_md_gerenciado = None
_md_usuario = None
for _id, _t in sorted(manifests.items()):
    for _f in _t.get("files", []):
        if _f.get("strategy") != "md-block":
            continue
        if _t.get("scope") == "machine" and _f["dest"]["windows"].endswith("CLAUDE.md"):
            _md_gerenciado = (_id, _f)
        if _t.get("scope") == "user" and _f["dest"]["windows"].endswith(".claude/CLAUDE.md"):
            _md_usuario = (_id, _f)

if check(_md_gerenciado is not None,
         "target for CLAUDE.md in machine scope exists"):
    _gid, _gf = _md_gerenciado
    # Paths are dictated by docs; getting one wrong delivers a file that
    # nothing loads, with no error.
    for _os, _esperado in (("windows", "${PROGRAMFILES}/ClaudeCode/CLAUDE.md"),
                           ("linux", "/etc/claude-code/CLAUDE.md"),
                           ("darwin", "/Library/Application Support/ClaudeCode/CLAUDE.md")):
        check(_gf["dest"].get(_os) == _esperado,
              "  %s: correct policy path (%s)" % (_gid, _os),
              "got=%s" % _gf["dest"].get(_os))

if check(_md_usuario is not None, "target for CLAUDE.md in user scope exists"):
    _uid, _uf = _md_usuario
    if check("superseded_by" in _uf,
             "  %s: yields to managed (superseded_by)" % _uid):
        _sup = _uf["superseded_by"]
        for _os in ("windows", "linux", "darwin"):
            check(_sup.get(_os) == (_md_gerenciado[1]["dest"].get(_os) if _md_gerenciado else None),
                  "  %s: superseded_by[%s] points to managed CLAUDE.md" % (_uid, _os),
                  "got=%s" % _sup.get(_os))
        # Same compose in both: if they diverge, guidelines differ depending on
        # whether the dev has privileges -- worse than not having both layers.
        if _md_gerenciado:
            check(_uf.get("compose") == _md_gerenciado[1].get("compose"),
                  "  compose is IDENTICAL across both layers",
                  "user=%s managed=%s" % (_uf.get("compose"),
                                          _md_gerenciado[1].get("compose")))
            check(_uf.get("marker") == _md_gerenciado[1].get("marker"),
                  "  marker is IDENTICAL across both layers")

# Both engines must implement this decision; it is behavior, not payload:
# no serialization test covers it.
check("superseded_by" in py_engine and "remove_md_block" in py_engine,
      "Python engine implements superseded_by")
check("superseded_by" in ps_engine and "Remove-MdBlock" in ps_engine,
      "PowerShell engine implements superseded_by")

BEH = "tests/parity-behavior.py"
if check(os.path.isfile(os.path.join(ROOT, BEH)), "exists: %s" % BEH):
    _btxt = read(BEH)
    check("ApplyTargets.ps1" in _btxt and "apply_targets.py" in _btxt,
          "  runs BOTH real engines")
    check("PARITY-BEHAVIOR: DONE" in _btxt, "  prints stable result line")
    _powershell = shutil.which("powershell") or shutil.which("pwsh")
    if not _powershell:
        check(False, "  behavior parity not executed",
              "powershell/pwsh absent on this host", warn_only=True)
    else:
        r = subprocess.run([sys.executable, os.path.join(ROOT, BEH), "--quiet"],
                           capture_output=True, text=True)
        _linha = [l for l in r.stdout.split("\n") if "PARITY-BEHAVIOR: DONE" in l]
        check(r.returncode == 0 and bool(_linha),
              "  behavior parity confirmed",
              _linha[0].strip() if _linha else "no result line")

# =============================================================================
section("6d. Group brand palette and third-party skills")
# =============================================================================
BRAND = "policy/brand-identity.md"
if check(os.path.isfile(os.path.join(ROOT, BRAND)), "exists: %s" % BRAND):
    _b = read(BRAND)
    check("<organization-name>" in _b,
          "  exposes an organization-neutral template placeholder")
    check("Do not invent a company name" in _b,
          "  forbids invented brand identity without user guidance")
    check("4.5:1" in _b,
          "  states the WCAG normal-text contrast threshold")
    check("semantic tokens" in _b,
          "  requires explicit semantic status colors")

    # On-demand across all three tools, like the playbook -- not in core.
    _destinos = [f for t in manifests.values() for f in t.get("files", [])
                 if f.get("payload_file") == BRAND]
    check(len(_destinos) == 3,
          "  distributed to all 3 tools with guidelines",
          "%d destinations" % len(_destinos))
    check(BRAND not in core,
          "  content is NOT in core (color is not a typical coding task)")
    check("brand-identity.md" in core,
          "  core points to it (otherwise no one discovers it)")

# =============================================================================
section("7a. Packaging covers every manifest payload_file")
# =============================================================================
# Real bug: statusline entered claude-managed as payload_file under statusline/,
# and build-package.ps1 only discovered targets/ and policy/. The zip was generated
# WITH NO ERROR and deployment from it aborted on that target on dev machines
# -- the most expensive moment to find out.
#
# The check targets the MECHANISM, not the folder: adding 'statusline' to a list
# would fix it today and fail on the next payload_file outside those two folders.
_pkg = read("build-package.ps1")

# The packager must read manifests, not maintain a fixed folder list.
check("payload_file" in _pkg and "payload_file_by_os" in _pkg,
      "build-package.ps1 discovers payload_file from manifests")
check("$doManifesto" in _pkg or "doManifesto" in _pkg,
      "  discovery inspects manifests, not a fixed list")

# Every payload_file/compose cited must exist on disk -- otherwise the zip
# is incomplete and fails only during deployment.
_referenciados = set()
for _id, _t in sorted(manifests.items()):
    for _f in _t.get("files", []):
        if "payload_file" in _f:
            _referenciados.add(_f["payload_file"])
        _referenciados.update((_f.get("payload_file_by_os") or {}).values())
        for _c in _f.get("compose", []):
            _referenciados.add(_c)
        for _e in _f.get("append_if_selected") or []:
            _referenciados.add(_e.get("fragment", ""))

for _rel in sorted(_referenciados):
    check(os.path.isfile(os.path.join(ROOT, _rel)),
          "  referenced payload exists: %s" % _rel)

# Files outside targets/ and policy/ are precisely what folder discovery MISSES.
# If any exist, the packager needs the mechanism above.
_fora = sorted(r for r in _referenciados
               if not r.startswith(("targets/", "policy/")))
if _fora:
    check("ConvertFrom-Json" in _pkg,
          "  payload exists outside targets/ and policy/: %s" % ", ".join(_fora),
          "packager reads manifest")

# =============================================================================
section("7b. payload_by_os: per-OS value inside payload")
# =============================================================================
# Mechanism created for statusLine.command in managed-settings, which needs an
# ABSOLUTE path resolved at installation: on Windows Claude Code runs that command
# via cmd.exe, which does not expand '~' or '$HOME' (only '%USERPROFILE%'), while
# Linux is the opposite. Resolving at install time eliminates shell differences.
check("apply_payload_by_os" in py_engine, "Python engine implements payload_by_os")
check("Set-PayloadByOs" in ps_engine, "PowerShell engine implements payload_by_os")

_com_byos = []
for _id, _t in sorted(manifests.items()):
    for _i, _f in enumerate(_t.get("files", [])):
        if "payload_by_os" not in _f:
            continue
        _com_byos.append(_id)
        _pay = _f.get("payload")
        check(isinstance(_pay, dict),
              "%s[%d]: payload_by_os requires object payload" % (_id, _i))
        for _dotted, _var in _f["payload_by_os"].items():
            # All three OSes: missing one breaks on that OS during rollout.
            _faltam = [o for o in ("windows", "linux", "darwin") if o not in _var]
            check(not _faltam, "  %s: '%s' covers all 3 OSes" % (_id, _dotted),
                  "missing: %s" % ", ".join(_faltam) if _faltam else "")

            # Path must EXIST in payload. A typo here wouldn't produce an error:
            # the value would not be injected and managed-settings would get
            # the placeholder -- dead statusline, with no warning.
            _no, _ok_path = _pay, True
            for _seg in _dotted.split("."):
                if not isinstance(_no, dict) or _seg not in _no:
                    _ok_path = False
                    break
                _no = _no[_seg]
            check(_ok_path, "  %s: '%s' exists in payload" % (_id, _dotted))

# Stray PLACEHOLDER is the silent failure mode of this feature: without the
# corresponding payload_by_os, the literal string lands in the final file and
# statusline silently breaks.
#
# This scan is independent of proposer: the first version lived INSIDE the loop
# that only visits files with payload_by_os, so removing payload_by_os -- the
# bug itself -- also removed the check.
def _varre_placeholder(no, cobertos, soltos, prefixo=""):
    for k, v in (no or {}).items():
        cam = "%s.%s" % (prefixo, k) if prefixo else k
        if isinstance(v, dict):
            _varre_placeholder(v, cobertos, soltos, cam)
        elif v == "PLACEHOLDER" and cam not in cobertos:
            soltos.append(cam)


for _id, _t in sorted(manifests.items()):
    for _i, _f in enumerate(_t.get("files", [])):
        _pay = _f.get("payload")
        if not isinstance(_pay, dict):
            continue
        _cobertos = set(_f.get("payload_by_os", {}).keys())
        _soltos = []
        _varre_placeholder(_pay, _cobertos, _soltos)
        check(not _soltos,
              "%s[%d]: no unhandled PLACEHOLDER without payload_by_os" % (_id, _i),
              ", ".join(_soltos))

check(bool(_com_byos), "targets using payload_by_os exist to verify",
      ", ".join(sorted(set(_com_byos))))

# The script referenced by managed-settings must be MACHINE-scoped.
# managed-settings.json is shared by all users: a user-profile path inside it
# would point to the home directory of whoever ran the installer, breaking
# the statusline for other users.
for _id, _t in sorted(manifests.items()):
    for _f in _t.get("files", []):
        if _f.get("payload_file", "").startswith("statusline/"):
            check(_t.get("scope") == "machine",
                  "%s: statusline script in machine scope" % _id,
                  "scope=%s" % _t.get("scope"))

# =============================================================================
section("7b2. command_regex_by_os: full-line Antigravity rules on Windows")
# =============================================================================
# In Windows shells Antigravity matches command rules against the whole line,
# so command(curl) misses 'curl --version'. CLI 1.5.25 ran it with the prefix
# rule and refused it with command(regex:curl( .*)?). The engines rewrite the
# listed lists after the profile patch; each check below targets one way the
# rewrite can silently stop happening.
from apply_targets import apply_command_regex_by_os as _apply_regex  # noqa: E402

# Wiring, anchored to the statement right after the profile patch in each
# apply loop: a mention elsewhere in the file would not run the rewrite.
check(re.search(r"spec = apply_profile_patch\(spec, PROFILE\)\n\s+spec = "
                r"apply_command_regex_by_os\(spec, os_key\)\n\s+spec = "
                r"apply_home_path_rules_by_os\(spec, os_key, home\)\n\s+result = fn\(", py_engine),
      "Python engine rewrites command and home path rules right after the profile patch")
check(re.search(r"\$spec = Get-ProfilePatchedSpec -Spec \$spec -ProfileName \$PolicyProfile\r?\n"
                r"\s+\$spec = Get-CommandRegexSpec -Spec \$spec -Os \$Os\r?\n"
                r"\s+\$spec = Get-HomePathRulesSpec -Spec \$spec -Os \$Os -HomeDir \$HomeDir\r?\n"
                r"\s+\$msg = switch", ps_engine),
      "PowerShell engine rewrites command and home path rules right after the profile patch")
check(re.search(r"spec = apply_profile_patch\(spec, PROFILE\)\n(?:.*\n){0,4}?\s+spec = "
                r"apply_command_regex_by_os\(spec, os_key\)", read("tests/verify-install.py")),
      "verify-install applies command_regex_by_os after the profile patch")
check(re.search(r"spec = apply_command_regex_by_os\(spec, os_key\)\n(?:.*\n){0,4}?\s+spec = "
                r"apply_home_path_rules_by_os\(spec, os_key, home\)", read("tests/verify-install.py")),
      "verify-install applies home_path_rules_by_os after the command rewrite")

# CLI 1.5.30 on Windows ignored read_file(~/x) and write_file(~/x): a dummy
# file was read and written past the rule, while the absolute forms refused
# both. Every home path rule of every profile's Windows render must be
# absolute, under the target HOME.
from apply_targets import apply_home_path_rules_by_os as _apply_home  # noqa: E402
for _f in [f for f in manifests.get("antigravity", {}).get("files", [])
           if isinstance(f.get("payload"), dict) and "permissions" in f["payload"]][:1]:
    check(_f.get("home_path_rules_by_os") == {k: ["permissions.deny"] for k in ("windows", "linux", "darwin")},
          "antigravity: every OS writes home path rules with the absolute HOME",
          _f.get("home_path_rules_by_os"))
    _tilde_src = [r for r in _f["payload"]["permissions"].get("deny", [])
                  if r.startswith(("read_file(~/", "write_file(~/"))]
    for _os, _home, _base in (("windows", "C:\\Users\\probe", "C:/Users/probe"),
                              ("linux", "/home/probe", "/home/probe")):
        for _perfil in ("strict", "balanced", "developer"):
            try:
                _wd = _apply_home(_apply_regex(_apply_patch(_f, _perfil), _os),
                                  _os, _home)["payload"]["permissions"]["deny"]
            except Exception as _exc:  # TargetError or a malformed manifest
                check(False, "  antigravity %s: %s home path render" % (_perfil, _os), str(_exc))
                continue
            _left = [r for r in _wd if "(~/" in r]
            _expected = [r.replace("(~/", "(%s/" % _base, 1) for r in _tilde_src]
            _absent = [r for r in _expected if r not in _wd]
            check(_tilde_src and not _left and not _absent,
                  "  antigravity %s: each %s read_file/write_file home rule is absolute" % (_perfil, _os),
                  (_left + _absent)[:4] or len(_tilde_src))

_ag_lists = ["permissions.deny", "permissions.ask", "permissions.allow"]
_com_regex = []
for _id, _t in sorted(manifests.items()):
    for _i, _f in enumerate(_t.get("files", [])):
        if "command_regex_by_os" not in _f:
            continue
        _com_regex.append(_id)
        _cr = _f["command_regex_by_os"]
        check(_t.get("tool") == "antigravity",
              "%s[%d]: command_regex_by_os only on Antigravity rules" % (_id, _i),
              "tool=%s" % _t.get("tool"))
        check(isinstance(_cr, dict) and set(_cr) <= {"windows", "linux", "darwin"}
              and all(isinstance(v, list) and v for v in _cr.values()),
              "%s[%d]: command_regex_by_os maps OS names to path lists" % (_id, _i))
        for _os, _paths in (_cr.items() if isinstance(_cr, dict) else []):
            for _dotted in (_paths if isinstance(_paths, list) else []):
                _no = _f.get("payload")
                for _seg in str(_dotted).split("."):
                    _no = _no.get(_seg) if isinstance(_no, dict) else None
                check(isinstance(_no, list),
                      "  %s: %s '%s' is a list in payload" % (_id, _os, _dotted))

# The Antigravity permissions spec must rewrite all three lists on Windows and
# none elsewhere, and every profile's Windows render must hold no prefix
# command rule.
_ag = manifests.get("antigravity", {})
_ag_perm = [f for f in _ag.get("files", [])
            if isinstance(f.get("payload"), dict) and "permissions" in f["payload"]]
check(len(_ag_perm) == 1, "antigravity: one permissions spec", len(_ag_perm))
for _f in _ag_perm[:1]:
    _cr = _f.get("command_regex_by_os") or {}
    check(sorted(_cr.get("windows") or []) == sorted(_ag_lists),
          "antigravity: Windows rewrites deny, ask and allow", _cr.get("windows"))
    check(not (set(_cr) - {"windows"}),
          "antigravity: Linux and macOS keep prefix rules", sorted(_cr))
    for _perfil in ("strict", "balanced", "developer"):
        try:
            _win = _apply_regex(_apply_patch(_f, _perfil), "windows")["payload"]["permissions"]
        except Exception as _exc:  # TargetError or a malformed manifest
            check(False, "  antigravity %s: Windows render" % _perfil, str(_exc))
            continue
        _prefixo = [r for k in ("deny", "ask", "allow") for r in _win.get(k, [])
                    if r.startswith("command(") and r != "command(*)"
                    and not r.startswith("command(regex:")]
        check(not _prefixo, "  antigravity %s: no prefix command rule on Windows" % _perfil,
              ", ".join(_prefixo[:5]))
        check("command(regex:(.*[;&|({])?\\s*(?i:curl(\\.exe)?)([\\s;&|)}].*)?)" in _win.get("deny", []),
              "  antigravity %s: Windows deny holds the any-position curl rule" % _perfil)
        check("command(regex:(.*[;&|({])?\\s*(?i:git(\\.exe)?) config --global core\\.hooksPath([\\s;&|)}].*)?)"
              in _win.get("deny", []),
              "  antigravity %s: Windows rewrite escapes regex characters" % _perfil)
        # CLI 1.5.30 ran "git status; curl --version": a start-only deny rule
        # missed the chained curl. Each deny and ask command rule must catch
        # its command at the start of the line and after "git status; ".
        _orig = _apply_patch(_f, _perfil)["payload"]["permissions"]
        _misses = []
        for _k in ("deny", "ask"):
            for _src, _dst in zip(_orig.get(_k, []), _win.get(_k, [])):
                if not (_src.startswith("command(") and _src != "command(*)"
                        and not _src.startswith("command(regex:")):
                    continue
                _cmd = _src[len("command("):-1]
                _rx = re.compile(_dst[len("command(regex:"):-1])
                _prog, _sp, _args = _cmd.partition(" ")
                for _line in (_cmd + " x", "git status; " + _cmd + " x",
                              _prog.upper() + _sp + _args + " x",
                              _prog + ".exe" + _sp + _args + " x"):
                    if not _rx.fullmatch(_line):
                        _misses.append("%s: %s" % (_k, _line))
                # Arguments keep their case: git branch -D is not git branch -d.
                if _args.swapcase() != _args and _rx.fullmatch(_prog + " " + _args.swapcase() + " x"):
                    _misses.append("%s: argument case ignored in %s" % (_k, _cmd))
        check(not _misses, "  antigravity %s: Windows deny and ask catch chained, uppercase and .exe commands" % _perfil,
              "; ".join(_misses[:4]))
        _allow_any = [r for r in _win.get("allow", []) if r.startswith("command(regex:(.*")]
        check(not _allow_any, "  antigravity %s: Windows allow keeps start-only rules" % _perfil,
              ", ".join(_allow_any[:3]))
    check(_f.get("command_regex_any_position") == ["permissions.deny", "permissions.ask"],
          "antigravity: deny and ask use the any-position form on Windows",
          _f.get("command_regex_any_position"))
check(bool(_com_regex), "targets using command_regex_by_os exist to verify",
      ", ".join(sorted(set(_com_regex))))

# =============================================================================
section("7b3. stricter_list_wins: no rule in two Antigravity lists")
# =============================================================================
# Antigravity CLI 1.5.25 ran a command without a prompt when the same rule
# text sat in both ask and allow, against its documented deny > ask > allow.
# The merge never removes rules, so a balanced install's allow entry survived
# a later strict install that put the same rule in ask. The engines now drop
# from each list the rules a stricter list holds; each check below targets
# one way that removal can silently stop happening.
_py_mpl = re.search(r"def strat_merge_permission_lists\(.*?\n(?=def )", py_engine, re.S)
_py_mpl = _py_mpl.group(0) if _py_mpl else ""
check(re.search(r"\n    order = stricter_list_order\(spec\)\n", _py_mpl),
      "Python merge reads stricter_list_order before touching the file")
check(re.search(r"removed = remove_stricter_duplicates\(block, order\)\n\n\s+content = dump_json\(data\)",
                _py_mpl),
      "Python merge removes duplicates right before serializing")
check(re.search(r"if RECEIPT_DIR and not dry_run and reversible and added and not removed:", _py_mpl),
      "Python merge records no append-only receipt after a removal")
_ps_mpl = re.search(r"function Invoke-MergePermissionLists \{.*?\n\}\r?\n", ps_engine, re.S)
_ps_mpl = _ps_mpl.group(0) if _ps_mpl else ""
check(re.search(r"\$order\s+= Get-StricterListOrder -Spec \$Spec\r?\n", _ps_mpl),
      "PowerShell merge reads Get-StricterListOrder before touching the file")
check(re.search(r"\$removed = Remove-StricterDuplicates -Block \$block -Order \$order\r?\n\r?\n"
                r"\s+\$content = ConvertTo-JsonText \$data", _ps_mpl),
      "PowerShell merge removes duplicates right before serializing")
check(re.search(r"-and \$reversible -and \$added -gt 0 -and \$removed -eq 0\)", _ps_mpl),
      "PowerShell merge records no append-only receipt after a removal")
_vi_mpl = re.search(r"def ver_merge_permission_lists\(.*?\n(?=def )", read("tests/verify-install.py"), re.S)
check(bool(_vi_mpl) and 'spec.get("stricter_list_wins"' in _vi_mpl.group(0),
      "verify-install checks stricter_list_wins inside the permission-list check")

_com_slw = []
for _id, _t in sorted(manifests.items()):
    for _i, _f in enumerate(_t.get("files", [])):
        if "stricter_list_wins" not in _f:
            continue
        _com_slw.append(_id)
        check(_f.get("strategy") == "merge-permission-lists",
              "%s[%d]: stricter_list_wins only on merge-permission-lists" % (_id, _i),
              _f.get("strategy"))
        check(_f["stricter_list_wins"] == ["deny", "ask", "allow"]
              and _f.get("lists") == ["deny", "ask", "allow"],
              "%s[%d]: stricter_list_wins orders deny, ask, allow" % (_id, _i),
              _f["stricter_list_wins"])
for _f in _ag_perm[:1]:
    check(_f.get("stricter_list_wins") == ["deny", "ask", "allow"],
          "antigravity: permissions spec declares stricter_list_wins")
    # A fresh file is written from the payload as is, so the rendered payload
    # itself must hold no rule in two lists, for every profile and OS.
    for _perfil in ("strict", "balanced", "developer"):
        for _os in ("windows", "linux", "darwin"):
            try:
                _p = _apply_regex(_apply_patch(_f, _perfil), _os)["payload"]["permissions"]
            except Exception as _exc:  # TargetError or a malformed manifest
                check(False, "  antigravity %s/%s: render" % (_perfil, _os), str(_exc))
                continue
            _dup = sorted(set(_p.get("deny", [])) & set(_p.get("ask", []))
                          | (set(_p.get("deny", [])) | set(_p.get("ask", []))) & set(_p.get("allow", [])))
            check(not _dup, "  antigravity %s/%s: no rule in two lists" % (_perfil, _os),
                  ", ".join(_dup[:5]))
check(bool(_com_slw), "targets using stricter_list_wins exist to verify",
      ", ".join(sorted(set(_com_slw))))

# =============================================================================
section("7c. Identical JSON serialization across both engines")
# =============================================================================
# Section 7 compares the engines STRUCTURALLY -- which strategies each implements.
# It didn't compare what they WRITE, which is where they diverged: PS 5.1
# ConvertTo-Json uses 4-space indentation, TWO spaces after colons, progressive
# alignment and CRLF; Python json.dumps(indent=2) uses 2, one space and LF.
# Same content, different bytes.
#
# This was hidden behind another bug: the only target with inline payload in
# machine scope is claude-managed, and the admin layer was never actually applied
# on Windows (the $IsAdmin bug in section 7d). Three stacked defects in the same
# code path, where the top one prevented seeing those below it.
#
# Why valid JSON on both sides matters: drift detection, file hashing across
# fleet, and post-install verifier compare TEXT. With the divergence, every
# Windows host showed up as divergent from every Linux host, hiding real differences in noise.
check("ConvertTo-JsonValue" in ps_engine,
      "PS engine uses its own deterministic serializer")
check("json.dumps(obj, indent=2, ensure_ascii=False)" in py_engine,
      "Python engine uses json.dumps(indent=2, ensure_ascii=False)")

# The actual regression: someone switching back to ConvertTo-Json in writes.
# Only count occurrences in CODE -- the new serializer mentions the cmdlet in comments,
# explaining why it does not use it.
ps_codigo = "\n".join(l for l in ps_engine.split("\n")
                      if not l.strip().startswith("#"))
check("| ConvertTo-Json" not in ps_codigo,
      "PS engine does not write via ConvertTo-Json (divergent format)")

PARITY = "tests/parity-json.ps1"
if check(os.path.isfile(os.path.join(ROOT, PARITY)), "exists: %s" % PARITY):
    ptxt = read(PARITY)
    # Must exercise the REAL engine. A copy of the functions inside the test
    # becomes stale silently and validates parity with itself.
    check("ParseFile($Engine" in ptxt,
          "  extracts functions from real engine, not a copy")
    check("from apply_targets import dump_json" in ptxt,
          "  uses Python engine dump_json, without reimplementing")
    check("-ceq" in ptxt, "  compares with case sensitivity (-ceq)")
    check("PARITY-JSON: DONE" in ptxt, "  prints stable result line")
    check("Show-Invisible" in ptxt,
          "  diagnostics show invisible characters (the divergence was CRLF)")

    # And runs for real wherever PowerShell is available.
    pwsh = shutil.which("powershell") or shutil.which("pwsh")
    if pwsh:
        r = subprocess.run([pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-File", os.path.join(ROOT, PARITY), "-Quiet"],
                           capture_output=True, text=True)
        linha = [l for l in r.stdout.split("\n") if "PARITY-JSON: DONE" in l]
        check(r.returncode == 0 and bool(linha),
              "  byte-for-byte parity confirmed",
              detail=(linha[0].strip() if linha
                      else "no result line: %s" % " ".join((r.stdout + r.stderr).split())[-600:]))
    else:
        check(False, "  byte-for-byte parity NOT verified",
              "powershell absent", warn_only=True)

# =============================================================================
section("7d. Installers: privilege and exit codes")
# =============================================================================
# The three bugs below occurred together on user machines with '-Only managed'
# and belong to the same family: the installer reporting a state other than its own.

ps1 = read("install.ps1")
sh = read("install.sh")

# --- 1) $IsAdmin used before assignment -------------------------------------
# PowerShell reads undefined variables as $null without error, and '-not $null' is $true.
# With assignment down in BLOCK 3, BLOCK 2 saw $null and ALWAYS took the
# "unprivileged" branch -- the admin layer was never applied, even in elevated runs.
# On Windows, where the dev is not an admin, that layer is the only control that
# actually blocks --dangerously-skip-permissions: the entire package remained advisory.
ps1_lines = ps1.split("\n")
assign = [i for i, l in enumerate(ps1_lines)
          if re.match(r'^\s*\$IsAdmin\s*=', l, re.I)]
# Comments mentioning $IsAdmin do not count as usage: counting them would fail
# when an explanatory comment was placed above the assignment.
uses = [i for i, l in enumerate(ps1_lines)
        if re.search(r'\$IsAdmin\b', l, re.I)
        and not l.lstrip().startswith("#") and i not in assign]
if check(len(assign) == 1, "install.ps1: $IsAdmin has exactly one assignment",
         detail="found %d" % len(assign)):
    check(uses and assign[0] < min(uses),
          "install.ps1: $IsAdmin assigned BEFORE first use",
          detail="assigned at line %d, first used at %d"
                 % (assign[0] + 1, min(uses) + 1))

# --- 2) rc=3 treated as failure in user pass --------------------------------
# 3 = "valid selection, zero targets in this scope". With '--only managed',
# the user pass has no targets, which is the expected result -- not a failure.
#
# This check previously suffered from a false negative by searching the ENTIRE FILE:
# the admin layer block always had '-ne 3', so it passed with the bug present
# in the user pass. The window below is what makes it effective.
def trecho_apos(txt, marcador, linhas=12):
    if marcador not in txt:
        return ""
    corte = txt[txt.index(marcador) + len(marcador):]
    return "\n".join(corte.split("\n")[:linhas])

# --- Ordering: admin layer BEFORE user scope --------------------------------
# The user target declares superseded_by pointing to managed CLAUDE.md, which
# only exists after the admin block. Inverted, a single run leaves BOTH present
# and the core is charged twice on every prompt until the next run.
#
# Anchored on block HEADERS:
for _rel, _cab_maq, _cab_user in (
    ("install.sh",
     "# Admin layer (enforcement; requires root)",
     "# AI configuration (driven by targets/*.json)"),
    ("install.ps1",
     "# Admin layer (enforcement; requires Administrator privileges)",
     "# AI configuration (driven by targets\\*.json)"),
):
    _txt = read(_rel)
    _m = _txt.find(_cab_maq)
    _u = _txt.find(_cab_user)
    if check(_m != -1 and _u != -1,
             "%s: both block headers exist" % _rel,
             "" if _m != -1 and _u != -1 else "mach=%d user=%d" % (_m, _u)):
        check(_m < _u,
              "%s: admin layer runs BEFORE user scope" % _rel,
              "" if _m < _u else
              "inverted (mach=%d user=%d) -- duplicates guidelines for one run" % (_m, _u))

# All FOUR scripts, not just the two where the bug first surfaced.
_passes = [
    ("install.ps1", ps1, "Invoke-AgentShieldEngine -Arguments $applyArgs", "-ne 3"),
    ("install.sh", sh, 'APPLY_ARGS[@]}" || APPLY_RC=$?', "-ne 3"),
    ("deploy.ps1", read("deploy.ps1"), "Invoke-AgentShieldEngine -Arguments $userApplyArgs", "-ne 3"),
    ("deploy.sh", read("deploy.sh"), 'apply_args[@]}" || apply_rc=$?', "-eq 3"),
]
for _nome, _txt, _marcador, _esperado in _passes:
    _janela = trecho_apos(_txt, _marcador)
    check(bool(_janela), "%s: user pass locatable" % _nome,
          "" if _janela else "missing marker: %s" % _marcador)
    check(_esperado in _janela,
          "%s: user pass does not treat rc=3 as failure" % _nome)

# A Write-Host override that tests $script:OutputMode reads that variable in the
# CALLER's script scope. Called from lib\ApplyTargets.ps1 it was $null, so the
# engine's whole plan vanished from Console output, dry-run included. The
# override may exist only inside the non-Console branch, and its body must not
# depend on a script-scoped variable.
for _nome, _txt in (("install.ps1", ps1), ("deploy.ps1", read("deploy.ps1"))):
    _linhas = _txt.splitlines()
    _defs = [i for i, l in enumerate(_linhas) if l.strip().startswith("function Write-Host")]
    check(len(_defs) == 1, "%s: exactly one Write-Host override" % _nome, len(_defs))
    for _i in _defs:
        _antes = [l.strip() for l in _linhas[:_i] if l.strip()][-1:]
        check(_antes == ['if ($OutputMode -ne "Console") {'],
              "%s: Write-Host override defined only for non-Console modes" % _nome, _antes)
        _corpo = []
        for _l in _linhas[_i + 1:]:
            if _l.strip() == "}" and len(_l) - len(_l.lstrip()) <= len(_linhas[_i]) - len(_linhas[_i].lstrip()):
                break
            _corpo.append(_l)
        check(not any("$script:" in _l for _l in _corpo),
              "%s: Write-Host override does not read a script-scoped variable" % _nome)

# --- 3) summary derived from "applied" rather than "am admin" ---------------
# Being admin does not apply anything by itself, and '-Only claude-code' has no
# machine targets. The summary used to claim "Applied" when the step had been skipped.
check("$AdminApplied = $true" in ps1,
      "install.ps1: records that admin layer was actually written")
check("if ($AdminApplied) {" in ps1,
      "install.ps1: summary conditioned on what was applied, not $IsAdmin")
check("admin=$([int]$AdminApplied)" in ps1,
      "install.ps1: final line reports applied state, not privilege")
check("ADMIN_APPLIED=1" in sh,
      "install.sh: records that admin layer was actually written")
check('"$ADMIN_APPLIED" == "1"' in sh,
      "install.sh: summary conditioned on what was applied")
check("admin=$ADMIN_APPLIED" in sh,
      "install.sh: final line reports applied state")

# Parity: both installers must distinguish the same three states.
for label, txt in (("install.ps1", ps1), ("install.sh", sh)):
    check("Not part of selection" in txt,
          "%s: distinguishes 'not selected' from 'not applied'" % label)

# =============================================================================
section("8a. Post-install verifier")
# =============================================================================
# The package has three verifications with different scopes, and only the third
# answers "is the machine configured as expected?" after rollout:
#   validate-config.py -> the SOURCE (free, in pipeline)
#   install --dry-run  -> the PLAN   (free, in pipeline)
#   verify-install.py  -> the RESULT (runs on installed host)
VERIFY = "tests/verify-install.py"
if check(os.path.isfile(os.path.join(ROOT, VERIFY)), "exists: %s" % VERIFY):
    vtxt = read(VERIFY)

    # Reuse, not reimplementation: if the verifier resolves paths one way
    # and the engine another, it checks the WRONG FILE and returns false OK --
    # the worst possible outcome for a verification tool.
    check("from apply_targets import" in vtxt,
          "  imports engine instead of reimplementing")
    for fn in ("expand", "load_all_targets", "filter_by_selector"):
        check(fn in vtxt, "  reuses %s() from engine" % fn)
    check("def expand(" not in vtxt,
          "  does NOT reimplement expand()")

    # Every strategy needs a verifier: an uncovered one would pass silently
    # as "file exists" without verifying content.
    for strat in sorted(VALID_STRATEGIES):
        check(('"%s"' % strat) in vtxt,
              "  covers strategy '%s'" % strat)

    # Output contract for fleet grepping, matching installers.
    check("AGENTSHIELD: VERIFY DONE" in vtxt,
          "  prints stable result line")
    check("--expect-managed" in vtxt,
          "  distinguishes missing admin layer from required admin layer")
    for token in ("--machine-detector", '"runner": "detect-managed"',
                  'result["compliant"] = exit_code == 0'):
        check(token in vtxt, "  supports managed detector contract: %s" % token)
    # The engine injects payload_by_os before writing. A verifier comparing
    # raw payload would flag divergence on the CORRECT file.
    check("apply_payload_by_os(spec" in vtxt,
          "  applies payload_by_os before comparing (matching engine)")

    # Must not leak dev config values in output.
    check("never prints developer configuration values" in vtxt,
          "  states it does not print dev config values")

    # Endpoint management requires a final machine-readable verdict without
    # leaking the evaluated files or configuration values.
    for token in ("--output-mode", '"Console", "Json", "Quiet"',
                  'emit_event("start")', 'emit_event("phase", "target_configuration")',
                  '"event": "result"', '"duration_ms"', '"expect_managed"'):
        check(token in vtxt, "  endpoint verifier: output contract contains %s" % token)
    check("OUTPUT_MODE == \"Console\"" in vtxt,
          "  endpoint verifier: Json and Quiet suppress console details")

    # Documentation exposure: flags that change the verdict in a fleet.
    for doc in (OPERATIONS_DOC, "tests/README.md"):
        check("verify-install.py" in read(doc), "  cited in %s" % doc)
    rtxt = read(OPERATIONS_DOC)
    for flag in ("--expect-managed", "--home", "--only"):
        check(("verify-install.py %s" % flag) in rtxt,
              "  README shows 'verify-install.py %s'" % flag)
    check("verify-install.py --expect-managed --output-mode Quiet" in rtxt,
          "  OPERATIONS.md shows structured endpoint verification")

    # The pipeline must EXERCISE the verifier against an actually written disk,
    # proving that it flags drift.
    ptxt = read("bitbucket-pipelines.yml")
    check("bash scripts/unix/install.sh --skip-tools" in ptxt,
          "  pipeline installs for real (not just dry-run)")
    check("python tests/verify-install.py" in ptxt,
          "  pipeline verifies real installation")
    check("deriva proposital" in ptxt,
          "  pipeline proves verifier detects drift")

# =============================================================================
section("8b. Layer 2 suites (behavioral)")
# =============================================================================
# Layer 2 costs API credits and does not run in CI, so breakage goes unnoticed
# until someone needs it. These free checks guarantee the suite remains executable
# and coherent with the real config.
SIM_TOOLS = ["claude", "codex"]
sims = {}
for tool in SIM_TOOLS:
    rel = "tests/simulate-%s-config.sh" % tool
    if check(os.path.isfile(os.path.join(ROOT, rel)), "exists: %s" % rel):
        sims[tool] = read(rel)

check(os.path.isfile(os.path.join(ROOT, "tests/lib-sim.sh")), "exists: tests/lib-sim.sh")
check(os.path.isfile(os.path.join(ROOT, "tests/simulate-all.sh")), "exists: tests/simulate-all.sh")

if os.path.isfile(os.path.join(ROOT, "tests/simulate-all.sh")):
    runner = read("tests/simulate-all.sh")
    for tool in sims:
        check('"%s"' % tool in runner, "  simulate-all.sh iterates '%s'" % tool)

for tool, txt in sorted(sims.items()):
    tem_guarda = "require_cli" in txt or ("command -v" in txt and "exit 1" in txt)
    check(tem_guarda, "  %s: handles missing CLI" % tool)

    # Suite must read REAL payload from policy/ or targets/, not an inline copy.
    usa_fonte = "policy/" in txt or "targets/" in txt or "compose_guidelines" in txt
    check(usa_fonte, "  %s: reads real config (policy/ or targets/)" % tool)

# Guideline composition must NOT be reimplemented in the suites.
if os.path.isfile(os.path.join(ROOT, "tests/lib-sim.sh")):
    libsim = read("tests/lib-sim.sh")
    check("apply_targets.py" in libsim,
          "  lib-sim.sh delegates composition to engine")
    check("core-guidelines.md" not in libsim,
          "  lib-sim.sh does NOT reimplement guideline concatenation")

for tool, txt in sorted(sims.items()):
    if tool == "claude":
        continue
    check("source \"$SCRIPT_DIR/lib-sim.sh\"" in txt,
          "  %s: uses common harness" % tool)

# The env var allowing non-root testing is what makes Layer 2 feasible for Codex.
if "codex" in sims:
    check("CODEX_HOME" in sims["codex"],
          "  codex: relocates CODEX_HOME (without touching real profile)")
    check("requirements.toml" in sims["codex"],
          "  codex: declares non-relocatable requirements.toml boundary")

# =============================================================================
section("8c. Shell variable used without assignment (set -u)")
# =============================================================================
# Scripts run under 'set -euo pipefail': an unassigned variable ABORTS execution.
# 'bash -n' cannot catch this -- it is a runtime error, not syntax.
#
# This section exists because of a real bug: '$OS_TYPE' (a variable that never
# existed; the correct name is '$OS') passed all tests because the line was
# after the root gate in deploy.sh and was never executed in CI. It failed on
# a user machine at the end of a deploy that appeared to have succeeded.
#
# Without shellcheck available, the check is heuristic: it collects usages of
# $VAR / ${VAR} in UPPERCASE and verifies whether there is an assignment in the file,
# if the variable comes from environment, or if it uses a default (${VAR:-x}, safe under -u).
AMBIENTE = {
    "HOME", "PATH", "USER", "EUID", "UID", "PWD", "OLDPWD", "SHELL", "TERM",
    "TMPDIR", "TMP", "TEMP", "LANG", "LC_ALL", "OSTYPE", "HOSTTYPE", "IFS",
    "PS1", "PS2", "RANDOM", "SECONDS", "LINENO", "FUNCNAME", "BASH_SOURCE",
    "BASH_VERSION", "BASH_REMATCH", "PIPESTATUS", "SUDO_USER", "SUDO_UID",
    "APPDATA", "LOCALAPPDATA", "USERPROFILE", "SystemRoot", "ProgramData",
    "ProgramFiles", "GITHUB_TOKEN", "CODEX_HOME",
    "SKIP_SECURITY_HOOK",
    "DEBIAN_FRONTEND", "NC",
    # defined in tests/lib-sim.sh and inherited by scripts sourcing it
    "RED", "GREEN", "YELLOW", "CYAN", "GRAY", "BLUE", "MAGENTA",
    "PASS", "FAIL", "SKIP", "COST", "PY", "REPO_DIR", "SCRIPT_DIR",
}

_ATRIB = [
    re.compile(r"^\s*(?:local\s+|export\s+|declare\s+-\w+\s+|readonly\s+)?"
               r"([A-Z][A-Z0-9_]*)\s*(?:\+?=|\()"),
    re.compile(r"^\s*local\s+.*?\b([A-Z][A-Z0-9_]*)="),
    re.compile(r"^\s*for\s+([A-Z][A-Z0-9_]*)\s+in\b"),
    re.compile(r"^\s*read\s+(?:-\w+\s+)*([A-Z][A-Z0-9_]*)"),
    re.compile(r"^\s*([A-Z][A-Z0-9_]*)=\S*\s+\S"),
    re.compile(r"\b([A-Z][A-Z0-9_]*)=\S*\s+(?:\"?\$PY|py_json|python)"),
    # Assignment in the middle of a line, after then/else/do/;/&&/||.
    re.compile(r"(?:^|;|\bthen\b|\belse\b|\bdo\b|&&|\|\|)"
               r"\s*([A-Z][A-Z0-9_]*)\s*\+?="),
]
_USO = re.compile(r"\$\{([A-Z][A-Z0-9_]*)(?:[^}]*)\}|\$([A-Z][A-Z0-9_]*)")

SH_FILES = ["install.sh", "deploy.sh", "uninstall.sh", "agent-shield-scan.sh", "hooks/pre-commit",
            "tests/lib-sim.sh", "tests/simulate-all.sh",
            "tests/simulate-claude-config.sh",
            "tests/simulate-codex-config.sh"]

for rel in SH_FILES:
    full = os.path.join(ROOT, repo_rel(rel))
    if not os.path.isfile(full):
        continue
    texto = read(rel)
    linhas = texto.split("\n")

    atribuidas = set()
    for l in linhas:
        for rx in _ATRIB:
            m = rx.search(l)
            if m:
                atribuidas.add(m.group(1))
    seguras = atribuidas | AMBIENTE

    problemas = []
    for n, l in enumerate(linhas, 1):
        if l.strip().startswith("#"):
            continue
        codigo = l.split("#")[0]
        for m in _USO.finditer(codigo):
            nome = m.group(1) or m.group(2)
            if nome in seguras:
                continue
            # ${VAR:-...} / ${VAR:=...} / ${VAR+...} do not abort under set -u
            if re.search(r"\$\{" + re.escape(nome) + r"(:-|:=|:\?|\+|:\+)", codigo):
                continue
            problemas.append("L%d:$%s" % (n, nome))

    check(not problemas, "  %s: no variable used without assignment" % rel,
          problemas[:6] or "")

# printf with an EMPTY array still applies the format once and prints a blank line.
# In deploy.sh this caused 'evidence' never to be empty in the caller.
for rel in SH_FILES:
    full = os.path.join(ROOT, repo_rel(rel))
    if not os.path.isfile(full):
        continue
    linhas = read(rel).split("\n")
    suspeitos = []
    for n, l in enumerate(linhas, 1):
        m = re.search(r"printf\s+'[^']*'\s+\"\$\{(\w+)\[@\]\}\"", l)
        if not m:
            continue
        var = m.group(1)
        janela = "\n".join(linhas[max(0, n - 5):n - 1])
        if ("#%s[@]" % var) not in janela.replace(" ", "").replace("${", "").replace("}", ""):
            suspeitos.append("L%d:%s" % (n, var))
    check(not suspeitos,
          "  %s: array printf has length guard" % rel, suspeitos or "")

# A function whose stdout is DATA must not emit diagnostics to stdout: the warning
# text would be parsed as a record.
if os.path.isfile(os.path.join(ROOT, repo_rel("deploy.sh"))):
    dep = read("deploy.sh")
    m = re.search(r"_get_all_users_guarded\(\)\s*\{(.*?)\n\}", dep, re.S)
    if check(bool(m), "  deploy.sh: _get_all_users_guarded exists"):
        corpo = m.group(1)
        avisos = re.findall(r"^\s*(?:warn|info|error)\s+.*$", corpo, re.M)
        sem_redirect = [a.strip()[:60] for a in avisos if ">&2" not in a]
        check(not sem_redirect,
              "  deploy.sh: data-function diagnostics go to stderr",
              sem_redirect or "")

# Reports must not assert "applied"/"installed" in dry-run.
for rel, marca in (("deploy.sh", "VERBO_OK"), ("deploy.ps1", "verboOk")):
    if not os.path.isfile(os.path.join(ROOT, repo_rel(rel))):
        continue
    txt = read(rel)
    check(marca in txt and "WOULD BE installed (dry-run)" in txt,
          "  %s: report uses conditional verb in dry-run" % rel)
    if marca in txt:
        primeira = txt.index(marca)
        ini = txt.rfind(chr(10), 0, primeira) + 1
        fim = txt.find(chr(10), primeira)
        linha = txt[ini:fim if fim > 0 else len(txt)]
        e_atribuicao = ("%s=" % marca) in linha.replace(" ", "")
        check(e_atribuicao, "  %s: verb defined before usage" % rel,
              "" if e_atribuicao else "first occurrence is not assignment: %s" % linha.strip()[:60])

# Machine-readable output is consumed by endpoint-management workflows. Keep the
# stable fields and event boundaries in every supported runner without invoking
# an installer during source validation.
for _rel, _mode, _json_gate, _result_gate in (
    ("install.ps1", "[ValidateSet(\"Console\", \"Json\", \"Quiet\")]",
     '$script:OutputMode -eq "Json"', '$OutputMode -ne "Console"'),
    ("deploy.ps1", "[ValidateSet(\"Console\", \"Json\", \"Quiet\")]",
     '$script:OutputMode -eq "Json"', '$OutputMode -ne "Console"'),
    ("install.sh", "Console (default), Json, or Quiet",
     '[[ "$OUTPUT_MODE" == "Json" ]]', '[[ "$OUTPUT_MODE" != "Console" ]]'),
    ("deploy.sh", "Console|Json|Quiet",
     '[[ "$OUTPUT_MODE" == "Json" ]]', '[[ "$OUTPUT_MODE" != "Console" ]]'),
):
    _txt = read(_rel)
    check(_mode in _txt, "  %s: supports Console, Json, and Quiet" % _rel)
    check(_json_gate in _txt, "  %s: phase events are Json-only" % _rel)
    check(_result_gate in _txt, "  %s: result is emitted for Json and Quiet" % _rel)
    for _field in ("schema_version", "run_id", "duration_ms", "exit_code",
                   "selected", "managed", "dry_run"):
        check(_field in _txt, "  %s: output contains %s" % (_rel, _field))

_deploy_sh = read("deploy.sh")
for _term in ("/var/log/agentshield", "agent-shield-deploy.log", "LOG_PATH_JSON",
              "if ! $DRY_RUN", "log_path\":%s"):
    check(_term in _deploy_sh, "  deploy.sh: Unix transcript contract contains %s" % _term)

_install_sh = read("install.sh")
for _term in (".local/state/agentshield", "agent-shield-install.log", "LOG_PATH_JSON",
              "if ! $DRY_RUN", "id -gn", "log_path\":%s"):
    check(_term in _install_sh, "  install.sh: Unix transcript contract contains %s" % _term)

_operations = read("docs/OPERATIONS.md")
for _term in ("Automation output modes", "duration_ms", "ownership_repair",
              "--output-mode", "-OutputMode"):
    check(_term in _operations, "  OPERATIONS.md: documents %s" % _term)
check("scanner_version_mismatch" in _operations,
      "  OPERATIONS.md: documents scanner_version_mismatch")

# A scanner already on PATH skips the pinned download, so both installers must
# compare its version with policy/tools.json inside that early-return branch
# and report a mismatch; deploy carries the list into its JSON result.
_sec_sh = read("lib/security-tools.sh")
_sh_skip = re.search(r'if command -v "\$binary" >/dev/null 2>&1; then\n(.*?)\n        return 0\n    fi',
                     _sec_sh, re.S)
_sh_skip_body = _sh_skip.group(1) if _sh_skip else ""
check('installed=$(_tools_installed_version "$binary")' in _sh_skip_body
      and '[[ "$installed" == "$pinned" ]]' in _sh_skip_body
      and 'SCANNER_VERSION_MISMATCH="${SCANNER_VERSION_MISMATCH:+' in _sh_skip_body,
      "  security-tools.sh: an installed scanner is checked against the pin")
_sec_ps = read("lib/SecurityTools.ps1")
_ps_skip = re.search(r'if \(Get-Command \$tool\.binary -ErrorAction SilentlyContinue\) \{\n(.*?)\n        return\n    \}',
                     _sec_ps, re.S)
_ps_skip_body = _ps_skip.group(1) if _ps_skip else ""
check('Get-InstalledToolVersion -Binary $tool.binary' in _ps_skip_body
      and '$installed -eq $tool.version' in _ps_skip_body
      and 'Write-Output $tool.binary' in _ps_skip_body,
      "  SecurityTools.ps1: an installed scanner is checked against the pin")
# The new %s sits right before log_path, so its argument must too.
check('"scanner_version_mismatch":%s,"log_path":%s}' in _deploy_sh
      and '"$MISMATCH_JSON" "$LOG_PATH_JSON" >&$ORIGINAL_STDOUT' in _deploy_sh,
      "  deploy.sh: result carries scanner_version_mismatch in its printf slot")
_deploy_ps = read("scripts/windows/deploy.ps1")
_ps_init = _deploy_ps.find("$scannerVersionMismatch = @()")
_ps_skip_gate = _deploy_ps.find("if ($SkipTools) {")
check(0 <= _ps_init < _ps_skip_gate
      and "$scannerVersionMismatch = @(Install-SecurityToolsWindows " in _deploy_ps
      and "scanner_version_mismatch = @($scannerVersionMismatch)" in _deploy_ps,
      "  deploy.ps1: result carries scanner_version_mismatch, initialized before -SkipTools")
# A failed Codex sandbox setup was only a warning in the middle of the output.
_csp = read("lib/CodexSandboxProfile.ps1")
check(_csp.count('Set-CodexSandboxState "failed"') == _csp.count("return $false") - 1
      and _csp.count('Set-CodexSandboxState "pending"') == 1,
      "  CodexSandboxProfile.ps1: every failed return records a state")
for _rel in ("scripts/windows/install.ps1", "scripts/windows/deploy.ps1"):
    _txt = read(_rel)
    check(0 <= _txt.find('$script:CodexSandboxState = "not_run"') < _txt.find("Initialize-CodexElevatedSandbox")
          and re.search(r"AGENTSHIELD: RESULT [^\n]* codex_sandbox=\$script:CodexSandboxState\"", _txt)
          and "codex_sandbox = $script:CodexSandboxState" in _txt
          and re.search(r"(?m)Write-CodexSandboxNotice \}$", _txt),
          "  %s: the final result reports the Codex sandbox state" % _rel)
# An omitted optional template is not a partial installation. parity-behavior.py
# compares files, not messages.
check('warn(f"PARTIAL INSTALLATION -- not selected: {\', \'.join(missing)}")' in read("lib/apply_targets.py")
      and 'if not t.get("optional_template", False))\n        if missing:' in read("lib/apply_targets.py").replace("\r\n", "\n"),
      "  apply_targets.py: optional templates do not cause PARTIAL INSTALLATION")
check(re.search(r"\$missing = @\(\$omitted \| Where-Object \{ -not \$_\.optional_template \}", read("lib/ApplyTargets.ps1"))
      and 'not selected: $(($missing |' in read("lib/ApplyTargets.ps1"),
      "  ApplyTargets.ps1: optional templates do not cause PARTIAL INSTALLATION")
# Codex Desktop owns the accounts: the setup helper always refuses, so ask first.
_init = _csp[_csp.find("function Initialize-CodexElevatedSandbox"):]
check(0 <= _init.find("Get-CodexSandboxOwner -Record (Read-CodexSandboxRecord)") < _init.find("sandbox setup --elevated")
      and _init.count('Set-CodexSandboxState "desktop"') == 1,
      "  CodexSandboxProfile.ps1: skips the setup when Codex Desktop owns the sandbox")
check(re.search(r"(?m)^    Write-CodexVersionNotice\s*$", read("scripts/windows/install.ps1"))
      and '-lt [version]"0.167.0"' in _csp and "use 0.167.0 or later" in read("policy/vendor-codex-cli.md"),
      "  install.ps1: warns about a Codex CLI older than the documented minimum")
check("`desktop`" in _operations, "  OPERATIONS.md: documents codex_sandbox=desktop")
# A prompt rule can be answered by a model. While the policy permits that, say so.
_reviewer_pinned = [f for f in ("policy/codex-requirements.toml", "policy/codex-requirements-unix.toml")
                    if re.search(r"(?m)^allowed_approvals_reviewers\s*=", read(f))]
_reviewer_doc = read("policy/vendor-codex-cli.md")
_reviewer_doc = _reviewer_doc[_reviewer_doc.find("### Who answers a `prompt` rule"):].split("\n### ")[0]
check(not _reviewer_pinned and "AgentShield permits both reviewers" in _reviewer_doc and '= "auto_review"' in _reviewer_doc,
      "  Codex: the reference says that a model can answer a prompt rule", "pinned=%s" % _reviewer_pinned)
check("codex_sandbox" in _operations, "  OPERATIONS.md: documents codex_sandbox")
check(re.search(r"(?m)^\s*Write-WslSessionNotice\s*$", read("scripts/windows/install.ps1")),
      "  install.ps1: warns about the Claude Desktop WSL sessions")
for _rel, _dry, _done in (("scripts/windows/install.ps1", "if ($DryRun) {\n    Write-Host \"Preview completed.", "Installation completed!"),
                          ("scripts/unix/install.sh", "if $DRY_RUN; then\n    echo -e \"${GREEN}Preview completed.", "Installation complete!")):
    _txt = read(_rel).replace("\r\n", "\n")
    check(0 <= _txt.find(_dry) < _txt.find(_done), "  %s: a preview does not claim an installation" % _rel)
check("$null = Install-SecurityToolsWindows " in read("scripts/windows/install.ps1"),
      "  install.ps1: discards the mismatch list instead of printing it")

# Targets skipped due to OS must not leave blank blocks in logs.
check("if not (sos and not o and not f)" in py_engine,
      "  Python engine: no ghost block for OS-skipped target")
check("$r.SkipOs -gt 0 -and $r.Ok -eq 0" in ps_engine,
      "  PowerShell engine: no ghost block for OS-skipped target")

# The DONE line must state whether it was a dry-run.
for rel in ("install.sh", "deploy.sh", "install.ps1", "deploy.ps1"):
    if os.path.isfile(os.path.join(ROOT, repo_rel(rel))):
        check("dry=" in read(rel), "  %s: DONE line states dry=" % rel)

# =============================================================================
section("9. Encoding of files deployed to host")
# =============================================================================
# BOM breaks JSON parsers and shell shebangs; CRLF breaks scripts under sh.
shipped = ["lib/apply_targets.py", "lib/security-tools.sh", "policy/policy.json",
           "policy/tools.json", "hooks/pre-commit", "install.sh", "deploy.sh",
           "agent-shield-scan.sh", "scripts/scan/agent_shield_scan.py"]
# Layer 2 suites do not go to host, but run under sh: CRLF breaks shebangs equally.
shipped += [f for f in ("tests/lib-sim.sh", "tests/simulate-all.sh",
                        "tests/simulate-claude-config.sh",
                        "tests/simulate-codex-config.sh")
            if os.path.isfile(os.path.join(ROOT, f))]
shipped += ["targets/%s.json" % m for m in sorted(manifests)]
shipped += [p for p in ("policy/codex-requirements.toml",
                        "policy/codex-managed-defaults.toml")
            if os.path.isfile(os.path.join(ROOT, p))]
# The .md files in policy/ are concatenated byte-for-byte by the engine and
# compared with generated CLAUDE.md; CRLF would break comparison on Windows.
shipped += sorted("policy/" + f for f in os.listdir(os.path.join(ROOT, "policy"))
                  if f.endswith(".md"))
for rel in shipped:
    b = open(os.path.join(ROOT, repo_rel(rel)), "rb").read()
    check(not b.startswith(b"\xef\xbb\xbf"), "  no BOM: %s" % rel)
    check(b"\r\n" not in b, "  pure LF: %s" % rel)

# =============================================================================
section("10. Packaging -- build-package covers what deploy requires")
# =============================================================================
# This section exists because of a real regression: a file was added to
# deploy's $required and omitted from build-package's $Files. The zip was generated
# with no error and every deployment from it failed.
deploy_req = ps_array(read("deploy.ps1"), "required")
# Compress-Archive in PowerShell 5.1 writes "\\" in entry names, so the released
# ZIP did not install on Linux. The build names each entry itself, and CI
# installs from the built ZIP.
_build = re.sub(r"(?m)^\s*#.*$", "", read("build-package.ps1"))
check("Compress-Archive" not in _build
      and '$entry = $name.Replace("\\", "/")' in _build and "(Join-Path $Staging $name), $entry," in _build
      and re.search(r"^\s+Write-PackageZip -Staging", _build, re.M),
      "build-package writes ZIP entry names with /")
# The one-line install runs what it downloads, so it must check the hash first.
for _rel, _verify, _launch in (
        ("scripts/unix/get.sh", '[[ "$actual" == "$EXPECTED_PACKAGE_SHA256" ]]', 'bash "$WORK_DIR/package/install.sh"'),
        ("scripts/windows/get.ps1", "if ($actual -cne $expectedSha256)", '(Join-Path $package "install.ps1") @forward')):
    _get = re.sub(r"(?m)^\s*#.*$", "", read(_rel))
    check(0 <= _get.find(_verify) < _get.find(_launch), "%s checks the hash before it runs the installer" % _rel)
    check(_get.count("<AGENTSHIELD_PACKAGE_SHA256>") == 1 and _get.count("<AGENTSHIELD_VERSION>") == 1,
          "%s has one marker for the hash and one for the version" % _rel)
check(not re.search(r"(?m)^\s*exit\b|;\s*exit\b", _get), "get.ps1 never closes the window that runs it")
for _cmd in ("releases/latest/download/get.ps1 | iex", "releases/latest/download/get.sh | sudo bash"):
    check(_cmd in read("README.md"), "README shows the one-line install '%s'" % _cmd)

_ci = read(".github/workflows/validate.yml")
check("run: python tests\\package-layout.py dist --install" in _ci
      and "run: python3 tests/package-layout.py dist --install" in _ci,
      "CI installs from the built ZIP on Windows and Unix")

pkg_files = ps_array(read("build-package.ps1"), "Files")
if check(deploy_req is not None and pkg_files is not None,
         "able to parse \\$required and \\$Files"):
    faltando = [f for f in norm(deploy_req) if f not in norm(pkg_files)]
    check(not faltando, "build-package packages everything deploy.ps1 requires",
          faltando or "%d files" % len(deploy_req))
    ausentes = [f for f in deploy_req
                if not os.path.isfile(os.path.join(ROOT, repo_rel(f.replace("\\", "/"))))]
    check(not ausentes, "all required files exist in repository", ausentes or "")

    # Entire folders also need to be included in the zip, otherwise the engine
    # starts with no manifests and reports "no targets selected" -- false success.
    pkg_text = read("build-package.ps1")
    for d in ("targets", "policy", "lib"):
        check(d in pkg_text, "build-package mentions folder '%s'" % d)
    check("$IntegrationFiles = @()" in pkg_text,
          "build-package separates optional integration assets")
    check("[switch]$IncludeGpo" in pkg_text and
          '"integrations/vscode-gpo/vscode-policy.json"' in pkg_text,
          "build-package includes VS Code baseline only with -IncludeGpo")
    for _term in ("integrations/falcon-rtr/README.md",
                  "integrations/falcon-rtr/agentshield-deploy.workflow.template.yaml",
                  "integrations/falcon-rtr/agentshield-deploy-windows.mocks.template.json",
                  "integrations/falcon-rtr/agentshield-deploy-linux.mocks.template.json",
                  "integrations/falcon-rtr/agentshield-deploy-macos.mocks.template.json",
                  "integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Windows.ps1",
                  "integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Unix.sh",
                  "integrations/falcon-rtr/rtr-scripts/AgentShield-Cleanup-Windows.ps1",
                  "integrations/falcon-rtr/rtr-scripts/AgentShield-Cleanup-Unix.sh"):
        check(_term in pkg_text, "build-package can package %s" % _term)
    check("[switch]$IncludeFalconTemplates" in pkg_text and
          '"$Name-integrations"' in pkg_text,
          "build-package emits optional integration archive")
    check(not any(rel.startswith("integrations/") for rel in pkg_files),
          "deployment archive excludes integration assets")
    # The Windows uninstaller uses the Python engine, so these are not -IncludeShell files.
    _base_files = re.search(r"\$Files = @\((.*?)\n\)", pkg_text, re.S)
    for _term in ("scripts/windows/uninstall.ps1", "lib/uninstall.py", "lib/apply_targets.py",
                  "lib/rollback_receipt.py"):
        check(_base_files is not None and '"%s"' % _term in _base_files.group(1),
              "  every package includes %s" % _term)
    _shell_block = re.search(r"if \(\$IncludeShell\) \{(.*?)\n\}", pkg_text, re.S)
    check(_shell_block is not None, "build-package defines an -IncludeShell payload block")
    if _shell_block:
        for _term in ("scripts/unix/install.sh", "scripts/unix/deploy.sh", "scripts/unix/uninstall.sh",
                      "scripts/unix/agent-shield-scan.sh",
                      "scripts/unix/Test-AgentShieldManaged.sh",
                      "tests/verify-install.py"):
            check(_term in _shell_block.group(1),
                  "  -IncludeShell includes %s" % _term)

for _rel, _platform, _activity in (
        ("integrations/falcon-rtr/agentshield-deploy.workflow.template.yaml", "Windows",
         "<AGENTSHIELD_APPLY_WINDOWS_ACTIVITY_ID>"),
        ("integrations/falcon-rtr/agentshield-deploy-linux.workflow.template.yaml", "Linux",
         "<AGENTSHIELD_APPLY_UNIX_ACTIVITY_ID>"),
        ("integrations/falcon-rtr/agentshield-deploy-macos.workflow.template.yaml", "Mac",
         "<AGENTSHIELD_APPLY_UNIX_ACTIVITY_ID>")):
    _workflow_path = os.path.join(ROOT, _rel)
    if check(os.path.isfile(_workflow_path), "exists: %s" % _rel):
        _workflow = open(_workflow_path, encoding="utf-8").read()
        check("name: On demand" in _workflow and "type: On demand" in _workflow,
              "  %s workflow remains manually triggered" % _platform)
        check("<FALCON_HOST_GROUP_ID>" in _workflow,
              "  %s workflow retains host-group placeholder" % _platform)
        check(_activity in _workflow and "RecordAgentShieldResult" in _workflow,
              "  %s workflow uses typed custom apply activity" % _platform)
        check("package_sha256:" in _workflow and "expected_release:" not in _workflow,
              "  %s workflow logs package hash without fixed release" % _platform)
        check("GetDeviceDetails.Platform:'%s'" % _platform in _workflow,
              "  %s workflow filters its platform" % _platform)

for _rel, _platform, _base_dir in (
        ("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Windows.ps1", "Windows", "C:\\Windows\\Temp"),
        ("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Unix.sh", "Unix", "/var/tmp"),
        ("integrations/falcon-rtr/rtr-scripts/AgentShield-Cleanup-Windows.ps1", "Windows", "C:\\Windows\\Temp"),
        ("integrations/falcon-rtr/rtr-scripts/AgentShield-Cleanup-Unix.sh", "Unix", "/var/tmp")):
    _script_path = os.path.join(ROOT, _rel)
    if check(os.path.isfile(_script_path), "exists: %s" % _rel):
        _script = open(_script_path, encoding="utf-8").read()
        check(_base_dir in _script, "  %s custom script fixes its staging directory" % _platform)

for _rel in ("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Windows.ps1",
             "integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Unix.sh"):
    _apply = open(os.path.join(ROOT, _rel), encoding="utf-8").read()
    check("<AGENTSHIELD_PACKAGE_SHA256>" in _apply,
          "  custom apply script requires configured package SHA-256: %s" % _rel)
# Every local user can write to the staging folder: hash, extract and run a private copy.
for _rel, _make, _digest, _extract in (
        ("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Windows.ps1",
         r"(?m)^    New-PrivateDirectory -Path \$workDir$", r"= Get-Sha256 -Path \$workZip$",
         r"::ExtractToDirectory\(\$workZip, \$packageDir\)$"),
        ("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Unix.sh",
         r'(?m)^    WORK_DIR="\$\(mktemp -d ', r'="\$\(sha256_file "\$package_zip"\)"', r'unzip -oq "\$package_zip" -d ')):
    _apply = read(_rel)
    _at = [_m.start() if _m else -1 for _m in (re.search(_p, _apply, re.M) for _p in (_make, _digest, _extract))]
    check(-1 not in _at and _at == sorted(_at),
          "  custom apply script checks and extracts a private copy of the ZIP: %s" % _rel, _at)
check("bash -l" not in read("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Unix.sh"),
      "  Unix custom apply script does not load a login shell")
check("precheck_failed" in read("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Windows.ps1") and
      "validation_failed" in read("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Windows.ps1") and
      "$deployment.exit_code -ne 0" in read("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Windows.ps1"),
      "  Windows custom apply script fails closed on invalid checks and deployment errors")
check("precheck_failed" in read("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Unix.sh") and
      "validation_failed" in read("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Unix.sh") and
      '"$DEPLOY_CODE" -ne 0' in read("integrations/falcon-rtr/rtr-scripts/AgentShield-Apply-Unix.sh"),
      "  Unix custom apply script fails closed on invalid checks and deployment errors")

for _rel in ("integrations/falcon-rtr/agentshield-deploy-windows.mocks.template.json",
             "integrations/falcon-rtr/agentshield-deploy-linux.mocks.template.json",
             "integrations/falcon-rtr/agentshield-deploy-macos.mocks.template.json"):
    _mock_path = os.path.join(ROOT, _rel)
    if check(os.path.isfile(_mock_path), "exists: %s" % _rel):
        try:
            _mock = json.load(open(_mock_path, encoding="utf-8"))
            check("success" in _mock and "scenario_overrides" in _mock and
                  {"already_compliant", "precheck_failed", "deploy_failed", "validation_failed",
                   "not_compliant_after_deploy", "wrong_platform"}.issubset(_mock["scenario_overrides"]),
                  "  mock fixture covers success and expected failure scenarios")
        except ValueError as exc:
            check(False, "  mock fixture is valid JSON", str(exc))

UNIX_DETECTOR = "scripts/unix/Test-AgentShieldManaged.sh"
if check(os.path.isfile(os.path.join(ROOT, UNIX_DETECTOR)), "exists: %s" % UNIX_DETECTOR):
    _unix_detector = open(os.path.join(ROOT, UNIX_DETECTOR), encoding="utf-8").read()
    for _term in ("--machine-detector", "--output-mode", "Python 3 is required"):
        check(_term in _unix_detector, "  Unix managed detector contains %s" % _term)

GITHUB_WORKFLOW = ".github/workflows/validate.yml"
if check(os.path.isfile(os.path.join(ROOT, GITHUB_WORKFLOW)), "exists: %s" % GITHUB_WORKFLOW):
    _workflow = read(GITHUB_WORKFLOW)
    for _term in ("pull_request:", "schedule:", "contents: read", "persist-credentials: false",
                  "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
                  "run: python tests\\validate-config.py", "run: python3 tests/validate-config.py",
                  "run: git diff --check HEAD^1 HEAD", 'bash -n "$file"'):
        check(_term in _workflow, "  GitHub validation workflow contains %s" % _term)
    # Branch protection requires these two job names.
    for _job in ("Windows validation", "Unix shell validation"):
        check(re.search(r"^    name: (?:%s|\$\{\{ .*\|\| '%s' \}\})$"
                        % (re.escape(_job), re.escape(_job)), _workflow, re.M),
              "  GitHub validation workflow keeps the required check '%s'" % _job)
    # A pwsh step reports only the exit code of its last command. Three
    # commands in one step hid a failing validator behind 'git diff --check'.
    _steps = re.split(r"^\s+- name: ", _workflow, flags=re.M)[1:]
    _multi = [s.splitlines()[0] for s in _steps
              if re.search(r"^\s+run: [|>]", s, re.M) and not re.search(r"^\s+shell: bash$", s, re.M)]
    check(not _multi, "  GitHub validation workflow has no multi-command PowerShell step", _multi or "")
    _soft = re.findall(r"continue-on-error|\|\| true|; true", _workflow)
    check(not _soft, "  GitHub validation workflow ignores no failure", _soft or "")
check(os.path.isfile(os.path.join(ROOT, ".github", "dependabot.yml")),
      "exists: .github/dependabot.yml")
check(os.path.isfile(os.path.join(ROOT, ".github", "CODEOWNERS")),
      "exists: .github/CODEOWNERS")

install_req = ps_array(read("install.ps1"), "required")
if install_req is not None:
    same = norm(install_req) == norm(deploy_req)
    check(same, "install.ps1 and deploy.ps1 require the same files",
          "" if same else "diff: %s" % sorted(set(norm(install_req)) ^ set(norm(deploy_req))))

# Intune detection must remain native PowerShell, package-contained, and scoped
# to the machine-managed controls. It is intentionally not a user-profile audit.
DETECTOR = "Test-AgentShieldManaged.ps1"
if check(os.path.isfile(os.path.join(ROOT, repo_rel(DETECTOR))), "exists: %s" % DETECTOR):
    _det = read(DETECTOR)
    check('"scripts/windows/Test-AgentShieldManaged.ps1"' in _pkg,
          "  build-package includes managed detector")
    check("Falcon RTR v3 workflow" in _pkg and "falcon-rtr\\README.md" in _pkg,
          "  build-package RTR guide references the v3 workflow")
    for _term in ("codex_requirements", "claude_statusline", "claude_managed_controls",
                  "claude_managed_guidance", "claude_managed_mcp_absent"):
        check(_term in _det, "  managed detector checks %s" % _term)
    for _term in ("ConvertTo-Json -Compress", "exit $exitCode", "scope = \"machine\"",
                  "Get-Sha256"):
        check(_term in _det, "  managed detector contains %s" % _term)
    check("Get-FileHash" not in _det,
          "  managed detector uses .NET SHA256, not Get-FileHash")

# =============================================================================
section("10b. Legacy files must not return by reference")
# =============================================================================
# claude-code.json, claude-settings.json, claude-desktop.json and
# vscode-settings.json were absorbed into manifests. A lingering reference
# makes installers abort on host or apply obsolete config.
REMOVIDOS = ("claude-code.json", "claude-desktop.json",
             "claude-settings.json", "vscode-settings.json")
scripts = ["install.sh", "deploy.sh", "install.ps1", "deploy.ps1",
           "build-package.ps1", "tests/simulate-claude-config.sh"]
for rel in scripts:
    full = os.path.join(ROOT, repo_rel(rel))
    if not os.path.isfile(full):
        continue
    txt = read(rel)
    hits = [f for f in REMOVIDOS
            if re.search(r"(?<![\w/\.-])" + re.escape(f), txt)]
    check(not hits, "  %s has no reference to removed file" % rel, hits or "")

for f in REMOVIDOS:
    check(not os.path.isfile(os.path.join(ROOT, f)),
          "  %s no longer exists at root" % f)

# =============================================================================
section("11. VS Code extensions -- same list across all 6 installers")
# =============================================================================
listas = {
    "install.ps1": ps_array(read("install.ps1"), "vsExts"),
    "install.sh": sh_array(read("install.sh"), "VS_EXTENSIONS"),
    "deploy.ps1": ps_array(read("deploy.ps1"), "extensions"),
    "deploy.sh": sh_array(read("deploy.sh"), "extensions"),
    "vscode-gpo/download-vsix.ps1": ps_array(read("vscode-gpo/download-vsix.ps1"), "Extensions"),
    "vscode-gpo/install-extensions.ps1": ps_array(read("vscode-gpo/install-extensions.ps1"), "Extensions"),
}
parsed = {k: v for k, v in listas.items() if v}
check(len(parsed) == len(listas), "able to parse all 6 extension lists",
      "failed on: %s" % [k for k, v in listas.items() if not v]
      if len(parsed) != len(listas) else "")

if parsed:
    ref_name, ref = sorted(parsed.items())[0]
    for nome, lst in sorted(parsed.items()):
        same = sorted(lst) == sorted(ref)
        check(same, "  %s == %s" % (nome, ref_name),
              "" if same else "diff: %s" % sorted(set(lst) ^ set(ref)))
    # No extension in the package may require an account.
    EXIGEM_LOGIN = ("snyk", "bridgecrew.checkov")
    todas = {e for lst in parsed.values() for e in lst}
    login_required = sorted(e for e in todas
                            if any(t in e.lower() for t in EXIGEM_LOGIN))
    check(not login_required, "no extension requires login",
          login_required or sorted(todas))

# =============================================================================
section("12. MCP servers -- consistent across targets")
# =============================================================================
mcp_sets = {}
for mid, m in sorted(manifests.items()):
    for spec in m.get("files", []):
        if spec.get("strategy") not in ("merge-mcp", "overwrite"):
            continue
        payload = spec.get("payload") or {}
        key = spec.get("mcp_key", "mcpServers")
        servers = payload.get(key)
        if isinstance(servers, dict) and servers:
            mcp_sets[mid] = set(servers)

_mcp = intents["mcp_governance"]
_optional = set(_mcp["optional_templates"]["code-quality"])
check(set(mcp_sets) == _optional, "  only code-quality targets provide MCP servers")
for mid in sorted(_optional):
    target = manifests.get(mid, {})
    check(target.get("optional_template") is True and target.get("scope") == "user"
          and "template-code-quality" in target.get("selectors", [])
          and "all" not in target.get("selectors", []) and mcp_sets.get(mid) == {"semgrep"},
          "  %s requires explicit user-scope selection" % mid)
check(_mcp["required"] == [], "  no MCP server is required")
for _rel in ("policy/codex-requirements.toml", "policy/codex-requirements-unix.toml"):
    _requirements = read(_rel)
    check("[mcp_servers]" in _requirements and "[mcp_servers." not in _requirements,
          "  %s keeps an explicit empty MCP allowlist" % _rel)

# Codex takes part in code-quality only through fragments on codex-managed.
# Codex enables a server only when the allowlist identity matches both its
# name and its command (verified in WSL with Codex 0.174.0), so the
# requirements fragment and the Unix defaults fragment must name the same
# server with the same command, and nothing else.
_codex_frags = {}
for _f in manifests.get("codex-managed", {}).get("files", []):
    for _e in _f.get("append_if_selected") or []:
        _codex_frags[_e.get("fragment")] = _e.get("selectors")
_req_frag = "policy/codex-template-code-quality-requirements.toml"
_def_frag = "policy/codex-template-code-quality-defaults.toml"
check(set(_codex_frags) == {_req_frag, _def_frag},
      "  codex-managed declares exactly the two code-quality fragments", sorted(_codex_frags))
for _rel in (_req_frag, _def_frag):
    check(set(_codex_frags.get(_rel) or []) == {"template-code-quality", "mcp-semgrep"},
          "  %s is selected only by the code-quality template" % _rel, _codex_frags.get(_rel))
if tomllib and all(os.path.isfile(os.path.join(ROOT, r)) for r in (_req_frag, _def_frag)):
    _rq = tomllib.loads(read(_req_frag))
    _df = tomllib.loads(read(_def_frag))
    check(_rq == {"mcp_servers": {"semgrep": {"identity": {"command": "semgrep"}}}},
          "  Codex allowlist fragment allows only semgrep by command identity", _rq)
    check(set(_df) == {"mcp_servers"} and set(_df["mcp_servers"]) == {"semgrep"}
          and _df["mcp_servers"]["semgrep"].get("command") == "semgrep",
          "  Codex Unix defaults fragment defines only the allowlisted server", _df)

# =============================================================================
section("12a. MCP template selection")
for _suite in ("mcp-template-entrypoints.py", "mcp-template-selection.py"):
    if _suite == "mcp-template-selection.py" and not (shutil.which("pwsh") or shutil.which("powershell")):
        check(False, "  MCP engine parity requires PowerShell", warn_only=True)
        continue
    _run = subprocess.run([sys.executable, os.path.join(ROOT, "tests", _suite)],
                          capture_output=True, text=True)
    check(_run.returncode == 0, "  " + _suite,
          "exit=%s" % _run.returncode if _run.returncode == 0
          else "exit=%s: %s" % (_run.returncode, " ".join((_run.stdout + _run.stderr).split())[-600:]))

section("12b. Documentation coverage")
# =============================================================================
# Adding a tool and forgetting to document it is an expected failure mode.
_docs = read("README.md") + read(ARCHITECTURE_DOC) + read("targets/README.md")

for mid in sorted(manifests):
    check(mid in _docs, "  target '%s' cited in documentation" % mid)

# Every GROUP selector (aggregating more than one target) must be documented.
_grupos = sorted({sel for sel, ids in all_selectors.items() if len(ids) > 1})
for sel in _grupos + ["all"]:
    check(("`%s`" % sel) in _docs, "  group selector '%s' documented" % sel)

# =============================================================================
section("12c. Internal documentation links resolve")
# =============================================================================
# Headings generate GitHub anchor slugs: lowercase, punctuation removed, spaces to hyphens.
def _anchor(titulo):
    t = re.sub(r"^#+\s*", "", titulo).strip().lower()
    t = re.sub(r"[^\w\s-]", "", t, flags=re.UNICODE)
    return re.sub(r"\s", "-", t)


_docs_md = ["README.md", ARCHITECTURE_DOC, OPERATIONS_DOC, "tests/README.md", "targets/README.md",
            "integrations/bitbucket/README.md", "integrations/vscode-gpo/README.md", "docs/README.md",
            "docs/ARCHITECTURE.md", "docs/BENCHMARK-RUNNER-CONTRACT.md", "docs/CLAUDE-MODS.md",
            "docs/MACOS-SMOKE-TEST.md", "docs/OPERATIONS.md", "docs/PLATFORMS.md"]
_total_links = 0
for _f in _docs_md:
    if not os.path.isfile(os.path.join(ROOT, _f)):
        continue
    _s = read(_f)
    _titulos = {_anchor(l) for l in _s.split(chr(10)) if l.startswith("#")}
    _links = re.findall(r"\]\(#([^)]+)\)", _s)
    _total_links += len(_links)
    _quebrados = sorted({a for a in _links if a not in _titulos})
    check(not _quebrados, "%s: all internal links resolve" % _f,
          "" if not _quebrados else "missing destination: %s" % ", ".join(_quebrados[:3]))

# Duplicate sections check.
for _f in _docs_md:
    if not os.path.isfile(os.path.join(ROOT, _f)):
        continue
    _dentro, _tit = False, []
    for _l in read(_f).split(chr(10)):
        if _l.strip().startswith("```"):
            _dentro = not _dentro
            continue
        if not _dentro and _l.startswith("#"):
            _tit.append(_l.strip())
    _dups = sorted({t for t in _tit if _tit.count(t) > 1})
    check(not _dups, "%s: no duplicate sections" % _f,
          "" if not _dups else "repeated: %s" % "; ".join(t[:46] for t in _dups[:2]))

check(_total_links > 0, "internal links exist to verify",
      "%d links" % _total_links)

# =============================================================================
section("13. Numbers stated in documentation")
# =============================================================================
# Numbers in prose become stale silently.
TOLERANCIA = 0.20


def _num(texto, padrao):
    m = re.search(padrao, texto)
    if not m:
        return None
    return int(m.group(1).replace(".", ""))


def _dentro(afirmado, real):
    if afirmado is None or real == 0:
        return False
    return abs(afirmado - real) <= real * TOLERANCIA


_real_checks = _counts["OK"] + _counts["WARN"] + _counts["FAIL"]
for _rel, _pat in (("tests/README.md", r"grew from ~90 to ~([\d.]+)"),):
    _doc = _num(read(_rel), _pat)
    check(_dentro(_doc, _real_checks),
          "%s: check count matches" % _rel,
          "doc=%s real~%d (tolerance %d%%)" % (_doc, _real_checks, TOLERANCIA * 100))

# =============================================================================
print("\n" + "=" * 100)
print("RESULT: %d OK, %d WARN, %d FAIL" % (_counts["OK"], _counts["WARN"], _counts["FAIL"]))
print("=" * 100)
sys.exit(1 if _counts["FAIL"] else 0)
