"""Bake an immortal, view-facing emitter-space ribbon to a native FX path."""

from hashlib import sha256
import json
import math

import numpy as np

from mounts.sdk.core.decl.decltext import Node, quote, unquote, write
from mounts.doom_dark_ages.darkages import particle_model_art
from mounts.doom_dark_ages.darkages.particle_stage import rgba
from mounts.doom_dark_ages.darkages.read.presentation import items, stage_material
from mounts.doom_dark_ages.darkages.spatial_strip import _curve, _transforms
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def _sample(curve, u):
    from mounts.doom_dark_ages.darkages.particle_stage import _ease
    value = np.ones_like(u)
    for modifier in curve[1:]:
        kind, clock, a, b, *easing = modifier
        if clock != "length" or any(_ease(0., "EASE_" + e) is None for e in easing):
            raise ValueError("a camera-facing path varies outside its longitudinal coordinate")
        if kind == "ramp":
            value *= a+(b-a)*_ease(u, "EASE_" + easing[0])
        elif kind == "fade":
            for duration, progress, ease in zip((a,b), (u,1-u), easing, strict=True):
                if duration > 0:
                    t = np.clip(progress/duration,0,1)
                    value *= _ease(t, "EASE_" + ease)
        else:
            raise ValueError("unsupported camera-facing path modifier")
    return value*curve[0]


def _centres(stage, n, divisions):
    u = np.linspace(0, 1, n)
    p = np.zeros((n,3))
    for block in ("preTransform","postTransform"):
        for kind, *curves in _transforms(stage.find("parmTransform", block)):
            v = np.array([_sample(c,u) for c in curves]).T
            if kind == "offset":
                p += v
            else:
                # The simulation rotates the point by the inverse yaw, pitch and roll.
                for component, axis in enumerate((2, 1, 0)):
                    a,b=(axis+1)%3,(axis+2)%3
                    angle=np.deg2rad(-v[:,component])
                    x,y=p[:,a].copy(),p[:,b].copy()
                    p[:,a],p[:,b]=np.cos(angle)*x-np.sin(angle)*y,np.sin(angle)*x+np.cos(angle)*y
    for offset in items(stage.find("offsets","offsets")):
        if offset:
            if any(c.key not in "xyz" for c in offset.children):
                raise ValueError("camera-facing path uses another offset frame")
            p += np.array([_sample(_curve(offset.get(k),0.),u) for k in "xyz"]).T
    t=np.linspace(0,1,divisions+1)[1:,None]
    result=[p[:1]]
    for i in range(n-1):
        a,b,c,d=p[max(0,i-1)],p[i],p[i+1],p[min(n-1,i+2)]
        result.append(b+.5*t*((c-a)+t*((2*a-5*b+4*c-d)+t*(3*b-3*c+d-a))))
    return np.concatenate(result)


