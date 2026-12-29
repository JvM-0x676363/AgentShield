# Downloads one AgentShield release, checks its SHA-256 and runs its installer.
# Usage: irm <release>/get.ps1 | iex
#        & ([scriptblock]::Create((irm <release>/get.ps1))) -DryRun
#
# build-package.ps1 replaces both markers. The copy in the repository does not
# run: use the one attached to a release. This script never calls "exit",
# because under iex that closes the user's window.

function Install-AgentShieldRelease {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"
    $version = '<AGENTSHIELD_VERSION>'
    $expectedSha256 = '<AGENTSHIELD_PACKAGE_SHA256>'
    if ($version -notmatch '^\d+\.\d+\.\d+$' -or $expectedSha256 -notmatch '^[a-f0-9]{64}$') {
        throw "This copy has no release data. Use the get.ps1 file of a release."
    }
    if ($env:OS -ne "Windows_NT") { throw "On Linux and macOS, use get.sh." }
    $url = "https://github.com/JvM-0x676363/AgentShield/releases/download/v$version/agent-shield.zip"

    # -Only claude,codex arrives as an array; install.ps1 -File expects one string.
    $forward = @($args | ForEach-Object { if ($_ -is [array]) { $_ -join "," } else { "$_" } })

    $work = Join-Path ([IO.Path]::GetTempPath()) ("agentshield-" + [guid]::NewGuid().ToString("N"))
    [void][IO.Directory]::CreateDirectory($work)
    try {
        $isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()
            ).IsInRole([Security.Principal.WindowsBuiltInRole]"Administrator")
        if ($isAdmin) {
            # The temp folder is writable without elevation. Without this, another
            # process of the user could change the files after the hash check.
            & "$env:SystemRoot\System32\icacls.exe" $work /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not restrict access to $work" }
        }

        Write-Host "[INFO] Downloading AgentShield $version"
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $zip = Join-Path $work "agent-shield.zip"
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing

        $sha = [Security.Cryptography.SHA256]::Create()
        try {
            $actual = -join ($sha.ComputeHash([IO.File]::ReadAllBytes($zip)) | ForEach-Object { $_.ToString("x2") })
        } finally { $sha.Dispose() }
        if ($actual -cne $expectedSha256) {
            throw "The SHA-256 does not match. Nothing was installed. Expected $expectedSha256, got $actual."
        }
        Write-Host "[INFO] SHA-256 verified"

        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $package = Join-Path $work "package"
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $package)
        & "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File (Join-Path $package "install.ps1") @forward
        if ($LASTEXITCODE -ne 0) { throw "The installer ended with exit code $LASTEXITCODE. Read its messages above." }
    } finally {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Install-AgentShieldRelease @args
