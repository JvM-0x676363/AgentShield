# Checks the Windows detector against synthetic files: the Codex requirements
# comparison and the Claude managed settings for each deployment profile.
# Also checks who owns the Codex sandbox accounts, and the minimum CLI version.
# Codex: checks the requirements comparison against
# synthetic files: the base policy and base + template fragment must pass;
# a tampered or fragment-only file must fail.
# Usage: powershell -NoProfile -File tests/detector-codex-requirements.ps1
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$detector = Join-Path $repo "scripts\windows\Test-AgentShieldManaged.ps1"

# Load only the detector's functions, without running its checks.
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($detector, [ref]$tokens, [ref]$errors)
$wanted = @("Get-Sha256", "Add-Check", "Test-CodexRequirements", "Test-ClaudeManagedSettings")
foreach ($fn in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true)) {
    if ($wanted -contains $fn.Name) { . ([ScriptBlock]::Create($fn.Extent.Text)) }
}
$Root = $repo

$tmpBase = if ($env:AGENTSHIELD_TEST_TMPDIR) { $env:AGENTSHIELD_TEST_TMPDIR } else { [IO.Path]::GetTempPath() }
$tmp = Join-Path $tmpBase ("detector-codex-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tmp | Out-Null
$enc = New-Object System.Text.UTF8Encoding($false)
$base = [IO.File]::ReadAllText((Join-Path $repo "policy\codex-requirements.toml"))
$frag = [IO.File]::ReadAllText((Join-Path $repo "policy\codex-template-code-quality-requirements.toml"))
$withFrag = $base
if (-not $withFrag.EndsWith("`n")) { $withFrag += "`n" }
$withFrag += "`n" + $frag

$cases = @(
    @{ Label = "base policy passes"; Text = $base; Expect = $true },
    @{ Label = "base + code-quality fragment passes"; Text = $withFrag; Expect = $true },
    @{ Label = "tampered file fails"; Text = ($withFrag + "`n[mcp_servers.extra.identity]`ncommand = `"x`"`n"); Expect = $false },
    @{ Label = "fragment without the base fails"; Text = $frag; Expect = $false }
)
$fail = 0
try {
    foreach ($case in $cases) {
        $file = Join-Path $tmp "requirements.toml"
        [IO.File]::WriteAllText($file, ($case.Text -replace "`r`n", "`n"), $enc)
        $script:checks = @()
        Test-CodexRequirements $file
        $got = [bool]$script:checks[0].passed
        if ($got -eq $case.Expect) { Write-Output "  [OK  ] $($case.Label)" }
        else { Write-Output "  [FAIL] $($case.Label) -- passed=$got"; $fail++ }
    }
} finally {
    Remove-Item -LiteralPath $tmp -Recurse -Force
}
# Codex sandbox: a synthetic registry record and synthetic version texts.
. (Join-Path $repo "lib\CodexSandboxProfile.ps1")
function Info([string]$m) { }
function Warn([string]$m) { }
$script:record = ""
function Read-CodexSandboxRecord { return $script:record }
$owned = '{"codex_home":"\\\\?\\C:\\Users\\dev\\.codex","runtime":{"package_family":"x"}}'
$free = '{"codex_home":"\\\\?\\C:\\Users\\dev\\.codex"}'
$sandboxCases = @(
    @{ Label = "Desktop of this profile: desktop"; Record = $owned; TargetHome = "C:\Users\dev"; Dry = $false; Expect = "desktop" },
    @{ Label = "Desktop of another profile: failed"; Record = $owned; TargetHome = "C:\Users\other"; Dry = $false; Expect = "failed" },
    @{ Label = "preview records nothing"; Record = $owned; TargetHome = "C:\Users\dev"; Dry = $true; Expect = "not_run" },
    @{ Label = "record without runtime, no binary: pending"; Record = $free; TargetHome = "C:\Users\agentshield-none"; Dry = $false; Expect = "pending" },
    @{ Label = "invalid record, no binary: pending"; Record = "{x"; TargetHome = "C:\Users\agentshield-none"; Dry = $false; Expect = "pending" },
    @{ Label = "no record, no binary: pending"; Record = ""; TargetHome = "C:\Users\agentshield-none"; Dry = $false; Expect = "pending" }
)
foreach ($case in $sandboxCases) {
    $script:record = $case.Record
    $script:CodexSandboxState = "not_run"
    Initialize-CodexElevatedSandbox -TargetUser "dev" -TargetHome $case.TargetHome -DryRun $case.Dry | Out-Null
    if ($script:CodexSandboxState -eq $case.Expect) { Write-Output "  [OK  ] $($case.Label)" }
    else { Write-Output "  [FAIL] $($case.Label) -- state=$script:CodexSandboxState"; $fail++ }
}
$versionCases = @(
    @{ Text = "codex-cli 0.166.0"; Expect = $true },
    @{ Text = "codex-cli 0.167.0"; Expect = $false },
    @{ Text = "codex-cli 0.180.0"; Expect = $false },
    @{ Text = "unknown"; Expect = $false }
)
foreach ($case in $versionCases) {
    if ((Test-CodexCliOutdated -VersionText $case.Text) -eq $case.Expect) { Write-Output "  [OK  ] outdated=$($case.Expect): $($case.Text)" }
    else { Write-Output "  [FAIL] outdated should be $($case.Expect): $($case.Text)"; $fail++ }
}
# Claude managed settings against the deployment profile marker.
$tmp = Join-Path $tmpBase ("detector-profile-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tmp | Out-Null
$marker = Join-Path $tmp "agentshield-profile.json"
$settingsFile = Join-Path $tmp "managed-settings.json"
function New-Settings([bool]$Lock, [bool]$Nested = $false) {
    $lockText = "false"
    if ($Lock) { $lockText = "true" }
    if ($Nested) {
        return '{"permissions":{"disableBypassPermissionsMode":"disable","allowManagedPermissionRulesOnly":' + $lockText + '},"allowManagedHooksOnly":true}'
    }
    return '{"permissions":{"disableBypassPermissionsMode":"disable"},"allowManagedPermissionRulesOnly":' + $lockText + ',"allowManagedHooksOnly":true}'
}
$profileCases = @(
    @{ Label = "no marker, lock on: balanced passes"; Marker = $null; Lock = $true; Expect = $true },
    @{ Label = "no marker, lock off fails"; Marker = $null; Lock = $false; Expect = $false },
    @{ Label = "strict marker, lock on passes"; Marker = "strict"; Lock = $true; Expect = $true },
    @{ Label = "developer marker, lock off passes"; Marker = "developer"; Lock = $false; Expect = $true },
    @{ Label = "developer marker, lock on fails"; Marker = "developer"; Lock = $true; Expect = $false },
    @{ Label = "unknown marker fails"; Marker = "Developer"; Lock = $false; Expect = $false },
    @{ Label = "lock nested under permissions fails"; Marker = "balanced"; Lock = $true; Nested = $true; Expect = $false }
)
try {
    foreach ($case in $profileCases) {
        Remove-Item -LiteralPath $marker -ErrorAction SilentlyContinue
        if ($null -ne $case.Marker) { [IO.File]::WriteAllText($marker, '{"profile":"' + $case.Marker + '"}', $enc) }
        [IO.File]::WriteAllText($settingsFile, (New-Settings $case.Lock ([bool]$case.Nested)), $enc)
        $script:checks = @()
        [void](Test-ClaudeManagedSettings -MarkerPath $marker -SettingsPath $settingsFile)
        $got = (@($script:checks | Where-Object { -not $_.passed }).Count -eq 0)
        if ($got -eq $case.Expect) { Write-Output "  [OK  ] $($case.Label)" }
        else { Write-Output "  [FAIL] $($case.Label) -- passed=$got"; $fail++ }
    }
} finally {
    Remove-Item -LiteralPath $tmp -Recurse -Force
}
$total = $cases.Count + $sandboxCases.Count + $versionCases.Count + $profileCases.Count
Write-Output "DETECTOR-CODEX-REQUIREMENTS: DONE ok=$($total - $fail) fail=$fail"
if ($fail -gt 0) { exit 1 }
