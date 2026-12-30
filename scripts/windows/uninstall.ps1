# Removes what the AgentShield installer wrote. Shows a plan; -Apply removes.
# Usage: .\uninstall.ps1 [-Apply] [-ShowRules]
#        .\uninstall.ps1 -Managed [-Apply]     (as administrator)
[CmdletBinding()]
param([switch]$Apply, [switch]$Managed, [switch]$ShowRules)

$ErrorActionPreference = 'Stop'
$env:PYTHONDONTWRITEBYTECODE = '1'
# Distribution ZIP: package root. Source checkout: scripts\windows\.
$root = $PSScriptRoot
if (-not (Test-Path -LiteralPath (Join-Path $root 'targets'))) { $root = Split-Path -Parent (Split-Path -Parent $root) }

$options = @((Join-Path $root 'lib\uninstall.py'))
if ($Apply) { $options += '--apply' }
if ($Managed) { $options += '--managed' }
if ($ShowRules) { $options += '--show-rules' }

# The Microsoft Store alias of python exists but does not run, so try each one.
foreach ($candidate in @(@('py', '-3'), @('python'), @('python3'))) {
    if (-not (Get-Command $candidate[0] -CommandType Application -ErrorAction SilentlyContinue)) { continue }
    $prefix = @($candidate | Select-Object -Skip 1)
    $works = $false
    try {
        $ErrorActionPreference = 'Continue'
        & $candidate[0] @prefix -c 'import sys; sys.exit(sys.version_info[0] != 3)' 2>$null | Out-Null
        $works = $LASTEXITCODE -eq 0
    } catch { $works = $false } finally { $ErrorActionPreference = 'Stop' }
    if ($works) {
        & $candidate[0] @prefix @options
        exit $LASTEXITCODE
    }
}
Write-Host '[ERROR] Python 3 is required. Nothing was changed.' -ForegroundColor Red
exit 2
