"""The DOOM Eternal weapon rules against what DOOM 2016 reads: the hands web's mod select and scalars, edge filters,
the fire mode's shoot state, the shared pool's ammo type, the enum prune, and the strip tables' own sentences."""

from __future__ import annotations

import re

import pytest

from mounts.sdk.core.decl import decltext
from mounts.sdk.doom2016.anim import vocab
from mounts.sdk.doom2016.checks import grammar as G
from mounts.sdk.doom2016.decls.keys2016 import Corpus
from mounts.sdk.doom2016.weapon import read_host_subweb
from mounts.doom_eternal.eternal.emit import emitter as E
from mounts.doom_eternal.eternal.rules.weapon import build_hands_subweb, build_player_ammo, build_player_weapon
from mounts.doom_eternal.eternal.rules.weapon import decls as D
from mounts.doom_eternal.eternal.rules.weapon.handsweb import collapse_mod_select, normalize_unknown_scalars


def test_valid_ammo_cost_matches_each_renamed_clip_including_zero():
    source = decltext.parse("""{ edit = { validAmmoClips = {
        num = 3;
        item[0] = { validAmmoDecl = "primary"; }
        item[1] = { validAmmoDecl = "unselected"; ammoPerShot = 10; }
        item[2] = { validAmmoDecl = "free"; ammoPerShot = 0; }
    } } }""")
    renamed = {"primary": "mods/demo/cells", "free": "mods/demo/discharge"}
    result = build_player_weapon(source, "test", valid_ammo_decls=list(renamed.values()),
                                 resolve=lambda raw, _: renamed.get(raw, raw))
    clips = result.root.find("edit", "validAmmoClips")
    assert clips.scalar("item[0]", "ammoPerShot") is None
    assert clips.scalar("item[1]", "ammoPerShot") == "0"


def test_shot_damage_table_uses_source_thresholds_and_normalized_damage():
    source = decltext.parse("""{ edit = { chargeInfo = { chargeItems = { item[0] = {
        chargeProperty = "CHARGE_PROPERTY_PRIMARY_CHARGE_SECONDARY_DAMAGE_SCALE";
        valuesAtShotCount = {
            item[0] = { shotCount = 2; valueFloat = 40; }
            item[1] = { shotCount = 8; valueFloat = 100; }
        }
    } } } } }""")
    assert D.shot_damage_table(source) == (
        "{ snap clamp min 0 max 100 left 0 right 100 {0:0, 0.1875:0.4, 0.9375:1, 1:1} }\n")


def test_empty_damage_mitigation_list_clears_per_target_source_modifiers():
    src = decltext.parse("""{ edit = { damageParms = {
        aiDamageMitigation = { num = 1; item[0] = { monsterType = "ANY"; maxDamage = 42; } }
    } } }""")
    result = D.build_player_damage(src, "runtime_damage", extra_fields={"damageParms": {"aiDamageMitigation": []}})
    assert result.root.find("edit", "damageParms", "aiDamageMitigation") is None


# ------------------------------------------------------------------ weaponModSelect, written out per variant
def test_mod_select_takes_the_variants_clip_at_every_offset():
    assert collapse_mod_select("anim[weaponModSelect]", 2, 4) == ("anim2", True)
    assert collapse_mod_select("anim[weaponModSelect+1]*shootAnimRate", 1, 4) == ("anim2*shootAnimRate", True)
    assert collapse_mod_select("anim[ weaponModSelect + 2 ]", 2, 4) == ("anim3", True)      # clamped to the tree
    assert collapse_mod_select("Lerp(anim0,anim1,weaponModSelect)", 1, 2) == ("Lerp(anim0,anim1,1)", True)
    assert collapse_mod_select("anim0*shootAnimRate", 1, 2) == ("anim0*shootAnimRate", False)


def test_a_state_the_primary_shot_also_enters_selects_by_zoom():
    # the primary's shot and the mod's both pass through such a state: the mod's clip plays while the mod is held
    assert collapse_mod_select("anim[weaponModSelect]*shootAnimRate", 1, 3, by_zoom=True) == (
        "Lerp(anim0*shootAnimRate,anim1*shootAnimRate,zoomPCT)", True)
    assert collapse_mod_select("anim[weaponModSelect+1]", 1, 3, by_zoom=True) == ("Lerp(anim1,anim2,zoomPCT)", True)
    assert collapse_mod_select("anim[weaponModSelect]", 0, 3, by_zoom=True) == ("anim0", True)    # the same clip


def test_scalars_the_2016_web_does_not_declare_leave_the_equation():
    known = frozenset({"zoomPCT", "shootAnimRate"})
    assert normalize_unknown_scalars("anim[fireModeSelect+1]*shootAnimRate", known) == ("anim1*shootAnimRate", True)
    assert normalize_unknown_scalars("anim0*equipAnimRate*shootAnimRate", known) == ("anim0*shootAnimRate", True)
    assert normalize_unknown_scalars("Lerp(anim0,anim1,modCharge)", known) == ("Lerp(anim0,anim1,0)", True)
    assert normalize_unknown_scalars("Lerp(anim0,anim1,modCharge)", known, {"modCharge": 1}) == (
        "Lerp(anim0,anim1,1)", True)
    assert normalize_unknown_scalars("Lerp(anim0,anim1,modCharge)", known, {"modCharge": "zoomPCT"}) == (
        "Lerp(anim0,anim1,zoomPCT)", True)
    assert normalize_unknown_scalars("Lerp(anim0,anim1,zoomPCT)", known) == ("Lerp(anim0,anim1,zoomPCT)", False)


# ------------------------------------------------------------------ the subweb, as 2016's parser reads it
def _alias(clip: str) -> str:
    return 'alias {\nname "%s"\nwrap WRAP_CLAMP\n}\n' % clip


