#!/usr/bin/env bash

# The package builder pins the deployment ZIP digest in this assignment.
# When using a source template, set it to the verified SHA-256 before upload.
EXPECTED_PACKAGE_SHA256='<AGENTSHIELD_PACKAGE_SHA256>'
set -u

PATH='/usr/bin:/bin:/usr/sbin:/sbin'
export PATH

# Homebrew gives these folders to a normal user, and root must not run a program that
# such a user can replace. Use one only if root owns it and no one else can write to it.
root_only_dir() {
    local mode links owner rest
    read -r mode links owner rest < <(ls -ldn "$1/." 2>/dev/null) || return 1
    [[ "$owner" == '0' && "${mode:5:1}" != 'w' && "${mode:8:1}" != 'w' ]]
}
for dir in '/usr/local/bin' '/opt/homebrew/bin'; do
    if root_only_dir "$dir"; then PATH="$PATH:$dir"; fi
done
BASE_DIR='/var/tmp'
ZIP="$BASE_DIR/agent-shield.zip"
# Every user can write to BASE_DIR. The work folder is private, so no other user
# can prepare it, or change a file between the hash check and its execution.
WORK_DIR=''

case "$(uname -s)" in
    Darwin) PLATFORM='mac' ;;
    Linux) PLATFORM='linux' ;;
    *) PLATFORM='unknown' ;;
esac

