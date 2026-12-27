"""Cook local-player camera shakes as native advanced shake and amplitude declarations."""

import json

from mounts.sdk.core.decl.decltext import Node, parse, unquote, write
from mounts.doom_dark_ages.darkages.read.presentation import edit
from mounts.sdk.doom2016.decls.tables import table_text


def _curve(catalog, name):
    asset = catalog.find("table", name) or catalog.group_assets("core", "table", {name}).get(name.casefold())
    if not asset:
        raise ValueError(f"missing shake amplitude table {name}")
    text = catalog.body(asset).decode("utf-8-sig")
    if parse(text).scalar("edit", "table", "values", "boundaryType") not in (None, '"CLAMPED"'):
        raise ValueError(f"unsupported shake spline boundary on {name}")
    return table_text(text, preserve_range=True)


def cook(catalog, folder, action):
    profile = edit(catalog, "advancedScreenViewShake", action["profile"])
    channels = {"rotationShakeParam", "translationShakeParam"}
    if any(c.key not in channels | {"shakeTimeMS"} for c in profile.children):
        raise ValueError("advanced shake profile has additional timing or distance rules")
    tables = {}
    for name in sorted(channels):
        data = profile.get(name)
        if not data:
            continue
        if any(c.key not in {"amplitudeTable", "scale", "minFrequencyHz", "maxFrequencyHz",
                             "maxSampleRandomizationPercent", "maxAmplitudeRandomizationPercent"} for c in data.children):
            raise ValueError("advanced shake has unsupported oscillator settings")
        curve = unquote(data.scalar("amplitudeTable", default='""'))
        if curve:
            table_ref = "decls/table/presentation/shake/" + curve
            tables[table_ref] = _curve(catalog, curve)
            data.set("amplitudeTable", json.dumps(table_ref))
    target = "decls/advancedscreenviewshake/presentation/" + action["profile"]
    root = Node("", children=[profile])
    profile.key = "edit"
    for ref, text in {**tables, target: write(root)}.items():
        path = folder / (ref + ".decl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    row = Node("", children=[])
    row.set("name", json.dumps(f"shake_{action['node']:08x}"))
    row.set("type", '"FX_SCREEN_SHAKE"')
    row.set("duration", f"{int(profile.scalar('shakeTimeMS', default='1000')) / 1000:.9g}")
    # Native FX disables view culling at -1. The player's own shake has no distance attenuation.
    row.set("distance", "-1")
    row.set("fadeStartDistance", "3.40282347e38")
    row.ensure("screenShakeParms").set("advancedShakeDecl", json.dumps(target))
    return row, {**action, "target_profile": target, "target_tables": sorted(tables),
                 "recipient": "local player view", "distance_attenuation": False}
