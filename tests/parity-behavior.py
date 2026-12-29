#!/usr/bin/env python3
"""
BEHAVIORAL parity between the two deployment engines.

While `parity-json.ps1` verifies serialization parity, this suite tests behavioral
parity: runs both engines against synthetic target manifests in temporary directories
and confirms that files produced on disk match byte-for-byte.

Verifies conditional strategies such as `superseded_by` (deciding whether to write,
remove, or skip content) and `remove`.

Usage:  python tests/parity-behavior.py [--quiet]
Output: stable final status line, exit 0/1.
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARCADOR = "<!-- parity-behavior-block -->"
TMPDIR = os.environ.get("AGENTSHIELD_TEST_TMPDIR")
POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")
DEV_BEFORE = "# Dev notes\n\nI use pnpm, not npm.\n"
DEV_AFTER = "## After the block\n\nText that the dev wrote below.\n"

_ok = 0
_fail = 0


def chk(passou, rotulo, detalhe=""):
    global _ok, _fail
    if passou:
        _ok += 1
        tag = "OK  "
    else:
        _fail += 1
        tag = "FAIL"
    if not passou or not ARGS.quiet:
        linha = "  [%s] %s" % (tag, rotulo)
        if detalhe:
            linha += "  --  %s" % detalhe
        print(linha)
    return passou


def monta_raiz(tmp, com_superseded):
    """Minimal target root: one manifest and compose payload."""
    os.makedirs(os.path.join(tmp, "targets"))
    os.makedirs(os.path.join(tmp, "policy"))
    io.open(os.path.join(tmp, "policy", "rules.md"), "w",
            encoding="utf-8", newline="\n").write("RULE ONE\n")

    spec = {
        "dest": {
            "windows": "${HOME}/target.md",
            "linux": "${HOME}/target.md",
            "darwin": "${HOME}/target.md",
        },
        "format": "markdown",
        "strategy": "md-block",
        "marker": MARCADOR,
        "compose": ["policy/rules.md"],
    }
    if com_superseded:
        spec["superseded_by"] = {
            "windows": "${HOME}/policy.md",
            "linux": "${HOME}/policy.md",
            "darwin": "${HOME}/policy.md",
        }

    target = {
        "id": "teste",
        "label": "Synthetic parity target",
        "tool": "claude",
        "scope": "user",
        "requires_admin": False,
        "selectors": ["parity"],
        "enforcement": {"windows": "advisory", "linux": "advisory",
                        "darwin": "advisory"},
        "files": [spec],
    }
    io.open(os.path.join(tmp, "targets", "teste.json"), "w",
            encoding="utf-8", newline="\n").write(
                json.dumps(target, indent=2, ensure_ascii=False) + "\n")


def roda(motor, raiz, home, dry=False, only="teste", perfil=None):
    if motor == "py":
        cmd = [sys.executable, os.path.join(ROOT, "lib", "apply_targets.py"),
               "--root", raiz, "--scope", "user", "--only", only,
               "--home", home] + (["--dry-run"] if dry else [])
        if perfil:
            cmd += ["--policy-profile", perfil]
    else:
        cmd = [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", os.path.join(ROOT, "lib", "ApplyTargets.ps1"),
               "-Root", raiz, "-Scope", "user", "-Only", only,
               "-TargetHome", home] + (["-DryRun"] if dry else [])
        if perfil:
            cmd += ["-PolicyProfile", perfil]
    r = subprocess.run(cmd, capture_output=True, text=True)
    caminho = os.path.join(home, "target.md")
    conteudo = None
    if os.path.isfile(caminho):
        conteudo = io.open(caminho, encoding="utf-8", newline="").read()
    return conteudo, r.returncode, r.stdout


def cenario(nome, com_superseded, politica_existe, conteudo_inicial, espera):
    """Executes the same scenario across both engines and compares output."""
    saidas = {}
    for motor in ("py", "ps"):
        tmp = tempfile.mkdtemp(dir=TMPDIR)
        raiz = os.path.join(tmp, "raiz")
        home = os.path.join(tmp, "home")
        os.makedirs(raiz)
        os.makedirs(home)
        monta_raiz(raiz, com_superseded)

        if conteudo_inicial is not None:
            io.open(os.path.join(home, "target.md"), "w",
                    encoding="utf-8", newline="\n").write(conteudo_inicial)
        if politica_existe:
            io.open(os.path.join(home, "policy.md"), "w",
                    encoding="utf-8", newline="\n").write("POLICY\n")

        saidas[motor], rc, _ = roda(motor, raiz, home)
        chk(rc == 0, "%s [%s]: engine exits 0" % (nome, motor), "rc=%d" % rc)
        shutil.rmtree(tmp, ignore_errors=True)

    chk(saidas["py"] == saidas["ps"], "%s: both engines produce the SAME file" % nome,
        "" if saidas["py"] == saidas["ps"]
        else "py=%r ps=%r" % (saidas["py"], saidas["ps"]))

    obtido = saidas["py"]
    tem_bloco = obtido is not None and MARCADOR in obtido
    chk(tem_bloco == espera["bloco"],
        "%s: block %s" % (nome, "present" if espera["bloco"] else "absent"),
        "obtained=%s" % tem_bloco)
    if espera.get("preserva"):
        for trecho in espera["preserva"]:
            chk(obtido is not None and trecho in obtido,
                "%s: preserves dev %r" % (nome, trecho[:20]))


def cenario_remove(nome, arquivo_existe):
    """'remove' strategy in both engines: deletes existing, tolerates absent."""
    estados = {}
    for motor in ("py", "ps"):
        tmp = tempfile.mkdtemp(dir=TMPDIR)
        raiz = os.path.join(tmp, "raiz")
        home = os.path.join(tmp, "home")
        os.makedirs(raiz)
        os.makedirs(home)
        monta_raiz(raiz, False)

        alvo_json = os.path.join(raiz, "targets", "teste.json")
        d = json.loads(io.open(alvo_json, encoding="utf-8").read())
        d["files"] = [{
            "dest": {k: "${HOME}/descartado.json" for k in
                     ("windows", "linux", "darwin")},
            "strategy": "remove",
            "$comment": "parity scenario",
        }]
        io.open(alvo_json, "w", encoding="utf-8", newline="\n").write(
            json.dumps(d, indent=2, ensure_ascii=False) + "\n")

        caminho = os.path.join(home, "descartado.json")
        if arquivo_existe:
            io.open(caminho, "w", encoding="utf-8", newline="\n").write("{}\n")

        _, rc, _ = roda(motor, raiz, home)
        chk(rc == 0, "%s [%s]: engine exits 0" % (nome, motor), "rc=%d" % rc)
        estados[motor] = os.path.isfile(caminho)
        shutil.rmtree(tmp, ignore_errors=True)

    chk(estados["py"] == estados["ps"],
        "%s: both engines reach the SAME state" % nome,
        "py_exists=%s ps_exists=%s" % (estados["py"], estados["ps"]))
    chk(estados["py"] is False, "%s: file absent at end" % nome,
        "" if estados["py"] is False
        else "still present -- exclusive MCP control would continue applying")


def _le_bytes(caminho):
    return io.open(caminho, "rb").read() if os.path.isfile(caminho) else None


def cenario_reaplica(nome, estrategia, conteudo_inicial=None):
    """Rerunning with nothing to change must leave the file and its backup alone.

    Before the fix, every rerun rewrote identical files and replaced the .bak,
    so the second rerun after a user edit discarded the backup of that edit.
    """
    estados = {}
    for motor in ("py", "ps"):
        tmp = tempfile.mkdtemp(dir=TMPDIR)
        raiz = os.path.join(tmp, "raiz")
        home = os.path.join(tmp, "home")
        os.makedirs(raiz)
        os.makedirs(home)
        monta_raiz(raiz, False)
        if estrategia == "overwrite":
            alvo_json = os.path.join(raiz, "targets", "teste.json")
            d = json.loads(io.open(alvo_json, encoding="utf-8").read())
            d["files"] = [{
                "dest": {k: "${HOME}/target.md" for k in ("windows", "linux", "darwin")},
                "format": "markdown",
                "strategy": "overwrite",
                "payload_file": "policy/rules.md",
            }]
            io.open(alvo_json, "w", encoding="utf-8", newline="\n").write(
                json.dumps(d, indent=2, ensure_ascii=False) + "\n")
        caminho = os.path.join(home, "target.md")
        bak = caminho + ".bak"
        if conteudo_inicial is not None:
            io.open(caminho, "w", encoding="utf-8", newline="\n").write(conteudo_inicial)

        roda(motor, raiz, home)
        if estrategia == "overwrite":
            # The dev edits the owned file; the next run restores the payload
            # and keeps the edit in .bak.
            io.open(caminho, "w", encoding="utf-8", newline="\n").write("DEV EDIT\n")
            roda(motor, raiz, home)
        primeiro = _le_bytes(caminho)
        bak_antes = _le_bytes(bak)
        _, rc, saida_dry = roda(motor, raiz, home, dry=True)
        _, rc2, saida = roda(motor, raiz, home)
        estados[motor] = (_le_bytes(caminho), _le_bytes(bak))
        chk(rc == 0 and rc2 == 0, "%s [%s]: engine exits 0" % (nome, motor), "rc=%d/%d" % (rc, rc2))
        chk("unchanged (content identical)" in saida_dry and "would " not in saida_dry,
            "%s [%s]: dry-run reports nothing to change" % (nome, motor))
        chk("unchanged (content identical)" in saida,
            "%s [%s]: rerun reports content identical" % (nome, motor))
        chk(estados[motor][0] == primeiro, "%s [%s]: rerun leaves the file bytes alone" % (nome, motor))
        chk(estados[motor][1] == bak_antes, "%s [%s]: rerun leaves the backup alone" % (nome, motor),
            "bak=%r" % (estados[motor][1],))
        if estrategia == "overwrite":
            chk(estados[motor][1] == b"DEV EDIT\n",
                "%s [%s]: backup still holds the dev edit" % (nome, motor))
        else:
            chk(estados[motor][0] is not None and estados[motor][0].startswith(MARCADOR.encode()),
                "%s [%s]: block at file start has no leading blank lines" % (nome, motor),
                "start=%r" % (estados[motor][0] or b"")[:12])
        shutil.rmtree(tmp, ignore_errors=True)

    chk(estados["py"] == estados["ps"], "%s: both engines reach the SAME state" % nome)


def cenario_backup_unico(nome, conteudo_inicial):
    """Two strategies on one file: .bak keeps the user's file, not our first merge."""
    estados = {}
    for motor in ("py", "ps"):
        tmp = tempfile.mkdtemp(dir=TMPDIR)
        raiz = os.path.join(tmp, "raiz")
        home = os.path.join(tmp, "home")
        os.makedirs(raiz)
        os.makedirs(home)
        monta_raiz(raiz, False)
        alvo_json = os.path.join(raiz, "targets", "teste.json")
        d = json.loads(io.open(alvo_json, encoding="utf-8").read())
        dest = {k: "${HOME}/settings.json" for k in ("windows", "linux", "darwin")}
        d["files"] = [
            {"dest": dest, "format": "json", "strategy": "merge-permission-lists",
             "list_parent": "permissions", "lists": ["deny", "ask", "allow"],
             "payload": {"permissions": {"deny": ["Bash(rm:*)"], "ask": [], "allow": []}}},
            {"dest": dest, "format": "json", "strategy": "merge-missing-keys", "payload": {"extra": True}},
        ]
        io.open(alvo_json, "w", encoding="utf-8", newline="\n").write(
            json.dumps(d, indent=2, ensure_ascii=False) + "\n")
        caminho = os.path.join(home, "settings.json")
        if conteudo_inicial is not None:
            io.open(caminho, "wb").write(conteudo_inicial)
        _, rc, _ = roda(motor, raiz, home)
        estados[motor] = (_le_bytes(caminho), _le_bytes(caminho + ".bak"))
        final = estados[motor][0] or b""
        chk(rc == 0 and b"Bash(rm:*)" in final and b"extra" in final,
            "%s [%s]: both strategies applied" % (nome, motor), "rc=%d" % rc)
        chk(estados[motor][1] == conteudo_inicial, "%s [%s]: backup is the user's own file" % (nome, motor),
            "bak=%r" % (estados[motor][1],))
        shutil.rmtree(tmp, ignore_errors=True)
    chk(estados["py"] == estados["ps"], "%s: both engines reach the SAME state" % nome)


