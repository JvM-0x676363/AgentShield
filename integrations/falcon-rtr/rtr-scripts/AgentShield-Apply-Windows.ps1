# The package builder pins the deployment ZIP digest in this assignment.
# When using a source template, set it to the verified SHA-256 before upload.
$ExpectedPackageSha256 = '<AGENTSHIELD_PACKAGE_SHA256>'
$ErrorActionPreference = 'Stop'

$baseDir = 'C:\Windows\Temp'
$zip = Join-Path $baseDir 'agent-shield.zip'
# Every user can create files in $baseDir. The work folder has a random name and
# its own permissions, so no other user can prepare it, or change a file between
# the hash check and its execution.
$workDir = Join-Path $baseDir ('agentshield-' + [guid]::NewGuid().ToString('N'))
$workZip = Join-Path $workDir 'agent-shield.zip'
$packageDir = Join-Path $workDir 'package'
$powerShell = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
$result = [ordered]@{
    outcome = 'error'; platform = 'windows'; package_sha256 = ''; extract_ok = $false
    precheck_compliant = $false; precheck_exit_code = -1; deploy_ran = $false
    deploy_status = ''; deploy_exit_code = -1; validate_compliant = $false
    validate_exit_code = -1; deploy_log_path = (Join-Path $baseDir 'agent-shield-deploy.log')
    error = ''; cleanup_ok = $false; cleanup_error = ''
}

function Invoke-PackageScript {
    param([string]$Path, [string[]]$Arguments)
    # The package hash is verified before this narrowly scoped execution-policy exception.
    $output = & $powerShell -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $Path @Arguments 2>&1
    $exitCode = $LASTEXITCODE
    $json = @($output | ForEach-Object { "$_" } | Where-Object { $_.TrimStart().StartsWith('{') }) | Select-Object -Last 1
    return @{ json = [string]$json; exit_code = [int]$exitCode }
}

function New-PrivateDirectory {
    param([string]$Path)
    if (Test-Path -LiteralPath $Path) { throw 'The work directory already exists.' }
    # Owner Administrators; only SYSTEM and Administrators have access; no inheritance.
    $security = New-Object System.Security.AccessControl.DirectorySecurity
    $security.SetSecurityDescriptorSddlForm('O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)')
    [void][System.IO.Directory]::CreateDirectory($Path, $security)
}

function Get-Sha256 {
    param([string]$Path)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $stream = [System.IO.File]::OpenRead($Path)
    try { return ([BitConverter]::ToString($sha.ComputeHash($stream)) -replace '-', '').ToLowerInvariant() }
    finally { $stream.Dispose(); $sha.Dispose() }
}

function Get-JsonBoolean {
    param([string]$Json, [string]$Property)
    try { return [bool](($Json | ConvertFrom-Json).$Property) } catch { return $false }
}

function Test-ComplianceResult {
    param([string]$Json)
    try {
        $parsed = $Json | ConvertFrom-Json -ErrorAction Stop
        return $null -ne $parsed.PSObject.Properties['compliant']
    } catch { return $false }
}

try {
    if ($ExpectedPackageSha256 -notmatch '^[a-fA-F0-9]{64}$') { throw 'Expected package SHA-256 is not configured.' }
    if (-not (Test-Path -LiteralPath $zip)) { throw 'AgentShield package was not found in the approved staging directory.' }
    New-PrivateDirectory -Path $workDir
    # Hash and extract the private copy, never the file in the shared directory.
    [System.IO.File]::Copy($zip, $workZip)
    $actualHash = Get-Sha256 -Path $workZip
    if ($actualHash -ne $ExpectedPackageSha256.ToLowerInvariant()) { throw 'AgentShield package SHA-256 did not match the configured value.' }
    $result.package_sha256 = $actualHash

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($workZip, $packageDir)
    $result.extract_ok = $true

    $detector = Join-Path $packageDir 'Test-AgentShieldManaged.ps1'
    $deploy = Join-Path $packageDir 'deploy.ps1'
    $precheck = Invoke-PackageScript -Path $detector -Arguments @('-OutputMode', 'Quiet')
    $result.precheck_exit_code = $precheck.exit_code
    if (-not (Test-ComplianceResult -Json $precheck.json)) {
        $result.outcome = 'precheck_failed'
    } else {
        $result.precheck_compliant = Get-JsonBoolean -Json $precheck.json -Property 'compliant'
        if ($result.precheck_compliant) {
            $result.outcome = 'already_compliant'
        } else {
            $deployment = Invoke-PackageScript -Path $deploy -Arguments @('-Force', '-SkipTools', '-SkipVSCode', '-OutputMode', 'Quiet')
            $result.deploy_ran = $true
            $result.deploy_exit_code = $deployment.exit_code
            try { $result.deploy_status = [string](($deployment.json | ConvertFrom-Json).status) } catch { $result.deploy_status = 'unparsed' }
            if ($deployment.exit_code -ne 0 -or $result.deploy_status -ne 'success') {
                $result.outcome = 'deploy_failed'
            } else {
                $validation = Invoke-PackageScript -Path $detector -Arguments @('-OutputMode', 'Quiet')
                $result.validate_exit_code = $validation.exit_code
                if (-not (Test-ComplianceResult -Json $validation.json)) {
                    $result.outcome = 'validation_failed'
                } else {
                    $result.validate_compliant = Get-JsonBoolean -Json $validation.json -Property 'compliant'
                    $result.outcome = if ($result.validate_compliant) { 'compliant_after_deploy' } else { 'not_compliant_after_deploy' }
                }
            }
        }
    }
} catch {
    $result.error = $_.Exception.Message
} finally {
    try {
        if (Test-Path -LiteralPath $workDir) { Remove-Item -LiteralPath $workDir -Recurse -Force }
        if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
        $result.cleanup_ok = $true
    } catch {
        $result.cleanup_error = $_.Exception.Message
    }
}

$result | ConvertTo-Json -Compress
