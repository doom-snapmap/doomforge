import json

import pytest

from mounts.__main__ import main
from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import Node, parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.doom_dark_ages.darkages.reactions import _tracking_weights


def test_behavior_preserves_mounted_monster_class_or_reports_unsupported(tmp_path, monkeypatch):
    from mounts.doom_dark_ages.darkages import chassis
    from mounts.doom_dark_ages.darkages.extract import actor_inheritance
    from mounts.doom_dark_ages.darkages.read.presentation import actor_edit
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog:
        for name, kind in (("ai/superheavy/baron", "AI_MONSTER_BARON"),
                           ("ai/heavy/hellknight", "AI_MONSTER_HELLKNIGHT")):
            chain, *_ = actor_inheritance(catalog, name)
            actor = chassis.read_actor(catalog, chain)
            entity = parse("{edit={}}")
            source_entity = actor_edit(catalog, chain)
            info = chassis.write_behavior(tmp_path, catalog, actor, entity, source_editable=source_entity)
            written = tmp_path / "decls/aibehavior/behavior.decl"
            assert parse(written.read_text()).scalar("edit", "aiFSMManagerDeclLayersConfig") == '"common"'
            markers = [r for r in entity.find("edit", "aiEditable", "tempMemoryData").children
                       if r.is_block and r.scalar("key") == '"smp_scripted_combat"']
            assert len(markers) == 1 and markers[0].scalar("value") == "1"
            assert info["source_monster_type"] == unquote(parse(written.read_text()).scalar("edit", "monsterType")) == kind
        source = chassis.source_edit(catalog, "aiBehavior", actor.behavior)
        source.set("monsterType", '"AI_MONSTER_NEW_SOURCE_SPECIES"')
        monkeypatch.setattr(chassis, "source_edit", lambda *args: source)
        info = chassis.write_behavior(tmp_path, catalog, actor, parse("{edit={}}"), source_editable=source_entity)
        assert not info["matched_source_type"] and info["target_monster_type"] == "AI_MONSTER_GENERIC"
        assert parse(written.read_text()).scalar("edit", "monsterType") is None


def test_tracking_chain_shares_only_the_unassigned_weight():
    weights = Node('weights', children=[])
    weights.set('item[0]', '0.25')
    weights.set('item[2]', '0.5')
    assert _tracking_weights(weights, 4) == [0.25, 0.125, 0.5, 0.125]
    assert _tracking_weights(None, 2) == [0.5, 0.5]
    weights.set('item[0]', '1.5')
    assert _tracking_weights(weights, 3) == [0.75, 0, 0.25]