def cenario_fragmento():
    """append_if_selected: the fragment follows the selection, once, in both engines."""
    base = "BASE = 1\n"
    frag = "[extra]\nkey = \"v\"\n"
    esperado_com = (base + "\n" + frag).encode()
    passos = [("teste", base.encode(), "not selected"),
              ("teste,tpl", esperado_com, "selector named"),
              ("teste,tpl,tpl-alias", esperado_com, "both aliases: fragment once"),
              ("teste,tpl", esperado_com, "rerun: unchanged"),
              ("teste", base.encode(), "deselected: fragment removed")]
    estados = {}
    for motor in ("py", "ps"):
        tmp = tempfile.mkdtemp(dir=TMPDIR)
        raiz = os.path.join(tmp, "raiz")
        home = os.path.join(tmp, "home")
        os.makedirs(raiz)
        os.makedirs(home)
        monta_raiz(raiz, False)
        io.open(os.path.join(raiz, "policy", "base.toml"), "w", encoding="utf-8", newline="\n").write(base)
        io.open(os.path.join(raiz, "policy", "frag.toml"), "w", encoding="utf-8", newline="\n").write(frag)
        alvo_json = os.path.join(raiz, "targets", "teste.json")
        d = json.loads(io.open(alvo_json, encoding="utf-8").read())
        d["selectors"] = ["parity", "tpl", "tpl-alias"]
        d["files"] = [{
            "dest": {k: "${HOME}/target.toml" for k in ("windows", "linux", "darwin")},
            "format": "toml",
            "strategy": "overwrite",
            "payload_file": "policy/base.toml",
            "append_if_selected": [{"selectors": ["tpl", "tpl-alias"], "fragment": "policy/frag.toml"}],
        }]
        io.open(alvo_json, "w", encoding="utf-8", newline="\n").write(
            json.dumps(d, indent=2, ensure_ascii=False) + "\n")
        caminho = os.path.join(home, "target.toml")
        estados[motor] = []
        for only, esperado, rotulo in passos:
            _, rc, saida = roda(motor, raiz, home, only=only)
            obtido = _le_bytes(caminho)
            estados[motor].append(obtido)
            chk(rc == 0 and obtido == esperado, "append_if_selected [%s]: %s" % (motor, rotulo),
                "rc=%d got=%r" % (rc, obtido))
            if rotulo.startswith("rerun"):
                chk("unchanged (content identical)" in saida,
                    "append_if_selected [%s]: rerun reports content identical" % motor)
        shutil.rmtree(tmp, ignore_errors=True)
    chk(estados["py"] == estados["ps"], "append_if_selected: both engines write the SAME bytes")


