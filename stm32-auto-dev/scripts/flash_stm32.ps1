<#
.SYNOPSIS
  Flash an STM32 via ST-LINK with optional device-ID guard, UID capture, verify, retry
  and a JSONL trace log.

.DESCRIPTION
  Supports two back-ends (auto-picked, CubeProgrammer preferred):
    * STM32CubeProgrammer CLI  (STM32_Programmer_CLI.exe)   - current ST tool
        -c port=SWD mode=UR  -w <hex> -v  -rst
    * ST-LINK Utility CLI      (ST-LINK_CLI.exe)            - legacy, discontinued by ST
        -C  -P <hex>  -V  -Rst
  "connect under reset" is used so a board running a bad image can still be reached.

  Device ID: DBGMCU_IDCODE low 12 bits (0xE0042000 on Cortex-M3/M4/M7 parts,
  0x40015800 on most Cortex-M0/M0+ parts). Guard is active only when -ExpectDev
  (or config flash.expect_dev_id) is given, e.g. 0x413 for STM32F405/407.

.EXAMPLE
  .\flash_stm32.ps1 -HexPath D:\work\blink\MDK-ARM\blink\blink.hex
  .\flash_stm32.ps1 -HexPath ...\blink.hex -ExpectDev 0x413
  .\flash_stm32.ps1 -HexPath ...\blink.hex -DryRun     # print commands only, touch no hardware
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$HexPath,
    [ValidateSet('auto', 'programmer', 'stlink')][string]$Tool = '',
    [string]$CliPath   = '',
    [string]$ExpectDev = '',
    [string]$ProjectRoot = '',
    [int]$Retries      = 0,
    [string]$LogPath   = '',
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
function Info($m) { Write-Host "[flash] $m" }

if (-not (Test-Path $HexPath)) { throw "hex not found: $HexPath" }
$hex = (Resolve-Path $HexPath).Path
if (-not $ProjectRoot) {
    # <root>\MDK-ARM\<name>\<name>.hex  or  <root>\build\Debug\<name>.hex  ->  <root>
    $guess = Split-Path (Split-Path (Split-Path $hex -Parent) -Parent) -Parent
    if ($guess -and ((Test-Path (Join-Path $guess 'MDK-ARM')) -or (Test-Path (Join-Path $guess 'CMakeLists.txt')))) { $ProjectRoot = $guess }
}
$cfg = Get-AutoConfig $ProjectRoot
$fc  = $cfg.flash
if (-not $Tool)      { $Tool = if ($fc.tool) { $fc.tool } else { 'auto' } }
if (-not $ExpectDev) { $ExpectDev = "$($fc.expect_dev_id)" }
if (-not $Retries)   { $Retries = if ($fc.retries) { [int]$fc.retries } else { 3 } }
if (-not $LogPath)   {
    $wd = if ($ProjectRoot) { Get-WorkDir $cfg $ProjectRoot } else { Join-Path $env:TEMP 'stm32-auto-dev' }
    New-Item -ItemType Directory -Force -Path $wd | Out-Null
    $LogPath = Join-Path $wd 'flash_log.jsonl'
}

# ---- pick back-end
$kind = ''
if ($CliPath) {
    $kind = if ((Split-Path $CliPath -Leaf) -like 'ST-LINK_CLI*') { 'stlink' } else { 'programmer' }
} else {
    $order = switch ($Tool) { 'programmer' { @('programmer') } 'stlink' { @('stlink') } default { @('programmer', 'stlink') } }
    foreach ($k in $order) {
        $p = Resolve-Tool $k '' $cfg
        if ($p -and (Test-Path $p)) { $CliPath = $p; $kind = $k; break }
    }
}
if (-not $CliPath -or -not (Test-Path $CliPath)) {
    throw 'No flasher found. Install STM32CubeProgrammer (or ST-LINK Utility), or set programmer_cli / stlink_cli in config.json (run doctor.ps1).'
}
Info "tool: $kind  ($CliPath)"

