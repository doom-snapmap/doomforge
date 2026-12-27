"""Emit a finite emitter-space mesh with its per-instance scale and flipbook."""

from hashlib import sha256
import struct

from mounts.sdk.core.decl.decltext import Node, quote, unquote, write
from mounts.doom_dark_ages.darkages import particle_model_art
from mounts.doom_dark_ages.darkages.read.presentation import items, stage_material
from mounts.doom_dark_ages.darkages.spatial_strip import _curve
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def emit(catalog, folder, stage, scale):
    props = stage.get("systemProperties")
    static = unquote(props.scalar("staticData"))
    source = catalog.find("staticParticleModel", static)
    if (source is None or source.entry.resource_version != 4 or
            props.scalar("spawnMode") != '"PSPAWN_MODE_INSTANT"' or props.scalar("cycles") != "1" or
            props.scalar("alignment") != '"PALIGN_TYPE_EMITTER"' or props.scalar("space") != '"PSPACE_TYPE_EMITTER_SPACE"' or
            stage.scalar("rendering","mode") != '"PRENDER_MODE_UNLIT"' or stage.scalar("size","mode") != '"PSIZE_MODE_3D"' or
            _curve(props.get("cpuSpawnRate"),0.) != [1.] or
            {n.key for n in stage.children} - {"geometryBoundsFactor","estSpawnBounds","systemProperties","rendering",
                                              "emissive","offsets","color","rotation","size","texture"}):
        raise ValueError("unsupported emitter-space mesh birth or motion")
    rotation = stage.get("rotation")
    if rotation.scalar("type") != '"PROT_TYPE_EULER"' or {c.key for c in rotation.children} - {"type","pitch","yaw","roll"}:
        raise ValueError("unsupported emitter-space mesh rotation")
    axes = [_curve(stage.find("size","size3D",f"size3D[{i}]"),1.) for i in range(3)]
    offset = [0.]*3
    for row in items(stage.find("offsets","offsets")):
        if not row or {n.key for n in row.children} - set("xyz"):
            raise ValueError("unsupported emitter-space mesh offset")
        for i, k in enumerate("xyz"):
            offset[i] += particle_model_art._fixed(row,k,default=0.)
    tex = stage.get("texture")
    anim = tex.get("animation")
    if tex.get("rotation") or (anim and {n.key for n in anim.children} -
            {"numColumns","numRows","type","rate","startFrameType","useFrameBlending"}):
        raise ValueError("unsupported emitter-space mesh atlas")
    for which in ("u","v"):
        if (axis:=tex.get(which)) and any(n.key!="flip" or n.value!='"PTEXTURE_FLIP_RANDOM"' for n in axis.children):
            raise ValueError("unsupported emitter-space mesh UV transform")
    cols, rows = [int(anim.scalar(n,default="1")) if anim else 1 for n in ("numColumns","numRows")]
    life = particle_model_art._fixed(props,"lifeTime")
    mode = anim.scalar("type",default='"PANIM_TYPE_SINGLE_CYCLE"') if anim else ""
    if not (life>0 and cols>0 and rows>0) or (anim and mode not in ('"PANIM_TYPE_SINGLE_CYCLE"','"PANIM_TYPE_CYLE_RATE"')):
        raise ValueError("unsupported emitter-space mesh atlas clock")
    rate = particle_model_art._fixed(anim,"rate",default=0.) if mode=='"PANIM_TYPE_CYLE_RATE"' else cols*rows/life
    start = anim.scalar("startFrameType") if anim else None
    if start not in (None,'"PSTART_FRAME_RANDOM_PER_PARTICLE"'):
        raise ValueError("unsupported emitter-space mesh start frame")
    raw = catalog.body(source)
    model, triangles = particle_model_art._geometry(raw)
    model_name = "meshes/presentation/model_"+sha256(model).hexdigest()[:16]
    gain = particle_model_art._fixed(stage,"emissive","scale")*particle_model_art._fixed(stage,"color","overbright")
    material, image, source_image, _ = particle_model_art._material(catalog,folder,stage_material(stage),stage,"",
                                    strip_atlas=[cols,rows],strip_gain=particle_model_art._fixed(stage,"emissive","scale"),instance_mesh=True)
    particle_model_art._write(folder,model_name+".bmodel",model)
    entity = Node("",children=[])
    entity.set("class",quote("idDynamicEntity"))
    ed = entity.ensure("edit")
    for k in ("solid","blocksAI","blocksAAS"):
        ed.set(k,"false")
    render = ed.ensure("renderModelInfo")
    render.set("model",quote(model_name+".lwo"))
    render.set("customMaterial",quote(material))
    render.set("noShadows","true")
    text = write(entity).encode()
    name = "entities/presentation/mesh_"+sha256(text).hexdigest()[:16]
    particle_model_art._write(folder,name+".decl",text)
    return {"status":"animated-model","source_model":static,"source_vertices":struct.unpack_from(">I",raw,4)[0],
            "triangles":triangles,"target_model":model_name+".bmodel","target_material":material,"target_image":image,
            "target_tables":[],"source_image":source_image,"path":{"kind":"spatial_model","emitter":name,
            "delay":float(props.scalar("timeOffset",default="0")),"life":life,"dimensions":axes,"scale":scale,
            "offset":[v*UNITS_PER_METRE*scale for v in offset], "euler":[_curve(rotation.get(k),0.) for k in ("roll","pitch","yaw")],
            "atlas":[cols,rows,rate],"flip_u":tex.scalar("u","flip")=='"PTEXTURE_FLIP_RANDOM"',
            "flip_v":tex.scalar("v","flip")=='"PTEXTURE_FLIP_RANDOM"', "random_frame":bool(start),
            "opacity":_curve(stage.find("color","opacity"),1.),"gain":gain},"source_controls":{
              "rendering":"The host samples one atlas frame. Source frame interpolation, motion-vector filtering and HDR transfer differ.",
              "scale":"The host scale event requires each axis to be at least 0.01. Smaller births and tails are hidden."}}