PERFIL_PAYLOAD = {"permissions": {
    "lock": True,
    "deny": ["Bash(rm:*)"],
    "ask": ["Bash(curl:*)", "Bash(git push:*)"],
    "allow": ["Bash(git status:*)", "Bash(npm run:*)", "Bash(npm test:*)"]}}
PERFIL_PATCH = {
    "strict": {"remove": {"permissions.allow": ["Bash(npm run:*)", "Bash(npm test:*)"],
                          "permissions.ask": ["Bash(curl:*)"]},
               "add": {"permissions.ask": ["Bash(npm run:*)", "Bash(npm test:*)"],
                       "permissions.deny": ["Bash(curl:*)"]}},
    "developer": {"set": {"permissions.lock": False}},
}


def _monta_perfil(raiz, patch):
    monta_raiz(raiz, False)
    alvo_json = os.path.join(raiz, "targets", "teste.json")
    d = json.loads(io.open(alvo_json, encoding="utf-8").read())
    d["files"] = [
        {"dest": {k: "${HOME}/managed.json" for k in ("windows", "linux", "darwin")},
         "format": "json", "strategy": "overwrite",
         "payload": PERFIL_PAYLOAD, "profile_patch": patch},
        {"dest": {k: "${HOME}/user.json" for k in ("windows", "linux", "darwin")},
         "format": "json", "strategy": "merge-permission-lists",
         "list_parent": "permissions", "lists": ["deny", "ask", "allow"],
         "payload": {"permissions": {k: v for k, v in PERFIL_PAYLOAD["permissions"].items()
                                     if k != "lock"}},
         "profile_patch": {"strict": patch["strict"]}},
    ]
    io.open(alvo_json, "w", encoding="utf-8", newline="\n").write(
        json.dumps(d, indent=2, ensure_ascii=False) + "\n")