def _tree(index: int, eq: str, *clips: str) -> str:
    return 'tree {\nmodelIndex %d\nblendEq "%s"\nanims {\n%s}\n}\n' % (index, eq, "".join(_alias(c) for c in clips))


def _edge(state: str, parms: str = "", subweb: str = "") -> str:
    return ('edge {\ntoState "%s"\n' % state + ('toSubWeb "%s"\n' % subweb if subweb else "")
            + ("blendParms {\n%s}\n" % parms if parms else "") + "}\n")


def _node(name: str, trees: str, edges: str) -> str:
    return 'node "%s" {\nprops {\ndelta DELTA_DEFAULT\n}\nblendTrees {\n%s}\nedges {\n%s}\n}\n' % (name, trees, edges)


def _web(models: tuple[str, ...], subweb: str, nodes: str, scalars: str = "") -> str:
    return ("{\nprops {\nmodelInfos {\n" + "".join('"%s" ""\n' % m for m in models) + "}\n}\nstates {\n}\n"
            + scalars + 'subWebs {\nsubWeb "%s" {\n%s}\n}\n}\n' % (subweb, nodes))


ETERNAL_WEB = _web(
    ("md6def/player/fp_hands.md6", "md6def/objects/weapons/alpha.md6"), "alpha",
    _node("idle", _tree(0, "anim0", "md6/hands/idle.md6anim") + _tree(1, "anim0", "md6/wpn/idle.md6anim"),
          _edge("shoot") + _edge("alt_shoot"))
    + _node("shoot",
            _tree(0, "anim0*shootAnimRate", "md6/hands/shoot.md6anim")
            + _tree(1, "anim0*shootAnimRate", "md6/wpn/shoot.md6anim"),
            _edge("shoot_delay", 'srcAnim "md6/hands/shoot.md6anim"\nblendType BLEND_EASEIN_EASEOUT\ndestDuration 2\n'
                                 "easeInCurve 3\n"))
    + _node("alt_shoot",
            _tree(0, "anim[weaponModSelect]*shootAnimRate", "md6/hands/shoot.md6anim", "md6/hands/alt_mod1.md6anim"),
            _edge("shoot_delay", 'srcAnim "md6/hands/not_carried.md6anim"\nexceptLooping\n')
            + _edge("bringup", subweb="other"))
    + _node("shoot_delay",
            _tree(0, "anim[weaponModSelect]*recoverRate", "md6/hands/delay.md6anim", "md6/hands/delay_mod1.md6anim"),
            _edge("idle", "sourceEndRelative\n")))

HOST_WEB = _web(
    ("player/fp_hands.md6", "objects/weapons/stockgun.md6"), "stockgun",
    _node("idle", _tree(0, "anim0", "md6/stock/hands/idle.md6anim"), _edge("jump"))
    + _node("jump", _tree(0, "anim0", "md6/stock/hands/jump.md6anim"), _edge("idle")),
    scalars="scalars {\nzoomPCT 0\nshootAnimRate 1\n}\n")


def _build(**kw):
    return build_hands_subweb(
        ETERNAL_WEB, "alpha", weapon_md6="mods/abcdefgh/objects/weapons/alpha.md6", out_subweb="alpha_mod1",
        mod_index=1,
        hands_clip_namer=lambda clip: clip.replace("md6/hands/", "md6/mods/abcdefgh/hands/"),
        weapon_clip_namer=lambda clip: clip.replace("md6/wpn/", "md6/mods/abcdefgh/wpn/"),
        **kw)


def test_the_subweb_is_written_as_2016_reads_it():
    res = _build()
    out: list[dict] = []
    G.hands_fragment("decls/hands_subweb/alpha_mod1.decl", G.parse_text(res.decl_text), out)
    assert out == []
    by_name = {n.name: n for n in res.nodes}

    # an edge's parms: a blend type quoted, a key no stock web writes left out and counted
    shoot_edge = by_name["shoot"].edges[0]
    assert shoot_edge.blend_parms == {
        "srcAnim": "md6/mods/abcdefgh/hands/shoot.md6anim", "blendType": "BLEND_EASEIN_EASEOUT", "destDuration": 2}
    assert 'blendType "BLEND_EASEIN_EASEOUT"' in res.decl_text
    assert res.dropped_blend_parms == {"easeInCurve": 1}
    # a filter names the clip as it was carried; one naming a clip that was not carried filters nothing
    alt_edges = by_name["alt_shoot"].edges
    assert [(e.to_state, e.to_subweb) for e in alt_edges] == [("alt_shoot_delay", None)]  # split off shared recovery
    assert alt_edges[0].blend_parms == {"srcAnim": "", "exceptLooping": True}
    assert res.cleared_filters == ["alt_shoot -> alt_shoot_delay: srcAnim md6/hands/not_carried.md6anim"]

    # the mod's own state plays the mod's clip; shared shoot_delay splits cleanly into primary shoot_delay (anim0)
    # and alt_shoot_delay (anim1) so releasing RMB never blends primary and mod recovery clips on zoomPCT
    assert by_name["alt_shoot"].trees[0].blend_eq == "anim1*shootAnimRate"
    assert by_name["shoot_delay"].trees[0].blend_eq == "anim0"
    assert by_name["alt_shoot_delay"].trees[0].blend_eq == "anim1"
    assert {c["node"] for c in res.collapsed_equations} == {"alt_shoot", "shoot_delay", "alt_shoot_delay"}
    assert res.host is None