def _profile(stage, scale, *, finite=False):
    props,rb,noise=stage.get("systemProperties"),stage.get("ribbon"),stage.get("ribbonNoise")
    if ((not finite and props.scalar("immortal") != "true") or props.scalar("spawnMode") != '"PSPAWN_MODE_INSTANT"' or
            props.scalar("space") != '"PSPACE_TYPE_EMITTER_SPACE"' or _curve(props.get("cpuSpawnRate"),0.) != [1.] or
            rb.scalar("activationMode") != '"PRIBBON_KNOT_ACTIVATION_INSTANT"' or
            rb.scalar("orientationType") != '"PRIBBON_ORIENT_TYPE_RIBBON_TO_VIEWER"' or
            rb.scalar("shape",default='"PRIBBON_SHAPE_CROSS_SECTION"') != '"PRIBBON_SHAPE_CROSS_SECTION"' or
            int(rb.scalar("numCrossSections",default="1")) != 1 or rb.get("angleOffset") or
            stage.scalar("size","mode") != '"PSIZE_MODE_3D"' or
            stage.scalar("rendering","mode") != '"PRENDER_MODE_UNLIT"' or
            {r.key for r in stage.children} - {"estSpawnBounds","systemProperties","rendering","emissive",
                                                "offsets","ribbon","ribbonNoise","color","size","texture","parmTransform"}):
        raise ValueError("unsupported camera-facing emitter path or birth")
    n=int(rb.scalar("numKnots",default="1"))
    sub=int(rb.scalar("subDivisions",default="1")) if rb.scalar("catmullRomSmoothing")=="true" else 1
    if n<2 or sub<1:
        raise ValueError("invalid native ribbon topology")
    if 1+(n-1)*sub > 2**24-1:
        raise ValueError("the path has more distinct knots than a float table can index")
    tex=stage.find("texture","animation")
    if (not tex or tex.scalar("type") != '"PANIM_TYPE_CYLE_RATE"' or
            tex.scalar("startFrameType") != '"PSTART_FRAME_RANDOM_PER_PARTICLE"' or
            {c.key for c in tex.children} - {"type","numColumns","numRows","rate","startFrameType","startFrame","useFrameBlending"}):
        raise ValueError("unsupported camera-facing ribbon atlas clock")
    atlas=[int(tex.scalar(k,default="1")) for k in ("numColumns","numRows")]
    rate=particle_model_art._fixed(tex,"rate",default=0.)
    if min(atlas)<1 or math.prod(atlas)>256 or rate<=0:
        raise ValueError("invalid camera-facing ribbon atlas")
    if (not noise or noise.scalar("monoAmplitude") != "true" or noise.scalar("timing","mode") != '"PTIME_FRAME_RIBBON_FRACTION"' or
            {c.key for c in noise.children} - {"frequency","monoAmplitude","amplitude","timing","timeScaleLength","timeScaleNoise","octaves"}):
        raise ValueError("unsupported camera-facing ribbon noise frame")
    amplitude=noise.get("amplitude").copy() if noise.get("amplitude") else Node("amplitude",children=[])
    mods=amplitude.get("modifiers")
    dist=[row for row in items(mods) if row and row.scalar("className")=='"idParticleScalarModifierViewDistance"']
    if len(dist)>1 or (dist and {c.key for c in dist[0].get("object").children} != {"beginDistance","endDistance"}):
        raise ValueError("unsupported camera-distance noise factor")
    near,far=-2.,-1.
    if dist:
        near,far=[float(dist[0].scalar("object",k))*UNITS_PER_METRE for k in ("beginDistance","endDistance")]
        mods.children.remove(dist[0])
        remaining=[r for r in mods.children if r.key!="num"]
        mods.set("num",str(len(remaining)))
        for i,row in enumerate(remaining):
            row.key=f"item[{i}]"
    u=np.linspace(0,1,1+(n-1)*sub)
    unit=scale*UNITS_PER_METRE
    centres=_centres(stage,n,sub)*unit
    half_width=_sample(_curve(stage.find("size","size3D","size3D[0]"),1.),u)*unit*.5
    strength=_sample(_curve(amplitude,1.),u)*unit*.5
    config=[*atlas,rate,float(noise.scalar("frequency",default="1")),int(noise.scalar("octaves",default="1")),
            float(noise.scalar("timeScaleLength",default="0")),float(noise.scalar("timeScaleNoise",default="0")),near,far]
    path = dict(x=centres[:,0].tolist(),y=centres[:,1].tolist(),z=centres[:,2].tolist(),
                width=half_width.tolist(),amplitude=strength.tolist(),config=config)
    opacity_curve = _curve(stage.find("color","opacity"), 1.)
    if len(opacity_curve) > 1:
        path["opacity"] = _sample([1., *opacity_curve[1:]], u).tolist()
    return path


_TIME_EASINGS = ("LINEAR", "IN_QUAD", "OUT_QUAD", "IN_CUBIC", "OUT_CUBIC", "IN_SINE", "OUT_SINE",
                 "IN_EXPO", "OUT_EXPO", "IN_QUART", "OUT_QUART", "IN_QUINT", "OUT_QUINT", "IN_OUT_CUBIC",
                 "IN_OUT_SMOOTH_STEP", "IN_OUT_SMOOTHER_STEP", "IN_OUT_SMOOTHEST_STEP", "IN_BOUNCE")


