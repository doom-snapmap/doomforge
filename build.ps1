# Build Doomforge (build\doomforge.exe and build\obj\doomforge_lib.lib) with VS 2022 C++ Build Tools.
# Auto-discovers src\**\*.c and src\**\*.cpp so parallel branches never conflict on source lists.
# Keep this script pure 7-bit ASCII for Windows PowerShell 5.1.
param(
    [string]$Version = "0.1.0-dev",
    [string]$VcVarsVer = $env:SNAPMAPPLUS_VCVARS_VER
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

. (Join-Path $here "tools\cbuild.ps1")
$toolset = Import-MsvcEnv $VcVarsVer
Write-Host "[doomforge] MSVC toolset $toolset"

$outDir = Join-Path $here "build"
$objRoot = Join-Path $outDir "obj"
New-Item -ItemType Directory -Force $objRoot | Out-Null

# Pinned Microsoft.Web.WebView2 NuGet SDK (same verified SHA-256 pin as snapmap-plus)
$wvVer = "1.0.4078.44"
$wvSha = "dc4d1d9168df26b830398303e50210b6e1729f6ce5a7ac69d2c766852f489962"
$wvSdkDir = Join-Path $outDir "webview2sdk"
$wvInclude = Join-Path $wvSdkDir "build\native\include"
$wvLoaderDll = Join-Path $wvSdkDir "build\native\x64\WebView2Loader.dll"
if (-not (Test-Path (Join-Path $wvInclude "WebView2.h"))) {
    Write-Host "[doomforge] Fetching Microsoft.Web.WebView2 SDK $wvVer..."
    $url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$wvVer/microsoft.web.webview2.$wvVer.nupkg"
    $zip = Join-Path $outDir "webview2.$wvVer.zip"
    Invoke-WebRequest -Uri $url -OutFile $zip
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $zFs = [IO.File]::OpenRead($zip)
        try {
            $got = [BitConverter]::ToString($sha.ComputeHash($zFs)).Replace('-', '').ToLowerInvariant()
        } finally {
            $zFs.Dispose()
        }
    } finally {
        $sha.Dispose()
    }
    if ($got -ne $wvSha) {
        Remove-Item $zip -Force
        throw "WebView2 SDK $wvVer SHA-256 mismatch ($got != $wvSha)"
    }
    if (Test-Path $wvSdkDir) { Remove-Item -Recurse -Force $wvSdkDir }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $wvSdkDir)
    Remove-Item $zip -Force
}
if (Test-Path $wvLoaderDll) {
    $wvDst = Join-Path $outDir "WebView2Loader.dll"
    $sameLoader = (Test-Path -LiteralPath $wvDst) -and ((Get-Item -LiteralPath $wvDst).Length -eq (Get-Item -LiteralPath $wvLoaderDll).Length)
    if (-not $sameLoader) {
        Copy-Item -LiteralPath $wvLoaderDll -Destination $wvDst -Force
    }
}

$spSrc = Join-Path $here "third_party\snapmap_format\src"
if (-not (Test-Path (Join-Path $spSrc "migrator\sources.txt"))) {
    throw "third_party\snapmap_format is missing; run tools\sync_format_sdk.ps1 -SourceRoot <snapmap-plus>"
}

# 0. Regenerate Format-2 Lua & Decl catalogs only when missing or older than SYNC_MANIFEST.json
$syncManifest = Join-Path $here "third_party\snapmap_format\SYNC_MANIFEST.json"
$manifestTime = if (Test-Path -LiteralPath $syncManifest) { (Get-Item -LiteralPath $syncManifest).LastWriteTimeUtc } else { [DateTime]::MinValue }
$luaInc = Join-Path $here "src\common\snapmap_lua_catalog.gen.inc"
$genLuaCat = Join-Path $here "tools\gen_snapmap_lua_catalog.ps1"
if ((Test-Path -LiteralPath $genLuaCat) -and ((-not (Test-Path -LiteralPath $luaInc)) -or ((Get-Item -LiteralPath $luaInc).LastWriteTimeUtc -lt $manifestTime))) {
    & $genLuaCat
    if ($LASTEXITCODE -ne 0) { throw "gen_snapmap_lua_catalog.ps1 failed" }
}
$declInc = Join-Path $here "src\common\snapmap_decl_catalog.gen.inc"
$genDeclCat = Join-Path $here "tools\gen_snapmap_decl_catalog.ps1"
if ((Test-Path -LiteralPath $genDeclCat) -and ((-not (Test-Path -LiteralPath $declInc)) -or ((Get-Item -LiteralPath $declInc).LastWriteTimeUtc -lt $manifestTime))) {
    & $genDeclCat
    if ($LASTEXITCODE -ne 0) { throw "gen_snapmap_decl_catalog.ps1 failed" }
}

