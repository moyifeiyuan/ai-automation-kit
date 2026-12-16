# common.ps1 - shared helpers for stm32-auto-dev (dot-source this file).
#
# Tool path resolution order (first hit wins):
#   1. explicit script parameter
#   2. environment variable (STM32_CUBEMX / KEIL_UV4 / STM32_PROGRAMMER_CLI / STLINK_CLI /
#                            ARM_NONE_EABI_GCC / STM32_CMAKE / STM32_NINJA)
#   3. config: <ProjectRoot>\stm32auto.json  overrides  <skill root>\config.json
#   4. auto-detect (registry / uninstall entries / default install dirs / PATH)

$script:SkillRoot = Split-Path -Parent $PSScriptRoot

function ConvertTo-Hashtable($obj) {
    if ($null -eq $obj) { return $null }
    if ($obj -is [System.Collections.IDictionary]) { return $obj }
    if ($obj -is [System.Management.Automation.PSCustomObject]) {
        $h = @{}
        foreach ($p in $obj.PSObject.Properties) { $h[$p.Name] = ConvertTo-Hashtable $p.Value }
        return $h
    }
    if ($obj -is [System.Array]) { return @($obj | ForEach-Object { ConvertTo-Hashtable $_ }) }
    return $obj
}

function Merge-Hashtable([hashtable]$base, [hashtable]$over) {
    $r = @{}
    foreach ($k in $base.Keys) { $r[$k] = $base[$k] }
    if ($over) {
        foreach ($k in $over.Keys) {
            if ($k -like '_*') { continue }   # "_comment" keys etc.
            if ($r[$k] -is [hashtable] -and $over[$k] -is [hashtable]) { $r[$k] = Merge-Hashtable $r[$k] $over[$k] }
            else { $r[$k] = $over[$k] }
        }
    }
    return $r
}

function Read-JsonFile([string]$path) {
    if (-not $path -or -not (Test-Path $path)) { return $null }
    $raw = [IO.File]::ReadAllText($path, [Text.Encoding]::UTF8)
    return ConvertTo-Hashtable ($raw | ConvertFrom-Json)
}

function Get-DefaultConfig {
    return @{
        cubemx_exe     = ''
        uv4_exe        = ''
        programmer_cli = ''
        stlink_cli     = ''
        gcc_exe        = ''
        cmake_exe      = ''
        ninja_exe      = ''
        toolchain      = 'keil'
        build_type     = 'Debug'
        work_dir       = ''
        keep_snapshots = 5
        build_timeout_sec = 300
        patch = @{
            hal_modules    = @()
            user_dirs      = @('app', 'BSP')
            extra_includes = @()
            extra_libs     = @()
            force_compiler = ''
        }
        flash = @{
            tool          = 'auto'
            expect_dev_id = ''
            dev_id_addr   = '0xE0042000'
            uid_addr      = ''
            retries       = 3
        }
        serial = @{
            port = 'auto'
            baud = 115200
        }
    }
}

function Get-AutoConfig([string]$ProjectRoot = '') {
    $cfg = Get-DefaultConfig
    $cfg = Merge-Hashtable $cfg (Read-JsonFile (Join-Path $script:SkillRoot 'config.json'))
    if ($ProjectRoot) { $cfg = Merge-Hashtable $cfg (Read-JsonFile (Join-Path $ProjectRoot 'stm32auto.json')) }
    return $cfg
}

function Expand-PathValue([string]$p) {
    if (-not $p) { return '' }
    return [Environment]::ExpandEnvironmentVariables($p)
}