def _separate_time(node, life):
    if node is None:
        return []
    modifiers = node.get("modifiers")
    retained = []
    factors = []
    for entry in items(modifiers):
        if not entry:
            continue
        obj = entry.get("object") or Node("", children=[])
        if obj.scalar("functionOf") == '"FUNCTION_OF_RIBBON_FRACTION"':
            retained.append(entry)
            continue
        kind = unquote(entry.scalar("className"))
        if kind == "idParticleScalarModifierEmitterTime":
            start,end = [float(obj.scalar(k, default=d)) for k,d in (("beginTime","0"),("endTime","1"))]
            low, high = [float(obj.scalar(k,default=d)) for k,d in (("minValue","0"),("maxValue","1"))]
        elif kind == "idParticleScalarModifierLinearRamp" and obj.scalar("functionOf") in (None, '"FUNCTION_OF_PARTICLE_LIFE_FRACTION"'):
            start,end = 0.,life
            low, high = [float(obj.scalar(k,default=d)) for k,d in (("initialValue","0"),("finalValue","1"))]
        else:
            raise ValueError("unsupported camera-facing ribbon age modifier " + kind)
        easing = unquote(obj.scalar("easing",default='"EASE_LINEAR"')).removeprefix("EASE_")
        if easing not in _TIME_EASINGS or end < start:
            raise ValueError("unsupported camera-facing ribbon age easing or interval")
        factors.append((start,end,low,high,_TIME_EASINGS.index(easing)))
    if modifiers:
        modifiers.children = []
        modifiers.set("num",str(len(retained)))
        for i, row in enumerate(retained):
            row.key = f"item[{i}]"
            modifiers.children.append(row)
    return factors


def _atlas_flip(stage):
    flip = 0
    for i, axis in enumerate("uv"):
        value = stage.scalar("texture", axis, "flip")
        if value:
            if value != '"PTEXTURE_FLIP_RANDOM"':
                raise ValueError("unsupported view path texture flip")
            flip |= 1 << i
    if stage.scalar("texture", "rotation") == '"PTEXTURE_ROTATE_90_CW"':
        flip = ((flip & 1) << 1) | (flip >> 1)
    return flip


def _finite(stage, scale):
    prepared = stage.copy()
    props = prepared.get("systemProperties")
    if (props.scalar("cycles") != "1" or props.get("timeOffset") or
        prepared.scalar("size","mode") not in (None,'"PSIZE_MODE_2D"')):
        raise ValueError("unsupported camera-facing ribbon birth schedule")
    life = particle_model_art._fixed(props,"lifeTime")
    if life <= 0:
        raise ValueError("invalid camera-facing ribbon lifetime")
    evolution = None
    for name in ("preTransform","postTransform"):
        for op in items(prepared.find("parmTransform",name)):
            if not op or op.scalar("type") != '"PPARM_TRANSFORM_TYPE_OFFSET"':
                raise ValueError("a finite view path has a changing local rotation")
            for coordinate in "xyz":
                if channel := op.get(coordinate+"0"):
                    gain = _separate_time(channel,life)
                    if evolution is None:
                        evolution = gain
                    elif gain != evolution:
                        raise ValueError("finite view path axes use independent motion clocks")
    pivot = np.zeros(3)
    for row in items(prepared.find("offsets","offsets")):
        for j, k in enumerate("xyz"):
            if row:
                pivot[j] += particle_model_art._fixed(row,k,default=0.) * scale * UNITS_PER_METRE
    size = prepared.get("size")
    diameter = size.remove("size")
    width = _separate_time(diameter,life)
    size.set("mode",'"PSIZE_MODE_3D"')
    if diameter:
        diameter.key = "size3D[0]"
        axes = size.ensure("size3D")
        axes.remove(diameter.key)
        axes.children.append(diameter)
    gain_node = prepared.find("emissive","scale")
    gain = _separate_time(gain_node,life)
    base_gain = float(gain_node.scalar("baseValue",default="1")) if gain_node else 1.
    opacity_node = prepared.find("color","opacity")
    opacity = _separate_time(opacity_node,life)
    base_opacity = float(opacity_node.scalar("baseValue",default="1")) if opacity_node else 1.
    maximum = base_gain * math.prod(max(abs(lo),abs(hi)) for _,_,lo,hi,_ in gain)
    maximum = max(1., maximum)
    peak_alpha = max(1., base_opacity * math.prod(max(abs(lo),abs(hi)) for _,_,lo,hi,_ in opacity))
    flip = _atlas_flip(prepared)
    path = _profile(prepared,scale,finite=True)
    def program(base, factors):
        return [base,len(factors),*(v for factor in factors for v in factor)]
    timeline = dict(motion=[life,*pivot,flip],growth=program(1.,evolution or []), diameter=program(1.,width),
                    gain=program(base_gain/maximum,gain),alpha=program(base_opacity/peak_alpha,opacity),
                    opacity_peak=peak_alpha)
    return path, timeline, maximum


