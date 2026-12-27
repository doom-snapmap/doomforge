"""Material decls for a baked private virtual-texture family (DOOM 2016 build 13954591).

Every material draws with a program the game's own demons use for that kind of surface (owner
decision 28; the stock materials of build 13954591):

* body: ``skinvmtr`` + ``shadowvmtrclipspheres`` (every Baron, Cyberdemon and Mancubus body part);
* wound: ``skinvmtrwounds`` + ``zprepassprogram prezdrawwound`` + ``shadowvmtrclipspheres``
  (mancubus_body_gibs; 76 of the 80 stock skinvmtrwounds materials name prezdrawwound);
* gib: ``skinvmtrwounds`` + ``prezdrawwound`` and no shadow program (all 111 stock gib models'
  materials, baron_fbg, mancubus_fbg);
* projectile: ``skinvmtr`` + ``shadowvmtrclipspheres`` (the Mancubus gland projectile; no stock demon
  projectile model uses an environment program).

The subsurface block (sssmap, sssmaskscale, sssblurradius, sssblurscale, ssscattering), packedspec 1
and the bloom block (bloommask, bloomcolor, bloommaskscale) are the shipped demon form. On the
virtual-texture path the programs read the emissive and subsurface masks and the thickness from the
pages (doomforge/eternal/rules/board/bake.py), so ``bloomcolor`` and ``bloommaskscale`` carry Eternal's emissive colour and
scale and the image keys only name the ordinary fallback images. ``woundbloodblend`` (the Eternal
woundcapblood image) is read by skinvmtrwounds only (decls/renderprogs: skinvmtrwounds.decl
CUSTOM_TEXTURE_INPUTS; skinvmtr reads the sphere blood mask instead) and only while usesphereblood is
0 (no stock material sets both). ``bloodcolor`` (gore.inc APPLY_GORE_WOUND, read by both programs)
carries Eternal's bloodcolor. The stock virtual-texture tail (pagetablemap _vmtrpagetable and the
physical page images) is replaced by the private family form of product docs/vt-baker.md:
landpagefile, usevirtualmapping, virtualmapping { w, h, x, y } / 245760 and
virtualtexturefeedbackfloat.

    python -m doomforge.doom2016.vt.material --bake <out>/bake.json --out <pack> --images <image root>
        [--decl-root <material decl root>] [--prefix <demon>] [--family mods/<id>/<name>]

Writes <pack>/generated/decls/material/<decl root>/<prefix>_<part>.decl per material. The
ordinary images <images>/<prefix>_<part>[_n|_s|_g|_e].tga stay as the fallback the engine
requires (and what OpenGL without AMD sparse textures draws).
"""
import argparse
import json
import os

# Subsurface skin parameters for ported demons (read by lighting.inc USE_SSS_LOOKUP):
#   bssrdf += saturate( ssscattering.xyz * pow( saturate( dot( view, -light ) ), ssscattering.w ) * thickness )
# An exponent w < 1 (such as stock cyberdemon_torso's 0.05) turns pow(dot, w) into a hard step
# function along the camera-to-light Thales sphere dot(view, -light) == 0, which paints a sharp
# moving red cutoff arc across large actors when sssmask is also carried as thickness. Using a
# smooth forward-scatter exponent (w >= 2), chromatic normal blur, and unclipped sssmaskscale 1
# preserves soft subsurface shading without a camera-relative seam.
SKIN = {
    "sssmaskscale": "1.000000",
    "sssblurradius": "2.000000",
    "sssblurscale": "{ 1.000000, 0.500000, 0.300000, 1.000000 }",
    "ssscattering": "{ 0.550000, 0.140000, 0.100000, 3.000000 }",
}
# archvile_wounds / generic_gibs with smooth forward-scatter exponent (w = 2.0)
WOUNDS = {
    "sssmaskscale": "1.000000",
    "sssblurradius": "1.700000",
    "sssblurscale": "{ 1.000000, 0.500000, 0.300000, 1.000000 }",
    "ssscattering": "{ 0.700000, 0.600000, 0.010023, 2.000000 }",
}
# The glory-kill pulse the skin programs draw (skinvmtr, skinvmtrwounds and the product's multilayer skin all read
# pulsefreq, pulseinfo, pulseparms and pulsecolor: the inspector's program reads, R-GK2). The render parm decls'
# own defaults are a RUNNING pulse in orange (renderparm/pulsefreq { 8, 30, 0.75, 0 }, pulseinfo { 0, 0.05, 5, 0 },
# pulsecolor { 1, 0.1, 0, 1 }); an AI writes the still values below on its model and its stagger writes the pulse
# over them (measured on the first ported demon and on a stock Baron: written pulsefreq 0, pulseinfo 0, pulseparms
# 0 1 5 0). An entity that is not an AI writes none: a mod's gore entity drawing these materials (the pre-cut kill
# body of a sync kit) showed the default pulse, dark with orange rings, from its first frame. So every material
# says the still values itself; an instance's own write lands over a material's (the living demon's stagger pulse
# is unchanged, watched). Stock precedent for a material that sets a pulse parm:
# models/monsters/spidermastermind/spidermastermind (pulseparms).
NO_PULSE = (("pulsefreq", "{ 0.000000, 0.000000, 0.000000, 0.000000 }"),
            ("pulseinfo", "{ 0.000000, 0.000000, 0.000000, 0.000000 }"),
            ("pulseparms", "{ 0.000000, 1.000000, 5.000000, 0.000000 }"))
