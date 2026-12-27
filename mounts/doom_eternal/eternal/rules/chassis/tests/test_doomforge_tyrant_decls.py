"""doomforge.tyrant: the Tyrant's decl contribution (lanes TY9, TY10)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from mounts.sdk.core.decl import decltext as T
from mounts.doom_eternal.eternal.rules.chassis.core import Ctx, check_keys, length, transform
from mounts.sdk.doom2016.decls.keys2016 import Corpus
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.core import paths as P

# the Tyrant's inventory and recipe (general code names no demon; these tests are the Tyrant's)
DEFAULT_INVENTORY = P.inventory("tyrant")
TYRANT_RECIPE = P.REPO / "doomforge" / "demons" / "tyrant" / "emit.json"

REPO = Path(__file__).resolve().parents[6]


# ---------------------------------------------------------------- decl text
def test_parse_write_handles_both_games_forms():
    text = ('{\n\tinherit = "a/b";\n\teditorVars {\n\t\tcolor = ( 1, 1, 1, 1 );\n\t\tsize = 0 0 0;\n\t}\n'
            '\tedit = {\n\t\tlist = {\n\t\t\tnum = 1;\n\t\t\titem[ 0 ] = "x\\"y";\n\t\t}\n\t}\n}\n')
    root = T.parse(text)
    assert root.scalar("inherit") == '"a/b"'
    assert root.get("editorVars").eq is False
    assert root.find("editorVars", "color").value == "( 1, 1, 1, 1 )"
    assert root.find("edit", "list", "item[0]").value == '"x\\"y"'
    again = T.parse(T.write(root))
    assert T.write(again) == T.write(root)
    assert "editorVars {" in T.write(root)


def test_norm_and_numbers():
    assert T.norm("item[12]") == "item[]" and T.norm("ptr[6]") == "ptr[]" and T.norm("edit") == "edit"
    assert T.fmt(2.0) == "2" and T.fmt(0.5) == "0.5"
    assert length("1") == "52.493438" and length("4") == "209.973753"   # 1 m and 4 m at 1 / 0.01905 units a metre


# ---------------------------------------------------------------- the key gate
def _corpus() -> Corpus:
    return Corpus({"schema": "x", "names": {}, "types": {"damage": {
        "edit": {"block": 1, "scalar": 0, "enum": []},
        "edit.damageParms": {"block": 1, "scalar": 0, "enum": []},
        "edit.damageParms.radius": {"block": 0, "scalar": 1, "enum": []},
        "edit.damageParms.damageTypes": {"block": 0, "scalar": 1, "enum": ["DAMAGETYPE_HEALTH", "DAMAGETYPE_SYNC"]},
        "inherit": {"block": 0, "scalar": 1, "enum": []},
    }}})


class _Stock:
    def has_name(self, name, type_=None):
        return False


def test_transform_converts_units_and_drops_what_2016_lacks():
    ctx = Ctx(None, _corpus(), _Stock(), set())
    tree = T.parse('{ edit = { damageParms = { radius = 2; damageTypes = "DAMAGETYPE_HEALTH DAMAGETYPE_MAX"; '
                   'allowAIVsAIMitigation = true; } } }')
    out = transform(ctx, tree, "damage", "d", "damage/d", [("edit.damageParms.radius", ("len",))])
    assert out.scalar("edit", "damageParms", "radius") == "104.986877"   # 2 m at 1 / 0.01905 units a metre
    assert out.scalar("edit", "damageParms", "damageTypes") == '"DAMAGETYPE_HEALTH"'
    assert out.find("edit", "damageParms", "allowAIVsAIMitigation") is None
    reasons = {d["key"]: d["reason"] for d in ctx.dropped}
    assert "no 2016 damage decl writes this key" in reasons["edit.damageParms.allowAIVsAIMitigation"]
    assert any(r["key"] == "edit.damageParms.radius" and r["eternal_value"] == "2" and "units" in r["rule"]
               for r in ctx.table)
    assert check_keys(ctx, out, "damage") == []
    bad = T.parse("{ edit = { invented = 1; } }")
    assert check_keys(ctx, bad, "damage")


def test_a_damage_or_explosion_length_goes_by_its_reflected_unit():
    """R-ST1: damage and explosion decls carry every length by idDamageParms' and idDeclExplosion's units, as the
    particle, fx and projectile decls do; a hand list missed the falloff distances, traceExpansionRadius and the arc's
    radius."""
    from mounts.doom_eternal.eternal.read import typeinfo
    from mounts.doom_eternal.eternal.rules.chassis.build import DAMAGE_RULES

    for t, path in (("damage", "edit.damageParms.startFalloffDistance"), ("damage", "edit.damageParms.radius"),
                    ("damage", "edit.damageParms.traceExpansionRadius"), ("explosion", "edit.fireRadius"),
                    ("projectile", "edit.notHitscanInfo.passThroughFriendliesMaxDistance")):
        assert typeinfo.is_length(t, path), (t, path)
    corpus = _corpus()
    corpus.data["types"]["damage"]["edit.damageParms.traceExpansionRadius"] = {"block": 0, "scalar": 1, "enum": []}
    ctx = Ctx(None, corpus, _Stock(), set())
    tree = T.parse("{ edit = { damageParms = { radius = 2; traceExpansionRadius = 0.5; } } }")
    out = transform(ctx, tree, "damage", "d", "damage/d", DAMAGE_RULES, units="damage")
    assert out.scalar("edit", "damageParms", "radius") == "104.986877"
    assert out.scalar("edit", "damageParms", "traceExpansionRadius") == "26.246719"


def test_an_fx_items_stop_list_keeps_any_condition_of_2016s_enum():
    """R-M21: Eternal's spawn effect stops its build-up and its pop on their own start conditions; no installed 2016
    decl lists FX_SPAWN_START or FX_TELEPORT_ENTER in a stop list, but the FX manager matches any fxCondition_t."""
    base = "edit.editEvents.item[]"
    corpus = Corpus({"schema": "x", "names": {}, "types": {"fx": {
        "edit": {"block": 1, "scalar": 0, "enum": []},
        "edit.editEvents": {"block": 1, "scalar": 0, "enum": []},
        base: {"block": 1, "scalar": 0, "enum": []},
        base + ".startCondition": {"block": 1, "scalar": 0, "enum": []},
        base + ".startCondition.num": {"block": 0, "scalar": 1, "enum": []},
        base + ".startCondition.item[]": {"block": 0, "scalar": 1, "enum": ["FX_NONE", "FX_SPAWN_START"]},
        base + ".stopCondition": {"block": 1, "scalar": 0, "enum": []},
        base + ".stopCondition.num": {"block": 0, "scalar": 1, "enum": []},
        base + ".stopCondition.item[]": {"block": 0, "scalar": 1, "enum": ["FX_NONE"]},
    }}})
    ctx = Ctx(None, corpus, _Stock(), set())
    tree = T.parse('{ edit = { editEvents = { item[0] = { startCondition = { num = 1; item[0] = "FX_SPAWN_START"; } '
                   'stopCondition = { num = 2; item[0] = "FX_SPAWN_START"; item[1] = "FX_SUMMON_START"; } } } } }')
    out = transform(ctx, tree, "fx", "f", "fx/f", [])
    stop = out.find("edit", "editEvents", "item[0]", "stopCondition")
    assert stop.scalar("item[0]") == '"FX_SPAWN_START"'          # a 2016 condition no stock stop list names: kept
    assert stop.get("item[1]") is None                            # FX_SUMMON_START is Eternal's alone: dropped
    assert check_keys(ctx, out, "fx") == []


def test_a_value_the_generator_did_not_find_is_refused_not_written_as_none():
    """R-LV6: the second demon's behaviour states no turn rate, so the entityDef was written `minRange = None;`, which
    2016's parse refuses at every Play. The key gate refuses a value written as None; a key 2016 lacks is still only
    dropped."""
    from mounts.doom_eternal.eternal.rules.chassis.core import validate
    from mounts.sdk.doom2016.decls.build import kv

    ctx = Ctx(None, _corpus(), _Stock(), set())
    root = T.parse("{ edit = { damageParms = { radius = 2; } } }")
    root.find("edit", "damageParms").children.append(kv("radius", None))
    with pytest.raises(ValueError, match="radius was written with no value"):
        validate(ctx, root, "damage", "d", "damage/d")
    gone = T.parse("{ edit = { damageParms = { invented = 1; } } }")
    gone.find("edit", "damageParms").children[0].value = "None"
    validate(ctx, gone, "damage", "d", "damage/d")                    # not a 2016 key: dropped before the value test
    assert gone.find("edit", "damageParms", "invented") is None


def test_unresolvable_references_are_dropped_not_invented():
    ctx = Ctx(None, _corpus(), _Stock(), set())
    tree = T.parse('{ inherit = "damage/firearm/rocket_launcher"; edit = { damageParms = { radius = 1; } } }')
    out = transform(ctx, tree, "damage", "d", "damage/d", [], resolve=lambda t, p: None)
    assert out.get("inherit") is None
    assert ctx.dropped[0]["reason"].startswith("names Eternal content")


# ---------------------------------------------------------------- the whole contribution
def _doom() -> Path | None:
    try:
        from mounts.sdk.local_paths import resolve_local_path

        p = Path(resolve_local_path("DOOM_INSTALL"))
    except Exception:
        return None
    return p if (p / "base" / "gameresources.pindex").is_file() else None


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    doom = _doom()
    if doom is None or not DEFAULT_INVENTORY.is_file():
        pytest.skip("needs the DOOM 2016 install and the TY1 inventory")
    from mounts.doom_eternal.eternal.rules.chassis.decls import generate

    out = P.io_path(tmp_path_factory.mktemp("tyrant_decls"))
    report = generate(out, recipe=TYRANT_RECIPE, doom_root=doom, corpus_cache=P.shared_cache() / "keys2016.json",
                      log=lambda *_: None)
    return out, report


def test_contribution_layout_and_counts(generated):
    out, report = generated
    contrib = out / "contrib"
    files = sorted(p.relative_to(contrib).as_posix() for p in contrib.rglob("*") if p.is_file())
    assert "strings.json" in files
    decls = [f for f in files if f.startswith("decls/")]
    assert all(re.fullmatch(r"decls/[a-z_0-9]+/[A-Za-z0-9_./\-]+\.decl", f) for f in decls)
    assert len(decls) == report["files"] >= 100
    images = [f for f in files if f.startswith("images/")]
    assert all(f.endswith(".bimage") for f in images) and len(images) == report["effects"]["images"] >= 40
    decalatlas = [f for f in files if f.startswith("decalatlas/")]
    assert decalatlas and len(decalatlas) == len(report["effects"]["decal_images"])   # own decals (TY14)
    assert set(files) == set(decls) | set(images) | set(decalatlas) | {"strings.json"}     # token form: no binaries
    for t in ("damage", "projectile", "weapon", "ammo", "fx", "particle", "ribbon", "entityDef", "aiBehavior"):
        assert report["counts"].get(t, 0) >= 1
    # the four damage decls the animation layer names
    for name in ("damage/ai/tyrant/melee", "damage/ai/tyrant/melee_stomp", "damage/melee/sync_kill",
                 "damage/melee/sync_kill_crucible"):
        assert (contrib / "decls" / "damage" / f"{name}.decl").is_file()
    assert (out / "conversion-table.tsv").is_file()


def test_entity_chassis(generated):
    out, _ = generated
    root = T.parse((out / "contrib/decls/entitydef/ai/demon/tyrant.decl").read_text(encoding="utf-8"))
    assert root.scalar("inherit") == '"ai/default"'
    assert root.scalar("edit", "aiHealth", "components", "components[0]", "max") == "10000"
    inv = [root.scalar("edit", "startingInventory", f"item[{i}]", "inventoryDecl") for i in range(4)]
    assert inv == [f'"mods/{{{{salt}}}}/weapon/ai/tyrant/{w}"' for w in ("rocket_base", "rocket_combo", "rocket_rain", "rocket_damaged")]
    beh = T.parse((out / "contrib/decls/aibehavior/behaviors/tyrant/default.decl").read_text(encoding="utf-8"))
    assert beh.scalar("edit", "aiFSMManagerDeclLayersConfig") == '"common"'
    memory = root.find("edit", "aiEditable", "tempMemoryData")
    assert any(row.scalar("key") == '"smp_scripted_combat"' and row.scalar("value") == "1"
               for row in memory.children if row.is_block)
    assert root.scalar("edit", "aiEditable", "perception", "fieldOfView", "value") == "360"
    assert beh.scalar("inherit") == '"behaviors/zion/default"'
    assert beh.scalar("edit", "monsterType") == '"AI_MONSTER_GENERIC"'
    assert root.scalar("edit", "aiConstants", "combat", "chainsawMSToOverheat") == "1750"
    # SCF2: the AI think fires only from the weaponSlot hand; the four Tyrant weapons are left-hand
    assert beh.scalar("edit", "weaponSlot") == '"EQUIP_LEFT_HAND"'
    assert beh.scalar("edit", "traversalBehaviors", "traversalMonsterType") == '"TRAVERSALMONSTERTYPE_REVENANT"'
    assert beh.scalar("edit", "traversalBehaviors", "traversalSubwebName") == '"snapmap_traversal"'
    assert root.scalar("edit", "aiConstants", "movement", "aasName") == '"aas_monster96"'


def test_attack_values_converted(generated):
    out, _ = generated
    d = lambda n: T.parse((out / f"contrib/decls/damage/{n}.decl").read_text(encoding="utf-8"))
    beam = d("damage/ai/tyrant/big_beam")
    assert beam.scalar("edit", "damageParms", "radius") == "131.233596"      # 2.5 m
    assert beam.scalar("edit", "damageParms", "minRetriggerTimeInSeconds", "value") == "0.5"
    assert (beam.scalar("edit", "damageParms", "minDamage"), beam.scalar("edit", "damageParms", "maxDamage")) == ("19", "38")
    p = T.parse((out / "contrib/decls/projectile/projectile/ai/tyrant/rocket_normal.decl").read_text(encoding="utf-8"))
    assert p.scalar("edit", "notHitscanInfo", "speed") == "1312.335958"   # 25 m/s
    ent = T.parse((out / "contrib/decls/entitydef/projectile_ent/ai/tyrant/rocket.decl").read_text(encoding="utf-8"))
    assert ent.scalar("edit", "seekParms", "canSeek") == "false"
    wave = T.parse((out / "contrib/decls/aicomponent_waveblast/aicomponent/waveblast/tyrant/seeker.decl").read_text(encoding="utf-8"))
    # the script seeker is the default: the clips' telegraph launches nothing
    assert wave.scalar("edit", "waveAttacks", "item[0]", "name") == '"seeker_native"'
    assert wave.scalar("edit", "waveAttacks", "item[0]", "speed") == "1574.80315"   # 30 m/s


def test_the_wave_sound_is_a_speaker_entity_the_2016_way(generated):
    """R-RF1: 2016's emitterSound is idDeclEntityDef*; the wave names an heir of speaker_beam playing the sound decl,
    as 2016's own wave (the Cyberdemon's pound_cracks) does, never the sound decl itself."""
    out, _ = generated
    contrib = out / "contrib/decls"
    wave = T.parse((contrib / "aicomponent_waveblast/aicomponent/waveblast/tyrant/seeker.decl").read_text(encoding="utf-8"))
    ref = wave.scalar("edit", "waveAttacks", "item[0]", "mainEmitterData", "emitterSound")
    assert ref == '"mods/{{salt}}/aicomponent/waveblast/tyrant/seeker_speaker"'
    speaker = T.parse((contrib / "entitydef/aicomponent/waveblast/tyrant/seeker_speaker.decl").read_text(encoding="utf-8"))
    assert speaker.scalar("inherit") == '"speaker_beam"'
    assert speaker.scalar("editorVars", "placeable") == "false"
    assert speaker.scalar("edit", "soundShader") == '"mods/{{salt}}/play_tyrant_wave_blast_{{salt}}"'


def test_every_reference_is_carried_or_engine_generic(generated):
    out, report = generated
    contrib = out / "contrib"
    own = {p.relative_to(contrib / "decls").as_posix().split("/", 1)[1][:-5].lower()
           for p in (contrib / "decls").rglob("*.decl")}
    animlayer = {"characters/monsters/tyrant", "characters/monsters/tyrant/base/tyrant.md6", "tyrant",
                 "objects/weapons/ai/tyrant_rocket_base.md6",     # the weapon md6Def (animation layer)
                 "characters/monsters/tyrant/base/tyrant_snapeditor.md6", "snapmap/demons/tyrant_snapeditor",
                 # the sync entity (glory kill): Eternal's sync model md6Def and the sync animWeb's rest node, both
                 # written by the emit's sync stage with the animation layer (doomforge.eternal.rules.sync)
                 "syncmelee/tyrant/syncentity11.md6", "syncmelee/tyrant/null/null"}
    sounds = {e["eternal"] for e in json.loads((P.sources("tyrant") / "sound_events.template.json")
                                               .read_text(encoding="utf-8"))["events"]}
    # The bank is built from the extraction's table AND the events this generation named (R-M22: an event a shared
    # parent decl names, like a base damage decl's hit sound, is in no extraction list; the converter names it when
    # Eternal's soundmetadata has it and records it in sound_requests.json, which the emitter's sound stage reads).
    from mounts.doom_eternal.eternal.rules.chassis import decls as D

    requested = set(json.loads((out / D.SOUND_REQUESTS).read_text(encoding="utf-8"))["events"])
    known = D.eternal_sound_events(P.sources("tyrant") / "inventory.json")
    assert requested and all(e.casefold() in known for e in requested), sorted(requested - sounds)
    assert "play_sfx_melee_impact_player" in requested          # the melee hit on the player (base decl melee_aoe_base)
    sounds |= requested
    # the emitter writes the materials of the mod's virtual-texture board (the recipe's layout) as decls of its own
    recipe = json.loads((REPO / "mounts/doom_eternal/packages/demons/tyrant/emit.json").read_text(encoding="utf-8"))
    layout = json.loads((REPO / recipe["vt"]["layout"]).read_text(encoding="utf-8"))
    board = {m["material"].lower() for m in layout["materials"]}
    for f in (contrib / "decls").rglob("*.decl"):
        for ref in re.findall(r"mods/\{\{salt\}\}/([A-Za-z0-9_./\-{}]+)", f.read_text(encoding="utf-8")):
            low = ref.lower()
            if low in board:
                continue
            if low.endswith("_{{salt}}"):
                assert ref[:-len("_{{salt}}")] in sounds, (f, ref)
                continue
            if low.endswith(".tga"):
                assert (contrib / "images" / (low[:-4] + ".bimage")).is_file() or \
                    (contrib / "decalatlas" / (low[:-4] + ".bimage")).is_file(), (f, ref)
                continue
            if low.startswith("md6/"):
                assert low.startswith("md6/objects/weapons/explosives/rocket/"), (f, ref)
                continue
            if low.endswith(".break"):           # a breakable entity's model: this contribution's breakable decl
                assert low[:-len(".break")] in own, (f, ref)
                continue
            fx_models = {m["out"].lower(): m for m in report["effects"]["fx_models"] if "out" in m}
            if low in fx_models:                 # an fx FX_MODEL item's static model, cooked as a .bmodel
                assert (out / "fx-model-binaries-pending" / fx_models[low]["path"]).is_file(), (f, ref)
                continue
            pmodels = {m["out"].lower(): m for m in report["effects"]["particle_models"] if "out" in m}
            if low in pmodels:                   # the mesh a particle stage draws per particle, cooked as a .pmodel
                assert (out / "fx-model-binaries-pending" / pmodels[low]["path"]).is_file(), (f, ref)
                continue
            if low.endswith(".lwo"):             # a breakable's discreteAnimation model (.dmodel; written with --salt)
                rel = f"generated/discreteanimation/mods/tokensal/{low[:-4]}.dmodel"
                assert (out / "breakable-binaries-pending" / rel).is_file(), (f, ref)
                continue
            assert low in own or low in animlayer or low.startswith("characters/monsters/tyrant/"), (f, ref)
    assert "entityDef ai/default" in report["stock_names"]


# ---------------------------------------------------------------- TY10: nothing borrowed
def test_effect_materials_are_the_tyrants_own(generated):
    out, report = generated
    eff = report["effects"]
    assert eff["failures"] == []
    assert eff["materials"] >= 45
    for f in (out / "contrib/decls/particle").rglob("*.decl"):
        for m in re.findall(r'material = "([^"]+)"', f.read_text(encoding="utf-8")):
            assert m.startswith("mods/{{salt}}/effect/") or m.startswith("lights/"), (f, m)
    for f in (out / "contrib/decls/ribbon").rglob("*.decl"):
        assert re.search(r'material = "mods/\{\{salt\}\}/effect/ribbon/', f.read_text(encoding="utf-8")), f
    for f in (out / "contrib/decls/material").rglob("*.decl"):
        text = f.read_text(encoding="utf-8")
        assert re.search(r"^(transmap|sparediffusemap)\tmods/\{\{salt\}\}/", text, re.M) or \
            re.search(r"^decal(diffuse|bump|specular)map\t\"mods/\{\{salt\}\}/", text, re.M), f
        assert "outsidenonvmtr" not in text, f       # the rocket is on the board (the emitter writes it)
    decals = report["effects"]["decals"]
    assert decals and all(img.startswith(("effect/", "textures/", "art/")) for d in decals for img in d["images"].values())
    assert (out / "contrib/decalatlas").is_dir()


def test_rocket_is_the_eternal_rocket(generated):
    out, report = generated
    ent = T.parse((out / "contrib/decls/entitydef/projectile_ent/ai/tyrant/rocket.decl").read_text(encoding="utf-8"))
    assert ent.scalar("edit", "renderModelInfo", "model") == '"mods/{{salt}}/objects/weapons/explosives/rocket.md6"'
    md6 = (out / "contrib/decls/md6def/objects/weapons/explosives/rocket.md6.decl").read_text(encoding="utf-8")
    assert 'mesh "mods/{{salt}}/md6/objects/weapons/explosives/rocket/assets/mesh/rocket.md6mesh"' in md6
    assert report["rocket"]["joints"] >= 1 and not report["rocket"]["salted"]
    assert not any("rocket_max" in n for n in report["stock_names"])


@pytest.mark.mounted
def test_no_reference_resolves_to_2016_content(generated):
    """Every name the contribution (and, when present, the TY10 emitted scratch
    folder) names that the installed game holds is a render program or
    parameter or a listed generic base; the list is printed."""

    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.doom_eternal.eternal.rules.chassis.references import scan

    out, _ = generated
    stock = StockIndex(_doom())
    folders = [out / "contrib"]
    # an emitted folder to scan as well (DOOMFORGE_EMITTED_TYRANT: a current emit; older lanes' scratch
    # folders predate the own decals and are not current evidence)
    import os

    emitted = Path(os.environ.get("DOOMFORGE_EMITTED_TYRANT", str(out / "no-emitted-folder")))
    if (emitted / "mod.json").is_file():
        folders.append(emitted)
    for folder in folders:
        rows = scan(folder, stock)
        print(f"\n{folder}: {len(rows)} names resolve to DOOM 2016 content")
        for r in rows:
            print(f"  {r['class']:16} {'/'.join(r['types']):24} {r['name']}  -- {r['reason']}")
        bad = [r for r in rows if r["class"] == "game content"]
        assert not bad, bad


def test_stock_multiplayer_body_is_only_allowed_for_its_observer():
    from mounts.doom_eternal.eternal.rules.chassis.references import _observer_players

    text = ('{ class = "idSyncEntity"; edit = { thirdPersonParticipants = { num = 1; item[0] = { '
            'entityDef = "player/mp"; animSetName = "thirdPerson_instigator"; spawnAction = "SPAWN_NEVER"; } } } }')
    assert _observer_players(text) == {"player/mp"}
    assert not _observer_players(text.replace("thirdPerson_instigator", "thirdPerson_target"))
    assert not _observer_players(text.replace("num = 1;", 'num = 1; unrelated = "player/mp";'))
    assert not _observer_players(text.replace("idSyncEntity", "idAI2"))


def test_impact_lists_carry_their_count_and_the_weapon_its_md6(generated):
    out, _ = generated
    decls = out / "contrib/decls"
    files = sorted((decls / "projectileimpacteffect").rglob("*.decl"))
    assert files
    for f in files:
        text = f.read_text(encoding="utf-8")
        # 2016 sizes an idList from num ("array element 0 out of range" without it: TL1)
        assert text.count("particleImpact = {") == len(re.findall(r"particleImpact = \{\s*num = \d+;", text)), f
    w = T.parse((decls / "weapon/weapon/ai/tyrant/rocket_base.decl").read_text(encoding="utf-8"))
    assert w.scalar("edit", "thirdPersonMD6") == '"mods/{{salt}}/objects/weapons/ai/tyrant_rocket_base.md6"'


def test_toybox_row_places_on_the_floor_and_poses_with_the_editor_model(generated):

    out, _ = generated
    row = T.parse((out / "contrib/decls/snapeditorentitydef/demons/tyrant_enc.decl").read_text(encoding="utf-8"))
    size = [int(row.scalar("edit", "renderInfo", "size", k)) for k in "xyz"]
    assert size[2] <= 192 and size[0] == size[1] == 128          # TL2 D6: taller than 192 starts below the floor
    # the chassis's editor names (ctx.names) are the animation table's editor model and web
    table = json.loads((P.REPO / "mounts/doom_eternal/packages/demons/tyrant/animation.json").read_text(encoding="utf-8"))["editor"]
    assert row.scalar("edit", "renderInfo", "renderModelName") == f'"mods/{{{{salt}}}}/{table["md6def"]}"'
    assert row.scalar("edit", "eventInfo", "animWebDecl") == f'"mods/{{{{salt}}}}/{table["animweb"]}"'
    ent = T.parse((out / "contrib/decls/entitydef/ai/demon/tyrant.decl").read_text(encoding="utf-8"))
    assert ent.scalar("edit", "clipModelInfo", "size", "z") != "192"  # the demon's own collision is untouched


# ---------------------------------------------------------------- the aim graph and the engine's fire-control data
def _decl(out, folder, name):
    return T.parse((out / "contrib/decls" / folder / (name + ".decl")).read_text(encoding="utf-8"))


def test_entity_binds_the_aim_graph_and_tracking_parms(generated):
    out, _report = generated
    ent = _decl(out, "entitydef", "ai/demon/tyrant")
    assert ent.scalar("edit", "aiConstants", "animation", "fkGraph") == '"mods/{{salt}}/tyrant"'
    lst = ent.find("edit", "aiEditable", "behaviors", "trackingParmsList")
    names = [lst.scalar(f"item[{i}]", "name") for i in range(int(lst.scalar("num")))]
    assert names[0] == '"default"' and '"precise"' in names          # the name the clips' ae_setOverrideTrackingParms uses
    for i in range(len(names)):
        for key in ("aimTrackingParms", "lookTrackingParms"):
            ref = T.unquote(lst.scalar(f"item[{i}]", key))
            assert (out / "contrib/decls/trackingparms" / (ref[len("mods/{{salt}}/"):] + ".decl")).is_file(), ref
    assert (out / "contrib/decls/fkgraph/tyrant.decl").is_file()
    fk = (out / "contrib/decls/fkgraph/tyrant.decl").read_text(encoding="utf-8")
    for effector in ("orientation_aim", "focus_aim", "focus_aim_precise", "focus_look", "orientation_look"):
        assert f'name = "{effector}";' in fk


def test_behaviour_carries_turn_parms_focus_track_and_the_hold_times(generated):
    out, _report = generated
    beh = _decl(out, "aibehavior", "behaviors/tyrant/default")
    turn = beh.find("edit", "turnParms")
    assert turn is not None and all(turn.scalar(f"item[{i}]") for i in range(3))
    for i in range(3):
        ref = T.unquote(turn.scalar(f"item[{i}]"))
        decl = T.parse((out / "contrib/decls/aiturnparms" / (ref[len("mods/{{salt}}/"):] + ".decl")).read_text(encoding="utf-8"))
        assert decl.scalar("edit", "allowTurns") == "true" and decl.scalar("edit", "turnToFocus") == "true"
    assert beh.scalar("edit", "focusTrackBehavior", "allowTrackingInTraversals") == "true"
    # the muzzle-reference aim mode is off: its solve thrashed the upper body live (aibuild.py)
    assert beh.scalar("edit", "focusTrackBehavior", "useMuzzleReferenceTag") is None
    assert beh.scalar("edit", "focusTrackBehavior", "allowTrackingInTraversals") == "true"
    # the engine reads the hold times from the list entry the weapon's prefix names (Eternal's values, seconds)
    entry = beh.find("edit", "weaponUseBehaviorList", "item[0]")
    assert entry.scalar("name") == '"default"'
    for key in ("minTriggerHoldDurationClose", "minTriggerHoldDurationFar"):
        assert entry.scalar("data", key, "minRange") == "1" and entry.scalar("data", key, "maxRange") == "2"
    assert beh.scalar("edit", "defaultWeaponPrefix") == '"rocket_"'
    assert beh.scalar("edit", "weaponSlot") == '"EQUIP_LEFT_HAND"'


def test_behaviour_carries_eternals_alias_remapping_of_the_recoil_as_weapon_use_entries(generated):
    # Eternal: animation.aliasRemappings (0x140716C20, asked by the recoil play at every shot); 2016 selects a
    # weapon-use entry by name: one entry per replacement, the one without a replacement has no recoil alias
    out, report = generated
    beh = _decl(out, "aibehavior", "behaviors/tyrant/default")
    entries = beh.find("edit", "weaponUseBehaviorList")
    assert entries.scalar("num") == "3"
    by_name = {T.unquote(entries.scalar(f"item[{i}]", "name")): entries.find(f"item[{i}]", "data") for i in range(3)}
    assert set(by_name) == {"default", "recoil:", "recoil:combat/additive/additive_shoot_walking_01"}
    assert by_name["default"].scalar("recoilAnimAlias") == '"combat/additive/additive_shoot_idle_01"'
    assert by_name["recoil:"].scalar("recoilAnimAlias") is None                     # nothing plays in the mortar nodes
    assert by_name["recoil:combat/additive/additive_shoot_walking_01"].scalar("recoilAnimAlias") ==         '"combat/additive/additive_shoot_walking_01"'
    for data in by_name.values():                              # every entry keeps the weapon use's other values
        assert data.scalar("minTriggerHoldDurationClose", "minRange") == "1"
        assert data.scalar("recoilAnimAlphas", "maxRange") == "1"
    assert beh.find("edit", "animation") is None               # 2016's aiBehavior has no animation block


def test_every_weapon_carries_what_the_engines_fire_control_reads(generated):
    out, _report = generated
    base = _decl(out, "weapon", "weapon/ai/tyrant/rocket_base")
    assert base.scalar("edit", "equipSlot") == '"EQUIP_LEFT_HAND"'
    assert base.scalar("edit", "firingInterval") == "75" and base.scalar("edit", "maxRange") == "5249.343832"   # 100 m
    for i in range(5):                                      # skillSettings is indexed by difficulty: all five rows
        row = base.find("edit", "skillSettings", f"skillSettings[{i}]")
        assert [row.scalar(k) for k in ("minRepullTriggerInterval", "maxRepullTriggerInterval", "minBurstDuration",
                                        "maxBurstDuration")] == ["1300", "2000", "300", "600"]
    assert base.scalar("edit", "usesFireControl") == "true"
    for name in ("rocket_combo", "rocket_rain", "rocket_damaged"):
        w = _decl(out, "weapon", f"weapon/ai/tyrant/{name}")
        assert w.scalar("inherit") == '"mods/{{salt}}/weapon/ai/tyrant/rocket_base"'    # range, repull and slot inherited


def test_threat_table_comes_from_the_damage_state_graph(generated):
    """R-GAPS-B gap 1: rows from the graph's SDPS entries, a scale row per paired decl, no default falter,
    useFullSearch false (doomforge.eternal.rules.chassis.threat)."""
    out, _report = generated
    t = _decl(out, "aithreatmanagement", "threat/tyrant")
    e = t.get("edit")
    assert e.scalar("useFullSearch") == "false"
    default = [c for c in e.find("defaultMapping", "table", "reactions").children if c.key.startswith("item[")]
    assert [T.unquote(r.scalar("reaction")) for r in default] == ["PAIN_STAGGER_VULNERABLE", "PAIN_TWITCH_HEAVY"]
    maps = {T.unquote(m.scalar("damageDecl")): [c for c in m.find("table", "reactions").children
                                               if c.key.startswith("item[")]
            for m in e.get("mappings").children if m.key.startswith("item[")}
    ss = maps["damage/zion/firearm/sp/12_gauge_double"]
    assert (ss[0].scalar("totalDamageNeeded"), ss[0].scalar("stimulusScale"), T.unquote(ss[0].scalar("reaction"))) == \
        ("-1", "1.3333", "PAIN_NONE")
    assert any(T.unquote(r.scalar("reaction")) == "PAIN_PUSHBACK" and r.scalar("totalDamageNeeded") == "1550"
               and r.scalar("minRetriggerTime", "value") == "8000" for r in ss)
    assert not any(T.unquote(r.scalar("reaction")) == "PAIN_TWITCH_HEAVY"
                   for r in maps["damage/zion/firearm/sp/heavy_rifle_burst"])
    assert "damage/zion/firearm/sp/chaingun_gatling" not in maps


def test_fx_sound_item_that_starts_an_endless_loop_is_stop_sound(generated):
    """R-SP1: the blade hum (an event holding an endless loop that only its fx item ends) is written stopSound true;
    a one-shot sound item is left as Eternal has it."""
    out, _ = generated
    fx = T.parse((out / "contrib/decls/fx/character/tyrant/tyrant.decl").read_text(encoding="utf-8"))
    by_name = {T.unquote(ev.scalar("name")): ev for ev in fx.find("edit", "editEvents").children if ev.key.startswith("item[")}
    hum = by_name["blade_on_sound"].get("soundParms")
    assert T.unquote(hum.scalar("sound")) == "mods/{{salt}}/play_tyrant_sword_on_with_loop_{{salt}}"
    assert hum.scalar("stopSound") == "true"
    marker = T.parse((out / "contrib/decls/fx/character/tyrant/rain_target.decl").read_text(encoding="utf-8"))
    one_shots = [ev.get("soundParms") for ev in marker.find("edit", "editEvents").children
                 if ev.key.startswith("item[") and ev.get("soundParms") is not None]
    assert one_shots and all(sp.scalar("stopSound") is None for sp in one_shots)


def test_the_teleport_in_is_2016s_own_at_the_demons_height(generated):
    """R-TY5: the spawn entity inherits 2016's teleport for its largest demons and scales it by the clip height
    (209.97 units) over the Mancubus's 144; Eternal's teleport effect is not carried."""
    out, _ = generated
    ent = T.parse((out / "contrib/decls/entitydef/ai/demon/tyrant.decl").read_text(encoding="utf-8"))
    name = T.unquote(ent.scalar("edit", "aiEditable", "spawnSettings", "spawnFXEntityDef"))
    spawn = T.parse((out / "contrib/decls/entitydef" / (name.split("/", 2)[2] + ".decl")).read_text(encoding="utf-8"))
    assert T.unquote(spawn.scalar("inherit")) == "zion/ai/spawnfx/default_mancubus"
    assert float(spawn.scalar("edit", "fxSizeScalar")) == pytest.approx(209.973753 / 144, abs=1e-5)
    assert not (out / "contrib/decls/fx/character/generic/demon_spawn_in_tyrant.decl").exists()


def test_the_lasers_ribbons_live_as_2016s_redrawn_beams(generated):
    """R-TY5: the two ribbons the laser targeter draws are written 2016's 1 ms; the blade's swipe keeps Eternal's life."""
    out, _ = generated
    for name, ms in (("lock_on", "1"), ("main_beam", "1"), ("swipe", "100")):
        rib = T.parse((out / f"contrib/decls/ribbon/ai/tyrant/{name}.decl").read_text(encoding="utf-8"))
        assert rib.scalar("edit", "duration") == ms, name


