[CmdletBinding()]
param(
    [ValidateSet("Console", "Json", "Quiet")]
    [string]$OutputMode = "Quiet"
)

$ErrorActionPreference = "Stop"
$ScriptLocation = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
$Root = if (Test-Path (Join-Path $ScriptLocation "policy")) {
    $ScriptLocation
} else {
    Split-Path -Parent (Split-Path -Parent $ScriptLocation)
}
$runId = [guid]::NewGuid().ToString()
$started = [DateTime]::UtcNow
$checks = @()

function Get-Sha256 {
    param([string]$Path)
    $hash = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.IO.File]::ReadAllBytes($Path)
        return -join ($hash.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") })
    } finally { $hash.Dispose() }
}

function Add-Check {
    param([string]$Name, [bool]$Passed)
    $script:checks += [ordered]@{ name = $Name; passed = $Passed }
}

function Test-Identical {
    param([string]$Name, [string]$Expected, [string]$Actual)
    Add-Check -Name $Name -Passed ((Test-Path -LiteralPath $Actual) -and
        ((Get-Sha256 $Expected) -eq (Get-Sha256 $Actual)))
}

# An optional template may extend requirements.toml through append_if_selected
# in targets\codex-managed.json. The detector does not know which templates
# were selected, so it accepts the base file plus any subset of the declared
# fragments, composed in manifest order exactly as the engine writes them.
function Test-CodexRequirements {
    param([string]$Actual)
    if (-not (Test-Path -LiteralPath $Actual)) { Add-Check -Name "codex_requirements" -Passed $false; return }
    $enc = New-Object System.Text.UTF8Encoding($false)
    $base = [IO.File]::ReadAllText((Join-Path $Root "policy\codex-requirements.toml"))
    $fragments = @()
    $manifest = Get-Content -LiteralPath (Join-Path $Root "targets\codex-managed.json") -Raw | ConvertFrom-Json
    foreach ($spec in @($manifest.files)) {
        if (-not ($spec.dest.PSObject.Properties.Name -contains "windows")) { continue }
        if (-not ($spec.PSObject.Properties.Name -contains "append_if_selected")) { continue }
        foreach ($entry in @($spec.append_if_selected)) {
            $fragments += [IO.File]::ReadAllText((Join-Path $Root $entry.fragment))
        }
    }
    $actualHash = Get-Sha256 $Actual
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $passed = $false
    try {
        for ($mask = 0; $mask -lt [Math]::Pow(2, $fragments.Count); $mask++) {
            $content = $base
            for ($i = 0; $i -lt $fragments.Count; $i++) {
                if (($mask -band [int][Math]::Pow(2, $i)) -eq 0) { continue }
                if (-not $content.EndsWith("`n")) { $content += "`n" }
                $content += "`n" + $fragments[$i]
            }
            $bytes = $enc.GetBytes(($content -replace "`r`n", "`n"))
            $candidate = -join ($sha.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") })
            if ($candidate -eq $actualHash) { $passed = $true; break }
        }
    } finally { $sha.Dispose() }
    Add-Check -Name "codex_requirements" -Passed $passed
}

$programData = [Environment]::GetFolderPath("CommonApplicationData")
$programFiles = [Environment]::GetFolderPath("ProgramFiles")
Test-CodexRequirements (Join-Path $programData "OpenAI\Codex\requirements.toml")
Test-Identical "claude_statusline" (Join-Path $Root "statusline\security-status.py") (Join-Path $programFiles "ClaudeCode\statusline-security.py")

# The installer records the deployment profile beside the managed settings.
# A missing marker means balanced (installs older than the profiles). Only
# developer turns allowManagedPermissionRulesOnly off; an unknown value fails
# both checks. The lock is a top-level key: Claude Code ignores it inside
# permissions, so a file with only the nested copy fails. Returns the profile it verified against.
function Test-ClaudeManagedSettings {
    param([string]$MarkerPath, [string]$SettingsPath)
    $deployed = "balanced"
    $profileOk = $true
    if (Test-Path -LiteralPath $MarkerPath) {
        try { $deployed = [string]((Get-Content -LiteralPath $MarkerPath -Raw | ConvertFrom-Json).profile) } catch { $deployed = "" }
        $profileOk = @("strict", "balanced", "developer") -ccontains $deployed
    }
    Add-Check "claude_profile_marker" $profileOk
    $settingsOk = $false
    if ($profileOk -and (Test-Path -LiteralPath $SettingsPath)) {
        try {
            $settings = Get-Content -LiteralPath $SettingsPath -Raw | ConvertFrom-Json
            $settingsOk = $settings.permissions.disableBypassPermissionsMode -eq "disable" -and
                $settings.allowManagedPermissionRulesOnly -eq ($deployed -ne "developer") -and
                $settings.allowManagedHooksOnly -eq $true
        } catch { $settingsOk = $false }
    }
    Add-Check "claude_managed_controls" $settingsOk
    return $deployed
}

$deployedProfile = Test-ClaudeManagedSettings `
    -MarkerPath (Join-Path $programFiles "ClaudeCode\agentshield-profile.json") `
    -SettingsPath (Join-Path $programFiles "ClaudeCode\managed-settings.json")

$managedClaude = Join-Path $programFiles "ClaudeCode\CLAUDE.md"
$markerOk = $false
if (Test-Path -LiteralPath $managedClaude) {
    $marker = "<!-- security-team-block -->"
    $markerOk = ([regex]::Matches((Get-Content -LiteralPath $managedClaude -Raw),
        [regex]::Escape($marker))).Count -eq 2
}
Add-Check "claude_managed_guidance" $markerOk
Add-Check "claude_managed_mcp_absent" (-not (Test-Path -LiteralPath (Join-Path $programFiles "ClaudeCode\managed-mcp.json")))

$failed = @($checks | Where-Object { -not $_.passed })
$exitCode = if ($failed.Count) { 1 } else { 0 }
$result = [ordered]@{
    schema_version = 1; event = "result"; run_id = $runId
    started_at_utc = $started.ToString("o")
    duration_ms = [int][math]::Round(([DateTime]::UtcNow - $started).TotalMilliseconds)
    status = if ($exitCode) { "failed" } else { "success" }
    exit_code = $exitCode; runner = "detect-managed"; scope = "machine"
    compliant = ($exitCode -eq 0); profile = $deployedProfile; checks = $checks
}
if ($OutputMode -eq "Console") { $checks | Format-Table -AutoSize }
$result | ConvertTo-Json -Compress -Depth 4
exit $exitCode
