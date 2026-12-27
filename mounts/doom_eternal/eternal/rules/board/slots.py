"""Which image of a DOOM Eternal material serves each surface slot of a 2016 page material, and what a slot reads
when the material gives none.

Rule (keyed on the material's own parm names, resolved through its ``inherit`` chain): the lit character templates
(``template/character``, ``template/pbr`` and their children) name the four maps and the emissive mask as layer-0
RenderLayers slots (``albedo``, ``normal``, ``specular``, ``smoothness``, ``bloommaskmap``). Other templates name the
same surfaces as Parms images under their own names: ``template/eye`` (``eyealbedomap``, ``eyenormalmap``,
``eyespecularmap``, ``eyeouterlayersmoothnessmap``, ``eyeemissivemap``), ``template/hair`` (``hair*map``),
``template/glass_refraction`` (``glass*map``) and ``template/emissive`` (``surfaceemissivemask``, an unlit glow with no
base colour at all). Every template gives each of its parms a constant image, so a slot resolved through inheritance
always has one; a slot no name of the chain gives (an emissive-only surface's base colour) reads :data:`ABSENT`.

Evidence (read, 2026-11-16, work/PK1/census_materials.py over the 744 material2 decls under ``models/monsters/``):
676 name ``albedo`` as a layer-0 slot; the 68 that do not are template/emissive 35, template/eye 20, template/hair 7,
template/glass_refraction 4, template/eyeocclusion 1 and one without a template. Grade: read (the names and the
templates' defaults), inferred (that the outer smoothness layer of an eye is the one a single-layer 2016 surface
should carry; that an absent base colour is black: a surface that reflects nothing and shows only its glow).
"""

from __future__ import annotations

from mounts.sdk.doom2016.vt.material import standalone_weapon_material as pbr_gun_material_text

# surface slot -> the names that give it, in order: the layer-0 RenderLayers slot first, then each template's Parms
SLOT_PARMS = {
    "albedo": ("albedo", "eyealbedomap", "hairalbedomap", "glassalbedomap"),
    "normal": ("normal", "eyenormalmap", "hairnormalmap", "glassnormalmap"),
    "specular": ("specular", "eyespecularmap", "hairspecularmap", "glassspecularmap"),
    "smoothness": ("smoothness", "eyeouterlayersmoothnessmap", "hairsmoothnessmap", "glasssmoothnessmap"),
    "bloommaskmap": ("bloommaskmap", "eyeemissivemap", "surfaceemissivemask"),
}

# what a slot reads when nothing gives it an image, as 8-bit RGBA: no base colour, no specular, a flat normal
# (128 = 0), the mid smoothness the board already writes for a wound material without one, no glow
ABSENT = {
    "albedo": (0, 0, 0, 255),
    "normal": (128, 128, 255, 255),
    "specular": (0, 0, 0, 255),
    "smoothness": (128, 128, 128, 255),
    "bloommaskmap": (0, 0, 0, 255),
}


def slot_source(material, slot: str) -> tuple[str | None, str | None]:
    """The source image path and format, from layer zero or its template parameter."""
    layer0 = material.images()
    for name in SLOT_PARMS[slot]:
        if name in layer0:
            return layer0[name], None
        path, fmt = material.parm_image(name)
        if path:
            return path, fmt
    return None, None


def slot_image(material, slot: str) -> str | None:
    return slot_source(material, slot)[0]


# Eternal material2 template / opaque pass -> 2016 material kind (doom2016.vt.material.KINDS)
TEMPLATE_KIND = {
    "template/pbr_gun": "gun",
    "template/pbr_pickup": "pickup",
}
PASS_KIND = {
    "outsidegun": "gun",
    "pickup": "pickup",
}

# Eternal SurfaceType enum -> DOOM 2016 material surfacetype token
SURFACE_TYPES = {
    "SURFTYPE_METAL": "surftype_metal",
    "SURFTYPE_FLESH": "surftype_flesh",
    "SURFTYPE_PLASTIC": "surftype_plastic",
    "SURFTYPE_GLASS": "surftype_glass",
    "SURFTYPE_STONE": "surftype_stone",
    "SURFTYPE_WOOD": "surftype_wood",
    "SURFTYPE_NONE": "surftype_none",
}


def material_kind(material, default: str = "body") -> str:
    """2016 material kind from an Eternal material's resolved passes/template (e.g. ``template/pbr_gun`` -> ``gun``)."""
    passes = getattr(material, "edit", {}).get("Passes") if hasattr(material, "edit") else None
    if isinstance(passes, dict):
        opaque = passes.get("MATERIALPASS_OPAQUE")
        if isinstance(opaque, dict):
            prog = str(opaque.get("prog") or "").lower()
            if prog in PASS_KIND:
                return PASS_KIND[prog]
    return default


def template_kind(template: str | None, passes: dict | None = None, default: str = "body") -> str:
    """2016 material kind from an Eternal ``inherit`` template name or pass map."""
    if template:
        t = template.lower()
        if t in TEMPLATE_KIND:
            return TEMPLATE_KIND[t]
    if isinstance(passes, dict):
        opaque = passes.get("MATERIALPASS_OPAQUE")
        prog = opaque.get("prog") if isinstance(opaque, dict) else opaque
        if isinstance(prog, str) and prog.lower() in PASS_KIND:
            return PASS_KIND[prog.lower()]
    return default


def surface_type(material, default: str = "surftype_flesh") -> str:
    """2016 surfacetype token from Eternal's ``SurfaceType`` field."""
    edit = getattr(material, "edit", None)
    if isinstance(edit, dict):
        raw = str(edit.get("SurfaceType") or "").strip()
        if raw in SURFACE_TYPES:
            return SURFACE_TYPES[raw]
    return default


__all__ = [
    "ABSENT",
    "PASS_KIND",
    "SLOT_PARMS",
    "SURFACE_TYPES",
    "TEMPLATE_KIND",
    "material_kind",
    "pbr_gun_material_text",
    "slot_image",
    "slot_source",
    "surface_type",
    "template_kind",
]
