# Checks the Windows detector's Codex requirements comparison against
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
$wanted = @("Get-Sha256", "Add-Check", "Test-CodexRequirements")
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
Write-Output "DETECTOR-CODEX-REQUIREMENTS: DONE ok=$($cases.Count - $fail) fail=$fail"
if ($fail -gt 0) { exit 1 }
