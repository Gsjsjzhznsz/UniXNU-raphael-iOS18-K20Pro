<#
.SYNOPSIS
  Flash the iOS 18 port onto a Redmi K20 Pro (raphael) from Windows: the root into userdata, then the boot image
  either RAM-booted once (default) or written to the boot partition (-Persistent).

.DESCRIPTION
  Inputs (all built by your own CI, see SECURITY-REVIEW.zh-TW.md):
    -Pieces     the directory split_for_abl.py wrote (p00.simg ... + ORDER.txt), from root.simg:
                  python3 scripts/split_for_abl.py root.simg -o pieces --limit-gib 1.30
                  python3 scripts/verify_pieces.py root.simg pieces       (must say VERIFY OK)
                The 32-bit fastboot.exe cannot send files above ~2 GiB, hence the pieces.
    -BootImage  the boot image from tools/raphael/mkboot-raphael.sh (UniXNU + kernel + ADT + boot-args).

  Before anything is written it checks: exactly one device in fastboot, product = raphael, unlocked = yes, the root
  fits userdata, the boot image fits boot, every piece is a sparse image and ORDER.txt matches the files. Then it asks
  you to type ERASE (unless -Yes).

  What it writes:
    userdata  ALL of it is overwritten (Android data and anything else there is lost)
    boot      only with -Persistent: the phone then boots iOS without a PC. recovery is left alone (keep TWRP there
              to get back: Power + Volume Up), and fastboot (Power + Volume Down) always stays reachable.

  -SkipRoot   only the boot step (root already flashed)
  -Fastboot   path of fastboot.exe (default: $env:FASTBOOT, else fastboot.exe on PATH)

.EXAMPLE
  .\flash-ios18.ps1 -Fastboot C:\path\to\platform-tools\fastboot.exe -Pieces .\pieces -BootImage .\boot-raphael-ios18.img
.EXAMPLE
  .\flash-ios18.ps1 -Fastboot ... -BootImage .\boot-raphael-ios18.img -SkipRoot -Persistent
#>
[CmdletBinding()]
param(
    [string]$Pieces,
    [Parameter(Mandatory = $true)][string]$BootImage,
    [string]$Fastboot,
    [switch]$Persistent,
    [switch]$SkipRoot,
    [switch]$Yes
)
# Not 'Stop': in Windows PowerShell 5.1 that turns every stderr line of a native program redirected with 2>&1 into a
# terminating error, and fastboot prints everything on stderr. Every step below checks its own result instead.
$ErrorActionPreference = 'Continue'

function Stop-Flash([string]$why) { Write-Host "flash-ios18: $why" -ForegroundColor Red; exit 1 }

if (-not $Fastboot) { $Fastboot = $env:FASTBOOT }
if (-not $Fastboot) {
    $cmd = Get-Command fastboot.exe -ErrorAction SilentlyContinue
    if ($cmd) { $Fastboot = $cmd.Source }
}
if (-not $Fastboot -or -not (Test-Path -LiteralPath $Fastboot)) { Stop-Flash "fastboot.exe not found (-Fastboot PATH)" }
if (-not (Test-Path -LiteralPath $BootImage)) { Stop-Flash "boot image not found: $BootImage" }
if (-not $SkipRoot -and (-not $Pieces -or -not (Test-Path -LiteralPath $Pieces))) { Stop-Flash "-Pieces DIR is required (or -SkipRoot)" }

function Invoke-Fastboot([string[]]$fbArgs) {
    # fastboot prints its results on stderr; collect both as text
    $text = (& $Fastboot @fbArgs 2>&1 | ForEach-Object { "$_" }) -join "`n"
    return @{ Code = $LASTEXITCODE; Text = $text }
}

function Get-FastbootVar([string]$name) {
    $r = Invoke-Fastboot @('getvar', $name)
    $m = [regex]::Match($r.Text, '(?m)^' + [regex]::Escape($name) + ':\s*(.*)$')
    if ($m.Success) { return $m.Groups[1].Value.Trim() }
    return $null
}

function Read-SimgHeader([string]$path) {
    $fs = [IO.File]::OpenRead($path)
    try {
        $b = New-Object byte[] 28
        if ($fs.Read($b, 0, 28) -ne 28) { return $null }
    } finally { $fs.Close() }
    # Int32 on both sides: PowerShell reads the literal 0xED26FF3A as a negative Int32
    if ([BitConverter]::ToInt32($b, 0) -ne 0xED26FF3A) { return $null }
    return @{ BlockSize = [BitConverter]::ToUInt32($b, 12); Blocks = [BitConverter]::ToUInt32($b, 16) }
}