json_escape() {
    local value="$1"
    value=${value//\\/\\\\}; value=${value//\"/\\\"}; value=${value//$'\n'/\\n}; value=${value//$'\r'/\\r}; value=${value//$'\t'/\\t}
    printf '%s' "$value"
}

json_bool() { [[ "$1" == 'true' ]] && printf 'true' || printf 'false'; }

sha256_file() {
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | awk '{print $1}';
    elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | awk '{print $1}';
    else return 1; fi
}

OUTCOME='error'; PACKAGE_SHA256=''; EXTRACT_OK='false'; ERROR=''
PRECHECK_COMPLIANT='false'; PRECHECK_CODE=-1; DEPLOY_RAN='false'; DEPLOY_STATUS=''; DEPLOY_CODE=-1
VALIDATE_COMPLIANT='false'; VALIDATE_CODE=-1; CLEANUP_OK='false'; CLEANUP_ERROR=''

emit() {
    printf '{"outcome":"%s","platform":"%s","package_sha256":"%s","extract_ok":%s,"precheck_compliant":%s,"precheck_exit_code":%d,"deploy_ran":%s,"deploy_status":"%s","deploy_exit_code":%d,"validate_compliant":%s,"validate_exit_code":%d,"deploy_log_path":"/var/log/agentshield/agent-shield-deploy.log","error":"%s","cleanup_ok":%s,"cleanup_error":"%s"}\n' \
        "$OUTCOME" "$PLATFORM" "$(json_escape "$PACKAGE_SHA256")" "$(json_bool "$EXTRACT_OK")" \
        "$(json_bool "$PRECHECK_COMPLIANT")" "$PRECHECK_CODE" "$(json_bool "$DEPLOY_RAN")" \
        "$(json_escape "$DEPLOY_STATUS")" "$DEPLOY_CODE" "$(json_bool "$VALIDATE_COMPLIANT")" "$VALIDATE_CODE" \
        "$(json_escape "$ERROR")" "$(json_bool "$CLEANUP_OK")" "$(json_escape "$CLEANUP_ERROR")"
}

run_package_script() {
    local output
    output="$(/bin/bash "$@" 2>&1)"
    RUN_CODE=$?
    RUN_JSON="$(printf '%s\n' "$output" | grep -E '^[[:space:]]*\{' | tail -n 1)"
}

has_compliance_result() { [[ "$1" =~ \"compliant\"[[:space:]]*:[[:space:]]*(true|false) ]]; }
is_compliant() { [[ "$1" =~ \"compliant\"[[:space:]]*:[[:space:]]*true ]]; }

cleanup() {
    if [[ "$BASE_DIR" != '/var/tmp' ]]; then CLEANUP_ERROR='Unexpected staging directory.'; return; fi
    if { [[ -z "$WORK_DIR" ]] || rm -rf -- "$WORK_DIR"; } && rm -f -- "$ZIP"; then CLEANUP_OK='true'; else CLEANUP_ERROR='Could not remove AgentShield staging.'; fi
}

main() {
    if [[ ! "$EXPECTED_PACKAGE_SHA256" =~ ^[a-fA-F0-9]{64}$ ]]; then ERROR='Expected package SHA-256 is not configured.'; return; fi
    if [[ ! -f "$ZIP" ]]; then ERROR='AgentShield package was not found in the approved staging directory.'; return; fi
    # On macOS without the command line tools, python3 exists but does not run.
    if ! python3 -c 'import json, zipfile' >/dev/null 2>&1; then ERROR='No working Python 3 was found in a folder that only root can change.'; return; fi
    WORK_DIR="$(mktemp -d "$BASE_DIR/agentshield.XXXXXXXX")" || { WORK_DIR=''; ERROR='Could not create a private work directory.'; return; }
    local package_zip="$WORK_DIR/agent-shield.zip" package_dir="$WORK_DIR/package"
    # Hash and extract the private copy, never the file in the shared directory.
    cp -- "$ZIP" "$package_zip" || { ERROR='Could not copy the package.'; return; }
    PACKAGE_SHA256="$(sha256_file "$package_zip")" || { ERROR='No SHA-256 utility is available.'; return; }
    local actual_hash expected_hash
    actual_hash="$(printf '%s' "$PACKAGE_SHA256" | tr '[:upper:]' '[:lower:]')"
    expected_hash="$(printf '%s' "$EXPECTED_PACKAGE_SHA256" | tr '[:upper:]' '[:lower:]')"
    if [[ "$actual_hash" != "$expected_hash" ]]; then ERROR='AgentShield package SHA-256 did not match the configured value.'; return; fi
    mkdir "$package_dir" || { ERROR='Could not create extraction directory.'; return; }
    if command -v unzip >/dev/null 2>&1; then unzip -oq "$package_zip" -d "$package_dir" || { ERROR='Package extraction failed.'; return; }
    else python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$package_zip" "$package_dir" || { ERROR='Package extraction failed.'; return; }; fi
    EXTRACT_OK='true'

    run_package_script "$package_dir/Test-AgentShieldManaged.sh" --output-mode Quiet
    PRECHECK_CODE=$RUN_CODE
    if ! has_compliance_result "$RUN_JSON"; then OUTCOME='precheck_failed'; return; fi
    if is_compliant "$RUN_JSON"; then PRECHECK_COMPLIANT='true'; OUTCOME='already_compliant'; return; fi

    run_package_script "$package_dir/deploy.sh" --force --skip-tools --skip-vscode --output-mode Quiet
    DEPLOY_RAN='true'; DEPLOY_CODE=$RUN_CODE
    if [[ "$RUN_JSON" =~ \"status\"[[:space:]]*:[[:space:]]*\"([a-z]+)\" ]]; then DEPLOY_STATUS="${BASH_REMATCH[1]}"; else DEPLOY_STATUS='unparsed'; fi
    if [[ "$DEPLOY_CODE" -ne 0 || "$DEPLOY_STATUS" != 'success' ]]; then OUTCOME='deploy_failed'; return; fi

    run_package_script "$package_dir/Test-AgentShieldManaged.sh" --output-mode Quiet
    VALIDATE_CODE=$RUN_CODE
    if ! has_compliance_result "$RUN_JSON"; then OUTCOME='validation_failed'; return; fi
    if is_compliant "$RUN_JSON"; then VALIDATE_COMPLIANT='true'; OUTCOME='compliant_after_deploy'; else OUTCOME='not_compliant_after_deploy'; fi
}

main
cleanup
emit
