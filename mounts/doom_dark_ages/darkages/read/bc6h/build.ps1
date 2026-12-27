param([Parameter(Mandatory)][string]$MsvcHelpers, [Parameter(Mandatory)][string]$Out)
$ErrorActionPreference = 'Stop'
. $MsvcHelpers
$null = Import-MsvcEnv $env:SNAPMAPPLUS_VCVARS_VER
Push-Location (Split-Path -Parent $Out)
try {
    cl.exe /nologo /O2 /W3 /MT /LD "$PSScriptRoot\decode.cpp" /link /OUT:"$Out" d3d11.lib d3dcompiler.lib
    if ($LASTEXITCODE) { throw 'BC6H WARP decoder build failed' }
} finally {
    Pop-Location
}
