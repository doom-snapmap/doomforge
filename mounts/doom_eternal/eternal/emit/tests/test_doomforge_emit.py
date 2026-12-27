"""The one-shape emitter's pure parts: salt, salted names, text rewriting,
mod.json, list edits and the contribution layout."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mounts.doom_eternal.eternal.emit.emitter import Emitter, EmitError, _append_list_item
from mounts.sdk.doom2016.modfolder.modjson import folder_salt, new_salt, render
from mounts.sdk.doom2016.modfolder.names import NameMap, SALT_RE, cooked

SALT = "cm2x7cyj"


def test_new_salts_have_the_product_shape():
    salts = {new_salt() for _ in range(200)}
    assert all(SALT_RE.fullmatch(s) for s in salts)
    assert len(salts) == 200


def test_folder_salt_is_reused_and_earlier_blocks_are_refused():
    assert folder_salt(None) is None
    assert folder_salt({"name": "x"}) is None
    assert folder_salt({"snapmap-plus": {"salt": SALT}}) == SALT
    assert folder_salt({"snapmap-plus": {"format": 2, "salt": SALT}}) == SALT
    with pytest.raises(ValueError):
        folder_salt({"snapmap-plus": {"format": 1, "key": "local.x"}})
    with pytest.raises(ValueError):
        folder_salt({"snapmap-plus": {"format": 2, "salt": "Bad-salt"}})


def test_render_writes_author_keys_then_the_block():
    text = render({"name": "Tyrant", "snapmap-plus": {"stale": 1}}, {"format": 2, "salt": SALT})
    doc = json.loads(text)
    assert list(doc) == ["name", "snapmap-plus"]
    assert doc["snapmap-plus"] == {"format": 2, "salt": SALT}
    assert "version" not in doc


def test_salted_names_follow_one_rule():
    names = NameMap(SALT)
    mesh = "md6/characters/monsters/tyrant/base/assets/mesh/tyrant.md6mesh"
    assert names.salted(mesh) == f"md6/mods/{SALT}/characters/monsters/tyrant/base/assets/mesh/tyrant.md6mesh"
    assert names.salted(names.salted(mesh)) == names.salted(mesh)
    assert names.salted("ai/demon/tyrant") == f"mods/{SALT}/ai/demon/tyrant"
    assert names.salted("models/x/y.tga$streamed$mtlkind=albedo") == f"mods/{SALT}/models/x/y.tga"
    assert names.mesh_path(mesh) == (
        f"generated/basemodel/md6/mods/{SALT}/characters/monsters/tyrant/base/assets/mesh/tyrant.bmd6model"
    )
    assert names.skeleton_path("md6/a/b.md6skl") == f"generated/skeleton/md6/mods/{SALT}/a/b.bmd6skl"
    assert names.decl_path("entitydef", "ai/demon/tyrant") == f"generated/decls/entitydef/mods/{SALT}/ai/demon/tyrant.decl"
    assert names.image_path("models/x/Y.tga") == f"generated/image/mods/{SALT}/models/x/y.bimage"
    assert names.string_key("tyrant_name") == f"{SALT}_tyrant_name"
    assert names.bank_stem("tyrant") == f"{SALT}_tyrant"


def test_cooked_paths_use_the_engines_spelling():
    names = NameMap(SALT)
    clip = "md6/cineractive/dlc_02/e5m3_hell/nm-e5m3-01_storm_gates/storm_gates_s090_tyrant.md6anim"
    assert names.anim_path(clip) == (
        f"cooked/anim/md6/mods/{SALT}/cineractive/dlc_02/e5m3_hell/nm_e5m3_01_storm_gates/storm_gates_s090_tyrant.bmd6anim"
    )
    assert cooked("A-b c/D.x") == "a_b_c/d.x"
    assert names.raw_name("models/a-b.tga") == f"mods/{SALT}/models/a_b.tga"


def test_rewrite_touches_only_whole_tokens_the_mod_carries():
    names = NameMap(SALT)
    names.add("fx/creatures/tyrant")
    names.add("md6/characters/monsters/tyrant/base/motion/idle.md6anim")
    text = (
        'fxDecl = "fx/creatures/tyrant";\n'
        'other = "fx/creatures/tyrant_old";\n'
        'anim "md6/characters/monsters/tyrant/base/motion/idle.md6anim"\n'
        "bare fx/creatures/tyrant\n"
        'stock = "fx/creatures/baron";\n'
        'name = "#str_tyrant_name";\n'
    )
    out, count = names.rewrite(text, ["tyrant_name"])
    assert f'fxDecl = "mods/{SALT}/fx/creatures/tyrant";' in out
    assert 'other = "fx/creatures/tyrant_old";' in out
    assert f'anim "md6/mods/{SALT}/characters/monsters/tyrant/base/motion/idle.md6anim"' in out
    assert f"bare mods/{SALT}/fx/creatures/tyrant\n" in out
    assert 'stock = "fx/creatures/baron";' in out
    assert f'"#str_{SALT}_tyrant_name"' in out
    assert count == 4


def test_token_scanner_handles_options_and_falls_back_for_multiword_names():
    names = NameMap(SALT)
    names.add("fx/dot")
    assert names.rewrite("FX/DOT fx/dot$alpha") == (f"mods/{SALT}/fx/dot fx/dot$alpha", 1)
    names.add("fx/dot and dash")
    assert names.rewrite("fx/dot and dash") == (f"mods/{SALT}/fx/dot and dash", 1)


def test_list_edit_appends_in_the_lists_own_indentation():
    text = '{\n\tedit = {\n\t\tvalidEncounters = {\n\t\t\tnum = 2;\n\t\t\titem[0] = "a";\n\t\t\titem[1] = "b";\n\t\t}\n\t}\n}'
    out = _append_list_item(text, "validEncounters", f'"mods/{SALT}/single_tyrant";', "test")
    assert "num = 3;" in out
    assert f'\t\t\titem[2] = "mods/{SALT}/single_tyrant";\n\t\t}}' in out
    with pytest.raises(EmitError):
        _append_list_item(text.replace("num = 2;", "num = 5;"), "validEncounters", '"x";', "test")


def _bare_emitter(tmp_path: Path) -> Emitter:
    emitter = Emitter.__new__(Emitter)
    emitter.salt = SALT
    emitter.names = NameMap(SALT)
    emitter.files = {}
    emitter.strings = {}
    emitter.contribs = [tmp_path / "lane"]
    return emitter


def test_initial_memory_key_can_share_a_resource_name(tmp_path):
    emitter = _bare_emitter(tmp_path)
    source = tmp_path / "lane/decls/entitydef/ai/example.decl"
    source.parent.mkdir(parents=True)
    memory = 'tempMemoryData = { num = 1; item[0] = { key = "scout"; value = 1; } }'
    source.write_text('{ edit = { aiEditable = { ' + memory + ' } fxDecl = "scout"; } }')
    emitter.names.add("scout")
    emitter._contributions()
    emitter.report = {}
    emitter._rewrite_texts()
    entity, = emitter.files.values()
    assert memory in entity.body.decode()
    assert f'fxDecl = "mods/{SALT}/scout"' in entity.body.decode()
    assert emitter.report["contribution_rewrites"] == 1


@pytest.mark.parametrize("parent", ["demons/test_enc", "demons/other_enc"])
def test_editor_parent_keeps_the_stock_row_when_the_pack_owns_the_same_name(tmp_path, parent):
    emitter = _bare_emitter(tmp_path)
    emitter.recipe = {"entity": {"toybox": "demons/test_enc"}}
    source = tmp_path / "lane/decls/snapeditorentitydef/demons/test_enc.decl"
    source.parent.mkdir(parents=True)
    source.write_text('{ inherit = "' + parent + '"; edit = { entityDef = "unit"; } }')
    emitter.names.add(parent)
    emitter.names.add("unit")
    emitter._contributions()
    emitter.report = {}
    emitter._rewrite_texts()
    row, = emitter.files.values()
    assert f'inherit = "{parent}"' in row.body.decode()
    assert f'entityDef = "mods/{SALT}/unit"' in row.body.decode()


def test_contributions_are_salted_by_layout(tmp_path):
    lane = tmp_path / "lane"
    files = {
        "decls/entitydef/ai/demon/tyrant.decl": '{\n\tinherit = "ai/default";\n\tfx = "fx/creatures/tyrant";\n'
                                                 '\tname = "#str_tyrant_roar";\n}\n',
        "decls/fx/fx/creatures/tyrant.decl": "{\n}\n",
        "edits/generated/decls/entitydef/ai/conductor/coop/snapmap_default.decl": '{ entityDef = "ai/demon/tyrant"; }',
        "scripts/tyrant.lua": 'api = 1\non.spawn("ai/demon/tyrant", function(self) end)\n',
        "virtualtextures/tyrant_sq1.mega2": "MEGA",
        "sound/tyrant.bnk": "BKHD",
        "strings.json": json.dumps({"en": {"tyrant_roar": "Roar"}, "fr": {"tyrant_roar": "Rugissement"}}),
    }
    for rel, body in files.items():
        path = lane / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    emitter = _bare_emitter(tmp_path)
    emitter._contributions()
    emitter._rewrite_texts = Emitter._rewrite_texts.__get__(emitter)
    emitter.report = {}
    emitter._rewrite_texts()
    paths = sorted(c.path for c in emitter.files.values())
    assert paths == sorted([
        f"generated/decls/entitydef/mods/{SALT}/ai/demon/tyrant.decl",
        f"generated/decls/fx/mods/{SALT}/fx/creatures/tyrant.decl",
        "generated/decls/entitydef/ai/conductor/coop/snapmap_default.decl",
        f"mods/{SALT}/scripts/tyrant.lua",
        f"virtualtextures/mods/{SALT}/tyrant_sq1.mega2",
        f"sound/soundbanks/pc/{SALT}_tyrant.bnk",
    ])
    entity = emitter.files[f"generated/decls/entitydef/mods/{SALT}/ai/demon/tyrant.decl"].body.decode()
    assert 'inherit = "ai/default";' in entity
    assert f'fx = "mods/{SALT}/fx/creatures/tyrant";' in entity
    assert f'"#str_{SALT}_tyrant_roar"' in entity
    edit = emitter.files["generated/decls/entitydef/ai/conductor/coop/snapmap_default.decl"].body.decode()
    assert f'"mods/{SALT}/ai/demon/tyrant"' in edit
    # every language the contribution has text in, each key salted
    assert emitter.strings == {"en": {f"{SALT}_tyrant_roar": "Roar"}, "fr": {f"{SALT}_tyrant_roar": "Rugissement"}}


def test_unknown_contribution_kind_is_refused(tmp_path):
    lane = tmp_path / "lane"
    (lane / "misc").mkdir(parents=True)
    (lane / "misc" / "x.txt").write_text("x")
    emitter = _bare_emitter(tmp_path)
    with pytest.raises(EmitError, match="unknown contribution kind"):
        emitter._contributions()


# ------------------------------------------------------------------ TY8 assembly

REPO = Path(__file__).resolve().parents[5]


def test_fallback_images_keep_only_the_small_mips():
    from mounts.sdk.doom2016.image import bimage as B
    from mounts.doom_eternal.eternal.emit.emitter import fallback_bimage

    image = B.Bimage(width=512, height=512, mips=[
        B.BimageMip(level=i, dest_z=0, width=512 >> i, height=512 >> i, data=bytes([i]) * max((512 >> i) ** 2 // 2, 8))
        for i in range(8)
    ])
    body = B.serialize(image)
    small = B.parse(fallback_bimage(body, 128))
    assert (small.width, small.height) == (128, 128)
    assert [(m.level, m.width) for m in small.mips] == [(0, 128), (1, 64), (2, 32), (3, 16), (4, 8), (5, 4)]
    assert small.mips[0].data == image.mips[2].data
    assert small.fmt_block == image.fmt_block
    assert fallback_bimage(body, 1024) == body


@pytest.mark.parametrize("requests", [(None, 128, 64), (64, 128, None)])
def test_materials_retain_their_requested_image_resolution(tmp_path, monkeypatch, requests):
    from mounts.sdk.doom2016.image import bimage as B
    from mounts.doom_eternal.eternal.emit.stages import board
    from mounts.doom_eternal.eternal.rules import texture

    image = B.Bimage(width=256, height=256, mips=[
        B.BimageMip(level=i, dest_z=0, width=n, height=n, data=bytes([i]) * (n * n // 2))
        for i, n in enumerate((256, 128, 64))
    ])
    monkeypatch.setattr(board, "_read_object", lambda ref: B.serialize(image))
    monkeypatch.setattr(texture, "cook_from_bytes", lambda body, chain: body)
    emitter = _bare_emitter(tmp_path)
    source = "models/gorekit/skin.tga"
    emitter.by_name = {source: {"name": source + "$streamed", "status": "extracted", "body": {}}}
    for limit in requests:
        name = emitter._cook_image(source, "material", max_dim=limit)
        carried = emitter.files[emitter.names.image_path(name)]
        assert B.parse(carried.body).width == (limit or 256)
        assert emitter._cook_image(source, "another material", max_dim=limit) == name
    assert len(emitter.files) == 3


def _carry(emitter, path, text, kind="decl"):
    from mounts.doom_eternal.eternal.emit.emitter import Carried

    emitter._put(Carried(path, text.encode("utf-8"), kind, "emitter", path))


def test_references_list_salted_names_nothing_carries(tmp_path):
    emitter = _bare_emitter(tmp_path)
    web = f"mods/{SALT}/characters/monsters/tyrant"
    _carry(emitter, f"generated/decls/animweb/{web}.decl", "{\n}\n")
    _carry(emitter, f"generated/decls/sound/mods/{SALT}/play_x_{SALT}.decl", "{\n}\n")
    _carry(emitter, f"generated/image/mods/{SALT}/models/t.bimage", "", kind="image")
    _carry(emitter, f"virtualtextures/mods/{SALT}/tyrant_sq1.mega2", "", kind="vt")
    _carry(emitter, f"generated/decls/md6def/mods/{SALT}/t.md6.decl", (
        "{\n"
        f'\tsound "mods/{SALT}/play_x_{SALT}"\n'
        f'\tsound "mods/{SALT}/play_missing_{SALT}"\n'
        f'\tdamage "mods/{SALT}/damage/tyrant/stomp"\n'
        f'\twebNode "{web}/stagger/left_into"\n'
        f'\tdiffusemap "mods/{SALT}/models/t.tga"\n'
        f'\tlandpagefile "mods/{SALT}/tyrant"\n'
        '\tinherit "ai/default"\n'
        "}\n"
    ))
    refs = emitter._references()
    assert [r["name"] for r in refs["names"]] == [
        f"mods/{SALT}/damage/tyrant/stomp",
        f"mods/{SALT}/play_missing_{SALT}",
    ]
    assert refs["names"][1]["named_by"] == ["md6def"]
    assert refs["sound_decls_named"] == 2
    assert refs["sound_decls_missing"] == [f"mods/{SALT}/play_missing_{SALT}"]


def test_traversal_variant_requires_its_cooked_motion(tmp_path):
    emitter = _bare_emitter(tmp_path)
    name = f"md6/mods/{SALT}/motion/leap__snapmap_jump_rail_down_128"
    _carry(emitter, f"generated/decls/animweb/mods/{SALT}/body.decl", f'anim "{name}.md6anim"')
    assert [r["name"] for r in emitter._references()["names"]] == [name + ".md6anim"]
    _carry(emitter, f"cooked/anim/{name}.bmd6anim", "", kind="anim")
    assert not emitter._references()["names"]


def test_remaining_names_placeholders_references_and_empty_slots(tmp_path):
    emitter = _bare_emitter(tmp_path)
    emitter.recipe = {"slots": {"bank": "tyrant", "vt_family": "tyrant"},
                      "known_open": [{"what": "skeleton _default bind", "slot": "live"}]}
    placeholders = [{"path": "generated/decls/entitydef/mods/x/ai/demon/tyrant.decl", "slot": "TY9"}]
    refs = {"count": 1, "names": [{"name": f"mods/{SALT}/damage/x", "named_by": ["md6def"]}]}
    rows = emitter._remaining(placeholders, refs)
    what = [r["what"] for r in rows]
    assert what[0] == "placeholder files" and rows[0]["items"] == [placeholders[0]["path"]]
    assert "names the carried decls reference that nothing carries" in what
    assert "scripts" in what and "sound bank" in what and "virtual-texture family" in what
    assert what[-1] == "skeleton _default bind"


def test_the_tyrant_recipe_wires_the_bank_the_family_and_the_layout():
    from mounts.doom_eternal.eternal.emit.emitter import load_recipe

    recipe = load_recipe("tyrant")
    layout = json.loads((REPO / recipe["vt"]["layout"]).read_text(encoding="utf-8"))
    assert recipe["slots"] == {"vt_family": "tyrant", "bank": "tyrant"}
    assert set(recipe["vt"]["renderers"]) == {"vulkan", "opengl"}
    assert recipe["vt"]["fallback_max"] <= 256
    assert set(recipe["sound"]["trims"]) >= {"default"}
    assert "cache" not in recipe            # the cache is $DOOMFORGE_HOME/cache/<demon> (doomforge.core.paths)
    baked = {m["material"] for m in layout["materials"]}
    assert "models/monsters/tyrant/tyrant_torso" in baked and "models/monsters/gorekit/gorekit" in baked
    names = NameMap(SALT)
    assert names.bank_stem(recipe["slots"]["bank"]) == f"{SALT}_tyrant"


def test_the_family_name_and_member_path_agree_with_the_product():
    from mounts.doom_eternal.eternal.rules.board import validate

    family = f"mods/{SALT}/tyrant"
    member = f"virtualtextures/{family}_sq1.mega2"
    assert validate.check_name(member) == []
    assert validate.family_of(member) == family


def test_contributed_text_with_the_salt_token_is_detokened(tmp_path):
    lane = tmp_path / "lane"
    path = lane / "decls" / "damage" / "damage" / "ai" / "tyrant" / "melee.decl"
    path.parent.mkdir(parents=True)
    path.write_text('{\n\tfx = "mods/{{salt}}/fx/creatures/tyrant";\n\tmd6 = "mods/{{salt}}/md6/x.md6anim";\n'
                    '\tname = "#str_{{salt}}_tyrant_roar";\n}\n', encoding="utf-8")
    emitter = _bare_emitter(tmp_path)
    emitter._contributions()
    emitter.report = {}
    Emitter._rewrite_texts(emitter)
    body = emitter.files[f"generated/decls/damage/mods/{SALT}/damage/ai/tyrant/melee.decl"].body.decode()
    assert "{{salt}}" not in body
    assert f'fx = "mods/{SALT}/fx/creatures/tyrant";' in body
    assert f'md6 = "md6/mods/{SALT}/x.md6anim";' in body
    assert f'"#str_{SALT}_tyrant_roar"' in body


def test_generated_contribution_folders_come_first_and_the_command_line_wins(tmp_path):
    folder = tmp_path / "gen"
    folder.mkdir()
    emitter = _bare_emitter(tmp_path)
    emitter.contribs = [tmp_path / "cli"]
    emitter.recipe = {"generators": [{"module": "x.y", "args": ["--a"], "contrib": str(folder)}]}
    emitter.run_generators = False
    emitter.report = {}
    emitter._generators()
    assert emitter.contribs == [folder, tmp_path / "cli"]
    assert emitter.report["generators"][0]["ran"] is False


def test_running_generators_get_the_salt_and_a_private_folder(tmp_path, monkeypatch):
    import sys
    import types

    calls = []

    def fake_main(argv):
        calls.append(list(argv))
        out = Path(argv[argv.index("--out") + 1])
        (out / "contrib" / "decls" / "damage" / "damage").mkdir(parents=True)
        (out / "contrib" / "decls" / "damage" / "damage" / "x.decl").write_text("{\n}\n", encoding="utf-8")
        return 0

    monkeypatch.setitem(sys.modules, "fake_gen_mod", types.SimpleNamespace(main=fake_main))
    emitter = _bare_emitter(tmp_path)
    emitter.contribs = []
    emitter.cache = tmp_path / "cache"
    emitter.doom_root = tmp_path / "doom"
    emitter.log = lambda *a: None
    emitter.recipe = {"generators": [{"module": "fake_gen_mod", "args": ["--seeker", "script"],
                                      "contrib": str(tmp_path / "shared" / "contrib")}]}
    emitter.run_generators = True
    emitter.report = {}
    emitter._generators()
    argv = calls[0]
    assert argv[:2] == ["--seeker", "script"]
    assert argv[argv.index("--salt") + 1] == SALT
    private = Path(argv[argv.index("--out") + 1])
    assert private.is_relative_to(tmp_path / "cache" / "runs")
    assert emitter.contribs == [private / "contrib"]
    assert not (tmp_path / "shared").exists()


def test_the_scripts_slot_carries_the_folder_as_written(tmp_path):
    folder = tmp_path / "scripts"
    (folder / "lib").mkdir(parents=True)
    (folder / "tyrant.lua").write_text('api = 1\nlocal b = require("tyrant_brain")\n', encoding="utf-8")
    (folder / "lib" / "tyrant_brain.lua").write_text('return { d = "damage/ai/tyrant/big_beam" }\n', encoding="utf-8")
    emitter = _bare_emitter(tmp_path)
    emitter.names.add("damage/ai/tyrant/big_beam")
    emitter.recipe = {"scripts": {"folder": str(folder)}}
    emitter.run_generators = False
    emitter.report = {}
    emitter._scripts()
    lib = emitter.files[f"mods/{SALT}/scripts/lib/tyrant_brain.lua"]
    assert lib.kind == "script" and lib.origin == "scripts"
    assert b'"damage/ai/tyrant/big_beam"' in lib.body          # mod-relative names stay as written
    assert f"mods/{SALT}/scripts/tyrant.lua" in emitter.files
    assert emitter.report["scripts"]["files"] == ["lib/tyrant_brain.lua", "tyrant.lua"]


def test_the_tables_generated_beside_the_brain_carry_the_brains_name(tmp_path):
    """A package id that differs from its brain's name (R-UC1): the gore, sync and destructibles tables are named by the
    brain (``<name>_brain.lua``), the names its spec and entry ask for, and the report says which it wrote."""
    import json

    folder = tmp_path / "scripts"
    (folder / "lib").mkdir(parents=True)
    (folder / "x.lua").write_text('api = 1\nlocal b = require("x_brain")\n', encoding="utf-8")
    (folder / "lib" / "x_brain.lua").write_text('return { gore = "x_gore" }\n', encoding="utf-8")
    brain = tmp_path / "brain.json"
    brain.write_text(json.dumps({"demon": "x_variant", "entry": {"x.lua": "mod/x.lua"}, "library": ["x_brain.lua"]}),
                     encoding="utf-8")
    emitter = _bare_emitter(tmp_path)
    emitter.recipe = {"demon": "x_variant", "scripts": {"folder": str(folder), "args": ["--brain", str(brain)]}}
    emitter.run_generators = False
    emitter.report = {}
    emitter._demon_gore_hides = lambda: {"chest": ["mesh_a"]}
    emitter._sync_bodies_lua = lambda: "return {}\n"
    emitter._destructibles_lua = lambda: "return {}\n"
    emitter._gore_expected = lambda: None
    emitter._scripts()
    for kind in ("gore", "sync", "destructibles"):
        assert f"mods/{SALT}/scripts/lib/x_{kind}.lua" in emitter.files
        assert f"mods/{SALT}/scripts/lib/x_variant_{kind}.lua" not in emitter.files
    assert emitter.report["scripts"]["generated"] == {"gore": "x_gore", "sync": "x_sync", "destructibles": "x_destructibles"}


def test_every_script_is_carried_with_lf_line_ends_whatever_the_checkout(tmp_path):
    """A checkout with core.autocrlf writes CRLF Lua files; the emit carries LF either way."""
    bodies = {}
    for ends in ("\n", "\r\n"):
        folder = tmp_path / f"scripts{len(ends)}"
        (folder / "lib").mkdir(parents=True)
        (folder / "x.lua").write_bytes(("api = 1" + ends + 'local b = require("x_brain")' + ends).encode())
        (folder / "lib" / "x_brain.lua").write_bytes(("-- a" + ends + "return {}" + ends).encode())
        emitter = _bare_emitter(tmp_path / f"e{len(ends)}")
        emitter.recipe = {"scripts": {"folder": str(folder)}}
        emitter.run_generators = False
        emitter.report = {}
        emitter._scripts()
        bodies[ends] = {k: v.body for k, v in emitter.files.items() if v.kind == "script"}
    assert bodies["\n"] == bodies["\r\n"]
    assert all(b"\r" not in body for body in bodies["\r\n"].values())


def test_a_contributed_binary_model_carries_its_mesh(tmp_path):
    emitter = _bare_emitter(tmp_path)
    stem = f"md6/mods/{SALT}/objects/weapons/explosives/rocket/assets/mesh/rocket"
    _carry(emitter, f"generated/basemodel/{stem}.bmd6model", "", kind="binary")
    _carry(emitter, f"generated/skeleton/{stem}.bmd6skl", "", kind="binary")
    _carry(emitter, f"generated/decls/md6def/mods/{SALT}/rocket.md6.decl",
           f'{{\n\tmesh "{stem}.md6mesh"\n\tskeleton "{stem}.md6skl"\n}}\n')
    refs = emitter._references()
    assert refs["count"] == 0, refs["names"]


def test_the_tyrant_recipe_carries_the_brain_scripts():
    from mounts.doom_eternal.eternal.emit.emitter import load_recipe
    from mounts.sdk.core import paths as P
    from mounts.doom_eternal.eternal.rules.brain import pack as brain_pack, scripts

    recipe = load_recipe("tyrant")
    assert recipe["scripts"]["module"] == "mounts.doom_eternal.eternal.rules.brain.scripts"
    assert recipe["scripts"]["folder"].startswith("cache:")
    brain = brain_pack.load_brain(P.REPO / recipe["scripts"]["args"][1])
    assert "tyrant.lua" in scripts.brain_entry(brain) and "adapter_product.lua" in scripts.brain_library(brain)


def test_a_break_names_its_breakable_decl_and_a_lwo_its_dmodel(tmp_path):
    """TY14: an entityDef's "<decl>.break" is the breakable decl, a breakable's "<x>.lwo" the
    discreteAnimation model generated/discreteanimation/<x>.dmodel, a decal image the decal-atlas
    image generated/decalatlas/<x>.bimage -- none is an unfilled reference."""
    emitter = _bare_emitter(tmp_path)
    brk = f"mods/{SALT}/breakable/tyrant/gun_tip_chunk"
    model = f"mods/{SALT}/models/monsters/tyrant/destructables/gun_tip"
    _carry(emitter, f"generated/decls/breakable/{brk}.decl",
           f"{{\n\tmodel\t\t{model}.lwo\n\tdecal {{\n\t\tmaterials {{\n\t\t\tmods/{SALT}/textures/d\n\t\t}}\n\t}}\n}}\n")
    _carry(emitter, f"generated/discreteanimation/{model}.dmodel", "", kind="binary")
    _carry(emitter, f"generated/decls/material/mods/{SALT}/textures/d.decl",
           f'{{\ndecalbumpmap\t"mods/{SALT}/textures/d_local.tga"\n}}\n')
    _carry(emitter, f"generated/decalatlas/mods/{SALT}/textures/d_local.bimage", "", kind="image")
    _carry(emitter, f"generated/decls/entitydef/{brk}.decl",
           f'{{\n\tedit = {{ renderModelInfo = {{ model = "{brk}.break"; }} }}\n}}\n')
    _carry(emitter, f"generated/decls/entitydef/mods/{SALT}/other.decl",
           f'{{\n\tedit = {{ renderModelInfo = {{ model = "mods/{SALT}/breakable/none.break"; }} }}\n}}\n')
    refs = emitter._references()
    assert [r["name"] for r in refs["names"]] == [f"mods/{SALT}/breakable/none.break"]


def test_a_contributed_decal_image_is_a_decal_atlas_image(tmp_path):
    emitter = _bare_emitter(tmp_path)
    root = tmp_path / "contrib"
    (root / "decalatlas" / "textures" / "decals").mkdir(parents=True)
    (root / "decalatlas" / "textures" / "decals" / "blood_01_local.bimage").write_bytes(b"x")
    emitter.contribs = [root]
    emitter._contributions()
    assert f"generated/decalatlas/mods/{SALT}/textures/decals/blood_01_local.bimage" in emitter.files


def test_host_head_group_keeps_location_aliases_and_wound_references(tmp_path):
    emitter = _bare_emitter(tmp_path)
    emitter.report = {}
    prefix = "generated/decls/"
    body = prefix + "entitydamage/base.decl"
    mesh = prefix + "md6def/body.decl"
    wound = prefix + "gorewounds/shard.decl"
    _carry(emitter, body, '{ edit = { damageGroups = { item[0] = { groupName = "face"; '
           'damageGroupScalarInfo = { item[0] = { damageFlags = { headShot = true; } } } } } } }')
    _carry(emitter, mesh, 'damageGroup "face" {\n}\npainGroup "face" = damageGroup "face"\n'
           'hitTestGroup "face" {\n}\n')
    _carry(emitter, wound, '{ edit = { damageRequirements = { damageGroups = { item[0] = "face"; } } '
           'visuals = { meshKits = { item[0] = "face"; } } } }')
    emitter._align_critical_groups()
    assert b'groupName = "head"' in emitter.files[body].body
    assert b'painGroup "face" = damageGroup "head"' in emitter.files[mesh].body
    assert b'hitTestGroup "head"' in emitter.files[mesh].body
    assert b'item[0] = "head"' in emitter.files[wound].body
    assert b'item[0] = "face"' in emitter.files[wound].body


@pytest.mark.parametrize("headshot,extra_group,extra_joint", [
    ("false", "", ""),
    ("true", 'item[1] = { groupName = "head"; }', ""),
    ("true", "", 'hitTestGroup "head" {\n}\n'),
])
def test_host_head_group_preserves_noncritical_or_distinct_face(tmp_path, headshot, extra_group, extra_joint):
    emitter = _bare_emitter(tmp_path)
    emitter.report = {}
    _carry(emitter, "generated/decls/entitydamage/base.decl",
           '{ edit = { damageGroups = { item[0] = { groupName = "face"; '
           'damageGroupScalarInfo = { item[0] = { damageFlags = { headShot = ' + headshot +
           '; } } } } ' + extra_group + ' } } }')
    _carry(emitter, "generated/decls/md6def/body.decl", 'damageGroup "face" {\n}\n' + extra_joint)
    original = {path: f.body for path, f in emitter.files.items()}
    emitter._align_critical_groups()
    assert "critical_groups" not in emitter.report
    assert {path: f.body for path, f in emitter.files.items()} == original


def test_wound_commands_distinguish_stale_names_from_missing_conversion(tmp_path, monkeypatch):
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.eternal.read import gore

    emitter = _bare_emitter(tmp_path)
    emitter.report = {}
    emitter.inventory_path = tmp_path
    mesh = "generated/decls/md6def/body.decl"
    _carry(emitter, "generated/decls/goregraph/main.decl", '{ name = "cut"; }')
    _carry(emitter, mesh, 'event "ae_goreEnableByName" {\n\tstring "cut"\n}\n'
                          'event "ae_goreEnableByName" {\n\tstring "unused"\n}\n'
                          'event "ae_notify" {\n\tstring "unused"\n}\n')

    class Source:
        def names(self, kind):
            return ["body"]

        def model_container(self, name):
            return parse('{ edit = { wounds = { item[0] = "body/unused"; } } }')

    monkeypatch.setattr(gore, "EternalGore", lambda path: Source())
    with pytest.raises(EmitError, match="named wounds missing"):
        emitter._check_wound_commands()
    monkeypatch.setattr(Source, "names", lambda self, kind: [])
    emitter._check_wound_commands()
    assert b'string "cut"' in emitter.files[mesh].body
    assert emitter.files[mesh].body.count(b"unused") == 1
    assert b'event "ae_notify"' in emitter.files[mesh].body
    assert [r["name"] for r in emitter.report["absent_wound_commands"]] == ["unused"]


def test_only_the_gore_hit_groups_a_wound_names_stay_in_the_md6def(tmp_path):
    # TL3 live: the unused Eternal gore group "gore_full_body" (a 138 unit sphere on the root joint)
    # caught every shot, so every hit landed on joint origin (no pain, no damage zone, no wound).
    emitter = _bare_emitter(tmp_path)
    emitter.report = {}
    md6 = f"generated/decls/md6def/mods/{SALT}/characters/monsters/tyrant/base/tyrant.md6.decl"
    _carry(emitter, md6, (
        "{\n\tjointGroups {\n"
        '\t\thitTestGroup "chest" {\n\t\t\tspine {\n\t\t\t\tradius 30\n\t\t\t}\n\t\t}\n'
        '\t\thitTestGroup "gore_head" {\n\t\t\thead {\n\t\t\t\tradius 19\n\t\t\t}\n\t\t}\n'
        '\t\thitTestGroup "gore_full_body" {\n\t\t\torigin {\n\t\t\t\toffset ( 0 0 114 )\n'
        '\t\t\t\tradius 137.8\n\t\t\t}\n\t\t}\n'
        "\t}\n}\n"))
    _carry(emitter, f"generated/decls/gorewounds/mods/{SALT}/wounds/tyrant/head.decl",
           '{\n\tedit = {\n\t\tdamageRequirements = {\n\t\t\thitTestGroup = "gore_head";\n\t\t}\n\t}\n}\n')
    emitter._prune_gore_hit_groups()
    text = emitter.files[md6].body.decode("utf-8")
    assert 'hitTestGroup "chest"' in text and 'hitTestGroup "gore_head"' in text
    assert "gore_full_body" not in text and "origin" not in text
    assert text.count("{") == text.count("}")
    assert emitter.report["gore_hit_groups"]["pruned"] == {md6: ["gore_full_body"]}


def test_a_board_member_is_carried_from_its_file(tmp_path):
    """A multilayer board's member can be gigabytes: the emitter carries it as a file-backed body that the
    writer copies and the report hashes without holding it in memory."""
    import hashlib

    from mounts.doom_eternal.eternal.emit.emitter import _MappedFile

    src = tmp_path / "tyrant_sq2.mega2"
    src.write_bytes(bytes(range(256)) * 4097)
    body = _MappedFile(src)
    out = tmp_path / "out.mega2"
    out.write_bytes(body)
    assert len(body) == 256 * 4097
    assert out.read_bytes() == src.read_bytes()
    assert body.sha256() == hashlib.sha256(src.read_bytes()).hexdigest() == hashlib.sha256(body).hexdigest()


def test_wound_command_only_on_a_different_stand_in(tmp_path, monkeypatch):
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.eternal.read import gore

    emitter = _bare_emitter(tmp_path)
    emitter.report = {}
    emitter.inventory_path = tmp_path
    _carry(emitter, "generated/decls/goregraph/main.decl", '{ name = "cut"; }')
    main = f"generated/decls/md6def/mods/{SALT}/body.md6.decl"
    other = f"generated/decls/md6def/mods/{SALT}/other.md6.decl"
    cmd = 'event "ae_goreEnableByName" {\n\tstring "arm"\n}\n'
    _carry(emitter, main, cmd)

    class Source:
        def names(self, kind):
            return ["body", "other"]

        def model_container(self, name):
            wound = "arm" if name == "other" else "cut"
            return parse('{ edit = { model = "md6def/' + name + '.md6"; wounds = { item[0] = "body/'
                         + wound + '"; } } }')

    monkeypatch.setattr(gore, "EternalGore", lambda path: Source())
    emitter._check_wound_commands()
    assert not emitter.files[main].body
    _carry(emitter, other, cmd)
    with pytest.raises(EmitError, match="named wounds missing"):
        emitter._check_wound_commands()