def test_the_subweb_takes_its_hosts_states_and_scalars():
    host = read_host_subweb(HOST_WEB, "stockgun")
    res = _build(host=host, host_weapon_model="objects/weapons/stockgun.md6")
    assert [n.name for n in res.nodes] == ["idle", "shoot", "alt_shoot", "shoot_delay", "alt_shoot_delay", "jump"]
    assert res.host["states_taken"] == ["jump"] and res.host["host"] == "player/fp_hands_mp::stockgun"
    by_name = {n.name: n for n in res.nodes}
    assert [e.to_state for e in by_name["idle"].edges] == ["shoot", "alt_shoot", "jump"]
    assert [a.clip for a in by_name["jump"].trees[0].anims] == ["md6/stock/hands/jump.md6anim"]
    assert by_name["jump"].edges[0].to_state == "idle"
    out: list[dict] = []
    G.hands_fragment("decls/hands_subweb/alpha_mod1.decl", G.parse_text(res.decl_text), out)
    assert out == []


def test_every_blend_parms_key_the_rule_writes_is_one_2016_reads():
    assert set(vocab.ANIMWEB_BLENDPARMS_2016) <= G.AW_BLOCKS[G.AW_BLENDPARMS]
    assert set(vocab.ANIMWEB_BLENDPARMS_2016.values()) == {"string", "number", "flag"}


# ------------------------------------------------------------------ the decls
def _corpus(types: dict[str, dict[str, list[str]]]) -> Corpus:
    return Corpus({"types": {
        t: {path: {"block": 0, "scalar": 1, "decls": 1, "enum": enum, "median": None, "n_numeric": 0}
            for path, enum in paths.items()} for t, paths in types.items()}, "names": {}})


def test_a_fire_mode_with_an_alt_shot_names_its_shoot_state():
    tree = decltext.parse('{ edit = { hasAltShoot = true; scaleShootAnimToFiringInterval = true; singleTapFire = true; '
                          "chargeInfo = { chargeWhileUnequipped = true; } } }")
    built = build_player_weapon(tree, "weapon/player/alpha_mod")
    edit = built.root.find("edit")
    assert decltext.unquote(edit.scalar("overrideShootState")) == D.ALT_SHOOT_STATE == "alt_shoot"
    assert edit.get("hasAltShoot") is None
    # keys stock 2016 decls write are not Eternal's alone
    assert edit.scalar("scaleShootAnimToFiringInterval") == "true" and edit.scalar("singleTapFire") == "true"
    assert edit.scalar("chargeInfo", "chargeWhileUnequipped") == "true"
    assert built.dropped == []

    named = decltext.parse('{ edit = { hasAltShoot = true; overrideShootState = "shoot_burst"; } }')
    assert decltext.unquote(
        build_player_weapon(named, "weapon/player/a").root.scalar("edit", "overrideShootState")) == "shoot_burst"
    plain = build_player_weapon(decltext.parse("{ edit = { hasAltShoot = false; } }"), "weapon/player/b")
    assert plain.root.find("edit").get("overrideShootState") is None
    assert plain.root.find("edit").get("hasAltShoot") is None


def test_an_ammo_drawn_from_a_2016_pool_takes_the_pools_type():
    tree = decltext.parse('{ edit = { maxCount = 20; ammoType = "AMMOTYPE_ETERNAL_SHELLS"; } }')
    pooled = build_player_ammo(tree, "ammo/player/alpha", shared_ammo_pool="ammo/sharedammopool/shells")
    assert pooled.root.find("edit").get("ammoType") is None
    assert [(d["key"], d["value"]) for d in pooled.dropped] == [("edit.ammoType", '"AMMOTYPE_ETERNAL_SHELLS"')]
    own = build_player_ammo(tree, "ammo/player/alpha")
    assert own.root.find("edit").get("ammoType") is not None and own.dropped == []


def test_an_enum_member_no_stock_decl_writes_survives_the_prune():
    corpus = _corpus({"weapon": {"edit.snapWeaponFamily": ["WEAPON_FAMILY_PLASMA_RIFLE"]}})
    tree = decltext.parse("{ edit = { } }")
    free = build_player_weapon(tree, "weapon/player/a", snap_weapon_family="WEAPON_FAMILY_POWER_WEAPONS",
                               key_corpus=corpus)
    assert decltext.unquote(free.root.scalar("edit", "snapWeaponFamily")) == "WEAPON_FAMILY_POWER_WEAPONS"
    assert free.dropped == []
    bogus = build_player_weapon(tree, "weapon/player/a", snap_weapon_family="WEAPON_FAMILY_OF_NO_GAME",
                                key_corpus=corpus)
    assert bogus.root.find("edit") is None or bogus.root.find("edit").get("snapWeaponFamily") is None
    assert [d["reason"] for d in bogus.dropped] == [
        'enum value "WEAPON_FAMILY_OF_NO_GAME" absent from 2016 weapon corpus']


def test_a_carried_reference_is_resolved_only_where_the_key_stays():
    corpus = _corpus({"weapon": {"edit.weaponFX": []}})
    tree = decltext.parse('{ edit = { weaponFX = "weapon/alpha/fx"; eternalOnlyRef = "weapon/alpha/other"; } }')
    asked: list[str] = []

    def resolve(value: str, path: str):
        asked.append(path)
        return "mods/abcdefgh/" + value

    built = build_player_weapon(tree, "weapon/player/a", key_corpus=corpus, resolve=resolve)
    assert decltext.unquote(built.root.scalar("edit", "weaponFX")) == "mods/abcdefgh/weapon/alpha/fx"
    assert [d["key"] for d in built.dropped] == ["edit.eternalOnlyRef"]
    assert all("eternalOnlyRef" not in path for path in asked)           # a pruned key carries nothing with it


