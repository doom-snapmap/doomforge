"""Unit tests for grid-space projectile extensions and conversion edge-case fixes."""

from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import Node, parse
from mounts.sdk.core import paths
from mounts.doom_dark_ages.darkages import gibs, render_preview, rig, sync_host
from mounts.sdk.doom2016.anim import decltree as web

pytestmark = pytest.mark.unit


def _run_lua(tmp_path, body):
    runner = paths.lua_host()
    if not runner.is_file():
        pytest.skip("Doomforge Lua host is unavailable")
    root = Path(__file__).resolve().parents[1]
    script = tmp_path / "grid_test.lua"
    script.write_text(body, encoding="utf-8")
    result = subprocess.run([runner, script, root / "lua", root.parent / "eternal/lua"],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_grid_rotation_x_nested_spawnongrid_delay_and_default_seek(tmp_path):
    _run_lua(tmp_path, r"""
package.path = arg[1] .. "/?.lua;" .. arg[2] .. "/?.lua;" .. package.path
local now = 0
local tasks = {}
function run(fn)
  local co = coroutine.create(fn)
  tasks[#tasks + 1] = co
  assert(coroutine.resume(co))
end
function wait() coroutine.yield() end
function sound() end

local function step(dt)
  now = now + dt
  for i = #tasks, 1, -1 do
    local co = tasks[i]
    if coroutine.status(co) == "dead" then
      table.remove(tasks, i)
    else
      assert(coroutine.resume(co))
      if coroutine.status(co) == "dead" then table.remove(tasks, i) end
    end
  end
end

local grid_mod = require("darkages_grid")
local shots = {}
local function make_shot(decl, pos, vel)
  local s = {
    decl = decl, pos = {x=pos.x, y=pos.y, z=pos.z}, vel = {x=vel.x, y=vel.y, z=vel.z},
    is_alive = true, steered = {}, removed = false,
  }
  function s:position() return self.pos end
  function s:velocity() return self.vel end
  function s:alive() return self.is_alive end
  function s:remove() self.is_alive = false; self.removed = true end
  function s:get() return "FLYING" end
  function s:steer(q, spd)
    self.steered[#self.steered + 1] = {q=q, spd=spd}
    local dx, dy, dz = q.x - self.pos.x, q.y - self.pos.y, q.z - self.pos.z
    local n = math.sqrt(dx*dx + dy*dy + dz*dz)
    if n > 0 then self.vel = {x=dx/n*spd, y=dy/n*spd, z=dz/n*spd} end
  end
  shots[#shots + 1] = s
  return s
end

local owner = {
  alive = function() return true end,
  fire = function(_, decl, origin, target)
    local tpos = target.position and target:position() or target
    local dx, dy, dz = tpos.x - origin.x, tpos.y - origin.y, tpos.z - origin.z
    local n = math.sqrt(dx*dx + dy*dy + dz*dz)
    local vel = n > 0 and {x=dx/n*500, y=dy/n*500, z=dz/n*500} or {x=500, y=0, z=0}
    return make_shot(decl, origin, vel)
  end,
}
local target = {
  alive = function() return true end,
  position = function() return {x=2000, y=500, z=0} end,
}

local data = {
  shots = {
    multi = "mods/test/multi",
    ring = "mods/test/ring",
    child = "mods/test/child",
    wall = "mods/test/wall",
    piece = "mods/test/piece",
    seeker = "mods/test/seeker",
  },
  projectile_data = {
    curves = {
      spin = {lo=0, hi=360, knots={{0, 0}, {1, 1}}, left=0, right=1},
    },
    flights = {
      seeker = {
        speed = 20,
        seek = {useDefaultTurnSpeed = true, maxTotalTurnAngle = 60, curve_only = false},
      },
    },
    grids = {
      multi = {
        hideParentProjectile = true,
        alignToParentLaunchAxis = true,
        gridSpaceDecls = {"m"},
        patterns = {m = {width=3, height=3, gridData={{row=1, column=0}, {row=1, column=2}}}},
        gridSpaceAttributeTable = {
          {flags="GRIDSPACE_FLAGS_SPAWNONGRID", projectileDecl="ring",
           behaviors={{category="GRIDSPACE_FLOAT_CATEGORY_INITIAL_ANGULAR_OFFSET", constantValue=10}}},
        },
      },
      ring = {
        gridSpaceDecls = {"r"},
        patterns = {r = {width=3, height=3, gridData={{row=1, column=2}}}},
        gridSpaceAttributeTable = {
          {flags="GRIDSPACE_FLAGS_SNAPTOGRID", projectileDecl="child",
           behaviors={{category="GRIDSPACE_FLOAT_CATEGORY_GRID_ROTATION_X",
                       type="GRIDSPACE_FLOAT_TYPE_TABLE", table="spin", duration=4000, loopTable=true}}},
        },
      },
      wall = {
        alignToParentLaunchAxis = true,
        gridSpaceDecls = {"w"},
        patterns = {w = {width=3, height=1, gridData={{row=0, column=2}}}},
        gridSpaceAttributeTable = {
          {flags="GRIDSPACE_FLAGS_SNAPTOGRID", projectileDecl="piece", delay={minRange=400, maxRange=400},
           behaviors={{category="GRIDSPACE_FLOAT_CATEGORT_GRID_SCALE_WIDTH", constantValue=2}}},
        },
      },
    },
  },
}

local g = grid_mod.new(data, function() return now end)

-- 1. Nested SPAWNONGRID + hideParentProjectile + GRID_ROTATION_X
local carrier = make_shot("mods/test/multi", {x=0, y=0, z=0}, {x=500, y=0, z=0})
local seen = {}
g.launch(owner, target, "multi", carrier, function(s) seen[#seen + 1] = s.decl end)
assert(carrier.removed == true, "hideParentProjectile should remove spawn-only carrier")
assert(#seen == 4, "expected 2 ring + 2 child shots, got " .. #seen)
-- Verify the two ring parents diverged laterally
local rings = {}
for _, s in ipairs(shots) do if s.decl == "mods/test/ring" then rings[#rings + 1] = s end end
assert(#rings == 2 and rings[1].vel.y * rings[2].vel.y < 0, "SPAWNONGRID children should spread outward")
-- Advance 0.5s (at t=0.5, age+dt=1.0s => 90 deg on 4s 360-deg spin) and verify child orb rotated around X
step(0.5)
local children = {}
for _, s in ipairs(shots) do if s.decl == "mods/test/child" then children[#children + 1] = s end end
assert(#children == 2 and #children[1].steered > 0, "GRID_ROTATION_X child should steer")
assert(math.abs(children[1].steered[1].q.z) > 10, "90-degree X rotation should move horizontal cell into Z")

-- 2. Delayed SNAPTOGRID child
local wall_parent = make_shot("mods/test/wall", {x=0, y=0, z=0}, {x=500, y=0, z=0})
local delayed = 0
g.launch(owner, target, "wall", wall_parent, function() delayed = delayed + 1 end)
assert(delayed == 0, "delayed child must not spawn at t=0")
step(0.2)
assert(delayed == 0, "delayed child must not spawn before delay_ms")
step(0.25)
assert(delayed == 1, "delayed child should spawn after delay_ms")

-- 3. useDefaultTurnSpeed without explicit defaultTurnSpeed
local seeker = make_shot("mods/test/seeker", {x=0, y=0, z=0}, {x=500, y=0, z=0})
g.launch(owner, target, "seeker", seeker)
step(0.1)
assert(#seeker.steered > 0 and seeker.vel.y > 0, "useDefaultTurnSpeed should steer seeker toward off-axis target")
""")


def test_active_bodies_prunes_missing_anchor_and_promotes_child():
    ragdoll = SimpleNamespace(
        resource="test.hkt",
        bodies=[("missing_root", -1, None), ("limb_a", 0, None), ("limb_b", 1, None)],
    )
    bodies, remap = gibs._active_bodies(ragdoll, {"origin": 0, "limb_a": 1, "limb_b": 2})
    assert [(name, parent) for name, parent, _ in bodies] == [("limb_a", -1), ("limb_b", 0)]
    assert remap == {1: 0, 2: 1}


def test_preferred_idle_falls_through_when_viewer_clip_unshipped():
    model = parse('{ edit = { aliasMap = { "model_viewer/idle" = "unshipped.md6anim"; "combat/idle" = "shipped.md6anim"; } } }')
    catalog = SimpleNamespace(
        find=lambda kind, path: object() if path == "shipped.md6anim" else None,
        level_assets=lambda *_: {},
    )
    assert render_preview.preferred_idle(model, catalog=catalog) == ("combat/idle", "shipped.md6anim")


def test_source_stagger_accepts_omnidirectional_entry():
    body_web = web.parse_text("""
    {
      subWebs {
        subWeb "stagger" {
          node "hands_front_into" {
            edges {
              edge {
                toState "loop_stagger"
              }
            }
          }
          node "loop_stagger" {
            edges {
              edge {
                toState "out_stagger"
              }
            }
          }
          node "out_stagger" {
            edges {
              edge {
                toSubWeb "hands_combat"
                toState "idle"
              }
            }
          }
        }
        subWeb "hands_combat" {
          node "idle" {
            edges {
            }
          }
        }
      }
    }
    """)
    available = {f"{sw.name}/{n.name}": n for sw in body_web.find("subWebs").all("subWeb") for n in sw.all("node")}
    groups = Node("subGraphs", children=[])
    damage = parse("{ staggerLength_Vulnerable = 5000; }")
    looped = {}
    added = sync_host._source_stagger(groups, available, damage, looped)
    assert added == {"stagger/hands_front_into"}
    assert looped["stagger/hands_front_into"] == {
        "enter": "stagger/hands_front_into",
        "loop": "stagger/loop_stagger",
        "exit": "stagger/out_stagger",
        "hold_ms": 5000,
    }


def test_skeleton_bytes_populates_torso_weightgroup_when_empty():
    import numpy as np

    sk = SimpleNamespace(
        joint_names=["origin", "spine", "head"],
        parents=[-1, 0, 1],
        rotations=np.array([[0, 0, 0, 1]] * 3, dtype=np.float32),
        scales=np.array([[1, 1, 1]] * 3, dtype=np.float32),
        translations=np.array([[0, 0, 0], [0, 0, 1], [0, 0, 1]], dtype=np.float32),
        inverse_bind=np.array([[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]] * 3, dtype=np.float32),
        group_names=["all", "torso"],
        group_weights=[bytes([255, 255, 255]), bytes([0, 0, 0])],
        channel_names=[],
        channel_defaults=[],
        channel_values=[],
    )
    raw = rig._skeleton_bytes(sk)
    parsed = rig.skeleton_edit._parse(raw)
    rows = [bytes(v[:3]) for v in parsed["weights"].values()]
    assert bytes([0, 255, 255]) in rows


def test_action_target_obsolete_omitted_transcode_does_not_fire(tmp_path):
    _run_lua(tmp_path, r"""
package.path = arg[2] .. "/?.lua;" .. package.path
-- Isolate link matching with one target that the SDK still admits to combat.
local target = { id = 1 }
local combat = {}
package.loaded.enemy_target = {
  COMBAT = combat,
  holds = function(A, e, t, policy) return policy == combat and t == target and A.alive(t) end,
}
local fsm = require("fsm")
local ec = require("eternal_classes")
local cls = ec.build({})
local ctx = {
  A = { alive = function(t) return t == target end },
  m = { mem = { __action_target = target, __potential_targets = { target } } },
  link = {},
}
assert(fsm.match_code(ctx.link, cls.conditions.Shared_ActionTargetObsolete(ctx)) == false)
ctx.link = { transCode = "TRANSCODE_NO" }
assert(fsm.match_code(ctx.link, cls.conditions.Shared_ActionTargetObsolete(ctx)) == true)
ctx.m.mem.__potential_targets = { { id = 2 } }
ctx.link = {}
assert(fsm.match_code(ctx.link, cls.conditions.Shared_ActionTargetObsolete(ctx)) == true)
""")


def test_adapter_animation_fits_normalizes_darkages_test_flags(tmp_path):
    _run_lua(tmp_path, r"""
package.path = arg[2] .. "/?.lua;" .. package.path
package.loaded.enemy_weapon = {}
package.loaded.enemy_snapmap = {}
package.loaded.enemy_target = {}
local adapter = require("adapter_product")
local A = adapter.new({ web_prefix = "animweb/characters/test/" })
local seen = {}
local fake = {
  animation_fits = function(self, node, opts)
    seen[#seen + 1] = { node = node, tests = opts.tests }
    return true, 0
  end,
}
assert(A.animation_fits(fake, "animweb/characters/test/hands/act", "TF_TRANSLATION_TO_ENEMY TF_TRANSLATION_TO_ENEMY_FORCE TF_UNKNOWN"))
assert(seen[1].node == "hands/act")
assert(seen[1].tests == "TF_TRANSLATION_TO_ENEMY_FORCE")
""")
