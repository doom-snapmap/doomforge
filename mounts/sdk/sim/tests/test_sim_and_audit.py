"""Tests for Tier 1 Headless Engine-Parity Simulator (doomforge.sim) and Offline Fidelity Auditor (doomforge.audit)."""

from __future__ import annotations

import json
from pathlib import Path

from mounts.sdk.audit import audit_mod
from mounts.sdk.audit.fx import audit_fx
from mounts.sdk.sim import run_mod_sim, run_sdk_sim


def test_sdk_contract_headless_parity():
    rep = run_sdk_sim()
    assert rep.ok, f"SDK contract sim failed: {rep.payload} {rep.stderr}"
    sdk = rep.payload["sdk"]
    assert sdk["passed"] == sdk["total"] >= 76
    assert {"placed", "conductor", "hide", "sync released", "remove deferred"} <= {
        check["name"] for check in sdk["checks"]
    }
    assert sdk["ambush_phases"] == [
        "hidden->emerging",
        "emerging->active",
        "active->retracting",
        "retracting->hidden",
    ]
    assert rep.elapsed_s < 5.0


def test_author_fx_resolves_local_particles_and_materials(tmp_path: Path):
    for folder in ("effects", "particles", "materials"):
        (tmp_path / folder).mkdir()
    (tmp_path / "effects/fire.decl").write_text('declPrt = "particles/spark"\ndeclPrt = "stock/fire"')
    (tmp_path / "particles/cloud.decl").write_text('material = "materials/glow"')
    report = audit_fx(tmp_path)
    assert report["fx_checked"] == 1
    assert {row["kind"] for row in report["findings"]} == {"fx.missing_particle", "particle.missing_material"}
    (tmp_path / "particles/spark.decl").write_text('material = "stock/spark"')
    (tmp_path / "materials/glow.decl").write_text("{}")
    assert audit_fx(tmp_path)["ok"]


def test_audit_catches_zero_color2_and_missing_vt(tmp_path: Path):
    (tmp_path / "mod.json").write_text(json.dumps({"name": "bad-fx", "snapmap-plus": {"salt": "test1234"}}))
    m = tmp_path / "materials"
    m.mkdir()
    (m / "broken_emissive.decl").write_text(
        '{\nstageprogram\t"basicemissive"\ntransmap\t"_white"\ncolor\t{ 1, 0.5, 0, 1 }\ncolor2\t{ 0, 0, 0, 1 }\n}\n'
    )
    (m / "broken_vt.decl").write_text(
        '{\nambientprogram\tskinvmtr\nusevirtualmapping\t1.000000\nlandpagefile\t"entities/missing"\n}\n'
    )
    rep = audit_mod(tmp_path, run_sim=False)
    assert not rep.ok
    kinds = {f["kind"] for f in rep.sections["materials"]["findings"]}
    assert "material.zero_color2" in kinds
    assert "material.missing_vt" in kinds


def test_audit_and_sim_pass_on_clean_ambush_mod(tmp_path: Path):
    (tmp_path / "mod.json").write_text(json.dumps({"name": "clean-ambush", "snapmap-plus": {"salt": "ambush01"}}))
    (tmp_path / "materials").mkdir()
    (tmp_path / "materials/glow.decl").write_text(
        '{\nstageprogram\t"basicemissive"\ntransmap\t"_white"\ncolor\t{ 0.2, 1.0, 0.4, 1 }\ncolor2\t{ 1, 1, 1, 1 }\n}\n'
    )
    sdir = tmp_path / "scripts"
    sdir.mkdir()
    (sdir / "ambush_test.lua").write_text(
        """
local sdk = require("enemy")
local arch = require("enemy_archetype")
local snapmap = require("enemy_snapmap")
local status = require("enemy_status")
local probe = require("enemy_probe")

local A = {
  now = function() return now() end,
  position = function(e) return e:position() end,
  alive = function(e) return e:alive() end,
  enemy = function(e) return e:enemy() end,
  set_enemy = function(e, t) return e:set_enemy(t) end,
  relations = function(e) return e:relations() end,
  distance = function(e, o) return e:distance(o) end,
  can_see = function(e, o) return e:can_see(o) end,
  engine_pain = function() return false end,
  move_to = function(e, p) return e:move_to(p) end,
  move_to_entity = function(e, t) return e:move_to_entity(t) end,
  stop = function(e) return e:stop() end,
}
snapmap.install(A)
local ctrl = arch.ambush_stationary(A, {
  emerge_radius = 400, retract_radius = 800, retract_delay = 1.0,
  hidden_anim = "hidden", entrance_anim = "emerge", idle_anim = "idle", exit_anim = "retract",
})
local brain = probe.wrap_json({
  spawn = function(e) ctrl:spawn(e) end,
  think = function(e, dt)
    local t = snapmap.think(A, e)
    ctrl:tick(e, t)
    if ctrl:is_active(e) and status.can_attack(A, e) and t and e:distance(t) < 200 then
      e:force_animation("melee_swipe", 0)
    end
  end,
  damage = function(e, hit) ctrl:provoke(e) end,
  pain = function(e, r) status.on_pain(e, r, 0.25) end,
  death = function(e) end,
  remove = function(e) ctrl:remove(e); status.clear(e) end,
  projectile = function() end,
  frame = function() end,
}, { every = 0.5, print = function() end })
sdk.bind("ai/test/ambush_tentacle", brain)
""",
        encoding="utf-8",
    )
    rep = audit_mod(tmp_path)
    assert rep.ok, f"Clean ambush mod audit failed: {rep.sections}"
    mod_res = rep.sections["sim"]["mod"]["results"][0]
    assert mod_res["def"] == "ai/test/ambush_tentacle"
    assert mod_res["anim_changes"] >= 2
    assert mod_res["final_enemy_switched"] is True


