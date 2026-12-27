-- Three different checks, 13954591. RegisterManagedObject VK 1403a2d20 / GL 1403a2630,
-- ReadEntityFromSnapshot 1403c8160 / 1403c7b00, managed pointer 140b3be70 / 1408d0360.
local M = {}
local base,mask = 0x1000000,0xffffff

-- FindPredictedEntity (13954591 VK 1403c7c30, GL 1403c75d0).
-- The key belongs to a viewer, not to a transport spawn id. A lookup
-- miss leaves materialization to the ordinary authoritative snapshot.
function M.predicted(candidates,viewer,key,def,class)
  if key==0xffffffff or key>>28~=viewer then return nil,"authoritative" end
  local reason="absent"
  for _,e in ipairs(candidates) do
    if not e._removed and (e._state==3 or e._state==4) and e._key==key then
      if e._def~=def then reason="definition"
      elseif e._class~=class then reason="class"
      else return e,"matched" end
    end
  end
  return nil,reason
end

-- Snapshot delta restoration adds each template byte independently. A carry
-- into the high byte would incorrectly allow an invalid header through.
function M.restore(live,server,client)
  assert(#live==#server and #live==#client,"incompatible template lengths")
  local result={}
  for i=1,#live do result[i]=string.char((live:byte(i)-server:byte(i)+client:byte(i))&255) end
  return table.concat(result)
end

function M.header(id)
  assert(math.type(id)=="integer" and id>=base and id<0x80000000,
         ("ReadEntityFromSnapshot - spawnId is not Serialized [0x%X]"):format(id))
  return id
end

function M.reference(e)
  local id=e._sid
  assert(not e._removed and id and id>=base and id<0x80000000 and (id & mask)~=0xfffffe,
         "Attempted to serialize non-networked spawn ID for "..e._def)
  local low=id & mask
  assert(low | base == id,"spawnId cannot round trip through a 24-bit managed pointer")
  return low
end

function M.register(w,e,serialized,forced)
  assert(w.serial<=mask,"spawn count overflow")
  local id=forced and M.header(forced) or (w.serial | (serialized and base or 0))
  if not forced then w.serial=w.serial+1 end
  local old=w.by_id[id]
  if old and not old._removed then
    error(("SPAWNID CONFLICT!! %s stomping over %s"):format(e._class,old._class))
  end
  assert(e._id<0x3ffe,"No free managed instances")
  w.by_id[id],e._sid,e._serialized=e,id,serialized
end

-- script/api/net/script_api_net.{h,c}: transport the bytes, never the Lua tables.
local pack,unpack=string.pack,string.unpack
local function vec3(v)
  if type(v)~="table" then return false end
  for key,n in pairs(v) do
    if (key~="x" and key~="y" and key~="z") or type(n)~="number" or not (math.abs(n)<math.huge) then
      return false
    end
  end
  return v.x~=nil and v.y~=nil and v.z~=nil
end

local function encode(v,depth)
  if v==nil then return "\0" end
  if type(v)=="boolean" then return v and "\2" or "\1" end
  if math.type(v)=="integer" then return "\7"..pack("<i8",v) end
  if type(v)=="number" then return "\3"..pack("<d",v) end
  if type(v)=="string" then
    assert(#v<=512,"payload string exceeds 512 bytes")
    return "\4"..pack("<s2",v)
  end
  assert(type(v)=="table","unsupported net value")
  if v._sid and v._def then
    if v._removed then return "\0" end
    return "\8"..pack("<I4",M.reference(v))
  end
  if vec3(v) then
    return "\5"..pack("<fff",v.x,v.y,v.z)
  end
  assert(depth<4,"payload table exceeds depth 4")
  local rows={}
  for k,item in pairs(v) do
    assert(type(k)=="string" or type(k)=="number" or type(k)=="boolean","unsupported net key")
    assert(#rows<128,"payload table exceeds 128 entries")
    rows[#rows+1]=encode(k,depth+1)..encode(item,depth+1)
  end
  table.sort(rows)
  return "\6"..pack("<I2",#rows)..table.concat(rows)
end

local function valid_low(id)
  assert(id<=mask and id~=0xfffffe,"invalid network entity id")
end

local function decode(w,s,i,depth)
  depth=depth or 0
  local tag=s:byte(i)
  i=i+1
  if tag==0 then return nil,i end
  if tag==1 or tag==2 then return tag==2,i end
  if tag==3 then return unpack("<d",s,i) end
  if tag==4 then
    local text,j=unpack("<s2",s,i)
    assert(#text<=512,"payload string exceeds 512 bytes")
    return text,j
  end
  if tag==5 then
    local x,y,z,j=unpack("<fff",s,i)
    return w.env.Vec3(x,y,z),j
  end
  if tag==6 then
    local n,j=unpack("<I2",s,i)
    assert(n<=128 and depth<4,"invalid net table")
    local v,k={}
    for _=1,n do
      k,j=decode(w,s,j,depth+1)
      assert(type(k)=="string" or type(k)=="number" or type(k)=="boolean","unsupported net key")
      v[k],j=decode(w,s,j,depth+1)
    end
    return v,j
  end
  if tag==7 then return unpack("<i8",s,i) end
  assert(tag==8,"unknown net tag")
  local low,j=unpack("<I4",s,i)
  valid_low(low)
  local e=w.by_id[base|low]
  if e and e._removed then e=nil end
  return e,j
end

function M.packet(salt,op,key,entity,...)
  local args=table.pack(...)
  if op==1 and args.n>1 then op=7 end
  assert(#key>0 and #key<=64 and #salt>0 and #salt<=16 and args.n<=16,"invalid channel or argument count")
  local data=pack("<c3Bs1s1","SH\1",op,salt:lower(),key)
  if op==7 then data=data..pack("B",args.n) end
  if entity then data=data..pack("<I4",M.reference(entity)) end
  for i=1,math.max(args.n,1) do data=data..encode(args[i],0) end
  assert(#data<=1024,"net frame exceeds 1024 bytes")
  return data
end

local function accepts(types,args,n)
  if not types then return true end
  for i=#types+1,n do if args[i]~=nil then return false end end
  for i,name in ipairs(types) do
    local v=args[i]
    local key=name:gsub("%?$","")
    if v==nil then
      if key~="nil" and key==name then return false end
    elseif key=="entity" or key=="player" then
      if type(v)~="table" or not v._sid or (key=="player" and not v._is_player) then return false end
    elseif key=="vec3" then
      if not vec3(v) then return false end
    elseif key=="table" then
      if type(v)~="table" or v._sid or vec3(v) then return false end
    elseif key=="integer" then
      if math.type(v)~="integer" then return false end
    elseif key~="any" and type(v)~=key then return false end
  end
  return true
end

function M.read(w,data,sender,loopback)
  if loopback then
    assert(sender==w.env.net.local_peer(),"wrong loopback sender")
  elseif w.client then
    assert(sender==-1,"non-host frame on client")
  else
    assert(math.type(sender)=="integer" and sender>=0 and sender<16,"invalid remote sender")
  end
  assert(#data<=1024,"net frame exceeds 1024 bytes")
  if data:sub(1,5)=="SH\1\21\0" then
    local frames,pos={},6
    while pos<=#data do
      local size,start=unpack("<I2",data,pos)
      local frame=data:sub(start,start+size-1)
      assert(size>=6 and #frame==size and frame:sub(1,3)=="SH\1" and frame:byte(4)~=21,
             "malformed reliable batch")
      frames[#frames+1],pos=frame,start+size
    end
    assert(#frames>=2,"empty or singleton reliable batch")
    for _,frame in ipairs(frames) do M.read(w,frame,sender,loopback) end
    return
  end
  local magic,op,salt,key,i=unpack("<c3Bs1s1",data)
  assert(magic=="SH\1" and #salt>0 and #salt<=16 and salt:lower()==w.salt:lower(),"wrong mod scope")
  assert(#key>0 and #key<=64 and not key:find("\0",1,true),"invalid channel")
  assert(op==1 or op==2 or op==4 or op==7,"unsupported co-op message")
  local n,id=1
  if op==7 then n,i=unpack("B",data,i); assert(n>=1 and n<=16,"invalid argument count") end
  if op==4 then id,i=unpack("<I4",data,i); valid_low(id) end
  local args={}
  for k=1,n do args[k],i=decode(w,data,i) end
  assert(i==#data+1,"trailing net frame bytes")
  if op==2 or op==4 then
    assert(sender==-1 and w.client,"non-host variable write")
    if op==2 then return w.apply_var(key,args[1]) end
    local e=w.by_id[base|id]
    if e and not e._removed then w:apply_entity_var(e,key,args[1]) end
    return
  end
  for _,listener in ipairs(w.channels[key] or {}) do
    local from=listener.opts.from
    if listener.fn and (not from or from=="any" or (from=="host")==(sender==-1))
        and accepts(listener.opts.args,args,n) then
      local give=listener.opts.args and #listener.opts.args or n
      args[give+1]=key
      listener.fn(sender,table.unpack(args,1,give+1))
      args[give+1]=nil
    end
  end
end

function M.connect(w)
  local net=w.env.net
  w.packets,w.peak_packets,w.batches=0,0,0
  w.channels,w.queue,w.held,w.sent,w.peak={}, {},0,0,0
  w.apply_var,w.apply_entity_var=net.set_var,w.set_entity_var
  w.vars={}
  function net.on(key,fn,opts)
    local h={fn=fn,opts=opts or {}}
    function h:remove() local live=self.fn~=nil; self.fn=nil; return live end
    w.channels[key]=w.channels[key] or {}
    table.insert(w.channels[key],h)
    return h
  end
  local function enqueue(data)
    if w.held+#data>16384 then return false end
    w.held=w.held+#data
    table.insert(w.queue,data)
    return true
  end
  function net.send(target,key,...)
    local ok,data=pcall(M.packet,w.salt,1,key,nil,...)
    if not ok then w.violation=data; error(data) end
    if type(target)=="table" then target=target._peer or net.player_peer(target) end
    if target=="host" then target=-1 end
    if target=="all" or target=="local" or target==net.local_peer() then
      M.read(w,data,net.local_peer(),true)
      if target~="all" then return true end
    end
    if target==nil or target=="remote" or target=="all" or target==(w.client and -1 or 0) then
      return enqueue(data)
    end
    return false
  end
  function net.send_host(key,...) return net.send("host",key,...) end
  function net.set_var(key,v)
    local ok,data=pcall(M.packet,w.salt,2,key,nil,v)
    if not ok then w.violation=data; error(data) end
    if not enqueue(data) then return false end
    w.vars[key]=v~=nil and data or nil
    return w.apply_var(key,v)
  end
  function w:set_entity_var(e,key,v)
    local ok,data=pcall(M.packet,w.salt,4,key,e,v)
    if not ok then w.violation=data; error(data) end
    if not enqueue(data) then return false end
    e._var_frames=e._var_frames or {}
    e._var_frames[key]=v~=nil and data or nil
    return self:apply_entity_var(e,key,v)
  end
end

function M.flush(w,other)
  -- Simulate ACKs at either high-water mark, keeping each peer FIFO.
  local bytes,count,i=0,0,1
  while i<=#w.queue do
    local data=w.queue[i]
    if count>=8 or bytes+#data+1>4000 then bytes,count=0,0 end
    local last,batch=i,"SH\1\21\0"
    for j=i,#w.queue do
      local frame=w.queue[j]
      if #batch+2+#frame>math.min(1024,3999-bytes) then break end
      batch,last=batch..pack("<s2",frame),j
    end
    if last>i then data,w.batches=batch,w.batches+1 end
    bytes,count=bytes+#data+1,count+1
    w.sent,w.peak=w.sent+last-i+1,math.max(w.peak,bytes)
    w.packets,w.peak_packets=w.packets+1,math.max(w.peak_packets,count)
    assert(bytes<=4000 and count<=8,"engine reliable window exhausted")
    M.read(other,data,w.env.net.local_peer())
    i=last+1
  end
  w.queue,w.held={},0
end
return M
