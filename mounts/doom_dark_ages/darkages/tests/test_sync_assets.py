import math

import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import Node, parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import rig, sync_assets, sync_player
from mounts.doom_dark_ages.darkages.sync_host import _helper_actions
from mounts.doom_dark_ages.darkages.effects import tags
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.interactions import player_interactions
from mounts.doom_dark_ages.darkages.read.mesh import load_rigged_lod0
from mounts.doom_dark_ages.darkages.read.animation import read_animation
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
from mounts.sdk.doom2016.anim import anim_tracks,limbs
from mounts.sdk.doom2016.model import skeleton_edit
from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.snapmap.stock import StockText
from mounts.sdk.local_paths import resolve_local_path

pytestmark = pytest.mark.mounted


def _command_types(decl):
    return {(ev.name, tuple(arg.key for arg in ev.children if arg.key not in ("frame","row","locked")))
            for anim in decl.find("events").all("anim") for ev in anim.all("event")}


def test_cast_helper_keeps_original_actions_or_reports_an_unknown_finish():
    helper = parse('{ finishAction = "FINISHACTION_DELETE"; clearWhenFinished = true; }')
    track = {"entity": "original/part", "participant": {"finishAction": "FINISHACTION_UNBIND",
             "showAction": "SHOW_WITH_ANIM", "clearWhenFinished": "false"}}
    _helper_actions(helper, track)
    assert unquote(helper.scalar("finishAction")) == "FINISHACTION_UNBIND"
    assert unquote(helper.scalar("showAction")) == "SHOW_WITH_ANIM"
    assert helper.scalar("clearWhenFinished") == "false"
    track["participant"] = {}
    _helper_actions(helper, track)
    assert not helper.children
    track["participant"]["finishAction"] = "FUTURE_ACTION"
    with pytest.raises(SourceError, match="FUTURE_ACTION.*original/part"):
        _helper_actions(helper, track)


def test_helper_event_can_emit_multiple_native_commands_on_its_frame():
    source = [{"event":"source", "args":[], "event_id":"key", "enabled":True, "row":1, "frame":5.8}]
    commands = {"key":[("ae_sound",[("sound",'"sounds/hit"')]),("ae_showRenderModel",[])]}
    rows = sync_assets._event_rows(source,"clip",10,{},{},commands).all("event")
    assert [(r.name,r.value("frame"),r.value("row")) for r in rows] == [
        ("ae_sound","6","1"),("ae_showRenderModel","6","2")]
    assert source[0]["target_events"] == ["ae_sound","ae_showRenderModel"]


