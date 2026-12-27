# gen_snapmap_lua_catalog.ps1 -- Generate zero-drift pure 7-bit ASCII C catalog
# header (src/common/snapmap_lua_catalog.gen.inc) from third_party/snapmap_format.
# Run with -Check to verify the committed generated file matches upstream.
param([switch]$Check)
$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$sdkRoot = Join-Path $repo "third_party\snapmap_format\src\sdk"
$apiRoot = Join-Path $sdkRoot "api"
$kitFile = Join-Path $sdkRoot "lua\kit_types.json"
$outFile = Join-Path $repo "src\common\snapmap_lua_catalog.gen.inc"

if (-not (Test-Path $apiRoot)) { throw "Missing $apiRoot" }
if (-not (Test-Path $kitFile)) { throw "Missing $kitFile" }

function Escape-CStr([string]$s) {
    if ($null -eq $s) { return "" }
    $sb = New-Object System.Text.StringBuilder
    foreach ($ch in $s.ToCharArray()) {
        $code = [int]$ch
        if ($ch -eq '\') { [void]$sb.Append('\\') }
        elseif ($ch -eq '"') { [void]$sb.Append('\"') }
        elseif ($ch -eq "`n") { [void]$sb.Append(' ') }
        elseif ($ch -eq "`r") { }
        elseif ($ch -eq "`t") { [void]$sb.Append(' ') }
        elseif ($code -ge 32 -and $code -le 126) { [void]$sb.Append($ch) }
        else { [void]$sb.Append(' ') }
    }
    return $sb.ToString().Trim()
}

function Join-Args($arr) {
    if (-not $arr) { return "" }
    $parts = @()
    foreach ($a in $arr) {
        $nm = if ($a.name) { [string]$a.name } else { "arg" }
        $ty = if ($a.type) { [string]$a.type } else { "any" }
        $opt = if ($a.optional -eq $true) { "?" } else { "" }
        $parts += "${nm}:${ty}${opt}"
    }
    return ($parts -join ";")
}

function Join-Returns($arr) {
    if (-not $arr) { return "" }
    $parts = @()
    foreach ($r in $arr) {
        if ($r -is [string]) { $parts += $r }
        elseif ($r.type) { $parts += [string]$r.type }
        else { $parts += "any" }
    }
    return ($parts -join ";")
}

function Join-Opts($arr) {
    if (-not $arr) { return "" }
    $parts = @()
    foreach ($o in $arr) {
        if ($o.name) {
            $ty = if ($o.type) { [string]$o.type } else { "any" }
            $parts += "$([string]$o.name):${ty}"
        }
    }
    return ($parts -join ";")
}

function Format-Teardown($td) {
    if ($null -eq $td) { return "none" }
    if ($td -is [string]) { return $td }
    if ($td -is [System.Array]) {
        if ($td.Count -eq 0) { return "none" }
        return ($td -join ",")
    }
    return [string]$td
}

$apiFiles = Get-ChildItem -Path $apiRoot -Filter "*.json" -Recurse |
    Where-Object { $_.Name -ne "schema.json" } |
    Sort-Object FullName

$apiRows = New-Object System.Collections.Generic.List[string]
$nsFields = New-Object System.Collections.Generic.List[string]
$nsCount = 0
$hookCount = 0
$arrTdCount = 0
$optsCount = 0

foreach ($f in $apiFiles) {
    $rel = $f.FullName.Substring($apiRoot.Length + 1).Replace('\', '/')
    $mod = if ($rel.Contains('/')) { $rel.Split('/')[0] } else { "core" }
    $j = (Get-Content $f.FullName -Raw) | ConvertFrom-Json

    if ($j.namespaces) {
        foreach ($ns in $j.namespaces) {
            $nsCount++
            $nsName = [string]$ns.name
            $isGlob = if ($ns.global -eq $true) { 1 } else { 0 }
            if ($ns.fields) {
                foreach ($fld in $ns.fields) {
                    $fn = Escape-CStr ([string]$fld.name)
                    $ft = Escape-CStr $(if ($fld.type) { [string]$fld.type } else { "any" })
                    $fd = Escape-CStr ([string]$fld.doc)
                    if ($fd.Length -gt 200) { $fd = $fd.Substring(0, 200) }
                    $nsFields.Add("    { `"$(Escape-CStr $mod)`", `"$(Escape-CStr $nsName)`", $isGlob, `"$fn`", `"$ft`", `"$fd`" },")
                }
            }
        }
    }

    if ($j.api) {
        foreach ($row in $j.api) {
            $form = if ($row.form) { [string]$row.form } else { "field" }
            if ($form -eq "hook") { $hookCount++ }
            if ($row.teardown -is [System.Array]) { $arrTdCount++ }
            if ($row.opts -and $row.opts.Count -gt 0) { $optsCount++ }

            $name = Escape-CStr ([string]$row.name)
            $on = Escape-CStr ([string]$row.on)
            $realm = Escape-CStr $(if ($row.realm) { [string]$row.realm } else { "shared" })
            $cc = if ($row.client_callable -eq $true) { 1 } else { 0 }
            $td = Escape-CStr (Format-Teardown $row.teardown)
            $args = Escape-CStr (Join-Args $row.args)
            $rets = Escape-CStr (Join-Returns $row.returns)
            $hargs = if ($row.handler -and $row.handler.args) { Escape-CStr (Join-Args $row.handler.args) } else { "" }
            $hrets = if ($row.handler -and $row.handler.returns) { Escape-CStr (Join-Returns $row.handler.returns) } else { "" }
            $opts = Escape-CStr (Join-Opts $row.opts)
            $doc = Escape-CStr ([string]$row.doc)
            if ($doc.Length -gt 220) { $doc = $doc.Substring(0, 220) }
            $apiRows.Add("    { `"$(Escape-CStr $mod)`", `"$form`", `"$name`", `"$on`", `"$realm`", $cc, `"$td`", `"$args`", `"$rets`", `"$hargs`", `"$hrets`", `"$opts`", `"$doc`" },")
        }
    }
}

$kt = (Get-Content $kitFile -Raw) | ConvertFrom-Json
$kitRows = New-Object System.Collections.Generic.List[string]
$kitCount = 0
foreach ($kp in $kt.PSObject.Properties) {
    $kitCount++
    $kname = [string]$kp.Name
    $kval = $kp.Value
    $kmodule = if ($kval.module) { [string]$kval.module } else { "" }
    $kalias = if ($kval.alias) { [string]$kval.alias } else { "" }
    if ($kalias) {
        $kitRows.Add("    { `"$(Escape-CStr $kname)`", `"$(Escape-CStr $kmodule)`", `"alias`", `"$(Escape-CStr $kalias)`", `"`", `"`" },")
    }
    if ($kval.types) {
        foreach ($tp in $kval.types.PSObject.Properties) {
            $tname = [string]$tp.Name
            $tval = $tp.Value
            if ($tval -is [System.Management.Automation.PSCustomObject]) {
                foreach ($mp in $tval.PSObject.Properties) {
                    $mname = [string]$mp.Name
                    $msig = Escape-CStr ([string]$mp.Value)
                    $kitRows.Add("    { `"$(Escape-CStr $kname)`", `"$(Escape-CStr $kmodule)`", `"$(Escape-CStr $tname)`", `"$(Escape-CStr $mname)`", `"$msig`", `"`" },")
                }
            }
        }
    }
}

$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("/* Generated by tools/gen_snapmap_lua_catalog.ps1 from third_party/snapmap_format/src/sdk.")
[void]$sb.AppendLine(" * Do not edit manually. Pure 7-bit ASCII. */")
[void]$sb.AppendLine("#ifndef DOOMFORGE_SNAPMAP_LUA_CATALOG_GEN_INC")
[void]$sb.AppendLine("#define DOOMFORGE_SNAPMAP_LUA_CATALOG_GEN_INC")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("#define DF_GEN_API_FILE_COUNT     $($apiFiles.Count)")
[void]$sb.AppendLine("#define DF_GEN_API_ROW_COUNT      $($apiRows.Count)")
[void]$sb.AppendLine("#define DF_GEN_API_HOOK_COUNT     $hookCount")
[void]$sb.AppendLine("#define DF_GEN_API_NS_COUNT       $nsCount")
[void]$sb.AppendLine("#define DF_GEN_API_NS_FIELD_COUNT $($nsFields.Count)")
[void]$sb.AppendLine("#define DF_GEN_API_ARR_TD_COUNT   $arrTdCount")
[void]$sb.AppendLine("#define DF_GEN_API_OPTS_COUNT     $optsCount")
[void]$sb.AppendLine("#define DF_GEN_SDK_KIT_COUNT      $kitCount")
[void]$sb.AppendLine("#define DF_GEN_SDK_MEMBER_COUNT   $($kitRows.Count)")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("typedef struct df_gen_api_row_s {")
[void]$sb.AppendLine("    const char *module;")
[void]$sb.AppendLine("    const char *form;")
[void]$sb.AppendLine("    const char *name;")
[void]$sb.AppendLine("    const char *on;")
[void]$sb.AppendLine("    const char *realm;")
[void]$sb.AppendLine("    int client_callable;")
[void]$sb.AppendLine("    const char *teardown;")
[void]$sb.AppendLine("    const char *args;")
[void]$sb.AppendLine("    const char *returns;")
[void]$sb.AppendLine("    const char *handler_args;")
[void]$sb.AppendLine("    const char *handler_returns;")
[void]$sb.AppendLine("    const char *opts;")
[void]$sb.AppendLine("    const char *doc;")
[void]$sb.AppendLine("} df_gen_api_row_t;")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("typedef struct df_gen_ns_field_s {")
[void]$sb.AppendLine("    const char *module;")
[void]$sb.AppendLine("    const char *ns;")
[void]$sb.AppendLine("    int is_global;")
[void]$sb.AppendLine("    const char *name;")
[void]$sb.AppendLine("    const char *type;")
[void]$sb.AppendLine("    const char *doc;")
[void]$sb.AppendLine("} df_gen_ns_field_t;")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("typedef struct df_gen_kit_member_s {")
[void]$sb.AppendLine("    const char *kit;")
[void]$sb.AppendLine("    const char *module;")
[void]$sb.AppendLine("    const char *owner;")
[void]$sb.AppendLine("    const char *name;")
[void]$sb.AppendLine("    const char *sig;")
[void]$sb.AppendLine("    const char *doc;")
[void]$sb.AppendLine("} df_gen_kit_member_t;")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("static const df_gen_api_row_t DF_GEN_API_ROWS[] = {")
foreach ($l in $apiRows) { [void]$sb.AppendLine($l) }
[void]$sb.AppendLine("};")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("static const df_gen_ns_field_t DF_GEN_NS_FIELDS[] = {")
foreach ($l in $nsFields) { [void]$sb.AppendLine($l) }
[void]$sb.AppendLine("};")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("static const df_gen_kit_member_t DF_GEN_KIT_MEMBERS[] = {")
foreach ($l in $kitRows) { [void]$sb.AppendLine($l) }
[void]$sb.AppendLine("};")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("#endif /* DOOMFORGE_SNAPMAP_LUA_CATALOG_GEN_INC */")

$content = $sb.ToString().Replace("`r`n", "`n")
if ($Check) {
    if (-not (Test-Path $outFile)) {
        Write-Error "Generated catalog missing: $outFile"
        exit 1
    }
    $existing = [IO.File]::ReadAllText($outFile).Replace("`r`n", "`n")
    if ($existing -ne $content) {
        Write-Error "Generated catalog is stale: run tools/gen_snapmap_lua_catalog.ps1"
        exit 1
    }
    Write-Output "snapmap_lua_catalog.gen.inc OK ($($apiRows.Count) APIs, $hookCount hooks, $($nsFields.Count) ns fields, $kitCount kits, $($kitRows.Count) kit members)"
    exit 0
}

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $outFile) | Out-Null
[IO.File]::WriteAllText($outFile, $content, [System.Text.Encoding]::ASCII)
Write-Output "wrote $outFile ($($apiRows.Count) APIs, $hookCount hooks, $($nsFields.Count) ns fields, $arrTdCount array-teardown, $optsCount opts, $kitCount kits, $($kitRows.Count) kit members)"
