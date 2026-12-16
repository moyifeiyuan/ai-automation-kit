<#
.SYNOPSIS
  One-shot pipeline: snapshot -> CubeMX headless generate -> ioc diff -> patch -> build
  (Keil UV4, or CMake + Ninja + arm-none-eabi-gcc).

.DESCRIPTION
  CubeMX regeneration wipes things that live outside USER CODE sections:
    1) HAL module switches in Core/Inc/stm32xxxx_hal_conf.h (if you enabled some by hand)
    2) Keil: uvprojx extra HAL sources, your own source groups (app/, BSP/ ...), include paths, libs
       GCC : cmake/stm32cubemx/CMakeLists.txt is rewritten; the top CMakeLists.txt is generated once.
             This script writes cmake/stm32auto.cmake (user dirs, extra HAL sources, includes, libs)
             and adds one include() line to the top CMakeLists.txt.
  This script snapshots first, re-applies them idempotently (driven by config "patch" section),
  reports which .ioc keys CubeMX silently dropped/changed, then builds and prints the hex
  size + SHA-256 so you can tell whether the firmware really changed.

  Tool paths: see common.ps1 (param > env > config.json/stm32auto.json > auto-detect).

.PARAMETER ProjectRoot
  Project root containing the .ioc, Core\ and MDK-ARM\ (or CMakeLists.txt). Defaults to the current directory.

.PARAMETER Toolchain
  keil | gcc. Default: whatever the project already has (MDK-ARM\ or CMakeLists.txt);
  if it has both or neither, config "toolchain". Pass it explicitly to switch a project over.

.PARAMETER BuildType
  GCC only: CMake preset, Debug (default, config build_type) or Release.

.PARAMETER Generate
  Re-run CubeMX headless generation first, then patch, then build.

.PARAMETER NoBuild
  Patch only, skip the Keil build.

.PARAMETER Restore
  Restore Core\ + .uvprojx + .ioc from a snapshot ('latest' or a snapshot folder name), then exit.

.EXAMPLE
  .\mx_build.ps1 -ProjectRoot D:\work\blink -Generate
  .\mx_build.ps1 -ProjectRoot D:\work\blink -Generate -Toolchain gcc   # no Keil needed
  .\mx_build.ps1 -ProjectRoot D:\work\blink              # patch + build only
  .\mx_build.ps1 -ProjectRoot D:\work\blink -Restore latest
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = '',
    [string]$CubeMxExe   = '',
    [string]$Uv4Exe      = '',
    [string]$WorkDir     = '',
    [string]$Restore     = '',
    [string]$Toolchain   = '',
    [string]$BuildType   = '',
    [switch]$Generate,
    [switch]$NoBuild
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
function Info($m) { Write-Host "[mx] $m" }

if (-not $ProjectRoot) { $ProjectRoot = (Get-Location).Path }
$ProjectRoot = (Resolve-Path $ProjectRoot).Path
$cfg   = Get-AutoConfig $ProjectRoot
$patch = $cfg.patch
if (-not $WorkDir) { $WorkDir = Get-WorkDir $cfg $ProjectRoot }

$mdkDir  = Join-Path $ProjectRoot 'MDK-ARM'
$iocFile = Get-ChildItem $ProjectRoot -Filter *.ioc -ErrorAction SilentlyContinue | Select-Object -First 1
$ioc     = if ($iocFile) { $iocFile.FullName } else { '' }
$uvprojxFile = Get-ChildItem $mdkDir -Filter *.uvprojx -ErrorAction SilentlyContinue | Select-Object -First 1
$uvprojx = if ($uvprojxFile) { $uvprojxFile.FullName } else { '' }
$cmakeTop = Join-Path $ProjectRoot 'CMakeLists.txt'

$kind = Get-ToolchainKind $Toolchain
if (-not $kind) {
    $hasKeil = [bool]$uvprojx; $hasGcc = Test-Path $cmakeTop
    if ($hasKeil -and -not $hasGcc) { $kind = 'keil' }
    elseif ($hasGcc -and -not $hasKeil) { $kind = 'gcc' }
    else { $kind = Get-ToolchainKind $cfg.toolchain }
    if (-not $kind) { $kind = 'keil' }
}
if (-not $BuildType) { $BuildType = if ($cfg.build_type) { "$($cfg.build_type)" } else { 'Debug' } }
Info "toolchain: $kind"

