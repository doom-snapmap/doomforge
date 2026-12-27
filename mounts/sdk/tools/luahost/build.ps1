# Build doomforge's stand-alone Lua host (luahost.c) from the Lua the product ships.
#   powershell -File doomforge\tools\luahost\build.ps1 -Product <snapmap-plus checkout>
# Output: .local/doomforge\tools\lua\lua54.exe.
param(
    [Parameter(Mandatory = $true)][string]$Product,
    [string]$Out = ''
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Out) {
    $Out = 'tools\lua'
}
$Out = & (Join-Path $here '../home.ps1') -OutputPath $Out
. (Join-Path $Product 'tools\cbuild.ps1')
$null = Import-MsvcEnv $env:SNAPMAPPLUS_VCVARS_VER
$lua = Join-Path $Product 'src\third_party\lua'
$core = 'lapi lauxlib lbaselib lcode lcorolib lctype ldebug ldo ldump lfunc lgc llex lmathlib lmem lobject lopcodes lparser lstate lstring lstrlib ltable ltablib ltm lundump lutf8lib lvm lzio'.Split(' ') |
    ForEach-Object { Join-Path $lua "$_.c" }
New-Item -ItemType Directory -Force $Out | Out-Null
$obj = Join-Path $Out 'obj'
New-Item -ItemType Directory -Force $obj | Out-Null
$exe = Join-Path $Out 'lua54.exe'
& cl /nologo /O2 /W3 /MT /D_CRT_SECURE_NO_WARNINGS "/I$lua" "/Fo$obj\" "/Fe$exe" (Join-Path $here 'luahost.c') @core
if ($LASTEXITCODE -ne 0) { throw "cl failed ($LASTEXITCODE)" }
Remove-Item -Recurse -Force $obj
Write-Host "built $exe"
