# gen_snapmap_decl_catalog.ps1 -- Generate zero-drift pure 7-bit ASCII C catalog
# header (src/common/snapmap_decl_catalog.gen.inc) by parsing the Format-2,
# Rule-46, Graphics SDK, and Frontier C compilers under third_party/snapmap_format.
# Run with -Check to verify the committed generated file matches upstream C sources.
param([switch]$Check)
$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$backendRoot = Join-Path $repo "third_party\snapmap_format\src\backend"
$outFile = Join-Path $repo "src\common\snapmap_decl_catalog.gen.inc"

$reqFiles = @(
    "sdkwords.h",
    "sdk_archetype_defs.inc",
    "modenemy.c",
    "enemy_placement.h",
    "sdk_weapon.c",
    "sdk_weapon_rig.h",
    "sdk_logic_node.c",
    "sdk_frontier.c",
    "modlook.c",
    "modeffect.c",
    "modenv.c",
    "modwound.c",
    "modbundle_player.inc",
    "module_source.inc"
)
foreach ($rf in $reqFiles) {
    $fp = Join-Path $backendRoot $rf
    if (-not (Test-Path -LiteralPath $fp)) {
        throw "Missing Format-2 backend source: $fp"
    }
}

function Escape-CStr([string]$s) {
    if ($null -eq $s) { return "" }
    $sb = New-Object System.Text.StringBuilder
    foreach ($ch in $s.ToCharArray()) {
        $code = [int]$ch
        if ($ch -eq '\') { [void]$sb.Append('\\') }
        elseif ($ch -eq '"') { [void]$sb.Append('\"') }
        elseif ($ch -eq "`n") { [void]$sb.Append('\n') }
        elseif ($ch -eq "`r") { }
        elseif ($ch -eq "`t") { [void]$sb.Append('    ') }
        elseif ($code -ge 32 -and $code -le 126) { [void]$sb.Append($ch) }
        else { [void]$sb.Append(' ') }
    }
    return $sb.ToString()
}

function Escape-DocStr([string]$s) {
    if ($null -eq $s) { return "" }
    return (Escape-CStr ($s -replace "\r?\n", " " -replace "\s+", " ").Trim())
}

function Read-Backend([string]$rel) {
    return [IO.File]::ReadAllText((Join-Path $backendRoot $rel))
}

# 1. Parse SDK_WORDS(X) from sdkwords.h
$sdkWords = @{}
$txtWords = Read-Backend "sdkwords.h"
foreach ($m in [regex]::Matches($txtWords, 'X\(\s*([A-Z0-9_]+)\s*,\s*"([^"]+)"\s*\)')) {
    $id = "SDK_" + $m.Groups[1].Value
    $sdkWords[$id] = $m.Groups[2].Value
}
if ($sdkWords.Count -lt 80) {
    throw "Failed to parse SDK_WORDS from sdkwords.h (got $($sdkWords.Count))"
}

$archRows = New-Object System.Collections.Generic.List[object]
$subRows  = New-Object System.Collections.Generic.List[object]
$fldRows  = New-Object System.Collections.Generic.List[object]
$standinRows = New-Object System.Collections.Generic.List[object]

function Add-Arch([string]$Name, [int]$Tier, [string]$Folder, [string]$LoweredClass,
                  [string]$BaseDecl, [string]$Tone, [string]$Icon, [string]$Doc, [string]$Snippet) {
    $archRows.Add([pscustomobject]@{
        name = $Name; tier = $Tier; folder = $Folder; lowered_class = $LoweredClass;
        base_decl = $BaseDecl; tone = $Tone; icon = $Icon; doc = $Doc; snippet = $Snippet
    })
}

function Add-Sub([string]$Arch, [string]$Name, [int]$TakesName, [string]$Doc) {
    $subRows.Add([pscustomobject]@{
        arch = $Arch; name = $Name; takes_name = $TakesName; doc = $Doc
    })
}

function Add-Fld([string]$Arch, [string]$Sub, [string]$Name, [string]$ValType,
                 [string]$AssetNs, [string]$DefVal, [string]$LoweredPath,
                 [string]$Doc, [int]$Req, [string]$EnumCsv) {
    $fldRows.Add([pscustomobject]@{
        arch = $Arch; sub = $Sub; name = $Name; val_type = $ValType;
        asset_ns = $AssetNs; def_val = $DefVal; lowered_path = $LoweredPath;
        doc = $Doc; req = $Req; enum_csv = $EnumCsv
    })
}

# 2. Parse sdk_archetype_defs.inc (Level-1 k_sdk_archetypes + Frontier k_sdk_frontier_defs)
$txtArchDefs = Read-Backend "sdk_archetype_defs.inc"
$lvl1FieldArrays = @{}
foreach ($fm in [regex]::Matches($txtArchDefs, '(?s)static\s+const\s+sh_sdk_archetype_field\s+(k_arch_[a-z0-9_]+_fields)\[\]\s*=\s*\{(.*?)\};')) {
    $arrName = $fm.Groups[1].Value
    $body = $fm.Groups[2].Value
    $list = New-Object System.Collections.Generic.List[object]
    foreach ($rm in [regex]::Matches($body, '\{([^\}]+)\}')) {
        $rowTxt = $rm.Groups[1].Value
        $parts = @($rowTxt.Split(',') | ForEach-Object { $_.Trim() })
        if ($parts.Count -lt 7) { continue }
        $fn = $parts[0].Trim('"')
        $dp1 = if ($parts[1] -eq "NULL") { "" } else { $parts[1].Trim('"') }
        $dp2 = if ($parts[2] -eq "NULL") { "" } else { $parts[2].Trim('"') }
        $ft  = $parts[3]
        $dv  = if ($parts[4] -eq "NULL") { "" } else { $parts[4].Trim('"') }
        $tdt = if ($parts[5] -eq "NULL") { "" } else { $parts[5].Trim('"') }
        $flg = $parts[6]
        $list.Add([pscustomobject]@{
            name = $fn; dp1 = $dp1; dp2 = $dp2; ft = $ft; def_val = $dv; tdt = $tdt; flg = $flg
        })
    }
    $lvl1FieldArrays[$arrName] = $list
}

$lvl1ToneMap = @{
    "prop" = "entity"; "light" = "fx"; "trigger" = "logic"; "volume" = "logic";
    "pickup" = "weapon"; "fx_emitter" = "fx"; "door" = "world"; "hazard" = "fx"; "entity" = "entity"
}
$lvl1IconMap = @{
    "prop" = "cube"; "light" = "sun"; "trigger" = "bolt"; "volume" = "box";
    "pickup" = "plus"; "fx_emitter" = "spark"; "door" = "door"; "hazard" = "flame"; "entity" = "cube"
}
$lvl1FolderMap = @{
    "prop" = "entities/props/"; "light" = "entities/lights/"; "trigger" = "entities/triggers/";
    "volume" = "entities/volumes/"; "pickup" = "entities/pickups/"; "fx_emitter" = "entities/fx/";
    "door" = "entities/doors/"; "hazard" = "entities/hazards/"; "entity" = "entities/"
}

$mLvl1Block = [regex]::Match($txtArchDefs, '(?s)static\s+const\s+sh_sdk_archetype\s+k_sdk_archetypes\[\]\s*=\s*\{(.*?)\n\};')
if (-not $mLvl1Block.Success) { throw "Failed to parse k_sdk_archetypes in sdk_archetype_defs.inc" }

foreach ($am in [regex]::Matches($mLvl1Block.Groups[1].Value, '(?s)\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*("[^"]+"|NULL)\s*,\s*ARCH_FIELDS\((k_arch_[a-z0-9_]+_fields)\)')) {
    $aName = $am.Groups[1].Value
    $aBase = $am.Groups[2].Value
    $aCls  = if ($am.Groups[3].Value -eq "NULL") { "idProp_Coop" } else { $am.Groups[3].Value.Trim('"') }
    $fSym  = $am.Groups[4].Value

    $tone = if ($lvl1ToneMap[$aName]) { $lvl1ToneMap[$aName] } else { "entity" }
    $icon = if ($lvl1IconMap[$aName]) { $lvl1IconMap[$aName] } else { "cube" }
    $fldr = if ($lvl1FolderMap[$aName]) { $lvl1FolderMap[$aName] } else { "entities/" }
    $doc  = "Level-1 zero-Lua Format-2 $aName tile (base: $aBase, class: $aCls)."
    $snip = "type $aName`nname `"Custom $aName`"`ntoybox yes`n"
    Add-Arch $aName 1 $fldr $aCls $aBase $tone $icon $doc $snip

    $hasName = $false
    foreach ($f in $lvl1FieldArrays[$fSym]) {
        if ($f.name -eq "name") { $hasName = $true }
        $vt = switch ($f.ft) {
            "SH_ARCH_FT_STRING" { "string" }
            "SH_ARCH_FT_DECL"   { "asset" }
            "SH_ARCH_FT_NUMBER" { "number" }
            "SH_ARCH_FT_INT"    { "int" }
            "SH_ARCH_FT_BOOL"   { "bool" }
            "SH_ARCH_FT_VEC3"   { "vec3" }
            "SH_ARCH_FT_COLOR"  { "color" }
            default             { "string" }
        }
        $ns = ""
        if ($f.tdt) { $ns = $f.tdt.ToLowerInvariant() }
        elseif ($f.name -eq "model") { $ns = "model" }
        elseif ($f.name -eq "animweb") { $ns = "animweb" }
        elseif ($f.name -eq "icon") { $ns = "image" }
        elseif ($f.name -eq "base") { $ns = "entitydef" }

        $enumCsv = ""
        if ($f.name -eq "physics") {
            $vt = "enum"
            $enumCsv = "CLIPMODEL_AUTO;CLIPMODEL_BOX;CLIPMODEL_CYLINDER;CLIPMODEL_SPHERE;CLIPMODEL_NONE"
        } elseif ($f.name -eq "filter") {
            $vt = "enum"
            $enumCsv = "PLAYER;AI;ALL;DEMON_PLAYER;PROJECTILE"
        } elseif ($f.name -eq "light_type") {
            $vt = "enum"
            $enumCsv = "LIGHT_POINT;LIGHT_SPOT;LIGHT_AREA"
        }

        $lpath = if ($f.dp1 -and $f.dp2) { "$($f.dp1), $($f.dp2)" } elseif ($f.dp1) { $f.dp1 } else { "" }
        $fdoc = if ($lpath) {
            "Format-2 $aName '$($f.name)' field. Lowers to edit.$($f.dp1)."
        } elseif ($f.flg -eq "SH_ARCH_FF_INHERIT") {
            "Parent DOOM 2016 entityDef to inherit from (default: $aBase)."
        } else {
            "Format-2 $aName metadata field '$($f.name)'."
        }
        Add-Fld $aName "" $f.name $vt $ns $f.def_val $f.dp1 $fdoc 0 $enumCsv
    }
    if ($hasName) {
        Add-Fld $aName "" "title" "string" "" "" "displayName" "Alias for 'name' display title." 0 ""
    }
    Add-Sub $aName "edit" 0 "Escape-hatch DOOM 2016 reflected entityDef edit block ($aCls)."
}

# 3. Parse modenemy.c + enemy_placement.h (`type enemy`)
$txtEnemy = Read-Backend "modenemy.c"
$txtPlace = Read-Backend "enemy_placement.h"
$mStandins = [regex]::Match($txtEnemy, '(?s)static\s+const\s+standin_spec\s+k_standins\[\]\s*=\s*\{(.*?)\};')
if (-not $mStandins.Success) { throw "Failed to parse k_standins in modenemy.c" }

$standinKeys = New-Object System.Collections.Generic.List[string]
$standinDocParts = New-Object System.Collections.Generic.List[string]
foreach ($sm in [regex]::Matches($mStandins.Groups[1].Value, '\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)\s*\}')) {
    $sk = $sm.Groups[1].Value
    $sInh = $sm.Groups[2].Value
    $sBeh = $sm.Groups[3].Value
    $sThr = $sm.Groups[4].Value
    $sMap = [int]$sm.Groups[5].Value
    $sChn = [int]$sm.Groups[6].Value
    $sHgt = $sm.Groups[7].Value
    $sFov = $sm.Groups[8].Value
    $standinKeys.Add($sk)
    $standinDocParts.Add("$sk ($sInh, h=$sHgt, fov=$sFov)")
    $standinRows.Add([pscustomobject]@{
        key = $sk; inherit_def = $sInh; behavior = $sBeh; threat = $sThr;
        mappings = $sMap; chainsaw_ms = $sChn; height = $sHgt; fov = $sFov
    })
}
if ($standinKeys.Count -ne 12) {
    throw "Expected 12 standins in modenemy.c, got $($standinKeys.Count)"
}
$standinCsv = ($standinKeys -join ";")
$standinSummary = ($standinDocParts -join ", ")

# Fuel enum from monster_type_for_fuel in modenemy.c
$fuelVals = New-Object System.Collections.Generic.List[string]
foreach ($fm in [regex]::Matches($txtEnemy, 'fuel\s*==\s*(\d+)')) {
    $fv = $fm.Groups[1].Value
    if (-not $fuelVals.Contains($fv)) { $fuelVals.Add($fv) }
}
$fuelCsv = ($fuelVals -join ";")

Add-Arch "enemy" 2 "entities/ai/" "idAI2" "ai/demon/imp_coop" "enemy" "skull" `
    "Format-2 custom AI demon/actor compiled by modenemy.c into idAI2 entityDef + horde_enemy_tracking + glory-kill/chainsaw/burnaway decls." `
    "type enemy`nname `"Custom Demon`"`nstandin hellknight`nhealth 900`nchainsaw_fuel 3`ntoybox yes`n"

Add-Fld "enemy" "" "name" "string" "" "" "npcName" "Display name and Toybox card title (lowers to edit.npcName)." 1 ""
Add-Fld "enemy" "" "standin" "enum" "" "imp" "" "Stock DOOM 2016 donor stand-in rig/FSM: $standinSummary." 0 $standinCsv
Add-Fld "enemy" "" "health" "number" "" "" "aiHealth.components.components[0].max" "Starting and maximum hit points (> 0)." 0 ""
Add-Fld "enemy" "" "model" "asset" "md6" "" "renderModelInfo.model" "MD6 character mesh declaration (.md6 / md6Def)." 0 ""
Add-Fld "enemy" "" "animweb" "asset" "animweb" "" "aiConstants.animation.animWebs.animWebs[0]" "Custom animWeb declaration override." 0 ""
Add-Fld "enemy" "" "fx" "asset" "fx" "" "fxDecl" "Custom actor FX declaration (overrides automatic burnaway fx when set)." 0 ""
Add-Fld "enemy" "" "gore" "asset" "goregraph" "" "goreComponent.goreGraph" "Gore graph declaration driving 20-sphere living wounds and dismemberment." 0 ""
Add-Fld "enemy" "" "damage" "asset" "entitydamage" "" "actorEditable.entityDamageComponent.entityDamage" "Hit-zone entityDamage declaration." 0 ""
Add-Fld "enemy" "" "behavior" "asset" "aibehavior" "" "aiEditable.behaviors.decl" "Base idDeclAIBehavior tree declaration." 0 ""
Add-Fld "enemy" "" "targeting" "asset" "targeting" "" "targetingDecl" "Aim-assist and weakpoint targeting declaration." 0 ""
Add-Fld "enemy" "" "fov" "number" "" "120" "aiEditable.perception.fieldOfView.value" "Sight perception field-of-view cone in degrees (10..360)." 0 ""
Add-Fld "enemy" "" "height" "number" "" "76" "" "Actor height in DOOM units (scales derived teleport-in FX scalar = height / 144)." 0 ""
Add-Fld "enemy" "" "chainsaw_fuel" "enum" "" "1" "monsterType" "Chainsaw pips required to bisect actor (1=fodder, 3=heavy, 5=baron, 10=boss)." 0 $fuelCsv
Add-Fld "enemy" "" "drops" "yes_no" "" "yes" "lootDropComponent.droppableItems" "Spawn SnapMap co-op health/armor/ammo pinata drops on kill or glory kill (yes/no)." 0 "yes;no"
Add-Fld "enemy" "" "burnaway" "yes_no" "" "yes" "fxDecl" "Synthesize stock-convention deathfadeopacity burnaway corpse dissolve FX (yes/no)." 0 "yes;no"
Add-Fld "enemy" "" "teleport_in" "yes_no" "" "yes" "aiEditable.spawnSettings.spawnFXEntityDef" "Synthesize height-scaled hell portal teleport-in spawn FX (yes/no)." 0 "yes;no"
Add-Fld "enemy" "" "stagger" "yes_no" "" "yes" "aiEditable.staggerEnabled" "Enable stagger pain state and glory-kill highlight window (yes/no)." 0 "yes;no"
Add-Fld "enemy" "" "scripted_combat" "yes_no" "" "yes" "aiEditable.tempMemoryData" "Park native attack selection under smp_scripted_combat for Lua brains (yes/no)." 0 "yes;no"
Add-Fld "enemy" "" "toybox" "yes_no" "" "no" "" "Expose this demon as a placeable SnapMap Toybox card and encounter actor (yes/no)." 0 "yes;no"
Add-Fld "enemy" "" "description" "string" "" "" "" "SnapMap Toybox card description text or #str_ key." 0 ""
Add-Fld "enemy" "" "category" "string" "" "" "" "SnapMap Toybox category label or #str_snapentity_category_* key." 0 ""
Add-Fld "enemy" "" "tab" "string" "" "" "" "SnapMap Toybox metacategory tab override." 0 ""
Add-Fld "enemy" "" "icon" "asset" "image" "" "" "SnapMap Toybox icon texture path." 0 ""
Add-Fld "enemy" "" "head_joint" "asset" "joint" "" "" "Skeleton head joint name used to synthesize automatic headshot hit-group & targeting decls." 0 ""
Add-Fld "enemy" "" "headshot_scale" "number" "" "2" "" "Headshot damage multiplier applied to synthesized head_joint hit group (> 0)." 0 ""
Add-Sub "enemy" "edit" 0 "Escape-hatch DOOM 2016 reflected idAI2 entityDef edit block."

# 4. Parse sdk_weapon.c + sdk_weapon_rig.h (`type weapon`)
$txtWpn = Read-Backend "sdk_weapon.c"
$wpnBase = "weapon/player/coop/loadout/pistol_mp_base"
if ($txtWpn -match '#define\s+DEFAULT_WEAPON_BASE\s+"([^"]+)"') { $wpnBase = $Matches[1] }

Add-Arch "weapon" 2 "weapons/" "idDeclWeapon" $wpnBase "weapon" "crosshair" `
    "Format-2 custom weapon family compiled by sdk_weapon.c into idDeclWeapon, viewmodel hands_subweb rig, mod variants, and co-op pickup spawner." `
    "type weapon`nname `"Custom Rifle`"`nbase `"$wpnBase`"`nslot 2`ntoybox yes`n"

Add-Fld "weapon" "" "name" "string" "" "" "displayName" "Weapon display name and Toybox pickup card title." 1 ""
Add-Fld "weapon" "" "base" "asset" "weapon" $wpnBase "" "Base stock DOOM 2016 weapon decl to inherit from." 0 ""
Add-Fld "weapon" "" "family" "string" "" "" "" "Logical weapon family grouping identifier." 0 ""
Add-Fld "weapon" "" "slot" "int" "" "2" "" "Weapon wheel inventory slot index." 0 ""
Add-Fld "weapon" "" "ammo" "asset" "ammo" "" "ammoType" "Ammo decl consumed per shot (lowers to edit.ammoType)." 0 ""
Add-Fld "weapon" "" "starting_ammo" "int" "" "" "startingAmmo" "Initial ammo granted on pickup (lowers to edit.startingAmmo)." 0 ""
Add-Fld "weapon" "" "fire_interval" "number" "" "" "fireInterval" "Milliseconds or seconds between shots (lowers to edit.fireInterval)." 0 ""
Add-Fld "weapon" "" "viewmodel" "asset" "md6" "" "handsModelMD6" "First-person viewmodel .md6 path (or open a viewmodel { ... } rig block)." 0 ""
Add-Fld "weapon" "" "worldmodel" "asset" "md6" "" "worldModelMD6" "Third-person co-op worldmodel .md6 / .bmodel path." 0 ""
Add-Fld "weapon" "" "pickup_model" "asset" "model" "" "pickupModel" "World pickup mesh path." 0 ""
Add-Fld "weapon" "" "subweb" "string" "" "" "playerSubWeb" "First-person hands animWeb subweb state name." 0 ""
Add-Fld "weapon" "" "reticle" "asset" "weaponreticle" "" "reticle" "HUD weaponReticle decl path." 0 ""
Add-Fld "weapon" "" "fx" "asset" "fx" "" "fxDecl" "First-person muzzle/weapon FX decl." 0 ""
Add-Fld "weapon" "" "fx_3rd" "asset" "fx" "" "thirdPersonFxDecl" "Third-person weapon FX decl." 0 ""
Add-Fld "weapon" "" "secondary" "string" "" "" "" "Secondary fire mode or linked weapon mod identifier." 0 ""
Add-Fld "weapon" "" "play_intro" "yes_no" "" "no" "playIntroBringup" "Play first-time intro bringup animation on pickup (yes/no)." 0 "yes;no"
Add-Fld "weapon" "" "play_pickup_animation" "yes_no" "" "yes" "playPickupAnimation" "Play weapon pickup animation when collected (yes/no)." 0 "yes;no"
Add-Fld "weapon" "" "description" "string" "" "" "" "SnapMap Toybox pickup description." 0 ""
Add-Fld "weapon" "" "category" "string" "" "" "" "SnapMap Toybox category label or #str_ key." 0 ""
Add-Fld "weapon" "" "icon" "asset" "image" "" "" "SnapMap Toybox weapon icon texture." 0 ""
Add-Fld "weapon" "" "toybox" "yes_no" "" "yes" "" "Expose weapon pickup spawner in the SnapMap Toybox (yes/no)." 0 "yes;no"

Add-Sub "weapon" "viewmodel" 0 "First-person viewmodel MD6 rig, muzzle/attach sockets, and additive hands_subweb animation clips."
Add-Fld "weapon" "viewmodel" "model" "asset" "md6" "" "handsModelMD6" "Viewmodel weapon .md6 mesh." 1 ""
Add-Fld "weapon" "viewmodel" "hands" "asset" "md6" "" "" "Optional custom first-person hands .md6 mesh." 0 ""
Add-Fld "weapon" "viewmodel" "body" "asset" "md6" "" "" "Optional first-person lower body .md6 mesh." 0 ""
Add-Fld "weapon" "viewmodel" "attach" "asset" "joint" "" "" "Hands skeleton joint to bind weapon root onto." 0 ""
Add-Fld "weapon" "viewmodel" "muzzle" "asset" "joint" "" "" "Weapon skeleton joint for muzzle flash FX and projectile origin." 0 ""
Add-Fld "weapon" "viewmodel" "clip" "string" "" "" "" "Named animation clip block: clip <state> { animation ... fps ... loop ... at <frame> <cue> }." 0 ""

Add-Sub "weapon" "clip" 1 "Named viewmodel state animation clip and frame-accurate cues (fire, reload, sound, hide, show, fx, event)."
Add-Fld "weapon" "clip" "animation" "asset" "anim" "" "" "Hands/weapon .md6anim clip path under animations/." 1 ""
Add-Fld "weapon" "clip" "view_animation" "asset" "anim" "" "" "Synchronized weapon-skeleton .md6anim clip path." 0 ""
Add-Fld "weapon" "clip" "fps" "number" "" "30" "" "Playback rate in frames per second (> 0)." 0 ""
Add-Fld "weapon" "clip" "loop" "yes_no" "" "no" "" "Loop clip playback continuously (yes/no)." 0 "yes;no"
Add-Fld "weapon" "clip" "at" "int" "" "" "" "Frame cue: at <frame> fire|reload|sound|hide|show|fx|event [arg]." 0 ""

Add-Sub "weapon" "mod" 1 "Named weapon mod variant block (mod <id> { label ... fire_interval ... edit { ... } })."
Add-Fld "weapon" "mod" "label" "string" "" "" "displayName" "Display title of this weapon mod variant." 0 ""
Add-Fld "weapon" "mod" "description" "string" "" "" "" "Description text for this weapon mod variant." 0 ""
Add-Fld "weapon" "mod" "icon" "asset" "image" "" "" "HUD/Toybox icon for this weapon mod variant." 0 ""
Add-Fld "weapon" "mod" "ammo" "asset" "ammo" "" "ammoType" "Override ammo decl for this mod variant." 0 ""
Add-Fld "weapon" "mod" "starting_ammo" "int" "" "" "startingAmmo" "Override starting ammo for this mod variant." 0 ""
Add-Fld "weapon" "mod" "fire_interval" "number" "" "" "fireInterval" "Override fire interval for this mod variant." 0 ""
Add-Fld "weapon" "mod" "fx" "asset" "fx" "" "fxDecl" "Override first-person FX decl for this mod variant." 0 ""
Add-Fld "weapon" "mod" "fx_3rd" "asset" "fx" "" "thirdPersonFxDecl" "Override third-person FX decl for this mod variant." 0 ""
Add-Fld "weapon" "mod" "reticle" "asset" "weaponreticle" "" "reticle" "Override weaponReticle decl for this mod variant." 0 ""
Add-Sub "weapon" "edit" 0 "Escape-hatch DOOM 2016 reflected idDeclWeapon edit block."

# 5. Parse sdk_logic_node.c (`type logic_node`)
Add-Arch "logic_node" 2 "entities/logic/" "idSnapMapLogic_Relay" "snapmaps/logic/relay" "logic" "cpu" `
    "Format-2 custom SnapMap Toybox logic node with typed inputs, outputs, and inspector properties backed by Lua on.signal handlers." `
    "type logic_node`nname `"Custom Node`"`ninputs {`n    in Trigger `"Trigger`"`n}`noutputs {`n    out OnDone `"On Done`"`n}`n"
Add-Fld "logic_node" "" "name" "string" "" "" "displayName" "Display title of the logic node in the SnapMap Toybox." 1 ""
Add-Fld "logic_node" "" "description" "string" "" "" "" "SnapMap Toybox description of what the node does." 0 ""
Add-Fld "logic_node" "" "category" "string" "" "Logic" "" "SnapMap Toybox category tab." 0 ""
Add-Fld "logic_node" "" "icon" "asset" "image" "textures/guis/snapmaps/entity_icons/logic/relay" "" "SnapMap Toybox logic icon texture." 0 ""
Add-Fld "logic_node" "" "toybox" "yes_no" "" "yes" "" "Expose node in the SnapMap Toybox (yes/no)." 0 "yes;no"
Add-Sub "logic_node" "inputs" 0 "Input action pins: in <PinId> `"<Label>`" (dispatched to Lua on.signal)."
Add-Sub "logic_node" "outputs" 0 "Output event pins: out <PinId> `"<Label>`" (fired from Lua entity.emit)."
Add-Sub "logic_node" "properties" 0 "Editable SnapMap property inspector rows: prop <Key> <bool|int|float|string|enum> `"<Label>`" default <v>."

# 6. Parse module_source.inc (`type module`)
Add-Arch "module" 2 "map-modules/" "idSnapMapModule" "" "world" "grid" `
    "Format-2 custom SnapMap architectural room module compiled into .bmodel, .bcm, .baas_monster48/96/128, .sbsp, .ambientsh, and portal blueprint card." `
    "type module`nname `"Custom Arena`"`nsource room`nsize { 2048 2048 512 }`n"
Add-Fld "module" "" "name" "string" "" "" "" "Module card title in the SnapMap module browser." 0 ""
Add-Fld "module" "" "title" "string" "" "" "" "Module card display title (alias of name)." 0 ""
Add-Fld "module" "" "description" "string" "" "" "" "Module card description in the SnapMap module browser." 0 ""
Add-Fld "module" "" "category" "string" "" "" "" "Module browser category tab." 0 ""
Add-Fld "module" "" "tab" "string" "" "" "" "Module browser tab name (alias of category)." 0 ""
Add-Fld "module" "" "source" "enum" "" "room" "" "Geometry source mode: procedural room box, cooked scene .bmodel, or stock donor module." 0 "room;scene;stock"
Add-Fld "module" "" "map" "string" "" "" "" "Stock donor module map path when source is stock." 0 ""
Add-Fld "module" "" "size" "vec3" "" "2048 2048 512" "" "Procedural room dimensions { width depth height } in DOOM units." 0 ""
Add-Fld "module" "" "finish" "asset" "material" "_default" "" "Primary interior wall/floor/ceiling material for source room." 0 ""
Add-Fld "module" "" "sky" "asset" "material" "" "" "Optional ceiling sky portal material for source room." 0 ""
Add-Fld "module" "" "scene" "asset" "model" "" "" "Cooked .bmodel mesh path under meshes/ when source is scene." 0 ""
Add-Fld "module" "" "model" "asset" "model" "" "" "Cooked .bmodel mesh path (alias of scene)." 0 ""
Add-Fld "module" "" "portals" "enum" "" "four_way" "" "Automatic boundary door portal layout preset." 0 "none;north;two_way;four_way"
Add-Fld "module" "" "environment" "asset" "env" "" "" "Default atmosphere environment decl active inside this module." 0 ""
Add-Fld "module" "" "ambient" "asset" "sound" "" "" "Ambient room sound shader loop." 0 ""
Add-Fld "module" "" "collision" "asset" "cm" "" "" "Explicit .bcm collision model override." 0 ""
Add-Fld "module" "" "icon" "asset" "image" "" "" "SnapMap module blueprint browser thumbnail texture." 0 ""
Add-Sub "module" "portal" 0 "Explicit boundary door portal cut and connector socket."
Add-Sub "module" "flight" 0 "3D flyer navigation volume box inside this module."
Add-Sub "module" "anchor" 0 "Named spatial snap anchor point inside this module."
Add-Sub "module" "entity" 0 "Pre-placed ambient world entity spawned with this module."

# 7. Parse modbundle_player.inc (`player_skin`, `hud`, `crosshair`) + `speech` & `episode`
Add-Arch "player_skin" 2 "player/skins/" "idPlayer" "" "entity" "user" `
    "Format-2 player armor/hands skin unit under player/skins/<id>.decl compiled into mod.json player_skins." `
    "type player_skin`nname `"Custom Suit`"`nfirst_person `"meshes/player/hands.md6`"`nthird_person `"meshes/player/body.md6`"`n"
Add-Fld "player_skin" "" "name" "string" "" "" "" "Display name in the SnapMap player skin picker." 1 ""
Add-Fld "player_skin" "" "description" "string" "" "" "" "Description shown for this player skin." 0 ""
Add-Fld "player_skin" "" "first_person" "asset" "md6" "" "" "First-person hands MD6 model path." 0 ""
Add-Fld "player_skin" "" "third_person" "asset" "md6" "" "" "Third-person co-op body MD6 model path." 0 ""
Add-Fld "player_skin" "" "fallback" "enum" "" "default" "" "Stock fallback skin key when models are streaming." 0 "default;bare_hands;praetor"

Add-Arch "hud" 2 "player/huds/" "idHUD" "" "hud" "layout" `
    "Format-2 custom Lua HUD theme unit under player/huds/<id>.decl compiled into mod.json player_huds." `
    "type hud`nname `"Tactical Visor`"`nscript `"scripts/hud_visor.lua`"`n"
Add-Fld "hud" "" "name" "string" "" "" "" "Display name in the SnapMap HUD theme picker." 1 ""
Add-Fld "hud" "" "description" "string" "" "" "" "Description of this HUD theme." 0 ""
Add-Fld "hud" "" "script" "asset" "lua" "" "" "Client-realm Lua HUD draw script under scripts/." 1 ""

Add-Arch "crosshair" 2 "player/crosshairs/" "idHUD_Reticle" "" "hud" "target" `
    "Format-2 custom player crosshair unit under player/crosshairs/<id>.decl compiled into mod.json crosshairs." `
    "type crosshair`nname `"Precision Dot`"`nmaterial `"materials/hud/dot.decl`"`nsize 24`n"
Add-Fld "crosshair" "" "name" "string" "" "" "" "Display name in the SnapMap crosshair picker." 1 ""
Add-Fld "crosshair" "" "description" "string" "" "" "" "Description of this crosshair." 0 ""
Add-Fld "crosshair" "" "script" "asset" "lua" "" "" "Procedural Lua crosshair script under scripts/." 0 ""
Add-Fld "crosshair" "" "material" "asset" "material" "" "" "Static/animated crosshair material path." 0 ""
Add-Fld "crosshair" "" "size" "number" "" "32" "" "Crosshair draw size in reference pixels (1..65535)." 0 ""

Add-Arch "speech" 2 "sound/speech/" "idDeclVoiceOver" "" "audio" "mic" `
    "Format-2 localized voiceover / announcer cue bank pairing Wwise sound shaders with subtitle keys." `
    "type speech`nname `"VEGA Briefing`"`nsound `"play_vo_briefing_01`"`nsubtitle `"#str_vo_briefing_01`"`n"
Add-Fld "speech" "" "name" "string" "" "" "" "Display label for this speech cue." 1 ""
Add-Fld "speech" "" "speaker" "string" "" "" "" "Speaker callout title shown on HUD subtitles." 0 ""
Add-Fld "speech" "" "sound" "asset" "sound" "" "soundShader" "Wwise sound shader event declaration." 1 ""
Add-Fld "speech" "" "subtitle" "string" "" "" "" "Subtitle text or #str_ localization key." 0 ""
Add-Fld "speech" "" "duration" "number" "" "" "" "Fallback subtitle display duration in seconds." 0 ""
Add-Fld "speech" "" "priority" "enum" "" "normal" "" "Voiceover playback priority tier." 0 "low;normal;high;critical"

Add-Arch "episode" 2 "episodes/" "" "" "world" "map" `
    "Format-2 multi-map campaign episode manifest linking SnapMap chapters, transitions, and carry-over progression." `
    "type episode`nname `"Hell on Mars`"`nentry_chapter `"ch01_arrival`"`nsave_slots 3`n"
Add-Fld "episode" "" "name" "string" "" "" "" "Episode campaign display title." 1 ""
Add-Fld "episode" "" "description" "string" "" "" "" "Episode campaign synopsis." 0 ""
Add-Fld "episode" "" "entry_chapter" "string" "" "" "" "Starting chapter ID on new campaign start." 1 ""
Add-Fld "episode" "" "save_slots" "int" "" "3" "" "Persistent campaign save slot count (1..3)." 0 ""
Add-Sub "episode" "chapter" 1 "Campaign chapter definition (id, title, map, spawns, par_time)."
Add-Sub "episode" "transition" 0 "Chapter-to-chapter exit -> spawn transition edge."
Add-Sub "episode" "progression" 0 "Carry-over inventory, weapon, perk, and flag schema across chapters."

# 8. Parse modlook.c (7 Graphics SDK material looks: layered, particle, distortion, ribbon, softsurface, recolourable, sky)
$txtLook = Read-Backend "modlook.c"

function Map-LookType([string]$t) {
    switch ($t) {
        "T_NUM"         { return @("number", "", "") }
        "T_IMG"         { return @("asset", "image", "") }
        "T_IMGNUM"      { return @("string", "image", "") }
        "T_IMGC3"       { return @("string", "image", "") }
        "T_V2"          { return @("vec2", "", "") }
        "T_V3"          { return @("vec3", "", "") }
        "T_V4"          { return @("vec4", "", "") }
        "T_V5"          { return @("string", "", "") }
        "T_V6"          { return @("string", "", "") }
        "T_YESNO"       { return @("yes_no", "", "yes;no") }
        "T_LIGHT"       { return @("enum", "", "lit;unlit;emissive;additive") }
        "T_COLOURSPACE" { return @("enum", "", "srgb;linear") }
        default         { return @("string", "", "") }
    }
}

function Parse-LookTable([string]$sym) {
    $m = [regex]::Match($txtLook, "(?s)static\s+const\s+lk_field\s+${sym}\[[^\]]+\]\s*=\s*\{(.*?)\};")
    if (-not $m.Success) { throw "Missing $sym in modlook.c" }
    $res = New-Object System.Collections.Generic.List[object]
    foreach ($rm in [regex]::Matches($m.Groups[1].Value, '\{\s*"([^"]*)"\s*,\s*(T_[A-Z0-9_]+)\s*,\s*("[^"]*"|[A-Z_]+)\s*\}')) {
        $ex = $rm.Groups[3].Value
        if ($ex -eq "IMG_EX") { $ex = "textures/tile.tga" } else { $ex = $ex.Trim('"') }
        $res.Add([pscustomobject]@{ name = $rm.Groups[1].Value; ltype = $rm.Groups[2].Value; ex = $ex })
    }
    return $res
}

$lkG = Parse-LookTable "LK_G"
$lkL = Parse-LookTable "LK_L"
$lkP = Parse-LookTable "LK_P"

Add-Arch "layered" 3 "materials/" "idMaterial" "" "material" "layers" `
    "Graphics SDK 4-layer physically based character/prop surface material (modlook.c -> DOOM 2016 layered skin/prop shader + living wounds & burnaway)." `
    "type layered`nwounds yes`nlayer1 { 0.4, 0.4, 0.42 }`nlayer1smoothness 0.6`n"
foreach ($g in $lkG) {
    $mt = Map-LookType $g.ltype
    Add-Fld "layered" "" $g.name $mt[0] $mt[1] "" "renderParms.$($g.name)" "Graphics SDK layered surface field '$($g.name)' (example: $($g.ex))." 0 $mt[2]
}
for ($li = 1; $li -le 4; $li++) {
    foreach ($lf in $lkL) {
        $kname = "layer${li}$($lf.name)"
        $mt = Map-LookType $lf.ltype
        Add-Fld "layered" "" $kname $mt[0] $mt[1] "" "renderParms.$kname" "Layer $li PBR input '$kname' (example: $($lf.ex))." 0 $mt[2]
    }
}

Add-Arch "particle" 3 "materials/" "idMaterial" "" "material" "spark" `
    "Graphics SDK lit/unlit particle sprite & flipbook material (modlook.c -> uberparticles / particlelightatlas)." `
    "type particle`nlighting unlit`nglow 3`nsoftdistance 8`n"
foreach ($pf in $lkP) {
    $mt = Map-LookType $pf.ltype
    Add-Fld "particle" "" $pf.name $mt[0] $mt[1] "" "renderParms.$($pf.name)" "Graphics SDK particle material field '$($pf.name)' (example: $($pf.ex))." 0 $mt[2]
}
Add-Fld "particle" "" "image" "asset" "image" "" "albedo" "Primary particle sprite/atlas texture." 0 ""
Add-Fld "particle" "" "flipbook" "vec2" "" "" "tiling" "Flipbook grid { cols, rows } (and optional 0/90 rotation)." 0 ""
Add-Fld "particle" "" "motionmap" "asset" "image" "" "ribbonmotionmap" "Optical-flow motion-vector map for smooth flipbook blending." 0 ""
Add-Fld "particle" "" "motionscale" "vec2" "" "" "distortionscale" "Motion-vector UV scale { u, v } paired with motionmap." 0 ""

Add-Arch "distortion" 3 "materials/" "idMaterial" "" "material" "wave" `
    "Graphics SDK screen-space refraction / heat-haze distortion material (modlook.c -> snapmapplus/refraction/particle/distortion)." `
    "type distortion`nimage `"textures/fx/heat_normal.tga`"`nstrength 0.04`nsoftdistance 12`n"
Add-Fld "distortion" "" "image" "asset" "image" "" "normal" "Normal/du-dv refraction distortion map." 1 ""
Add-Fld "distortion" "" "normal" "asset" "image" "" "normal" "Normal refraction texture (alias of image)." 0 ""
Add-Fld "distortion" "" "strength" "number" "" "0.05" "distortionscale" "Refraction UV offset gain." 0 ""
Add-Fld "distortion" "" "blur" "number" "" "0" "distortionscale" "Background mip blur factor." 0 ""
Add-Fld "distortion" "" "tint" "vec3" "" "" "color" "Refraction colour tint { r, g, b }." 0 ""
Add-Fld "distortion" "" "softdistance" "number" "" "8" "depthfalloff" "Depth-buffer soft intersection fade distance in DOOM units." 0 ""
Add-Fld "distortion" "" "flipbook" "vec2" "" "" "tiling" "Flipbook atlas { cols, rows }." 0 ""
Add-Fld "distortion" "" "colourramp" "asset" "image" "" "ribbonmask" "Flipbook tint ramp texture." 0 ""
Add-Fld "distortion" "" "motionmap" "asset" "image" "" "ribbonmotionmap" "Flipbook optical-flow motion map." 0 ""
Add-Fld "distortion" "" "motionscale" "vec2" "" "" "distortionscale" "Flipbook optical-flow UV scale." 0 ""

Add-Arch "ribbon" 3 "materials/" "idMaterial" "" "material" "activity" `
    "Graphics SDK trail/beam ribbon material with procedural length/age fade & flipbook support (modlook.c -> ribbonblend)." `
    "type ribbon`nimage `"textures/fx/beam_strip.tga`"`nglow 4`nsoftdistance 6`n"
Add-Fld "ribbon" "" "image" "asset" "image" "" "albedo" "Ribbon strip or flipbook texture." 0 ""
Add-Fld "ribbon" "" "glow" "number" "" "2" "emissive" "Emissive HDR multiplier." 0 ""
Add-Fld "ribbon" "" "colour" "vec3" "" "" "color" "Ribbon RGB tint { r, g, b }." 0 ""
Add-Fld "ribbon" "" "lengthfade" "vec2" "" "" "ribbonmask" "Head/tail fade fractions along trail length { start, end }." 0 ""
Add-Fld "ribbon" "" "lifefade" "vec2" "" "" "ribbonmask" "Age fade fractions across trail lifetime { fadein, fadeout }." 0 ""
Add-Fld "ribbon" "" "gradient" "string" "" "" "ribbonmask" "Start-to-end RGB colour gradient { r1, g1, b1, r2, g2, b2 }." 0 ""
Add-Fld "ribbon" "" "softdistance" "number" "" "" "depthfalloff" "Soft depth-intersection fade distance in DOOM units." 0 ""
Add-Fld "ribbon" "" "flipbook" "vec2" "" "" "tiling" "Flipbook atlas { cols, rows } (<= 256 cells on ribbons)." 0 ""
Add-Fld "ribbon" "" "colourramp" "asset" "image" "" "ribbonmask" "Flipbook colour ramp texture." 0 ""
Add-Fld "ribbon" "" "motionmap" "asset" "image" "" "ribbonmotionmap" "Flipbook motion-vector texture." 0 ""
Add-Fld "ribbon" "" "motionscale" "vec2" "" "" "distortionscale" "Flipbook motion-vector UV scale." 0 ""

Add-Arch "softsurface" 3 "materials/" "idMaterial" "" "material" "cloud" `
    "Graphics SDK depth-feathered volumetric fog/energy/forcefield surface material (modlook.c -> depthfalloff)." `
    "type softsurface`nimage `"textures/fx/forcefield.tga`"`nsoftdistance 24`nglow 2`n"
Add-Fld "softsurface" "" "image" "asset" "image" "" "albedo" "Translucent surface texture." 0 ""
Add-Fld "softsurface" "" "softdistance" "number" "" "16" "depthfalloff" "Positive soft depth-intersection distance in DOOM units (required)." 1 ""
Add-Fld "softsurface" "" "glow" "number" "" "1" "emissive" "Emissive brightness multiplier." 0 ""
Add-Fld "softsurface" "" "colour" "vec3" "" "" "color" "Surface RGB tint { r, g, b }." 0 ""
Add-Fld "softsurface" "" "opacity" "number" "" "1" "alpha" "Base opacity (0..1)." 0 ""
Add-Fld "softsurface" "" "scroll" "vec2" "" "" "uvscroll" "Continuous UV scroll speed { u, v }." 0 ""
Add-Fld "softsurface" "" "tiling" "vec2" "" "" "tiling" "UV repeat tiling { u, v }." 0 ""

Add-Arch "recolourable" 3 "materials/" "idMaterial" "" "material" "palette" `
    "Graphics SDK runtime-recolourable armor/weapon/prop material driven by Lua recolour() (modlook.c -> skinvmtr_custom)." `
    "type recolourable`nalbedo `"textures/armor/base.tga`"`nregions `"textures/armor/idmask.tga`"`nprimary { 0.8, 0.15, 0.1 }`n"
Add-Fld "recolourable" "" "albedo" "asset" "image" "" "albedo" "Base albedo texture." 0 ""
Add-Fld "recolourable" "" "normal" "asset" "image" "" "normal" "Tangent-space normal map." 0 ""
Add-Fld "recolourable" "" "specular" "asset" "image" "" "specular" "Specular reflectance map." 0 ""
Add-Fld "recolourable" "" "smoothness" "string" "image" "0.5" "smoothness" "Smoothness texture or scalar (0..1)." 0 ""
Add-Fld "recolourable" "" "regions" "asset" "image" "" "regionsmap" "RGBA region mask for independent primary/secondary/pattern tinting." 0 ""
Add-Fld "recolourable" "" "primary" "vec3" "" "" "swatchprimary" "Default primary region RGB colour { r, g, b }." 0 ""
Add-Fld "recolourable" "" "secondary" "vec3" "" "" "swatchsecondary" "Default secondary region RGB colour { r, g, b }." 0 ""
Add-Fld "recolourable" "" "pattern" "asset" "image" "" "patternmap" "Overlay camo/pattern mask texture." 0 ""
Add-Fld "recolourable" "" "patterncolours" "string" "" "" "patterncolor" "Pattern RGB colour tuple." 0 ""
Add-Fld "recolourable" "" "scratches" "number" "" "0" "scratchweight" "Edge wear & metallic scratch amount (0..1)." 0 ""
Add-Fld "recolourable" "" "dirt" "number" "" "0" "grimeweight" "Cavity grime & dirt accumulation (0..1)." 0 ""
Add-Fld "recolourable" "" "glow" "string" "image" "" "emissive" "Emissive mask or RGB glow colour." 0 ""
Add-Fld "recolourable" "" "detail" "asset" "image" "" "detailnormal" "Micro-surface detail normal map." 0 ""
Add-Fld "recolourable" "" "shine" "number" "" "" "specularscale" "Specular intensity multiplier." 0 ""

Add-Arch "sky" 3 "materials/" "idMaterial" "" "material" "globe" `
    "Graphics SDK cubemap skybox portal material for room ceilings and vista windows (modlook.c -> snapskyboxportal)." `
    "type sky`nimage `"textures/sky/mars_orbit_cube.tga`"`n"
Add-Fld "sky" "" "image" "asset" "image" "" "skycubemap" "Cubemap image path rendered through snapskyboxportal (required)." 1 ""
Add-Fld "sky" "" "tint" "vec3" "" "" "color" "Sky RGB colour multiplier { r, g, b }." 0 ""
Add-Fld "sky" "" "brightness" "number" "" "1" "skyexposure" "Sky HDR exposure multiplier." 0 ""
Add-Fld "sky" "" "rotation" "number" "" "0" "skyrotation" "Azimuth yaw rotation in degrees." 0 ""

# 9. Parse modenv.c (`type environment`)
$txtEnv = Read-Backend "modenv.c"
$mEnvFields = [regex]::Match($txtEnv, '(?s)static\s+const\s+env_field\s+FIELDS\[\]\s*=\s*\{(.*?)\};')
if (-not $mEnvFields.Success) { throw "Failed to parse FIELDS in modenv.c" }

Add-Arch "environment" 3 "decls/env/" "idDeclEnv" "env/default" "fx" "sliders" `
    "Graphics SDK atmosphere, fog, bloom, auto-exposure, and colour-grading environment (modenv.c -> idDeclEnv + FX_ENV_CHANGE)." `
    "type environment`nblend 1.2`nfog { 0.18, 0.06, 0.03 }`nfogdensity 0.0015`nbloom 1.2`n"
Add-Fld "environment" "" "blend" "number" "" "1.2" "envBlendTime" "Cross-fade transition duration in seconds (lowers to envBlendTime & FX_ENV_CHANGE fadeIn/Out)." 0 ""

foreach ($em in [regex]::Matches($mEnvFields.Groups[1].Value, '\{\s*(SDK_[A-Z0-9_]+)\s*,\s*("[^"]+"|NULL)\s*,\s*(\d+)\s*\}')) {
    $wid = $em.Groups[1].Value
    $wname = $sdkWords[$wid]
    $parm = if ($em.Groups[2].Value -eq "NULL") {
        if ($wname -eq "bloom") { "bloomWeight0..bloomWeight5" }
        elseif ($wname -eq "exposure") { "autoExposureMin, autoExposureMax" }
        else { "" }
    } else { $em.Groups[2].Value.Trim('"') }
    $dims = [int]$em.Groups[3].Value
    $vt = if ($dims -eq 3) { "vec3" } elseif ($dims -eq 2) { "vec2" } else { "number" }
    Add-Fld "environment" "" $wname $vt "" "" $parm "Graphics SDK environment '$wname' ($dims-component value/curve; lowers to renderParm $parm)." 0 ""
}

# 10. Parse modeffect.c (`type effect` + all 15 item sub-blocks)
$txtEff = Read-Backend "modeffect.c"
$mCommon = [regex]::Match($txtEff, '(?s)static\s+const\s+sdk_word_id\s+COMMON\[\]\s*=\s*\{(.*?)\};')
if (-not $mCommon.Success) { throw "Failed to parse COMMON in modeffect.c" }
$effCommonWords = New-Object System.Collections.Generic.List[string]
foreach ($wm in [regex]::Matches($mCommon.Groups[1].Value, 'SDK_[A-Z0-9_]+')) {
    $effCommonWords.Add($sdkWords[$wm.Value])
}

Add-Arch "effect" 3 "decls/fx/" "idDeclFX" "" "fx" "zap" `
    "Graphics SDK multi-stage visual/audio/screen FX declaration (modeffect.c -> idDeclFX editEvents + synthesized idDeclParticle stages)." `
    "type effect`nlasts 2.0`nlight `"flash`" {`n    colour { 1, 0.45, 0.15 }`n    brightness 6`n    reach 240`n    fadeout 0.35`n}`n"
Add-Fld "effect" "" "lasts" "number" "" "" "duration" "Default lifetime in seconds across child FX events." 0 ""

$effItemParsers = @(
    @{ sub = "light";       fn = "item_light";       fx = "FX_LIGHT";             doc = "Dynamic point or projected light stage (FX_LIGHT)." },
    @{ sub = "decal";       fn = "item_decal";       fx = "FX_DECAL";             doc = "Projected surface scorch/splatter decal stage (FX_DECAL)." },
    @{ sub = "shake";       fn = "item_shake";       fx = "FX_VIEWSHAKE";         doc = "Distance-attenuated camera view-shake stage (FX_VIEWSHAKE)." },
    @{ sub = "flash";       fn = "item_flash";       fx = "FX_SCREEN_FLASH";      doc = "Full-screen exposure flash stage (FX_SCREEN_FLASH)." },
    @{ sub = "screen";      fn = "item_screen";      fx = "FX_OVERLAY";           doc = "Full-screen material overlay stage (vignette/frost/blood)." },
    @{ sub = "blur";        fn = "item_blur";        fx = "FX_BLUR";              doc = "Radial or Gaussian screen blur impulse stage (FX_BLUR)." },
    @{ sub = "focus";       fn = "item_focus";       fx = "FX_DOF";               doc = "Depth-of-field focal plane override stage (FX_DOF)." },
    @{ sub = "flare";       fn = "item_named";       fx = "FX_FLARE";             doc = "Lens flare stage referencing a flare decl (FX_FLARE)." },
    @{ sub = "trail";       fn = "item_named";       fx = "FX_RIBBON";            doc = "Ribbon trail stage referencing a ribbon2 decl (FX_RIBBON)." },
    @{ sub = "model";       fn = "item_model";       fx = "FX_MODEL";             doc = "Spawned 3D static/MD6 mesh stage (FX_MODEL)." },
    @{ sub = "sound";       fn = "item_sound";       fx = "FX_SOUND";             doc = "Spatialized Wwise sound shader trigger/stop stage (FX_SOUND)." },
    @{ sub = "glow";        fn = "item_glow";        fx = "FX_RENDERPARM";        doc = "Host entity renderParm colour/scalar animation stage (FX_RENDERPARM)." },
    @{ sub = "wind";        fn = "item_wind";        fx = "FX_DESTRUCTIBLE_WIND"; doc = "Radial physics/cloth/gore wind impulse stage (FX_DESTRUCTIBLE_WIND)." },
    @{ sub = "environment"; fn = "item_environment"; fx = "FX_ENV_CHANGE";        doc = "Local post-process environment override stage (FX_ENV_CHANGE)." },
    @{ sub = "particles";   fn = "item_particles";   fx = "FX_PARTICLE";          doc = "Inline GPU/CPU particle emitter & material stage (FX_PARTICLE)." }
)

function Get-EffectFieldMeta([string]$w) {
    switch ($w) {
        "starts"    { return @("string", "", "delay", "") }
        "lasts"     { return @("number", "", "duration", "") }
        "fadein"    { return @("number", "", "fadeInTime", "") }
        "fadeout"   { return @("number", "", "fadeOutTime", "") }
        "repeats"   { return @("yes_no", "", "looping", "yes;no") }
        "restarts"  { return @("yes_no", "", "restart", "yes;no") }
        "follows"   { return @("yes_no", "", "originType", "yes;no") }
        "everytag"  { return @("yes_no", "", "multiTagUseType", "yes;no") }
        "facing"    { return @("enum", "", "rotationType", "follows;fixed;parent") }
        "offset"    { return @("vec3", "", "offset", "") }
        "turn"      { return @("vec3", "", "rotOffsetAngles", "") }
        "at"        { return @("asset", "joint", "tagNames", "") }
        "when"      { return @("string", "", "startCondition", "") }
        "until"     { return @("string", "", "stopCondition", "") }
        "reach"     { return @("number", "", "distance", "") }
        "fadesfrom" { return @("number", "", "fadeStartDistance", "") }
        "colour"    { return @("color", "", "color", "") }
        "shadows"   { return @("yes_no", "", "lightParms.castShadows", "yes;no") }
        "stays"     { return @("yes_no", "", "decalParms.isPersistent", "yes;no") }
        "mirror"    { return @("yes_no", "", "screenParms.mirror", "yes;no") }
        "bottom"    { return @("yes_no", "", "screenParms.bottom", "yes;no") }
        "stops"     { return @("yes_no", "", "soundParms.stopSound", "yes;no") }
        "onscreen"  { return @("yes_no", "", "viewSpace", "yes;no") }
        "flicker"   { return @("enum", "", "lightParms.flicker", "none;fire;pulse;flicker") }
        "style"     { return @("enum", "", "blurParms.style", "radial;soft") }
        "from"      { return @("enum", "", "distribution", "point;sphere;ring;box;disc;surface") }
        "direction" { return @("enum", "", "direction", "up;outward;camera;motion;free") }
        "faces"     { return @("enum", "", "orientation", "camera;motion;ground;free") }
        "lighting"  { return @("enum", "", "lighting", "unlit;lit") }
        "bounce"    { return @("string", "", "collision", "") }
        "material"  { return @("asset", "material", "material", "") }
        "image"     { return @("asset", "image", "image", "") }
        "model"     { return @("asset", "model", "modelParms.model", "") }
        "sound"     { return @("asset", "sound", "soundParms.sound", "") }
        "shape"     { return @("asset", "material", "lightParms.lightMaterial", "") }
        "use"       { return @("asset", "decl", "decl", "") }
        "value"     { return @("asset", "renderparm", "renderParmParms.declRenderParm", "") }
        "angles"    { return @("vec3", "", "angles", "") }
        "move"      { return @("vec3", "", "move", "") }
        "tiles"     { return @("vec2", "", "tiles", "") }
        default     { return @("number", "", $w, "") }
    }
}

foreach ($ep in $effItemParsers) {
    $sub = $ep.sub
    Add-Sub "effect" $sub 1 $ep.doc
    $seenF = @{}
    foreach ($cw in $effCommonWords) {
        $seenF[$cw] = $true
        $mm = Get-EffectFieldMeta $cw
        Add-Fld "effect" $sub $cw $mm[0] $mm[1] "" $mm[2] "FX $sub timing/placement field '$cw' ($($ep.fx))." 0 $mm[3]
    }
    $fnName = $ep.fn
    $mFn = [regex]::Match($txtEff, "(?s)static\s+int\s+${fnName}\s*\(.*?\n\}")
    if ($mFn.Success) {
        foreach ($om in [regex]::Matches($mFn.Value, 'OWN\[\]\s*=\s*\{([^\}]+)\}')) {
            foreach ($wm in [regex]::Matches($om.Groups[1].Value, 'SDK_[A-Z0-9_]+')) {
                $ow = $sdkWords[$wm.Value]
                if ($ow -and -not $seenF.ContainsKey($ow)) {
                    $seenF[$ow] = $true
                    $mm = Get-EffectFieldMeta $ow
                    Add-Fld "effect" $sub $ow $mm[0] $mm[1] "" $mm[2] "FX $sub stage parameter '$ow' ($($ep.fx))." 0 $mm[3]
                }
            }
        }
        if ($sub -eq "environment") {
            foreach ($em in [regex]::Matches($mEnvFields.Groups[1].Value, 'SDK_[A-Z0-9_]+')) {
                $ew = $sdkWords[$em.Value]
                if ($ew -and -not $seenF.ContainsKey($ew)) {
                    $seenF[$ew] = $true
                    Add-Fld "effect" $sub $ew "string" "" "" "envParms.envRenderParm" "FX environment stage renderParm '$ew'." 0 ""
                }
            }
        }
    }
}

# 11. Parse modwound.c (`type wound`)
$txtWound = Read-Backend "modwound.c"
$mWoundF = [regex]::Match($txtWound, '(?s)static\s+const\s+sdk_word_id\s+FIELDS\[\]\s*=\s*\{(.*?)\};')
if (-not $mWoundF.Success) { throw "Failed to parse FIELDS in modwound.c" }

Add-Arch "wound" 3 "decls/gorewounds/" "idDeclGoreWound" "wounds/default" "enemy" "scissors" `
    "Graphics SDK living gore wound site (modwound.c -> idDeclGoreWound 20-sphere clippingSpheres, meshKits, blood spray/pool, and 1-surface .dmodel gibs)." `
    "type wound`nkind big`nparts chest`nat `"gorefx_chest`"`nblood spray`nopens 180`n"

$woundMeta = @{
    "kind"       = @("enum", "", "small", "woundType", "Wound severity class (GORETYPE_SMALL_WOUND, BIG_WOUND, HEAD_SHOT, LIMBLOSS).", 0, "small;big;headshot;limb")
    "parts"      = @("string", "", "", "damageRequirements.damageGroups", "Hit group name (or brace list up to 16) that accumulates damage toward this wound (required).", 1, "")
    "opens"      = @("number", "", "", "damageRequirements.totalDamageRequiredToGore", "Cumulative damage required to open this wound.", 0, "")
    "inonehit"   = @("number", "", "", "damageRequirements.frameDamageRequiredToGore", "Single-frame burst damage threshold that immediately opens this wound.", 0, "")
    "shows"      = @("string", "", "", "visuals.meshKits", "Submesh kit name(s) revealed when wound opens (<= 64 surface mask).", 0, "")
    "cuts"       = @("string", "", "", "visuals.clippingSpheres", "1..16 GPU wound clip spheres { { x, y, z, radius }, ... } uploaded to wound3PosA..T.", 0, "")
    "blood"      = @("enum", "", "spray", "visuals.goreSpray", "Blood FX & decal emission preset when wound opens.", 0, "spray;pool;both;none")
    "throws"     = @("asset", "entitydef", "", "spawning.spawnBreakables.entityDef", "Breakable / gib entityDef spawned from 'at' joint when wound opens.", 0, "")
    "at"         = @("asset", "joint", "", "visuals.goreSpray.tagJoint", "MD6 skeleton joint emitting blood spray, pools, and thrown gibs.", 0, "")
    "whilealive" = @("yes_no", "", "no", "woundFlags", "Allow wound to open while the demon is still alive (WOUND_FLAGS_ALLOW_WHEN_ALIVE, yes/no).", 0, "yes;no")
    "ragdoll"    = @("yes_no", "", "no", "instantRagdoll", "Force immediate ragdoll collapse when wound opens (yes/no).", 0, "yes;no")
}
foreach ($wm in [regex]::Matches($mWoundF.Groups[1].Value, 'SDK_[A-Z0-9_]+')) {
    $wn = $sdkWords[$wm.Value]
    $meta = $woundMeta[$wn]
    if ($meta) {
        Add-Fld "wound" "" $wn $meta[0] $meta[1] $meta[2] $meta[3] $meta[4] $meta[5] $meta[6]
    }
}

# 12. Parse sdk_frontier.c + sdk_archetype_defs.inc Frontier section (15 core + 4 domain aliases = 19 Frontier archetypes)
$txtFr = Read-Backend "sdk_frontier.c"
$seClasses = New-Object System.Collections.Generic.List[string]
$mSe = [regex]::Match($txtFr, '(?s)k_status_effect_classes\[\]\s*=\s*\{(.*?)\};')
if ($mSe.Success) {
    foreach ($cm in [regex]::Matches($mSe.Groups[1].Value, '"([^"]+)"')) { $seClasses.Add($cm.Groups[1].Value) }
}
$seCsv = ($seClasses -join ";")

$teamVals = New-Object System.Collections.Generic.List[string]
$mTm = [regex]::Match($txtFr, '(?s)k_valid_teams\[\]\s*=\s*\{(.*?)\};')
if ($mTm.Success) {
    foreach ($tm in [regex]::Matches($mTm.Groups[1].Value, '"([^"]+)"')) { $teamVals.Add($tm.Groups[1].Value) }
}
$teamCsv = ($teamVals -join ";")

$frDefs = @{}
$mFrBlock = [regex]::Match($txtArchDefs, '(?s)static\s+const\s+sh_sdk_frontier_def\s+k_sdk_frontier_defs\[\]\s*=\s*\{(.*?)\n\};')
if (-not $mFrBlock.Success) { throw "Failed to parse k_sdk_frontier_defs in sdk_archetype_defs.inc" }
foreach ($fm in [regex]::Matches($mFrBlock.Groups[1].Value, '(?s)\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"')) {
    $fn = $fm.Groups[1].Value
    $frDefs[$fn] = [pscustomobject]@{
        name = $fn; base_decl = $fm.Groups[2].Value; class_name = $fm.Groups[3].Value;
        category = $fm.Groups[6].Value; icon = $fm.Groups[7].Value
    }
}

$frontierCatalog = @(
    @{ id = "playable_demon";   folder = "entities/playable/";  tone = "enemy";  icon = "flame";    extra = @("avatar","demon_model","health","armor","duration","cooldown","speed_scale","gravity_scale","flight","walk_speed","run_speed","sprint_speed","locomotion","camera_distance","camera_up","camera_right","hud_theme","fov","sound_enter","sound_exit","fx_enter","fx_exit"); subs = @("abilities","anims","inputs","outputs","edit") },
    @{ id = "vehicle";          folder = "entities/vehicles/";  tone = "entity"; icon = "truck";    extra = @("health","armor","speed_scale","gravity_scale","flight","seat_offset","camera_distance","camera_up","camera_right","yaw_limit","pitch_limit","muzzle_tag","projectile","damage","cooldown","sound_enter","sound_exit","fx_enter","fx_exit"); subs = @("inputs","outputs","edit") },
    @{ id = "turret";           folder = "entities/turrets/";   tone = "weapon"; icon = "shield";   extra = @("mode","health","damage","projectile","muzzle_tag","yaw_limit","pitch_limit","fov","cooldown","team"); subs = @("inputs","outputs","edit") },
    @{ id = "equipment";        folder = "entities/equipment/"; tone = "weapon"; icon = "package";  extra = @("cooldown","duration","projectile","damage","fx_enter","sound_enter","slot"); subs = @("inputs","outputs","edit") },
    @{ id = "powerup";          folder = "entities/powerups/";  tone = "fx";     icon = "zap";      extra = @("duration","effect_class","speed_scale","armor","health","hud_theme","sound_enter","sound_exit","fx_enter","fx_exit"); subs = @("inputs","outputs","edit") },
    @{ id = "status_effect";    folder = "decls/statuseffect/"; tone = "fx";     icon = "activity"; extra = @("effect_class","duration","speed_scale","gravity_scale","damage","hud_theme","fx_enter","fx_exit","sound_enter","sound_exit"); subs = @("inputs","outputs","edit") },
    @{ id = "perk";             folder = "decls/perks/";        tone = "weapon"; icon = "award";    extra = @("slot","restrict","speed_scale","armor","health","cooldown"); subs = @("inputs","outputs","edit") },
    @{ id = "loot_drop";        folder = "decls/lootdrop/";     tone = "weapon"; icon = "gift";     extra = @("drops","health","armor"); subs = @("inputs","outputs","edit") },
    @{ id = "loot_pool";        folder = "decls/lootdrop/";     tone = "weapon"; icon = "gift";     extra = @("drops","health","armor"); subs = @("inputs","outputs","edit") },
    @{ id = "gui_terminal";     folder = "entities/terminals/"; tone = "hud";    icon = "monitor";  extra = @("screen_anchor","video","gui","subtitle","sound_enter","sound_exit"); subs = @("pages","inputs","outputs","edit") },
    @{ id = "prefab_kit";       folder = "entities/prefabs/";   tone = "world";  icon = "layers";   extra = @("mode"); subs = @("inputs","outputs","edit") },
    @{ id = "music_pack";       folder = "entities/music/";     tone = "audio";  icon = "music";    extra = @("mode","reverb_bus","cooldown"); subs = @("stems","inputs","outputs","edit") },
    @{ id = "audiolog";         folder = "entities/narrative/"; tone = "audio";  icon = "disc";     extra = @("speaker","subtitle","duration","sound_enter"); subs = @("inputs","outputs","edit") },
    @{ id = "dialogue";         folder = "entities/narrative/"; tone = "audio";  icon = "mic";      extra = @("speaker","subtitle","duration","sound_enter"); subs = @("pages","inputs","outputs","edit") },
    @{ id = "subtitle_pack";    folder = "strings/";            tone = "audio";  icon = "file";     extra = @("speaker","subtitle"); subs = @("pages") },
    @{ id = "codex_entry";      folder = "entities/narrative/"; tone = "hud";    icon = "book";     extra = @("subtitle","image"); subs = @("pages","inputs","outputs","edit") },
    @{ id = "atmosphere_theme"; folder = "decls/env/";          tone = "fx";     icon = "cloud";    extra = @("skybox","weather_fx","reverb_bus","blend","fog","fogdensity","fogstart","fogend","bloom","exposure","saturation","tint","brightness","vignette","vignettecolour","grain","fringe"); subs = @("inputs","outputs","edit") },
    @{ id = "squadmate";        folder = "entities/allies/";    tone = "enemy";  icon = "users";    extra = @("avatar","team","health","armor","damage","follow_radius","fov"); subs = @("inputs","outputs","edit") },
    @{ id = "wave_director";    folder = "entities/encounters/";tone = "logic";  icon = "compass";  extra = @("max_alive","cooldown","mode"); subs = @("waves","inputs","outputs","edit") }
)

function Get-FrontierFieldSpec([string]$fn) {
    switch ($fn) {
        "effect_class"    { return @("enum", "", "idStatusEffect", "class", "DOOM 2016 C++ idStatusEffect* RTTI subclass.", $seCsv) }
        "team"            { return @("enum", "", "TEAM_ONE", "team", "DOOM 2016 gameTeam_t allegiance.", $teamCsv) }
        "mode"            { return @("enum", "", "mountable", "", "Operating mode (mountable, autonomous, hybrid, endless_horde, roguelike_run).", "mountable;autonomous;hybrid;endless_horde;roguelike_run;fixed_campaign_waves") }
        "locomotion"      { return @("enum", "", "ground", "", "Playable demon movement solver mode.", "ground;flyer;hover;heavy") }
        "flight"          { return @("yes_no", "", "no", "", "Enable 6-DOF or hover flight locomotion (yes/no).", "yes;no") }
        "collision"       { return @("bool", "", "true", "isSolid", "Enable solid world collision (true/false).", "") }
        "toybox"          { return @("yes_no", "", "yes", "", "Expose tile and pins in the SnapMap Toybox (yes/no).", "yes;no") }
        "avatar"          { return @("asset", "entitydef", "", "", "Donor or custom AI actor entityDef.", "") }
        "demon_model"     { return @("asset", "md6", "", "renderModelInfo.model", "Custom playable demon MD6 mesh.", "") }
        "projectile"      { return @("asset", "projectile", "", "", "Projectile decl fired by primary attack.", "") }
        "muzzle_tag"      { return @("asset", "joint", "", "", "Skeleton muzzle joint tag name.", "") }
        "video"           { return @("asset", "swf", "", "guiFile", "Diegetic .bswf GUI or Bink video path.", "") }
        "gui"             { return @("asset", "swf", "", "guiFile", "Diegetic .bswf screen asset path.", "") }
        "image"           { return @("asset", "image", "", "image", "Header/codex image asset path.", "") }
        "skybox"          { return @("asset", "material", "", "", "Skybox portal material override.", "") }
        "weather_fx"      { return @("asset", "fx", "", "", "Ambient weather FX decl.", "") }
        "sound_enter"     { return @("asset", "sound", "", "", "Sound shader played on enter/activate.", "") }
        "sound_exit"      { return @("asset", "sound", "", "", "Sound shader played on exit/expire.", "") }
        "fx_enter"        { return @("asset", "fx", "", "", "FX decl played on enter/activate.", "") }
        "fx_exit"         { return @("asset", "fx", "", "", "FX decl played on exit/expire.", "") }
        "seat_offset"     { return @("vec3", "", "0 0 48", "", "Rider/camera seat offset { x y z }.", "") }
        "yaw_limit"       { return @("number", "", "180", "", "Maximum horizontal aim yaw arc in degrees.", "") }
        "pitch_limit"     { return @("number", "", "60", "", "Maximum vertical aim pitch arc in degrees.", "") }
        "camera_distance" { return @("number", "", "140", "", "Third-person follow camera distance in DOOM units.", "") }
        "camera_up"       { return @("number", "", "42", "", "Third-person camera vertical offset in DOOM units.", "") }
        "camera_right"    { return @("number", "", "24", "", "Third-person camera shoulder offset in DOOM units.", "") }
        "duration"        { return @("number", "", "15", "", "Active duration in seconds.", "") }
        "cooldown"        { return @("number", "", "8", "", "Recharge cooldown in seconds.", "") }
        "health"          { return @("number", "", "250", "health", "Hit points (> 0).", "") }
        "armor"           { return @("number", "", "100", "", "Armor points.", "") }
        "damage"          { return @("string", "damage", "", "", "Damage scalar or damage decl reference.", "") }
        "speed_scale"     { return @("number", "", "1.0", "", "Movement speed multiplier.", "") }
        "gravity_scale"   { return @("number", "", "1.0", "", "Gravity multiplier.", "") }
        "walk_speed"      { return @("number", "", "220", "", "Walk speed in DOOM units/sec.", "") }
        "run_speed"       { return @("number", "", "360", "", "Run speed in DOOM units/sec.", "") }
        "sprint_speed"    { return @("number", "", "480", "", "Sprint speed in DOOM units/sec.", "") }
        "follow_radius"   { return @("number", "", "320", "", "Squadmate escort follow distance in DOOM units.", "") }
        "fov"             { return @("number", "", "110", "", "Field of view in degrees.", "") }
        "max_alive"       { return @("int", "", "12", "", "Maximum concurrent active AI actors (SnapMap cap <= 12).", "") }
        "slot"            { return @("int", "", "1", "", "Loadout or rune slot index.", "") }
        "fog"             { return @("vec3", "", "", "fogColor", "Atmosphere fog RGB colour.", "") }
        "tint"            { return @("vec3", "", "", "colorCorrectionMasterColor", "Colour-grading master RGB tint.", "") }
        "vignettecolour"  { return @("vec3", "", "", "vignetteColor", "Vignette RGB colour.", "") }
        "exposure"        { return @("vec2", "", "", "autoExposureMin", "Auto-exposure { min, max } stops.", "") }
        default           { return @("string", "", "", "", "Frontier '$fn' parameter.", "") }
    }
}

foreach ($fc in $frontierCatalog) {
    $fid = $fc.id
    $fd = $frDefs[$fid]
    $baseD = if ($fd) { $fd.base_decl } else { "snapmaps/props/new/barrel01" }
    $clsN  = if ($fd) { $fd.class_name } else { "idProp_Coop" }
    $catN  = if ($fd) { $fd.category } else { "Frontier" }
    $doc   = "Frontier SDK '$fid' archetype ($catN; lowers to $clsN inheriting $baseD)."
    $snip  = "type $fid`nname `"Custom $fid`"`ntoybox yes`n"
    Add-Arch $fid 4 $fc.folder $clsN $baseD $fc.tone $fc.icon $doc $snip

    # Common Frontier fields
    Add-Fld $fid "" "name" "string" "" "" "displayName" "Display title and SnapMap Toybox card label." 0 ""
    Add-Fld $fid "" "title" "string" "" "" "displayName" "Display title (alias of name)." 0 ""
    Add-Fld $fid "" "label" "string" "" "" "displayName" "Display label (alias of name)." 0 ""
    Add-Fld $fid "" "description" "string" "" "" "" "SnapMap Toybox card description." 0 ""
    Add-Fld $fid "" "category" "string" "" $catN "" "SnapMap Toybox category tab." 0 ""
    Add-Fld $fid "" "icon" "asset" "image" "" "" "SnapMap Toybox icon texture." 0 ""
    Add-Fld $fid "" "toybox" "yes_no" "" "yes" "" "Expose tile and logic pins in the SnapMap Toybox (yes/no)." 0 "yes;no"
    Add-Fld $fid "" "base" "asset" "entitydef" $baseD "" "Override base DOOM 2016 entityDef." 0 ""
    Add-Fld $fid "" "model" "asset" "model" "" "renderModelInfo.model" "3D render model (.bmodel / .md6)." 0 ""
    Add-Fld $fid "" "material" "asset" "material" "" "renderModelInfo.customMaterial" "Custom surface material override." 0 ""
    Add-Fld $fid "" "scale" "vec3" "" "" "renderModelInfo.scale" "Render scale { x y z }." 0 ""
    Add-Fld $fid "" "collision" "bool" "" "true" "isSolid" "Solid collision toggle (true/false)." 0 ""
    Add-Fld $fid "" "fx" "asset" "fx" "" "fxDecl" "Attached FX declaration." 0 ""
    Add-Fld $fid "" "sound" "asset" "sound" "" "soundShader" "Attached sound shader." 0 ""

    $added = @{ "name"=1;"label"=1;"description"=1;"category"=1;"icon"=1;"toybox"=1;"base"=1;"model"=1;"material"=1;"scale"=1;"collision"=1;"fx"=1;"sound"=1 }
    foreach ($ef in $fc.extra) {
        if ($added.ContainsKey($ef)) { continue }
        $added[$ef] = 1
        $sp = Get-FrontierFieldSpec $ef
        Add-Fld $fid "" $ef $sp[0] $sp[1] $sp[2] $sp[3] $sp[4] 0 $sp[5]
    }
    foreach ($sbName in $fc.subs) {
        $sbDoc = switch ($sbName) {
            "inputs"    { "Custom SnapMap input pins: pin <Name> `"<Label>`"." }
            "outputs"   { "Custom SnapMap output pins: pin <Name> `"<Label>`"." }
            "abilities" { "Playable demon ability bindings (primary, secondary, tactical, ultimate)." }
            "anims"     { "Playable demon state-to-animation clip map." }
            "waves"     { "Encounter wave composition definitions." }
            "stems"     { "Interactive combat music stem layers (ambient, light, heavy, boss, outro)." }
            "pages"     { "Multi-page codex / terminal / dialogue text entries." }
            "edit"      { "Escape-hatch DOOM 2016 reflected $clsN edit block." }
            default     { "Frontier '$sbName' sub-block." }
        }
        Add-Sub $fid $sbName 0 $sbDoc
    }
}

# 12. Parse shipped DOOM 2016 renderParms (1,152) & stock SnapMap baseLists from schema_slice.js
$schemaSlicePath = Join-Path $repo "third_party\snapmap_format\src\ui\webview\schema_slice.js"
$rpRows = New-Object System.Collections.Generic.List[object]
$baseListRows = New-Object System.Collections.Generic.List[object]
if (Test-Path -LiteralPath $schemaSlicePath) {
    $rawSlice = [IO.File]::ReadAllText($schemaSlicePath)
    $jStart = $rawSlice.IndexOf('{')
    $jEnd = $rawSlice.LastIndexOf('}')
    if ($jStart -ge 0 -and $jEnd -gt $jStart) {
        $jsonBody = $rawSlice.Substring($jStart, $jEnd - $jStart + 1)
        if ($PSVersionTable.PSVersion.Major -ge 6) {
            $schemaObj = ConvertFrom-Json -InputObject $jsonBody -AsHashtable -Depth 64
        } else {
            Add-Type -AssemblyName System.Web.Extensions
            $ser = New-Object System.Web.Script.Serialization.JavaScriptSerializer
            $ser.MaxJsonLength = [int]::MaxValue
            $ser.RecursionLimit = 64
            $schemaObj = $ser.DeserializeObject($jsonBody)
        }
        if ($schemaObj.ContainsKey("renderParms") -and $schemaObj["renderParms"]) {
            $rpMap = $schemaObj["renderParms"]
            foreach ($rpName in ($rpMap.Keys | Sort-Object { $_ } -Culture "")) {
                $pair = $rpMap[$rpName]
                $rawKind = if ($pair -and $pair.Count -ge 1) { [string]$pair[0] } else { "Vec" }
                $defVal = if ($pair -and $pair.Count -ge 2 -and $null -ne $pair[1]) { [string]$pair[1] } else { "" }
                $mappedKind = switch ($rawKind) {
                    "Vec"          { "Vec4" }
                    "Program"      { "Prog" }
                    "Tex"          { "Tex2D" }
                    "TexArrayCube" { "TexCube" }
                    default        { $rawKind }
                }
                if ($mappedKind -eq "Vec4" -and (-not $defVal -or -not $defVal.Trim().StartsWith("{"))) {
                    if ($defVal -match '^-?[0-9]+(\.[0-9]+)?$') {
                        $defVal = "{ $defVal, $defVal, $defVal, $defVal }"
                    } else {
                        $defVal = "{ 0, 0, 0, 0 }"
                    }
                }
                $rpRows.Add([pscustomobject]@{ name = [string]$rpName; kind = $mappedKind; def_val = $defVal })
            }
        }
        if ($schemaObj.ContainsKey("baseLists") -and $schemaObj["baseLists"]) {
            $blMap = $schemaObj["baseLists"]
            foreach ($inh in ($blMap.Keys | Sort-Object { $_ } -Culture "")) {
                $listsObj = $blMap[$inh]
                if (-not $listsObj) { continue }
                foreach ($lpath in ($listsObj.Keys | Sort-Object { $_ } -Culture "")) {
                    $entry = $listsObj[$lpath]
                    $numVal = 0
                    if ($entry -is [System.Collections.IDictionary] -and $entry.ContainsKey("num")) {
                        $numVal = [int]$entry["num"]
                    } elseif ($entry -is [int]) {
                        $numVal = [int]$entry
                    }
                    if ($numVal -gt 0) {
                        $ckey = "entitydef|" + ([string]$inh).ToLowerInvariant() + "|" + ([string]$lpath).ToLowerInvariant()
                        $baseListRows.Add([pscustomobject]@{ key = $ckey; num = $numVal })
                    }
                }
            }
        }
    }
}

# Emit pure 7-bit ASCII C header
$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("/* Generated by tools/gen_snapmap_decl_catalog.ps1 from third_party/snapmap_format/src/backend.")
[void]$sb.AppendLine(" * Do not edit manually. Pure 7-bit ASCII. */")
[void]$sb.AppendLine("#ifndef DOOMFORGE_SNAPMAP_DECL_CATALOG_GEN_INC")
[void]$sb.AppendLine("#define DOOMFORGE_SNAPMAP_DECL_CATALOG_GEN_INC")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("#define DF_GEN_DECL_ARCHETYPE_COUNT $($archRows.Count)")
[void]$sb.AppendLine("#define DF_GEN_DECL_SUBBLOCK_COUNT  $($subRows.Count)")
[void]$sb.AppendLine("#define DF_GEN_DECL_FIELD_COUNT     $($fldRows.Count)")
[void]$sb.AppendLine("#define DF_GEN_ENEMY_STANDIN_COUNT  $($standinRows.Count)")
[void]$sb.AppendLine("#define DF_GEN_RENDER_PARM_COUNT    $($rpRows.Count)")
[void]$sb.AppendLine("#define DF_GEN_BASE_LIST_COUNT      $($baseListRows.Count)")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("typedef struct df_gen_render_parm_s {")
[void]$sb.AppendLine("    const char *name;")
[void]$sb.AppendLine("    const char *kind;")
[void]$sb.AppendLine("    const char *def_val;")
[void]$sb.AppendLine("} df_gen_render_parm_t;")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("typedef struct df_gen_base_list_s {")
[void]$sb.AppendLine("    const char *key;")
[void]$sb.AppendLine("    int num;")
[void]$sb.AppendLine("} df_gen_base_list_t;")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("typedef struct df_gen_enemy_standin_s {")
[void]$sb.AppendLine("    const char *key;")
[void]$sb.AppendLine("    const char *inherit_def;")
[void]$sb.AppendLine("    const char *behavior;")
[void]$sb.AppendLine("    const char *threat;")
[void]$sb.AppendLine("    int mappings;")
[void]$sb.AppendLine("    int chainsaw_overheat_ms;")
[void]$sb.AppendLine("    double default_height;")
[void]$sb.AppendLine("    double default_fov;")
[void]$sb.AppendLine("} df_gen_enemy_standin_t;")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("typedef struct df_gen_decl_archetype_s {")
[void]$sb.AppendLine("    const char *name;")
[void]$sb.AppendLine("    int tier;")
[void]$sb.AppendLine("    const char *folder_hint;")
[void]$sb.AppendLine("    const char *lowered_class;")
[void]$sb.AppendLine("    const char *base_decl;")
[void]$sb.AppendLine("    const char *tone;")
[void]$sb.AppendLine("    const char *icon;")
[void]$sb.AppendLine("    const char *doc;")
[void]$sb.AppendLine("    const char *snippet;")
[void]$sb.AppendLine("} df_gen_decl_archetype_t;")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("typedef struct df_gen_decl_subblock_s {")
[void]$sb.AppendLine("    const char *archetype;")
[void]$sb.AppendLine("    const char *name;")
[void]$sb.AppendLine("    int takes_name_arg;")
[void]$sb.AppendLine("    const char *doc;")
[void]$sb.AppendLine("} df_gen_decl_subblock_t;")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("typedef struct df_gen_decl_field_s {")
[void]$sb.AppendLine("    const char *archetype;")
[void]$sb.AppendLine("    const char *subblock;")
[void]$sb.AppendLine("    const char *name;")
[void]$sb.AppendLine("    const char *val_type;")
[void]$sb.AppendLine("    const char *asset_ns;")
[void]$sb.AppendLine("    const char *default_val;")
[void]$sb.AppendLine("    const char *lowered_decl_path;")
[void]$sb.AppendLine("    const char *doc;")
[void]$sb.AppendLine("    int required;")
[void]$sb.AppendLine("    const char *enum_csv;")
[void]$sb.AppendLine("} df_gen_decl_field_t;")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("static const df_gen_enemy_standin_t DF_GEN_ENEMY_STANDINS[DF_GEN_ENEMY_STANDIN_COUNT] = {")
foreach ($st in $standinRows) {
    [void]$sb.AppendLine("    { `"$(Escape-CStr $st.key)`", `"$(Escape-CStr $st.inherit_def)`", `"$(Escape-CStr $st.behavior)`", `"$(Escape-CStr $st.threat)`", $($st.mappings), $($st.chainsaw_ms), $($st.height), $($st.fov) },")
}
[void]$sb.AppendLine("};")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("static const df_gen_decl_archetype_t DF_GEN_DECL_ARCHETYPES[DF_GEN_DECL_ARCHETYPE_COUNT] = {")
foreach ($a in $archRows) {
    [void]$sb.AppendLine("    { `"$(Escape-CStr $a.name)`", $($a.tier), `"$(Escape-CStr $a.folder)`", `"$(Escape-CStr $a.lowered_class)`", `"$(Escape-CStr $a.base_decl)`", `"$(Escape-CStr $a.tone)`", `"$(Escape-CStr $a.icon)`", `"$(Escape-DocStr $a.doc)`", `"$(Escape-CStr $a.snippet)`" },")
}
[void]$sb.AppendLine("};")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("static const df_gen_decl_subblock_t DF_GEN_DECL_SUBBLOCKS[DF_GEN_DECL_SUBBLOCK_COUNT] = {")
foreach ($s in $subRows) {
    [void]$sb.AppendLine("    { `"$(Escape-CStr $s.arch)`", `"$(Escape-CStr $s.name)`", $($s.takes_name), `"$(Escape-DocStr $s.doc)`" },")
}
[void]$sb.AppendLine("};")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("static const df_gen_decl_field_t DF_GEN_DECL_FIELDS[DF_GEN_DECL_FIELD_COUNT] = {")
foreach ($f in $fldRows) {
    [void]$sb.AppendLine("    { `"$(Escape-CStr $f.arch)`", `"$(Escape-CStr $f.sub)`", `"$(Escape-CStr $f.name)`", `"$(Escape-CStr $f.val_type)`", `"$(Escape-CStr $f.asset_ns)`", `"$(Escape-CStr $f.def_val)`", `"$(Escape-CStr $f.lowered_path)`", `"$(Escape-DocStr $f.doc)`", $($f.req), `"$(Escape-CStr $f.enum_csv)`" },")
}
[void]$sb.AppendLine("};")
[void]$sb.AppendLine("")
$rpArrCap = if ($rpRows.Count -gt 0) { "DF_GEN_RENDER_PARM_COUNT" } else { "1" }
[void]$sb.AppendLine("static const df_gen_render_parm_t DF_GEN_RENDER_PARMS[$rpArrCap] = {")
if ($rpRows.Count -gt 0) {
    foreach ($rp in $rpRows) {
        [void]$sb.AppendLine("    { `"$(Escape-CStr $rp.name)`", `"$(Escape-CStr $rp.kind)`", `"$(Escape-CStr $rp.def_val)`" },")
    }
} else {
    [void]$sb.AppendLine("    { NULL, NULL, NULL }")
}
[void]$sb.AppendLine("};")
[void]$sb.AppendLine("")
$blArrCap = if ($baseListRows.Count -gt 0) { "DF_GEN_BASE_LIST_COUNT" } else { "1" }
[void]$sb.AppendLine("static const df_gen_base_list_t DF_GEN_BASE_LISTS[$blArrCap] = {")
if ($baseListRows.Count -gt 0) {
    foreach ($bl in $baseListRows) {
        [void]$sb.AppendLine("    { `"$(Escape-CStr $bl.key)`", $($bl.num) },")
    }
} else {
    [void]$sb.AppendLine("    { NULL, 0 }")
}
[void]$sb.AppendLine("};")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("#endif /* DOOMFORGE_SNAPMAP_DECL_CATALOG_GEN_INC */")

$content = $sb.ToString().Replace("`r`n", "`n")
if ($Check) {
    if (-not (Test-Path -LiteralPath $outFile)) {
        Write-Error "Generated decl catalog missing: $outFile"
        exit 1
    }
    $existing = [IO.File]::ReadAllText($outFile).Replace("`r`n", "`n")
    if ($existing -ne $content) {
        Write-Error "Generated decl catalog is stale: run tools/gen_snapmap_decl_catalog.ps1"
        exit 1
    }
    Write-Output "snapmap_decl_catalog.gen.inc OK ($($archRows.Count) archetypes, $($subRows.Count) subblocks, $($fldRows.Count) fields, $($standinRows.Count) standins, $($rpRows.Count) renderParms, $($baseListRows.Count) baseLists)"
    exit 0
}

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $outFile) | Out-Null
[IO.File]::WriteAllText($outFile, $content, [System.Text.Encoding]::ASCII)
Write-Output "wrote $outFile ($($archRows.Count) archetypes, $($subRows.Count) subblocks, $($fldRows.Count) fields, $($standinRows.Count) standins, $($rpRows.Count) renderParms, $($baseListRows.Count) baseLists)"
