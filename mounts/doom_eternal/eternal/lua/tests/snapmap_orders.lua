-- snapmap_orders.lua: SnapMap's orders reach a demon its own brain drives (the Enemy SDK's generic tier,
-- Snapmap+'s enemy_snapmap.lua), checked on a demon's own world: each demon's harness runs it on its world.
--
-- usage (from a harness): require("snapmap_orders")(w, step, check)
--   w      the harness world (w.sim, w.A, w.e)
--   step   function(w, dt): one think of the demon's brain
--   check  function(cond, msg)
-- Returns true, or false and why when this Lua has no enemy_snapmap (SNAPMAP_SDK_LUA unset).

return function(w, step, check)
  local ok, S = pcall(require, "enemy_snapmap")
  if not ok then return false, "no enemy_snapmap (set SNAPMAP_SDK_LUA)" end
  local me = w.e
  -- the entity calls the tier reads, as the product's entities answer them
  me.position = me.position or function(self) return self.pos end
  me.get = me.get or function() return nil end
  local waiting
  me.snapmap_order = function() local o = waiting; waiting = nil; return true, o end
  local moves = {}
  local move_to = w.A.move_to
  w.A.move_to = function(e, pos, f) moves[#moves + 1] = { pos = pos, t = w.sim.t }; return move_to(e, pos, f) end
  S.install(w.A)
  local function think(n)
    for _ = 1, n do
      S.think(w.A, me, {})
      step(w, 1 / 60)
    end
  end
  local function moves_since(t0)
    local out = {}
    for _, m in ipairs(moves) do if m.t >= t0 then out[#out + 1] = m end end
    return out
  end
  local function all_to(list, x, y, msg)
    for _, m in ipairs(list) do check(m.pos and m.pos.x == x and m.pos.y == y, msg) end
  end

  -- a position order: every move the brain asks for while it holds goes to the order's point (the brain's own
  -- moves during two seconds of its fight, and one it asks for elsewhere)
  think(30)
  local goal = { x = me.pos.x + 900, y = me.pos.y - 300, z = me.pos.z }
  waiting = { kind = "position", pos = goal }
  local t0 = w.sim.t
  think(120)
  w.A.move_to(me, { x = me.pos.x - 500, y = me.pos.y, z = me.pos.z })
  local during = moves_since(t0)
  check(#during > 0, "no move was recorded under the order")
  all_to(during, goal.x, goal.y, "a move under the order went elsewhere")
  check(S.of(me).order ~= nil, "the order still holds short of its goal")

  -- the engine moves the demon (Teleport To): the order ends, a defender defends where it stands
  me.pos = { x = me.pos.x + 4000, y = me.pos.y, z = me.pos.z }
  think(1)
  check(S.of(me).order == nil, "a teleport left the order holding")
  check(S.of(me).home.x == me.pos.x, "a teleport left the defend home behind")
  local free = { x = me.pos.x + 50, y = me.pos.y + 50, z = me.pos.z }
  t0 = w.sim.t
  w.A.move_to(me, free)
  all_to(moves_since(t0), free.x, free.y, "after the teleport a move still went to the old order")

  -- an entity order: the brain's moves follow the entity where it goes, including one it asks toward an entity
  local target = w.sim.enemy_ent
  target.pos = { x = me.pos.x + 600, y = me.pos.y, z = me.pos.z }
  waiting = { kind = "entity", target = target }
  think(1)
  target.pos = { x = target.pos.x, y = target.pos.y + 700, z = target.pos.z }
  t0 = w.sim.t
  w.A.move_to_entity(me, target, 64)
  think(60)
  local late = moves_since(t0)
  check(#late > 0, "the follow order recorded no move")
  all_to(late, target.pos.x, target.pos.y, "a move under the follow order missed the entity's new place")

  -- arrival ends a position order
  waiting = { kind = "position", pos = { x = me.pos.x + 10, y = me.pos.y, z = me.pos.z } }
  think(2)
  check(S.of(me).order == nil, "a position order the demon stands on did not end")
  return true
end