def test_source_casts_drive_host_player_and_observer_rigs():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog, paths.work_directory() as folder:
        actor = actor_edit(catalog,actor_inheritance(catalog,"ai/superheavy/baron")[0])
        model, mesh = model_binding(catalog,unquote(actor.scalar("renderModelInfo","model")))
        skeleton, _ = load_rigged_lod0(catalog,catalog.find("baseModel",mesh))
        (folder/"meshes").mkdir()
        actual = rig.actor_skeleton(skeleton,tags(parse(model.decode())))
        (folder/"meshes/body.bmd6skl").write_bytes(rig._skeleton_bytes(actual))
        executions = player_interactions(catalog,actor,Node("",children=[]))["executions"]
        sound_rows = sync_assets.sound_events(catalog,executions)
        assert len(sound_rows)==49 and len({r["source"] for r in sound_rows})==18
        helpers = {t["model"]:{} for ex in executions for cast in ex["casts"] for t in cast["tracks"] if t["role"]=="HELPER"}
        spear = next(name for name in helpers if "spear" in name)
        helpers[spear]["entity_values"] = {"fxDecl": "effects/cast"}
        split = next(name for name in helpers if "csvertical" in name)
        helpers[split].update(entity_class="idGoreEntity", entity_values={"fxDecl": "effects/cast"})
        sounds = {r["source"]: "sounds/"+r["source"] for r in sound_rows}
        receipt = sync_assets.write_sync_assets(catalog,folder,executions=executions,salt="12345678",
                                                helper_models=helpers,sound_refs=sounds)
        assert receipt["cast_count"] == 6 and len(helpers) == 6
        carrier = parse_text((folder/(receipt["animation_events"]+".decl")).read_text())
        assert carrier.find("init").value("inherit")=='"player/mp/tp_body_mp.md6"'
        stock = StockText(StockIndex(resolve_local_path("DOOM_INSTALL")))
        templar = "zion/cineractive/maps/titan/titan_knights_at_smm_entrance/titan_knights_at_smm_entrance/templar2_idanim"
        assert stock.tree("entitydef/" + templar).scalar("edit", "flags", "forceFXThink") == "true"
        for model in helpers:
            decl = parse((folder / ("entities/" + sync_assets.helper_stem(model) + ".decl")).read_text())
            assert decl.scalar("edit", "flags", "forceFXThink") == ("true" if model == spear else None)
        schemas = set()
        for model in ("player/tp_body", "player/mp/tp_body_mp", "zion/objects/syncentities/syncentity11",
                      "zion/objects/syncentities/coop_syncentity11", "zion/characters/monsters/baron/base/baron"):
            schemas |= _command_types(parse_text(stock.text("md6def/" + model + ".md6")))
        for path in (folder/"meshes/sync").glob("*.md6.decl"):
            assert _command_types(parse_text(path.read_text())) <= schemas
        assert len(receipt["rumble_refs"])==14
        for ref in receipt["rumble_refs"].values():
            decl = parse((folder/(ref+".decl")).read_text()).get("edit")
            assert all((folder/(unquote(m.value)+".decl")).is_file() for m in decl.children if m.key in ("rumbleHigh","rumbleLow"))
        casts = [c for e in executions for c in e["casts"]]
        helper_clips = {t["clip"]:t for c in casts for t in c["tracks"] if t["role"]=="HELPER"}
        mounted = catalog.level_assets("anim",{n for n in helper_clips if not catalog.find("anim",n)})
        for source, track in helper_clips.items():
            motion = read_animation(catalog,catalog.find("anim",source) or mounted[source.casefold()])
            data = (folder/track["target_clip"]).with_suffix(".bmd6anim").read_bytes()
            target_maps = AnimBlob(parse_container(data)["blob"],">").maps
            for idx,lane in ((1,"constS"),(5,"animS")):
                assert target_maps[lane] == list(motion.joint_maps[idx])
        assert [c["host_kill_frame"] for c in casts] == [79,82,152,102,52,94]
        assert sum(t.get("stand_in_hold",False) for c in casts for t in c["tracks"])==3
        for c in casts:
            player = next(t for t in c["tracks"] if t["role"]=="INSTIGATOR")
            local = parse_container((folder/player["target_clip"]).with_suffix(".bmd6anim").read_bytes())
            remote = parse_container((folder/player["observer"]["target_clip"]).with_suffix(".bmd6anim").read_bytes())
            assert local["skel"].decode() == sync_player.PLAYER_SKELETON
            assert remote["skel"].decode() == sync_assets.OBSERVER_RIG
            table = skeleton_edit.joint_table(stock.index.read(sync_player.PLAYER_SKELETON))
            armor = {i for i,(name,_) in enumerate(table) if name in ("leftarm_body","rightarm_body","leftshoulder_body","rightshoulder_body")}
            assert len(armor)==4 and all(armor.isdisjoint(ids) for ids in AnimBlob(local["blob"],">").maps.values())
            assert player["retarget"]["observer_body_anchor"] is None
            assert player["observer"]["retarget"]["observer_body_anchor"]=="torso_chest_md"
            obs = stock.index.read(sync_assets.OBSERVER_RIG)
            table,bind = skeleton_edit.joint_table(obs),skeleton_edit.bind_pose(obs)
            names = [n for n,_ in table]
            for rr,tt in anim_tracks.sample((folder/player["observer"]["target_clip"]).with_suffix(".bmd6anim").read_bytes()):
                wt,_ = limbs.model_pose([p for _,p in table],[rr.get(j,q) for j,(q,_) in enumerate(bind)],
                                        [tt.get(j,t) for j,(_,t) in enumerate(bind)])
                assert math.dist(wt[names.index("spine2")],wt[names.index("leftshoulder")]) < 25
            for r, bound in ((player,.03),(player["observer"],.16)):
                for joint in r["retarget"]["joint_errors"].values():
                    assert joint["position_units"] < bound and joint["orientation_degrees"] < .03
            rows = [r for r in player["source_events"] if r.get("target_event")]
            assert {r["target_event"] for r in rows} >= {"ae_attachCamera","ae_releasePlayerFromSync","ae_detachCamera","ae_setViewAnglesFromCamera"}
            release = next(r for r in rows if r["target_event"]=="ae_releasePlayerFromSync")
            assert release["target_frame"] < c["host_kill_frame"]
            assert player["target_clip"] != player["observer"]["target_clip"]
            assert not carrier.find("events").find("anim",player["observer"]["target_clip"])
            conductor = next(t for t in c["tracks"] if t["role"]=="CONDUCTOR")
            assert sum(r.get("target_event")=="ae_finalAttackerPosition" for r in conductor["source_events"])==1
            assert sum(r.get("target_event")=="ae_syncEnd" for r in conductor["source_events"])==1
