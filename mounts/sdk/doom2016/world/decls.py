"""Generate editor cards and escaped module records in the native brace grammar."""
import json
import math
import numpy as np

from mounts.sdk.core.world_geometry import quad
from . import collision, graphics


def _record(fields, depth=0):
    indent = "\t"*depth
    lines = ["{"]
    for key,value in fields.items():
        if isinstance(value, dict):
            rhs = _record(value,depth+1)
        elif isinstance(value, (int,float,np.number)) and not isinstance(value,bool):
            if not math.isfinite(value):
                raise ValueError(f"Invalid {key}")
            rhs = format(value,".10g")+";"
        else:
            rhs = ("NULL" if value is None else json.dumps(value))+";"
        lines.append(indent+"\t"+key+" = "+rhs)
    lines.append(indent+"}")
    return "\n".join(lines)


def _list(rows):
    rows = list(rows)
    return {"num":len(rows), **{f"item[{i}]":row for i,row in enumerate(rows)}}


def _v(point, keys="xyz"):
    return dict(zip(keys, point, strict=True))


def _matrix(basis):
    return dict(mat={f"mat[{i}]":_v(v) for i,v in enumerate(basis)})


def _bounds(b):
    return {"b":{"b[0]":_v(b[:3]), "b[1]":_v(b[3:])}}


def _env_decl(fog):
    r, g, b = fog.color
    height_lines = (
        "\t\theightfogStart\t\t\t0\n"
        "\t\theightfogEnd\t\t\t1\n"
        "\t\theightfogScale\t\t\t0.000000\n"
    )
    if fog.max_opacity > 0.0 and fog.density > 0.0:
        height_lines = (
            f"\t\tfogLightOppositeColor\t\t\t{{ {r:.6f}, {g:.6f}, {b:.6f}, 1.0 }}\n"
            f"\t\tfogLightInscatterColor\t\t\t{{ {r:.6f}, {g:.6f}, {b:.6f}, 1.0 }}\n"
            "\t\tfogLightInscatterIntensity\t\t\t1.0\n"
            f"\t\theightfogStart\t\t\t{fog.height_start:.1f}\n"
            f"\t\tfogStartDistance\t\t\t{fog.start:.1f}\n"
            "\t\tfogTerminatorAngle\t\t\t50.0\n"
            f"\t\tfogDensity\t\t\t{fog.density:.6f}\n"
            f"\t\tfogMaxOpacity\t\t\t{fog.max_opacity:.3f}\n"
            f"\t\tfogHeightFalloff\t\t\t{fog.height_falloff * 52.5:.6f}\n"
        )
    return (
        "{\n"
        "\tinherit {\n"
        "\t\tdefault\n"
        "\t}\n"
        "\trenderParms {\n"
        "\t\tenvBlendTime\t\t\t0.5\n"
        f"\t\tfogColor\t\t\t{{ {r:.6f}, {g:.6f}, {b:.6f} }}\n"
        f"\t\tfogScale\t\t\t{fog.scale:.6f}\n"
        f"\t\tfogStart\t\t\t{fog.start:.1f}\n"
        f"\t\tfogEnd\t\t\t{fog.end:.1f}\n"
        + height_lines +
        "\t\tmaxViewDistance\t\t\t60000\n"
        "\t\ttransparencyLightMult\t\t\t0.150\n"
        "\t\tflaresMult\t\t\t0.150\n"
        "\t\tfogVolumeMult\t\t\t0.150\n"
        "\t\tparticleMult\t\t\t0.150\n"
        "\t\tdecalMult\t\t\t0.150\n"
        "\t\tautoExposureMax\t\t\t16.000\n"
        "\t\tautoExposureMin\t\t\t1.000\n"
        "\t}\n"
        "}\n"
    )