ARCADE_PICKUP_PARMS = (
    ("pulsecolor", "{ 0.070588, 0.239216, 0.074510, 0.549020 }"),
    ("tiling", "{ 0.003000, 0.010000, 0.050000, 0.300000 }"),
    ("tiling2", "{ 0.005000, 1.000000, 0.100000, 0.500000 }"),
    ("transmap", "textures/effects/particles/electric/highlight_beams.tga"),
    ("temp1", "0.250000"),
    ("color2", "{ 0.000000, 0.649245, 0.028381, 1.000000 }"),
    ("temp6", "1.500000"),
    ("temp7", "time * temp6"),
    ("temp8", "firetable_02[temp7]"),
    ("temp9", "0.500000"),
    ("temp10", "temp8 * temp9"),
    ("temp11", "0.500000"),
    ("temp12", "temp10 + temp11"),
    ("temp13", "0.400000"),
    ("temp14", "temp12 * temp13"),
    ("color2.xyz", "temp14 * color2"),
)
ATLAS = ("lightprojatlasscalebias", "lightfalloffatlasscalebias", "decalsatlasalbedoscalebias",
         "decalsatlasspecularscalebias", "decalsatlasnormalscalebias")
KINDS = {   # kind -> (ambient program, shadow program or None, z prepass program or None, parameters)
    "body": ("skinvmtr", "shadowvmtrclipspheres", None, SKIN),
    "wound": ("skinvmtrwounds", "shadowvmtrclipspheres", "prezdrawwound", WOUNDS),
    "gib": ("skinvmtrwounds", None, "prezdrawwound", WOUNDS),
    "projectile": ("skinvmtr", "shadowvmtrclipspheres", None, SKIN),
    "gun": ("outsidegun", None, "zprepassinvis", {}),
    "pickup": ("outside", "shadowvmtr", "prezdraw", {}),
    "arcade_pickup": ("mp_pickup", "shadowvmtr", "prezdraw", {}),
}


def uses_packed_spec(kind):
    """Whether ``kind``'s ambient program expects plane 1 packed as ``(sss, grey_spec, 0)`` (``packedspec 1``).

    Skin programs (``skinvmtr`` / ``skinvmtrwounds``) define ``USE_SSS_LOOKUP`` and unpack ``packedspec``.
    Non-skin programs (``outsidegun``, ``outside``, ``mp_pickup``) sample plane 1 directly as RGB specular."""
    entry = KINDS.get(kind)
    return bool(entry and entry[3])


def mapping_text(v):
    return "{ %s }" % ", ".join("%.10f" % x for x in v)


def vec4(v):
    v = list(v) + [1.0] * (4 - len(v))
    return "{ %s }" % ", ".join("%.6f" % x for x in v[:4])


def srgb(c):
    """A linear colour as the sRGB value a 2016 material decl must write for an ``srgba`` render parm: the decl parser
    linearises it (bloomcolor written (1, 0.1367, 0.0319) is held as (1, 0.0167, 0.0025) in the material's parm block,
    measured on the first ported demon's left-arm destructible, G9; M16's rule for color2 / color3)."""
    out = []
    for x in c:
        x = min(max(float(x), 0.0), 1.0)
        out.append(x * 12.92 if x <= 0.0031308 else 1.055 * x ** (1.0 / 2.4) - 0.055)
    return out