# 1. libsnapmap_core (from vendored third_party/snapmap_format)
$coreList = @(Get-Content (Join-Path $spSrc "migrator\sources.txt") | Where-Object { $_.Trim() -ne "" })
$coreExtra = @(
    "backend/bcn.c",
    "backend/budget_table.c",
    "backend/cheatkeep.c",
    "backend/modserve.c",
    "backend/modserve_index.c",
    "backend/modserve_scope.c",
    "backend/modserve_plan.c",
    "backend/modlibrary.c",
    "backend/modregistry.c",
    "backend/modregistry_choices.c",
    "backend/modmanifest.c",
    "backend/map_carrier.c",
    "backend/map_shards.c",
    "backend/snappack.c",
    "backend/snappack_mega2.c",
    "backend/snappack_vlc.c",
    "backend/snappack_hdp.c",
    "backend/snappack_pyramid.c",
    "backend/snappack_geom.c",
    "backend/snappack_anim.c",
    "backend/snappack_audio.c",
    "third_party/zstd/zstd.c",
    "third_party/lua/lbaselib.c",
    "third_party/lua/lcorolib.c",
    "third_party/lua/lmathlib.c",
    "third_party/lua/lstrlib.c",
    "third_party/lua/ltablib.c",
    "third_party/lua/lutf8lib.c",
    "common/snapmap_plus_iface.c"
)
$seenCore = @{}
$coreSources = @()
foreach ($s in ($coreList + $coreExtra)) {
    $norm = $s.Trim().Replace('/', '\')
    if (-not $seenCore.ContainsKey($norm.ToLowerInvariant())) {
        $seenCore[$norm.ToLowerInvariant()] = $true
        $coreSources += $norm
    }
}
$coreObjDir = Join-Path $objRoot "snapmap_core"
$coreInc = @(
    (Join-Path $spSrc "common"),
    (Join-Path $spSrc "backend"),
    (Join-Path $spSrc "migrator"),
    (Join-Path $spSrc "third_party\lua")
)
$coreFlags = "/nologo /O2 /W3 /MT /Z7 /Brepro /DSH_MODSERVE_PURE /DSH_BUDGET_TABLE_PURE /DSH_MB_EARLIER_ASSETS /Icommon /Ibackend /Imigrator /Ithird_party\lua"
$coreObjs = Invoke-CbCompile -WorkDir $spSrc -Sources $coreSources -Flags $coreFlags `
    -ObjDir $coreObjDir -ObjDirArg "..\..\..\build\obj\snapmap_core\" -IncludeDirs $coreInc `
    -Log (Join-Path $outDir "snapmap_core.log")

# 2. idjxr (DOOM 2016 JPEG XR / HDP virtual-texture plane codec)
$jxrDir = Join-Path $here "third_party\idjxr"
$jxrSources = @("hdp.c")
$jxrSources += "adapthuff.c image.c strcodec.c strPredQuant.c strTransform.c perfTimerANSI.c".Split(" ") | ForEach-Object { "idjxr\sys\$_" }
$jxrSources += "decode.c postprocess.c segdec.c strdec.c strInvTransform.c strPredQuantDec.c JXRTranscode.c".Split(" ") | ForEach-Object { "idjxr\decode\$_" }
$jxrSources += "encode.c segenc.c strenc.c strFwdTransform.c strPredQuantEnc.c".Split(" ") | ForEach-Object { "idjxr\encode\$_" }
$jxrObjDir = Join-Path $objRoot "idjxr"
$jxrInc = @(
    (Join-Path $jxrDir "idjxr"),
    (Join-Path $jxrDir "idjxr\common\include"),
    (Join-Path $jxrDir "idjxr\sys")
)
$jxrFlags = "/nologo /O2 /MT /Z7 /Brepro /w /D__ANSI__ /DDISABLE_PERF_MEASUREMENT /D__LP64__=1 /D_byteswap_ulong=jxr_byteswap_ulong /Iidjxr /Iidjxr\common\include /Iidjxr\sys"
$jxrObjs = Invoke-CbCompile -WorkDir $jxrDir -Sources $jxrSources -Flags $jxrFlags `
    -ObjDir $jxrObjDir -ObjDirArg "..\..\build\obj\idjxr\" -IncludeDirs $jxrInc `
    -Log (Join-Path $outDir "idjxr.log")

# 3. Third-party C & C++ codecs (ufbx, stb_vorbis, bc7enc_rdo)
$tpDir = Join-Path $here "third_party"
$tpCObjs = Invoke-CbCompile -WorkDir $tpDir -Sources @("ufbx\ufbx.c", "stb\stb_vorbis.c") `
    -Flags "/nologo /O2 /MT /Z7 /Brepro /w" `
    -ObjDir (Join-Path $objRoot "tp_c") -ObjDirArg "..\build\obj\tp_c\" -IncludeDirs @($tpDir) `
    -Log (Join-Path $outDir "tp_c.log")
$tpCppObjs = Invoke-CbCompile -WorkDir $tpDir -Sources @("bc7enc_rdo\bc7enc.cpp", "bc7enc_rdo\rgbcx.cpp") `
    -Flags "/nologo /std:c++20 /EHsc /O2 /MT /Z7 /Brepro /w /Ibc7enc_rdo" `
    -ObjDir (Join-Path $objRoot "tp_cpp") -ObjDirArg "..\build\obj\tp_cpp\" -IncludeDirs @((Join-Path $tpDir "bc7enc_rdo")) `
    -Log (Join-Path $outDir "tp_cpp.log")

# 4. Doomforge first-party library sources under src\ (everything except src\cli\main.c)
$srcDir = Join-Path $here "src"
$dfInc = @(
    $srcDir,
    $tpDir,
    $wvInclude,
    (Join-Path $spSrc "backend"),
    (Join-Path $spSrc "common"),
    (Join-Path $spSrc "migrator"),
    (Join-Path $spSrc "third_party\lua")
)
$dfIncFlags = '/I"' + ($dfInc -join '" /I"') + '" /DDOOMFORGE_VERSION=\"' + $Version + '\"'

$dfCSources = @(Get-ChildItem -Path $srcDir -Filter "*.c" -File -Recurse |
    ForEach-Object { $_.FullName.Substring($srcDir.Length + 1) } |
    Where-Object { $_ -ine "cli\main.c" } | Sort-Object)
$dfCObjs = @()
if ($dfCSources.Count -gt 0) {
    $dfCObjs = Invoke-CbCompile -WorkDir $srcDir -Sources $dfCSources `
        -Flags "/nologo /O2 /W3 /we4013 /MT /Z7 /Brepro $dfIncFlags" `
        -ObjDir (Join-Path $objRoot "df_c") -ObjDirArg "..\build\obj\df_c\" -IncludeDirs $dfInc `
        -Log (Join-Path $outDir "df_c.log")
}

$dfCppSources = @(Get-ChildItem -Path $srcDir -Filter "*.cpp" -File -Recurse |
    ForEach-Object { $_.FullName.Substring($srcDir.Length + 1) } | Sort-Object)
$dfCppObjs = @()
if ($dfCppSources.Count -gt 0) {
    $dfCppObjs = Invoke-CbCompile -WorkDir $srcDir -Sources $dfCppSources `
        -Flags "/nologo /std:c++20 /EHsc /O2 /W3 /MT /Z7 /Brepro $dfIncFlags" `
        -ObjDir (Join-Path $objRoot "df_cpp") -ObjDirArg "..\build\obj\df_cpp\" -IncludeDirs $dfInc `
        -Log (Join-Path $outDir "df_cpp.log")
}

# 5. Archive doomforge_lib.lib so doomforge.exe and tests/*_test.exe link instantaneously
$allLibObjs = @($coreObjs + $jxrObjs + $tpCObjs + $tpCppObjs + $dfCObjs + $dfCppObjs)
$libOut = Join-Path $objRoot "doomforge_lib.lib"
$libObjArgs = ($allLibObjs | ForEach-Object { '"' + $_ + '"' }) -join " "
Invoke-CbLink -WorkDir $here -Command "lib /nologo /OUT:`"$libOut`" $libObjArgs" `
    -Objects $allLibObjs -Output $libOut -Log (Join-Path $outDir "lib.log")
$libRecordBytes = [IO.File]::ReadAllBytes("$libOut.link.txt")
[IO.File]::WriteAllText("$libOut.key", (Get-CbHex $libRecordBytes))

# 6. Compile src\cli\main.c and link build\doomforge.exe
$mainObjs = Invoke-CbCompile -WorkDir $srcDir -Sources @("cli\main.c") `
    -Flags "/nologo /O2 /W3 /we4013 /MT /Z7 /Brepro $dfIncFlags" `
    -ObjDir (Join-Path $objRoot "cli_entry") -ObjDirArg "..\build\obj\cli_entry\" -IncludeDirs $dfInc `
    -Log (Join-Path $outDir "cli_entry.log")

$exeOut = Join-Path $outDir "doomforge.exe"
$pdbOut = Join-Path $outDir "doomforge.pdb"
$sysLibs = "shell32.lib ole32.lib oleaut32.lib shlwapi.lib version.lib user32.lib gdi32.lib dwmapi.lib dcomp.lib windowscodecs.lib advapi32.lib winhttp.lib ws2_32.lib bcrypt.lib crypt32.lib d3d11.lib dxgi.lib d3dcompiler.lib"
$linkCmd = "cl /nologo /O2 /MT /Z7 /Brepro `"$($mainObjs[0])`" `"$libOut`" /Fe:`"$exeOut`" " +
           "/link $sysLibs /DEBUG:FULL /INCREMENTAL:NO /OPT:REF /OPT:ICF /Brepro /PDBALTPATH:%_PDB%"
Invoke-CbLink -WorkDir $here -Command $linkCmd -Objects ($mainObjs + $allLibObjs) `
    -Output $exeOut -Log (Join-Path $outDir "link.log") -Remove @($pdbOut)

Write-Host "[doomforge] built $exeOut ($((Get-Item $exeOut).Length) bytes)"