@pytest.mark.slow
@pytest.mark.mounted
def test_full_emit_binds_native_actor_editor_and_combat_assets(tmp_path, monkeypatch):
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    from mounts.doom_dark_ages.darkages.audio import DECODER_MISSING, decoder_available

    if not decoder_available():
        pytest.skip(DECODER_MISSING)
    native_tools = paths.tools()
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    monkeypatch.setattr(paths, "tools", lambda: native_tools)
    out = paths.mods("cosmic-baron")
    assert main(["emit", "cosmic-baron"]) == 0
    receipt = json.loads(out.with_suffix(".emit.json").read_bytes())
    wounds = json.loads(out.with_suffix(".gore-expected.json").read_bytes())
    assert wounds["salt"] == receipt["salt"]
    assert any(w["spheres"] for w in wounds["wounds"])
    actor = parse((out / "entities/actor.decl").read_text(encoding="utf-8")).get("edit")
    tile = parse((out / "editor/templates/encounter.decl").read_text(encoding="utf-8")).get("edit")
    for keys in (("goreComponent", "goreGraph"), ("aiEditable", "death", "declTwitchPain"),
                 ("actorEditable", "entityDamageComponent", "entityDamage"), ("afProperties", "articulatedFigure"),
                 ("targetingDecl",)):
        assert (out / (unquote(actor.scalar(*keys)) + ".decl")).is_file()
    for token, cue in receipt["audio"]["editor"].items():
        assert unquote(tile.scalar("eventInfo", token, "sound")) == cue
        assert (out / (cue + ".decl")).is_file()
    assert set(receipt["audio"]["editor"]) == {"selectedEvent", "placedEvent"}
    projectile = "projectile/ai/baron/projectile"
    bindings = receipt["projectiles"]["sounds"][projectile]
    shot = parse((out / "decls/projectile" / (projectile + ".decl")).read_text(encoding="utf-8"))
    for field, name in (("flySound", "play_ai_cosmic_baron_throw_fly_loop"),
                        ("explodeSound", "play_ai_cosmic_baron_throw_impact")):
        cue = unquote(shot.scalar("edit", "notHitscanInfo", field))
        assert cue == bindings["notHitscanInfo/" + field]["target"] == "sounds/" + name
        assert (out / (cue + ".decl")).is_file()
    assert "unavailable" in bindings["notHitscanInfo/whizBySound"]
    firing = receipt["projectiles"]["sounds"]["projectile/ai/cacodemon/bile_spread_shot"]["fireSound"]
    assert firing["target"] == "sounds/play_ai_vagary_mortar_fire"
    combat_data = (out / "scripts/lib/combat_data.lua").read_text(encoding="utf-8")
    assert 'play_ai_vagary_mortar_fire' in combat_data
    assert receipt["presentation"]["gore_draws"] > 0
    assert receipt["animation"]["clips"] and not receipt["animation"]["web_conversion"]["missing_nodes"]
    assert receipt["combat"]["attacks"]["enabled"] > 1
    assert len(receipt["actor_settings"]["positioning"]) == int(actor.scalar("aiConstants", "positioningParms", "num"))
    interactions = receipt["actor_settings"]["player_interactions"]
    assert {row["equipment"] for row in interactions["executions"]} == {"weapon/slayer/chain_spear", "weapon/slayer/shield"}
    assert len(interactions["executions"]) == 6 and len(interactions["source_loot"]) == 55
    from mounts.sdk.doom2016.anim.decltree import parse_text
    body_web = parse_text((out / "decls/animweb/body.decl").read_text())
    part = body_web.find("subWebs").find("subWeb", "sync_execute")
    assert {n.name for n in part.all("node")} == {r["animation_states"][0]["stateName"] for r in interactions["executions"]}
    for execution in interactions["executions"]:
        assert execution["eligibility"]["playerRequirements"]["requiredEquipt"] == execution["equipment"]
        scope, = execution["casts"]
        assert scope["third_person_participants"] == 0
        assert all(t.get("stand_in_hold") or t["mounted"] for t in scope["tracks"])
        assert all(t["target_clip"] and t["target_model"] for t in scope["tracks"])
        assert next(t for t in scope["tracks"] if t["role"] == "INSTIGATOR")["observer"]["target_clip"]
        assert {"INSTIGATOR", "CONDUCTOR"} <= {t["role"] for t in scope["tracks"]}
        assert bool(scope["actor_node"]) == any(t["role"] == "TARGET" for t in scope["tracks"])
        if node := scope["actor_node"]:
            node = part.find("node", node.split("/", 1)[1])
            assert node and not node.find("edges").children
            alias = node.find("blendTrees").find("tree").find("anims").find("alias")
            assert (out / unquote(alias.value("name"))).with_suffix(".bmd6anim").is_file()
    assert interactions["native"]["states"] == 6 and interactions["stagger"]["source_poses"]
    assert actor.find("aiConstants", "syncMelee", "syncGroups")
    assert interactions["snapmap_loot"] == [unquote(c.value) for c in actor.find("lootDropComponent", "droppableItems").children[1:]]
    turn_config = parse((out / "decls/aibehavior/behavior.decl").read_text()).find("edit", "movementBehaviors")
    assert float(turn_config.scalar("walkStateTurnRateConfigs", "item[1]", "config", "baseNormalizationSpeed")) == pytest.approx(750, abs=.1)