def cenario_perfil():
    """profile_patch: each profile writes the expected lists, the same bytes in both engines."""
    esperado = {
        "balanced": (PERFIL_PAYLOAD["permissions"]["allow"], PERFIL_PAYLOAD["permissions"]["ask"],
                     ["Bash(rm:*)"], True),
        "strict": (["Bash(git status:*)"],
                   ["Bash(git push:*)", "Bash(npm run:*)", "Bash(npm test:*)"],
                   ["Bash(rm:*)", "Bash(curl:*)"], True),
        "developer": (PERFIL_PAYLOAD["permissions"]["allow"], PERFIL_PAYLOAD["permissions"]["ask"],
                      ["Bash(rm:*)"], False),
    }
    bytes_por_motor = {}
    for motor in ("py", "ps"):
        bytes_por_motor[motor] = {}
        for perfil, (allow, ask, deny, lock) in esperado.items():
            tmp = tempfile.mkdtemp(dir=TMPDIR)
            raiz = os.path.join(tmp, "raiz")
            home = os.path.join(tmp, "home")
            os.makedirs(raiz)
            os.makedirs(home)
            _monta_perfil(raiz, PERFIL_PATCH)
            _, rc, saida = roda(motor, raiz, home, perfil=perfil)
            gerenciado = _le_bytes(os.path.join(home, "managed.json"))
            usuario = _le_bytes(os.path.join(home, "user.json"))
            dados = json.loads(gerenciado.decode("utf-8")) if gerenciado else {}
            perm = dados.get("permissions", {})
            chk(rc == 0 and perm.get("allow") == allow and perm.get("ask") == ask
                and perm.get("deny") == deny and perm.get("lock") is lock,
                "profile_patch [%s]: %s lists and lock" % (motor, perfil),
                "rc=%d got=%r" % (rc, perm))
            u = json.loads(usuario.decode("utf-8")).get("permissions", {}) if usuario else {}
            chk(u.get("allow") == allow and u.get("ask") == ask and u.get("deny") == deny,
                "profile_patch [%s]: %s user lists" % (motor, perfil), "got=%r" % (u,))
            _, rc2, saida2 = roda(motor, raiz, home, perfil=perfil)
            chk(rc2 == 0 and "unchanged (content identical)" in saida2,
                "profile_patch [%s]: %s rerun is unchanged" % (motor, perfil))
            bytes_por_motor[motor][perfil] = (gerenciado, usuario)
            shutil.rmtree(tmp, ignore_errors=True)
    chk(bytes_por_motor["py"] == bytes_por_motor["ps"],
        "profile_patch: both engines write the SAME bytes for every profile")

    stale_remove = json.loads(json.dumps(PERFIL_PATCH))
    stale_remove["strict"]["remove"]["permissions.allow"].append("Bash(gone:*)")
    stale_add = json.loads(json.dumps(PERFIL_PATCH))
    stale_add["strict"]["add"]["permissions.deny"].append("Bash(rm:*)")
    casos = [(PERFIL_PATCH, "Strict", 2, None, "unknown profile exits 2"),
             (stale_remove, "strict", 1, "not in 'permissions.allow'", "stale remove fails closed"),
             (stale_add, "strict", 1, "already in 'permissions.deny'", "duplicate add fails closed")]
    for motor in ("py", "ps"):
        for patch, perfil, rc_esperado, msg, rotulo in casos:
            tmp = tempfile.mkdtemp(dir=TMPDIR)
            raiz = os.path.join(tmp, "raiz")
            home = os.path.join(tmp, "home")
            os.makedirs(raiz)
            os.makedirs(home)
            _monta_perfil(raiz, patch)
            _, rc, saida = roda(motor, raiz, home, perfil=perfil)
            chk(rc == rc_esperado and (msg is None or msg in saida) and not os.listdir(home),
                "profile_patch [%s]: %s and writes nothing" % (motor, rotulo), "rc=%d" % rc)
            shutil.rmtree(tmp, ignore_errors=True)


REGEX_PAYLOAD = {"permissions": {
    "deny": ["command(curl)", "command(git config --global core.hooksPath)",
             "read_file(.env)", "command(regex:wget( .*)?)"],
    "ask": ["command(*)", "command(a+b [x]{1}|^$?\\y)"],
    "allow": ["command(npm run)", "command(git status)"]}}