if ($kind -eq 'keil' -and $uvprojx) { $name = [IO.Path]::GetFileNameWithoutExtension($uvprojx) }
elseif ($ioc) { $name = [IO.Path]::GetFileNameWithoutExtension($ioc) }
elseif ($uvprojx) { $name = [IO.Path]::GetFileNameWithoutExtension($uvprojx) }
elseif ((Test-Path $cmakeTop) -and ([IO.File]::ReadAllText($cmakeTop) -match 'set\(CMAKE_PROJECT_NAME\s+([^\s\)]+)')) { $name = $Matches[1] }
else { throw "No .ioc, MDK-ARM\*.uvprojx or CMakeLists.txt found under: $ProjectRoot" }

$snapRoot = Join-Path $WorkDir 'snapshots'
New-Item -ItemType Directory -Force -Path $WorkDir, $snapRoot | Out-Null
$keep = [int]$cfg.keep_snapshots

function Copy-Tree([string]$src, [string]$dst) {
    robocopy $src $dst /E /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($LASTEXITCODE): $src -> $dst" }
    $global:LASTEXITCODE = 0
}

# ---------------------------------------------------------------- 0. Snapshot / restore
function New-Snapshot {
    $ts  = Get-Date -Format 'yyyyMMdd_HHmmss'
    $dir = Join-Path $snapRoot $ts
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $core = Join-Path $ProjectRoot 'Core'
    if (Test-Path $core) { Copy-Tree $core (Join-Path $dir 'Core') }
    if ($uvprojx) { Copy-Item $uvprojx (Join-Path $dir (Split-Path $uvprojx -Leaf)) -Force }
    if ($ioc)     { Copy-Item $ioc (Join-Path $dir (Split-Path $ioc -Leaf)) -Force }
    if (Test-Path $cmakeTop) { Copy-Item $cmakeTop (Join-Path $dir 'CMakeLists.txt') -Force }
    $all = Get-ChildItem $snapRoot -Directory | Sort-Object Name -Descending
    if ($all.Count -gt $keep) {
        $all | Select-Object -Skip $keep | ForEach-Object { Remove-Item $_.FullName -Recurse -Force }
    }
    Info "snapshot: $dir"
    return $dir
}

if ($Restore) {
    $all = Get-ChildItem $snapRoot -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending
    $target = if ($Restore -eq 'latest') { $all | Select-Object -First 1 } else { $all | Where-Object { $_.Name -eq $Restore } | Select-Object -First 1 }
    if (-not $target) { throw "snapshot not found: $Restore (in $snapRoot)" }
    $sc = Join-Path $target.FullName 'Core'
    if (Test-Path $sc) { Copy-Tree $sc (Join-Path $ProjectRoot 'Core') }
    if ($uvprojx) { Get-ChildItem $target.FullName -Filter *.uvprojx | ForEach-Object { Copy-Item $_.FullName $uvprojx -Force } }
    if ($ioc)     { Get-ChildItem $target.FullName -Filter *.ioc     | ForEach-Object { Copy-Item $_.FullName $ioc -Force } }
    $sl = Join-Path $target.FullName 'CMakeLists.txt'
    if (Test-Path $sl) { Copy-Item $sl $cmakeTop -Force }
    Info ("restored from: " + $target.Name)
    exit 0
}

# ---------------------------------------------------------------- 1. CubeMX generate
function Read-Ioc([string]$path) {
    $h = @{}
    foreach ($line in [IO.File]::ReadAllLines($path)) {
        if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
        $kv = $line -split '=', 2
        $h[$kv[0].Trim()] = $kv[1]
    }
    return $h
}

