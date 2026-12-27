-- test_firing_intent.lua: Eternal's FiringIntentCollisions (0x140a014d0 and its position query) in the brain
-- library, on hand-placed AIs. Run from doomforge/eternal/lua: lua54 tests/test_firing_intent.lua <ai_monster_types.lua>
package.path = "./?.lua;" .. (os.getenv("SNAPMAP_SDK_LUA") or ".") .. "/?.lua;" .. package.path   -- Snapmap+'s script SDK
local types = arg[1] and dofile(arg[1]) or {
  AI_MONSTER_HELLKNIGHT = 65536, AI_MONSTER_MANCUBUS = 4194304, AI_MONSTER_BARON = 4294967296,
  AI_MONSTER_TYRANT = 17179869184,
}
local classes = require("eternal_classes")
local api = classes.build({ monster_types = types })
local UPM = require("units").UNITS_PER_METRE

local passed, failed = 0, 0
local function check(name, ok, msg)
  if ok then passed = passed + 1 else failed = failed + 1; print("FAIL " .. name .. ": " .. tostring(msg)) end
end

local player = { x = 0, y = 0, z = 0 }
local function A_with(others, facing_ok)
  return {
    other_ais = function() return others end,
    intent_of = function() return { kind = "ranged", radius = 2.438 * UPM } end,
    body_radius = function() return 60 end,
    angle_to = function(_, o) return facing_ok == false and 170 or 0 end,
  }
end
local function knight(x, y, mt, radius)
  return { entity = {}, pos = { x = x, y = y, z = 0 }, monster_type = mt or "AI_MONSTER_HELLKNIGHT",
           enemy_pos = player, radius = radius or 30 }
end
local P = { monsterTypes = "AI_MONSTER_HELLKNIGHT AI_MONSTER_MANCUBUS AI_MONSTER_BARON AI_MONSTER_TYRANT",
            threshold_BlockingMe = 2 }
local count = api.firing_intent_counts

-- a Hell Knight 500 units from the player; its cone's half-angle atan((30 + 16) / 500) = 5.3 degrees
local bm = count(A_with({ knight(500, 0) }), {}, P, { x = 1500, y = 20, z = 0 })
check("behind it, inside its cone", bm == 1, bm)
bm = count(A_with({ knight(500, 0) }), {}, P, { x = 1500, y = 300, z = 0 })
check("11 degrees off: outside", bm == 0, bm)
bm = count(A_with({ knight(500, 0) }), {}, P, { x = 250, y = 5, z = 0 })
check("between it and the player: inside (the cone has no distance limit)", bm == 1, bm)
bm = count(A_with({ knight(500, 0), knight(600, 10, "AI_MONSTER_MANCUBUS") }), {}, P, { x = 2000, y = 30, z = 0 })
check("two heavies on the line", bm == 2, bm)
bm = count(A_with({ knight(500, 0, "AI_MONSTER_BARON"), knight(600, 0, "AI_MONSTER_TYRANT") }), {}, P,
           { x = 2000, y = 0, z = 0 })
check("a type above bit 31 never counts (the field is read as 32 bits)", bm == 0, bm)
bm = count(A_with({ knight(500, 0, "AI_MONSTER_IMP") }), {}, P, { x = 2000, y = 0, z = 0 })
check("a type not listed does not count", bm == 0, bm)
bm = count(A_with({ knight(500, 0) }, false), {}, P, { x = 2000, y = 0, z = 0 })
check("outside the asker's perception FOV", bm == 0, bm)
local A = A_with({ knight(500, 0) })
A.intent_of = function() return nil end
bm = count(A, {}, P, { x = 2000, y = 0, z = 0 })
check("only while the asker's own intent is ranged", bm == 0, bm)
-- a ranged Eternal AI's cone is its desiredFiringSolutionRadius wide: 128 units at 500 is 14.4 degrees
local o = knight(500, 0); o.intent = { kind = "ranged", radius = 2.438 * UPM }
bm = count(A_with({ o }), {}, P, { x = 1500, y = 200, z = 0 })        -- 11.3 degrees
check("a ranged AI's own intent radius", bm == 1, bm)
-- an AI without a collision box: the radius is the 0.3048 m expansion alone (16 units: 1.8 degrees at 500)
local n = knight(500, 0); n.radius = nil
bm = count(A_with({ n }), {}, P, { x = 1500, y = 40, z = 0 })        -- 1.5 degrees
check("no collision box: the expansion alone, inside", bm == 1, bm)
bm = count(A_with({ n }), {}, P, { x = 1500, y = 60, z = 0 })        -- 2.3 degrees
check("no collision box: the expansion alone, outside", bm == 0, bm)
-- I'm blocking: within my radius (60) + its intent radius (46) of its segment
local _, ib = count(A_with({ knight(500, 0) }), {}, P, { x = 250, y = 100, z = 0 })
check("I'm blocking its line", ib == 1, ib)
_, ib = count(A_with({ knight(500, 0) }), {}, P, { x = 250, y = 120, z = 0 })
check("clear of its line", ib == 0, ib)

-- the transition: two blockers needed
local C = api.conditions.Shared_FiringIntentCollisions
local tgt = { is_player = function() return true end }
local function ctx(others)
  local A2 = A_with(others)
  A2.position = function() return { x = 2000, y = 0, z = 0 } end
  A2.alive = function() return true end
  A2.enemy = function() return tgt end
  return { A = A2, e = {}, m = { why = function() end, mem = {} }, inst = {} }
end
local ok, res = pcall(C, ctx({ knight(500, 0) }), P)
check("one blocker: no", ok and res == "TRANSCODE_NO", tostring(res))
ok, res = pcall(C, ctx({ knight(500, 0), knight(700, 5) }), P)
check("two blockers: yes", ok and res == "TRANSCODE_YES", tostring(res))
-- the note says why each other AI counted or not (R-LV3: live it read 0 of 2 with two Hell Knights on the line)
local said
local c4 = ctx({ knight(500, 0), knight(700, 5, "AI_MONSTER_IMP"), (function() local k = knight(600, 0); k.enemy_pos = nil; return k end)() })
c4.m.why = function(_, s) said = s end
pcall(C, c4, P)
check("the note names each AI's reason", said and said:find("| hellknight r 46 len 500 blocking me", 1, true)
      and said:find("imp type not counted", 1, true) and said:find("hellknight no enemy", 1, true), tostring(said))
local other_ai = { is_player = function() return false end }
local c3 = ctx({ knight(500, 0), knight(700, 5) }); c3.A.enemy = function() return other_ai end
ok, res = pcall(C, c3, P)
check("no check when the enemy is an AI", ok and res == "TRANSCODE_NO", tostring(res))

print(string.format("%d passed, %d failed", passed, failed))
if failed > 0 then os.exit(1) end