REGEX_PATCH = {"strict": {"remove": {"permissions.allow": ["command(npm run)"]},
                          "add": {"permissions.ask": ["command(npm run)"]}}}
REGEX_ESPERADO = {
    "balanced": {
        "deny": ["command(regex:curl( .*)?)",
                 "command(regex:git config --global core\\.hooksPath( .*)?)",
                 "read_file(.env)", "command(regex:wget( .*)?)"],
        "ask": ["command(*)", "command(regex:a\\+b \\[x\\]\\{1\\}\\|\\^\\$\\?\\\\y( .*)?)"],
        "allow": ["command(regex:npm run( .*)?)", "command(regex:git status( .*)?)"]},
    "strict": {
        "deny": ["command(regex:curl( .*)?)",
                 "command(regex:git config --global core\\.hooksPath( .*)?)",
                 "read_file(.env)", "command(regex:wget( .*)?)"],
        "ask": ["command(*)", "command(regex:a\\+b \\[x\\]\\{1\\}\\|\\^\\$\\?\\\\y( .*)?)",
                "command(regex:npm run( .*)?)"],
        "allow": ["command(regex:git status( .*)?)"]},
}


def _monta_regex(raiz, payload, paths, anywhere=None):
    monta_raiz(raiz, False)
    alvo_json = os.path.join(raiz, "targets", "teste.json")
    d = json.loads(io.open(alvo_json, encoding="utf-8").read())
    d["files"] = [
        {"dest": {k: "${HOME}/rules.json" for k in ("windows", "linux", "darwin")},
         "format": "json", "strategy": "merge-permission-lists",
         "list_parent": "permissions", "lists": ["deny", "ask", "allow"],
         "payload": payload, "profile_patch": REGEX_PATCH,
         "command_regex_by_os": {k: paths for k in ("windows", "linux", "darwin")}},
    ]
    if anywhere is not None:
        d["files"][0]["command_regex_any_position"] = anywhere
    io.open(alvo_json, "w", encoding="utf-8", newline="\n").write(
        json.dumps(d, indent=2, ensure_ascii=False) + "\n")


def cenario_command_regex():
    """command_regex_by_os: prefix rules become full-line regex, after the profile patch."""
    listas = ["permissions.deny", "permissions.ask", "permissions.allow"]
    bytes_por_motor = {}
    for motor in ("py", "ps"):
        bytes_por_motor[motor] = {}
        for perfil, esperado in REGEX_ESPERADO.items():
            tmp = tempfile.mkdtemp(dir=TMPDIR)
            raiz = os.path.join(tmp, "raiz")
            home = os.path.join(tmp, "home")
            os.makedirs(raiz)
            os.makedirs(home)
            _monta_regex(raiz, REGEX_PAYLOAD, listas)
            _, rc, _ = roda(motor, raiz, home, perfil=perfil)
            escrito = _le_bytes(os.path.join(home, "rules.json"))
            perm = json.loads(escrito.decode("utf-8")).get("permissions", {}) if escrito else {}
            chk(rc == 0 and all(perm.get(k) == v for k, v in esperado.items()),
                "command_regex_by_os [%s]: %s rules rewritten" % (motor, perfil),
                "rc=%d got=%r" % (rc, perm))
            _, rc2, saida2 = roda(motor, raiz, home, perfil=perfil)
            chk(rc2 == 0 and "unchanged" in saida2,
                "command_regex_by_os [%s]: %s rerun is unchanged" % (motor, perfil))
            bytes_por_motor[motor][perfil] = escrito
            shutil.rmtree(tmp, ignore_errors=True)
    chk(bytes_por_motor["py"] == bytes_por_motor["ps"],
        "command_regex_by_os: both engines write the SAME bytes")

    repetido = json.loads(json.dumps(REGEX_PAYLOAD))
    repetido["permissions"]["deny"].append("command(regex:curl( .*)?)")
    nao_lista = json.loads(json.dumps(REGEX_PAYLOAD))
    nao_lista["permissions"]["mode"] = "x"
    casos = [(repetido, listas, "repeated in 'permissions.deny'", "repeat after rewrite"),
             (nao_lista, listas + ["permissions.mode"], "'permissions.mode' is not a list",
              "non-list path"),
             (REGEX_PAYLOAD, listas + ["permissions.gone"], "not found in payload",
              "missing path")]
    for motor in ("py", "ps"):
        for payload, paths, msg, rotulo in casos:
            tmp = tempfile.mkdtemp(dir=TMPDIR)
            raiz = os.path.join(tmp, "raiz")
            home = os.path.join(tmp, "home")
            os.makedirs(raiz)
            os.makedirs(home)
            _monta_regex(raiz, payload, paths)
            _, rc, saida = roda(motor, raiz, home, perfil="balanced")
            chk(rc == 1 and msg in saida and not os.listdir(home),
                "command_regex_by_os [%s]: %s fails closed and writes nothing" % (motor, rotulo),
                "rc=%d" % rc)
            shutil.rmtree(tmp, ignore_errors=True)


