# Shared, pinned scanner installation for install.ps1 and deploy.ps1.
# The caller supplies Info/Warn functions and invokes Install-SecurityToolsWindows.

function Get-ToolCatalog {
    param([string]$Root)
    $path = Join-Path $Root "policy\tools.json"
    if (-not (Test-Path $path)) { throw "Tool catalog not found: $path" }
    return ([System.IO.File]::ReadAllText($path) | ConvertFrom-Json)
}

# True when this account can find bash.exe from Git for Windows.
function Test-GitBashAvailable {
    $candidates = @($env:CLAUDE_CODE_GIT_BASH_PATH)
    $git = Get-Command git.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($git) {
        # git.exe is in cmd\, bin\, or <arch>\bin\ of the Git folder.
        $parent = Split-Path -Parent (Split-Path -Parent $git.Path)
        $candidates += Join-Path $parent "bin\bash.exe"
        $grandparent = Split-Path -Parent $parent
        if ($grandparent) { $candidates += Join-Path $grandparent "bin\bash.exe" }
    }
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if ($base) { $candidates += Join-Path $base "Git\bin\bash.exe" }
    }
    if ($env:LOCALAPPDATA) { $candidates += Join-Path $env:LOCALAPPDATA "Programs\Git\bin\bash.exe" }
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) { return $true }
    }
    return $false
}

# The Claude Code rules deny the PowerShell tool, so Git Bash is its only shell.
function Write-GitBashNotice {
    if (Test-GitBashAvailable) { return }
    Warn "Git Bash not found for this account. The rules turn off the PowerShell tool of Claude Code,"
    Warn "  so Claude Code cannot run commands until Git for Windows is installed."
}

# Claude Desktop turns off its WSL sessions when managed-settings.json exists,
# unless an administrator set disableWslSessions to 0. Quiet without a distribution.
function Write-WslSessionNotice {
    $managed = Join-Path $env:ProgramFiles "ClaudeCode\managed-settings.json"
    if (-not (Test-Path -LiteralPath $managed -PathType Leaf)) { return }
    $lxss = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss"
    if (@(Get-ChildItem -Path $lxss -ErrorAction SilentlyContinue).Count -eq 0) { return }
    $policy = Get-ItemProperty -Path "HKLM:\SOFTWARE\Policies\Claude" -Name disableWslSessions -ErrorAction SilentlyContinue
    if ($policy -and $policy.disableWslSessions -eq 0) { return }
    Warn "Claude Desktop turns off its WSL sessions while the administrator rules are installed."
    Warn "  Claude Code in a WSL terminal still works. To turn the sessions on, see docs/PLATFORMS.md in the repository."
}

# Returns the first x.y.z in the scanner's version output, or "".
function Get-InstalledToolVersion {
    param([string]$Binary)
    $versionArg = "version"
    if ($Binary -eq "trivy") { $versionArg = "--version" }
    $out = ""
    try { $out = (& $Binary $versionArg 2>$null | Out-String) } catch { return "" }
    $m = [regex]::Match($out, '\d+\.\d+\.\d+')
    if ($m.Success) { return $m.Value }
    return ""
}

# Writes the binary name to the pipeline when a scanner already on PATH has a
# version other than the pin; writes nothing otherwise.
function Install-PinnedBinaryToolWindows {
    param(
        [object]$Catalog,
        [string]$ToolName,
        [string]$Destination,
        [switch]$DryRun
    )
    $tool = $Catalog.tools.$ToolName
    if (-not $tool) { throw "Tool missing from catalog: $ToolName" }
    if (Get-Command $tool.binary -ErrorAction SilentlyContinue) {
        # A scanner already on PATH is left in place, but a version other than
        # the pin is reported: the pin only governs hosts without the scanner.
        $installed = Get-InstalledToolVersion -Binary $tool.binary
        if ($installed -eq $tool.version) {
            Info "  OK $($tool.binary) already installed ($installed)"
        } else {
            $shown = $installed
            if (-not $shown) { $shown = "unknown" }
            Warn "  $($tool.binary) $shown differs from the pin $($tool.version) in policy/tools.json; left unchanged"
            Write-Output $tool.binary
        }
        return
    }
    $asset = $tool.assets.'windows-x64'
    if (-not $asset) { throw "Windows x64 asset missing for $ToolName" }
    Info "  Installing $ToolName pinned at $($tool.version)..."
    if ($DryRun) {
        Info "  [dry-run] Would download $($asset.file), verify SHA-256 and install to $Destination"
        return
    }
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    $tmp = Join-Path $env:TEMP ("{0}-{1}.zip" -f $ToolName, [guid]::NewGuid().ToString("N"))
    $url = if ($ToolName -eq "gitleaks") {
        "https://github.com/gitleaks/gitleaks/releases/download/v$($tool.version)/$($asset.file)"
    } elseif ($ToolName -eq "trivy") {
        "https://github.com/aquasecurity/trivy/releases/download/v$($tool.version)/$($asset.file)"
    } else { throw "Repository not approved for $ToolName" }
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $url -OutFile $tmp -UseBasicParsing
        $actual = ([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($tmp)) |
            ForEach-Object { $_.ToString("x2") }) -join ""
        if ($actual -ne $asset.sha256) {
            throw "Invalid SHA-256 for $ToolName; file discarded"
        }
        Expand-Archive -Path $tmp -DestinationPath $Destination -Force
        Info "  OK $ToolName installed to $Destination (SHA-256 verified)"
    } catch {
        Warn "  Failed to install ${ToolName}: $($_.Exception.Message)"
    } finally {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
}

# Returns the names of scanners left on PATH at a version other than the pin.
function Install-SecurityToolsWindows {
    param(
        [string]$Root,
        [bool]$DryRun,
        [bool]$IsAdmin
    )
    if (-not $IsAdmin) {
        Warn "  Machine-wide tool installation requires Administrator -- skipping this step."
        Warn "  Install the pinned versions from policy/tools.json manually."
        return
    }
    $catalog = Get-ToolCatalog -Root $Root
    $toolsDir = Join-Path $env:ProgramData "SecurityTools"
    if (-not $DryRun) { New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null }
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    if (($machinePath -split ';') -notcontains $toolsDir) {
        if (-not $DryRun) {
            [Environment]::SetEnvironmentVariable("Path", "$machinePath;$toolsDir", "Machine")
            $env:Path = "$env:Path;$toolsDir"
        }
        Info "  Machine PATH updated with $toolsDir"
    }
    Install-PinnedBinaryToolWindows -Catalog $catalog -ToolName "gitleaks" -Destination $toolsDir -DryRun:$DryRun
    Install-PinnedBinaryToolWindows -Catalog $catalog -ToolName "trivy" -Destination $toolsDir -DryRun:$DryRun

    Warn "  trivy-mcp is not installed automatically: requires a versioned and verified package"
}
