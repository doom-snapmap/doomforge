import json
import math
from shutil import copyfile

import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.package import load
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_dark_ages.darkages.host_sync_assets import write_host_mode_assets
from mounts.doom_dark_ages.darkages.host_sync_rig import Fit
from mounts.doom_dark_ages.darkages import sync_host
from mounts.sdk.doom2016.anim import anim_tracks, decltree, limbs
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.snapmap.stock import StockText, items
from mounts.sdk.local_paths import resolve_local_path
from mounts.sdk.doom2016.model.md6_codec import parse_mesh

pytestmark = pytest.mark.mounted


@pytest.mark.slow
def test_hell_knight_keeps_reverse_casts_without_a_cut_recipe():
    from mounts.sdk.core.sources import SourceError
    from mounts.doom_dark_ages.darkages import rig
    from mounts.doom_dark_ages.darkages.effects import tags
    from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
    from mounts.doom_dark_ages.darkages.read.mesh import load_rigged_lod0
    from mounts.doom_dark_ages.darkages.source import SOURCE
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    stock = StockText(StockIndex(resolve_local_path("DOOM_INSTALL")))
    with SOURCE.open() as catalog,paths.work_directory() as folder:
        _,model,_,_ = actor_inheritance(catalog,"ai/heavy/hellknight")
        text,base = model_binding(catalog,model)
        sk,_ = load_rigged_lod0(catalog,catalog.find("baseModel",base))
        actor = rig.actor_skeleton(sk,tags(parse(text.decode())))
        (folder/"meshes").mkdir()
        (folder/"meshes/body.bmd6skl").write_bytes(rig._skeleton_bytes(actor))
        (folder/"meshes/body.md6.decl").write_text("{\nevents {\n}\naliases {\n}\n}\n")
        (folder/"decls/animweb").mkdir(parents=True)
        (folder/"decls/animweb/body.decl").write_text("{\nstates {\n}\nsubWebs {\n}\n}\n")
        out = write_host_mode_assets(stock,folder,"12345678",donor_entity="ai/demon/hellknight_coop",
                                     helper_models={},presentation={})
        assert len(out["casts"])==1 and len(out["states"])==2
        assert all(s.startswith("killPlayer/") for s in out["states"])
        assert out["cut_geometry"]=={"attachments":{}}
        assert out["unsupported_states"] and all(r["models"] for r in out["unsupported_states"].values())


def test_equipment_registration_keeps_the_donor_saw_gate_and_source_timing():
    stock = StockText(StockIndex(resolve_local_path("DOOM_INSTALL")))
    host = stock.merged("entitydef/ai/demon/baron_coop")
    actor = parse('{ edit = { aiConstants = { syncMelee = { msAfterAttackBeforeCanSync = 470; } } } }')
    sync_host.register(actor,["entities/private"],["decls/syncinteractions/private"],host=host)
    sync = actor.find("edit","aiConstants","syncMelee")
    assert sync.scalar("alwaysAllowChainsawGloryKillWithCVar")=="true"
    assert sync.scalar("msAfterAttackBeforeCanSync")=="470"
    assert unquote(sync.scalar("syncMeleeEntityDefs","item[0]"))=="entities/private"
    assert unquote(sync.scalar("syncGroups","item[0]","syncInteractions","item[0]"))=="decls/syncinteractions/private"


