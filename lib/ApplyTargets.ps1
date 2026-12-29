<#
.SYNOPSIS
    Manifest-driven target application engine (targets/*.json). Counterpart of lib/apply_targets.py.

.DESCRIPTION
    Implements the SAME contract as the Python engine, reading the same manifests.
    Two engines exist intentionally: Windows does not depend on Python (workstations may not
    have Python guaranteed), and Unix does not depend on PowerShell.

    Pure PowerShell 5.1: no '?.', no ternary operator, no '??'.

.PARAMETER TargetHome
    Target user HOME directory. Not named -Home ($Home is an automatic variable).

.NOTES
    Exit codes: 0 ok | 1 failure or missing privileges | 2 usage error
    | 3 valid selection with no matching targets (phase skipped)

.EXAMPLE
    .\lib\ApplyTargets.ps1 -Root . -Scope machine
    .\lib\ApplyTargets.ps1 -Root . -Scope user -TargetHome C:\Users\alice -DryRun
#>
[CmdletBinding()]
param(
    [string]   $Root = ".",
    [ValidateSet("user", "machine", "all")]
    [string]   $Scope = "all",
    [string]   $TargetHome,
    [ValidateSet("windows", "linux", "darwin")]
    [string]   $OsKey,
    # Selectors: all | tool (claude, codex, antigravity, vscode)
    # | group (managed) | target id. Default all.
    [string[]] $Only = @("all"),
    [switch]   $ListTargets,
    [switch]   $DryRun,
    [string]   $ReceiptDir,
    # Deployment profile: strict | balanced | developer. Validated below so an
    # invalid value exits 2 like an invalid selector. Not named -Profile
    # ($PROFILE is an automatic variable).
    [string]   $PolicyProfile = "balanced"
)

$ErrorActionPreference = "Stop"

# --- output ------------------------------------------------------------------
function Info($m)   { Write-Host "[INFO] $m"  -ForegroundColor Green }
function Warn($m)   { Write-Host "[WARN] $m"  -ForegroundColor Yellow }
function Err($m)    { Write-Host "[ERROR] $m" -ForegroundColor Red }
function Detail($m) { Write-Host "       $m"  -ForegroundColor DarkGray }

# --- helpers -----------------------------------------------------------------

function Get-CurrentOs {
    if ($null -eq $PSVersionTable.Platform -or $PSVersionTable.Platform -eq "Win32NT") {
        return "windows"
    }
    if ($IsMacOS) { return "darwin" }
    return "linux"
}
if ($ReceiptDir) {
    if ((Get-CurrentOs) -ne 'windows') { throw 'windows_receipt_mode_only' }
    . (Join-Path $PSScriptRoot 'RollbackReceipt.ps1')
}

function Test-IsAdmin {
    if ((Get-CurrentOs) -ne "windows") {
        return ((id -u) -eq 0)
    }
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p  = New-Object Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Write-Utf8NoBom {
    param([string]$Path, [string]$Content)
    $normalized = $Content -replace "`r`n", "`n"
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    $enc = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $normalized, $enc)
}

function Get-Sha256Hex {
    param([Parameter(Mandatory)][string]$Path)
    $stream = [IO.File]::OpenRead($Path)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose(); $stream.Dispose() }
}

# Files written in this run. Two strategies can change one file: a backup before
# the second one would replace the user's .bak with our own output.
$script:WrittenFiles = @{}

function Write-OrPreview {
    param([string]$Path, [string]$Content, [bool]$Dry, [string]$Verbo = "would write",
        [bool]$ReversibleExisting = $false, [string]$KnownPriorPath,
        [string]$KnownPriorId, [string]$KnownPriorSha256,
        [byte[]]$ExpectedPriorBytes)
    if ($Dry) {
        Detail "[dry-run] $Verbo $Path ($($Content.Length) bytes)"
        return
    }
    $script:WrittenFiles[[IO.Path]::GetFullPath($Path)] = $true
    if (-not $ReceiptDir) {
        Write-Utf8NoBom -Path $Path -Content $Content
        return
    }
    Assert-AgentShieldPrivateReceiptPath -LiteralPath $ReceiptDir -Directory
    $parent = Split-Path -Parent $Path
    if ($parent -and -not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    Assert-AgentShieldDestinationParents -Destination $Path
    $existing = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($null -ne $existing) {
        if ($existing.PSIsContainer -or ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw 'unsafe_destination_type'
        }
        $knownPrior = $false
        if ($KnownPriorPath) {
            $prior = Get-Item -LiteralPath $KnownPriorPath -Force -ErrorAction Stop
            if ($prior.PSIsContainer -or ($prior.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 -or
                $prior.Length -gt 1048576 -or $KnownPriorSha256 -cnotmatch '^[0-9a-f]{64}$' -or
                (Get-Sha256Hex -Path $KnownPriorPath) -cne $KnownPriorSha256) {
                throw 'known_prior_payload_invalid'
            }
            if ($existing.Length -le 1048576) {
                $knownPrior = (Get-Sha256Hex -Path $Path) -ceq $KnownPriorSha256
            }
        }
        $priorCreation = $existing.CreationTimeUtc.Ticks
        $priorWrite = $existing.LastWriteTimeUtc.Ticks
        $reason = $(if ($ReversibleExisting -or $knownPrior) { 'receipt_incomplete' } else { 'existing_target_has_no_inverse' })
        $guard = Write-AgentShieldManualReviewReceipt -Destination $Path -ReceiptDir $ReceiptDir -Reason $reason
        if ($knownPrior -or $null -ne $ExpectedPriorBytes) {
            $normalized = $Content -replace "`r`n", "`n"
            $bytes = ([System.Text.UTF8Encoding]::new($false)).GetBytes($normalized)
            if ($bytes.Length -gt 1048576) { throw 'reversible_payload_too_large' }
            $stream = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
            try {
                $locked = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
                if ($locked.CreationTimeUtc.Ticks -ne $priorCreation -or
                    $locked.LastWriteTimeUtc.Ticks -ne $priorWrite -or $stream.Length -gt 1048576) {
                    throw 'reversible_destination_changed'
                }
                $currentBytes = [byte[]]::new([int]$stream.Length)
                $offset = 0
                while ($offset -lt $currentBytes.Length) {
                    $count = $stream.Read($currentBytes, $offset, $currentBytes.Length - $offset)
                    if ($count -le 0) { throw 'reversible_destination_changed' }
                    $offset += $count
                }
                if ($null -ne $ExpectedPriorBytes) {
                    if ($currentBytes.Length -ne $ExpectedPriorBytes.Length) { throw 'reversible_destination_changed' }
                    for ($index = 0; $index -lt $currentBytes.Length; $index++) {
                        if ($currentBytes[$index] -ne $ExpectedPriorBytes[$index]) { throw 'reversible_destination_changed' }
                    }
                } else {
                    $sha = [Security.Cryptography.SHA256]::Create()
                    try { $currentHash = [BitConverter]::ToString($sha.ComputeHash($currentBytes)).Replace('-', '').ToLowerInvariant() }
                    finally { $sha.Dispose() }
                    if ($currentHash -cne $KnownPriorSha256) { throw 'known_prior_destination_changed' }
                }
                $stream.Position = 0
                $stream.SetLength(0)
                $stream.Write($bytes, 0, $bytes.Length)
                $stream.Flush($true)
            } finally { $stream.Dispose() }
        } else {
            Write-Utf8NoBom -Path $Path -Content $Content
        }
        if ($ReversibleExisting) { return $guard }
        if ($knownPrior) {
            Write-AgentShieldKnownPriorReceipt -Destination $Path -ReceiptDir $ReceiptDir `
                -PriorId $KnownPriorId -PriorSha256 $KnownPriorSha256 `
                -PriorCreationTicks $priorCreation -PriorWriteTicks $priorWrite `
                -InstalledBytes $bytes | Out-Null
            Assert-AgentShieldPrivateReceiptPath -LiteralPath $guard
            Remove-Item -LiteralPath $guard -Force
        }
        return
    }
    $normalized = $Content -replace "`r`n", "`n"
    $bytes = ([System.Text.UTF8Encoding]::new($false)).GetBytes($normalized)
    $guard = Write-AgentShieldManualReviewReceipt -Destination $Path -ReceiptDir $ReceiptDir `
        -Reason 'receipt_incomplete'
    $stream = [IO.File]::Open($Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try { $stream.Write($bytes, 0, $bytes.Length); $stream.Flush($true) }
    finally { $stream.Dispose() }
    Write-AgentShieldCreatedReceipt -Destination $Path -InstalledBytes $bytes -ReceiptDir $ReceiptDir | Out-Null
    Assert-AgentShieldPrivateReceiptPath -LiteralPath $guard
    Remove-Item -LiteralPath $guard -Force
}

function Read-TextFile {
    param([string]$Path)
    return [System.IO.File]::ReadAllText($Path)
}

# --- deterministic JSON serialization (replaces ConvertTo-Json) --------------

function ConvertTo-JsonString {
    <#
      String escaping matching json.dumps(ensure_ascii=False): only mandatory
      escapes (quotes, backslash, named control characters) and \uXXXX for
      characters below 0x20. Non-ASCII is preserved literally.
    #>
    param([string]$Text)
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append('"')
    foreach ($ch in $Text.ToCharArray()) {
        $code = [int]$ch
        if ($ch -eq '"') { [void]$sb.Append('\"') }
        elseif ($ch -eq '\') { [void]$sb.Append('\\') }
        elseif ($ch -eq "`n") { [void]$sb.Append('\n') }
        elseif ($ch -eq "`r") { [void]$sb.Append('\r') }
        elseif ($ch -eq "`t") { [void]$sb.Append('\t') }
        elseif ($ch -eq "`b") { [void]$sb.Append('\b') }
        elseif ($ch -eq "`f") { [void]$sb.Append('\f') }
        elseif ($code -lt 32) { [void]$sb.Append(('\u{0:x4}' -f $code)) }
        else { [void]$sb.Append($ch) }
    }
    [void]$sb.Append('"')
    return $sb.ToString()
}

function ConvertTo-JsonValue {
    <#
      Deterministic JSON serializer. Formats identically to Python
      json.dumps(obj, indent=2, ensure_ascii=False) + "`n".
    #>
    param($Obj, [int]$Level = 0)

    $pad = ' ' * (2 * $Level)
    $padIn = ' ' * (2 * ($Level + 1))

    if ($null -eq $Obj) { return 'null' }
    if ($Obj -is [bool]) { if ($Obj) { return 'true' } else { return 'false' } }
    if ($Obj -is [string]) { return (ConvertTo-JsonString $Obj) }
    if ($Obj -is [int] -or $Obj -is [long] -or $Obj -is [int64]) {
        return $Obj.ToString([Globalization.CultureInfo]::InvariantCulture)
    }
    if ($Obj -is [double] -or $Obj -is [decimal] -or $Obj -is [single]) {
        return ([double]$Obj).ToString('R', [Globalization.CultureInfo]::InvariantCulture)
    }

    if ($Obj -is [System.Collections.IDictionary]) {
        if ($Obj.Count -eq 0) { return '{}' }
        $parts = @()
        foreach ($k in $Obj.Keys) {
            $parts += ($padIn + (ConvertTo-JsonString ([string]$k)) + ': ' +
                       (ConvertTo-JsonValue $Obj[$k] ($Level + 1)))
        }
        return "{`n" + ($parts -join ",`n") + "`n" + $pad + '}'
    }

    if ($Obj -is [System.Collections.IEnumerable]) {
        $items = @($Obj)
        if ($items.Count -eq 0) { return '[]' }
        $parts = @()
        foreach ($it in $items) {
            $parts += ($padIn + (ConvertTo-JsonValue $it ($Level + 1)))
        }
        return "[`n" + ($parts -join ",`n") + "`n" + $pad + ']'
    }

    return (ConvertTo-JsonString ([string]$Obj))
}

function ConvertTo-JsonText {
    param($Obj)
    return (ConvertTo-JsonValue $Obj 0) + "`n"
}

function ConvertTo-OrderedHashtable {
    param($Obj)
    if ($null -eq $Obj) { return $null }

    if ($Obj -is [System.Management.Automation.PSCustomObject]) {
        $dict = New-Object System.Collections.Specialized.OrderedDictionary
        foreach ($prop in $Obj.PSObject.Properties) {
            $dict[$prop.Name] = ConvertTo-OrderedHashtable $prop.Value
        }
        return $dict
    }

    if ($Obj -is [System.Collections.IDictionary]) {
        $dict = New-Object System.Collections.Specialized.OrderedDictionary
        foreach ($k in $Obj.Keys) {
            $dict[$k] = ConvertTo-OrderedHashtable $Obj[$k]
        }
        return $dict
    }

    if ($Obj -is [System.Collections.IEnumerable] -and -not ($Obj -is [string])) {
        $list = New-Object System.Collections.ArrayList
        foreach ($elem in $Obj) {
            [void]$list.Add((ConvertTo-OrderedHashtable $elem))
        }
        return ,$list
    }

    return $Obj
}

# --- path and payload resolution ----------------------------------------------

function Get-PatchNode {
    param($Payload, [string]$Dotted)
    $parts = $Dotted.Split(".")
    $node = $Payload
    for ($i = 0; $i -lt ($parts.Count - 1); $i++) {
        if ($null -eq $node -or -not ($node.PSObject.Properties.Name -contains $parts[$i])) {
            throw "profile_patch: '$Dotted' not found in payload"
        }
        $node = $node.($parts[$i])
    }
    $last = $parts[$parts.Count - 1]
    if ($null -eq $node -or -not ($node.PSObject.Properties.Name -contains $last)) {
        throw "profile_patch: '$Dotted' not found in payload"
    }
    return @{ Node = $node; Key = $last }
}

# Deep copy of a manifest object as ConvertFrom-Json returns it: PSCustomObject,
# arrays, and scalars. Serializing through ConvertTo-Json would also work but
# its PowerShell 5.1 output differs from Python's, which the validator forbids.
function Copy-JsonValue {
    param($Value)
    if ($Value -is [System.Management.Automation.PSCustomObject]) {
        $copy = New-Object PSObject
        foreach ($prop in $Value.PSObject.Properties) {
            $copy | Add-Member -NotePropertyName $prop.Name -NotePropertyValue (Copy-JsonValue $prop.Value)
        }
        return $copy
    }
    if ($Value -is [System.Array]) {
        $items = @()
        foreach ($item in $Value) { $items += ,(Copy-JsonValue $item) }
        return ,([object[]]$items)
    }
    return $Value
}

# Counterpart of apply_profile_patch in lib/apply_targets.py: remove and add
# act on lists, set on scalars, and the patch fails closed. Works on a deep
# copy so the loaded manifest stays as written.
function Get-ProfilePatchedSpec {
    param($Spec, [string]$ProfileName)
    if (-not ($Spec.PSObject.Properties.Name -contains "profile_patch")) { return $Spec }
    if (-not ($Spec.profile_patch.PSObject.Properties.Name -contains $ProfileName)) { return $Spec }
    $patch = $Spec.profile_patch.$ProfileName
    $copy = Copy-JsonValue $Spec
    if ($null -eq $copy.payload -or -not ($copy.payload -is [System.Management.Automation.PSCustomObject])) {
        throw "profile_patch requires a 'payload' object"
    }
    if ($patch.PSObject.Properties.Name -contains "remove") {
        foreach ($prop in $patch.remove.PSObject.Properties) {
            $at = Get-PatchNode -Payload $copy.payload -Dotted $prop.Name
            $current = $at.Node.($at.Key)
            if (-not ($current -is [System.Array])) { throw "profile_patch: '$($prop.Name)' is not a list" }
            $items = @($prop.Value)
            foreach ($item in $items) {
                if (-not ($current -ccontains $item)) { throw "profile_patch remove: '$item' not in '$($prop.Name)'" }
            }
            $kept = @()
            foreach ($x in $current) { if (-not ($items -ccontains $x)) { $kept += $x } }
            $at.Node.($at.Key) = [object[]]$kept
        }
    }
    if ($patch.PSObject.Properties.Name -contains "add") {
        foreach ($prop in $patch.add.PSObject.Properties) {
            $at = Get-PatchNode -Payload $copy.payload -Dotted $prop.Name
            $current = $at.Node.($at.Key)
            if (-not ($current -is [System.Array])) { throw "profile_patch: '$($prop.Name)' is not a list" }
            foreach ($item in @($prop.Value)) {
                if ($current -ccontains $item) { throw "profile_patch add: '$item' already in '$($prop.Name)'" }
            }
            $at.Node.($at.Key) = [object[]](@($current) + @($prop.Value))
        }
    }
    if ($patch.PSObject.Properties.Name -contains "set") {
        foreach ($prop in $patch.set.PSObject.Properties) {
            $at = Get-PatchNode -Payload $copy.payload -Dotted $prop.Name
            $current = $at.Node.($at.Key)
            if ($current -is [System.Array] -or $current -is [System.Management.Automation.PSCustomObject]) {
                throw "profile_patch set: '$($prop.Name)' is not a scalar"
            }
            $at.Node.($at.Key) = $prop.Value
        }
    }
    return $copy
}

# Counterpart of command_line_regex in lib/apply_targets.py: command(x) becomes
# command(regex:x( .*)?) with x escaped as a literal. Antigravity matches
# command rules against the whole line in Windows shells.
# With -AnyPosition (deny and ask lists), the rule also matches x after a
# statement separator, a call operator, "(" or "{", and a single-word x also
# matches with ".exe"; see ANY_POSITION_HEAD in lib/apply_targets.py.
function Convert-CommandLineRegex {
    param([string]$Rule, [switch]$AnyPosition)
    if (-not ($Rule.StartsWith("command(", [System.StringComparison]::Ordinal) -and $Rule.EndsWith(")", [System.StringComparison]::Ordinal))) { return $Rule }
    $inner = $Rule.Substring(8, $Rule.Length - 9)
    if ($inner -ceq "*" -or $inner.StartsWith("regex:", [System.StringComparison]::Ordinal)) { return $Rule }
    $specials = '\.^$|?*+()[]{}'
    $sb = New-Object System.Text.StringBuilder
    foreach ($c in $inner.ToCharArray()) {
        if ($specials.IndexOf($c) -ge 0) { [void]$sb.Append('\') }
        [void]$sb.Append($c)
    }
    if (-not $AnyPosition) { return "command(regex:" + $sb.ToString() + "( .*)?)" }
    # The program name matches in any case and with .exe; arguments keep case.
    $program = $sb.ToString()
    $arguments = ""
    $space = $program.IndexOf(" ")
    if ($space -ge 0) {
        $arguments = $program.Substring($space)
        $program = $program.Substring(0, $space)
    }
    return "command(regex:" + '(.*[;&|({])?\s*(?i:' + $program + '(\.exe)?)' + $arguments + '([\s;&|)}].*)?' + ")"
}

# Counterpart of apply_command_regex_by_os: runs after the profile patch, on a
# deep copy, and fails closed on a missing path, a non-list, or a repeat.
function Get-CommandRegexSpec {
    param($Spec, [string]$Os)
    if (-not ($Spec.PSObject.Properties.Name -contains "command_regex_by_os")) { return $Spec }
    if (-not ($Spec.command_regex_by_os.PSObject.Properties.Name -contains $Os)) { return $Spec }
    $paths = @($Spec.command_regex_by_os.$Os)
    if ($paths.Count -eq 0) { return $Spec }
    $anywhere = @()
    if ($Spec.PSObject.Properties.Name -contains "command_regex_any_position") {
        $raw = $Spec.command_regex_any_position
        $message = "command_regex_any_position must list distinct paths of command_regex_by_os"
        if (-not ($raw -is [System.Array])) { throw $message }
        foreach ($p in $raw) {
            if (-not ($p -is [string]) -or ($anywhere -ccontains $p) -or -not ($paths -ccontains $p)) { throw $message }
            $anywhere += $p
        }
    }
    $copy = Copy-JsonValue $Spec
    if ($null -eq $copy.payload -or -not ($copy.payload -is [System.Management.Automation.PSCustomObject])) {
        throw "command_regex_by_os requires a 'payload' object"
    }
    foreach ($dotted in $paths) {
        $at = Get-PatchNode -Payload $copy.payload -Dotted $dotted
        $current = $at.Node.($at.Key)
        if (-not ($current -is [System.Array])) { throw "command_regex_by_os: '$dotted' is not a list" }
        $out = @()
        foreach ($item in $current) {
            $rule = $item
            if ($item -is [string]) { $rule = Convert-CommandLineRegex -Rule $item -AnyPosition:($anywhere -ccontains $dotted) }
            if ($out -ccontains $rule) { throw "command_regex_by_os: '$rule' repeated in '$dotted'" }
            $out += $rule
        }
        $at.Node.($at.Key) = [object[]]$out
    }
    return $copy
}

# Counterpart of apply_home_path_rules_by_os in lib/apply_targets.py:
# read_file(~/x) and write_file(~/x) become the target HOME as an absolute
# path with "/". Antigravity CLI 1.5.30 on Windows does not expand "~" there.
function Get-HomePathRulesSpec {
    param($Spec, [string]$Os, [string]$HomeDir)
    if (-not ($Spec.PSObject.Properties.Name -contains "home_path_rules_by_os")) { return $Spec }
    if (-not ($Spec.home_path_rules_by_os.PSObject.Properties.Name -contains $Os)) { return $Spec }
    $paths = @($Spec.home_path_rules_by_os.$Os)
    if ($paths.Count -eq 0) { return $Spec }
    if (-not $HomeDir) { throw "home_path_rules_by_os requires a target HOME" }
    $base = $HomeDir.Replace("\", "/").TrimEnd("/")
    $copy = Copy-JsonValue $Spec
    if ($null -eq $copy.payload -or -not ($copy.payload -is [System.Management.Automation.PSCustomObject])) {
        throw "home_path_rules_by_os requires a 'payload' object"
    }
    foreach ($dotted in $paths) {
        $at = Get-PatchNode -Payload $copy.payload -Dotted $dotted
        $current = $at.Node.($at.Key)
        if (-not ($current -is [System.Array])) { throw "home_path_rules_by_os: '$dotted' is not a list" }
        $out = @()
        foreach ($item in $current) {
            $rule = $item
            if ($item -is [string]) {
                foreach ($tool in @("read_file", "write_file")) {
                    $prefix = $tool + "(~/"
                    if ($item.StartsWith($prefix, [System.StringComparison]::Ordinal) -and $item.EndsWith(")", [System.StringComparison]::Ordinal)) {
                        $rule = $tool + "(" + $base + "/" + $item.Substring($prefix.Length)
                        break
                    }
                }
            }
            if ($out -ccontains $rule) { throw "home_path_rules_by_os: '$rule' repeated in '$dotted'" }
            $out += $rule
        }
        $at.Node.($at.Key) = [object[]]$out
    }
    return $copy
}

function Set-PayloadByOs {
    param($Spec, [string]$HomeDir, [string]$Os)

    if ($Spec.PSObject.Properties.Name -contains "payload_file_by_os") {
        if (-not ($Spec.payload_file_by_os.PSObject.Properties.Name -contains $Os)) {
            throw "payload_file_by_os does not define OS '$Os'"
        }
        $Spec | Add-Member -NotePropertyName "payload_file" -NotePropertyValue $Spec.payload_file_by_os.$Os -Force
    }
    if (-not ($Spec.PSObject.Properties.Name -contains "payload_by_os")) { return }

    foreach ($prop in $Spec.payload_by_os.PSObject.Properties) {
        $dotted = $prop.Name
        $variantes = $prop.Value
        if (-not ($variantes.PSObject.Properties.Name -contains $Os)) {
            throw "payload_by_os['$dotted'] does not define OS '$Os'"
        }
        $valor = Expand-PathToken -Template $variantes.$Os -HomeDir $HomeDir -Os $Os

        $partes = $dotted.Split(".")
        $no = $Spec.payload
        if ($null -eq $no) {
            throw "payload_by_os requires a 'payload' object (target missing payload?)"
        }
        for ($i = 0; $i -lt ($partes.Count - 1); $i++) {
            $seg = $partes[$i]
            if (-not ($no.PSObject.Properties.Name -contains $seg)) {
                throw "payload_by_os: '$dotted' not found in payload (stopped at '$seg')"
            }
            $no = $no.$seg
        }
        $ultima = $partes[$partes.Count - 1]
        if (-not ($no.PSObject.Properties.Name -contains $ultima)) {
            throw "payload_by_os: '$dotted' not found in payload"
        }
        $no.$ultima = $valor
    }
}

function Expand-PathToken {
    param([string]$Template, [string]$HomeDir, [string]$Os)

    if ($Template.Contains('${HOME}') -and -not $HomeDir) {
        throw "template requires HOME and no -TargetHome was provided"
    }

    if ($Os -eq "windows") {
        $appdata = ""
        if ($HomeDir) { $appdata = Join-Path $HomeDir "AppData\Roaming" }
        $prog    = $env:ProgramFiles
        if (-not $prog) { $prog = "C:\Program Files" }
        $pdata   = $env:ProgramData
        if (-not $pdata) { $pdata = "C:\ProgramData" }
    } else {
        $appdata = ""
        if ($HomeDir) { $appdata = Join-Path $HomeDir ".config" }
        $prog    = "/usr/local"
        $pdata   = "/etc"
    }

    $out = $Template
    $out = $out.Replace('${HOME}',         $HomeDir)
    $out = $out.Replace('${APPDATA}',      $appdata)
    $out = $out.Replace('${PROGRAMFILES}', $prog)
    $out = $out.Replace('${PROGRAMDATA}',  $pdata)

    if ($Template.Contains('${APPDATA}') -and -not $HomeDir) {
        throw "template requires APPDATA (derived from HOME) and no -TargetHome was provided"
    }

    if ($out.Contains('${')) {
        throw "unexpanded token in '$Template' -> '$out'"
    }

    if ($Os -eq "windows") { $out = $out.Replace("/", "\") }
    return $out
}

# True when Path already holds exactly the bytes Write-Utf8NoBom would write.
# Rewriting an identical file still replaced its .bak, so a second rerun
# overwrote a backup that held a user's edit with a copy of the payload.
function Test-SameContent {
    param([string]$Path, [string]$Content)
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($null -eq $item -or $item.PSIsContainer -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { return $false }
    $expected = ([Text.UTF8Encoding]::new($false)).GetBytes(($Content -replace "`r`n", "`n"))
    if ($item.Length -ne $expected.Length) { return $false }
    $actual = [IO.File]::ReadAllBytes($Path)
    return ([Convert]::ToBase64String($actual) -ceq [Convert]::ToBase64String($expected))
}

function Backup-File {
    param([string]$Path, [bool]$Dry)
    if ($script:WrittenFiles.ContainsKey([IO.Path]::GetFullPath($Path))) { return }
    if (-not (Test-Path $Path)) { return }
    $dst = "$Path.bak"
    if ($Dry) { Detail "[dry-run] backup -> $dst"; return }
    Copy-Item -Path $Path -Destination $dst -Force
    Detail "backup -> $(Split-Path -Leaf $dst)"
}

function Read-JsonTolerant {
    param([string]$Path, [bool]$TolerateJsonc)

    $raw = Read-TextFile $Path
    if ([string]::IsNullOrWhiteSpace($raw)) {
        return @{ Ok = $true; Data = (New-Object System.Collections.Specialized.OrderedDictionary) }
    }
    try {
        $parsed = $raw | ConvertFrom-Json
        return @{ Ok = $true; Data = (ConvertTo-OrderedHashtable $parsed) }
    } catch {
        if ($TolerateJsonc) {
            Warn "  $(Split-Path -Leaf $Path) is not strict JSON (comments?) -- preserved without modification"
            Detail "parse: $($_.Exception.Message)"
            return @{ Ok = $false; Data = $null }
        }
        throw "invalid JSON in ${Path}: $($_.Exception.Message)"
    }
}

function Merge-UniqueList {
    param($Existing, $Incoming)
    $out  = New-Object System.Collections.ArrayList
    $seen = New-Object 'System.Collections.Generic.HashSet[string]'
    foreach ($i in $Existing) { [void]$out.Add($i); [void]$seen.Add([string]$i) }
    foreach ($i in $Incoming) {
        if (-not $seen.Contains([string]$i)) { [void]$out.Add($i); [void]$seen.Add([string]$i) }
    }
    return ,$out
}

# Validated stricter_list_wins: list names, strictest first, or an empty array.
function Get-StricterListOrder {
    param($Spec)
    if (-not ($Spec.PSObject.Properties.Name -contains "stricter_list_wins")) { return ,@() }
    $order = $Spec.stricter_list_wins
    $lists = @($Spec.lists)
    $message = "stricter_list_wins must name at least two distinct entries of 'lists'"
    if (-not ($order -is [System.Array]) -or $order.Count -lt 2) { throw $message }
    $seen = New-Object 'System.Collections.Generic.HashSet[string]'
    foreach ($name in $order) {
        if (-not ($name -is [string]) -or $lists -cnotcontains $name -or -not $seen.Add($name)) { throw $message }
    }
    return ,@($order)
}

# Drop from each list the rules a stricter list holds; return how many.
# Some clients let an allow rule win over an identical ask rule, so a rule
# must sit only in the strictest list that names it.
function Remove-StricterDuplicates {
    param($Block, $Order)
    $removed = 0
    $stricter = New-Object 'System.Collections.Generic.HashSet[string]'
    foreach ($name in $Order) {
        if (-not $Block.Contains($name) -or $Block[$name] -isnot [Collections.IList]) { continue }
        $current = @($Block[$name])
        $kept = New-Object System.Collections.ArrayList
        foreach ($rule in $current) {
            if ($rule -is [string] -and $stricter.Contains($rule)) { continue }
            [void]$kept.Add($rule)
        }
        $removed += ($current.Count - $kept.Count)
        if ($kept.Count -ne $current.Count) { $Block[$name] = $kept }
        foreach ($rule in $kept) { if ($rule -is [string]) { [void]$stricter.Add($rule) } }
    }
    return $removed
}

# --- strategies --------------------------------------------------------------

function Invoke-Remove {
    param($Spec, $Dst, $RootDir, $Dry)
    if (-not (Test-Path -LiteralPath $Dst -PathType Leaf)) {
        return "absent -- nothing to remove"
    }
    if ($Dry) { return "would remove (no longer distributed)" }
    if ($ReceiptDir) {
        $item = Get-Item -LiteralPath $Dst -Force -ErrorAction Stop
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw 'unsafe_destination_type'
        }
        Write-AgentShieldManualReviewReceipt -Destination $Dst -ReceiptDir $ReceiptDir | Out-Null
    }
    Remove-Item -LiteralPath $Dst -Force
    return "file removed (no longer distributed)"
}

# Appends each append_if_selected fragment whose selectors -Only names.
# Lets an optional template extend a file another target owns outright, so one
# target still writes the whole file and a rerun stays idempotent. Dropping
# the selector drops the fragment on the next run. Each fragment is appended
# at most once, however many of its selectors are named.
function Add-SelectedFragments {
    param($Spec, [string]$RootDir, [string]$Content)
    if (-not ($Spec.PSObject.Properties.Name -contains "append_if_selected")) { return $Content }
    foreach ($entry in @($Spec.append_if_selected)) {
        $named = $false
        foreach ($selector in @($entry.selectors)) {
            if ($script:onlySet.Contains([string]$selector)) { $named = $true }
        }
        if (-not $named) { continue }
        $src = Join-Path $RootDir $entry.fragment
        if (-not (Test-Path -LiteralPath $src)) { throw "append_if_selected fragment not found: $($entry.fragment)" }
        if (-not $Content.EndsWith("`n")) { $Content += "`n" }
        $Content += "`n" + (Read-TextFile $src)
    }
    return $Content
}

function Invoke-Overwrite {
    param($Spec, [string]$Dst, [string]$RootDir, [bool]$Dry)

    if ($Spec.PSObject.Properties.Name -contains "payload_file") {
        $src = Join-Path $RootDir $Spec.payload_file
        if (-not (Test-Path $src)) { throw "payload_file not found: $($Spec.payload_file)" }
        $content = Read-TextFile $src
        if ($Spec.format -eq "json") {
            try { $null = $content | ConvertFrom-Json }
            catch { throw "payload_file $($Spec.payload_file) is not valid JSON: $($_.Exception.Message)" }
        }
    } else {
        $content = ConvertTo-JsonText (ConvertTo-OrderedHashtable $Spec.payload)
    }
    $content = Add-SelectedFragments -Spec $Spec -RootDir $RootDir -Content $content

    if (Test-SameContent -Path $Dst -Content $content) { return "unchanged (content identical)" }

    $doBackup = $true
    if ($Spec.PSObject.Properties.Name -contains "backup") { $doBackup = [bool]$Spec.backup }
    if ($doBackup) { Backup-File -Path $Dst -Dry $Dry }

    $knownPriorPath = $null
    $knownPriorId = $null
    $knownPriorSha256 = $null
    if ($Spec.payload_file -ceq 'statusline/security-status.py') {
        $knownPriorId = 'claude-statusline-53a8021'
        $knownPriorSha256 = 'f04381626792cd3278d670784be37e3dada670c3d9b15cae95f56f394aea5246'
        $knownPriorPath = Join-Path $RootDir 'rollback-payloads\claude-statusline-53a8021.py'
    }
    Write-OrPreview -Path $Dst -Content $content -Dry $Dry -KnownPriorPath $knownPriorPath `
        -KnownPriorId $knownPriorId -KnownPriorSha256 $knownPriorSha256
    return "written (overwrite)"
}

function Invoke-MergePermissionLists {
    param($Spec, [string]$Dst, [string]$RootDir, [bool]$Dry)

    $parent  = $Spec.list_parent
    $lists   = @($Spec.lists)
    $payload = ConvertTo-OrderedHashtable $Spec.payload.$parent
    $order   = Get-StricterListOrder -Spec $Spec

    if (-not (Test-Path $Dst)) {
        $content = ConvertTo-JsonText (ConvertTo-OrderedHashtable $Spec.payload)
        Write-OrPreview -Path $Dst -Content $content -Dry $Dry -Verbo "would create"
        return "created"
    }

    $tolerate = $false
    if ($Spec.PSObject.Properties.Name -contains "tolerate_jsonc") { $tolerate = [bool]$Spec.tolerate_jsonc }
    $res = Read-JsonTolerant -Path $Dst -TolerateJsonc $tolerate
    if (-not $res.Ok) { return "preserved (parse failed)" }
    $data = $res.Data
    $priorCanonical = ConvertTo-JsonText $data
    $reversible = $data.Contains($parent) -and $data[$parent] -is [Collections.IDictionary]
    $priorLengths = [ordered]@{}
    if ($reversible) {
        $priorBlock = $data[$parent]
        foreach ($name in $lists) {
            if (-not $payload.Contains($name) -or @($payload[$name]).Count -eq 0) { continue }
            if (-not $priorBlock.Contains($name) -or
                $priorBlock[$name] -isnot [Collections.IList]) {
                $reversible = $false
                break
            }
            $priorLengths[$name] = @($priorBlock[$name]).Count
        }
        foreach ($key in $payload.Keys) {
            if ($lists -contains $key) { continue }
            if (-not $priorBlock.Contains($key) -or
                (ConvertTo-JsonValue $priorBlock[$key]) -cne (ConvertTo-JsonValue $payload[$key])) {
                $reversible = $false
            }
        }
    }

    if (-not $data.Contains($parent)) {
        $data[$parent] = New-Object System.Collections.Specialized.OrderedDictionary
    }
    $block = $data[$parent]

    $added = 0
    foreach ($name in $lists) {
        if (-not $payload.Contains($name)) { continue }
        $incoming = @($payload[$name])
        if ($incoming.Count -eq 0) { continue }
        $before = @()
        if ($block.Contains($name)) { $before = @($block[$name]) }
        $merged = Merge-UniqueList -Existing $before -Incoming $incoming
        $added += ($merged.Count - $before.Count)
        $block[$name] = $merged
    }

    foreach ($k in $payload.Keys) {
        if ($lists -notcontains $k) { $block[$k] = $payload[$k] }
    }

    # Receipts only undo appends, so a merge that also removes is not reversible.
    $removed = Remove-StricterDuplicates -Block $block -Order $order

    $content = ConvertTo-JsonText $data
    if ($content -ceq $priorCanonical) { return "unchanged (rules already present)" }
    $priorBytes = $null
    $priorCreationTicks = $priorWriteTicks = 0
    if ($ReceiptDir -and -not $Dry -and $reversible -and $added -gt 0 -and $removed -eq 0) {
        $priorItem = Get-Item -LiteralPath $Dst -Force -ErrorAction Stop
        if (-not $priorItem.PSIsContainer -and
            ($priorItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -eq 0 -and
            $priorItem.Length -le 1048576 -and
            ([Text.UTF8Encoding]::new($false)).GetByteCount($content) -le 1048576) {
            $candidate = [IO.File]::ReadAllBytes($Dst)
            $canonical = ([Text.UTF8Encoding]::new($false)).GetBytes($priorCanonical)
            if ($candidate.Length -eq $canonical.Length -and
                [Collections.StructuralComparisons]::StructuralEqualityComparer.Equals($candidate, $canonical)) {
                $priorBytes = $candidate
                $priorCreationTicks = $priorItem.CreationTimeUtc.Ticks
                $priorWriteTicks = $priorItem.LastWriteTimeUtc.Ticks
            }
        }
    }
    if (-not $ReceiptDir) { Backup-File -Path $Dst -Dry $Dry }
    $guard = Write-OrPreview -Path $Dst -Content $content -Dry $Dry `
        -ReversibleExisting ($null -ne $priorBytes) -ExpectedPriorBytes $priorBytes
    if ($null -ne $priorBytes) {
        $installedBytes = ([Text.UTF8Encoding]::new($false)).GetBytes($content)
        Write-AgentShieldJsonListReceipt -Destination $Dst -ReceiptDir $ReceiptDir `
            -PriorBytes $priorBytes -PriorCreationTicks $priorCreationTicks `
            -PriorWriteTicks $priorWriteTicks -InstalledBytes $installedBytes `
            -Parent $parent -PriorLengths $priorLengths | Out-Null
        Assert-AgentShieldPrivateReceiptPath -LiteralPath $guard
        Remove-Item -LiteralPath $guard -Force
    }
    if ($removed -gt 0) { return "merged (+$added rules, -$removed duplicates)" }
    return "merged (+$added rules)"
}

function Invoke-MergeMcp {
    param($Spec, [string]$Dst, [string]$RootDir, [bool]$Dry)

    $key = "mcpServers"
    if ($Spec.PSObject.Properties.Name -contains "mcp_key") { $key = $Spec.mcp_key }
    $payload = ConvertTo-OrderedHashtable $Spec.payload.$key

    if (-not (Test-Path $Dst)) {
        $content = ConvertTo-JsonText (ConvertTo-OrderedHashtable $Spec.payload)
        Write-OrPreview -Path $Dst -Content $content -Dry $Dry -Verbo "would create"
        return "created"
    }

    $res = Read-JsonTolerant -Path $Dst -TolerateJsonc $false
    if (-not $res.Ok) { return "preserved (parse failed)" }
    $data = $res.Data

    $priorCanonical = ConvertTo-JsonText $data
    $reversible = $data.Contains($key) -and $data[$key] -is [Collections.IDictionary]
    $addedServers = [Collections.Generic.List[string]]::new()
    if ($reversible) {
        $priorServers = $data[$key]
        foreach ($name in $payload.Keys) {
            if ($priorServers.Contains($name)) {
                if ((ConvertTo-JsonValue $priorServers[$name]) -cne
                    (ConvertTo-JsonValue $payload[$name])) { $reversible = $false }
            } else {
                $addedServers.Add([string]$name)
            }
        }
    }
    if (-not $data.Contains($key)) {
        $data[$key] = New-Object System.Collections.Specialized.OrderedDictionary
    }
    $servers = $data[$key]
    foreach ($k in $payload.Keys) { $servers[$k] = $payload[$k] }

    $content = ConvertTo-JsonText $data
    if ($content -ceq $priorCanonical) { return "unchanged (servers already present)" }
    $priorBytes = $null
    $priorCreationTicks = $priorWriteTicks = 0
    if ($ReceiptDir -and -not $Dry -and $reversible -and $addedServers.Count -gt 0) {
        $priorItem = Get-Item -LiteralPath $Dst -Force -ErrorAction Stop
        if (-not $priorItem.PSIsContainer -and
            ($priorItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -eq 0 -and
            $priorItem.Length -le 1048576 -and
            ([Text.UTF8Encoding]::new($false)).GetByteCount($content) -le 1048576) {
            $candidate = [IO.File]::ReadAllBytes($Dst)
            $canonical = ([Text.UTF8Encoding]::new($false)).GetBytes($priorCanonical)
            if ($candidate.Length -eq $canonical.Length -and
                [Collections.StructuralComparisons]::StructuralEqualityComparer.Equals($candidate, $canonical)) {
                $priorBytes = $candidate
                $priorCreationTicks = $priorItem.CreationTimeUtc.Ticks
                $priorWriteTicks = $priorItem.LastWriteTimeUtc.Ticks
            }
        }
    }
    if (-not $ReceiptDir) { Backup-File -Path $Dst -Dry $Dry }
    $guard = Write-OrPreview -Path $Dst -Content $content -Dry $Dry `
        -ReversibleExisting ($null -ne $priorBytes) -ExpectedPriorBytes $priorBytes
    if ($null -ne $priorBytes) {
        $installedBytes = ([Text.UTF8Encoding]::new($false)).GetBytes($content)
        Write-AgentShieldJsonMcpReceipt -Destination $Dst -ReceiptDir $ReceiptDir `
            -PriorBytes $priorBytes -PriorCreationTicks $priorCreationTicks `
            -PriorWriteTicks $priorWriteTicks -InstalledBytes $installedBytes `
            -Parent $key -AddedServers $addedServers.ToArray() | Out-Null
        Assert-AgentShieldPrivateReceiptPath -LiteralPath $guard
        Remove-Item -LiteralPath $guard -Force
    }
    return "merged ($($payload.Count) servers)"
}

function Invoke-MergeMissingKeys {
    param($Spec, [string]$Dst, [string]$RootDir, [bool]$Dry)

    $payload = ConvertTo-OrderedHashtable $Spec.payload

    if (-not (Test-Path $Dst)) {
        $content = ConvertTo-JsonText $payload
        Write-OrPreview -Path $Dst -Content $content -Dry $Dry -Verbo "would create"
        return "created"
    }

    $tolerate = $false
    if ($Spec.PSObject.Properties.Name -contains "tolerate_jsonc") { $tolerate = [bool]$Spec.tolerate_jsonc }
    $res = Read-JsonTolerant -Path $Dst -TolerateJsonc $tolerate
    if (-not $res.Ok) { return "preserved (parse failed)" }
    $data = $res.Data
    $priorCanonical = ConvertTo-JsonText $data

    $addedKeys = [Collections.Generic.List[string]]::new()
    foreach ($k in $payload.Keys) {
        if (-not $data.Contains($k)) {
            $data[$k] = $payload[$k]
            $addedKeys.Add([string]$k)
        }
    }

    if ($addedKeys.Count -eq 0) { return "unchanged (keys already present)" }

    $priorBytes = $null
    $priorCreationTicks = $priorWriteTicks = 0
    if ($ReceiptDir -and -not $Dry) {
        $priorItem = Get-Item -LiteralPath $Dst -Force -ErrorAction Stop
        if (-not $priorItem.PSIsContainer -and
            ($priorItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -eq 0 -and
            $priorItem.Length -le 1048576) {
            $candidate = [IO.File]::ReadAllBytes($Dst)
            $canonical = ([Text.UTF8Encoding]::new($false)).GetBytes($priorCanonical)
            if ($candidate.Length -eq $canonical.Length) {
                $matches = $true
                for ($index = 0; $index -lt $candidate.Length; $index++) {
                    if ($candidate[$index] -ne $canonical[$index]) { $matches = $false; break }
                }
                if ($matches) {
                    $priorBytes = $candidate
                    $priorCreationTicks = $priorItem.CreationTimeUtc.Ticks
                    $priorWriteTicks = $priorItem.LastWriteTimeUtc.Ticks
                }
            }
        }
    }
    if ($ReceiptDir -and -not $Dry -and $null -eq $priorBytes) {
        Warn '  existing JSON is not canonical or exceeds the receipt limit -- preserved'
        return 'preserved (no reversible JSON merge)'
    }
    if (-not $ReceiptDir) { Backup-File -Path $Dst -Dry $Dry }

    $content = ConvertTo-JsonText $data
    if ($ReceiptDir -and -not $Dry -and
        ([Text.UTF8Encoding]::new($false)).GetByteCount($content) -gt 1048576) {
        Warn '  merged JSON exceeds the receipt limit -- preserved'
        return 'preserved (no reversible JSON merge)'
    }
    $guard = Write-OrPreview -Path $Dst -Content $content -Dry $Dry `
        -ReversibleExisting ($null -ne $priorBytes) -ExpectedPriorBytes $priorBytes
    if ($null -ne $priorBytes) {
        $installedBytes = ([Text.UTF8Encoding]::new($false)).GetBytes($content)
        Write-AgentShieldJsonKeyReceipt -Destination $Dst -ReceiptDir $ReceiptDir `
            -PriorBytes $priorBytes -PriorCreationTicks $priorCreationTicks `
            -PriorWriteTicks $priorWriteTicks -InstalledBytes $installedBytes `
            -AddedKeys $addedKeys.ToArray() | Out-Null
        Assert-AgentShieldPrivateReceiptPath -LiteralPath $guard
        Remove-Item -LiteralPath $guard -Force
    }
    return "merged (+$($addedKeys.Count) keys)"
}

function Remove-MdBlock {
    param($Spec, [string]$Dst, [bool]$Dry)

    if (-not (Test-Path $Dst)) { return $null }

    $existing = Read-TextFile $Dst
    $marker = $Spec.marker
    $first = $existing.IndexOf($marker)
    if ($first -lt 0) { return $null }

    $second = $existing.IndexOf($marker, $first + $marker.Length)
    if ($second -lt 0) {
        Warn "  unclosed marker in $(Split-Path -Leaf $Dst) -- block NOT removed"
        return $null
    }

    $end = $second + $marker.Length
    $before = $existing.Substring(0, $first).TrimEnd("`r", "`n")
    $after = $existing.Substring($end).TrimStart("`r", "`n")
    if ($before -and $after) {
        $content = "$before`n`n$after"
    } else {
        $content = ("$before`n$after").TrimStart("`r", "`n")
    }
    Write-OrPreview -Path $Dst -Content $content -Dry $Dry -Verbo "would remove block from"
    return "block removed"
}

function Invoke-MdBlock {
    param($Spec, [string]$Dst, [string]$RootDir, [bool]$Dry)

    $marker = $Spec.marker
    $parts = New-Object System.Collections.ArrayList
    foreach ($rel in @($Spec.compose)) {
        $src = Join-Path $RootDir $rel
        if (-not (Test-Path $src)) { throw "compose file not found: $rel" }
        [void]$parts.Add((Read-TextFile $src).TrimEnd("`r", "`n"))
    }
    $body  = [string]::Join("`n`n---`n`n", $parts.ToArray())
    $block = "$marker`n$body`n$marker`n"

    if (-not (Test-Path $Dst)) {
        Write-OrPreview -Path $Dst -Content $block -Dry $Dry -Verbo "would create"
        return "created"
    }

    $existing = Read-TextFile $Dst
    $first = $existing.IndexOf($marker)
    if ($first -ge 0) {
        $second = $existing.IndexOf($marker, $first + $marker.Length)
        if ($second -ge 0) {
            $end = $second + $marker.Length
            $head = $existing.Substring(0, $first).TrimEnd("`r", "`n")
            $tail = $existing.Substring($end).TrimStart("`r", "`n")
            if ($head) { $content = "$head`n`n$block$tail" } else { $content = "$block$tail" }
            if (Test-SameContent -Path $Dst -Content $content) { return "unchanged (content identical)" }
            Write-OrPreview -Path $Dst -Content $content -Dry $Dry -Verbo "would update block in"
            return "block updated"
        }
        Warn "  unclosed opening marker in $(Split-Path -Leaf $Dst) -- appending new block"
    }

    $content = $existing + $(if ($existing.EndsWith("`n")) { "`n" } else { "`n`n" }) + $block
    $priorBytes = $null
    if ($ReceiptDir -and -not $Dry -and $first -lt 0) {
        $priorBytes = [IO.File]::ReadAllBytes($Dst)
        $candidate = ([Text.UTF8Encoding]::new($false)).GetBytes(($content -replace "`r`n", "`n"))
        if ($priorBytes.Length -ge $candidate.Length) { $priorBytes = $null }
        if ($null -ne $priorBytes) {
            for ($index = 0; $index -lt $priorBytes.Length; $index++) {
                if ($priorBytes[$index] -ne $candidate[$index]) { $priorBytes = $null; break }
            }
        }
    }
    $guard = Write-OrPreview -Path $Dst -Content $content -Dry $Dry -Verbo "would append block in" `
        -ReversibleExisting ($null -ne $priorBytes)
    if ($null -ne $priorBytes) {
        Write-AgentShieldAppendedBlockReceipt -Destination $Dst -PriorBytes $priorBytes `
            -InstalledBytes $candidate -ReceiptDir $ReceiptDir | Out-Null
        Assert-AgentShieldPrivateReceiptPath -LiteralPath $guard
        Remove-Item -LiteralPath $guard -Force
    }
    return "block appended"
}

function Get-DryRunResult {
    param([string]$Result)
    switch -Regex ($Result) {
        '^written \(overwrite\)$' { return 'would overwrite' }
        '^created$' { return 'would create' }
        '^merged' { return ('would merge' + $Result.Substring(6)) }
        '^block updated$' { return 'would update block' }
        '^block appended$' { return 'would append block' }
        '^block removed$' { return 'would remove block' }
        '^file removed' { return 'would remove file (no longer distributed)' }
        default { return $Result }
    }
}

# --- execution ---------------------------------------------------------------

function Invoke-Preflight {
    param($Target, [string]$HomeDir, [string]$Os)
    if ($Target.PSObject.Properties.Name -notcontains "preflight") { return }
    foreach ($check in @($Target.preflight)) {
        if ($check.type -ne "warn-if-exists") { continue }
        if ($check.path.PSObject.Properties.Name -notcontains $Os) { continue }
        try {
            $p = Expand-PathToken -Template $check.path.$Os -HomeDir $HomeDir -Os $Os
        } catch {
            Detail "preflight not verified (no HOME in this run): $($check.path.$Os)"
            continue
        }
        if (Test-Path $p) { Warn "  $(Split-Path -Leaf $p): $($check.message)" }
    }
}

function Invoke-Target {
    param($Target, [string]$RootDir, [string]$HomeDir, [string]$Os, [bool]$Dry)

    $files = @()
    foreach ($f in @($Target.files)) {
        if ($f.dest.PSObject.Properties.Name -contains $Os) { $files += $f }
    }
    if ($files.Count -eq 0) {
        return @{ Ok = 0; Fail = 0; SkipOs = 1; SkipAdmin = 0 }
    }

    $tag = ""
    if ($Target.PSObject.Properties.Name -contains "enforcement") {
        if ($Target.enforcement.PSObject.Properties.Name -contains $Os) {
            if ($Target.enforcement.$Os -eq "hard")     { $tag = " [enforcement: managed]" }
            if ($Target.enforcement.$Os -eq "advisory") { $tag = " [advisory: user editable]" }
        }
    }
    Info "$($Target.label)$tag"

    if ($Target.requires_admin -and -not (Test-IsAdmin) -and -not $Dry) {
        Warn "  lacks Admin privilege -- target SKIPPED (config was not applied)"
        return @{ Ok = 0; Fail = 0; SkipOs = 0; SkipAdmin = $files.Count }
    }

    Invoke-Preflight -Target $Target -HomeDir $HomeDir -Os $Os

    $ok = 0
    $fail = 0
    foreach ($spec in $files) {
        $dst = Expand-PathToken -Template $spec.dest.$Os -HomeDir $HomeDir -Os $Os

        if ($spec.PSObject.Properties.Name -contains "superseded_by") {
            $sup = $spec.superseded_by
            if (-not ($sup.PSObject.Properties.Name -contains $Os)) {
                Err "  superseded_by does not define OS '$Os'"
                $fail++
                continue
            }
            $supPath = Expand-PathToken -Template $sup.$Os -HomeDir $HomeDir -Os $Os
            if (Test-Path $supPath) {
                $res = Remove-MdBlock -Spec $spec -Dst $dst -Dry $Dry
                if ($res) {
                    Info "  OK $dst"
                    Detail "$res -- superseded by $supPath"
                    $ok++
                } else {
                    Detail "skipped: already covered by $supPath"
                }
                continue
            }
        }

        if ($spec.PSObject.Properties.Name -contains "only_if_parent_exists") {
            if ($spec.only_if_parent_exists) {
                $parent = Split-Path -Parent $dst
                if (-not (Test-Path $parent)) {
                    Detail "skipped (does not exist): $parent"
                    continue
                }
            }
        }

        Set-PayloadByOs -Spec $spec -HomeDir $HomeDir -Os $Os

        try {
            $spec = Get-ProfilePatchedSpec -Spec $spec -ProfileName $PolicyProfile
            $spec = Get-CommandRegexSpec -Spec $spec -Os $Os
            $spec = Get-HomePathRulesSpec -Spec $spec -Os $Os -HomeDir $HomeDir
            $msg = switch ($spec.strategy) {
                "overwrite"              { Invoke-Overwrite            -Spec $spec -Dst $dst -RootDir $RootDir -Dry $Dry }
                "remove"                 { Invoke-Remove               -Spec $spec -Dst $dst -RootDir $RootDir -Dry $Dry }
                "merge-permission-lists" { Invoke-MergePermissionLists -Spec $spec -Dst $dst -RootDir $RootDir -Dry $Dry }
                "merge-mcp"              { Invoke-MergeMcp             -Spec $spec -Dst $dst -RootDir $RootDir -Dry $Dry }
                "merge-missing-keys"     { Invoke-MergeMissingKeys     -Spec $spec -Dst $dst -RootDir $RootDir -Dry $Dry }
                "md-block"               { Invoke-MdBlock              -Spec $spec -Dst $dst -RootDir $RootDir -Dry $Dry }
                default                  { throw "unknown strategy: $($spec.strategy)" }
            }
            if ($Dry) { $msg = Get-DryRunResult -Result $msg }
            Info "  OK $dst"
            Detail $msg
            $ok++
        } catch {
            Err "  FAIL $dst"
            Detail $_.Exception.Message
            $fail++
        }
    }

    if ($Target.PSObject.Properties.Name -contains "notes") {
        foreach ($n in @($Target.notes)) { Detail "note: $n" }
    }

    return @{ Ok = $ok; Fail = $fail; SkipOs = 0; SkipAdmin = 0 }
}

function Get-TargetNames {
    param($Target)
    $names = New-Object 'System.Collections.Generic.HashSet[string]'
    [void]$names.Add($Target.id)
    if ($Target.PSObject.Properties.Name -contains "selectors") {
        foreach ($s in @($Target.selectors)) { [void]$names.Add([string]$s) }
    }
    return $names
}

# --- main --------------------------------------------------------------------

$RootDir = (Resolve-Path $Root).Path
$TargetsDir = Join-Path $RootDir "targets"
if (-not (Test-Path $TargetsDir)) {
    Err "manifests directory not found: $TargetsDir"
    exit 2
}

$allTargets = @()
$targetFiles = @(Get-ChildItem -Path $TargetsDir -Filter "*.json" | Sort-Object Name)
if ($targetFiles.Count -eq 0) {
    Err "no manifests found in $TargetsDir"
    exit 2
}

foreach ($file in $targetFiles) {
    try {
        $raw = Read-TextFile $file.FullName
        $t = $raw | ConvertFrom-Json
    } catch {
        Err "invalid manifest $($file.Name): $($_.Exception.Message)"
        exit 2
    }
    $expectedId = [System.IO.Path]::GetFileNameWithoutExtension($file.Name)
    if ($t.id -ne $expectedId) {
        Err "manifest $($file.Name): id '$($t.id)' does not match filename"
        exit 2
    }
    foreach ($req in @("label", "tool", "scope", "files")) {
        if (-not ($t.PSObject.Properties.Name -contains $req)) {
            Err "manifest $($file.Name): missing required field '$req'"
            exit 2
        }
    }
    $allTargets += $t
}

$validSelectors = New-Object 'System.Collections.Generic.HashSet[string]'
[void]$validSelectors.Add("all")
foreach ($t in $allTargets) {
    foreach ($n in (Get-TargetNames -Target $t)) { [void]$validSelectors.Add($n) }
}

if (-not $OsKey) { $OsKey = Get-CurrentOs }

if ($ListTargets) {
    Write-Host "Available targets (OS: $OsKey)`n" -ForegroundColor Cyan
    Write-Host ("  {0,-17} {1,-8} {2,-6} {3,-9} SELECTORS" -f "ID", "SCOPE", "ADMIN", "ENFORCE")
    Write-Host ("  " + ("-" * 76))
    $sortedTargets = @($allTargets | Sort-Object scope, id)
    foreach ($t in $sortedTargets) {
        $enf = "-"
        if ($t.PSObject.Properties.Name -contains "enforcement" -and
            $t.enforcement.PSObject.Properties.Name -contains $OsKey) {
            $enf = $t.enforcement.$OsKey
        }
        $avail = $false
        foreach ($f in @($t.files)) {
            if ($f.dest.PSObject.Properties.Name -contains $OsKey) { $avail = $true }
        }
        $adm = "no"
        if ($t.requires_admin) { $adm = "yes" }
        $sels = ((Get-TargetNames -Target $t) | Sort-Object) -join ", "
        $mark = ""
        if (-not $avail) { $mark = "   (not available on this OS)" }
        Write-Host ("  {0,-17} {1,-8} {2,-6} {3,-9} {4}{5}" -f $t.id, $t.scope, $adm, $enf, $sels, $mark)
    }
    Write-Host "`n  Groups: all (all targets), managed (all 3 enforcement targets),"
    Write-Host "          claude / codex / antigravity / vscode (by tool)"
    Write-Host "`n  Examples: -Only codex,antigravity    -Only managed    -Only claude-managed"
    exit 0
}

# --- Resolve -PolicyProfile ------------------------------------------------
if (@("strict", "balanced", "developer") -cnotcontains $PolicyProfile) {
    Err "unknown policy profile: valid values are strict, balanced, developer"
    exit 2
}

# --- Resolve -Only -------------------------------------------------------
$onlySet = New-Object 'System.Collections.Generic.HashSet[string]'
foreach ($o in @($Only)) {
    foreach ($piece in ($o -split ",")) {
        $trimmed = $piece.Trim()
        if ($trimmed) { [void]$onlySet.Add($trimmed) }
    }
}
if ($onlySet.Count -eq 0) { [void]$onlySet.Add("all") }

# Unknown selectors abort (seletor desconhecido):
$badSel = @()
foreach ($o in $onlySet) { if (-not $validSelectors.Contains($o)) { $badSel += $o } }
if ($badSel.Count -gt 0) {
    Err "unknown selector (seletor desconhecido): $(($badSel | Sort-Object) -join ', ')"
    Err "valid: $((($validSelectors) | Sort-Object) -join ', ')"
    exit 2
}

$scopes = @("user", "machine")
if ($Scope -ne "all") { $scopes = @($Scope) }

$filtered = @()
foreach ($t in $allTargets) {
    if (-not $onlySet.Contains("all") -or $t.optional_template) {
        $names = Get-TargetNames -Target $t
        $hit = $false
        foreach ($n in $names) { if ($onlySet.Contains($n)) { $hit = $true } }
        if (-not $hit) { continue }
    }
    $filtered += $t
}

$selected = @()
foreach ($t in $filtered) { if ($scopes -contains $t.scope) { $selected += $t } }

$needsHome = $false
foreach ($t in $selected) { if ($t.scope -eq "user") { $needsHome = $true } }
if ($needsHome -and -not $TargetHome) {
    Err "-TargetHome is required when a user-scope target is selected"
    exit 2
}
$HomeDir = ""
if ($TargetHome) { $HomeDir = $TargetHome.TrimEnd("\", "/") }

if ($selected.Count -eq 0) {
    Warn "no target matches -Only '$(($onlySet | Sort-Object) -join ',')' in scope '$Scope'"
    Write-Host "APPLY-TARGETS: DONE ok=0 fail=0 skip_os=0 skip_admin=0 selected=0"
    exit 3
}

if ($DryRun) { Warn "DRY-RUN: nothing will be written" }
$selDesc = "all"
if (-not $onlySet.Contains("all")) { $selDesc = (($onlySet | Sort-Object) -join ",") }
Write-Host "OS: $OsKey | scope: $($scopes -join ',') | only: $selDesc | profile: $PolicyProfile | targets: $($selected.Count)" -ForegroundColor Cyan

$inScopeTotal = 0
foreach ($t in $allTargets) { if ($scopes -contains $t.scope) { $inScopeTotal++ } }
if ($selected.Count -lt $inScopeTotal) {
    $selIds = @($selected | ForEach-Object { $_.id })
    $omitted = @($allTargets | Where-Object { $scopes -contains $_.scope -and $selIds -notcontains $_.id })
    $optional = @($omitted | Where-Object { $_.optional_template } | ForEach-Object { $_.id })
    $missing = @($omitted | Where-Object { -not $_.optional_template } | ForEach-Object { $_.id })
    if ($missing.Count -gt 0) { Warn "PARTIAL INSTALLATION -- not selected: $(($missing | Sort-Object) -join ', ')" }
    if ($optional.Count -gt 0) { Info "optional templates, not selected: $(($optional | Sort-Object) -join ', ')" }
}
if ($HomeDir) { Write-Host "HOME: $HomeDir" -ForegroundColor Cyan }
Write-Host ""

$totOk = 0; $totFail = 0; $totSkipOs = 0; $totSkipAdmin = 0
foreach ($t in $selected) {
    $r = Invoke-Target -Target $t -RootDir $RootDir -HomeDir $HomeDir -Os $OsKey -Dry ([bool]$DryRun)
    $totOk += $r.Ok; $totFail += $r.Fail; $totSkipOs += $r.SkipOs; $totSkipAdmin += $r.SkipAdmin
    if (-not ($r.SkipOs -gt 0 -and $r.Ok -eq 0 -and $r.Fail -eq 0)) {
        Write-Host ""
    }
}

Write-Host "APPLY-TARGETS: DONE ok=$totOk fail=$totFail skip_os=$totSkipOs skip_admin=$totSkipAdmin selected=$($selected.Count)"

if ($totFail -gt 0) {
    Err "$totFail target(s) failed"
    exit 1
}
if ($totSkipAdmin -gt 0) {
    Err "$totSkipAdmin file(s) skipped due to missing privileges -- requested config was NOT applied"
    exit 1
}
exit 0