def test_consistency_auditor_catches_fade_chainsaw_editor_and_ragdoll_bugs(tmp_path: Path):
    (tmp_path / "mod.json").write_text(json.dumps({"name": "BadCons", "snapmap-plus": {"salt": "badc1234"}}))
    (tmp_path / "decls/animweb/actor").mkdir(parents=True)
    (tmp_path / "decls/animweb/actor/body.decl").write_text('subWebs { subWeb "hands_combat" { } }')
    (tmp_path / "entities/sync").mkdir(parents=True)
    (tmp_path / "entities/sync/split.decl").write_text('{ class = "idGoreEntity"; edit = { } }')
    (tmp_path / "entities/fragments").mkdir(parents=True)
    (tmp_path / "entities/fragments/chunk.decl").write_text('{ class = "idBreakable"; edit = { } }')
    (tmp_path / "entities/syncmelee").mkdir(parents=True)
    (tmp_path / "entities/syncmelee/demo.decl").write_text(
        '{ class = "idSyncEntity"; edit = { participants = { item[0] = { entityDef = "player"; } } '
        'thirdPersonParticipants = { item[0] = { entityDef = "gore/player/mp_chainsaw"; } } } }'
    )
    (tmp_path / "decls/syncinteractions").mkdir(parents=True)
    (tmp_path / "decls/syncinteractions/cut.decl").write_text(
        '{ edit = { playerRequirements = { requiredEquipt = "weapon/player/coop/loadout/chainsaw_mp_base"; } } }'
    )
    (tmp_path / "decls/articulatedfigure").mkdir(parents=True)
    (tmp_path / "decls/articulatedfigure/bad.decl").write_text(
        'articulatedFigure bad { body "hips" { } ballAndSocketJoint "j1" { body1 "hips" body2 "missing_leg" } }'
    )
    (tmp_path / "meshes").mkdir(parents=True)
    (tmp_path / "meshes/body.md6.decl").write_text('meshKits {\n\tGore 1 {\n\t\t"valid_kit" = "valid_kit"\n\t}\n}\n')
    (tmp_path / "decls/gorewounds").mkdir(parents=True)
    (tmp_path / "decls/gorewounds/hole.decl").write_text(
        '{ edit = { meshesToHide = { num = 1; item[0] = "torso_outer"; } } }'
    )

    rep = audit_mod(tmp_path, run_sim=False)
    assert rep.ok is False
    cons = rep.sections["consistency"]
    kinds = {f["kind"] for f in cons["findings"]}
    warn_kinds = {w["kind"] for w in cons["warnings"]}
    assert "editor.missing_editor_idle" in kinds
    assert "gore.missing_fade" in kinds
    assert "breakable.missing_fade" in kinds
    assert "ragdoll.bad_constraint_ref" in kinds
    assert "sync.missing_1p_chainsaw" in warn_kinds
    assert "gore.unpatched_mesh_hole" in warn_kinds