def _segments(data, identity):
    size = len(data["x"])
    if size <= 128:
        yield data
        return
    # Two neighbors on either side preserve the noisy centre and its camera-facing tangent at a seam.
    first = 0
    while first < size - 1:
        last = min(first + 123, size - 1)
        left, right = max(0, first - 2), min(size, last + 3)
        piece = {key: values[left:right] for key, values in data.items() if key != "config"}
        piece["config"] = [*data["config"], right-left, size, left, first-left, right-last-1, int(identity[:4], 16)]
        yield piece
        first = last


def _write_segment(folder, data, stem, material, timeline, flags, camera, angle):
    from mounts.doom_dark_ages.darkages.particles import _store
    table_refs={}
    channels = dict(data)
    if len(data["x"]) > 64:
        # Each native declaration stores 64 keys. One strip can consume two tables per channel.
        split = (len(data["x"]) + 1) // 2
        config = data["config"]
        channels = {"config": [*config, len(data["x"])] if len(config) == 9 else config}
        for channel, samples in data.items():
            if channel != "config":
                channels[channel], channels[channel + "2"] = samples[:split], samples[split:]
    if timeline or flags or angle != 1.:
        config = channels["config"]
        if len(config) < 15:
            length = len(data["x"])
            config = [*config[:9],length,length,0,0,0,0]
        channels["config"] = [*config, 2 if timeline else 0, *([flags] if flags else [])]
        if angle != 1.:
            channels["config"] = [*config, 2 if timeline else 0, flags, angle]
    if camera:
        channels["camera"] = camera
    if timeline:
        channels["motion"] = timeline["motion"]
        channels["radiance"] = timeline["radiance"]
        for key in ("growth","diameter","gain","alpha"):
            law = timeline[key]
            channels[key] = law[:62]
            for index, offset in enumerate(range(62,len(law),60),2):
                channels[key+str(index)] = law[offset:offset+60]
    for channel, samples in channels.items():
        ref="decls/table/"+stem+"_"+channel
        low,high=min(samples),max(samples)
        points=", ".join(f"{i/(len(samples)-1):.9g}:{(v-low)/(high-low) if high!=low else 0:.9g}" for i,v in enumerate(samples))
        _store(folder,ref+".decl",f"{{ clamp min {low:.9g} max {high:.9g} left 0 right 1 {{ {points} }} }}\n")
        table_refs[channel]=ref
    # The material registers every table on each rendering client.
    native=(folder/(material+".decl")).read_text(encoding="utf-8")
    use="temp3\t"+" + ".join(ref+"[0]" for ref in table_refs.values())+"\n"
    material="materials/"+stem
    _store(folder,material+".decl",native.replace("type\tribbon\n","type\tribbon\n"+use,1))
    decl=Node("",children=[])
    ed=decl.ensure("edit")
    ed.set("material",quote(material))
    ed.set("duration","100")
    ed.set("minNodeDistance","0")
    ed.set("nodeSubdivision","0")
    ed.set("viewOriented","true")
    ed.ensure("helix").set("radius","-84006")
    for k in "xyzw": ed.ensure("color").set(k,"1")
    ref="decls/ribbon/"+stem
    _store(folder,ref+".decl",write(decl))
    return ref, material, list(table_refs.values())


