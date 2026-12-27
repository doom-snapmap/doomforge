local root=arg[0]:match("^(.*)[/\\]tests[/\\]")
package.path=root.."/lua/?.lua;"..package.path
local actions=dofile(arg[1]).despawn
local clock,timers,parts=0,{},{}
local function now() return clock end
local function after(delay,fn)
  local h={at=clock+delay,fn=fn,cancel=function(self) self.fn=nil end}
  timers[#timers+1]=h
  return h
end
local function step(at)
  clock=at
  for _,h in ipairs(timers) do if h.fn and h.at<=clock then local fn=h.fn;h.fn=nil;fn() end end
end
local bound,removed
on={remove=function(_,fn) removed=fn end}
function native(s) return s end
function decl(kind,s) assert(kind=="renderParm" and s=="deathfadeopacity");return s end
package.loaded.render_companions={
  observe=function(_,callbacks) bound=callbacks.on_ready end,
  each=function(owner,f) f(owner);for _,part in ipairs(parts) do f(part) end end,
}
local function entity()
  return {calls={},current_animation=function() return "despawn" end,
          run_event=function(self,event,...) self.calls[#self.calls+1]={event,...} end}
end
local owner=entity()
parts={entity(),entity()}
local controller=require("darkages_model_fx").bind("actor",now,after)
local fx=require("darkages_fx")
local d=fx.new({cue=actions},{now=now,after=after,model=controller})
assert(fx.dispatch(d,owner,"cue"))
for _,part in ipairs({owner,table.unpack(parts)}) do
  assert(#part.calls==2)
  local fade,reset
  for _,call in ipairs(part.calls) do if call[1]=="lerpRenderParmFrom" then fade=call else reset=call end end
  assert(fade[3][1]==0 and fade[5][1]==1 and fade[7]==1000)
  assert(reset[2]==1 and reset[3]==1 and reset[4]==1 and reset[5]==0)
end
step(.075)
for _,part in ipairs({owner,table.unpack(parts)}) do
  local motion=part.calls[#part.calls]
  assert(motion[1]=="lerpRenderScale" and motion[2]==.5 and motion[3]==.5 and motion[4]==1 and motion[5]==75)
end
step(.100)
local late=entity()
parts[2]=late
bound(owner,parts)
local calls={}
for _,c in ipairs(late.calls) do calls[c[1]..(c[1]=="lerpRenderScale" and c[5] or "")]=c end
assert(math.abs(calls.lerpRenderScale0[2]-(1-.5/3))<.000001 and calls.lerpRenderScale50[2]==.5)
assert(math.abs(calls.lerpRenderParmFrom[3][1]-.1)<.000001 and calls.lerpRenderParmFrom[7]==900)
fx.dispatch(d,owner,"cue")
removed(owner)
local n=#owner.calls
step(2)
assert(#owner.calls==n)
