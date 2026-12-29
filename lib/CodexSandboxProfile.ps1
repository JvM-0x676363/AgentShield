# Provisioning of Codex elevated fallback on Windows per profile.
# requirements.toml prefers MXC; this is the only other backend it permits.
# Setup is administrative; developer session and commands are not.

function Resolve-CodexExecutableForProfile {
    param(
        [string]$TargetHome
    )

    # Codex Desktop installs the binary per user. Do not use PATH here: in
    # deploys run as SYSTEM (or on a shared machine), it might point to
    # another user's installation. Search is restricted to the profile
    # receiving the sandbox and accepts only one version depth.
    $binRoot = Join-Path $TargetHome "AppData\Local\OpenAI\Codex\bin"
    $candidates = @(Get-ChildItem -Path (Join-Path $binRoot "*\codex.exe") -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending)
    if ($candidates.Count -eq 0) { return $null }
    return $candidates[0].FullName
}

# Result for the final report. A deploy handles several profiles: keep the worst.
function Set-CodexSandboxState {
    param([string]$State)
    $order = @("not_run", "ready", "desktop", "pending", "failed")
    if ([array]::IndexOf($order, $State) -gt [array]::IndexOf($order, $script:CodexSandboxState)) {
        $script:CodexSandboxState = $State
    }
}

function Write-CodexSandboxNotice {
    if ($script:CodexSandboxState -eq "failed") {
        Warn "Codex sandbox: the elevated setup FAILED. Codex may not start on this machine."
        Warn "  The Codex rules are installed. See docs/WINDOWS-SANDBOX.md in the repository."
    }
}

# Codex Desktop can own the two sandbox accounts of the machine. The setup helper
# then refuses to change them. Returns the Codex home that the owner registered,
# or "" when no Desktop owns the accounts.
function Get-CodexSandboxOwner {
    param([string]$Record)
    if ([string]::IsNullOrWhiteSpace($Record)) { return "" }
    try { $data = $Record | ConvertFrom-Json } catch { return "" }
    if (-not $data.runtime -or -not $data.codex_home) { return "" }
    return ([string]$data.codex_home -replace '^\\\\\?\\', '').TrimEnd('\')
}

function Read-CodexSandboxRecord {
    $key = "HKLM:\SOFTWARE\OpenAI\Codex\WindowsSandboxService\RegisteredCore"
    $item = Get-ItemProperty -Path $key -Name ProvisionedInstallation -ErrorAction SilentlyContinue
    if ($item) { return [string]$item.ProvisionedInstallation }
    return ""
}

# Before 0.167.0, Codex on Windows cannot start its sandbox when the parent folder
# of a denied path does not exist (CreateProcessSecurityEnvironment, 0x80070003).
function Test-CodexCliOutdated {
    param([string]$VersionText)
    $m = [regex]::Match([string]$VersionText, '\d+\.\d+\.\d+')
    return ($m.Success -and [version]$m.Value -lt [version]"0.167.0")
}

function Write-CodexVersionNotice {
    if (-not (Get-Command codex -ErrorAction SilentlyContinue)) { return }
    $text = ""
    try { $text = (& codex --version 2>$null | Out-String).Trim() } catch { return }
    if (Test-CodexCliOutdated -VersionText $text) {
        Warn "$text is too old for these rules on Windows. It may not start (0x80070003)."
        Warn "  Update the Codex CLI to 0.167.0 or later."
    }
}

function Initialize-CodexElevatedSandbox {
    param(
        [string]$TargetUser,
        [string]$TargetHome,
        [bool]$DryRun
    )

    if ([string]::IsNullOrWhiteSpace($TargetUser) -or
        [string]::IsNullOrWhiteSpace($TargetHome)) {
        Warn "    Codex sandbox: missing target identity or home profile -- setup skipped"
        Set-CodexSandboxState "failed"
        return $false
    }

    $owner = Get-CodexSandboxOwner -Record (Read-CodexSandboxRecord)
    if ($owner) {
        if ($owner -eq (Join-Path $TargetHome ".codex")) {
            Info "    Codex sandbox: Codex Desktop manages it for $TargetUser -- no setup needed"
            if (-not $DryRun) { Set-CodexSandboxState "desktop" }
            return $true
        }
        Warn "    Codex sandbox: Codex Desktop of another profile owns the sandbox accounts -- setup not possible for $TargetUser"
        if (-not $DryRun) { Set-CodexSandboxState "failed" }
        return $false
    }

    $codexPath = Resolve-CodexExecutableForProfile -TargetHome $TargetHome
    if ([string]::IsNullOrWhiteSpace($codexPath)) {
        Warn "    Codex sandbox: binary not found in profile of $TargetUser -- setup pending"
        Warn "      Install Codex Desktop in that profile and reapply this package as Administrator."
        Set-CodexSandboxState "pending"
        return $false
    }

    $codexHome = Join-Path $TargetHome ".codex"
    if ($DryRun) {
        Info "    [dry-run] codex sandbox setup --elevated --user $TargetUser --codex-home $codexHome"
        return $true
    }

    try {
        # Codex itself makes this operation safe for reapplication; thus a
        # rollout also repairs a missing setup after a client upgrade.
        & $codexPath sandbox setup --elevated --user $TargetUser --codex-home $codexHome
        if ($LASTEXITCODE -ne 0) {
            Warn "    Codex sandbox: elevated setup failed for $TargetUser (rc=$LASTEXITCODE)"
            Set-CodexSandboxState "failed"
            return $false
        }
        Info "    Codex sandbox: elevated fallback provisioned for $TargetUser"
        Set-CodexSandboxState "ready"
        return $true
    } catch {
        Warn "    Codex sandbox: elevated setup failed for $TargetUser -- $($_.Exception.Message)"
        Set-CodexSandboxState "failed"
        return $false
    }
}
