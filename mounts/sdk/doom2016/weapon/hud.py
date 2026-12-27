"""Source-neutral DOOM 2016 weapon HUD material and reticle decl writers."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from mounts.sdk.doom2016.image import bimage as BIMG

ICON_PROGRAM = "guiblend"
# Stock DOOM 2016 bottom-right HUD weapon icons (textures/guis/icons/weapons/*.tga) are tightly
# cropped wide silhouettes (~2.43..2.93:1, e.g. 270x92, 271x103, 457x160), 1-mip BC3 with
# white RGB + alpha mask and barrel facing left.
HUD_WEAPON_ICON_ASPECT = 2.8
HUD_WEAPON_ICON_PAD_FRAC = 0.06
HUD_WEAPON_ICON_MAX_WIDTH = 512

_MATERIAL_TAIL = (
    "lightprojatlasscalebias\t0.000000\n"
    "lightfalloffatlasscalebias\t0.000000\n"
    "decalsatlasalbedoscalebias\t0.000000\n"
    "decalsatlasspecularscalebias\t0.000000\n"
    "decalsatlasnormalscalebias\t0.000000\n"
    "virtualtexturefeedbackfloat\t{ 1.000000, 2048.000000, 245760.000000, 16.000000 }\n"
    "physicalfilterparms\tphysicalvmtrfilterparms\n"
    "minlodmap\t_black\n"
    "pagetablemap\t_vmtrpagetable\n"
    "physicalmappingsmap\t_physicalvmtrmappings\n"
    "physicalpagesmaparray0\t_physicalvmtrpages0\n"
    "physicalpagesmaparray1\t_physicalvmtrpages0\n"
    "physicalpagesmap4\t_black\n"
    "physicalpagesprtmap4\t_black\n"
    "}\n"
)


def _esc(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _fmt_val(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        s = f"{v:.6f}".rstrip("0").rstrip(".")
        return "0" if s in ("", "-0") else s
    s = str(v)
    return s if (s.startswith('"') and s.endswith('"')) else f'"{_esc(s)}"'


def icon_material_decl(image_name: str, *, program: str = ICON_PROGRAM) -> str:
    """Write a DOOM 2016 HUD weapon/mod icon material decl (``stageprogram guiblend``)."""
    if not image_name:
        raise ValueError("image_name must be non-empty")
    return (
        "{\n"
        f"stageprogram\t{program}\n"
        f"transmap\t{image_name}\n"
        + _MATERIAL_TAIL
    )


def reticle_decl(
    style: str,
    *,
    show_while_zoomed: bool = True,
    show_heat: bool = False,
    show_charge: bool = False,
    reticle_model_scale: float | None = None,
    extra_fields: Mapping[str, Any] | None = None,
) -> str:
    """Write a DOOM 2016 ``weaponreticle`` decl with a valid 2016 ``reticleStyle_t``."""
    if not style:
        raise ValueError("style must be non-empty")
    lines = [
        "{",
        "\tedit = {",
        f'\t\tstyle = "{_esc(style)}";',
    ]
    if reticle_model_scale is not None:
        lines.append(f"\t\treticleModelScale = {_fmt_val(float(reticle_model_scale))};")
    lines.append(f"\t\tshowReticleWhileZoomed = {'true' if show_while_zoomed else 'false'};")
    if show_heat:
        lines.append("\t\tshowHeat = true;")
    if show_charge:
        lines.append("\t\tshowCharge = true;")
    for key, val in (extra_fields or {}).items():
        if isinstance(val, Mapping):
            lines.append(f"\t\t{key} = {{")
            for sub_k, sub_v in val.items():
                lines.append(f"\t\t\t{sub_k} = {_fmt_val(sub_v)};")
            lines.append("\t\t}")
        else:
            lines.append(f"\t\t{key} = {_fmt_val(val)};")
    lines += ["\t}", "}"]
    return "\n".join(lines) + "\n"


def _ceil4(n: int) -> int:
    return max(4, ((int(n) + 3) // 4) * 4)


def frame_hud_weapon_icon(
    pixels: Sequence[tuple[int, int, int, int]],
    width: int,
    height: int,
    *,
    flip_x: bool = False,
    target_aspect: float = HUD_WEAPON_ICON_ASPECT,
    pad_frac: float = HUD_WEAPON_ICON_PAD_FRAC,
    max_width: int = HUD_WEAPON_ICON_MAX_WIDTH,
    alpha_threshold: int = 8,
) -> tuple[list[tuple[int, int, int, int]], int, int]:
    """Frame a weapon HUD icon to match DOOM 2016's wide bottom-right HUD weapon slot.

    DOOM 2016's ``idHUD_WeaponInfo`` maps ``idDeclWeapon::icon`` onto a wide ~2.8:1 sprite frame
    (stock icons are ~270x92 to 457x160). Source games such as DOOM Eternal store weapon icons
    centered inside square 512x512 SWF textures with heavy top/bottom padding; mapping those raw
    squeezes the silhouette vertically by ~3x. This crops to the non-transparent content bounding
    box and centers it in a clean multiple-of-4 canvas matching ``target_aspect``, preserving
    native pixel crispness whenever the content fits within ``max_width``.
    """
    if width <= 0 or height <= 0 or len(pixels) != width * height:
        raise ValueError(f"invalid RGBA buffer for {width}x{height} image")

    min_x, min_y = width, height
    max_x, max_y = -1, -1
    for y in range(height):
        row_off = y * width
        for x in range(width):
            if pixels[row_off + x][3] > alpha_threshold:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y

    if max_x < min_x or max_y < min_y:
        return list(pixels), width, height

    cw = max_x - min_x + 1
    ch = max_y - min_y + 1

    # Already cleanly framed for DOOM 2016's wide HUD slot and no horizontal flip requested.
    if not flip_x and (width / height) >= 2.0 and (ch / height) >= 0.55:
        return list(pixels), width, height

    # Extract cropped content (optionally mirrored horizontally for right-facing source icons).
    cropped = [
        pixels[(min_y + y) * width + (max_x - x if flip_x else min_x + x)]
        for y in range(ch)
        for x in range(cw)
    ]

    inner_frac = max(0.5, 1.0 - 2.0 * pad_frac)
    raw_w = max(cw / inner_frac, (ch * target_aspect) / inner_frac)
    out_w = min(_ceil4(max_width), _ceil4(int(round(raw_w))))
    out_h = _ceil4(int(round(out_w / target_aspect)))

    max_inner_w = max(4, int(round(out_w * inner_frac)))
    max_inner_h = max(4, int(round(out_h * inner_frac)))
    if cw > max_inner_w or ch > max_inner_h:
        from PIL import Image

        scale = min(max_inner_w / cw, max_inner_h / ch)
        new_cw = max(1, int(round(cw * scale)))
        new_ch = max(1, int(round(ch * scale)))
        img = Image.new("RGBA", (cw, ch))
        img.putdata(cropped)
        img = img.resize((new_cw, new_ch), Image.Resampling.LANCZOS)
        cropped = list(img.getdata())
        cw, ch = new_cw, new_ch

    canvas = [(0, 0, 0, 0)] * (out_w * out_h)
    off_x = (out_w - cw) // 2
    off_y = (out_h - ch) // 2
    for y in range(ch):
        src_off = y * cw
        dst_off = (off_y + y) * out_w + off_x
        canvas[dst_off:dst_off + cw] = cropped[src_off:src_off + cw]
    return canvas, out_w, out_h


def encode_hud_weapon_icon_bimage(
    pixels: Sequence[tuple[int, int, int, int]],
    width: int,
    height: int,
    *,
    flip_x: bool = False,
) -> tuple[bytes, int, int]:
    """Frame and encode a HUD weapon icon as a 1-mip DOOM 2016 BC3 ``.bimage``."""
    framed, out_w, out_h = frame_hud_weapon_icon(pixels, width, height, flip_x=flip_x)
    bi = BIMG.cook(
        framed,
        out_w,
        out_h,
        fmt=BIMG.FMT_BC3,
        tex_filter=5,
        repeat=0,
        min_dim=max(out_w, out_h),
    )
    return BIMG.serialize(bi), out_w, out_h


__all__ = [
    "HUD_WEAPON_ICON_ASPECT",
    "HUD_WEAPON_ICON_MAX_WIDTH",
    "HUD_WEAPON_ICON_PAD_FRAC",
    "ICON_PROGRAM",
    "encode_hud_weapon_icon_bimage",
    "frame_hud_weapon_icon",
    "icon_material_decl",
    "reticle_decl",
]