def test_no_strip_reason_claims_absence_in_a_form_the_gate_cannot_hold():
    for table in (D.ETERNAL_ONLY_WEAPON_FIELDS, D.ETERNAL_ONLY_PROJECTILE_FIELDS, D.ETERNAL_ONLY_DAMAGE_FIELDS):
        for key, reason in table.items():
            assert key.startswith("edit.") and reason.strip(), key
    for key in ("edit.hasAltShoot", "edit.singleTapFire", "edit.scaleShootAnimToFiringInterval",
                "edit.chargeInfo.chargeWhileUnequipped"):
        assert key not in D.ETERNAL_ONLY_WEAPON_FIELDS


@pytest.mark.mounted
def test_no_strip_reason_says_2016_lacks_a_key_stock_decls_write():
    from mounts.sdk.core import paths as P
    from mounts.sdk.local_paths import resolve_local_path

    corpus = Corpus.load_or_build(resolve_local_path("DOOM_INSTALL"), P.shared_cache() / "keys2016.json")
    false: list[str] = []
    for kind, table in (("weapon", D.ETERNAL_ONLY_WEAPON_FIELDS), ("projectile", D.ETERNAL_ONLY_PROJECTILE_FIELDS),
                        ("damage", D.ETERNAL_ONLY_DAMAGE_FIELDS)):
        for key, reason in table.items():
            if corpus.has(kind, re.sub(r"\[\d+\]", "[]", key)) and any(c in reason for c in D.ABSENCE_CLAIM):
                false.append(f"{kind} {key}: {reason}")
    assert false == []


# ------------------------------------------------------------------ the emit
def test_a_weapon_emit_checks_itself_before_the_ledger():
    stages = E.stage_list_for("weapon")
    assert "_weapon_check" in stages and "_weapon_check" not in E.stage_list_for("enemy")
    assert stages.index("_weapon_scripts") < stages.index("_weapon_check") < stages.index("_check")


# ------------------------------------------------------------------ Bug D1, Bug D2, custom family, and 5 variants
def test_weapon_ref_resolver_salts_ported_sounds_ahead_of_stock_sp_collisions():
    from types import SimpleNamespace
    from mounts.doom_eternal.eternal.emit.stages.weapon import WeaponStage

    class _FakeStock:
        def __init__(self, names: set[str]):
            self._names = names

        def has_name(self, name: str, *_args) -> bool:
            return name in self._names

    stage = SimpleNamespace(
        salt="s2qxwib8",
        stock=_FakeStock({"play_wpn_sp_shotgun_fire", "play_sfx_rocket_passby", "play_stock_only"}),
    )
    resolve = WeaponStage._weapon_ref_resolver(
        stage,
        decl_map={},
        sound_events={"play_wpn_sp_shotgun_fire", "play_sfx_rocket_passby"},
    )
    # Ported Eternal sounds colliding with stock DOOM 2016 SP names MUST salt to mods/<salt>/<leaf>_<salt>
    assert resolve("play_wpn_sp_shotgun_fire", "edit.fireSound") == "mods/s2qxwib8/play_wpn_sp_shotgun_fire_s2qxwib8"
    assert resolve("play_sfx_rocket_passby", "edit.notHitscanInfo.whizBySound") == (
        "mods/s2qxwib8/play_sfx_rocket_passby_s2qxwib8"
    )
    assert stage.weapon_sound_requests == ["play_wpn_sp_shotgun_fire", "play_sfx_rocket_passby"]
    # Already-salted mod refs and stock-only / ui refs remain untouched
    assert resolve("mods/s2qxwib8/play_custom_s2qxwib8", "edit.fireSound") == "mods/s2qxwib8/play_custom_s2qxwib8"
    assert resolve("ui/warning/low_ammo", "edit.lowAmmoWarningSound") == "ui/warning/low_ammo"
    assert resolve("play_stock_only", "edit.fireSound") == "play_stock_only"


def test_md6def_clip_event_supplements_inject_pump_sounds_and_check_frame_bounds():
    from mounts.doom_eternal.eternal.rules.animation import md6def as MD6

    clip = "md6/objects/weapons/alpha/base/core/shoot_delay.md6anim"
    raw_md6 = (
        "{\n"
        "\tinit {\n"
        '\t\tmesh "md6/objects/weapons/alpha/assets/mesh/alpha.md6mesh"\n'
        "\t}\n"
        "\tjointGroups {\n"
        "\t}\n"
        "\tevents {\n"
        f'\t\tanim "{clip}" {{\n'
        '\t\t\tevent "ae_ejectShell" {\n'
        "\t\t\t\tframe 7.0000\n"
        "\t\t\t\trow 0\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t}\n"
        "\taliases {\n"
        "\t\talias {\n"
        '\t\t\tname "shoot_delay"\n'
        f'\t\t\tanim "{clip}"\n'
        "\t\t}\n"
        "\t}\n"
        "\tprops {\n"
        "\t}\n"
        "}\n"
    )
    namer = MD6.DeclNamer({})
    supplements = {
        clip: [
            {"command": "ae_soundBody", "frame": 4, "row": 1, "sound": "play_wpn_sp_shotgun_pump_in"},
            {"command": "ae_soundBody2", "frame": 10, "row": 2, "sound": "play_wpn_sp_shotgun_pump_out"},
        ]
    }
    text, rep, rows = MD6.convert_md6def(
        raw_md6,
        {clip},
        {clip: 16},
        namer,
        actor=False,
        body=False,
        clip_event_supplements=supplements,
    )
    assert rep["supplemented_events"] == 2
    assert [(r["frame_2016"], r["command_2016"]) for r in rows] == [
        (4, "ae_soundBody"),
        (7, "ae_ejectShell"),
        (10, "ae_soundBody2"),
    ]
    assert "play_wpn_sp_shotgun_pump_in" in text
    assert "play_wpn_sp_shotgun_pump_out" in text
    assert ("sound", "play_wpn_sp_shotgun_pump_in") in namer.seen
    assert ("sound", "play_wpn_sp_shotgun_pump_out") in namer.seen

    # Frame index exceeding clip frame count is rejected
    with pytest.raises(ValueError, match="exceeds clip frame count"):
        MD6.convert_md6def(
            raw_md6,
            {clip},
            {clip: 16},
            MD6.DeclNamer({}),
            actor=False,
            body=False,
            clip_event_supplements={
                clip: [{"command": "ae_soundBody", "frame": 17, "row": 1, "sound": "play_wpn_sp_shotgun_pump_in"}]
            },
        )