# Any-position form: deny and ask rules also match the command after a
# separator, so "git status; curl x" cannot pass the curl deny rule.
_AP_HEAD = "(.*[;&|({])?\\s*"
_AP_TAIL = "([\\s;&|)}].*)?"
REGEX_AP_ESPERADO = {
    "balanced": {
        "deny": ["command(regex:" + _AP_HEAD + "(?i:curl(\\.exe)?)" + _AP_TAIL + ")",
                 "command(regex:" + _AP_HEAD + "(?i:git(\\.exe)?) config --global core\\.hooksPath" + _AP_TAIL + ")",
                 "read_file(.env)", "command(regex:wget( .*)?)"],
        "ask": ["command(*)",
                "command(regex:" + _AP_HEAD + "(?i:a\\+b(\\.exe)?) \\[x\\]\\{1\\}\\|\\^\\$\\?\\\\y" + _AP_TAIL + ")"],
        "allow": ["command(regex:npm run( .*)?)", "command(regex:git status( .*)?)"]},
    "strict": {
        "deny": ["command(regex:" + _AP_HEAD + "(?i:curl(\\.exe)?)" + _AP_TAIL + ")",
                 "command(regex:" + _AP_HEAD + "(?i:git(\\.exe)?) config --global core\\.hooksPath" + _AP_TAIL + ")",
                 "read_file(.env)", "command(regex:wget( .*)?)"],
        "ask": ["command(*)",
                "command(regex:" + _AP_HEAD + "(?i:a\\+b(\\.exe)?) \\[x\\]\\{1\\}\\|\\^\\$\\?\\\\y" + _AP_TAIL + ")",
                "command(regex:" + _AP_HEAD + "(?i:npm(\\.exe)?) run" + _AP_TAIL + ")"],
        "allow": ["command(regex:git status( .*)?)"]},
}


def cenario_command_regex_any_position():
    """command_regex_any_position: deny and ask rules match chained commands."""
    listas = ["permissions.deny", "permissions.ask", "permissions.allow"]
    anywhere = ["permissions.deny", "permissions.ask"]
    bytes_por_motor = {}
    for motor in ("py", "ps"):
        bytes_por_motor[motor] = {}
        for perfil, esperado in REGEX_AP_ESPERADO.items():
            tmp = tempfile.mkdtemp(dir=TMPDIR)
            raiz = os.path.join(tmp, "raiz")
            home = os.path.join(tmp, "home")
            os.makedirs(raiz)
            os.makedirs(home)
            _monta_regex(raiz, REGEX_PAYLOAD, listas, anywhere)
            _, rc, _ = roda(motor, raiz, home, perfil=perfil)
            escrito = _le_bytes(os.path.join(home, "rules.json"))
            perm = json.loads(escrito.decode("utf-8")).get("permissions", {}) if escrito else {}
            chk(rc == 0 and all(perm.get(k) == v for k, v in esperado.items()),
                "command_regex_any_position [%s]: %s deny and ask match anywhere" % (motor, perfil),
                "rc=%d got=%r" % (rc, perm))
            _, rc2, saida2 = roda(motor, raiz, home, perfil=perfil)
            chk(rc2 == 0 and "unchanged" in saida2,
                "command_regex_any_position [%s]: %s rerun is unchanged" % (motor, perfil))
            bytes_por_motor[motor][perfil] = escrito
            shutil.rmtree(tmp, ignore_errors=True)
    chk(bytes_por_motor["py"] == bytes_por_motor["ps"],
        "command_regex_any_position: both engines write the SAME bytes")

    msg = "command_regex_any_position must list distinct paths of command_regex_by_os"
    casos = [("permissions.deny", "not a list"),
             (["permissions.deny", "permissions.deny"], "repeat"),
             (["permissions.mode"], "path outside command_regex_by_os")]
    for motor in ("py", "ps"):
        for anywhere_ruim, rotulo in casos:
            tmp = tempfile.mkdtemp(dir=TMPDIR)
            raiz = os.path.join(tmp, "raiz")
            home = os.path.join(tmp, "home")
            os.makedirs(raiz)
            os.makedirs(home)
            _monta_regex(raiz, REGEX_PAYLOAD, listas, anywhere_ruim)
            _, rc, saida = roda(motor, raiz, home, perfil="balanced")
            chk(rc == 1 and msg in saida and not os.listdir(home),
                "command_regex_any_position [%s]: %s fails closed and writes nothing" % (motor, rotulo),
                "rc=%d" % rc)
            shutil.rmtree(tmp, ignore_errors=True)


HOME_RULES_PAYLOAD = {"permissions": {
    "deny": ["read_file(~/.ssh)", "write_file(~/.gitconfig)", "read_file(.env)",
             "command(curl)", "write_file(.git/)", "read_file(~)"],
    "ask": [],
    "allow": ["read_file(~/notes)"]}}


def _monta_home_rules(raiz, payload, home_paths):
    monta_raiz(raiz, False)
    alvo_json = os.path.join(raiz, "targets", "teste.json")
    d = json.loads(io.open(alvo_json, encoding="utf-8").read())
    d["files"] = [
        {"dest": {k: "${HOME}/rules.json" for k in ("windows", "linux", "darwin")},
         "format": "json", "strategy": "merge-permission-lists",
         "list_parent": "permissions", "lists": ["deny", "ask", "allow"],
         "payload": payload,
         "home_path_rules_by_os": {k: home_paths for k in ("windows", "linux", "darwin")}},
    ]
    io.open(alvo_json, "w", encoding="utf-8", newline="\n").write(
        json.dumps(d, indent=2, ensure_ascii=False) + "\n")