def standalone_weapon_material(
    maps: dict[str, str],
    *,
    surfacetype: str = "surftype_metal",
    bloommask: str | None = None,
    bloomcolor: tuple[float, float, float] | None = None,
    bloomscale: float | None = None,
    pickup: bool = False,
    arcade: bool = False,
) -> str:
    """Emit a native 2016 standalone lit weapon or static pickup material."""
    lines = [
        "{",
        f"surfacetype\t{surfacetype}",
        "ambientprogram\toutsidenonvmtr",
    ]
    if pickup or arcade:
        lines.append("shadowprogram\tshadownonvmtr")
        lines.append("zprepassprogram\tprezdraw")
    else:
        lines.append("zprepassprogram\tzprepassinvis")
    for slot, key in (("albedo", "sparediffusemap"), ("normal", "sparebumpmap"),
                      ("specular", "sparespecularmap"), ("smoothness", "sparepowermap")):
        if maps.get(slot):
            lines.append(f'{key}\t"{maps[slot]}"')
    if arcade:
        lines.append("addprogram\tbasicadd")
        lines.append("transmap\ttextures/effects/particles/electric/highlight_beams.tga")
        lines.append("smatrix\t{ 2.000000, 0.000000, 0.000000, 0.000000 }")
        lines.append("tmatrix\t{ 0.000000, 2.000000, 0.000000, 0.000000 }")
        lines.append("temp1\t0.350000")
        lines.append("smatrix.w\ttime * temp1")
        lines.append("temp5\t0.250000")
        lines.append("tmatrix.w\ttime * temp5")
        lines.append("temp2\t1.500000")
        lines.append("temp3\ttime * temp2")
        lines.append("temp4\tfiretable_02[temp3]")
        lines.append("temp6\t0.350000")
        lines.append("temp7\ttemp4 * temp6")
        lines.append("temp8\t0.650000")
        lines.append("temp9\ttemp7 + temp8")
        lines.append("color\t{ 1.000000, 1.000000, 1.000000, 1.000000 }")
        lines.append("color2\t{ 0.120000, 1.000000, 0.140000, 1.000000 }")
        lines.append("color2.xyz\ttemp9 * color2")
        lines.append("factor\t2.000000")
        if bloommask:
            lines.append(f'bloommask\t"{bloommask}"')
            if bloomcolor is not None:
                lines.append(f"bloomcolor\t{vec4(srgb(list(bloomcolor)[:3]))}")
            lines.append(f"bloommaskscale\t{min(float(bloomscale if bloomscale is not None else 1.5), 2.5):.6f}")
    else:
        lines += ["%s\t%s" % kv for kv in NO_PULSE]
        if bloommask:
            lines.append(f'bloommask\t"{bloommask}"')
            if bloomcolor is not None:
                lines.append(f"bloomcolor\t{vec4(srgb(list(bloomcolor)[:3]))}")
            lines.append(f"bloommaskscale\t{float(bloomscale if bloomscale is not None else 1.0):.6f}")
    lines += [
        "lightprojatlasscalebias\t0.000000",
        "lightfalloffatlasscalebias\t0.000000",
        "decalsatlasalbedoscalebias\t0.000000",
        "decalsatlasspecularscalebias\t0.000000",
        "decalsatlasnormalscalebias\t0.000000",
        "virtualtexturefeedbackfloat\t{ 1.000000, 2048.000000, 245760.000000, 16.000000 }",
        "physicalfilterparms\tphysicalvmtrfilterparms",
        "minlodmap\t_black",
        "pagetablemap\t_vmtrpagetable",
        "physicalmappingsmap\t_physicalvmtrmappings",
        "physicalpagesmaparray0\t_physicalvmtrpages0",
        "physicalpagesmaparray1\t_physicalvmtrpages0",
        "physicalpagesmap4\t_black",
        "physicalpagesprtmap4\t_black",
        "}",
    ]
    return "\n".join(lines) + "\n"


