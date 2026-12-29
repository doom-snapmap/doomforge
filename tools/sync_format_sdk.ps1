# sync_format_sdk.ps1 -- Vendor the pure Format-2, Rule-46 SDK, Lua 5.4, Zstd,
# and shared studio.css/JS slice from a local snapmap-plus checkout into
# third_party\snapmap_format\ so Doomforge builds with zero Git submodules.
# Strictly excludes hooks, detours, fault_shield, xinput_proxy, installer, and Workshop UI.
# Keep this script pure 7-bit ASCII for Windows PowerShell 5.1 and PowerShell 7.
param(
    [string]$SourceRoot = "",
    [switch]$Check
)
$ErrorActionPreference = "Stop"

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent $here
$dstRoot = Join-Path $repo "third_party\snapmap_format"

if (-not $SourceRoot) {
    if ($env:SNAPHAK_PRODUCT_ROOT) {
        $SourceRoot = $env:SNAPHAK_PRODUCT_ROOT
    } else {
        $lpFile = Join-Path $repo ".local\local-paths.md"
        if (Test-Path -LiteralPath $lpFile) {
            $lpTxt = [IO.File]::ReadAllText($lpFile)
            if ($lpTxt -match '\$SNAPHAK_PRODUCT_ROOT\s*=\s*"([^"]+)"') {
                $SourceRoot = $Matches[1]
            }
        }
    }
}
if (-not $SourceRoot) {
    $sib = Join-Path (Split-Path -Parent $repo) "snapmap-plus"
    if (Test-Path -LiteralPath (Join-Path $sib "src\migrator\sources.txt")) {
        $SourceRoot = $sib
    }
}
if (-not $SourceRoot) {
    throw "Could not locate snapmap-plus source checkout. Pass -SourceRoot <path> or set SNAPHAK_PRODUCT_ROOT."
}

$SourceRoot = [IO.Path]::GetFullPath($SourceRoot)
$spSrc = Join-Path $SourceRoot "src"
$sourcesTxt = Join-Path $spSrc "migrator\sources.txt"
if (-not (Test-Path -LiteralPath $sourcesTxt)) {
    throw "Invalid snapmap-plus SourceRoot '$SourceRoot': missing src\migrator\sources.txt"
}

$coreList = @(Get-Content -LiteralPath $sourcesTxt | Where-Object { $_.Trim() -ne "" })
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

$coreInc = @(
    (Join-Path $spSrc "common"),
    (Join-Path $spSrc "backend"),
    (Join-Path $spSrc "migrator"),
    (Join-Path $spSrc "third_party\lua")
)

$allowedRootPrefix = @(
    "src\common\",
    "src\backend\",
    "src\migrator\",
    "src\third_party\lua\",
    "src\third_party\zstd\",
    "src\third_party\idjxr\"
)

