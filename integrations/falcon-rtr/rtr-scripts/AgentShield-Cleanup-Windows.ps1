$ErrorActionPreference = 'Stop'

$baseDir = 'C:\Windows\Temp'
$zip = Join-Path $baseDir 'agent-shield.zip'
$result = [ordered]@{ cleanup_ok = $false; removed_zip = $false; removed_dir = $false; base_dir = $baseDir; cleanup_error = '' }

try {
    if ($baseDir -ne 'C:\Windows\Temp') { throw 'Unexpected staging directory.' }
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force; $result.removed_zip = $true }
    # The first name is from versions before 1.3.15. Every user can create folders in
    # $baseDir, so remove only a real folder that SYSTEM or Administrators own.
    $folders = @([System.IO.Directory]::GetDirectories($baseDir) | Where-Object {
        [System.IO.Path]::GetFileName($_) -match '^(agent-shield|agentshield-[0-9a-f]{32})$' })
    foreach ($folder in $folders) {
        if ([System.IO.File]::GetAttributes($folder) -band [System.IO.FileAttributes]::ReparsePoint) { continue }
        $owner = [System.IO.Directory]::GetAccessControl($folder).GetOwner([System.Security.Principal.SecurityIdentifier]).Value
        if (@('S-1-5-18', 'S-1-5-32-544') -notcontains $owner) { continue }
        Remove-Item -LiteralPath $folder -Recurse -Force
        $result.removed_dir = $true
    }
    $result.cleanup_ok = $true
} catch {
    $result.cleanup_error = $_.Exception.Message
}

$result | ConvertTo-Json -Compress