def test_the_tracking_parms_list_always_has_the_default_entry_2016_falls_back_to():
    """R-LV6: 2016's tracker takes the entry asked for by name, else the one named "default" (VK 0x14043DB10); the
    second demon's graph names its one entry "aim", so its spawn faulted. The first entry is also written as the
    default; a list that has one is left as it is."""
    from types import SimpleNamespace
    from mounts.doom_eternal.eternal.rules.chassis.aibuild import _tracking_parms_list

    rows = []
    look = {"name": "look", "look": "trackingparms/x/look_look"}

    def ctx_of(names):
        return SimpleNamespace(aim={"tracking_entries": [{"name": n, "aim": f"trackingparms/x/aim_{n}"} for n in names]
                                    + [look]},
                               names=SimpleNamespace(entity="ai/x", fkgraph="x"),
                               row=lambda *a: rows.append(a))

    out = _tracking_parms_list(ctx_of(["aim"]))
    assert out.scalar("num") == "2"
    assert out.find("item[1]", "name").value == '"default"'
    assert out.find("item[1]", "aimTrackingParms").value == out.find("item[0]", "aimTrackingParms").value
    out = _tracking_parms_list(ctx_of(["default", "precise"]))
    assert out.scalar("num") == "2" and out.find("item[0]", "name").value == '"default"'