function Find-UninstallLocation([string]$namePattern) {
    $keys = @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    foreach ($k in $keys) {
        $items = Get-ItemProperty $k -ErrorAction SilentlyContinue |
                 Where-Object { $_.DisplayName -like $namePattern -and $_.InstallLocation }
        foreach ($i in $items) { $i.InstallLocation.TrimEnd('\') }
    }
}

# Expand a wildcard path, newest version folder first (e.g. C:\ST\STM32CubeCLT_*\...).
function Expand-Glob([string]$pattern) {
    @(Get-Item -Path $pattern -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object { $_.FullName })
}

function Find-OnPath([string]$exe) {
    $cmd = Get-Command $exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
}

# STM32CubeCLT = ST's command-line bundle: GCC + CMake + Ninja + CubeProgrammer in one installer.
function Get-CubeCltRoots {
    $roots = @()
    foreach ($loc in (Find-UninstallLocation 'STM32CubeCLT*')) { $roots += $loc }
    foreach ($d in 'C:\ST', "$env:ProgramFiles\STMicroelectronics", 'D:\ST') { $roots += (Expand-Glob "$d\STM32CubeCLT*") }
    return $roots
}

function Get-ToolCandidates([string]$tool) {
    $pf   = $env:ProgramFiles
    $pf86 = ${env:ProgramFiles(x86)}
    $c = @()
    switch ($tool) {
        'gcc' {
            $c += Find-OnPath 'arm-none-eabi-gcc.exe'
            foreach ($r in (Get-CubeCltRoots)) { $c += "$r\GNU-tools-for-STM32\bin\arm-none-eabi-gcc.exe" }
            foreach ($d in $pf86, $pf) { if ($d) { $c += (Expand-Glob "$d\Arm GNU Toolchain arm-none-eabi\*\bin\arm-none-eabi-gcc.exe") } }
            $c += (Expand-Glob "$pf86\GNU Arm Embedded Toolchain\*\bin\arm-none-eabi-gcc.exe")
        }
        'cmake' {
            $c += Find-OnPath 'cmake.exe'
            foreach ($r in (Get-CubeCltRoots)) { $c += "$r\CMake\bin\cmake.exe" }
            $c += "$pf\CMake\bin\cmake.exe"
        }
        'ninja' {
            $c += Find-OnPath 'ninja.exe'
            foreach ($r in (Get-CubeCltRoots)) { $c += "$r\Ninja\bin\ninja.exe" }
        }
        'cubemx' {
            foreach ($loc in (Find-UninstallLocation 'STM32CubeMX*')) { $c += (Join-Path $loc 'STM32CubeMX.exe') }
            $c += "$pf\STMicroelectronics\STM32Cube\STM32CubeMX\STM32CubeMX.exe"
            if ($pf86) { $c += "$pf86\STMicroelectronics\STM32Cube\STM32CubeMX\STM32CubeMX.exe" }
        }
        'uv4' {
            foreach ($rk in 'HKLM:\SOFTWARE\WOW6432Node\Keil\Products\MDK', 'HKLM:\SOFTWARE\Keil\Products\MDK') {
                $p = (Get-ItemProperty $rk -ErrorAction SilentlyContinue).Path
                if ($p) { $c += (Join-Path (Split-Path $p.TrimEnd('\') -Parent) 'UV4\UV4.exe') }
            }
            foreach ($loc in (Find-UninstallLocation '*Keil*')) { $c += (Join-Path $loc 'UV4\UV4.exe') }
            $c += 'C:\Keil_v5\UV4\UV4.exe', 'C:\Keil\UV4\UV4.exe'
        }
        'programmer' {
            foreach ($loc in (Find-UninstallLocation 'STM32CubeProgrammer*')) { $c += (Join-Path $loc 'bin\STM32_Programmer_CLI.exe') }
            $c += "$pf\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe"
            if ($pf86) { $c += "$pf86\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe" }
            foreach ($r in (Get-CubeCltRoots)) { $c += "$r\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe" }
            $cmd = Get-Command STM32_Programmer_CLI.exe -ErrorAction SilentlyContinue
            if ($cmd) { $c += $cmd.Source }
        }
        'stlink' {
            if ($pf86) { $c += "$pf86\STMicroelectronics\STM32 ST-LINK Utility\ST-LINK Utility\ST-LINK_CLI.exe" }
            $c += "$pf\STMicroelectronics\STM32 ST-LINK Utility\ST-LINK Utility\ST-LINK_CLI.exe"
            $cmd = Get-Command ST-LINK_CLI.exe -ErrorAction SilentlyContinue
            if ($cmd) { $c += $cmd.Source }
        }
    }
    return $c
}

$script:ToolMap = @{
    cubemx     = @{ env = 'STM32_CUBEMX';         key = 'cubemx_exe' }
    uv4        = @{ env = 'KEIL_UV4';             key = 'uv4_exe' }
    programmer = @{ env = 'STM32_PROGRAMMER_CLI'; key = 'programmer_cli' }
    stlink     = @{ env = 'STLINK_CLI';           key = 'stlink_cli' }
    gcc        = @{ env = 'ARM_NONE_EABI_GCC';    key = 'gcc_exe' }
    cmake      = @{ env = 'STM32_CMAKE';          key = 'cmake_exe' }
    ninja      = @{ env = 'STM32_NINJA';          key = 'ninja_exe' }
}

# 'keil' (MDK-ARM, UV4) or 'gcc' (CubeMX CMake project + arm-none-eabi-gcc + Ninja).
# Accepts the CubeMX names too: 'MDK-ARM V5' -> keil, 'CMake' -> gcc.
function Get-ToolchainKind([string]$v) {
    switch -regex ("$v".Trim()) {
        '^(gcc|cmake|arm-none-eabi.*)$' { return 'gcc' }
        '^(keil|mdk.*)$'                { return 'keil' }
        '^$'                            { return '' }
        default { throw "unknown toolchain '$v' (use keil or gcc)" }
    }
}

# Returns @{ path = '...'; source = 'param|env|config|auto|' }
function Resolve-ToolInfo([string]$tool, [string]$explicit, [hashtable]$cfg) {
    $m = $script:ToolMap[$tool]
    if ($explicit) { return @{ path = (Expand-PathValue $explicit); source = 'param' } }
    $e = [Environment]::GetEnvironmentVariable($m.env)
    if ($e) { return @{ path = (Expand-PathValue $e); source = "env:$($m.env)" } }
    $v = $cfg[$m.key]
    if ($v) { return @{ path = (Expand-PathValue $v); source = 'config' } }
    foreach ($p in (Get-ToolCandidates $tool)) {
        if ($p -and (Test-Path $p)) { return @{ path = $p; source = 'auto' } }
    }
    return @{ path = ''; source = '' }
}

function Resolve-Tool([string]$tool, [string]$explicit, [hashtable]$cfg) {
    return (Resolve-ToolInfo $tool $explicit $cfg).path
}

function Get-WorkDir([hashtable]$cfg, [string]$ProjectRoot) {
    if ($cfg.work_dir) { return (Expand-PathValue $cfg.work_dir) }
    return (Join-Path $ProjectRoot '.stm32auto')
}

function Write-Utf8NoBom([string]$path, [string]$text) {
    [IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
}
