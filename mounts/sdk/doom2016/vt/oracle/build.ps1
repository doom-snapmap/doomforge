# Build .local/doomforge\tools\vt\oracle.exe (offline host for the game's own page decoder) and probe.exe
# (calls one decoder helper on caller data; research aid).
$ErrorActionPreference = "Stop"
$here = (Split-Path -Parent $MyInvocation.MyCommand.Path)
$out = & (Join-Path $here '../../../tools/home.ps1') -OutputPath 'tools\vt'
New-Item -ItemType Directory -Force $out | Out-Null
$vcvars = "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
$obj = Join-Path $out 'obj/oracle'
New-Item -ItemType Directory -Force $obj | Out-Null
Push-Location -LiteralPath $obj
try {
    foreach ($n in @("oracle", "probe")) {
        cmd /c "`"$vcvars`" >nul 2>nul && cl /nologo /O2 `"$here\$n.c`" /Fe`"$out\$n.exe`""
        if ($LASTEXITCODE -ne 0) { throw "build failed: $n" }
    }
} finally {
    Pop-Location
}
Write-Output "built $out\oracle.exe and probe.exe"