def emit(catalog, folder, stage, scale):
    finite = stage.scalar("systemProperties","immortal") != "true"
    if finite:
        data,timeline,gain=_finite(stage,scale)
    else:
        data,timeline,gain=_profile(stage,scale),None,particle_model_art._fixed(stage,"emissive","scale")
    opacity = timeline["opacity_peak"] if timeline else float(stage.scalar("color","opacity","baseValue",default="1"))
    if "opacity" in data:
        spatial_peak = max(1., max(data["opacity"]))
        data["opacity"] = [v/spatial_peak for v in data["opacity"]]
        opacity *= spatial_peak
    material,image,source,_=particle_model_art._material(catalog,folder,stage_material(stage),stage,"",
                                                          strip_atlas=data["config"][:2],strip_gain=gain,opacity_peak=opacity)
    blend = particle_model_art.blends_strip_frames(stage, data["config"][:2])
    flip = _atlas_flip(stage)
    # The source clockwise opcode swaps axes and flips both. The target clockwise sample already flips one.
    reverse_u = blend and stage.scalar("texture", "rotation") == '"PTEXTURE_ROTATE_90_CW"'
    flags = int(blend) | (flip << 1) | (int(reverse_u) << 3)
    if "opacity" in data:
        flags |= 64
    if timeline:
        emission = rgba(stage.find("emissive", "color", "initialColor"))[:3]
        intensity = float(stage.scalar("systemProperties", "emissive", default="1")) * gain
        timeline["radiance"] = [*(emission * intensity), 1 if stage.scalar("rendering", "useLightAtlas") == "true" else 2]
        flags |= 32
    camera = None
    distance = float(stage.scalar("rendering", "cameraOffset", default="0"))
    if distance:
        offsets = [row for row in items(stage.find("offsets", "offsets")) if row]
        pivot = [sum(particle_model_art._fixed(row, k, default=0.) for row in offsets) for k in "xyz"]
        # Dark Ages shifts the whole particle before expanding its ribbon. Only the local pivot scales with its owner.
        camera = [*(v * scale * UNITS_PER_METRE for v in pivot), distance * UNITS_PER_METRE]
        flags |= 16
    key = [data, material, timeline, flags]
    if camera:
        key.append(camera)
    angle = float(stage.scalar("rendering", "viewAngleFade", default="1"))
    if not 0 <= angle <= 1:
        raise ValueError("camera-facing ribbon viewAngleFade is outside the source zero-to-one range")
    if angle != 1.:
        key.append(angle)
    identity=sha256(json.dumps(key,sort_keys=True).encode()).hexdigest()[:16]
    refs, materials, tables = [], [], []
    for index, segment in enumerate(_segments(data, identity)):
        suffix = "_" + str(index) if len(data["x"]) > 128 else ""
        ref, mat, used = _write_segment(folder, segment, "presentation/view_path_"+identity+suffix, material, timeline,
                                        flags, camera, angle)
        refs.append(ref)
        materials.append(mat)
        tables.extend(used)
    return refs, {"status":"native-ribbon","declaration":refs[0],"declarations":refs,"target_material":materials[0],"target_image":image,
                 "source_image":source,"target_tables":tables,"samples":len(data["x"]),
                 "atlas":data["config"][:3],"frame_blending":blend,"octaves":data["config"][4],"life":timeline["motion"][0] if finite else None,"source_controls":{
                     "shading":"The host applies its depth and HDR transfer.",
                     "noise":"Independent seeded noise for each native ribbon. Random draw order and float precision differ."}}
