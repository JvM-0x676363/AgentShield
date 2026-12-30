#!/usr/bin/env bash

set -u

BASE_DIR='/var/tmp'
ZIP="$BASE_DIR/agent-shield.zip"

json_escape() {
    local value="$1"
    value=${value//\\/\\\\}; value=${value//\"/\\\"}; value=${value//$'\n'/\\n}; value=${value//$'\r'/\\r}; value=${value//$'\t'/\\t}
    printf '%s' "$value"
}

cleanup_ok=false
removed_zip=false
removed_dir=false
cleanup_error=''

if [[ "$BASE_DIR" != '/var/tmp' ]]; then
    cleanup_error='Unexpected staging directory.'
else
    cleanup_ok=true
    if [[ -e "$ZIP" ]]; then
        if rm -f -- "$ZIP"; then removed_zip=true; else cleanup_ok=false; cleanup_error='Could not remove staged package.'; fi
    fi
    # The first name is from versions before 1.3.15. Every user can write to
    # BASE_DIR, so remove only a real directory that this account owns.
    for dir in "$BASE_DIR/agent-shield" "$BASE_DIR"/agentshield.????????; do
        if [[ -d "$dir" && ! -L "$dir" && -O "$dir" ]]; then
            if rm -rf -- "$dir"; then removed_dir=true; else cleanup_ok=false; cleanup_error='Could not remove extracted package.'; fi
        fi
    done
fi

printf '{"cleanup_ok":%s,"removed_zip":%s,"removed_dir":%s,"base_dir":"%s","cleanup_error":"%s"}\n' \
    "$cleanup_ok" "$removed_zip" "$removed_dir" "$BASE_DIR" "$(json_escape "$cleanup_error")"