def test_script_posted_action_sound_keeps_its_bank_and_only_one_playback_owner():
    from mounts.doom_eternal.eternal.rules.animation import md6def as md

    events = md.parse_text('''{
        events {
            anim "clip" {
                event "ae_sound" {
                    frame 0.0010
                    row 0
                    soundevent "cue"
                }
                event "ae_sound" {
                    frame 2
                    row 1
                    soundevent "foley"
                }
            }
        }
    }''').find("events")
    def convert(scripted):
        namer = md.DeclNamer({})
        out, report, _ = md.convert_events(events, {"clip"}, {"clip": 20}, namer,
                                           actor=False, body=False, script_sound_events=frozenset(scripted))
        return out, report, namer.seen

    native, report, native_dependencies = convert([])
    assert report["stats"]["emitted_events"] == 2
    scripted, report, scripted_dependencies = convert(["cue"])
    assert report["stats"]["emitted_events"] == 1
    assert report["stats"]["script_sound_events"] == 1
    assert native_dependencies == scripted_dependencies
    assert set(scripted_dependencies) == {("sound", "cue"), ("sound", "foley")}
    assert "cue" in md.write(native) and "cue" not in md.write(scripted) and "foley" in md.write(scripted)
    with pytest.raises(ValueError, match="missing from converted clips"):
        convert(["misspelled"])


def test_weapon_family_uses_custom_bit_and_never_emits_weapon_inspector_shadow():
    from types import SimpleNamespace
    from mounts.sdk.doom2016.weapon import family as WF
    from mounts.doom_eternal.eternal.emit.stages.weapon import WeaponStage

    class _EmptyStock:
        rows: list = []

    stage = SimpleNamespace(owner="alpha-gun", stock=_EmptyStock())
    fam = WeaponStage._weapon_family(stage, {})
    assert fam != "WEAPON_FAMILY_POWER_WEAPONS"
    assert WF.is_custom_family_value(fam)
    assert int(fam) >= 65536

    # Numeric custom bit survives keys2016 enum pruning
    corpus = _corpus({"weapon": {"edit.snapWeaponFamily": ["WEAPON_FAMILY_PLASMA_RIFLE"]}})
    built = build_player_weapon(decltext.parse("{ edit = { } }"), "weapon/player/alpha",
                                snap_weapon_family=fam, key_corpus=corpus)
    assert decltext.unquote(built.root.scalar("edit", "snapWeaponFamily")) == fam
    assert built.dropped == []


