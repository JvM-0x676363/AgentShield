#!/usr/bin/env bash
# Removes what the AgentShield installer wrote. Shows a plan; --apply removes.
# Usage: bash uninstall.sh [--apply] [--show-rules]
#        sudo bash uninstall.sh --managed [--apply]

set -euo pipefail
# A run as root must not leave a root-owned __pycache__ beside the package.
export PYTHONDONTWRITEBYTECODE=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Distribution ZIP: package root. Source checkout: scripts/unix/.
[[ -d "$ROOT/targets" ]] || ROOT="$(cd "$ROOT/../.." && pwd)"

# On macOS without the command line tools, python3 exists but does not run.
for candidate in python3 python; do
    if "$candidate" -c 'import sys; sys.exit(sys.version_info[0] != 3)' > /dev/null 2>&1; then
        exec "$candidate" "$ROOT/lib/uninstall.py" "$@"
    fi
done
echo "[ERROR] Python 3 is required. Nothing was changed." >&2
exit 2
