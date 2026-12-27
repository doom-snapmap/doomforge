"""Emit a placeable, static model using the product's ordinary authoring layout."""

import json
from pathlib import Path

from PIL import Image, ImageOps

from mounts.sdk.core import cachefs, paths
from mounts.sdk.doom2016.image import bimage, gui
from mounts.sdk.doom2016.modfolder import modjson


def _json(path, document):
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_portrait(stage, image, stem="portrait"):
    canvas = Image.new("RGBA", (256, 256))
    art = ImageOps.contain(image.convert("RGBA"), (236, 236), method=Image.Resampling.LANCZOS)
    canvas.paste(art, ((256 - art.width) // 2, (256 - art.height) // 2))
    pixels = list(canvas.get_flattened_data())
    (stage / "images").mkdir(exist_ok=True)
    (stage / "materials").mkdir(exist_ok=True)
    (stage / f"images/{stem}.bimage").write_bytes(bimage.serialize(bimage.cook(pixels, 256, 256)))
    (stage / f"materials/{stem}.decl").write_text(gui.material_decl(f"images/{stem}.tga"), encoding="utf-8")


def emit(pkg, destination: Path, build_model, portrait=None):
    """build_model writes its materials into the staged folder and returns a cooked 2016 model."""
    destination = paths.output_path(destination)
    with cachefs.build_directory(destination, "mod.json") as stage:
        existing = modjson.read_existing(destination)
        salt = modjson.folder_salt(existing) or modjson.new_salt(modjson.store_salts())
        for directory in ("meshes", "entities", "editor/strings"):
            (stage / directory).mkdir(parents=True, exist_ok=True)
        cooked = build_model(stage, salt)
        (stage / "meshes/body.bmodel").write_bytes(cooked)
        (stage / "entities/body.decl").write_text(
            '{\n'
            '    class = "idProp_Coop";\n'
            '    edit = {\n'
            '        renderModelInfo = { model = "meshes/body.lwo"; }\n'
            '        clipModelInfo = { type = "CLIPMODEL_AUTO"; }\n'
            '    }\n'
            '}\n', encoding="utf-8")
        tile = {
            "entity": "entities/body", "base": "prop/prop_base", "title": "preview_name",
            "description": "preview_description", "tab": "snapmap-plus/custom",
        }
        if portrait is not None:
            write_portrait(stage, portrait)
            tile["icon"] = "materials/portrait"
        _json(stage / "editor/toybox.json", {"tiles": {"body": tile}})
        description = f"Static model of {pkg.name} for placement in the editor."
        _json(stage / "editor/strings/en.json", {"preview_name": pkg.name, "preview_description": description})
        modjson.write_sources(stage, {"name": f"{pkg.name} (Editor Preview)", "description": description}, salt)
    return salt
