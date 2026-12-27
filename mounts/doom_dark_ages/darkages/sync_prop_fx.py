"""Resolve a cast prop's frame events against its mounted logic FX graphs."""

from hashlib import sha256
import json
import math
import struct

from farmhash import Fingerprint64

from mounts.sdk.core.decl.decltext import Node, unquote, write
from mounts.doom_dark_ages.darkages import particles
from mounts.doom_dark_ages.darkages.read import fxdispatch as fx, logicfx as lx
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.sdk.doom2016.anim.vocab import enum_names


def _node():
    return Node("", children=[])


def _fields(g, n):
    return lx._field(g.nodes[n], "model", "object")


def _float(raw, default=0):
    return struct.unpack("<f", raw)[0] if raw else default


def _rgba(raw, default):
    return [_float(lx._field(raw,k), d) for k,d in zip("rgba",default)] if raw else default


def _params(g, node):
    return [g.refs[lx._field(row, "decl")][1] for row in lx._rows(_fields(g,node), "renderParms")]


def _out(g, node, pin, kind, dest):
    return [n for n,p in g.outgoing(node,pin) if p == dest and g.kind(n) == fx._class(kind)]


def _receiver(g, row):
    return [n for n in g.nodes if g.kind(n)==fx._class("CustomEventReceive_v3")
            and fx._number(_fields(g,n), "event", "id") == row["id"]
            and g.refs.get(lx._field(_fields(g,n),"event","decl","value"))==("logicLibrary",row["library"])]


def _event_parms(catalog, row):
    lib = lx._edit(catalog,catalog.find("logicLibrary",row["library"]))
    ev = next(e for e in lx._rows(lib,"events") if fx._number(e,"id")==row["id"])
    out = {}
    for p in lx._rows(ev,"parameters"):
        key = fx._string(lx._field(p,"name"))
        out[fx._number(p,"id") & ~7] = (key, lx._field(p,"model","object","value"), row.get("properties",{}).get(key))
    return out


def _heat(g, receiver, parameters):
    rise = _out(g, receiver, 5, "EasingAnimate", 5)
    if len(rise)!=1:
        return None
    r = rise[0]
    delay = _out(g, r, 4, "Delay", 0)
    fall = _out(g, delay[0], 2, "EasingAnimate", 5) if len(delay)==1 else []
    if len(fall)!=1:
        return None
    f = fall[0]
    def param(node, pin, scalar):
        src, = g.incoming(node,pin)
        if src[0]!=receiver:
            raise ValueError("A material ramp uses a dynamic input")
        _, raw, supplied = parameters[src[1]]
        return float(supplied) if supplied is not None else (_float(raw) if scalar else int.from_bytes(raw,"little"))
    for n, source_pin in ((r, 1), (f, 0)):
        write_parm = _out(g,n,2,"RenderModelSetRenderParm",0)
        lerp = _out(g,n,3,"LerpFloat",2)
        if len(write_parm)!=1 or _params(g,write_parm[0])!=["gunglow"] or len(lerp)!=1:
            return None
        if g.incoming(write_parm[0],3)!=[(lerp[0],3)]:
            return None
        if fx._number(_fields(g,n),"easing")!=Fingerprint64(b"EASE_IN_SINE"):
            return None
        peak = param(lerp[0],source_pin,True)
    initial = [n for n in g.nodes if g.kind(n)==fx._class("RenderModelSetRenderParm")
               and _params(g,n)==["color2","color3"] and
               any(g.kind(src)==fx._class("Begin") for src,_ in g.incoming(n,0))]
    if len(initial)!=1:
        return None
    colors=[_rgba(fx._pin(g.nodes[initial[0]],i),[0,0,0,1]) for i in (3,4)]
    return {"rise":param(r,1,False)/1000, "hold":param(delay[0],1,False)/1000,
            "fall":param(f,1,False)/1000, "peak":peak, "colours":colors, "ease":"EASE_IN_SINE"}


def _selected(g, root, parms):
    for switch in _out(g,root,5,"Switch",1):
        links=g.incoming(switch,2)
        if len(links)!=1 or links[0][0]!=root or links[0][1] not in parms:
            continue
        _, default, supplied = parms[links[0][1]]
        ident=int(supplied["valueId"]["value"]) if supplied else fx._number(default,"valueId","value")
        for case in lx._rows(_fields(g,switch),"cases"):
            if fx._number(case,"value","object","value","valueId","value")==ident:
                yield from g.outgoing(switch,(fx._number(case,"id") << 2 | 3) & 0xffffffff)


def _heat_rows(heat, condition):
    # Frame commands run at the source animation's 30 Hz. Sample each eased interval at least twice that rate.
    duration = heat["rise"]+heat["hold"]+heat["fall"]
    a,b=heat["colours"]
    rows=[]
    def brightness(t):
        if t<heat["rise"]:
            x=1-math.cos(math.pi*.5*t/heat["rise"])
        elif t<heat["rise"]+heat["hold"]:
            x=1
        else:
            x=math.cos(math.pi*.5*min(1,(t-heat["rise"]-heat["hold"])/max(heat["fall"],1e-9)))
        return min(1,max(0,x*heat["peak"]))
    # Each sample owns one interval. Ending the previous render-parm action may restore its starting value.
    knots=sorted({0., duration, heat["rise"], heat["rise"]+heat["hold"],
                 *(i/60 for i in range(1,math.ceil(duration*60)) if i/60<heat["rise"] or i/60>duration-heat["fall"])})
    for i,(t,end) in enumerate(zip(knots,knots[1:])):
        v=brightness(t)
        row=_node()
        row.set("name",json.dumps(f"heat_{i}"))
        row.set("type",'"FX_RENDERPARM"')
        row.ensure("renderParmParms").set("declRenderParm",'"color2"')
        row.set("duration",str(end-t))
        row.set("restart","true")
        row.ensure("startCondition").set("num","1")
        row.get("startCondition").set("item[0]",json.dumps(condition))
        for k in "xy":
            row.ensure("delay").set(k,str(t))
        for k, lo, hi in zip("xyz",a[:3],b[:3]):
            row.ensure("color").set(k,f"{v*(lo+(hi-lo)*v):.8g}")
        row.get("color").set("w","1")
        rows.append(row)
    return rows