# ---- the device ---------------------------------------------------------------------------------------------------
$dev = Invoke-Fastboot @('devices')
$lines = @($dev.Text -split "`n" | Where-Object { $_ -match '\sfastboot\s*$' })
if ($lines.Count -ne 1) { Stop-Flash "need exactly one device in fastboot, found $($lines.Count)" }
$product = Get-FastbootVar 'product'
$unlocked = Get-FastbootVar 'unlocked'
if ($product -ne 'raphael') { Stop-Flash "product is '$product', not raphael: refusing" }
if ($unlocked -ne 'yes') { Stop-Flash "bootloader not unlocked ('$unlocked'): refusing" }
$udText = Get-FastbootVar 'partition-size:userdata'
$bootText = Get-FastbootVar 'partition-size:boot'
if (-not $udText -or -not $bootText) { Stop-Flash "could not read the partition sizes (userdata '$udText', boot '$bootText')" }
$userdataSize = [Convert]::ToUInt64($udText, 16)       # "0x3499DBF000": base 16 accepts the 0x prefix
$bootSize = [Convert]::ToUInt64($bootText, 16)
Write-Host ("device {0}: raphael, unlocked, userdata {1:N0} B, boot {2:N0} B" -f ($lines[0] -split '\s+')[0], $userdataSize, $bootSize)

# ---- the files ----------------------------------------------------------------------------------------------------
$bootLen = (Get-Item -LiteralPath $BootImage).Length
if ([uint64]$bootLen -gt $bootSize) { Stop-Flash "boot image ($bootLen B) is larger than the boot partition" }
Write-Host ("boot image {0}: {1:N0} B, sha256 {2}" -f $BootImage, $bootLen, (Get-FileHash -LiteralPath $BootImage -Algorithm SHA256).Hash)

$order = @()
if (-not $SkipRoot) {
    $orderFile = Join-Path $Pieces 'ORDER.txt'
    if (-not (Test-Path -LiteralPath $orderFile)) { Stop-Flash "no ORDER.txt in $Pieces (run split_for_abl.py)" }
    $end = [uint64]0
    foreach ($row in (Get-Content -LiteralPath $orderFile | Where-Object { $_.Trim() })) {
        $f = $row -split '\s+'
        $path = Join-Path $Pieces $f[0]
        if (-not (Test-Path -LiteralPath $path)) { Stop-Flash "missing piece $($f[0])" }
        if ((Get-Item -LiteralPath $path).Length -ne [int64]$f[3]) { Stop-Flash "$($f[0]) size differs from ORDER.txt" }
        $h = Read-SimgHeader $path
        if (-not $h) { Stop-Flash "$($f[0]) is not a sparse image" }
        if ([uint64]$f[1] -ne $end) { Stop-Flash "$($f[0]) starts at block $($f[1]), expected $end" }
        $end = [uint64]$f[2]
        $order += @{ Name = $f[0]; Path = $path; BlockSize = $h.BlockSize }
    }
    if ($order.Count -eq 0) { Stop-Flash "ORDER.txt lists no pieces" }
    $rootBytes = $end * [uint64]$order[0].BlockSize
    if ($rootBytes -gt $userdataSize) { Stop-Flash ("root ({0:N0} B) does not fit userdata ({1:N0} B)" -f $rootBytes, $userdataSize) }
    Write-Host ("root: {0} pieces, {1:N0} B ({2:N2} GiB) of {3:N2} GiB userdata" -f $order.Count, $rootBytes, ($rootBytes / 1GB), ($userdataSize / 1GB))
}

# ---- confirm ------------------------------------------------------------------------------------------------------
$plan = @()
if (-not $SkipRoot) { $plan += 'OVERWRITE ALL OF userdata with the iOS root' }
if ($Persistent) { $plan += 'WRITE the boot partition (the phone then boots iOS by itself)' } else { $plan += 'RAM-boot the boot image once (nothing written to boot)' }
Write-Host ''
$plan | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow }
if (-not $Yes) {
    $answer = Read-Host 'Type ERASE to go ahead'
    if ($answer -ne 'ERASE') { Stop-Flash 'cancelled, nothing written' }
}

# ---- flash --------------------------------------------------------------------------------------------------------
if (-not $SkipRoot) {
    # descending: each piece seeks to its start with a leading DONT_CARE chunk (scripts/split_for_abl.py)
    # -u: older fastboot clients (platform-tools 27.x, seen on raphael 2026-12-13) ERASE the whole partition before
    # every flash when its partition-type is ext4/f2fs, which wipes the pieces already written. -u turns that off;
    # any "erasing" line in the output still stops the run.
    for ($i = $order.Count - 1; $i -ge 0; $i--) {
        $p = $order[$i]
        Write-Host "flash userdata $($p.Name)"
        $r = Invoke-Fastboot @('-u', 'flash', 'userdata', $p.Path)
        Write-Host $r.Text
        if ($r.Text -match "(?i)erasing 'userdata'") { Stop-Flash "fastboot erased userdata before $($p.Name): the pieces cannot work this way, stop" }
        if ($r.Code -ne 0 -or $r.Text -notmatch '(?m)^finished') { Stop-Flash "fastboot flash userdata $($p.Name) failed ($($r.Code)): stop here, the root is incomplete" }
    }
}
if ($Persistent) {
    & $Fastboot flash boot $BootImage
    if ($LASTEXITCODE -ne 0) { Stop-Flash "fastboot flash boot failed ($LASTEXITCODE)" }
    & $Fastboot reboot
} else {
    & $Fastboot boot $BootImage
    if ($LASTEXITCODE -ne 0) { Stop-Flash "fastboot boot failed ($LASTEXITCODE)" }
}
Write-Host 'done' -ForegroundColor Green