function Get-Args([string]$op, [string]$a1 = '', [string]$a2 = '') {
    if ($kind -eq 'programmer') {
        $conn = @('-c', 'port=SWD', 'mode=UR')
        switch ($op) {
            'read'    { return $conn + @('-r32', $a1, $a2) }
            'program' { return $conn + @('-w', "`"$a1`"", '-v', '-rst') }
        }
    } else {
        switch ($op) {
            'read'    { return @('-C', '-R32', $a1, $a2) }
            'program' { return @('-C', '-P', "`"$a1`"", '-V', '-Rst') }
        }
    }
}

$outFile = Join-Path $env:TEMP 'stm32_flash_out.txt'
$errFile = Join-Path $env:TEMP 'stm32_flash_err.txt'
function Invoke-Cli([string[]]$cliArgs, [int]$timeoutSec = 60) {
    if ($DryRun) { Info ("DRYRUN: `"$CliPath`" " + ($cliArgs -join ' ')); return @{ code = 0; out = '' } }
    $p = Start-Process -FilePath $CliPath -ArgumentList $cliArgs -PassThru -NoNewWindow `
         -RedirectStandardOutput $outFile -RedirectStandardError $errFile
    if (-not $p.WaitForExit($timeoutSec * 1000)) { $p.Kill(); return @{ code = -1; out = 'timeout' } }
    $out = (Get-Content $outFile -Raw -ErrorAction SilentlyContinue) + (Get-Content $errFile -Raw -ErrorAction SilentlyContinue)
    return @{ code = $p.ExitCode; out = "$out" }
}

# Parses "0xADDR : WORD [WORD ...]" lines (both CLIs) and returns the 32-bit words in order.
function Get-Words([string]$text) {
    $words = @()
    foreach ($line in ($text -split "`r?`n")) {
        $m = [regex]::Match($line, '^\s*0x[0-9A-Fa-f]{8}\s*:\s*(.+)$')
        if ($m.Success) {
            foreach ($w in [regex]::Matches($m.Groups[1].Value, '\b[0-9A-Fa-f]{8}\b')) { $words += $w.Value.ToUpper() }
        }
    }
    return $words
}

function Read-Words([string]$addr, [int]$n) {
    $r = Invoke-Cli (Get-Args 'read' $addr "$n")
    if ($r.code -ne 0) { return @() }
    return @(Get-Words $r.out)
}

# 96-bit UID base address by device ID (subset; extend as needed)
$uidMap = @{}
foreach ($d in 0x413, 0x419, 0x421, 0x423, 0x431, 0x433, 0x434, 0x441, 0x458, 0x463) { $uidMap[$d] = '0x1FFF7A10' }  # F4
foreach ($d in 0x410, 0x412, 0x414, 0x418, 0x420, 0x428, 0x430) { $uidMap[$d] = '0x1FFFF7E8' }                       # F1
foreach ($d in 0x449, 0x451, 0x452) { $uidMap[$d] = '0x1FF0F420' }                                                  # F7

$rec = [ordered]@{
    ts = (Get-Date).ToString('s'); hex = (Split-Path $hex -Leaf)
    sha = (Get-FileHash $hex -Algorithm SHA256).Hash.Substring(0, 16)
    tool = $kind; dev = $null; uid = $null; ok = $false; tries = 0; err = ''
}

$devAddr = if ($fc.dev_id_addr) { $fc.dev_id_addr } else { '0xE0042000' }
$devWords = @(Read-Words $devAddr 1)
$dev = if ($devWords.Count) { [Convert]::ToInt32($devWords[0], 16) -band 0xFFF } else { $null }
$rec.dev = if ($null -ne $dev) { ('0x{0:X3}' -f $dev) } else { 'unknown' }

$expect = $null
if ($ExpectDev) { $expect = [Convert]::ToInt32(($ExpectDev -replace '^0x', ''), 16) }

if ($null -ne $expect -and $null -ne $dev -and $dev -ne $expect -and -not $DryRun) {
    $rec.err = ('Device ID mismatch: got 0x{0:X3}, expect 0x{1:X3}' -f $dev, $expect)
} else {
    for ($i = 1; $i -le $Retries; $i++) {
        $rec.tries = $i
        Info "program attempt $i ..."
        $r = Invoke-Cli (Get-Args 'program' $hex) 180
        if ($r.code -eq 0) {
            $rec.ok = $true; $rec.err = ''
            $uidAddr = if ($fc.uid_addr) { $fc.uid_addr } elseif ($null -ne $dev -and $uidMap.ContainsKey($dev)) { $uidMap[$dev] } else { '' }
            if ($uidAddr) {
                $u = @(Read-Words $uidAddr 3)
                if ($u.Count -ge 3) { $rec.uid = ($u[0..2] -join '') }
            }
            break
        }
        $rec.err = $r.out.Trim()
        Start-Sleep -Milliseconds 500
    }
}

if (-not $DryRun) { ($rec | ConvertTo-Json -Compress) | Add-Content -Path $LogPath -Encoding utf8 }

if ($DryRun) { Info "DRYRUN finished, nothing was flashed"; exit 0 }
if ($rec.ok) { Info ("PASS  dev=" + $rec.dev + "  uid=" + $rec.uid + "  sha256:" + $rec.sha) }
else {
    $tail = ($rec.err -split "`r?`n" | Where-Object { $_ } | Select-Object -Last 6) -join "`n"
    Info ("FAIL  " + $tail); exit 1
}