def decl_text(part, vm, family, images, prefix, wounds=False, emissive=False, sss=None,
              surfacetype="surftype_flesh", bloomscale=8.0, maps=None, kind=None, bloomcolor=None,
              bloodblend=None, bloodcolor=None, keys=None):
    """One material's text.  ``maps`` overrides the image names of the default
    ``<images>/<prefix>_<part>[_n|_s|_g|_e].tga`` scheme (keys diffusemap,
    bumpmap, specularmap, powermap, bloommask); the one-shape emitter passes the
    salted names of the images it carries.  ``kind`` (body, wound, gib,
    projectile; default wound when ``wounds`` else body) picks the programs;
    ``keys`` adds parameter lines (name -> value); a program key among them
    (``ambientprogram``, ``shadowprogram``, ``zprepassprogram``) replaces the
    kind's program and is written with the others."""
    kind = kind or ("wound" if wounds else "body")
    ambient, shadow, prepass, params = KINDS[kind]
    keys = dict(keys or {})
    ambient = keys.pop("ambientprogram", ambient)
    shadow = keys.pop("shadowprogram", shadow)
    prepass = keys.pop("zprepassprogram", prepass)
    packedspec = keys.pop("packedspec", "1.000000")
    stem = "%s/%s_%s" % (images, prefix, part)
    names = {"diffusemap": "%s.tga" % stem, "bumpmap": "%s_n.tga" % stem,
             "specularmap": "%s_s.tga" % stem, "powermap": "%s_g.tga" % stem,
             "bloommask": "%s_e.tga" % stem}
    names.update(maps or {})
    lines = ["{"]
    if surfacetype:
        lines.append("surfacetype\t%s" % surfacetype)
    lines += ['%s\t"%s"' % (k, names[k]) for k in ("diffusemap", "bumpmap", "specularmap", "powermap")]
    lines.append("ambientprogram\t%s" % ambient)
    if shadow:
        lines.append("shadowprogram\t%s" % shadow)
    if prepass:
        lines.append("zprepassprogram\t%s" % prepass)
    if params:
        lines.append('sssmap\t"%s"' % (sss or "_black"))
        lines += ["%s\t%s" % kv for kv in params.items()]
        lines.append("packedspec\t%s" % packedspec)
        lines += ["%s\t%s" % kv for kv in NO_PULSE if kv[0] not in keys]
    elif kind == "arcade_pickup":
        lines += ["%s\t%s" % kv for kv in ARCADE_PICKUP_PARMS if kv[0] not in keys]
    else:
        lines += ["%s\t%s" % kv for kv in NO_PULSE if kv[0] not in keys]
    if emissive:
        # bloomcolor is the board's LINEAR colour (bake.json); the parm is srgba, so the decl carries its sRGB value
        lines += ['bloommask\t"%s"' % names["bloommask"],
                  "bloomcolor\t%s" % vec4(srgb(list(bloomcolor or (1.0, 1.0, 1.0))[:3])),
                  "bloommaskscale\t%.6f" % bloomscale]
    else:
        # the programs add bloommaskscale * plane2.x^2 * bloomcolor at the decl defaults (8, white) when the material
        # names neither: a material without its own emissive says 0, so nothing its pages or their mips hold glows
        lines.append("bloommaskscale\t0.000000")
    if bloodcolor:
        lines.append("bloodcolor\t%s" % vec4(list(bloodcolor)[:3] + [0.0]))
    if bloodblend and ambient == "skinvmtrwounds":
        lines.append("woundbloodblend\t%s" % bloodblend)
    for k, v in (keys or {}).items():
        if k == "usesphereblood" and bloodblend and ambient == "skinvmtrwounds":
            continue        # the program ignores the blend image while usesphereblood > 0
        lines.append("%s\t%s" % (k, v))
    lines += ["%s\t0.000000" % k for k in ATLAS]
    lines += ['landpagefile\t"%s"' % family, "usevirtualmapping\t1.000000",
              "virtualmapping\t%s" % mapping_text(vm),
              "virtualtexturefeedbackfloat\t{ 1.000000, 2048.000000, 245760.000000, 16.000000 }", "}"]
    return "\n".join(lines) + "\n"


def write(bake_json, out, images, decl_root=None, prefix=None, family=None, wounds=("wounds",),
          emissive=None, sss=None, surfacetypes=None):
    with open(bake_json) as f:
        bake = json.load(f)
    family = family or bake["family"]
    prefix = prefix or family.rsplit("/", 1)[-1]
    decl_root = decl_root or images
    base = os.path.join(out, "generated", "decls", "material", *decl_root.split("/"))
    os.makedirs(base, exist_ok=True)
    written = []
    for m in bake["materials"]:
        part = m["name"]
        kind = m.get("kind") or ("wound" if part in wounds else "body")
        txt = decl_text(part, m["virtualmapping"], family, images, prefix, kind=kind,
                        emissive=m.get("emissive") if emissive is None else part in emissive,
                        bloomcolor=m.get("bloomcolor"), sss=(sss or {}).get(part),
                        surfacetype=(surfacetypes or {}).get(part, "surftype_flesh"))
        p = os.path.join(base, "%s_%s.decl" % (prefix, part))
        with open(p, "w", newline="\n") as f:
            f.write(txt)
        written.append(p)
    return written


def main(argv=None):
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(description="Write material decls for a baked family.")
    ap.add_argument("--bake", required=True)
    ap.add_argument("--out", type=output_arg, required=True)
    ap.add_argument("--images", required=True, help="image root, e.g. mods/<id>/models/monsters/<demon>")
    ap.add_argument("--decl-root")
    ap.add_argument("--prefix", help="the decl names' prefix (default: the family's last part)")
    ap.add_argument("--family")
    ap.add_argument("--wounds", default="wounds", help="parts on the wound program when bake.json gives no kind")
    ap.add_argument("--emissive", help="comma list of parts with an _e image (default: bake.json's)")
    ap.add_argument("--sss", default="", help="part=image,... subsurface masks (default _black)")
    ap.add_argument("--surfacetype", default="", help="part=surftype_x,... (default surftype_flesh)")
    a = ap.parse_args(argv)
    kv = lambda s: dict(x.split("=", 1) for x in s.split(",") if x)
    for p in write(a.bake, a.out, a.images, a.decl_root, a.prefix, a.family, tuple(a.wounds.split(",")),
                   a.emissive.split(",") if a.emissive else None, kv(a.sss), kv(a.surfacetype)):
        print(p)


if __name__ == "__main__":
    main()
