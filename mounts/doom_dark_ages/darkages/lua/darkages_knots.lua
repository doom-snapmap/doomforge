-- Delayed ribbon knots move in the attachment's frame once their reveal time is reached.
local M={}

function M.velocities(s,start)
  local seed=(1+math.floor(start*1000))%2147483647
  for i=1,#s.tags[1] do seed=(seed*31+s.tags[1]:byte(i))%2147483647 end
  seed=(seed*31+s.strand+1)%2147483647
  local function random()
    seed=math.max(1,seed)*48271%2147483647
    return seed/2147483647
  end
  local out={}
  for i=1,s.knots do
    local radius=s.speed*random()^(1/3)
    local z,angle=2*random()-1,2*math.pi*random()
    local xy=radius*math.sqrt(1-z*z)
    out[i]={xy*math.cos(angle),xy*math.sin(angle),radius*z}
  end
  return out
end

local function direction(a,b)
  local x,y,z=b[1]-a[1],b[2]-a[2],b[3]-a[3]
  local length=math.sqrt(x*x+y*y+z*z)
  if length>1e-7 then return {x/length,y/length,z/length} end
end

local function cross(a,b)
  return {a[2]*b[3]-a[3]*b[2],a[3]*b[1]-a[1]*b[3],a[1]*b[2]-a[2]*b[1]}
end

function M.visible(s,t)
  if t<=0 or t>=s.life+s.reveal then return false end
  local interval=s.reveal/(s.knots-1)
  local last=math.min(s.knots-1,math.ceil(t/interval)-1)
  return t-last*interval<s.life
end

function M.sample(stage,tags,t,smooth)
  local s=stage.spec
  local a=tags[1]
  local x,ac=direction(a,tags[2]),direction(a,tags[3])
  if not x or not ac then return {},0 end
  local z=direction({0,0,0},cross(x,ac))
  if not z then return {},0 end
  local y=cross(z,x)
  local positions={}
  local first,last,age
  for k,v in ipairs(stage.velocities) do
    local dt=t-s.reveal*(k-1)/(s.knots-1)
    if dt>0 and dt<s.life then
      first=first or k
      last,age=k,dt/s.life
    end
    local elapsed=math.min(s.life,math.max(0,dt))
    local px,py,pz=s.offset[1]+v[1]*elapsed,s.offset[2]+v[2]*elapsed,s.offset[3]+v[3]*elapsed
    positions[k]={}
    for i=1,3 do positions[k][i]=a[i]+x[i]*px+y[i]*py+z[i]*pz end
  end
  if not first then return {},0 end
  local begin,finish=math.max(1,first-1),math.min(s.knots,last+1)
  local points={positions[begin]}
  local steps=s.smooth and s.subdivisions or 1
  for k=begin,finish-1 do
    for j=1,steps do
      points[#points+1]=smooth(positions[math.max(1,k-1)],positions[k],positions[k+1],
                              positions[math.min(s.knots,k+2)],j/steps)
    end
  end
  return points,age
end

return M
