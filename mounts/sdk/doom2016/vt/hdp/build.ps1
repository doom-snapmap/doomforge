# Build .local/doomforge\tools\vt\hdp.dll with the DOOM 2016 variant of jxrlib and hdp.c.
# Run: powershell -NoProfile -File doomforge\doom2016\vt\hdp\build.ps1   (Visual Studio 2022 C++ Build Tools)
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path)
$out = & (Join-Path $here '../../../tools/home.ps1') -OutputPath 'tools\vt'
New-Item -ItemType Directory -Force $out | Out-Null
$jxr = (Resolve-Path (Join-Path $here "idjxr")).Path
$vcvars = "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
$files = @("$here\hdp.c")
$files += "adapthuff.c image.c strcodec.c strPredQuant.c strTransform.c perfTimerANSI.c".Split(" ") | ForEach-Object { "$jxr\sys\$_" }
$files += "decode.c postprocess.c segdec.c strdec.c strInvTransform.c strPredQuantDec.c JXRTranscode.c".Split(" ") | ForEach-Object { "$jxr\decode\$_" }
$files += "encode.c segenc.c strenc.c strFwdTransform.c strPredQuantEnc.c".Split(" ") | ForEach-Object { "$jxr\encode\$_" }
$obj = Join-Path $out 'obj/hdp'
New-Item -ItemType Directory -Force $obj | Out-Null
$rsp = Join-Path $obj "cl.rsp"
$lines = @("/nologo", "/O2", "/LD", "/w", "/D__ANSI__", "/DDISABLE_PERF_MEASUREMENT", "/D__LP64__=1",
           "/D_byteswap_ulong=jxr_byteswap_ulong",
           "/I`"$jxr`"", "/I`"$jxr\common\include`"", "/I`"$jxr\sys`"", "/Fe`"$out\hdp.dll`"")
$lines += $files | ForEach-Object { "`"$_`"" }
$lines += @("/link", "/nologo")
[System.IO.File]::WriteAllLines($rsp, $lines)
Push-Location -LiteralPath $obj
try {
    cmd /c "`"$vcvars`" >nul 2>nul && cl @`"$rsp`""
    if ($LASTEXITCODE -ne 0) { throw "build failed" }
} finally {
    Pop-Location
}
Write-Output "built $out\hdp.dll"
