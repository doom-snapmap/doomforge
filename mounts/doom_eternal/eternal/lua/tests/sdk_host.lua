-- Give the isolated FSM worlds the simulator's vector math and an empty
-- placement set. They run the product SDK without a game event dispatcher.
local here = arg[0]:match("^(.*)[/\\]") or "."
local v = dofile(here .. "/../../../sim/mock_values.lua")
physics = {vec3=v.vec, angle_vectors=v.angle_vectors, to_angles=v.to_angles}
local function listen() end
on = {entity_created=listen, entity_removed=listen, signal=listen, wire=listen}
entity = {all=function() return {} end}
if arg[0]:match("sdk_host%.lua$") then
  for i = 0, #arg do arg[i] = arg[i+1] end
  return dofile(arg[0])
end
