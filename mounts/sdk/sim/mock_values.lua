-- Value operations from api/physics/vec3.h and script_api_physics_math.c.
local V = { __metatable = false }
V.__index = V
local function vec(x,y,z)
  if type(x) == "table" then x,y,z = x.x or x[1], x.y or x[2], x.z or x[3] end
  return setmetatable({x=x or 0, y=y or 0, z=z or 0}, V)
end
function V.__add(a,b) return vec(a.x+b.x, a.y+b.y, a.z+b.z) end
function V.__sub(a,b) return vec(a.x-b.x, a.y-b.y, a.z-b.z) end
function V.__unm(a) return vec(-a.x, -a.y, -a.z) end
function V.__mul(a,b)
  if type(a) == "number" then a,b = b,a end
  return vec(a.x*b, a.y*b, a.z*b)
end
function V.__div(a,b) assert(b ~= 0); return a * (1/b) end
function V.__eq(a,b) return a.x == b.x and a.y == b.y and a.z == b.z end
function V:dot(b) return self.x*b.x + self.y*b.y + self.z*b.z end
function V:length() return math.sqrt(self:dot(self)) end
function V:normalized()
  local length = self:length()
  return length == 0 and vec() or self / length
end
function V:cross(b)
  return vec(self.y*b.z-self.z*b.y, self.z*b.x-self.x*b.z, self.x*b.y-self.y*b.x)
end
function V:distance(b) return (self-b):length() end

local function angles(p,y,r)
  return {pitch=p or 0, yaw=y or 0, roll=r or 0}
end
local function angle_vectors(a)
  local p,y,r = math.rad(a.pitch), math.rad(a.yaw), math.rad(a.roll)
  local cp,sp,cy,sy,cr,sr = math.cos(p),math.sin(p),math.cos(y),math.sin(y),math.cos(r),math.sin(r)
  local f = vec(cp*cy, cp*sy, -sp)
  local right = vec(sy*cr - cy*sp*sr, -cy*cr - sy*sp*sr, -cp*sr)
  return f, right, right:cross(f)
end
local function to_angles(d)
  local flat = math.sqrt(d.x*d.x + d.y*d.y)
  assert(flat > 0 or d.z ~= 0, "to_angles needs a nonzero direction")
  return angles(math.deg(math.atan(-d.z,flat)), math.deg(math.atan(d.y,d.x)))
end

-- Input frame bit assignments, including aliases, from script_api_player.c k_buttons.
local bits = {
  ATTACK1=1, PRIMARY=1, ATTACK2=2, MELEE=2, ALTFIRE=4, SECONDARY=4, USE=8,
  ZOOM=16, SPRINT=32, OBJECTIVES=32, CHANGEWEAPON=64, RELOAD=128, WEAP_RELOAD=128,
  MP_SCOREBOARD=128, WEAP_NEXT=256, WEAP_PREV=512, SUPERMETER=1<<20, WALK=1<<21,
  QUICK_USE=1<<22, EQUIPMENT=1<<22, WEAP_SIDEARM=1<<26, NEXT_QUICK_ITEM=1<<27,
  PREV_QUICK_ITEM=1<<28, INVENTORY=1<<29, ACTIVATE_ABILITY=1<<30, MOVEUP=1<<31,
}
for i=0,9 do bits["WEAP_"..i] = 1 << (10+i) end
for i=0,3 do bits["QUICK_"..i], bits["TAUNT_"..i] = 1 << (23+i), 1 << (23+i) end
local function mask(key)
  if math.type(key) == "integer" then return key end
  return assert(bits[key:upper()], "unknown button "..key)
end
local Cmd = {}
Cmd.__index = Cmd
function Cmd:button(key) return self.buttons & mask(key) end
function Cmd:held(key) return self:button(key) ~= 0 end
function Cmd:pressed(key) return self.pressed_buttons & mask(key) ~= 0 end
function Cmd:released(key) return self.released_buttons & mask(key) ~= 0 end
function Cmd:key_held(key) return self.keys[key] == true end
function Cmd:clear_button(key) self.buttons = self.buttons & ~mask(key) end
function Cmd:set_button(key) self.buttons = self.buttons | mask(key) end
function Cmd:move() return self.forward,self.right,self.up end
function Cmd:set_move(f,r,u) self.forward,self.right,self.up = f,r,u end
function Cmd:clear_move() self:set_move(0,0,0) end
local function usercmd(frame)
  local cmd = setmetatable({buttons=0, pressed_buttons=0, released_buttons=0, inhibited=false, keys={}}, Cmd)
  cmd:clear_move()
  for k,v in pairs(frame or {}) do cmd[k] = v end
  return cmd
end
return {vec=vec, angles=angles, angle_vectors=angle_vectors, to_angles=to_angles, usercmd=usercmd}