@pytest.mark.slow
def test_stock_execution_modes_fit_the_current_import_and_keep_native_casts():
    src = paths.mods("cosmic-baron")
    receipt = src.with_suffix(".emit.json")
    if not receipt.exists() or not (src/"meshes/sync").exists():
        pytest.skip("Requires the current cooked execution meshes")
    data = json.loads(receipt.read_text(encoding="utf-8"))
    from mounts.doom_dark_ages.darkages.sync_assets import helper_stem
    interaction = data["actor_settings"]["player_interactions"]
    helpers = interaction["assets"]["helper_models"]
    stock = StockText(StockIndex(resolve_local_path("DOOM_INSTALL")))
    with paths.work_directory() as folder:
        files = [src/"decls/animweb/body.decl", src/"meshes/sync/conductor.md6.decl",
                 *src.glob("meshes/body.*"),*src.rglob("*rt_leg_severed*.bmd6*")]
        for h in helpers:
            files.extend(src.glob("meshes/"+helper_stem(h)+".bmd6*"))
        for f in files:
            dest = folder/f.relative_to(src)
            dest.parent.mkdir(parents=True,exist_ok=True)
            copyfile(f,dest)
        host = stock.merged("entitydef/ai/demon/baron_coop")
        source = sync_host.bind(stock, host, None, folder, interaction["executions"])
        report = write_host_mode_assets(stock,folder,data["salt"],donor_entity="ai/demon/baron_coop",
                                        helper_models=helpers,presentation=data["presentation"],
                                        execution_fit=load("cosmic-baron").target["execution_fit"],
                                        forward_cast=source["casts"][0])
        assert len(report["interactions"])==6 and len(report["states"])==7 and len(report["native_clips"])==13
        assert len(source["casts"] + report["casts"]) == 2
        assert report["selector_refs"] == {ref:ref for ref in report["interactions"]}
        for ref, info in report["native_casts"].items():
            shape = parse((folder/(ref+".decl")).read_text()).get("edit")
            parts = items(shape.get("participants"))
            if info["reverse"]:
                assert [unquote(p.scalar("entityDef")) for p in parts[:2]] == ["player","entities/actor"]
                assert unquote(parts[0].scalar("type"))=="TARGET" and not parts[1].scalar("type")
            else:
                assert unquote(parts[1].scalar("type"))=="TARGET" and unquote(parts[1].scalar("entityDef"))=="entities/actor"
                assert any(unquote(p.scalar("entityDef"))=="gore/player/mp_chainsaw" for p in parts)
                assert items(shape.get("thirdPersonParticipants"))
                for members in (parts, items(shape.get("thirdPersonParticipants"))):
                    victims = [p for p in members if "/sync/baron_cs" in unquote(p.scalar("entityDef"))]
                    assert len(victims) == 2
                    for victim in victims:
                        name = unquote(victim.scalar("entityDef"))
                        assert unquote(victim.scalar("finishAction")) == "FINISHACTION_UNBIND"
                        assert victim.scalar("clearWhenFinished") == ("true" if "csvertical" in name else None)
                    equipment = [p for p in members if "/sync/spear_" in unquote(p.scalar("entityDef"))]
                    assert len(equipment) == 1 and equipment[0].scalar("finishAction") is None
                assert any("spear" in unquote(p.scalar("entityDef")) for p in parts)
                webref = unquote(shape.scalar("animWeb"))
                merged = decltree.parse_text((folder/(webref+".decl")).read_text())
                groups = merged.find("subWebs")
                for state in info["states"] + [r["casts"][0]["state"] for r in interaction["executions"]]:
                    sub, name = state.split("/")
                    node = groups.find("subWeb",sub).find("node",name)
                    models = merged.find("props").find("modelInfos").children
                    tracks = [models[int(tree.value("modelIndex"))] for tree in node.find("blendTrees").all("tree")]
                    assert {m.name for m in tracks if decltree.unq(m.key)=="meshes/sync/conductor.md6"}=={"","thirdPerson"}
                conductor = decltree.parse_text((folder/"meshes/sync/conductor.md6.decl").read_text())
                assert conductor.find("events").all("anim")
                assert "coop_syncentity11" in conductor.find("init").value("inherit")
        cuts = report["cut_geometry"]
        assert abs(cuts["leg_exterior_triangles"]-cuts["coincident_body_triangles"])<=2
        skull = next(v for k,v in cuts["attachments"].items() if k.endswith("death2_head.md6"))
        assert set(skull["triangles_per_joint"])==set(range(1,11))
        assert sum(skull["triangles_per_joint"].values())==skull["triangles"]
        assert 0 < skull["normalized_max_error"] < .30
        for ref in (folder/"meshes/sync/host").glob("*.bmd6model"):
            mesh = parse_mesh(ref.read_bytes())
            assert all(g.material.decode().startswith("mods/"+data["salt"]+"/") for g in mesh.meshes)
            assert stock.index.has_path(mesh.skeleton_name.decode()) and len(mesh.meshes)<=64
        target = (folder/"meshes/body.bmd6skl").read_bytes()
        events = decltree.parse_text((folder/"meshes/body.md6.decl").read_text()).find("events")
        frames, worst = 0, 0.
        for original, cooked in report["native_clips"].items():
            source = stock.index.read(original)
            sk = stock.index.read(parse_container(source)["skel"].decode())
            fit = Fit(target,sk)
            body = (folder/cooked).with_suffix(".bmd6anim").read_bytes()
            poses = anim_tracks.sample(body)
            for (expected,_),(rr,tt) in zip(fit.frames(source),poses,strict=True):
                t,_ = limbs.model_pose([p for _,p in fit.creature],[rr.get(i,q) for i,(q,_) in enumerate(fit.local)],
                                       [tt.get(i,t) for i,(_,t) in enumerate(fit.local)])
                worst = max(worst,*(math.dist(t[j],expected[driver]) for j,driver in fit.anchors.items()))
            frames += len(poses)
            if "death_front_right_attack" not in original:
                kill = events.find("anim",cooked).find("event","ae_kill")
                assert decltree.unq(kill.value("damage")).startswith("damage/zion/melee/sync_kill")
        assert frames==1062 and worst<.045