def convert(catalog, folder, source, by_clip, tracks):
    graphs = {unquote(it.scalar("decl")):fx.Graph.read(catalog,unquote(it.scalar("decl")))
              for it in items(source.get("logicFXList")) if it.scalar("enabled",default="true")=="true"}
    rows, receipt, events, slots, heat_masks = [], [], {}, {}, False
    compiled = {}
    stops = []
    def dispatch(ident, name, slot):
        commands = events.setdefault(ident, [])
        command = (name, [("fxCondition_t", slot)])
        if command not in commands:
            commands.append(command)
    conditions = sorted(n for n in enum_names() if n.startswith("FX_CINEMATIC_"))
    def reserve(key):
        if key not in slots:
            if not conditions:
                raise ValueError("Execution prop exceeds the available FX conditions")
            slots[key]=conditions.pop()
        return slots[key]
    for clip in tracks:
        for event in by_clip.get(clip,()):
            if not event["enabled"] or "logic" not in event:
                continue
            logic=event["logic"]
            for graph,g in graphs.items():
                roots=_receiver(g,logic)
                if not roots:
                    continue
                parms=_event_parms(catalog,logic)
                for root in roots:
                    heat=_heat(g,root,parms)
                    if heat:
                        key=("heat",json.dumps(heat,sort_keys=True))
                        fresh=key not in slots
                        slot=reserve(key)
                        if fresh:
                            rows.extend(_heat_rows(heat,slot))
                        dispatch(event["id"], "ae_startFX", slot)
                        receipt.append({"clip":clip,"frame":event["frame"],"operation":"heat","curve":heat,"condition":slot})
                        heat_masks=True
                    for n,pin in _selected(g,root,parms):
                        stop = g.kind(n)==fx._class("StopFX") and pin==0
                        if stop:
                            sources = [(s,p) for s,p in g.incoming(n,2) if g.kind(s)==fx._class("SpawnParticle_v2")]
                            if len(sources)!=1:
                                continue
                            n = sources[0][0]
                        elif g.kind(n)!=fx._class("SpawnParticle_v2") or pin!=64:
                            continue
                        tag_input=g.incoming(n,6)
                        tags=g.tags(*tag_input[0]) if len(tag_input)==1 else []
                        part=g.refs.get(fx._pin(g.nodes[n],66))
                        if not tags or not part or part[0]!="particle":
                            continue
                        key=(graph,n)
                        if stop:
                            stops.append((event["id"], key, clip, event["frame"], part[1]))
                            continue
                        if key not in compiled:
                            native=[]
                            held = any(src == n and dst_pin == 2 and g.kind(dst) == fx._class("StopFX")
                                       for src, _, dst, dst_pin in g.links)
                            tint=_rgba(fx._pin(g.nodes[n],69),[0,0,0,1]) if fx._pin(g.nodes[n],69) else [1,1,1,1]
                            stages=particles._particle(catalog,folder,part[1],held,1,native,instance_color=tint)
                            slot=reserve(key) if native else None
                            compiled[key] = slot
                            for original in native:
                                for tag in tags:
                                    row=original.copy()
                                    row.set("originType",'"FX_ORG_TRACK_POS"')
                                    row.set("rotationType",'"FX_ROT_TRACK_AXIS"')
                                    row.ensure("tagNames").set("num","1")
                                    row.get("tagNames").set("item[0]",json.dumps(tag))
                                    row.ensure("startCondition").set("item[0]",json.dumps(slot))
                                    row.remove("stopCondition")
                                    if held:
                                        row.ensure("stopCondition").set("num","1")
                                        row.get("stopCondition").set("item[0]",json.dumps(slot))
                                    rows.append(row)
                            receipt.append({"source_node":key,"particle":part[1],"tags":tags,"tint":tint,
                                            "held":held,"native_rows":len(native)*len(tags),"stages":stages})
                        slot = compiled[key]
                        if slot is not None:
                            dispatch(event["id"], "ae_startFX", slot)
                        receipt.append({"clip":clip,"frame":event["frame"],"operation":"start",
                                        "particle":part[1],"condition":slot})
    for ident, key, clip, frame, particle in stops:
        slot = compiled.get(key)
        if slot is not None:
            dispatch(ident, "ae_stopFX", slot)
        receipt.append({"clip":clip,"frame":frame,"operation":"stop","particle":particle,"condition":slot})
    if not rows:
        return {"prop_effects":receipt} if receipt else {}
    effect=_node()
    table=effect.ensure("edit").ensure("editEvents")
    table.set("num",str(len(rows)))
    for i,r in enumerate(rows):
        r.key=f"item[{i}]"
        table.children.append(r)
    body=write(effect)
    ref="effects/sync/prop_"+sha256(body.encode()).hexdigest()[:16]
    particles._store(folder,ref+".decl",body)
    return {"event_commands":{key:values[0] if len(values)==1 else values for key,values in events.items()},
            "entity_values":{"fxDecl":ref},"prop_effects":receipt,"heat_masks":heat_masks}