def cenario_home_path_rules():
    """home_path_rules_by_os: read_file(~/x) and write_file(~/x) get the absolute HOME."""
    normalizado = {}
    for motor in ("py", "ps"):
        tmp = tempfile.mkdtemp(dir=TMPDIR)
        raiz = os.path.join(tmp, "raiz")
        home = os.path.join(tmp, "home")
        os.makedirs(raiz)
        os.makedirs(home)
        base = os.path.abspath(home).replace("\\", "/").rstrip("/")
        _monta_home_rules(raiz, HOME_RULES_PAYLOAD, ["permissions.deny"])
        _, rc, _ = roda(motor, raiz, home)
        escrito = _le_bytes(os.path.join(home, "rules.json"))
        perm = json.loads(escrito.decode("utf-8")).get("permissions", {}) if escrito else {}
        esperado_deny = ["read_file(%s/.ssh)" % base, "write_file(%s/.gitconfig)" % base,
                         "read_file(.env)", "command(curl)", "write_file(.git/)", "read_file(~)"]
        chk(rc == 0 and perm.get("deny") == esperado_deny
            and perm.get("allow") == ["read_file(~/notes)"],
            "home_path_rules_by_os [%s]: listed rules get the absolute HOME, others stay" % motor,
            "rc=%d got=%r" % (rc, perm))
        _, rc2, saida2 = roda(motor, raiz, home)
        chk(rc2 == 0 and "unchanged" in saida2,
            "home_path_rules_by_os [%s]: rerun is unchanged" % motor)
        normalizado[motor] = (escrito or b"").replace(base.encode("utf-8"), b"<HOME>")
        shutil.rmtree(tmp, ignore_errors=True)
    chk(normalizado["py"] == normalizado["ps"] and b"<HOME>" in normalizado["py"],
        "home_path_rules_by_os: both engines write the SAME bytes, apart from the HOME")

    for motor in ("py", "ps"):
        for rotulo, payload in (
                ("deny not a list", {"permissions": {"deny": "read_file(~/.ssh)", "ask": [], "allow": []}}),
                ("repeat after the rewrite", None)):
            tmp = tempfile.mkdtemp(dir=TMPDIR)
            raiz = os.path.join(tmp, "raiz")
            home = os.path.join(tmp, "home")
            os.makedirs(raiz)
            os.makedirs(home)
            if payload is None:
                base = os.path.abspath(home).replace("\\", "/").rstrip("/")
                payload = {"permissions": {"deny": ["read_file(~/.ssh)", "read_file(%s/.ssh)" % base],
                                           "ask": [], "allow": []}}
            _monta_home_rules(raiz, payload, ["permissions.deny"])
            _, rc, saida = roda(motor, raiz, home)
            chk(rc == 1 and "home_path_rules_by_os" in saida and not os.listdir(home),
                "home_path_rules_by_os [%s]: %s fails closed and writes nothing" % (motor, rotulo),
                "rc=%d" % rc)
            shutil.rmtree(tmp, ignore_errors=True)


DEDUP_PAYLOAD = {"permissions": {
    "deny": ["command(curl)"],
    "ask": ["command(npm run)", "command(git push)"],
    "allow": ["command(git status)"]}}
# A previous install left npm run in allow; the user also allowed curl and
# git push themself, and keeps a rule of their own plus a non-string entry.
DEDUP_SEED = {"permissions": {
    "allow": ["command(npm run)", "command(mine)", "command(curl)", 7, "command(git push)"],
    "deny": [],
    "ask": ["command(curl)"]},
    "other": True}
DEDUP_ESPERADO = {
    "allow": ["command(mine)", 7, "command(git status)"],
    "deny": ["command(curl)"],
    "ask": ["command(npm run)", "command(git push)"]}


def _monta_dedup(raiz, ordem):
    monta_raiz(raiz, False)
    alvo_json = os.path.join(raiz, "targets", "teste.json")
    d = json.loads(io.open(alvo_json, encoding="utf-8").read())
    spec = {"dest": {k: "${HOME}/rules.json" for k in ("windows", "linux", "darwin")},
            "format": "json", "strategy": "merge-permission-lists",
            "list_parent": "permissions", "lists": ["deny", "ask", "allow"],
            "payload": DEDUP_PAYLOAD}
    if ordem is not None:
        spec["stricter_list_wins"] = ordem
    d["files"] = [spec]
    io.open(alvo_json, "w", encoding="utf-8", newline="\n").write(
        json.dumps(d, indent=2, ensure_ascii=False) + "\n")


def _semeia_dedup(home):
    io.open(os.path.join(home, "rules.json"), "w", encoding="utf-8", newline="\n").write(
        json.dumps(DEDUP_SEED, indent=2) + "\n")


