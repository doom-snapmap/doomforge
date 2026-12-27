"""A refractive companion for a material on a skinned virtual texture.

The stock coverage pass samples the previous view through a perturbed screen
coordinate. Its wound prepass tests death fade. An alpha-blended card does
neither. The auxiliary material reads the very same base page and normal as
the opaque one, including on a layered surface.
"""


def refractive_skin(base: str) -> str:
    """Use the game's skinned refraction pass, with no shadow or wound-sphere cut.

    Surface visibility is already selected by the model's baked cells. The
    host depth prepass needs usewoundclip off to draw the intact surface.
    Keep the board and fallback inputs. Product layer controls, pulse, and
    additive lighting belong only to the ordinary draw.
    """
    fields = {}
    for line in base.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2:
            fields[parts[0].lower()] = parts[1]
    required = ("diffusemap", "bumpmap", "specularmap", "powermap",
                "virtualmapping", "landpagefile", "usevirtualmapping", "virtualtexturefeedbackfloat")
    missing = set(required) - fields.keys()
    if missing or float(fields["usevirtualmapping"]) != 1:
        raise ValueError(f"refraction needs a virtual-texture surface, missing {sorted(missing)}")
    out = ["{", "ambientprogram\tskinvmtrspectre", "zprepassprogram\tprezdrawwound", "usewoundclip\t0.000000"]
    out.extend(f"{k}\t{fields[k]}" for k in ("surfacetype", *required, "sssmap", "packedspec",
                                             "lightprojatlasscalebias", "lightfalloffatlasscalebias",
                                             "decalsatlasalbedoscalebias", "decalsatlasspecularscalebias",
                                             "decalsatlasnormalscalebias") if k in fields)
    return "\n".join(out + ["}", ""])