if ($Generate) {
    if (-not $ioc) { throw ".ioc not found under: $ProjectRoot" }
    $CubeMxExe = Resolve-Tool 'cubemx' $CubeMxExe $cfg
    if (-not $CubeMxExe -or -not (Test-Path $CubeMxExe)) {
        throw 'STM32CubeMX.exe not found. Set cubemx_exe in config.json or env STM32_CUBEMX (run doctor.ps1).'
    }
    $java = Join-Path (Split-Path $CubeMxExe -Parent) 'jre\bin\java.exe'
    if (-not (Test-Path $java)) { throw "CubeMX bundled JRE not found: $java" }

    $snap = New-Snapshot

    # CubeMX always generates into "<project path>\<project name>\".
    # Generate in staging, but pre-seed Core so USER CODE sections survive.
    $genRoot = Join-Path $WorkDir 'regen'
    $genProj = Join-Path $genRoot $name
    Remove-Item $genRoot -Recurse -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path (Join-Path $genProj 'Core') | Out-Null
    $core = Join-Path $ProjectRoot 'Core'
    if (Test-Path $core) { Copy-Tree $core (Join-Path $genProj 'Core') }

    # CubeMX CLI toolchain names: "MDK-ARM V5" / "CMake" (CMake needs CubeMX 6.11+)
    $mxToolchain = if ($kind -eq 'gcc') { 'CMake' } elseif ("$($cfg.toolchain)" -match '^MDK') { $cfg.toolchain } else { 'MDK-ARM V5' }
    $script = Join-Path $WorkDir 'mx_gen.txt'
    $lines = @(
        "config load $ioc",
        "project name $name",
        "project toolchain $mxToolchain",
        "project path $genRoot",
        "project generate",
        "exit"
    )
    [IO.File]::WriteAllLines($script, $lines, (New-Object System.Text.UTF8Encoding($false)))
    Info 'CubeMX headless generation ...'
    # Must call the bundled java with -jar: STM32CubeMX.exe is a launch4j wrapper that swallows -q.
    $arg = '-jar "' + $CubeMxExe + '" -q "' + $script + '"'
    $p = Start-Process -FilePath $java -ArgumentList $arg -PassThru -WindowStyle Hidden `
         -RedirectStandardOutput (Join-Path $WorkDir 'mx_gen.log') `
         -RedirectStandardError  (Join-Path $WorkDir 'mx_gen.err')
    if (-not $p.WaitForExit(300000)) { $p.Kill(); throw 'CubeMX generation timed out (300 s)' }

    $genMain = Join-Path $genProj 'Core\Src\main.c'
    if (-not (Test-Path $genMain)) { throw "Generation produced nothing, see $WorkDir\mx_gen.log : $genProj" }

    # --- ioc acceptance diff: what did CubeMX keep vs drop?
    $genIoc = Join-Path $genProj "$name.ioc"
    if (Test-Path $genIoc) {
        $A = Read-Ioc $ioc
        $B = Read-Ioc $genIoc
        $dropped = @($A.Keys | Where-Object { -not $B.ContainsKey($_) } | Sort-Object)
        $changed = @($A.Keys | Where-Object { $B.ContainsKey($_) -and $A[$_] -ne $B[$_] } | Sort-Object)
        $report = Join-Path $WorkDir 'ioc_diff.txt'
        $out = @()
        $dropped | ForEach-Object { $out += "- $_" }
        $changed | ForEach-Object { $out += ("~ " + $_ + " : " + $A[$_] + " -> " + $B[$_]) }
        [IO.File]::WriteAllLines($report, [string[]]$out, (New-Object System.Text.UTF8Encoding($false)))
        if ($dropped.Count -or $changed.Count) {
            Info ("ioc diff: dropped=" + $dropped.Count + " changed=" + $changed.Count + "  (full list: $report)")
            $out | Select-Object -First 16 | ForEach-Object { Write-Host "  $_" }
        } else { Info 'ioc diff: no keys dropped or changed' }
    }

    $dirs = if ($kind -eq 'gcc') { 'Core', 'Drivers', 'Middlewares', 'cmake' } else { 'Core', 'Drivers', 'Middlewares', 'MDK-ARM' }
    foreach ($d in $dirs) {
        $s = Join-Path $genProj $d
        if (Test-Path $s) { Copy-Tree $s (Join-Path $ProjectRoot $d) }
    }
    if ($kind -eq 'gcc') {
        # startup_*.s, *.ld, CMakePresets.json ... CubeMX owns these. The top CMakeLists.txt is
        # "generated only once" by CubeMX's own rule, so never overwrite the user's copy.
        Get-ChildItem $genProj -File | Where-Object { $_.Extension -ne '.ioc' -and $_.Name -ne 'CMakeLists.txt' } |
            ForEach-Object { Copy-Item $_.FullName (Join-Path $ProjectRoot $_.Name) -Force }
        if (-not (Test-Path $cmakeTop)) { Copy-Item (Join-Path $genProj 'CMakeLists.txt') $cmakeTop }
    }
    if (Test-Path $genIoc) { Copy-Item $genIoc $ioc -Force }
    Info ('generated files merged back; rollback: -Restore ' + (Split-Path $snap -Leaf))

    $uvprojxFile = Get-ChildItem $mdkDir -Filter *.uvprojx -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($uvprojxFile) { $uvprojx = $uvprojxFile.FullName }
}

