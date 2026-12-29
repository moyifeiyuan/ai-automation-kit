param([switch]$Test)
$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$out = Join-Path $PSScriptRoot 'bin'
[void][IO.Directory]::CreateDirectory($out)
$src = Join-Path $PSScriptRoot 'Memory.cs'
$app = Join-Path $out 'XiaobaiMemory.exe'
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 "/out:$app" $src
if ($LASTEXITCODE) { throw 'Compilation failed.' }
$hash = (Get-FileHash -LiteralPath $app -Algorithm SHA256).Hash.ToLowerInvariant()
[IO.File]::WriteAllText("$app.sha256", "$hash  XiaobaiMemory.exe" + [Environment]::NewLine, [Text.Encoding]::ASCII)
if ($Test) {
    $checks = Join-Path $out 'Checks.exe'
    & $compiler /nologo /platform:x64 /main:Tests /codepage:65001 "/out:$checks" $src (Join-Path $PSScriptRoot 'Tests.cs')
    if ($LASTEXITCODE) { throw 'Test compilation failed.' }
    & $checks
    if ($LASTEXITCODE) { throw 'Memory test failed.' }
}
Write-Output $app
