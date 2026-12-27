# Build Doomforge and execute all auto-discovered tests\*_test.c and tests\*_test.cpp suites.
# Keep this script pure 7-bit ASCII for Windows PowerShell 5.1.
param(
    [string[]]$Only = @(),
    [string[]]$Skip = @(),
    [string]$Doom = ""
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent $here

& (Join-Path $repo "tools\gen_snapmap_lua_catalog.ps1") -Check
if ($LASTEXITCODE -ne 0) { throw "gen_snapmap_lua_catalog.ps1 -Check failed" }

& (Join-Path $repo "build.ps1")
if ($LASTEXITCODE -ne 0) { throw "build.ps1 failed" }

. (Join-Path $repo "tools\cbuild.ps1")
$null = Import-MsvcEnv $env:SNAPMAPPLUS_VCVARS_VER

$objDir = Join-Path $here "obj"
New-Item -ItemType Directory -Force $objDir | Out-Null

$spSrc = Join-Path $repo "third_party\snapmap-plus\src"
$incDirs = @(
    (Join-Path $repo "src"),
    (Join-Path $repo "third_party"),
    (Join-Path $repo "build\webview2sdk\build\native\include"),
    (Join-Path $spSrc "backend"),
    (Join-Path $spSrc "common"),
    (Join-Path $spSrc "migrator"),
    (Join-Path $spSrc "third_party\lua")
)
$incFlags = '/I"' + ($incDirs -join '" /I"') + '"'
$libPath = Join-Path $repo "build\obj\doomforge_lib.lib"
$sysLibs = "shell32.lib ole32.lib oleaut32.lib shlwapi.lib version.lib user32.lib gdi32.lib dwmapi.lib dcomp.lib windowscodecs.lib advapi32.lib winhttp.lib ws2_32.lib bcrypt.lib crypt32.lib d3d11.lib dxgi.lib d3dcompiler.lib"

$testFiles = @(Get-ChildItem -Path $here -File | Where-Object { $_.Name -match '_test\.(c|cpp)$' } | Sort-Object Name)
if ($Only.Count -gt 0) {
    $testFiles = @($testFiles | Where-Object { $Only -contains $_.BaseName -or $Only -contains $_.Name })
}
if ($Skip.Count -gt 0) {
    $testFiles = @($testFiles | Where-Object { $Skip -notcontains $_.BaseName -and $Skip -notcontains $_.Name })
}

if ($testFiles.Count -eq 0) {
    throw "No test suites matched selection."
}

$passed = 0
$failed = 0
foreach ($tf in $testFiles) {
    $name = $tf.BaseName
    $tObjDir = Join-Path $objDir $name
    New-Item -ItemType Directory -Force $tObjDir | Out-Null
    $isCpp = $tf.Extension -ieq ".cpp"
    $langFlags = if ($isCpp) { "/std:c++20 /EHsc" } else { "/we4013" }
    $tObjs = Invoke-CbCompile -WorkDir $here -Sources @($tf.Name) `
        -Flags "/nologo $langFlags /O2 /W3 /MT /Z7 /Brepro $incFlags" `
        -ObjDir $tObjDir -ObjDirArg "obj\$name\" -IncludeDirs $incDirs `
        -Log (Join-Path $tObjDir "compile.log")
    $tExe = Join-Path $tObjDir "$name.exe"
    $linkCmd = "cl /nologo /O2 /MT /Z7 /Brepro `"$($tObjs[0])`" `"$libPath`" /Fe:`"$tExe`" /link $sysLibs /INCREMENTAL:NO /OPT:REF /OPT:ICF"
    Invoke-CbLink -WorkDir $here -Command $linkCmd -Objects ($tObjs + @($libPath)) -Output $tExe -Log (Join-Path $tObjDir "link.log")

    $sw = [Diagnostics.Stopwatch]::StartNew()
    if ($Doom) {
        & $tExe "--doom" $Doom
    } else {
        & $tExe
    }
    $rc = $LASTEXITCODE
    $sw.Stop()
    if ($rc -eq 0) {
        Write-Host ("[PASS] {0} ({1:N0} ms)" -f $name, $sw.Elapsed.TotalMilliseconds)
        $passed++
    } else {
        Write-Host ("[FAIL] {0} (exit {1}, {2:N0} ms)" -f $name, $rc, $sw.Elapsed.TotalMilliseconds)
        $failed++
    }
}

Write-Host ("[tests] {0} passed, {1} failed" -f $passed, $failed)
if ($failed -gt 0) { exit 1 }
exit 0