def test_resolve_variants_emits_all_five_stock_mod_and_mastered_variants():
    from mounts.doom_eternal.eternal.rules.weapon import resolve_variants

    decls = {
        ("weapon", "weapon/player/alpha"): """{
            edit = {
                initialAmmoDecl = "ammo/player/alpha";
                perkGroups = { num = 1; item[0] = "perkgroups/weapons/alpha"; }
            }
        }""",
        ("perkgroups", "perkgroups/weapons/alpha"): """{
            edit = {
                perkFamilies = {
                    num = 2;
                    item[0] = {
                        base = "perk/player/weapons/alpha/mod_a";
                        weaponModSelect = "WEAPON_MOD_SELECT_2";
                        upgrades = { num = 1; item[0] = "perk/player/weapons/alpha/mod_a_fast"; }
                        mastery = "perk/player/weapons/alpha/mod_a_mastery";
                    }
                    item[1] = {
                        base = "perk/player/weapons/alpha/mod_b";
                        weaponModSelect = "WEAPON_MOD_SELECT_1";
                        upgrades = { num = 1; item[0] = "perk/player/weapons/alpha/mod_b_speed"; }
                        mastery = "perk/player/weapons/alpha/mod_b_mastery";
                    }
                }
            }
        }""",
        ("perks", "perk/player/weapons/alpha/mod_a"): '{ edit = { upgrades = { num = 1; item[0] = "upgrade/alpha/mod_a"; } } }',
        ("perks", "perk/player/weapons/alpha/mod_a_fast"): '{ edit = { upgrades = { num = 1; item[0] = "upgrade/alpha/mod_a_fast"; } } }',
        ("perks", "perk/player/weapons/alpha/mod_a_mastery"): '{ edit = { upgrades = { num = 1; item[0] = "upgrade/alpha/mod_a_mastery"; } } }',
        ("perks", "perk/player/weapons/alpha/mod_b"): '{ edit = { upgrades = { num = 1; item[0] = "upgrade/alpha/mod_b"; } } }',
        ("perks", "perk/player/weapons/alpha/mod_b_speed"): '{ edit = { upgrades = { num = 1; item[0] = "upgrade/alpha/mod_b_speed"; } } }',
        ("perks", "perk/player/weapons/alpha/mod_b_mastery"): '{ edit = { upgrades = { num = 1; item[0] = "upgrade/alpha/mod_b_mastery"; } } }',
        ("upgrade", "upgrade/alpha/mod_a"): '{ edit = { modifiersWeapon = { num = 1; item[0] = { type = "WMT_WEAPON_DECL_WEAPON"; data = { valueDecl = "weapon/player/alpha_a"; } } } } }',
        ("upgrade", "upgrade/alpha/mod_a_fast"): '{ edit = { modifiersWeapon = { num = 1; item[0] = { type = "WMT_WEAPON_OVERHEAT_DELAY"; data = { valueInt = 2000; } } } } }',
        ("upgrade", "upgrade/alpha/mod_a_mastery"): '{ edit = { modifiersWeapon = { num = 1; item[0] = { type = "WMT_WEAPON_HEAT_INCREMENT"; data = { valueFloat = 0.2; } } } } }',
        ("upgrade", "upgrade/alpha/mod_b"): '{ edit = { modifiersWeapon = { num = 1; item[0] = { type = "WMT_WEAPON_DECL_WEAPON"; data = { valueDecl = "weapon/player/alpha_b"; } } } } }',
        ("upgrade", "upgrade/alpha/mod_b_speed"): '{ edit = { modifiersWeapon = { num = 1; item[0] = { type = "WMT_WEAPON_MOVEMENT_SPEED_SCALE_ZOOMED"; data = { valueFloat = 1.0; } } } } }',
        ("upgrade", "upgrade/alpha/mod_b_mastery"): '{ edit = { modifiersWeapon = { num = 1; item[0] = { type = "WMT_WEAPON_MOD_MASTERY"; } } } }',
    }
    reader = lambda k, n: decls.get((k.lower(), n))
    variants = resolve_variants(
        reader,
        "weapon/player/alpha",
        include_base=True,
        include_upgrades=False,
        include_mastery=False,
        include_mastery_variants=True,
    )
    assert [v.variant_id for v in variants] == [
        "base",
        "mod_a",
        "mod_a_mastered",
        "mod_b",
        "mod_b_mastered",
    ]
    by_id = {v.variant_id: v for v in variants}
    assert by_id["base"].secondary_weapon is None
    assert by_id["mod_a"].numeric_overrides == []
    assert any(o.field_path == "edit.heatInfo.heatIncrement" and o.value == pytest.approx(0.2)
               for o in by_id["mod_a_mastered"].numeric_overrides)
    assert any(o.field_path == "edit.movementSpeedScaleZoomed" and o.value == pytest.approx(1.0)
               for o in by_id["mod_b_mastered"].numeric_overrides)
    # Stock base weapon explicitly disables inherited secondaryFireDecl when passed ""
    base_built = build_player_weapon(decltext.parse("{ edit = { } }"), "weapon/player/alpha",
                                     inherit="weapon/player/mp/loadout/combat_shotgun",
                                     secondary_fire_decl="")
    assert base_built.root.scalar("edit", "secondaryFireDecl") == "NULL"


def test_snapmap_weapon_ammo_fill_clip_sizing_burst_interrupt_spinny_and_hud_icon():
    # 1. no_ammo_cache=True forces sharedAmmoPoolDecl = NULL so LoadAmmoForFireMode fills initial clip
    ammo_src = decltext.parse('{ edit = { sharedAmmoPoolDecl = "ammo/zion/sharedAmmoPool/shells"; maxCount = 20; count = 20; } }')
    built_ammo = build_player_ammo(
        ammo_src,
        "ammo/player/alpha_shells",
        inherit="ammo/zion/base/12gauge",
        shared_ammo_pool="ammo/zion/sharedAmmoPool/shells",
        no_ammo_cache=True,
    )
    assert built_ammo.root.scalar("edit", "sharedAmmoPoolDecl") == "NULL"
    assert built_ammo.root.scalar("edit", "maxCount") == "20"
    assert built_ammo.root.scalar("edit", "count") == "20"

    # 2. Secondary hold weapon: canInterruptBurst forced true across burstInfo[0] & burstInfo[1],
    #    canStartEmpty stripped to false, validAmmoClips sized from ammo_clip_sizes with ammoPerReload & ammoPerShot
    sec_src = decltext.parse("""{
        edit = {
            canStartEmpty = true;
            triggerMode = "WEAPONTRIGGERMODE_SECONDARY_HOLD_PRIMARY_PRESS";
            initialBurstMode = "BURSTMODE_SEMI";
            burstInfo = {
                burstInfo[0] = { canQueueBurst = false; }
                burstInfo[1] = { burstCount = 1; canInterruptBurst = false; burstShootState = "shoot_grenade"; }
            }
            validAmmoClips = {
                num = 1;
                item[0] = { validAmmoDecl = "ammo/player/src"; clipType = "AMMOCLIP_SHOTGUN"; clipSize = 50; ammoPerShot = 2; }
            }
            animatedSpinnyThing = {
                additiveAnim = "additive_barrel_rotation";
                maxDegsPerSecond = 100000;
                perShotDegs = 120;
                perShotDegsPerSecond = 800;
                degsPerSecondDecay = 480;
            }
        }
    }""")
    built_sec = build_player_weapon(
        sec_src,
        "weapon/player/alpha_sec",
        inherit="weapon/zion/base/shotgun",
        valid_ammo_decls=["ammo/player/alpha_shells"],
        ammo_clip_sizes={"ammo/player/alpha_shells": 20},
        hud_icon="mods/abcdefgh/hud/weapon_icon/alpha",
        is_secondary=True,
    )
    sec_edit = built_sec.root.find("edit")
    assert sec_edit.scalar("canStartEmpty") == "false"
    assert sec_edit.scalar("burstInfo", "burstInfo[0]", "canInterruptBurst") == "true"
    assert sec_edit.scalar("burstInfo", "burstInfo[1]", "canInterruptBurst") == "true"
    assert decltext.unquote(sec_edit.scalar("validAmmoClips", "item[0]", "clipType")) == "AMMOCLIP_SHOTGUN"
    assert sec_edit.scalar("validAmmoClips", "item[0]", "clipSize") == "20"
    assert sec_edit.scalar("validAmmoClips", "item[0]", "ammoPerReload") == "20"
    assert sec_edit.scalar("validAmmoClips", "item[0]", "ammoPerShot") == "2"
    assert decltext.unquote(sec_edit.scalar("icon")) == "mods/abcdefgh/hud/weapon_icon/alpha"
    assert decltext.unquote(sec_edit.scalar("iconDetails")) == "mods/abcdefgh/hud/weapon_icon/alpha"
    assert decltext.unquote(sec_edit.scalar("quickIcon")) == "mods/abcdefgh/hud/weapon_icon/alpha"

    # 3. Primary weapon inherits secondary animatedSpinnyThing (both when primary lacks one and when partial)
    pri_no_spin = build_player_weapon(
        decltext.parse("{ edit = { canStartEmpty = true; } }"),
        "weapon/player/alpha",
        inherit="weapon/player/mp/loadout/combat_shotgun",
        secondary_spinny=sec_edit.find("animatedSpinnyThing"),
        hud_icon="mods/abcdefgh/hud/weapon_icon/alpha",
    )
    pri_edit = pri_no_spin.root.find("edit")
    assert pri_edit.scalar("canStartEmpty") == "false"
    assert decltext.unquote(pri_edit.scalar("animatedSpinnyThing", "additiveAnim")) == "additive_barrel_rotation"
    assert pri_edit.scalar("animatedSpinnyThing", "perShotDegs") == "120"
    assert pri_edit.scalar("animatedSpinnyThing", "perShotDegsPerSecond") == "800"
    assert pri_edit.scalar("animatedSpinnyThing", "degsPerSecondDecay") == "480"
    assert decltext.unquote(pri_edit.scalar("icon")) == "mods/abcdefgh/hud/weapon_icon/alpha"
    assert decltext.unquote(pri_edit.scalar("iconDetails")) == "mods/abcdefgh/hud/weapon_icon/alpha"


