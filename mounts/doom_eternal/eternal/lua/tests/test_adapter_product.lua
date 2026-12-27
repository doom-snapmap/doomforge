-- test_adapter_product.lua: adapter_product.lua's own rules against a fake product entity (no
-- engine): the md6 tag forms, the weapon re-pull fallback and the damage-zone mapping the third
-- live session (TL3) needed.
--
-- usage: lua54 tests/test_adapter_product.lua <generated pack dir>
-- run from doomforge/scripting/lua (package.path is set from this file's location).

local here = (arg[0]:match([[^(.*)[/\]tests[/\][^/\]*$]]) or ".")
package.path = here .. "/?.lua;" .. here .. "/tests/?.lua;" .. here .. "/../../demons/tyrant/lua/?.lua;" .. package.path
package.path = (os.getenv("SNAPMAP_SDK_LUA") or ".") .. "/?.lua;" .. package.path   -- Snapmap+'s script SDK
local PACK = assert(arg[1], "usage: test_adapter_product.lua <pack dir>")
local function load(name) return dofile(PACK .. "/" .. name .. ".lua") end

local adapter = require("adapter_product")
local UPM = require("units").UNITS_PER_METRE   -- DOOM 2016 units per Eternal metre
local brain = require("tyrant_brain")
-- the Tyrant's facts the adapter reads (the spec's adapter table), under each case's own options
local adapter_new = adapter.new
adapter = setmetatable({ new = function(cfg)
  local c = {}
  for k, v in pairs(brain.SPEC.adapter or {}) do c[k] = v end
  for k, v in pairs(cfg or {}) do c[k] = v end
  return adapter_new(c)
end }, { __index = adapter })
local tags = load("tyrant_tags")

local clock = 0
physics = physics or {}
physics.trace = function() return nil end
now = function() return clock end           -- the product's global clock

local failed, total = 0, 0
local function case(name, fn)
  total = total + 1
  local ok, err = pcall(fn)
  if not ok then failed = failed + 1 end
  print((ok and "PASS " or "FAIL ") .. name .. (ok and "" or ("\n  " .. tostring(err))))
end
local function near(a, b, eps) return math.abs(a - b) <= (eps or 1e-3) end

