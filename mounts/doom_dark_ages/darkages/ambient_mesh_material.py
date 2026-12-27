"""Light source opaque-mesh textures with the stock 2016 Pinky debris particle stage program."""

from hashlib import sha256

import numpy as np
from PIL import Image

from mounts.doom_dark_ages.darkages import sync_materials
from mounts.doom_dark_ages.darkages.read.presentation import edit
from mounts.sdk.doom2016.effects.materials import particle_base_lines
from mounts.sdk.doom2016.vt.board import _srgb_to_linear


def _encode(linear):
    return np.where(linear <= .0031308, 12.92 * linear, 1.055 * linear**(1/2.4) - .055)


def cook(catalog, folder, name):
    source = edit(catalog,"material2",name)
    layer = source.find("RenderLayers","item[0]","parms")
    if source.scalar("RenderLayers","num") != "1" or not layer or not layer.get("albedo"):
        raise ValueError(f"Moving particle material needs a single native albedo layer: {name}")
    albedo, source_image = sync_materials._image(catalog,layer,"albedo")
    rgb = np.asarray(albedo.convert("RGB"))
    # particleshighq (the stock armor_break / deb_rocks pair) reads only R as linearized
    # albedo and G as coverage. The stage's vertex colour carries the fitted chromaticity.
    # Per-texel maximum preserves the full-resolution spatial variation without clipping.
    channel = rgb.max(axis=2)
    peak = _srgb_to_linear(channel)
    actual = _srgb_to_linear(rgb)
    energy = np.sum(peak*peak)
    tint = np.sum(actual*peak[:,:,None],axis=(0,1))/energy if energy else np.ones(3)
    tint = tint.clip(0,1)
    shown = 255 * _encode(peak[:,:,None]*tint)
    error = np.abs(shown-rgb)
    rgba = np.full((*channel.shape,4),255,dtype="u1")
    rgba[:,:,0] = channel
    rgba[:,:,2] = 0
    cover = None
    if layer.get("cover"):
        coverage, cover = sync_materials._image(catalog,layer,"cover")
        rgba[:,:,1] = np.array(coverage.convert("L").resize(albedo.size,Image.Resampling.BILINEAR))
    # The mesh is three-dimensional and has real UVs. Each texel owns its solid coverage;
    # no transatlas bias from a different installed texture belongs on this private map.
    salt = sha256(rgba.tobytes()).hexdigest()
    texture = sync_materials._store_image(folder,Image.fromarray(rgba),("opaque_rgb_coverage_v1",salt))
    lines = ["stageprogram\tparticleshighq",
             "particleuberparms1\t{ 1.000000, 0.000000, 0.400000, 1.000000 }",
             "particleuberparms2\t1.000000",
             "particleuberparms3\t{ 1.000000, 1.000000, 1.000000, 5.000000 }",
             *particle_base_lines('"'+texture+'"',None)]
    text = "{\n"+"\n".join(lines)+"\n}\n"
    material = "materials/presentation/opaque_prt_"+sha256(text.encode()).hexdigest()[:16]
    path = folder/(material+".decl")
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        path.write_text(text,encoding="utf8")
    return dict(material=material, particle_program="particleshighq", albedo=source_image, cover=cover,
                texture=texture, texture_dimensions=list(albedo.size), stage_tint=_encode(tint).tolist(),
                source_rgb_rmse=float(np.sqrt(np.mean(error**2))), source_rgb_p95_error=float(np.percentile(error,95)),
                lighting="Native particle lighting atlas, source UVs, fitted RGB tint and texture R albedo / G coverage. "
                         "The particle program has no surface normal, specular or roughness map inputs.")