if ($kind -eq 'keil' -and (-not $uvprojx -or -not (Test-Path $uvprojx))) { throw "Keil project not found under: $mdkDir (run with -Generate first)" }
if ($kind -eq 'gcc' -and -not (Test-Path (Join-Path $ProjectRoot 'cmake\stm32cubemx\CMakeLists.txt'))) {
    throw "CubeMX CMake project not found under: $ProjectRoot (run with -Generate -Toolchain gcc first)"
}

# ---------------------------------------------------------------- 2. Enable HAL modules
$halConfFile = Get-ChildItem (Join-Path $ProjectRoot 'Core\Inc') -Filter 'stm32*_hal_conf.h' -ErrorAction SilentlyContinue | Select-Object -First 1
$family = ''   # e.g. stm32f4xx
if ($halConfFile) {
    $family = $halConfFile.Name -replace '_hal_conf\.h$', ''
    $mods = @($patch.hal_modules | Where-Object { $_ })
    if ($mods.Count) {
        $txt = [IO.File]::ReadAllText($halConfFile.FullName)
        $changedMods = @()
        foreach ($m in $mods) {
            $m = $m.ToUpper()
            $off = "/* #define HAL_${m}_MODULE_ENABLED */"
            $offPattern = '/\*\s*#define\s+HAL_' + $m + '_MODULE_ENABLED\s*\*/'
            if ([regex]::IsMatch($txt, $offPattern)) {
                $txt = [regex]::Replace($txt, $offPattern, "#define HAL_${m}_MODULE_ENABLED")
                $changedMods += $m
            }
        }
        if ($changedMods.Count) {
            Write-Utf8NoBom $halConfFile.FullName $txt
            Info ("HAL modules enabled: " + ($changedMods -join ', '))
        } else { Info 'HAL modules already enabled' }
    }
} else { Info 'WARN: Core\Inc\stm32*_hal_conf.h not found' }

# Files CubeMX already owns; copies in user dirs would cause duplicate symbols.
$skip = @('main.c')
if ($family) { $skip += "${family}_it.c", "${family}_hal_msp.c", "system_${family}.c" }
if ($kind -eq 'gcc') { $skip += 'syscalls.c', 'sysmem.c' }   # CubeMX generates these for GCC
function Get-UserSources([string]$dir) {
    @(Get-ChildItem $dir -Recurse -Include *.c, *.s, *.S -File | Where-Object { $skip -notcontains $_.Name } | Sort-Object FullName)
}

