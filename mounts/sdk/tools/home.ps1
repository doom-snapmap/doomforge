# Use the same home as the converter, including from a linked research checkout.
param([string]$OutputPath = '')
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$common = & git -C $root rev-parse --path-format=absolute --git-common-dir
if ($LASTEXITCODE) { throw 'Cannot locate the research checkout.' }
$python = Join-Path (Split-Path $common -Parent) '.venv/Scripts/python.exe'
Push-Location -LiteralPath $root
try {
    if ($OutputPath) {
        & $python -B -c 'import sys; from doomforge.core.paths import output_path; print(output_path(sys.argv[1]))' $OutputPath
    } else {
        & $python -B -c 'from doomforge.core.paths import home; print(home())'
    }
    if ($LASTEXITCODE) { throw 'Cannot resolve the Doomforge home.' }
} finally {
    Pop-Location
}
