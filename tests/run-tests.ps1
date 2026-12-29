# Build Doomforge and execute all auto-discovered tests\*_test.c and tests\*_test.cpp suites
# in parallel with checkout locking, isolated auto-cleaned temp scratch, batched /MP compiles,
# and flat tests\obj\<name>.exe outputs.
# Keep this script pure 7-bit ASCII for Windows PowerShell 5.1 and PowerShell 7.
param(
    [string[]]$Only = @(),
    [string[]]$Skip = @(),
    [string]$Doom = "",
    [string]$TempRoot = "",
    [switch]$DebugTests
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent $here
$objDir = Join-Path $here "obj"
New-Item -ItemType Directory -Force $objDir | Out-Null

# One run per checkout: the OS releases this file handle automatically on exit.
try {
    $outputLock = [IO.File]::Open((Join-Path $objDir '.output.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
} catch [System.IO.IOException] {
    Write-Host "[FAIL] another tests\run-tests.ps1 is running in this checkout (holds $objDir\.output.lock)"
    exit 1
}

$oldTmp = $env:TMP
$oldTemp = $env:TEMP
if (-not $TempRoot) {
    $TempRoot = Join-Path ([IO.Path]::GetTempPath()) "df-t"
}
$scratchRoot = [IO.Path]::GetFullPath($TempRoot)
$null = [IO.Directory]::CreateDirectory($scratchRoot)
$scratch = Join-Path $scratchRoot ('t-' + [Guid]::NewGuid().ToString('N').Substring(0, 12))
New-Item -ItemType Directory -Path $scratch -ErrorAction Stop | Out-Null

function Remove-RunScratch([IO.DirectoryInfo]$Dir) {
    if (-not $Dir.Exists) { return }
    if ($Dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { $Dir.Delete(); return }
    foreach ($item in $Dir.EnumerateFileSystemInfos()) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { $item.Delete() }
        elseif ($item -is [IO.DirectoryInfo]) { Remove-RunScratch $item }
        else {
            if ($item.IsReadOnly) { $item.IsReadOnly = $false }
            $item.Delete()
        }
    }
    $Dir.Delete()
}

try {
    $env:TMP = $scratch
    $env:TEMP = $scratch
    $totalSw = [Diagnostics.Stopwatch]::StartNew()

    & (Join-Path $repo "tools\gen_snapmap_lua_catalog.ps1") -Check
    if ($LASTEXITCODE -ne 0) { throw "gen_snapmap_lua_catalog.ps1 -Check failed" }
    & (Join-Path $repo "tools\gen_snapmap_decl_catalog.ps1") -Check
    if ($LASTEXITCODE -ne 0) { throw "gen_snapmap_decl_catalog.ps1 -Check failed" }

    & (Join-Path $repo "build.ps1")
    if ($LASTEXITCODE -ne 0) { throw "build.ps1 failed" }

    . (Join-Path $repo "tools\cbuild.ps1")
    $null = Import-MsvcEnv $env:SNAPMAPPLUS_VCVARS_VER
    $clTool = (Get-Command cl -CommandType Application).Source
    $maxProcs = [Math]::Max(1, [Environment]::ProcessorCount)

    $spSrc = Join-Path $repo "third_party\snapmap_format\src"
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
    $dbgFlag = if ($DebugTests) { "/Z7" } else { "" }
    $linkDbgFlag = if ($DebugTests) { "/DEBUG:FULL" } else { "/DEBUG:NONE" }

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

    # 1. Batched /MP compilation (one cl call for all C tests, one for all C++ tests)
    $objByName = @{}
    $cTests = @($testFiles | Where-Object { $_.Extension -ieq ".c" })
    $cppTests = @($testFiles | Where-Object { $_.Extension -ieq ".cpp" })

    if ($cTests.Count -gt 0) {
        $cObjDir = Join-Path $objDir "c_objs"
        $cSrcs = @($cTests | ForEach-Object { $_.Name })
        $cObjs = Invoke-CbCompile -WorkDir $here -Sources $cSrcs `
            -Flags "/nologo /we4013 /O2 /W3 /MT /Brepro $dbgFlag $incFlags" `
            -ObjDir $cObjDir -ObjDirArg "obj\c_objs\" -IncludeDirs $incDirs `
            -Log (Join-Path $objDir "compile_c.log")
        for ($i = 0; $i -lt $cTests.Count; $i++) { $objByName[$cTests[$i].BaseName] = $cObjs[$i] }
    }
    if ($cppTests.Count -gt 0) {
        $cppObjDir = Join-Path $objDir "cpp_objs"
        $cppSrcs = @($cppTests | ForEach-Object { $_.Name })
        $cppObjs = Invoke-CbCompile -WorkDir $here -Sources $cppSrcs `
            -Flags "/nologo /std:c++20 /EHsc /O2 /W3 /MT /Brepro $dbgFlag $incFlags" `
            -ObjDir $cppObjDir -ObjDirArg "obj\cpp_objs\" -IncludeDirs $incDirs `
            -Log (Join-Path $objDir "compile_cpp.log")
        for ($i = 0; $i -lt $cppTests.Count; $i++) { $objByName[$cppTests[$i].BaseName] = $cppObjs[$i] }
    }

    # 2. Parallel link of stale test binaries (tests\obj\<name>\<name>.exe)
    $linkJobs = @()
    $linkMeta = @()
    $exeByName = @{}
    foreach ($tf in $testFiles) {
        $name = $tf.BaseName
        $tObj = $objByName[$name]
        $tExeDir = Join-Path $objDir $name
        New-Item -ItemType Directory -Force $tExeDir | Out-Null
        $tExe = Join-Path $tExeDir "$name.exe"
        $exeByName[$name] = $tExe
        $linkArgs = "/nologo /O2 /MT /Brepro `"$tObj`" `"$libPath`" /Fe:`"$tExe`" /link $sysLibs $linkDbgFlag /INCREMENTAL:NO /OPT:REF /OPT:ICF"
        $recordPath = "$tExe.link.txt"
        $want = Get-CbLinkRecord "cl $linkArgs" @($tObj, $libPath)
        $need = (-not (Test-Path -LiteralPath $tExe)) -or (-not (Test-Path -LiteralPath $recordPath)) -or ([IO.File]::ReadAllText($recordPath) -ne $want)
        if ($need) {
            Remove-Item -LiteralPath $recordPath -Force -ErrorAction SilentlyContinue
            $rspPath = "$tExe.rsp"
            [IO.File]::WriteAllText($rspPath, $linkArgs)
            $linkJobs += @{
                name   = $name
                tool   = $clTool
                args   = "@`"$rspPath`""
                dir    = $here
                log    = (Join-Path $objDir "$name.link.log")
                weight = 1
                slots  = 1
            }
            $linkMeta += @{ name = $name; recordPath = $recordPath; want = $want; log = (Join-Path $objDir "$name.link.log") }
        }
    }
    if ($linkJobs.Count -gt 0) {
        Write-Host ("[tests] linking {0} stale suite(s) across {1} worker(s)..." -f $linkJobs.Count, $maxProcs)
        $linkCodes = Invoke-CbParallel -Jobs $linkJobs -Max $maxProcs
        $linkFailed = 0
        for ($i = 0; $i -lt $linkJobs.Count; $i++) {
            $m = $linkMeta[$i]
            if ($linkCodes[$i] -ne 0) {
                $linkFailed++
                Write-Host ("[LINK FAIL] {0} (exit {1})" -f $m.name, $linkCodes[$i])
                if (Test-Path -LiteralPath $m.log) { Get-Content -LiteralPath $m.log | Write-Host }
            } else {
                [IO.File]::WriteAllText($m.recordPath, $m.want)
            }
        }
        if ($linkFailed -gt 0) { throw "$linkFailed test link(s) failed" }
    } else {
        Write-Host ("[tests] all {0} test executable(s) up to date" -f $testFiles.Count)
    }

    # 3. Parallel execution with explicit LPT weights and slot reservations
    $wvSlots = [Math]::Min(4, $maxProcs)
    $hlslSlots = [Math]::Min(2, $maxProcs)
    $worldSlots = [Math]::Min(6, $maxProcs)
    $weights = @{
        "audit_7layer_test"          = @{ w = 100; s = $maxProcs }
        "render_sheet_oracle_test"   = @{ w = 99;  s = $maxProcs }
        "world_terrain_builder_test" = @{ w = 95;  s = $worldSlots }
        "ui_shell_test"              = @{ w = 85;  s = $wvSlots }
        "frontier_gameplay_test"     = @{ w = 80;  s = 1 }
        "smart_code_editor_test"     = @{ w = 75;  s = $wvSlots }
        "render_hlsl_shaders_test"   = @{ w = 70;  s = $hlslSlots }
        "frontier_world_media_test"  = @{ w = 65;  s = 1 }
        "composers_suite_test"       = @{ w = 60;  s = 1 }
        "deep_tuning_cli_mcp_test"   = @{ w = 55;  s = $wvSlots }
        "dcc_bridges_test"           = @{ w = 50;  s = 1 }
        "wb_worlddoc_test"           = @{ w = 45;  s = 1 }
        "importers_suite_test"       = @{ w = 35;  s = 1 }
        "wb_md6_actors_test"         = @{ w = 25;  s = 1 }
        "wb_weapons_skins_test"      = @{ w = 25;  s = 1 }
        "viewport_world_terrain_test"= @{ w = 20;  s = 1 }
        "cli_verbs_test"             = @{ w = 15;  s = 1 }
    }

    $runJobs = @()
    foreach ($tf in $testFiles) {
        $name = $tf.BaseName
        $tExe = $exeByName[$name]
        $spec = if ($weights.ContainsKey($name)) { $weights[$name] } else { @{ w = 1; s = 1 } }
        $tArgs = if ($Doom) { "--doom `"$Doom`"" } else { "" }
        $runJobs += @{
            name   = $name
            tool   = $tExe
            args   = $tArgs
            dir    = $here
            log    = (Join-Path $objDir "$name.run.log")
            weight = $spec.w
            slots  = [Math]::Min($maxProcs, [int]$spec.s)
        }
    }

    Write-Host ("[tests] running {0} suite(s) across {1} worker(s)..." -f $runJobs.Count, $maxProcs)
    $runCodes = Invoke-CbParallel -Jobs $runJobs -Max $maxProcs

    $passed = 0
    $failed = 0
    for ($i = 0; $i -lt $runJobs.Count; $i++) {
        $j = $runJobs[$i]
        $ms = [Math]::Round($j.seconds * 1000.0)
        if ($runCodes[$i] -eq 0) {
            Write-Host ("[PASS] {0} ({1:N0} ms)" -f $j.name, $ms)
            $passed++
        } else {
            Write-Host ("[FAIL] {0} (exit {1}, {2:N0} ms)" -f $j.name, $runCodes[$i], $ms)
            if (Test-Path -LiteralPath $j.log) { Get-Content -LiteralPath $j.log | Write-Host }
            $failed++
        }
    }

    $totalSw.Stop()
    Write-Host ("[tests] {0} passed, {1} failed in {2:N1} s" -f $passed, $failed, $totalSw.Elapsed.TotalSeconds)
    if ($failed -gt 0) { exit 1 }
    exit 0
} finally {
    $env:TMP = $oldTmp
    $env:TEMP = $oldTemp
    if ($outputLock) { $outputLock.Dispose() }
    for ($cleanTry = 0; $cleanTry -lt 6; $cleanTry++) {
        try {
            if (Test-Path -LiteralPath $scratch) {
                Remove-RunScratch ([IO.DirectoryInfo]::new($scratch))
            }
            break
        } catch {
            if ($cleanTry -lt 5) {
                Start-Sleep -Milliseconds 150
            } else {
                Write-Host ("[tests] warning: could not remove scratch dir {0}: {1}" -f $scratch, $_.Exception.Message)
            }
        }
    }
}