# ================================================================ GCC (CMake + Ninja) route
if ($kind -eq 'gcc') {
    # ------------------------------------------------------------ 3g. cmake/stm32auto.cmake
    $mxList = [IO.File]::ReadAllText((Join-Path $ProjectRoot 'cmake\stm32cubemx\CMakeLists.txt'))
    function To-CMakePath([string]$abs) {
        if ($abs.StartsWith($ProjectRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
            return '${CMAKE_SOURCE_DIR}/' + $abs.Substring($ProjectRoot.Length + 1).Replace('\', '/')
        }
        return $abs.Replace('\', '/')
    }
    $srcs = @(); $incs = @(); $libs = @(); $halAdded = @()
    foreach ($d in @($patch.user_dirs | Where-Object { $_ })) {
        $abs = Join-Path $ProjectRoot $d
        if (-not (Test-Path $abs)) { continue }
        $incs += '${CMAKE_SOURCE_DIR}/' + $d.Replace('\', '/')
        $srcs += @(Get-UserSources $abs | ForEach-Object { To-CMakePath $_.FullName })
    }
    if ($family) {
        $drv = Get-ChildItem (Join-Path $ProjectRoot 'Drivers') -Directory -Filter 'STM32*_HAL_Driver' -ErrorAction SilentlyContinue | Select-Object -First 1
        foreach ($m in @($patch.hal_modules | Where-Object { $_ })) {
            $lm = $m.ToLower()
            foreach ($f in @("${family}_hal_$lm.c", "${family}_hal_${lm}_ex.c")) {
                if (-not $drv) { break }
                $abs = Join-Path $drv.FullName "Src\$f"
                if ((Test-Path $abs) -and -not $mxList.Contains("/$f")) { $srcs += (To-CMakePath $abs); $halAdded += $f }
            }
        }
    }
    foreach ($i in @($patch.extra_includes | Where-Object { $_ })) {
        $p = Expand-PathValue $i
        if (-not [IO.Path]::IsPathRooted($p)) { $p = Join-Path $mdkDir $p }   # same base as Keil's ../xxx
        $incs += (To-CMakePath ([IO.Path]::GetFullPath($p)))
    }
    foreach ($l in @($patch.extra_libs | Where-Object { $_ })) {
        $lp = Expand-PathValue $l
        if ($lp -match '\.lib$') { Info "WARN: $lp is a Keil/ARMCC library; GCC needs a .a built for arm-none-eabi" }
        if (Test-Path $lp) { $libs += (To-CMakePath (Resolve-Path $lp).Path) } else { Info "WARN: extra lib not found: $lp" }
    }
    $body = @('# Generated by stm32-auto-dev mx_build.ps1 on every run. Do not edit:',
              '# change config "patch" (user_dirs / hal_modules / extra_includes / extra_libs) instead.', '')
    if ($srcs.Count) { $body += 'target_sources(${CMAKE_PROJECT_NAME} PRIVATE'; $body += ($srcs | ForEach-Object { "    $_" }); $body += ')' }
    if ($incs.Count) { $body += 'target_include_directories(${CMAKE_PROJECT_NAME} PRIVATE'; $body += ($incs | ForEach-Object { "    $_" }); $body += ')' }
    if ($libs.Count) { $body += 'target_link_libraries(${CMAKE_PROJECT_NAME}'; $body += ($libs | ForEach-Object { "    $_" }); $body += ')' }
    $autoCmake = Join-Path $ProjectRoot 'cmake\stm32auto.cmake'
    $newText = ($body -join "`n") + "`n"
    $oldText = if (Test-Path $autoCmake) { [IO.File]::ReadAllText($autoCmake) } else { '' }
    if ($newText -ne $oldText) {
        Write-Utf8NoBom $autoCmake $newText
        Info ("cmake/stm32auto.cmake updated: " + $srcs.Count + " sources, " + $incs.Count + " include dirs, " + $libs.Count + " libs")
        if ($halAdded.Count) { Info ('HAL sources added: ' + ($halAdded -join ', ')) }
    } else { Info 'cmake/stm32auto.cmake unchanged' }

    $top = [IO.File]::ReadAllText($cmakeTop)
    if ($top -notmatch 'stm32auto\.cmake') {
        $hook = 'include(cmake/stm32auto.cmake OPTIONAL)  # stm32-auto-dev: user dirs / extra HAL / libs'
        $m = [regex]::Match($top, '(?m)^\s*add_subdirectory\(\s*cmake/stm32cubemx\s*\)[^\r\n]*')
        if ($m.Success) { $top = $top.Insert($m.Index + $m.Length, "`n`n# stm32-auto-dev`n$hook") }
        else { $top = $top.TrimEnd() + "`n`n# stm32-auto-dev`n$hook`n" }
        Write-Utf8NoBom $cmakeTop $top
        Info 'CMakeLists.txt: include(cmake/stm32auto.cmake) added'
    }

    # ------------------------------------------------------------ 4g. Build
    if (-not $NoBuild) {
        $gcc   = Resolve-Tool 'gcc'   '' $cfg
        $cmake = Resolve-Tool 'cmake' '' $cfg
        $ninja = Resolve-Tool 'ninja' '' $cfg
        foreach ($t in @(@('arm-none-eabi-gcc', $gcc, 'gcc_exe'), @('cmake', $cmake, 'cmake_exe'), @('ninja', $ninja, 'ninja_exe'))) {
            if (-not $t[1] -or -not (Test-Path $t[1])) {
                throw "$($t[0]) not found. Install STM32CubeCLT (has all three) or set $($t[2]) in config.json (run doctor.ps1)."
            }
        }
        # The CubeMX toolchain file calls arm-none-eabi-gcc by bare name, so it must be on PATH.
        $env:PATH = (Split-Path $gcc -Parent) + ';' + (Split-Path $ninja -Parent) + ';' + $env:PATH
        $bdir = Join-Path $ProjectRoot "build\$BuildType"
        $elf  = Join-Path $bdir "$name.elf"
        $hexPath = Join-Path $bdir "$name.hex"
        $tBefore = if (Test-Path $hexPath) { (Get-Item $hexPath).LastWriteTimeUtc } else { [datetime]::MinValue }

        $log = Join-Path $WorkDir 'build.log'
        Remove-Item $log -Force -ErrorAction SilentlyContinue
        Info "CMake configure + build ($BuildType) ..."
        # cmd /c keeps stderr as plain text (PowerShell 5.1 would wrap it in error records).
        # Parentheses: without them the redirect only captures the last command (configure output lost).
        $cmdLine = "(cd /d `"$ProjectRoot`" && `"$cmake`" --preset $BuildType -DCMAKE_MAKE_PROGRAM=`"$($ninja.Replace('\','/'))`" " +
                   "&& `"$cmake`" --build --preset $BuildType)"
        $p = Start-Process cmd.exe -ArgumentList '/c', "`"$cmdLine > `"$log`" 2>&1`"" -PassThru -WindowStyle Hidden
        if (-not $p.WaitForExit([int]$cfg.build_timeout_sec * 1000)) { $p.Kill(); throw 'GCC build timed out' }
        $code = $p.ExitCode
        $text = if (Test-Path $log) { [IO.File]::ReadAllLines($log) } else { @() }

        # file:line:col: error: ...  /  undefined reference  /  region `FLASH' overflowed
        $errLines = @($text | Select-String -Pattern ':\d+:\d+: (fatal )?error:|undefined reference|overflowed by|ld returned|CMake Error|ninja: error' |
                      Select-Object -First 10)
        $warnCount = @($text | Select-String -Pattern ': warning:').Count
        if ($errLines.Count) {
            Write-Host '  --- first errors ---'
            $errLines | ForEach-Object { Write-Host ('  ' + $_.Line.Trim().Replace($ProjectRoot + '\', '').Replace($ProjectRoot.Replace('\', '/') + '/', '')) }
        }
        Write-Host ("  " + $errLines.Count + " Error(s), " + $warnCount + " Warning(s)")
        if ($code -ne 0 -or -not (Test-Path $elf)) {
            if (-not $errLines.Count) { $text | Select-Object -Last 15 | ForEach-Object { Write-Host "  $_" } }
            throw "Build failed (exit $code), see $log"
        }

        $objcopy = Join-Path (Split-Path $gcc -Parent) 'arm-none-eabi-objcopy.exe'
        $size    = Join-Path (Split-Path $gcc -Parent) 'arm-none-eabi-size.exe'
        & $objcopy -O ihex $elf $hexPath
        if ($LASTEXITCODE -ne 0) { throw "objcopy failed: $elf -> $hexPath" }
        $sz = & $size $elf | Select-Object -Last 1
        if ($sz -match '^\s*(\d+)\s+(\d+)\s+(\d+)') {
            $text_, $data_, $bss_ = [int]$Matches[1], [int]$Matches[2], [int]$Matches[3]
            Write-Host ("  Program Size: Flash=" + ($text_ + $data_) + " B  RAM=" + ($data_ + $bss_) + " B  (text=$text_ data=$data_ bss=$bss_)")
        }
        $hex = Get-Item $hexPath
        $sha = (Get-FileHash $hex.FullName -Algorithm SHA256).Hash.Substring(0, 16)
        Info ("HEX: " + $hex.FullName)
        Info ("     " + $hex.Length + " bytes  sha256:" + $sha + "  " + $hex.LastWriteTime)
        if ($text | Select-String -SimpleMatch 'no work to do') {
            Info 'nothing changed since the last build (ninja: no work to do) - same image as before'
        } elseif ((Get-Item $elf).LastWriteTimeUtc -le $tBefore) {
            Info 'WARN: elf was not relinked - this may be an OLD image. Check the build log.'
        }
    }
    Info 'done'
    exit 0
}

# ================================================================ Keil (MDK-ARM) route
# ---------------------------------------------------------------- 3. Patch uvprojx
$xml  = [IO.File]::ReadAllText($uvprojx, [Text.Encoding]::UTF8)
$orig = $xml

function New-FileEntry([string]$fileName, [string]$relPath, [int]$type = 1) {
    "            <File>`r`n              <FileName>$fileName</FileName>`r`n              <FileType>$type</FileType>`r`n              <FilePath>$relPath</FilePath>`r`n            </File>"
}
function Get-FileType([string]$f) {
    switch -regex ($f) { '\.(s|S)$' { 2 } '\.lib$' { 4 } '\.h$' { 5 } default { 1 } }
}

# 3.1 HAL source files for enabled modules (CubeMX only lists modules it configured itself)
if ($family) {
    $drvGroupMatch = [regex]::Match($xml, '<GroupName>Drivers/(STM32\w+_HAL_Driver)</GroupName>')
    if ($drvGroupMatch.Success) {
        $drvName = $drvGroupMatch.Groups[1].Value
        $insert = ''
        $added = @()
        foreach ($m in @($patch.hal_modules | Where-Object { $_ })) {
            $lm = $m.ToLower()
            foreach ($f in @("${family}_hal_$lm.c", "${family}_hal_${lm}_ex.c")) {
                $abs = Join-Path $ProjectRoot "Drivers\$drvName\Src\$f"
                if ((Test-Path $abs) -and -not $xml.Contains("<FileName>$f</FileName>")) {
                    $insert += "`r`n" + (New-FileEntry $f "../Drivers/$drvName/Src/$f")
                    $added += $f
                }
            }
        }
        if ($insert) {
            $gpos  = $drvGroupMatch.Index
            $fpos  = $xml.IndexOf('<Files>', $gpos) + '<Files>'.Length
            $xml   = $xml.Insert($fpos, $insert)
            Info ('HAL sources added: ' + ($added -join ', '))
        }
    }
}

# 3.2 Include paths
$incNeed = @()
foreach ($d in @($patch.user_dirs | Where-Object { $_ })) {
    if (Test-Path (Join-Path $ProjectRoot $d)) { $incNeed += "../$d" }
}
$incNeed += @($patch.extra_includes | Where-Object { $_ })
$x = [regex]::Match($xml, '<IncludePath>([^<]*Drivers/STM32\w+_HAL_Driver/Inc[^<]*)</IncludePath>')
if ($x.Success -and $incNeed.Count) {
    $old = $x.Groups[1].Value
    $have = $old -split ';'
    $missing = @($incNeed | Where-Object { $have -notcontains $_ })
    if ($missing.Count) {
        $new = $old + ';' + ($missing -join ';')
        $xml = $xml.Replace("<IncludePath>$old</IncludePath>", "<IncludePath>$new</IncludePath>")
        Info ('Include paths appended: ' + ($missing -join ';'))
    }
}

# 3.3 user source groups (one group per user dir) + Libraries group; also syncs newly added files
function New-Group([string]$groupName, [string]$entries) {
    "        <Group>`r`n          <GroupName>$groupName</GroupName>`r`n          <Files>`r`n$entries          </Files>`r`n        </Group>`r`n"
}
function Sync-Group([string]$groupName, [object[]]$items) {
    # items: @(@{ name=..; path=..; type=.. }, ...)
    $entries = ''
    $gm = [regex]::Match($script:xml, '<GroupName>' + [regex]::Escape($groupName) + '</GroupName>')
    if (-not $gm.Success) {
        foreach ($it in $items) { $entries += (New-FileEntry $it.name $it.path $it.type) + "`r`n" }
        if (-not $entries) { return }
        $script:xml = $script:xml.Replace('</Groups>', ((New-Group $groupName $entries) + '      </Groups>'))
        Info ("group '$groupName' added (" + @($items).Count + " files)")
        return
    }
    $gEnd = $script:xml.IndexOf('</Group>', $gm.Index)
    $body = $script:xml.Substring($gm.Index, $gEnd - $gm.Index)
    $added = @()
    foreach ($it in $items) {
        if (-not $body.Contains("<FilePath>$($it.path)</FilePath>")) {
            $entries += (New-FileEntry $it.name $it.path $it.type) + "`r`n"
            $added += $it.name
        }
    }
    if (-not $entries) { return }
    $filesClose = $script:xml.IndexOf('</Files>', $gm.Index)
    if ($filesClose -lt 0 -or $filesClose -gt $gEnd) {
        # group exists but has no <Files> block
        $nameEnd = $gm.Index + $gm.Length
        $script:xml = $script:xml.Insert($nameEnd, "`r`n          <Files>`r`n$entries          </Files>")
    } else {
        $lineStart = $script:xml.LastIndexOf("`n", $filesClose) + 1
        $script:xml = $script:xml.Insert($lineStart, $entries)
    }
    Info ("group '$groupName' synced, added: " + ($added -join ', '))
}

$script:xml = $xml
foreach ($d in @($patch.user_dirs | Where-Object { $_ })) {
    $abs = Join-Path $ProjectRoot $d
    if (-not (Test-Path $abs)) { continue }
    $items = @(Get-UserSources $abs |
        ForEach-Object {
            $rel = '../' + $_.FullName.Substring($ProjectRoot.Length + 1).Replace('\', '/')
            @{ name = $_.Name; path = $rel; type = (Get-FileType $_.Name) }
        })
    if ($items.Count) { Sync-Group $d $items }
}
$libItems = @()
foreach ($l in @($patch.extra_libs | Where-Object { $_ })) {
    $lp = Expand-PathValue $l
    if (Test-Path $lp) { $libItems += @{ name = (Split-Path $lp -Leaf); path = $lp; type = 4 } }
    else { Info "WARN: extra lib not found: $lp" }
}
if ($libItems.Count) { Sync-Group 'Libraries' $libItems }
$xml = $script:xml

# 3.4 optional: force ARM Compiler 5 / 6
$fc = "$($patch.force_compiler)".ToUpper()
if ($fc -eq 'AC6' -or $fc -eq 'AC5') {
    $want = if ($fc -eq 'AC6') { '1' } else { '0' }
    if ($xml -match '<uAC6>[01]</uAC6>') {
        $xml = [regex]::Replace($xml, '<uAC6>[01]</uAC6>', "<uAC6>$want</uAC6>")
    }
}

if ($xml -ne $orig) {
    Write-Utf8NoBom $uvprojx $xml
    Info 'uvprojx updated'
} else { Info 'uvprojx unchanged' }

# ---------------------------------------------------------------- 4. Build
if (-not $NoBuild) {
    $Uv4Exe = Resolve-Tool 'uv4' $Uv4Exe $cfg
    if (-not $Uv4Exe -or -not (Test-Path $Uv4Exe)) {
        throw 'UV4.exe not found. Set uv4_exe in config.json or env KEIL_UV4 (run doctor.ps1).'
    }
    if (Get-Process UV4 -ErrorAction SilentlyContinue) {
        Info 'WARN: a Keil (UV4) window is open. UV4 is single-instance; if the build log stays empty, close Keil and retry.'
    }
    $hexBefore = Get-ChildItem $mdkDir -Recurse -Filter "$name.hex" -ErrorAction SilentlyContinue | Select-Object -First 1
    $tBefore = if ($hexBefore) { $hexBefore.LastWriteTimeUtc } else { [datetime]::MinValue }

    $log = Join-Path $WorkDir 'build.log'
    Remove-Item $log -Force -ErrorAction SilentlyContinue
    Info 'Keil headless build ...'
    $p = Start-Process -FilePath $Uv4Exe -ArgumentList @('-b', "`"$uvprojx`"", '-j0', '-o', "`"$log`"") -PassThru
    if (-not $p.WaitForExit([int]$cfg.build_timeout_sec * 1000)) { $p.Kill(); throw 'Keil build timed out' }
    # UV4 exit code: 0 = ok, 1 = warnings, 2 = errors, 3 = fatal errors
    $code = $p.ExitCode

    $text = if (Test-Path $log) { [IO.File]::ReadAllLines($log, [Text.Encoding]::Default) } else { @() }
    $text | Select-String -Pattern 'Program Size|creating hex|Error\(s\)|Build Time|Target not created' |
        ForEach-Object { Write-Host ('  ' + $_.Line.Trim()) }
    $errLines = $text | Select-String -Pattern '(error|Error):' | Select-Object -First 8
    if ($errLines) { Write-Host '  --- first errors ---'; $errLines | ForEach-Object { Write-Host ('  ' + $_.Line.Trim()) } }

    if (-not $text.Count) { throw "Build log is empty ($log). Close any open Keil window and retry." }
    if ($code -ge 2 -or ($text | Select-String -Pattern '\s[1-9]\d* Error\(s\)')) { throw "Build failed (UV4 exit $code), see $log" }

    $hex = Get-ChildItem $mdkDir -Recurse -Filter "$name.hex" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $hex) { throw "hex not found under $mdkDir (enable Options for Target -> Output -> Create HEX File)" }
    $sha = (Get-FileHash $hex.FullName -Algorithm SHA256).Hash.Substring(0, 16)
    Info ("HEX: " + $hex.FullName)
    Info ("     " + $hex.Length + " bytes  sha256:" + $sha + "  " + $hex.LastWriteTime)
    if ($hex.LastWriteTimeUtc -le $tBefore) {
        Info 'WARN: hex timestamp did not change - this may be an OLD image. Check the build log.'
    }
}
Info 'done'