def _entities(ctx, scene, names):
    key = ctx.key
    prefix = f"maps/modules/mods/{ctx.salt}/{key}/"
    rows = []
    def add(name,parent,origin=None,**edit):
        if origin is not None:
            edit["spawnPosition"] = _v(origin)
        rows.append(dict(name=name,text=_record(dict(inherit=parent,edit=edit)),
                         displayName="",customIcon=None,layerMask=1,restrictionMask=0,
                         uniqueId=len(rows)+1,pinned=False,isMegaModel=False))
    add("world","worldspawn")
    for light in scene.lights:
        spot = light.projection
        extra = dict(spotLight={k:_v(v) for k,v in zip(("lightTarget","lightRight","lightUp"),spot)}) if spot else {}
        if light.intensity != 1.0:
            extra["lightIntensity"] = light.intensity
        if light.material:
            extra["lightMaterial"] = light.material
        if light.shadows:
            extra["maxShadowVisibleRange"] = 1400.0
        add(light.name, "snapmaps/light/dynamic_spot" if spot else "snapmaps/light/dynamic_point",
            light.origin, lightType="LIGHT_SPOT" if spot else "LIGHT_POINT",
            lightRadius=_v(light.radius),lightCenter=_v(light.center),lightColor=_v(light.color,"rgb"),
            spawnOrientation=_matrix(light.basis),staticLight=False,castShadows=light.shadows,**extra)
    for p in scene.probes:
        add(p.name,"light/probe",p.origin,lightType="LIGHT_PROBE",lightRadius=_v(p.radius),lightCenter=_v(p.center))
    for s in scene.speakers:
        add(s.name,"speaker",s.origin,soundShader=s.shader,waitForTrigger=s.triggered,
            parms=dict(minDistance=s.near,maxDistance=s.far,volume=dict(min=s.volume,max=s.volume)))
    for em in scene.emitters:
        add(em.name,"snapmaps/func/snap_emitter",em.origin,spawnOrientation=_matrix(em.basis),
            renderModelInfo=dict(noShadows=True),particleSystem=em.particle)
    for i,(point,env,gun) in enumerate(scene.acoustics.environments):
        add(f"reverb_{i}","info/soundenv",point,environment=env,gunEnvironment=gun)
    for i,(point,env) in enumerate(scene.evidence.get("zones",())):
        add(f"zone_{i}","envarea",point,envEffectsDecl=env)
    for i,bounds in enumerate(scene.collision.flight):
        name = f"volume_flight_{i}"
        center = np.array(bounds).reshape(2,3).mean(0)
        ctx.write(f"map-modules/{key}/{name}.bcm",collision.box(tuple(bounds-np.tile(center,2))))
        add(name,"volume/flight",center,renderModelInfo=dict(model=prefix+name),
            clipModelInfo=dict(clipModelName=prefix+name))
    for m in scene.models:
        if m.reference:
            add(m.name,"snapmaps/func/snap_dynamic_nonsolid",m.origin,spawnOrientation=_matrix(m.basis),
                renderModelInfo=dict(model=m.reference,scale=_v(m.scale)),clipModelInfo=dict(type="CLIPMODEL_NONE"))
        else:
            if not m.surfaces or m.clip is None:
                raise ValueError(f"Missing physical mover surfaces for {m.name}")
            ctx.write(f"meshes/{key}/{m.name}.bmodel",graphics.model(m.surfaces,names,scene.looks,scene,origin=m.origin))
            ctx.write(f"map-modules/{key}/{m.name}.bcm",collision.encode(m.clip))
            add(m.name,"func/mover",m.origin,renderModelInfo=dict(model=f"mods/{ctx.salt}/{key}/{m.name}.lwo"),
                clipModelInfo=dict(type="CLIPMODEL_CUSTOM",clipModelName=prefix+m.name),
                noPush=False,synchronized=True)
    if len({r["name"] for r in rows}) != len(rows):
        raise ValueError(f"Duplicate local entity in {key}")
    return rows


def write(ctx, scene, names):
    key, b = ctx.key, scene.frame.bounds
    env_name = scene.environment or None
    if env_name is None and scene.fog is not None:
        env_name = f"environments/{key}"
        ctx.write(f"{env_name}.decl", _env_decl(scene.fog))
    module = dict(name=f"modules/mods/{ctx.salt}/{key}.map", bounds=_bounds(b),comments="",
                  portals=_list(dict(bounds=_bounds(p.bounds),dir="PORTAL_DIR_POS_X") for p in scene.portals),
                  layerMask=1,restrictionMask=0,entities=_list(_entities(ctx,scene,names)),
                  floorDiff=0, environment=env_name,navClipPolytopes=_list([]),navModelInfo=_list([]))
    ctx.write(f"map-modules/{key}.decl",_record(dict(edit=dict(module=module)))+"\n")
    z = float(scene.anchors[0].origin[2])
    z = float(scene.collision.floors[np.argmin(abs(scene.collision.floors[:,:,2].mean(1)-z)),0,2])
    corners = [(b[i],b[j],z) for i,j in ((0,1),(3,1),(3,4),(0,4))]
    floor = quad("_default",corners,(0,0,1))
    outline = f"{key}_walls_floor.bmodel"
    ctx.write(f"map-modules/{key}/{outline}",graphics.model([floor],{}))
    walls, wall_quads = [], []
    for i,normal in enumerate(((0,1,0),(-1,0,0),(0,-1,0),(1,0,0))):
        c0, c1 = corners[i], corners[(i+1)%4]
        wq = quad("_default",[(c0[0],c0[1],b[2]),(c1[0],c1[1],b[2]),(c1[0],c1[1],b[5]),(c0[0],c0[1],b[5])],normal)
        ctx.write(f"map-modules/{key}/{key}_wall_{i}.bmodel",graphics.model([wq],{}))
        wall_quads.append(wq)
        edge = {f"vert{j}":_v((*corners[(i+j)%4],b[5]-b[2]),"xyzw") for j in (0,1)}
        walls.append(dict(edge=edge,normal=_v(normal)))
    ctx.write(f"map-modules/{key}/{key}_single_surface_walls.bmodel",graphics.model(wall_quads,{}))
    card = dict(moduleType="MODULE_TYPE_C", previewImage="textures/guis/snapmaps/module_icons/hell/ind_totally_blank_room_4x",
                displayName="#str_room_"+key,displayDescriptionTag="#str_about_"+key,
                theme="#str_snap_module_theme_industrial",function="#str_snap_module_category_function_arena",
                sizeCategory="#str_snap_module_category_size_large",motif="#str_snap_module_category_motif_none",
                floors=_list([dict(floorModel=f"maps/modules/mods/{ctx.salt}/{key}/{outline}",floorHeight=z)]),
                walls=_list(walls),moduleStatus="MODULE_STATUS_BETA",deliverableCategory="industrial CC",
                memoryLimitsInfo=dict(renderMemoryKB=math.ceil(ctx.files[ctx.palette]["size"]/1024),
                                      collisionMemoryKB=math.ceil(ctx.files[f"map-modules/{key}/_combo/world.bcm"]["size"]/1024)))
    if scene.portals:
        card["portalInfoDefault"] = dict(frameDecl="doors/industrial_frame", minimalFrameDecl="doors/industrial_frame_nodoor",
                                         allowedCaps="industrial")
    ctx.write(f"decls/snapmoduleinfo/{key}.decl", _record(dict(edit=card))+"\n")