def cenario_stricter_list_wins():
    """stricter_list_wins: a rule stays only in the strictest list that names it."""
    bytes_por_motor = {}
    for motor in ("py", "ps"):
        tmp = tempfile.mkdtemp(dir=TMPDIR)
        raiz = os.path.join(tmp, "raiz")
        home = os.path.join(tmp, "home")
        os.makedirs(raiz)
        os.makedirs(home)
        _monta_dedup(raiz, ["deny", "ask", "allow"])
        _semeia_dedup(home)
        _, rc, saida = roda(motor, raiz, home)
        escrito = _le_bytes(os.path.join(home, "rules.json"))
        dados = json.loads(escrito.decode("utf-8")) if escrito else {}
        chk(rc == 0 and dados.get("permissions") == DEDUP_ESPERADO and dados.get("other") is True,
            "stricter_list_wins [%s]: duplicates leave the milder list" % motor,
            "rc=%d got=%r" % (rc, dados.get("permissions")))
        chk("-4 duplicates" in saida,
            "stricter_list_wins [%s]: reports the removed count" % motor)
        _, rc2, saida2 = roda(motor, raiz, home)
        chk(rc2 == 0 and "unchanged" in saida2,
            "stricter_list_wins [%s]: rerun is unchanged" % motor)
        bytes_por_motor[motor] = escrito
        shutil.rmtree(tmp, ignore_errors=True)

        # Without the field the merge keeps every existing rule, as before.
        tmp = tempfile.mkdtemp(dir=TMPDIR)
        raiz = os.path.join(tmp, "raiz")
        home = os.path.join(tmp, "home")
        os.makedirs(raiz)
        os.makedirs(home)
        _monta_dedup(raiz, None)
        _semeia_dedup(home)
        _, rc, _ = roda(motor, raiz, home)
        escrito = _le_bytes(os.path.join(home, "rules.json"))
        perm = json.loads(escrito.decode("utf-8")).get("permissions", {}) if escrito else {}
        chk(rc == 0 and "command(npm run)" in perm.get("allow", []),
            "stricter_list_wins [%s]: absent field removes nothing" % motor)
        shutil.rmtree(tmp, ignore_errors=True)
    chk(bytes_por_motor["py"] == bytes_por_motor["ps"],
        "stricter_list_wins: both engines write the SAME bytes")

    casos = [(["deny"], "a single list"), (["deny", "gone"], "an unknown list"),
             (["ask", "ask"], "a repeated list"), ("deny", "a non-list value")]
    for motor in ("py", "ps"):
        for ordem, rotulo in casos:
            tmp = tempfile.mkdtemp(dir=TMPDIR)
            raiz = os.path.join(tmp, "raiz")
            home = os.path.join(tmp, "home")
            os.makedirs(raiz)
            os.makedirs(home)
            _monta_dedup(raiz, ordem)
            _semeia_dedup(home)
            antes = _le_bytes(os.path.join(home, "rules.json"))
            _, rc, saida = roda(motor, raiz, home)
            chk(rc == 1 and "stricter_list_wins must name" in saida and
                _le_bytes(os.path.join(home, "rules.json")) == antes,
                "stricter_list_wins [%s]: %s fails closed and writes nothing" % (motor, rotulo),
                "rc=%d" % rc)
            shutil.rmtree(tmp, ignore_errors=True)

ARGS = None


def main():
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true")
    ARGS = ap.parse_args()

    if not POWERSHELL:
        print("PARITY-BEHAVIOR: SKIP powershell-not-found")
        return 0

    print("=" * 78)
    print("Behavioral parity: superseded_by")
    print("=" * 78)

    cenario("without superseded_by", False, False, None, {"bloco": True})
    cenario("supersede declared, file absent", True, False, None,
            {"bloco": True})
    cenario("supersede active: block removed", True, True,
            DEV_BEFORE + "\n" + MARCADOR + "\nOLD\n" + MARCADOR + "\n\n" + DEV_AFTER,
            {"bloco": False, "preserva": ["I use pnpm", "Text that the dev wrote"]})
    cenario("supersede active, target without block", True, True, DEV_BEFORE,
            {"bloco": False, "preserva": ["I use pnpm"]})

    print("")
    print("=" * 78)
    print("Behavioral parity: remove")
    print("=" * 78)

    cenario_remove("remove with file present", True)
    cenario_remove("remove with file already absent", False)

    print("")
    print("=" * 78)
    print("Behavioral parity: rerun with nothing to change")
    print("=" * 78)

    cenario_reaplica("overwrite rerun", "overwrite")
    cenario_reaplica("md-block rerun", "md-block")
    cenario_reaplica("md-block written by an older engine", "md-block",
                     "\n\n" + MARCADOR + "\nRULE ONE\n" + MARCADOR + "\n")

    cenario_backup_unico("two strategies, existing file", b'{"model": "mine"}\n')
    cenario_backup_unico("two strategies, new file", None)

    print("")
    print("=" * 78)
    print("Behavioral parity: append_if_selected")
    print("=" * 78)

    cenario_fragmento()

    print("")
    print("=" * 78)
    print("Behavioral parity: profile_patch")
    print("=" * 78)

    cenario_perfil()
    cenario_command_regex()
    cenario_command_regex_any_position()
    cenario_home_path_rules()

    print("")
    print("=" * 78)
    print("Behavioral parity: stricter_list_wins")
    print("=" * 78)

    cenario_stricter_list_wins()

    print("")
    print("RESULT: %d OK, %d FAIL" % (_ok, _fail))
    print("PARITY-BEHAVIOR: DONE ok=%d fail=%d" % (_ok, _fail))
    return 1 if _fail else 0


if __name__ == "__main__":
    sys.exit(main())
