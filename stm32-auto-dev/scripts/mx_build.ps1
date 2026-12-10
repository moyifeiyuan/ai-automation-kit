<#
.SYNOPSIS
  One-shot pipeline: snapshot -> CubeMX headless generate -> ioc diff -> patch -> Keil build.

.DESCRIPTION
  CubeMX regeneration wipes things that live outside USER CODE sections:
    1) HAL module switches in Core/Inc/stm32xxxx_hal_conf.h (if you enabled some by hand)
    2) uvprojx: extra HAL sources, your own source groups (app/, BSP/ ...), include paths, libs
  This script snapshots first, re-applies them idempotently (driven by config "patch" section),
  reports which .ioc keys CubeMX silently dropped/changed, then builds with Keil UV4 and prints
  the hex size + SHA-256 so you can tell whether the firmware really changed.

  Tool paths: see common.ps1 (param > env > config.json/stm32auto.json > auto-detect).

.PARAMETER ProjectRoot
  Project root containing the .ioc, Core\ and MDK-ARM\. Defaults to the current directory.

.PARAMETER Generate
  Re-run CubeMX headless generation first, then patch, then build.

.PARAMETER NoBuild
  Patch only, skip the Keil build.

.PARAMETER Restore
  Restore Core\ + .uvprojx + .ioc from a snapshot ('latest' or a snapshot folder name), then exit.

.EXAMPLE
  .\mx_build.ps1 -ProjectRoot D:\work\blink -Generate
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
if ($uvprojx)  { $name = [IO.Path]::GetFileNameWithoutExtension($uvprojx) }
elseif ($ioc)  { $name = [IO.Path]::GetFileNameWithoutExtension($ioc) }
else { throw "Neither .ioc nor MDK-ARM\*.uvprojx found under: $ProjectRoot" }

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

    $script = Join-Path $WorkDir 'mx_gen.txt'
    $lines = @(
        "config load $ioc",
        "project name $name",
        "project toolchain $($cfg.toolchain)",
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

    foreach ($d in 'Core', 'Drivers', 'MDK-ARM') {
        $s = Join-Path $genProj $d
        if (Test-Path $s) { Copy-Tree $s (Join-Path $ProjectRoot $d) }
    }
    if (Test-Path $genIoc) { Copy-Item $genIoc $ioc -Force }
    Info ('generated files merged back; rollback: -Restore ' + (Split-Path $snap -Leaf))

    $uvprojxFile = Get-ChildItem $mdkDir -Filter *.uvprojx -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($uvprojxFile) { $uvprojx = $uvprojxFile.FullName }
}

if (-not $uvprojx -or -not (Test-Path $uvprojx)) { throw "Keil project not found under: $mdkDir (run with -Generate first)" }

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
# Files CubeMX already owns; copies in user dirs would cause duplicate symbols.
$skip = @('main.c')
if ($family) { $skip += "${family}_it.c", "${family}_hal_msp.c", "system_${family}.c" }
foreach ($d in @($patch.user_dirs | Where-Object { $_ })) {
    $abs = Join-Path $ProjectRoot $d
    if (-not (Test-Path $abs)) { continue }
    $items = @(Get-ChildItem $abs -Recurse -Include *.c, *.s -File | Where-Object { $skip -notcontains $_.Name } | Sort-Object FullName |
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
