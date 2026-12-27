"""Generate one literal ownership root per module. Travel targets are weak links."""
import json
import math
import re


def lua(value):
    if isinstance(value, dict):
        return "{"+", ".join("["+lua(k)+"]="+lua(v) for k,v in value.items())+"}"
    if isinstance(value, (tuple,list)):
        return "{"+", ".join(map(lua,value))+"}"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, bool):
        return str(value).lower()
    if not math.isfinite(value):
        raise ValueError("Nonfinite behavior parameter")
    return format(value,".9g")


def entry(key, features, origin, destination, landing):
    lines = ['api = 1',f'owns("map-modules/{key}")','local world = require("world")',
             f'world.register_module("map-modules/{key}", {{',
             '  on_ready = function(room)', '    local handles = {}', '    room.state.controllers = handles']
    def emit(kind, name, spec, callback=""):
        if not re.fullmatch("[a-z_]+",kind):
            raise ValueError(f"Invalid world feature {kind}")
        target = spec.get("destination")
        if target and "module" not in target:
            spec.pop("destination")
            destination_spec = lua(dict(module="map-modules/"+key,**target))[:-1]+", instance=room.index}"
            options = lua(dict(id=name,**spec))[:-1]+", destination="+destination_spec+"}"
        elif target:
            spec.pop("destination")
            options = lua(dict(id=name,**spec))[:-1]+", destination=function(r) return landing(r,"+lua(target)+") end}"
        else:
            options = lua(dict(id=name,**spec))
        if callback:
            options = options[:-1]+", on_use = function(r, player, control) "+callback+" end}"
        lines.append(f'    handles[{lua(name)}] = assert(world.{kind}(room, {options}))')
    # Pair repetitions by placement order. A single destination serves all origins.
    lines.insert(3, """local function landing(room, target)
  local rooms = world.modules(target.module)
  if #rooms == 0 then return nil end
  local rank = 0
  for _, peer in ipairs(world.modules(room.name)) do
    if peer.index < room.index then rank = rank + 1 end
  end
  table.sort(rooms, function(a,b) return a.index < b.index end)
  target.instance = rooms[rank % #rooms + 1].index
  return target
end""")
    cycles, intervals = [], []
    for b in features:
        opts = dict(b.settings)
        callback = ""
        if b.kind == "ambient_interval":
            intervals.append((b.name, opts["low"], opts["high"], opts.get("shader"), opts.get("at"),
                              opts.get("near"), opts.get("far")))
            continue
        if "open_door" in opts:
            callback = 'handles[control.spec.open_door]:open()'
        if "playlist" in opts:
            callback = ('local tracks = control.spec.playlist\n'
                        '      local key = control.spec.id\n'
                        '      local old = r.state[key] or 0\n'
                        '      if old > 0 then r:entity(tracks[old]):run_event("stopSound", 0) end\n'
                        '      local index = (old + 1) % (#tracks + 1)\n'
                        '      r.state[key] = index\n'
                        '      if index > 0 then world.activate(r:entity(tracks[index]), player) end')
        if "radio_tracks" in opts:
            callback = ('local tracks = control.spec.radio_tracks\n'
                        '      local key = control.spec.id\n'
                        '      local snd_key = key .. "_snd"\n'
                        '      if r.state[snd_key] then r.state[snd_key]:stop(); r.state[snd_key] = nil end\n'
                        '      local old = r.state[key] or 0\n'
                        '      local index = (old + 1) % (#tracks + 1)\n'
                        '      r.state[key] = index\n'
                        '      if index > 0 and audio and audio.play_at then\n'
                        '        local t = tracks[index]\n'
                        '        local pos = r:point(control.spec.at)\n'
                        '        if pos then r.state[snd_key] = audio.play_at(t.shader, pos, {min_distance=t.near, max_distance=t.far}) end\n'
                        '      end')
        if "cycle" in opts:
            delay, period, second, first = opts.pop("cycle")
            cycles.append([b.name, delay, period, second, first, b.kind == "hazard_volume"])
        if "lift" in opts:
            callback = f'handles[{lua(opts.pop("lift"))}]:next()'
        if "toggle" in opts:
            doors = opts.pop("toggle")
            motion = opts.pop("motion")
            sounds = opts.pop("sounds")
            callback = ('r.state.off = not r.state.off\n'
                        f'      for _, id in ipairs({lua(doors)}) do handles[id]:toggle() end\n'
                        f'      handles[{lua(motion)}]:go(r.state.off and 1 or 2)\n'
                        f'      local speaker = r:entity(({lua(sounds)})[r.state.off and 1 or 2])\n'
                        '      if speaker then world.activate(speaker, player) end')
        emit(b.kind,b.name,opts,callback)
        if b.kind == "elevator" and len(features) > 0 and not any(
                f.settings.get("lift") == b.name for f in features):
            for i,point in enumerate(opts["stops"]):
                emit("interactable",f"{b.name}_call_{i}",dict(at=point,reach=120),
                     f'handles[{lua(b.name)}]:go({2-i})')
    center = (origin[0]+160,origin[1],origin[2]+24)
    emit("teleporter","travel",dict(center=center,half_extents=(40,40,48),cooldown=1,
         destination=dict(module="map-modules/"+destination,anchor=landing.origin,yaw=landing.yaw)))
    lines.append('  end,')
    if cycles or intervals:
        lines.insert(3, "local cycles = "+lua(cycles))
        lines.insert(3, "local intervals = "+lua(intervals))
        lines.extend("""  on_tick = function(room, dt)
    local now = (room.state.elapsed or 0) + dt
    room.state.elapsed = now
    if #intervals > 0 then
      local due = room.state.due or {}
      room.state.due = due
      for _, cue in ipairs(intervals) do
        local id, low, high, shader, at, near, far = cue[1], cue[2], cue[3], cue[4], cue[5], cue[6], cue[7]
        if due[id] and now >= due[id] then
          if shader and at and audio and audio.play_at then
            local pos = room:point(at)
            if pos then audio.play_at(shader, pos, {min_distance=near, max_distance=far}) end
          else
            local speaker = room:entity(id)
            if speaker then world.activate(speaker) end
          end
          due[id] = nil
        end
        if not due[id] then due[id] = now + low + math.random() * (high - low) end
      end
    end
    for _, cue in ipairs(cycles) do
      local id, delay, period, second, first, hazard = table.unpack(cue)
      for stop, offset in ipairs({first, second}) do
        local phase = now - delay - offset
        if phase >= 0 and phase % period < dt then
          local handle = room.state.controllers[id]
          if hazard then handle:set_enabled(stop == 2) else handle:go(stop) end
        end
      end
    end
  end,""".splitlines())
    lines += ['  on_enter = function(room, actor) room.state.visited = true end,',
              '  on_remove = function(room)',
              '    for k, v in pairs(room.state) do',
              '      if type(k) == "string" and k:sub(-4) == "_snd" and v and v.stop then v:stop() end',
              '    end',
              '    room.state.controllers = nil',
              '  end', '})','']
    return "\n".join(lines)