-- a fake Tyrant: joints at fixed places; the arm's frame is turned so forward = +y, left = -x, up = +z
local JOINTS = { arm_lower_rt = { x = 100, y = 0, z = 200 }, gunmain_part02_lf = { x = 0, y = 50, z = 150 } }
local F, L, U = { x = 0, y = 1, z = 0 }, { x = -1, y = 0, z = 0 }, { x = 0, y = 0, z = 1 }
local function entity(o)
  o = o or {}
  local e = { pulls = {}, state = {} }
  function e:data() return self.state end
  function e:tag(name)
    if o.tags and o.tags[name] then return o.tags[name][1], o.tags[name][2] end
    local p = JOINTS[name]
    if not p then return nil end
    if o.three_axes then return p, F, L, U end
    return p, F
  end
  function e:weapon_ready() return o.ready end
  function e:trigger_pulled() return e.pulled == true end
  function e:trigger(on, hand) e.pulls[#e.pulls + 1] = { on = on, hand = hand } end
  return e
end

case("tags: every row names its parent joint and an offset in units (seeker_source 109.52 units down arm_lower_rt)", function()
  local s = tags.seeker_source
  assert(type(s) == "table" and s.parent == "arm_lower_rt", "seeker_source row")
  assert(near(s.trans[3], -2.0864 * UPM, 1e-3), "seeker_source offset " .. tostring(s.trans[3]))
  assert(tags.rocket.parent == "gunmain_part02_lf", "rocket row")
end)

case("a spawned projectile's entity definition selects its targeting rule", function()
  package.path = package.path .. ";" .. PACK .. "/?.lua"
  render = { end_effects_at_once = function() return true end }
  local runtime = brain.new()
  local owner, shot, machine = {}, {}, {}
  function shot:definition() return "projectile_ent/ai/tyrant/rocket_combo" end
  runtime.brains[owner] = { m = machine }
  local applied
  runtime.classes.rocket = function(m, who, projectile, definition)
    assert(m == machine and who == owner and projectile == shot)
    applied = definition
  end
  runtime.projectile(owner, shot, "projectile/completely_different_name", {}, {})
  assert(applied == shot:definition(), tostring(applied))
end)

case("tags: a product that resolves only joints and returns one axis gives the parent joint (TL3 form)", function()
  local A = adapter.new({ joints = tags })
  local p = A.tag(entity(), "seeker_source")
  assert(p.x == 100 and p.y == 0 and p.z == 200, "parent joint position")
end)

case("tags: a product that returns the joint's three axes gets the tag's own offset applied", function()
  local A = adapter.new({ joints = tags })
  local p, f = A.tag(entity({ three_axes = true }), "seeker_source")
  assert(near(p.x, 100) and near(p.y, 0) and near(p.z, 200 - 2.0864 * UPM), ("offset applied: %g %g %g"):format(p.x, p.y, p.z))
  assert(near(f.y, 1), "identity tag rotation keeps the joint's forward")
  local m = A.tag(entity({ three_axes = true }), "muzzlereference")      -- trans (-0.0015, 0.087, 0) m
  assert(near(m.x, 0 - 0.087 * UPM, 1e-3) and near(m.y, 50 - 0.0015 * UPM, 1e-3), ("muzzle %g %g"):format(m.x, m.y))
end)

case("tags: a product that resolves the md6 tag itself is used as it answers", function()
  local A = adapter.new({ joints = tags })
  local own = { x = 1, y = 2, z = 3 }
  local p = A.tag(entity({ tags = { seeker_source = { own, F } } }), "seeker_source")
  assert(p == own, "the product's own tag position")
end)

-- stand-ins for engine entities (handles that are not tables, as the product's are); the host has no io
local THING_A, THING_B = coroutine.create(print), coroutine.create(print)
-- an entity whose AI calls are recorded: the adapter must only order the engine's fire control, focus and hold
local function demon(o)
  o = o or {}
  local e = { state = {}, calls = {}, ready = true }
  function e:data() return self.state end
  local function rec(name, ...) e.calls[#e.calls + 1] = { name = name, ... } end
  function e:enemy() return o.enemy end
  function e:fire_mode(m) rec("fire_mode", m); return true end
  function e:pull_trigger(check) rec("pull_trigger", check); e.pulled = true; return true end
  function e:release_trigger() rec("release_trigger"); e.pulled = false end
  function e:trigger_pulled() return e.pulled == true end
  function e:weapon_ready() return e.ready end
  function e:pain() return nil end
  function e:current_animation() return nil end
  function e:focus(t) rec("focus", t) end
  function e:hold(turn) rec("hold", turn); return o.can_turn ~= false end
  function e:equip(x) rec("equip", x); return true, "right" end
  function e:set_enemy(t, options) assert(t or (options and options.clear)); rec("set_enemy", t); o.enemy = t end
  function e:fire() error("the adapter must not launch a weapon shot itself") end
  return e
end
local function count(e, name) local n = 0; for _, c in ipairs(e.calls) do if c.name == name then n = n + 1 end end; return n end

case("fire: the adapter keeps no fire state: pull and release are the engine's calls, trigger and wait are read from it", function()
  local A = adapter.new({})
  local e = demon({ enemy = THING_A })
  clock = 10
  A.equip(e, 0)
  assert(e.calls[1].name == "equip" and e.calls[1][1] == "weapon/ai/tyrant/rocket_base", "equip by decl name")
  assert(A.trigger_pulled(e) == false and A.weapon_ready(e) == true, "read from the engine")
  A.trigger(e, true)
  assert(count(e, "pull_trigger") == 1 and e.calls[#e.calls][1] == false, "an explicit pull, not gate-checked")
  assert(A.trigger_pulled(e) == true, "the engine's trigger word")
  e.ready = false
  assert(A.weapon_ready(e) == false, "the engine's wait")
  A.trigger(e, false)
  assert(count(e, "release_trigger") == 1 and A.trigger_pulled(e) == false, "release")
  clock = 12
  A.fire_tick(e)                                      -- would error on e:fire; only the focus is the adapter's
  assert(count(e, "pull_trigger") == 1, "the think pulls nothing")
end)

case("fire: an ordered pull counts as pulled until the engine has taken it; a holding state releases only a held trigger; the held item is not equipped again", function()
  local e = fire_entity and fire_entity() or nil
  if e == nil then
    -- an engine whose trigger word follows the pull one think late
    e = { calls = {}, pulled = false, pending = false, t = 0 }
    function e:pull_trigger() self.calls[#self.calls + 1] = "pull"; self.pending = true; return false end
    function e:release_trigger() self.calls[#self.calls + 1] = "release"; self.pulled, self.pending = false, false end
    function e:trigger_pulled() return self.pulled end
    function e:weapon_ready() return true end
    function e:fire_mode(m) self.calls[#self.calls + 1] = "mode " .. tostring(m) end
    function e:equip(item) self.calls[#self.calls + 1] = "equip " .. tostring(item); self.held_item = item; return true, "left" end
    function e:held() return self.held_item end
  end
  local clock = 10
  local old_now = _G.now
  _G.now = function() return clock end
  local A = adapter.new({})
  local function n(what) local c = 0; for _, x in ipairs(e.calls) do if x == what then c = c + 1 end end; return c end
  A.trigger(e, true)
  assert(A.trigger_pulled(e) == true, "pulled in the think of the order, before the engine shows it")
  A.fire_mode(e, "AIFIREMODE_WEAPON")
  assert(n("release") == 0, "nothing released")
  e.pulled, e.pending = true, false                     -- the engine's fire control thought: the burst runs
  clock = clock + 0.02
  assert(A.trigger_pulled(e) == true, "the engine's trigger word")
  e.pulled = false                                      -- the burst ended: the engine released
  clock = clock + 0.5
  assert(A.trigger_pulled(e) == false, "released by the engine: no longer pulled")
  A.fire_mode(e, "AIFIREMODE_HOLDFIRE")
  assert(n("release") == 0, "a holding state does not release a trigger that is not held")
  -- an engine that never takes the pull: the order stops counting after the grace
  A.trigger(e, true)
  clock = clock + 0.2
  assert(A.trigger_pulled(e) == true, "inside the grace")
  clock = clock + 0.1
  assert(A.trigger_pulled(e) == false, "after the grace the pull no longer counts")
  -- a holding state releases a held trigger
  A.trigger(e, true)
  e.pulled = true
  A.fire_mode(e, "AIFIREMODE_HOLDFIRE")
  assert(n("release") == 1, "a held trigger is released by a holding state")
  -- the default weapon named again is not equipped again
  local before = #e.calls
  A.equip(e, 0); A.equip(e, 0); A.equip(e, 0)
  local equips = 0
  for i = before + 1, #e.calls do if e.calls[i]:find("^equip") then equips = equips + 1 end end
  assert(equips == 1, "one equip for three orders of the same item, got " .. equips)
  A.equip(e, 3)
  A.equip(e, 0)
  equips = 0
  for i = before + 1, #e.calls do if e.calls[i]:find("^equip") then equips = equips + 1 end end
  assert(equips == 3, "another item and back are two more equips")
  -- a clip equips by its own event: the engine's held item decides, not the adapter's last order
  e.held_item = "weapon/ai/tyrant/rocket_combo"
  A.equip(e, 0)
  equips = 0
  for i = before + 1, #e.calls do if e.calls[i]:find("^equip") then equips = equips + 1 end end
  assert(equips == 4, "the default weapon is equipped again after a clip changed the held item, got " .. equips)
  _G.now = old_now
end)

case("fire_mode: the engine's mode names pass through; Eternal's no-mode leaves the demon's own", function()
  local A = adapter.new({})
  local e = demon()
  A.fire_mode(e, "AIFIREMODE_FIREWHENREADY"); A.fire_mode(e, "AIFIREMODE_DEFAULT"); A.fire_mode(e, nil)
  assert(count(e, "fire_mode") == 1 and e.calls[1][1] == "AIFIREMODE_FIREWHENREADY", "one order")
end)

case("focus: the think puts the aim focus on the enemy and follows it; a fixed point is left alone until an entity focus replaces it", function()
  local A = adapter.new({})
  local en1, en2 = THING_A, THING_B
  local e = demon({ enemy = en1 })
  A.fire_tick(e); A.fire_tick(e)
  assert(count(e, "focus") == 1 and e.calls[1][1] == en1, "set once for the enemy")
  A.set_enemy(e, en2)
  assert(count(e, "set_enemy") == 1 and e.calls[#e.calls][1] == en2, "set_enemy also focuses on the new enemy")
  A.aim_point(e, { x = 1, y = 2, z = 3 })
  local n = count(e, "focus")
  A.fire_tick(e)
  assert(count(e, "focus") == n, "a fixed point stays")
  A.focus(e, en2)
  assert(count(e, "focus") == n + 1, "an entity focus is one engine focus call")
  A.set_enemy(e, nil)
  assert(not A.enemy(e) and e.calls[#e.calls][1] == nil, "clear enemy also retires focus")
  local none = demon()
  A.fire_tick(none)
  assert(count(none, "focus") == 0, "no enemy, no focus call")
end)

case("anim_force: the state's frames, else the web's default blend, else none", function()
  local function ent()
    local e = { calls = {} }
    function e:pain() return nil end
    function e:force_animation(node, blend) e.calls[#e.calls + 1] = { node, blend } end
    return e
  end
  local A = adapter.new({ force_blend_frames = 5 })
  local e = ent()
  A.force_animation(e, "scythe/forward_from_left")
  assert(near(e.calls[1][2], 5 / 30), "the web's default blend, in seconds")
  A.force_animation(e, "pain/falter", nil, 12)
  assert(near(e.calls[2][2], 12 / 30), "the state's own frames")
  local B2 = adapter.new({})
  local e2 = ent()
  B2.force_animation(e2, "scythe/forward_from_left")
  assert(e2.calls[1][2] == nil, "no default: forced as before")
end)

case("pain: engine_pain is true for a reaction that takes the body, false for none and for the twitches; a pending pull waits for the pain's end (R-G5)", function()
  local A = adapter.new({})
  local e = entity({ ready = true })
  function e:pain() return e.hurt end
  function e:muzzle_on_target() return false end       -- off target: the pull stays pending
  function e:focus() end
  function e:enemy() return nil end
  function e:pull_trigger(check) e.pulls[#e.pulls + 1] = { on = true, check = check }; return true end
  function e:release_trigger() e.pulls[#e.pulls + 1] = { on = false } end
  assert(A.engine_pain(e) == false, "no pain")
  e.hurt = "PAIN_TWITCH_HEAVY"; assert(A.engine_pain(e) == false, "a heavy twitch is additive")
  e.hurt = "PAIN_TWITCH"; assert(A.engine_pain(e) == false, "a twitch is additive")
  for _, r in ipairs({ "PAIN_FALTER", "PAIN_PUSHBACK", "PAIN_STAGGER", "PAIN_STUN" }) do
    e.hurt = r; assert(A.engine_pain(e) == true, r .. " takes the body")
  end
  e.hurt = nil
  A.trigger(e, true)
  assert(#e.pulls == 0, "off target: pending")
  function e:muzzle_on_target() return true end
  e.hurt = "PAIN_FALTER"
  A.fire_tick(e)
  assert(#e.pulls == 0, "not given while the falter plays")
  e.hurt = nil
  A.fire_tick(e)
  assert(#e.pulls == 1 and e.pulls[1].on == true, "given when it ends")
end)

case("pain: the engine's pain holds the body: a request made during it is kept, a request it cut is sent again", function()
  local function ent()
    local e = { calls = {}, reached = false, node = nil, hurt = nil }
    function e:animation_state(d, via) e.calls[#e.calls + 1] = { "state", d, via } end
    function e:force_animation(node, blend) e.calls[#e.calls + 1] = { "force", node, blend } end
    function e:animation_event(name) return e.reached end
    function e:current_animation() return e.node end
    function e:pain() return e.hurt end
    return e
  end
  local A = adapter.new({})
  -- a request the pain cuts before its destination plays is sent again when the pain ends
  local e = ent()
  A.animation_state(e, "seeker/loop")
  assert(#e.calls == 1, "sent at once when no pain plays")
  A.pain_tick(e)                                   -- not reached: still the body's
  e.hurt = "PAIN_PUSHBACK"; e.node = "pushback/front"
  A.pain_tick(e); A.pain_tick(e)
  assert(#e.calls == 1, "nothing is sent while the engine's pain plays")
  e.hurt = nil; e.node = "rocket_combat/idle"
  A.pain_tick(e)
  assert(#e.calls == 2 and e.calls[2][1] == "state" and e.calls[2][2]:find("seeker/loop", 1, true), "the cut request again")
  A.pain_tick(e)
  assert(#e.calls == 2, "once")
  -- a request made during the pain is kept, reads as unfinished, and is the one sent at the end
  e.hurt = "PAIN_FALTER"
  A.force_animation(e, "scythe/forward_from_left", nil, 6)
  assert(#e.calls == 2 and A.animation_finished(e) == false and A.animation_reached(e, "scythe/forward_from_left") == false, "kept")
  e.reached = true                                 -- the product still answers for the request before it
  assert(A.animation_finished(e) == false, "the earlier request's answer is not this one's")
  e.hurt = nil
  A.pain_tick(e)
  assert(#e.calls == 3 and e.calls[3][1] == "force" and near(e.calls[3][3], 6 / 30), "the kept request, as it was made")
  assert(A.animation_finished(e) == false, "sent this think: the engine has not taken it yet")
  e.node = "scythe/forward_from_left"
  assert(not A.animation_reached(e), "a request waits for the next think")
  clock = clock + 0.016
  assert(A.animation_finished(e) == true, "then the product's answer counts")
  assert(A.animation_reached(e) and not A.animation_reached(e, "scythe/another"), "the current node matches the target")
  e.node = "rocket_combat/idle"
  assert(not A.animation_reached(e), "a latched animation event does not match the target node")
  -- a clip that had finished before the pain (the web moved on) is not played again
  local f = ent()
  A.force_animation(f, "stomp/forward")
  f.reached = true; f.node = "rocket_combat/idle"
  A.pain_tick(f)
  f.hurt = "PAIN_PUSHBACK"; A.pain_tick(f)
  f.hurt = nil; A.pain_tick(f)
  assert(#f.calls == 1, "a finished clip stays finished")
  -- a cycle the web is on is the body's: the pain ends and it is asked for again
  local g = ent()
  A.animation_state(g, "rocket_combat/idle")
  g.reached = true; g.node = g.calls[1][2]
  A.pain_tick(g)
  g.hurt = "PAIN_PUSHBACK"; A.pain_tick(g)
  g.hurt = nil; A.pain_tick(g)
  assert(#g.calls == 2, "the cycle again")
  -- a twitch is additive and holds nothing
  local t = ent()
  t.hurt = "PAIN_TWITCH_HEAVY"
  A.animation_state(t, "rocket_combat/idle")
  assert(#t.calls == 1, "sent during a twitch")
end)

case("hold: stop is the engine's hold with the idle turn type; face is the focus plus a hold; nothing else is sent", function()
  local A = adapter.new({})
  local e = demon()
  A.stop(e)
  assert(count(e, "hold") == 1 and e.calls[1][1] == "COMBAT", "stop = hold(COMBAT)")
  assert(A.turn_done(e) == true, "nothing to turn toward after a stop")
  assert(A.face(e, THING_A) == true, "the engine can turn this demon")
  assert(e.calls[#e.calls - 1].name == "focus" and e.calls[#e.calls].name == "hold", "focus, then hold")
  local mute = demon({ can_turn = false })
  assert(A.face(mute, THING_A) == false, "no turnParms entry: the demon stands and the caller is told")
  assert(rawget(e, "move_to") == nil and rawget(e, "face") == nil and rawget(e, "stop") == nil, "no script move or face turn is ever sent")
end)

case("wounds: IsWoundActive reads the engine's open gore nodes (e:wounds_open), the node named as the wound's leaf; the brain keeps no count of its own, and a read that fails counts no wound open", function()
  local open = {}
  local reads = 0
  local e = entity()
  function e:wounds_open() reads = reads + 1; return open end
  local A = adapter.new({})
  assert(rawget(A, "record_damage") == nil, "no brain-side wound counter")
  assert(A.wound_active(e, "x/gun_severed") == false, "closed while the engine has it closed")
  clock = clock + 1
  open = { "gun_severed", "face_chunk_lf" }
  assert(A.wound_active(e, "x/gun_severed") == true, "open once the engine shows it")
  assert(A.wound_active(e, "x/face_chunk_lf") == true and A.wound_active(e, "x/jaw_chunk") == false, "by node")
  assert(reads == 2, "one engine read per game time")
  clock = clock + 1
  local gone = entity()
  function gone:wounds_open() return nil, "this entity has no gore component" end
  assert(A.wound_active(gone, "x/gun_severed") == false, "an unreadable list opens nothing")
end)

case("wound pain: a wound the engine opens asks the engine for its requested pain once per opening, the strongest of the wounds opening together (ai:request_pain), and asks again only after it closed", function()
  local B = require("enemy_brain")
  local open, asked = {}, {}
  local e = entity()
  function e:wounds_open() return open end
  function e:request_pain(reaction, damage) asked[#asked + 1] = reaction .. "@" .. tostring(damage); return true end
  local A = adapter.new({})
  local b = {}
  local pains = { gun_severed = { pain = "PAIN_FALTER", rank = 6, damage = 800.0 },
                  arm_chunk = { pain = "PAIN_FALTER_LIGHT", rank = 3, damage = 200.0 } }
  clock = clock + 1; B.wound_pain_tick(A, b, e, pains)
  assert(#asked == 0, "no wound open: nothing asked")
  clock = clock + 1; open = { "gun_severed", "arm_chunk" }; B.wound_pain_tick(A, b, e, pains)
  assert(#asked == 1 and asked[1] == "PAIN_FALTER@800.0", "two open together: the strongest, once: " .. table.concat(asked, " "))
  clock = clock + 1; B.wound_pain_tick(A, b, e, pains)
  assert(#asked == 1, "still open: not asked again")
  clock = clock + 1; open = { "arm_chunk" }; B.wound_pain_tick(A, b, e, pains)
  clock = clock + 1; open = { "arm_chunk", "gun_severed" }; B.wound_pain_tick(A, b, e, pains)
  assert(#asked == 2 and asked[2] == "PAIN_FALTER@800.0", "opened again after it closed: asked again")
  B.wound_pain_tick(A, b, e, nil)
  assert(#asked == 2, "a demon with no wound pains asks nothing")
end)

case("equip: the brain's item index is equipped by its startingInventory decl name", function()
  local A = adapter.new({})
  local got = {}
  local e = { equip = function(self, x) got[#got + 1] = x end }
  A.equip(e, 0); A.equip(e, 3); A.equip(e, 7)
  assert(got[1] == "weapon/ai/tyrant/rocket_base" and got[2] == "weapon/ai/tyrant/rocket_damaged", "by name")
  assert(got[3] == 7, "an index beyond the list stays an index")
end)

case("can_see_from: the tag name first; the parent joint only when the product knows no such tag", function()
  local A = adapter.new({ joints = tags })
  local asked = {}
  local e = { can_see_from = function(self, t, n) asked[#asked + 1] = n; if n == "gunmain_part02_lf" then return true end end }
  assert(A.can_see_from(e, {}, "muzzlereference") == true and asked[1] == "muzzlereference" and asked[2] == "gunmain_part02_lf")
  asked = {}
  local e2 = { can_see_from = function(self, t, n) asked[#asked + 1] = n; return true end }
  assert(A.can_see_from(e2, {}, "muzzlereference") == true and #asked == 1, "a product that resolves the tag")
end)

case("path: a target fallen out of the world is no goal (the product refuses a coordinate past ten million units)", function()
  local A = adapter.new({})
  local asked = 0
  local e = { path_length = function(self, p) asked = asked + 1; return 100 end,
              path_points = function(self, t, length) assert(length); asked = asked + 1; return {t:position()}, 100 end }
  local function at(z) return { position = function() return { x = 0, y = 0, z = z } end } end
  assert(A.path_length(e, at(-2e7)) == nil and A.path_length(e, at(0 / 0)) == nil and asked == 0, "no path asked")
  assert(A.path_to(e, { x = 0, y = 3e7, z = 0 }) == nil and A.path_to(e, { x = 0, y = 0 }) == nil and asked == 0)
  assert(A.path_length(e, at(12)) == 100 and A.path_to(e, { x = 1, y = 2, z = 3 }) == 100 and asked == 2)
end)

case("path: a completed asynchronous request returns its measured length and grounded endpoint together", function()
  local A, polls = adapter.new({}), 0
  local goal = {x=1800,y=0,z=200}
  local target = {position=function() return goal end}
  local endpoint = {x=1800,y=0,z=0}
  local e = {position=function() return {x=0,y=0,z=0} end}
  function e:path_points(t,with_length)
    assert(t==target and with_length)
    polls=polls+1
    if polls%2==1 then return nil,"searching" end
    return {endpoint},1950
  end
  function e:path_length() error("a second consumer exhausted the completed route") end
  local length, points, why = A.path_length(e,target)
  assert(length==nil and points==nil and why=="searching")
  length, points, why = A.path_length(e,target)
  assert(length==1950 and points[#points]==endpoint and not why and polls==2)
  function e:path_points() return {{x=0,y=0,z=5}, {x=12,y=0,z=5}} end
  length,points=A.path_length(e,target)
  assert(length==17 and points[2].z==5)
end)

case("predict: the target's samples are read through the product's position call (R-NM1's name), so the ring exists", function()
  -- R-LV1: the observer still asked t.pos after the rename; every observe returned early, no ring was made and the
  -- prediction read a nil ring, which stopped the brain at its first aimed attack
  local A = adapter.new({})
  local p = { x = 10, y = 20, z = 0 }
  local t = { position = function() return p end, velocity = function() return { x = 100, y = 0, z = 0 } end }
  for _ = 1, 3 do clock = clock + 0.2; A.observe(t) end
  local point = A.predict(t, 0.5)
  assert(type(point) == "table" and point.x ~= nil, "a predicted point")
end)

case("fk reference pose: the product's call is asked once per demon", function()
  local A = adapter.new({})
  local asked = 0
  local e = { fk_reference_pose = function(self) asked = asked + 1; return true end }
  assert(A.fk_reference_pose(e) == true and asked == 1, "the product's call")
end)

case("interrupts: the product's call is asked", function()
  local A = adapter.new({})
  local asked = 0
  local e = { eternal_interrupts = function(self) asked = asked + 1; return true end }
  assert(A.eternal_interrupts(e) == true and asked == 1, "the product's call")
end)

case("entrance: the node an entranceAnimPath names, matched with or without the web's prefix", function()
  local E = require("enemy_brain")
  local ent = { edit = { aiEditable = { spawnSettings = {
    entranceAnimPath = "animweb/characters/monsters/arachnotron/spawn/teleport_entrance" } } } }
  assert(E.entrance_node(ent) == "spawn/teleport_entrance", tostring(E.entrance_node(ent)))
  assert(E.entrance_node({ edit = {} }) == nil and E.entrance_node(nil) == nil)
  assert(E.same_node("mods/x/characters/monsters/tyrant/spawn/teleport_entrance", "spawn/teleport_entrance"))
  assert(E.same_node("spawn/teleport_entrance", "spawn/teleport_entrance"))
  assert(not E.same_node("rocket_combat/idle", "spawn/teleport_entrance"))
  assert(not E.same_node("x/myspawn/teleport_entrance", "spawn/teleport_entrance"))
  assert(not E.same_node(nil, "spawn/teleport_entrance"))
end)

case("entrance: the web leaves the entrance by Eternal's first edge, asked once in the entrance", function()
  local E = require("enemy_brain")
  local root = "animweb/characters/monsters/tyrant/"
  local exits = { [root .. "spawn/teleport_entrance"] = root .. "rocket_combat/idle" }
  local asked = {}
  local A = { current_animation = function() return root .. "spawn/teleport_entrance" end,
              animation_state = function(_, dest) asked[#asked + 1] = dest end }
  local b = {}
  assert(E.entrance_exit(A, b, "self", exits) == root .. "rocket_combat/idle")
  assert(E.entrance_exit(A, b, "self", exits) == nil, "asked once per demon")
  assert(#asked == 1 and asked[1] == root .. "rocket_combat/idle", tostring(asked[1]))
  -- a web module without the node (or without exits) asks nothing: the engine's own way out stays
  local A2 = { current_animation = A.current_animation, animation_state = function() error("asked") end }
  assert(E.entrance_exit(A2, {}, "self", {}) == nil)
  assert(E.entrance_exit(A2, {}, "self", nil) == nil)
end)

-- Eternal's alias remapping of the recoil clip (animation.aliasRemappings): the demon's own rows from its pack
local behavior = load("tyrant_behavior").edit
local function recoil_entity(node, with_use)
  local e = { node = node, weights = {}, uses = {} }
  function e:current_animation() return self.node end
  function e:recoil(w) self.weights[#self.weights + 1] = w end
  function e:weapon_use(name) self.uses[#self.uses + 1] = name; return with_use == true end
  return e
end
local function remap_adapter()
  return adapter.new({ recoil_alias = behavior.weaponUseBehaviors.recoilAnimAlias,
                       alias_remaps = behavior.animation.aliasRemappings })
end

case("recoil: the pack carries Eternal's rows (the recoil alias has no replacement in the mortar and combo nodes)", function()
  local rows = behavior.animation.aliasRemappings
  assert(#rows == 3, #rows)
  local none = 0
  for _, r in ipairs(rows) do
    assert(r.sourceAlias == behavior.weaponUseBehaviors.recoilAnimAlias)
    if r.replacementAlias == nil then none = none + #r.webNodes end
  end
  assert(none == 6, none)
end)

case("recoil: the node's weapon-use entry is selected when the node changes, the state's strength kept", function()
  local A = remap_adapter()
  local e = recoil_entity("rocket_combat/idle", true)
  A.recoil(e, 0.5)
  assert(#e.uses == 1 and e.uses[1] == "default", tostring(e.uses[1]))
  assert(#e.weights == 1 and e.weights[1] == 0.5)
  e.node = "missile/mortar_into"; A.recoil(e, 1.0); A.recoil_tick(e)
  assert(e.uses[#e.uses] == "recoil:", e.uses[#e.uses])           -- no replacement: the entry without a clip
  assert(e.weights[#e.weights] == 1.0, "the strength is the state's: the entry has no clip to play")
  e.node = "missile/mortar_loop"; A.recoil_tick(e); A.recoil_tick(e)
  assert(#e.uses == 2, "the same entry is not selected again")
  e.node = "rocket_combat/walk"; A.recoil_tick(e)
  assert(e.uses[#e.uses] == "recoil:combat/additive/additive_shoot_walking_01", e.uses[#e.uses])
  e.node = "rocket_combat/idle"; A.recoil_tick(e)
  assert(e.uses[#e.uses] == "default" and #e.uses == 4)
end)

case("recoil: without the weapon-use entry (the engine refuses it) a node Eternal maps to nothing plays at no weight", function()
  for _, with_use in ipairs({ false }) do
    local A = remap_adapter()
    local e = recoil_entity("rocket_combat/idle", with_use)
    A.recoil(e, 0.2)
    e.node = "shoot/combo_fire"; A.recoil_tick(e)
    assert(e.weights[#e.weights] == 0, "combo_fire: no recoil")
    e.node = "missile/mortar_loop"; A.recoil(e, 1.0)
    assert(e.weights[#e.weights] == 0, "the state's strength does not bring the clip back in the mortar loop")
    e.node = "rocket_combat/idle"; A.recoil_tick(e)
    assert(e.weights[#e.weights] == 1.0, "leaving the node restores the state's strength")
    e.node = "rocket_combat/walk"; A.recoil_tick(e)
    assert(e.weights[#e.weights] == 1.0, "a replacement this Snapmap+ cannot select keeps the default clip")
  end
end)

case("recoil: a demon without remappings only passes the state's strength on", function()
  local A = adapter.new({ recoil_alias = "x" })
  local e = recoil_entity("missile/mortar_loop", true)
  A.recoil_tick(e)
  assert(#e.weights == 0 and #e.uses == 0)
  A.recoil(e, 0.5)
  assert(#e.weights == 1 and e.weights[1] == 0.5 and #e.uses == 0)
end)

-- R-TG1: off-limits is the engine's flag on the actor (Snapmap+'s e:off_limits()), and the relations are the engine's
case("ForceFaceEnemy passes the committed target and its authored blend and angle", function()
  local target = {alive = function() return true end}
  local called = false
  local actor = {face_body = function(_, t, fraction, angle)
    called = true
    assert(t == target and fraction == 0.25 and angle == 35)
    return true
  end}
  local work = require("eternal_classes").build({}).actions.snippets.idAISnippet_Shared_ForceFaceEnemy
  local ctx = {A = adapter.new({}), e = actor, m = {mem = {__action_target = target}}}
  work(ctx, {lerpFactor = 0.25, requiredAngle_min = {value = 35}})
  assert(called)
end)

case("off_limits reads the actor's own flag; anything else is not off-limits", function()
  local A = adapter.new({ joints = tags })
  local marked = { off_limits = function() return true end }
  local free = { off_limits = function() return false end }
  local prop = {}
  assert(A.off_limits({}, marked) == true and A.off_limits({}, free) == false)
  assert(A.off_limits({}, prop) == false and A.off_limits({}, nil) == false)
  local rows = { { entity = free, respect = "minion", emotion = "hate", awareness = "confirmed" } }
  assert(A.relations({ relations = function() return rows end }) == rows)
  assert(A.relations({}) == nil)
end)

case("the native muzzle sight begins off, follows its clip, and disappears on removal", function()
  local A = adapter.new({})
  local added, lit, removed
  local e = {
    laser_add = function(_, tag, ribbon) added = tag; assert(ribbon == nil); return true end,
    laser_state = function(_, tag, on) assert(tag == added); lit = on end,
    laser_remove = function(_, tag) removed = tag end,
  }
  local tag = "sample_muzzle"
  assert(A.laser_active(e, tag) == nil)
  A.laser(e, tag, true)
  assert(added == tag and A.laser_active(e, tag) == false)
  A.laser_state(e, tag, true)
  assert(lit and A.laser_active(e, tag))
  A.laser_state(e, tag, false)
  assert(lit == false and A.laser_active(e, tag) == false)
  A.laser(e, tag, false)
  assert(removed == tag and A.laser_active(e, tag) == nil)
end)

case("the first surviving native tag controls readiness before a delayed visible start", function()
  local A = adapter.new({lasers={{collectionName="pair", lasers={{tagName="left"}, {tagName="right",startDelay=2}}}}})
  local drawn = {}
  local e = {laser_add=function() return true end, laser_remove=function() end,
             laser_state=function(_, tag, on) drawn[tag] = on end}
  A.laser(e, "pair", true)
  A.laser_state(e, "right", true)
  assert(A.laser_active(e, "right") and drawn.right == nil)
  assert(A.laser_active(e, "pair") == false and A.laser_active(e, "") == false)
  A.laser(e, "left", false)
  assert(A.laser_active(e, "pair") and A.laser_active(e, ""))
  clock = clock + 2.1
  A.laser_tick(e)
  assert(drawn.right)
  A.laser(e, "pair", false)
  assert(A.laser_active(e, "pair") == nil)
end)

case("pursuit uses an entity goal when the product provides it and preserves earlier calls", function()
  local A, t = adapter.new(), {}
  local sdk = require("enemy_snapmap")
  local current = assert(sdk.pursue)
  local e = setmetatable({move_to_entity = function(_, target, radius, flags)
    assert(target == t and radius == 236 and flags.run)
    return "point"
  end}, {__index = function(_, key) error("Unknown entity method " .. key) end})
  sdk.pursue = nil
  assert(A.move_to_entity(e, t, 236, "WALKSTATE_RUNNING", "continue") == "point")
  sdk.pursue = current
  e.pursue = function(_, target, opts)
    assert(target == t and opts.radius == 236 and opts.run)
    return opts.stop_at_target and "stop" or "continue"
  end
  assert(A.move_to_entity(e, t, 236, "WALKSTATE_RUNNING", "continue") == "continue")
  assert(A.move_to_entity(e, t, 236, "WALKSTATE_RUNNING", "stop") == "stop")
  assert(A.move_to_entity(e, t, 236, "WALKSTATE_RUNNING") == "point")
end)

case("pursuit waits for a via to return the body and never follows a reused target", function()
  local A, e, t = adapter.new(), {}, {id=7}
  local orders = 0
  function t:spawn_id() return self.id end
  function t:alive() return true end
  function e:pain() return nil end
  function e:current_animation() return self.node end
  function e:animation_event() return self.node == self.dest end
  function e:force_animation_via(dest, via) self.dest, self.via = dest, via end
  e.animation_state = e.force_animation_via
  function e:move_done() return true end
  function e:pursue(target, opts)
    assert(self.node == self.dest and target == t and opts.run and opts.radius == 105)
    assert(not opts.stop_at_target)
    orders = orders + 1
  end
  for i = 1, 2 do
    if i == 1 then A.animation_state(e, "combat/idle", "combat/sidestep")
    else A.force_animation(e, "combat/idle", "combat/sidestep") end
    A.move_to_entity(e, t, 105, "WALKSTATE_RUNNING", "continue")
    assert(not A.move_done(e))
    clock = clock + .1
    e.node = e.via
    A.pain_tick(e)
    A.move_to_entity(e, t, 105, "WALKSTATE_RUNNING", "continue")
    assert(not A.move_done(e) and orders == i-1)
    if i == 2 then t.id = 8 end
    e.node = e.dest
    clock = clock + .1
    A.pain_tick(e)
    A.pain_tick(e)
    assert(orders == 1 and A.move_done(e))
  end
end)

case("a forced attack that actually took the idle edge still enters its requested loop once", function()
  local A, e = adapter.new(), {node="combat/idle", via_count=0, direct=0}
  function e:pain() return nil end
  function e:current_animation() return self.node end
  function e:animation_event() return self.reached end
  function e:force_animation_via(dest, via, blend)
    assert(dest == "guard/loop" and via == "attack/toss")
    self.via_count, self.blend = self.via_count + 1, blend
  end
  function e:force_animation(dest, blend)
    assert(dest == "guard/loop" and blend == self.blend)
    self.direct = self.direct + 1
  end
  local function tick(node)
    clock, e.node = clock + .03, node
    A.pain_tick(e)
  end
  A.force_animation(e, "guard/loop", "attack/toss", 6)
  A.attack_started(e)
  tick("combat/idle")
  tick("attack/toss")
  tick("attack/toss")
  assert(e.direct == 0)
  tick("combat/idle")
  tick("combat/idle")
  assert(e.direct == 1 and e.via_count == 1)
  e.reached = true
  tick("guard/loop")
  assert(A.animation_finished(e))
  e.reached = false
  A.force_animation(e, "guard/loop", "attack/toss", 6)
  A.attack_started(e)
  tick("attack/toss")
  e.reached = true
  tick("guard/loop")
  tick("combat/idle")
  assert(e.direct == 1 and e.via_count == 2)
end)

case("charge follows its actor without ordering a stop at its centre", function()
  local runtime, e, t = brain.new(), {}, {}
  local actions = runtime.classes.actions.states
  for _, player in ipairs({true, false}) do
    local order
    local A = {
      enemy = function() return t end,
      is_player = function(who) assert(who == t); return player end,
      focus = function(self, who) assert(self == e and who == t) end,
      move_to_entity = function(self, who, radius, flags, arrival)
        assert(self == e and who == t)
        assert(flags == "WALKSTATE_RUNNING" and arrival == "continue")
        order = radius
      end,
    }
    local ctx = { A = A, e = e, m = { mem = {} } }
    actions.idShared_ChargeMelee.enter(ctx, {})
    assert(order == (player and 0.4191 or 0.1524) * UPM and ctx.m.mem.__charge_arrive == order)
  end
end)

case("a held rifle waits for both muzzle alignment and weapon readiness", function()
  local A = adapter.new({strict_muzzle=true, pull_wait=1})
  local e = entity()
  local shots = 0
  function e:pull_trigger() shots = shots + 1 end
  function e:release_trigger() end
  local function clip(cmd)
    require("enemy_brain").route_frame({}, A, {}, e, "eternal", {cmd, "right_hand", "0"})
  end
  clip("aIPullTrigger")
  assert(shots == 0 and A.trigger_pulled(e), "no muzzle query available")
  function e:muzzle_on_target(test) assert(test == "firing"); return self.aligned end
  function e:weapon_ready() return self.ready end
  e.ready = true
  A.pull_tick(e)
  e.aligned = false
  A.pull_tick(e)
  e.aligned, e.ready = true, false
  A.pull_tick(e)
  assert(shots == 0, "unknown, misaligned or still raising")
  e.ready = true
  A.pull_tick(e)
  A.pull_tick(e)
  assert(shots == 1, "issue a single native trigger")
  clip("aIReleaseTrigger")
  e.aligned = false
  clip("aIPullTrigger")
  clip("aIReleaseTrigger")
  e.aligned = true
  A.pull_tick(e)
  assert(shots == 1 and not A.trigger_pulled(e), "clip released before the muzzle settled")
  e.aligned = false
  A.trigger(e, true)
  e.aligned = true
  clock = clock + 2
  A.pull_tick(e)
  assert(shots == 1 and not A.trigger_pulled(e), "a late frame must not revive an expired order")
end)

case("body handoff cancels delayed pull, held clip, intent and native burst", function()
  local runtime, e = brain.new(), demon()
  local A = runtime.A
  local m = {mem={}, adapter=A, leave=function() end}
  runtime.brains[e] = {m=m}
  function e:muzzle_on_target() return self.aimed == true end
  function e:weapon_use() return true end
  function e:recoil() end
  function e:pain() return self.hurt end
  function e:animation_state() error("replayed a cut clip") end
  A.trigger(e, true)
  A.publish_intent(e, "ranged", 5)
  assert(A.trigger_pulled(e) and count(e, "pull_trigger") == 0)
  e.hurt = "PAIN_FALTER"
  A.animation_state(e, "cut")
  runtime.suspend(e, "pain")
  e.aimed, e.hurt = true, nil
  A.pain_tick(e)
  A.fire_tick(e)
  assert(not A.intent_of(e) and not A.trigger_pulled(e) and count(e, "pull_trigger") == 0)
  A.trigger(e, true)
  runtime.leave_combat(e)
  assert(count(e, "release_trigger") == 1 and not A.trigger_pulled(e))
end)

case("a launched attack advances once during combat, suspension and death, never on a reused handle", function()
  local runtime, e = brain.new(), demon()
  local tick, hide
  on.tick = function(_, fn) tick = fn end
  on.frame_event = function(def, command, fn)
    assert(def == "test" and command == "gore_fx_stop")
    hide = fn
  end
  runtime.bind("test")
  function e:stop_gore_fx() self.sprays_stopped = true; return true end
  hide(e)
  assert(e.sprays_stopped)
  local n = 0
  function e:spawn_id() return self.id, true end
  e.id = 7
  local m = {attack_rt={}, stop=function(self) self.stopped=true end}
  runtime.brains[e] = {id=7, m=m, stepped=true}
  runtime.classes.aftermath = function(mm, who, dt)
    assert(mm == m and who == e and dt == .01)
    n = n + 1
  end
  tick(.01)
  assert(n == 0)
  tick(.01)
  runtime.death(e)
  tick(.01)
  assert(m.stopped and n == 2)
  e.id = 8
  tick(.01)
  assert(n == 2)
end)

case("SDK owns summons through failed detach, successful transfer and owner death", function()
  local world = {defs={}, errors={}}
  on = dofile(here .. "/../../sim/mock_hooks.lua")(world)
  local sdk = require("enemy")
  local E, A = require("enemy_brain"), adapter.new({})
  local function actor(def, id, team)
    local e = demon()
    e._def = def
    function e:spawn_id() return id, true end
    function e:is_player() return false end
    function e:alive() return not self.removed end
    function e:remove() self.removed=true end
    function e:team() return team end
    function e:disposition() return "hostile", true end
    function e:release_summon() return self.detach end
    return e
  end
  local owner, foe = actor("owner", 1, "A"), actor("foe", 2, "B")
  local id = 2
  function owner:summon(def, tag, bound, axis)
    assert(tag == "hand" and bound and not axis)
    id = id + 1
    local e = actor(def, id, self:team())
    world:call("spawn", e)
    return e
  end
  local spec = {}
  E.bind_helper("child", spec)
  assert(not spec.helper)
  sdk.bind("owner", {})
  world:call("spawn", owner)
  local function spawn()
    return assert(A.summon(owner, "child", "hand", true, foe, false))
  end
  local a, b = spawn(), spawn()
  assert(a:enemy() == foe and #sdk.helper_ids(owner) == 2)
  assert(not A.release_summon(owner, a, true) and #sdk.helper_ids(owner) == 2)
  a.detach = true
  assert(A.release_summon(owner, a, true) and #sdk.helper_ids(owner) == 1)
  world:call("death", owner)
  assert(#world.errors == 0, world.errors[1] and world.errors[1].err)
  assert(b.removed and not a.removed and not A.summon(owner, "child", "hand"))
end)

print(("%d cases, %d passed, %d failed"):format(total, total - failed, failed))
os.exit(failed == 0 and 0 or 1)
