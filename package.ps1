# Assemble portable Doomforge distribution into OutDir (defaulting to dist\doomforge):
#   - doomforge.exe + WebView2Loader.dll + LICENSE + README.md
#   - integrations\blender\io_snapmap_studio.zip (forward-slash ZIP entries, zero .pyc)
#   - integrations\trenchbroom\DOOM2016_SnapmapPlus\ (with procedural Icon.png & 256x256 tools\*.png)
#   - SHA256SUMS.txt
# Keep this script pure 7-bit ASCII for Windows PowerShell 5.1.
param(
    [string]$OutDir = "",
    [switch]$NoBuild
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not $OutDir) {
    $OutDir = Join-Path $here "dist\doomforge"
}
$OutDir = [IO.Path]::GetFullPath($OutDir)

$exeSrc = Join-Path $here "build\doomforge.exe"
$wvSrc = Join-Path $here "build\WebView2Loader.dll"

if ((-not (Test-Path $exeSrc)) -or (-not (Test-Path $wvSrc))) {
    if ($NoBuild) {
        throw "build\doomforge.exe or build\WebView2Loader.dll missing and -NoBuild was specified."
    }
    & (Join-Path $here "build.ps1")
    if ($LASTEXITCODE -ne 0) {
        throw "build.ps1 failed with exit code $LASTEXITCODE"
    }
}

if (Test-Path $OutDir) {
    Remove-Item -LiteralPath $OutDir -Recurse -Force
}
New-Item -ItemType Directory -Force $OutDir | Out-Null

# 1. Core runtime binaries and top-level documentation
Copy-Item -LiteralPath $exeSrc -Destination (Join-Path $OutDir "doomforge.exe") -Force
Copy-Item -LiteralPath $wvSrc -Destination (Join-Path $OutDir "WebView2Loader.dll") -Force
Copy-Item -LiteralPath (Join-Path $here "LICENSE") -Destination (Join-Path $OutDir "LICENSE") -Force
Copy-Item -LiteralPath (Join-Path $here "README.md") -Destination (Join-Path $OutDir "README.md") -Force

# 1b. Desktop IDE web assets and shared studio.css theme tokens
$uiWebSrc = Join-Path $here "src\ui\web"
$uiWebDst = Join-Path $OutDir "ui\web"
$uiSharedDst = Join-Path $OutDir "ui\shared"
New-Item -ItemType Directory -Force $uiWebDst | Out-Null
New-Item -ItemType Directory -Force $uiSharedDst | Out-Null
$allowedUiExts = @(".html", ".css", ".js")
Get-ChildItem -LiteralPath $uiWebSrc -Recurse -File | Where-Object {
    $allowedUiExts -contains $_.Extension.ToLowerInvariant()
} | ForEach-Object {
    $relUi = $_.FullName.Substring($uiWebSrc.Length + 1)
    $dstFile = Join-Path $uiWebDst $relUi
    $dstParent = Split-Path -Parent $dstFile
    if (-not (Test-Path -LiteralPath $dstParent)) {
        New-Item -ItemType Directory -Force $dstParent | Out-Null
    }
    Copy-Item -LiteralPath $_.FullName -Destination $dstFile -Force
}
Copy-Item -LiteralPath (Join-Path $here "third_party\snapmap_format\src\ui\webview\studio.css") `
    -Destination (Join-Path $uiSharedDst "studio.css") -Force

# 2. Pure-Python Blender 4.2-5.3+ Extension ZIP (explicit forward slashes, zero __pycache__/.pyc)
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

$blenderSrcDir = Join-Path $here "integrations\blender\io_snapmap_studio"
$blenderOutDir = Join-Path $OutDir "integrations\blender"
New-Item -ItemType Directory -Force $blenderOutDir | Out-Null
$blenderZipPath = Join-Path $blenderOutDir "io_snapmap_studio.zip"

$allowedBlenderExts = @(".toml", ".py")
$blenderFiles = @(Get-ChildItem -LiteralPath $blenderSrcDir -Recurse -File | Where-Object {
    $rel = $_.FullName.Substring($blenderSrcDir.Length + 1)
    ($rel -notmatch '(^|[\\/])__pycache__([\\/]|$)') -and
    ($allowedBlenderExts -contains $_.Extension.ToLowerInvariant())
} | Sort-Object FullName)

if ($blenderFiles.Count -eq 0) {
    throw "No Blender extension source files found under $blenderSrcDir"
}

$zipFs = [IO.File]::Open($blenderZipPath, [IO.FileMode]::Create, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
try {
    $archive = New-Object IO.Compression.ZipArchive($zipFs, [IO.Compression.ZipArchiveMode]::Create, $false)
    try {
        foreach ($bf in $blenderFiles) {
            $relSub = $bf.FullName.Substring($blenderSrcDir.Length + 1).Replace('\', '/')
            $entryName = "io_snapmap_studio/$relSub"
            $entry = $archive.CreateEntry($entryName, [IO.Compression.CompressionLevel]::Optimal)
            $inBytes = [IO.File]::ReadAllBytes($bf.FullName)
            $es = $entry.Open()
            try {
                $es.Write($inBytes, 0, $inBytes.Length)
            } finally {
                $es.Dispose()
            }
        }
    } finally {
        $archive.Dispose()
    }
} finally {
    $zipFs.Dispose()
}

# 3. TrenchBroom GameConfig + FGD + procedural Icon.png and 256x256 tools\*.png proxies
$tbTargetDir = Join-Path $OutDir "integrations\trenchbroom\DOOM2016_SnapmapPlus"
$tbInstaller = Join-Path $here "integrations\trenchbroom\SnapmapPlus\install_trenchbroom.ps1"
& $tbInstaller -TargetDir $tbTargetDir
if (($null -ne $LASTEXITCODE) -and ($LASTEXITCODE -ne 0)) {
    throw "install_trenchbroom.ps1 failed with exit code $LASTEXITCODE"
}

# 4. Deterministic SHA256SUMS.txt manifest (sorted by forward-slash relative path)
$sumsPath = Join-Path $OutDir "SHA256SUMS.txt"
$distFiles = @(Get-ChildItem -LiteralPath $OutDir -Recurse -File |
    Where-Object { $_.FullName -ine $sumsPath } |
    ForEach-Object {
        [PSCustomObject]@{
            FullPath = $_.FullName
            RelPath  = $_.FullName.Substring($OutDir.Length + 1).Replace('\', '/')
        }
    } | Sort-Object RelPath)

$sha = [System.Security.Cryptography.SHA256]::Create()
$sb = New-Object System.Text.StringBuilder
try {
    foreach ($item in $distFiles) {
        $fs = [IO.File]::OpenRead($item.FullPath)
        try {
            $hash = [BitConverter]::ToString($sha.ComputeHash($fs)).Replace('-', '').ToLowerInvariant()
        } finally {
            $fs.Dispose()
        }
        [void]$sb.Append("$hash  $($item.RelPath)`n")
    }
} finally {
    $sha.Dispose()
}
[IO.File]::WriteAllBytes($sumsPath, [System.Text.Encoding]::ASCII.GetBytes($sb.ToString()))

Write-Host "[package] Assembled $($distFiles.Count) files into $OutDir"