def test_weapon_fidelity_tags_sticky_fx_damage_intro_zoom_spinny_and_rebased_modes():
    from mounts.sdk.doom2016.weapon import hands as H2016
    from mounts.doom_eternal.eternal.rules.animation import md6def as MD6
    from mounts.doom_eternal.eternal.rules.weapon.decls import (
        build_player_damage,
        build_player_projectile,
        sticky_explosion_fx_decl,
    )
    from mounts.doom_eternal.eternal.rules.weapon.handsweb import build_hands_subweb

    # 1. md6def muzzle reconciliation + empty _info origin tag
    weapon_md6 = (
        '{\n\tinit {\n\t\tmesh "md6/objects/weapons/alpha/alpha.md6mesh"\n\t}\n'
        '\tjointGroups {\n\t}\n\tevents {\n\t}\n\taliases {\n\t}\n'
        '\tprops {\n\t\tprop "_info" {\n'
        '\t\t\ttag "muzzle" {\n\t\t\t\ttrans ( -0.003 0 0 )\n\t\t\t\trot ( 0 0 0 1 )\n\t\t\t\tparent "part01"\n\t\t\t}\n'
        '\t\t\ttag "fx_muzzle" {\n\t\t\t\ttrans ( 0.615 0 0.025 )\n\t\t\t\trot ( 0 0 0 1 )\n\t\t\t\tparent "part01"\n\t\t\t}\n'
        '\t\t}\n\t}\n}\n'
    )
    out_w, _, _ = MD6.convert_md6def(weapon_md6, set(), {}, MD6.DeclNamer({}), actor=False, body=False)
    parsed_w = MD6.parse_text(out_w)
    info_w = parsed_w.find("props").find("prop", "_info")
    muzzle_trans = info_w.find("tag", "muzzle").find("trans").head[1:]
    fx_muzzle_trans = info_w.find("tag", "fx_muzzle").find("trans").head[1:]
    assert muzzle_trans == fx_muzzle_trans
    assert float(" ".join(muzzle_trans).strip("() ").split()[0]) > 20.0

    proj_md6 = (
        '{\n\tinit {\n\t\tmesh "md6/objects/weapons/alpha/ammo.md6mesh"\n\t}\n'
        '\tjointGroups {\n\t}\n\tevents {\n\t}\n\taliases {\n\t}\n'
        '\tprops {\n\t\tprop "_info" {\n\t\t}\n\t}\n}\n'
    )
    out_p, _, _ = MD6.convert_md6def(proj_md6, set(), {}, MD6.DeclNamer({}), actor=False, body=False)
    assert 'tag "origin"' in out_p

    # 2. Sticky projectile clears impactEffectTable when stick_on_impact=True; sticky FX fires on EXPLODE
    proj_built = build_player_projectile(
        decltext.parse('{ edit = { fuseTimeMS = 500; } }'),
        "projectile/player/alpha_sticky",
        inherit="projectile/zion/player/sp/shotgun_pop_rocket",
        stick_on_impact=True,
    )
    assert proj_built.root.scalar("edit", "impactEffectTable") == "NULL"
    fx_text = sticky_explosion_fx_decl(explosion_size=1.45)
    assert '"FX_PROJECTILE_LAUNCH"' in fx_text
    assert '"FX_PROJECTILE_EXPLODE"' in fx_text
    assert "size = 1.45;" in fx_text

    # 3. Orphaned aiDamageMitigation entries pruned when Eternal-only monsterType is dropped
    dmg_corpus = _corpus({"damage": {"edit.damageParms.aiDamageMitigation.item.monsterType": ["MONSTER_TYPE_IMP"]}})
    dmg_built = build_player_damage(
        decltext.parse("""{
            edit = {
                damageParms = {
                    aiDamageMitigation = {
                        num = 1;
                        item[0] = { monsterType = "MONSTER_TYPE_MARAUDER"; damageScale = 0.5; }
                    }
                }
            }
        }"""),
        "damage/player/alpha_splash",
        key_corpus=dmg_corpus,
    )
    assert dmg_built.root.find("edit", "damageParms", "aiDamageMitigation") is None

    # 4. Primary defaults hasIntroBringup/hasIntroAccentBringup=false; secondary-only minDegsPerSecond excluded
    #    from primary mirror; stock 2016 additiveOffsetZoomAnim alias preserved.
    sec_built = build_player_weapon(
        decltext.parse("""{
            edit = {
                hands = { additiveOffsetZoomAnim = "shotguns/shotgun/additive_reposition_poprockets"; }
                animatedSpinnyThing = {
                    additiveAnim = "additive_barrel_rotation";
                    minDegsPerSecond = 360;
                    perShotDegs = 120;
                }
            }
        }"""),
        "weapon/player/alpha_sec",
        inherit="weapon/zion/base/shotgun",
        is_secondary=True,
    )
    assert decltext.unquote(sec_built.root.scalar("edit", "hands", "additiveOffsetZoomAnim")) == (
        "shotguns/shotgun/additive_reposition_poprockets"
    )
    sec_fa = build_player_weapon(
        decltext.parse('{ edit = { hands = { additiveOffsetZoomAnim = "shotguns/shotgun/additive_triple_burst_pose"; } } }'),
        "weapon/player/alpha_fa",
        inherit="weapon/zion/base/shotgun",
        is_secondary=True,
    )
    assert decltext.unquote(sec_fa.root.scalar("edit", "hands", "additiveOffsetZoomAnim")) == (
        "shotguns/shotgun/additive_triple_burst_pose"
    )
    pri_built = build_player_weapon(
        decltext.parse("{ edit = { } }"),
        "weapon/player/alpha_pri",
        inherit="weapon/player/mp/loadout/combat_shotgun",
        secondary_spinny=sec_built.root.find("edit").find("animatedSpinnyThing"),
    )
    pri_edit = pri_built.root.find("edit")
    assert pri_edit.scalar("hasIntroBringup") == "false"
    assert pri_edit.scalar("hasIntroAccentBringup") == "false"
    assert pri_edit.find("animatedSpinnyThing").scalar("minDegsPerSecond") is None
    assert pri_edit.find("animatedSpinnyThing").scalar("perShotDegs") == "120"

    # 5. Hands subweb adds direct edges into generic_unhide_mod_select; borrowed clip rebase modes classify cleanly
    subweb_src = """{
        subWebs {
            subWeb "alpha" {
                node "idle" { }
                node "bringup" { }
                node "bringdown" { }
                node "generic_unhide_mod_select" { }
            }
        }
    }"""
    sw = build_hands_subweb(
        subweb_src,
        "alpha",
        weapon_md6="mods/abcdefgh/objects/weapons/alpha/alpha.md6",
        out_subweb="alpha_subweb",
    )
    for src_state in ("idle", "bringup", "bringdown"):
        assert f'node "{src_state}"' in sw.decl_text
    assert sw.decl_text.count('toState "generic_unhide_mod_select"') >= 3

    assert H2016.borrowed_clip_rebase_mode("md6/player/fp_hands/mp/shotgun/jump.md6anim") == "full"
    assert H2016.borrowed_clip_rebase_mode("md6/player/fp_hands/mp/shotgun/mp_meleeforward_1_out.md6anim") == "ramp_in"
    assert H2016.borrowed_clip_rebase_mode("md6/player/fp_hands/mp/shotgun/mp_meleeforward_1_into.md6anim") == "ramp_out"
    assert H2016.borrowed_clip_rebase_mode("md6/player/fp_hands/mp/shotgun/shoot.md6anim") is None