function Test-AllowedVendorPath([string]$Rel) {
    $low = $Rel.ToLowerInvariant().Replace('/', '\')
    foreach ($p in $allowedRootPrefix) {
        if ($low.StartsWith($p)) { return $true }
    }
    return $false
}

# Compute exact recursive C/H closure reachable from Doomforge's core slice + src\ + tests\
$chSeen = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
$stack = [System.Collections.Generic.Stack[string]]::new()

foreach ($s in ($coreList + $coreExtra)) {
    $full = [IO.Path]::GetFullPath((Join-Path $spSrc ($s.Trim().Replace('/', '\'))))
    if (-not [IO.File]::Exists($full)) {
        throw "Missing core source file: $full"
    }
    [void]$stack.Push($full)
}

$dfScanDirs = @((Join-Path $repo "src"), (Join-Path $repo "tests"))
foreach ($scanDir in $dfScanDirs) {
    Get-ChildItem -LiteralPath $scanDir -Recurse -File |
        Where-Object { $_.FullName -notmatch '[\\/]obj[\\/]' -and $_.Extension -in @('.c', '.cpp', '.h', '.hpp') } |
        ForEach-Object {
        $txt = [IO.File]::ReadAllText($_.FullName)
        foreach ($m in [regex]::Matches($txt, '(?m)^\s*#\s*include\s*"([^"]+)"')) {
            $inc = $m.Groups[1].Value
            foreach ($base in (@($_.DirectoryName, (Join-Path $repo "src"), (Join-Path $repo "third_party")) + $coreInc)) {
                $cand = [IO.Path]::GetFullPath([IO.Path]::Combine($base, $inc))
                if ($cand.StartsWith($spSrc + '\', [System.StringComparison]::OrdinalIgnoreCase) -and [IO.File]::Exists($cand)) {
                    $rel = $cand.Substring($SourceRoot.Length + 1)
                    if (Test-AllowedVendorPath $rel) {
                        [void]$stack.Push($cand)
                        break
                    }
                }
            }
        }
    }
}

while ($stack.Count -gt 0) {
    $f = $stack.Pop()
    if (-not $chSeen.Add($f)) { continue }
    $txt = [IO.File]::ReadAllText($f)
    $dirs = @([IO.Path]::GetDirectoryName($f)) + $coreInc
    foreach ($m in [regex]::Matches($txt, '(?m)^\s*#\s*include\s*"([^"]+)"')) {
        $inc = $m.Groups[1].Value
        foreach ($base in $dirs) {
            $cand = [IO.Path]::GetFullPath([IO.Path]::Combine($base, $inc))
            if ($cand.StartsWith($spSrc + '\', [System.StringComparison]::OrdinalIgnoreCase) -and [IO.File]::Exists($cand)) {
                $rel = $cand.Substring($SourceRoot.Length + 1)
                if (Test-AllowedVendorPath $rel) {
                    [void]$stack.Push($cand)
                    break
                }
            }
        }
    }
}

$relFiles = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
[void]$relFiles.Add("LICENSE")
[void]$relFiles.Add("src\migrator\sources.txt")

foreach ($abs in $chSeen) {
    [void]$relFiles.Add($abs.Substring($SourceRoot.Length + 1))
}

$webviewAssets = @(
    "src\ui\webview\studio.css",
    "src\ui\webview\schema_slice.js",
    "src\ui\webview\decl_language.js",
    "src\ui\webview\typed_inspector.js",
    "src\ui\webview\page_keys.js"
)
foreach ($wa in $webviewAssets) {
    $fullWa = Join-Path $SourceRoot $wa
    if (-not [IO.File]::Exists($fullWa)) {
        throw "Missing shared webview asset: $fullWa"
    }
    [void]$relFiles.Add($wa)
}

$sdkRoot = Join-Path $spSrc "sdk"
Get-ChildItem -LiteralPath $sdkRoot -Recurse -File | ForEach-Object {
    [void]$relFiles.Add($_.FullName.Substring($SourceRoot.Length + 1))
}

$sortedRels = @($relFiles | Sort-Object)

$upstreamCommit = "unknown"
try {
    $gitOut = & git -C $SourceRoot rev-parse HEAD 2>$null
    if ($LASTEXITCODE -eq 0 -and $gitOut) {
        $upstreamCommit = ([string]$gitOut).Trim()
    }
} catch {}

if ($Check) {
    $drifted = [System.Collections.Generic.List[string]]::new()
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        foreach ($rel in $sortedRels) {
            $srcF = Join-Path $SourceRoot $rel
            $dstF = Join-Path $dstRoot $rel
            if (-not [IO.File]::Exists($dstF)) {
                $drifted.Add("missing: $rel")
                continue
            }
            $sFs = [IO.File]::OpenRead($srcF)
            try { $sh = [BitConverter]::ToString($sha.ComputeHash($sFs)).Replace('-', '') } finally { $sFs.Dispose() }
            $dFs = [IO.File]::OpenRead($dstF)
            try { $dh = [BitConverter]::ToString($sha.ComputeHash($dFs)).Replace('-', '') } finally { $dFs.Dispose() }
            if ($sh -ne $dh) {
                $drifted.Add("changed: $rel")
            }
        }
    } finally {
        $sha.Dispose()
    }
    if ($drifted.Count -gt 0) {
        Write-Host ("[sync_format_sdk] drift detected ({0} file(s)):" -f $drifted.Count)
        $drifted | Select-Object -First 20 | ForEach-Object { Write-Host "  $_" }
        exit 1
    }
    Write-Host ("[sync_format_sdk] OK ({0} files match {1})" -f $sortedRels.Count, $upstreamCommit)
    exit 0
}

if (Test-Path -LiteralPath $dstRoot) {
    Remove-Item -LiteralPath $dstRoot -Recurse -Force
}
New-Item -ItemType Directory -Force $dstRoot | Out-Null

$totalBytes = 0L
foreach ($rel in $sortedRels) {
    $srcF = Join-Path $SourceRoot $rel
    $dstF = Join-Path $dstRoot $rel
    $dstParent = Split-Path -Parent $dstF
    if (-not (Test-Path -LiteralPath $dstParent)) {
        New-Item -ItemType Directory -Force $dstParent | Out-Null
    }
    Copy-Item -LiteralPath $srcF -Destination $dstF -Force
    $totalBytes += (Get-Item -LiteralPath $dstF).Length
}

$manifestObj = [ordered]@{
    upstream_repo   = "doom-snapmap/snapmap-plus"
    upstream_commit = $upstreamCommit
    file_count      = $sortedRels.Count
    total_bytes     = $totalBytes
}
$manifestJson = ($manifestObj | ConvertTo-Json -Depth 3) + "`n"
[IO.File]::WriteAllText((Join-Path $dstRoot "SYNC_MANIFEST.json"), $manifestJson, [Text.Encoding]::ASCII)

Write-Host ("[sync_format_sdk] vendored {0} files ({1:N2} MB) from {2} into third_party\snapmap_format" -f $sortedRels.Count, ($totalBytes / 1MB), $upstreamCommit)

$genCat = Join-Path $here "gen_snapmap_lua_catalog.ps1"
if (Test-Path -LiteralPath $genCat) {
    & $genCat
    if ($LASTEXITCODE -ne 0) { throw "gen_snapmap_lua_catalog.ps1 failed" }
}
$genDeclCat = Join-Path $here "gen_snapmap_decl_catalog.ps1"
if (Test-Path -LiteralPath $genDeclCat) {
    & $genDeclCat
    if ($LASTEXITCODE -ne 0) { throw "gen_snapmap_decl_catalog.ps1 failed" }
}
