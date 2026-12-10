<#
.SYNOPSIS
  Environment check for stm32-auto-dev: finds CubeMX / Keil UV4 / flasher / Python + pyserial / COM ports.

.EXAMPLE
  .\doctor.ps1                         # show what was found and from where
  .\doctor.ps1 -WriteConfig            # write detected paths into <skill root>\config.json
  .\doctor.ps1 -ProjectRoot D:\work\blink
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = '',
    [switch]$WriteConfig
)
$ErrorActionPreference = 'Continue'
. (Join-Path $PSScriptRoot 'common.ps1')

$cfg = Get-AutoConfig $ProjectRoot
$rows = @()
$found = @{}
foreach ($t in @(
        @{ id = 'cubemx';     label = 'STM32CubeMX';               need = $true },
        @{ id = 'uv4';        label = 'Keil MDK UV4';              need = $true },
        @{ id = 'programmer'; label = 'STM32CubeProgrammer CLI';   need = $false },
        @{ id = 'stlink';     label = 'ST-LINK Utility CLI (old)'; need = $false })) {
    $r = Resolve-ToolInfo $t.id '' $cfg
    $ok = $r.path -and (Test-Path $r.path)
    if ($ok) { $found[$t.id] = $r.path }
    $state = if ($ok) { 'OK' } elseif ($r.path) { 'MISSING' } else { '--' }
    $rows += [pscustomobject]@{ Tool = $t.label; State = $state; From = $r.source; Path = $r.path }
}
$rows | Format-Table -AutoSize | Out-String -Width 200 | Write-Host

if ($found['cubemx']) {
    $java = Join-Path (Split-Path $found['cubemx'] -Parent) 'jre\bin\java.exe'
    Write-Host ("CubeMX bundled JRE : " + $(if (Test-Path $java) { 'OK' } else { "MISSING ($java)" }))
}
if ($found['uv4']) {
    $armDir = Join-Path (Split-Path (Split-Path $found['uv4'] -Parent) -Parent) 'ARM'
    $ac5 = Test-Path (Join-Path $armDir 'ARMCC\bin\armcc.exe')
    $ac6 = Test-Path (Join-Path $armDir 'ARMCLANG\bin\armclang.exe')
    Write-Host ("Keil compilers     : AC5(armcc)=" + $ac5 + "  AC6(armclang)=" + $ac6)
}
if (-not ($found['programmer'] -or $found['stlink'])) { Write-Host 'Flasher            : none found (need STM32CubeProgrammer or ST-LINK Utility)' }

$py = Get-Command python -ErrorAction SilentlyContinue
if ($py) {
    $v = & python -c "import sys;print(sys.version.split()[0])" 2>$null
    $ps = & python -c "import serial;print(serial.__version__)" 2>$null
    Write-Host ("Python             : $v  pyserial=" + $(if ($ps) { $ps } else { 'NOT INSTALLED (pip install pyserial)' }))
} else { Write-Host 'Python             : not on PATH' }

$ports = Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '\(COM\d+\)' }
if ($ports) {
    Write-Host 'COM ports:'
    $ports | ForEach-Object { Write-Host ('  ' + $_.Name) }
} else { Write-Host 'COM ports          : none' }

if ($WriteConfig) {
    $path = Join-Path $script:SkillRoot 'config.json'
    $cur = Read-JsonFile $path
    if (-not $cur) { $cur = Read-JsonFile (Join-Path $script:SkillRoot 'config.example.json') }
    if (-not $cur) { $cur = Get-DefaultConfig }
    if ($found['cubemx'])     { $cur['cubemx_exe']     = $found['cubemx'] }
    if ($found['uv4'])        { $cur['uv4_exe']        = $found['uv4'] }
    if ($found['programmer']) { $cur['programmer_cli'] = $found['programmer'] }
    if ($found['stlink'])     { $cur['stlink_cli']     = $found['stlink'] }
    Write-Utf8NoBom $path ($cur | ConvertTo-Json -Depth 6)
    Write-Host "config written: $path"
}