def test_sound_port_keeps_player_local_near_field_nodes_2d_and_world_nodes_3d():
    import struct
    from types import SimpleNamespace
    from mounts.doom_eternal.eternal.rules.sound import PLAYER_LOCAL_BUSES, Port

    local_bus = next(iter(PLAYER_LOCAL_BUSES))
    node_1p = {
        "id": 1,
        "kind": "actor_mixer",
        "node": {
            "bus": local_bus,
            "parent": 0,
            "props": {0x46: struct.pack("<I", 777), 0x47: struct.pack("<f", 100.0)},
            "positioning": {"bits": 0x03, "bits_3d": 0x09},
            "rtpcs": [{"rtpc_id": 1240670792, "param_id": 23, "points": [(0.0, 0.0), (10.0, 100.0)]}],
        },
    }
    node_world = {
        "id": 2,
        "kind": "actor_mixer",
        "node": {
            "bus": 999999,
            "parent": 0,
            "props": {0x46: struct.pack("<I", 777), 0x47: struct.pack("<f", 100.0)},
            "positioning": {"bits": 0x03, "bits_3d": 0x09},
            "rtpcs": [],
        },
    }
    port = Port.__new__(Port)
    port.c = SimpleNamespace(objects={1: node_1p, 2: node_world}, bus_parents={})
    port.attenuations = {}
    port.residuals = []
    port.new_id = lambda kind, eid: eid

    pos_1p = port.positioning(node_1p, "actor_mixer 1")
    assert pos_1p.bits == 0xC3 and pos_1p.attenuation_id is None

    pos_world = port.positioning(node_world, "actor_mixer 2")
    assert pos_world.bits == 0xD9 and pos_world.attenuation_id == 777

