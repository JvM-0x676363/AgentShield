#!/usr/bin/env bash
# Downloads one AgentShield release, checks its SHA-256 and runs its installer.
# Usage: curl -fsSL <release>/get.sh | sudo bash
#        curl -fsSL <release>/get.sh | sudo bash -s -- --dry-run
#
# build-package.ps1 replaces both markers. The copy in the repository does not
# run: use the one attached to a release.

set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1

VERSION='<AGENTSHIELD_VERSION>'
EXPECTED_PACKAGE_SHA256='<AGENTSHIELD_PACKAGE_SHA256>'
PACKAGE_URL="https://github.com/JvM-0x676363/AgentShield/releases/download/v${VERSION}/agent-shield.zip"
WORK_DIR=""

fail() { echo "[ERROR] $*" >&2; exit 1; }
cleanup() { if [[ -n "$WORK_DIR" ]]; then rm -rf -- "$WORK_DIR"; fi; }

# Bash reads a piped script while it runs it. All work is in main, called on the
# last line, so a download that stops halfway runs nothing.
main() {
    [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$EXPECTED_PACKAGE_SHA256" =~ ^[a-f0-9]{64}$ ]] \
        || fail "This copy has no release data. Use the get.sh file of a release."
    command -v curl > /dev/null 2>&1 || fail "curl is required."
    # On macOS without the command line tools, python3 exists but does not run.
    python3 -c 'import hashlib, zipfile' > /dev/null 2>&1 || fail "Python 3 is required."

    WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/agentshield.XXXXXXXX")"
    trap cleanup EXIT
    local zip="$WORK_DIR/agent-shield.zip" actual rc=0

    echo "[INFO] Downloading AgentShield $VERSION"
    curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 --retry 2 -o "$zip" "$PACKAGE_URL" \
        || fail "The download failed: $PACKAGE_URL"
    actual="$(python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$zip")"
    [[ "$actual" == "$EXPECTED_PACKAGE_SHA256" ]] \
        || fail "The SHA-256 does not match. Nothing was installed. Expected $EXPECTED_PACKAGE_SHA256, got $actual."
    echo "[INFO] SHA-256 verified"

    python3 -m zipfile -e "$zip" "$WORK_DIR/package"
    # Standard input is this script: the installer must not read it.
    bash "$WORK_DIR/package/install.sh" "$@" < /dev/null || rc=$?
    exit "$rc"
}

main "$@"
