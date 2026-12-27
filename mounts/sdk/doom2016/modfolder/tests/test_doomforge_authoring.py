"""The author's mod layout and the engine names it stands for (doomforge.doom2016.modfolder.authoring, R-NM1):
the path table in both directions, the product's forward rewrite of names, the refusal of a text that cannot read
back, and the translation of a small engine-layout folder (read back through EngineView, byte for byte)."""

import json
import os

import pytest

from mounts.sdk.doom2016.modfolder import authoring as A

S = "abcdefgh"


# ------------------------------------------------------------------ paths
@pytest.mark.parametrize("folder,ext,root", A.ROWS)
def test_every_row_of_the_table_round_trips(folder, ext, root):
    path = f"{folder}/sub/leaf{ext}"
    request = A.engine_request(S, path)
    leaf = f"leaf_{S}" if folder == "sounds" else "leaf"       # a sound decl's last part takes the namespace as a suffix
    assert request == f"{root}mods/{S}/sub/{leaf}{ext}"
    assert A.author_path(S, request) == path


@pytest.mark.parametrize("path,request_", [
    ("scripts/lib/brain.lua", f"mods/{S}/scripts/lib/brain.lua"),
    ("sounds/boss.bnk", f"sound/soundbanks/pc/{S}_boss.bnk"),
    ("map-modules/room/a.map", f"maps/modules/mods/{S}/room/a.map"),
    ("map-modules/palettes/pal/room.map", f"maps/modules/palettes/pal/mods/{S}/room.map"),
    ("map-modules/room/a.baas_x", f"generated/maps/modules/mods/{S}/room/a.baas_x"),
    ("decls/aicomponent/brain/x.decl", f"generated/decls/aicomponent/mods/{S}/brain/x.decl"),
    ("native/effects/foo.decl", "effects/foo.decl"),
    ("native/generated/decls/fx/foo.decl", "generated/decls/fx/foo.decl"),
])
def test_scripts_sound_banks_decl_types_map_modules_and_game_round_trip(path, request_):
    assert A.engine_request(S, path) == request_
    assert A.author_path(S, request_) == path


@pytest.mark.parametrize("path", ["mod.json", "native/", "native/mods/x.decl", "decls/material/x.decl", "decls/foo/x.txt",
                                  "sounds/sub/x.bnk", "materials/x.png", "nothing/x.decl"])
def test_a_path_the_layout_cannot_express_is_refused(path):
    with pytest.raises(A.AuthoringError):
        A.engine_request(S, path)


def test_a_request_that_is_not_the_mods_is_the_games():
    assert A.author_path(S, "generated/decls/material/mods/other/x.decl") == "native/generated/decls/material/mods/other/x.decl"
    assert A.author_path(S, "generated/decls/fx/stock.decl") == "native/generated/decls/fx/stock.decl"


@pytest.mark.parametrize("path,request_", [
    ("collision/boss/collision/chest.bmodel", f"generated/model/md6/mods/{S}/boss/collision/chest.bmodel"),
    ("collision/boss/collision/chest.bcm", f"generated/cm/md6/mods/{S}/boss/collision/chest.bcm"),
])
def test_collision_rows_round_trip(path, request_):
    assert A.engine_request(S, path) == request_
    assert A.author_path(S, request_) == path
    assert "collision" in A.FOLDERS


def test_collision_text_names_are_the_md6_namespace_and_read_back():
    assert A.engine_name(S, "collision/boss/collision/chest.lwo") == f"md6/mods/{S}/boss/collision/chest.lwo"
    engine = f'cm = "md6/mods/{S}/boss/collision/chest.lwo";'
    author = A.author_text(A.ModNames(S), engine, "t")      # md6/mods/<salt>/ is animations/ in the reverse reading
    assert author == 'cm = "animations/boss/collision/chest.lwo";'
    assert A.engine_text(S, author, set()) == engine
    assert A.engine_text(S, 'cm = "collision/boss/collision/chest.lwo";', set()) == engine


def test_environments_round_trip():
    assert A.engine_request(S, "environments/sky/dusk.decl") == f"generated/decls/env/mods/{S}/sky/dusk.decl"
    assert A.author_path(S, f"generated/decls/env/mods/{S}/sky/dusk.decl") == "environments/sky/dusk.decl"
    assert A.engine_name(S, "environments/sky/dusk") == f"mods/{S}/sky/dusk"


def test_a_sound_decls_leaf_takes_the_namespace_and_round_trips():
    request = f"generated/decls/sound/mods/{S}/play_x_{S}.decl"
    assert A.engine_request(S, "sounds/play_x.decl") == request
    assert A.author_path(S, request) == "sounds/play_x.decl"
    deep = f"generated/decls/sound/mods/{S}/d/play_y_{S}.decl"
    assert A.engine_request(S, "sounds/d/play_y.decl") == deep and A.author_path(S, deep) == "sounds/d/play_y.decl"
    # a bare leaf borrows a stock Wwise event and lives under decls/sound/
    borrowed = f"generated/decls/sound/mods/{S}/play_stock.decl"
    assert A.author_path(S, borrowed) == "decls/sound/play_stock.decl"
    assert A.engine_request(S, "decls/sound/play_stock.decl") == borrowed
    # putting the mod's own suffixed sound event in decls/sound/ is refused (modauthor.c:327-332)
    with pytest.raises(A.AuthoringError):
        A.engine_request(S, f"decls/sound/play_x_{S}.decl")
    assert A.engine_name(S, "sounds/play_x") == f"mods/{S}/play_x_{S}"
    names = A.ModNames(S)
    names.add("sounds/play_x.decl")
    engine = f'snd = "mods/{S}/play_x_{S}";'
    author = A.author_text(names, engine, "t")
    assert author == 'snd = "sounds/play_x";'
    assert A.engine_text(S, author, set()) == engine


def _bank(ids):
    hirc = len(ids).to_bytes(4, "little") + b"".join(
        bytes([4]) + (5).to_bytes(4, "little") + i.to_bytes(4, "little") + b"\x00" for i in ids)
    return (b"BKHD" + (16).to_bytes(4, "little") + bytes(16) + b"HIRC" + len(hirc).to_bytes(4, "little") + hirc)


def test_author_bank_writes_the_events_without_the_namespace():
    engine = _bank([A.fnv1_32(f"play_x_{S}"), 12345])
    author = A.author_bank(engine, S, ["x"], "sounds/b.bnk")
    assert author == _bank([A.fnv1_32("play_x"), 12345])
    assert A.fnv1_32("play_x") != A.fnv1_32(f"play_x_{S}")
    back, hits = A.bank_events(author, {A.fnv1_32("play_x"): A.fnv1_32(f"play_x_{S}")})
    assert back == engine and hits == 1


def test_author_bank_refuses_an_author_id_the_bank_already_holds():
    engine = _bank([A.fnv1_32(f"play_x_{S}"), A.fnv1_32("play_x")])
    with pytest.raises(A.AuthoringError):
        A.author_bank(engine, S, ["x"], "sounds/b.bnk")


def test_translate_folder_writes_a_sound_decl_at_its_event_name(tmp_path):
    src, dst = tmp_path / "engine", tmp_path / "author"
    _engine_folder(src)
    req = f"generated/decls/sound/mods/{S}/x_{S}.decl"
    bank = _bank([A.fnv1_32(f"play_x_{S}")])
    for rel, data in ((req, b"{ }\n"), (f"sound/soundbanks/pc/{S}_b.bnk", bank)):
        p = src / "assets" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    A.translate_folder(src, dst, lua=False)
    assert (dst / "sounds" / "x.decl").read_bytes() == b"{ }\n"
    assert (dst / "sounds" / "b.bnk").read_bytes() == _bank([A.fnv1_32("play_x")])
    assert A.EngineView(dst).path(req).read_bytes() == b"{ }\n"


# ------------------------------------------------------------------ names
@pytest.mark.parametrize("written,engine", [
    ("materials/x", f"mods/{S}/x"), ("effects/x", f"mods/{S}/x"), ("particles/x", f"mods/{S}/x"),
    ("entities/x", f"mods/{S}/x"), ("sounds/x", f"mods/{S}/x_{S}"), ("sounds/d/x", f"mods/{S}/d/x_{S}"), ("images/x.tga", f"mods/{S}/x.tga"),
    ("animations/a/b.md6anim", f"md6/mods/{S}/a/b.md6anim"),
    ("meshes/a/b.md6mesh", f"md6/mods/{S}/a/b.md6mesh"), ("meshes/a/b.md6skl", f"md6/mods/{S}/a/b.md6skl"),
    ("meshes/a/b.lwo", f"mods/{S}/a/b.lwo"), ("movies/m", f"swf/mods/{S}/m"),
    ("scripts/lib/x", f"mods/{S}/scripts/lib/x"), ("map-modules/m", f"maps/modules/mods/{S}/m"),
    ("virtual-textures/v", f"mods/{S}/v"), ("programs/p", f"mods/{S}/p"), ("decls/aicomponent/x", f"mods/{S}/x"),
])
def test_engine_text_names_each_folder_as_the_engine_does(written, engine):
    assert A.engine_text(S, f'name = "{written}";', set()) == f'name = "{engine}";'


def test_engine_text_leaves_the_games_names_and_takes_game_prefix_off():
    text = 'a = "something/else"; b = "native:effects/foo"; c = "native:materials/m";'
    assert A.engine_text(S, text, set()) == 'a = "something/else"; b = "effects/foo"; c = "materials/m";'


def test_engine_text_renames_the_mods_strings_keys_only():
    text = "n = #str_boss_name; g = #str_game_key;"
    assert A.engine_text(S, text, {"boss_name"}) == f"n = #str_{S}_boss_name; g = #str_game_key;"


def test_author_text_inverts_engine_text_for_the_mods_names():
    names = A.ModNames(S)
    names.add("images/x.bimage")
    names.add("materials/m.decl")
    names.own_keys.add("boss_name")
    engine = (f'tex = "mods/{S}/x.tga"; mat = "mods/{S}/m"; mesh = "md6/mods/{S}/b/c.md6mesh"; '
              f'anim = "md6/mods/{S}/b/c.md6anim"; stock = "effects/foo"; s = #str_{S}_boss_name; g = #str_other;')
    author = A.author_text(names, engine, "t")
    assert author == ('tex = "images/x.tga"; mat = "materials/m"; mesh = "meshes/b/c.md6mesh"; '
                      'anim = "animations/b/c.md6anim"; stock = "native:effects/foo"; s = #str_boss_name; g = #str_other;')
    assert A.engine_text(S, author, names.own_keys) == engine


def test_author_text_refuses_a_text_that_cannot_read_back():
    names = A.ModNames(S)
    # a mesh named without md6/: the author's meshes/x.md6mesh is the engine's md6/mods/<salt>/x.md6mesh, not this
    with pytest.raises(A.AuthoringError):
        A.author_text(names, f'x = "mods/{S}/foo.md6mesh";', "t")
    names.own_keys.add("boss_name")
    with pytest.raises(A.AuthoringError):                 # the game's string that has the name of the mod's own
        A.author_text(names, "x = #str_boss_name;", "t")


# ------------------------------------------------------------------ a folder
MODJSON = {"name": "T", "description": "d", "clip_events": [],
           "strings": {"english": {f"{S}_boss_name": "Boss"}},
           "snapmap-plus": {"format": 2, "salt": S, "built": True}}
MATERIAL = f"{{\n\ttransmap\tmods/{S}/x.tga\n\temissivemap\teffects/foo\n}}\n"
ENTITY = (f"{{\n\tmodel\tmods/{S}/boss.md6\n\tname\t#str_{S}_boss_name\n\tscript\tmods/{S}/scripts/ai.lua\n"
          f"\tmat\tmods/{S}/x\n}}\n")
MD6DEF = '{\n\tmesh\t"md6/mods/%s/boss.md6mesh"\n}\n' % S
SCRIPT = "-- a script with nothing to rename\nlocal x = 1\n"
IMAGE = bytes(range(256)) * 3


def _engine_folder(root):
    files = {
        f"generated/decls/material/mods/{S}/x.decl": MATERIAL.encode("latin-1"),
        f"generated/decls/entitydef/mods/{S}/boss.decl": ENTITY.encode("latin-1"),
        f"generated/decls/md6def/mods/{S}/boss.md6.decl": MD6DEF.encode("latin-1"),
        f"generated/image/mods/{S}/x.bimage": IMAGE,
        f"mods/{S}/scripts/ai.lua": SCRIPT.encode("utf-8"),
        "generated/decls/fx/stock.decl": b"{ }\n",                 # not the mod's: lands in native/
    }
    for req, data in files.items():
        p = root / "assets" / req
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    (root / "mod.json").write_text(json.dumps(MODJSON), encoding="utf-8")
    return files


def test_translate_folder_writes_the_author_layout_and_the_product_reads_it_back(tmp_path):
    src, dst = tmp_path / "engine", tmp_path / "author"
    files = _engine_folder(src)
    summary = A.translate_folder(src, dst, lua=False)
    assert summary["salt"] == S and summary["files"] == len(files)
    got = sorted(p.relative_to(dst).as_posix() for p in dst.rglob("*") if p.is_file())
    assert got == sorted(["mod.json", "gameplay/carriers.json", "editor/strings/en.json", "materials/x.decl", "entities/boss.decl", "meshes/boss.md6.decl",
                          "images/x.bimage", "scripts/ai.lua", "native/generated/decls/fx/stock.decl"])
    mat = (dst / "materials" / "x.decl").read_text(encoding="latin-1")
    assert "images/x.tga" in mat and f"mods/{S}" not in mat and "native:effects/foo" in mat
    ent = (dst / "entities" / "boss.decl").read_text(encoding="latin-1")
    assert "meshes/boss.md6" in ent and "scripts/ai.lua" in ent and "materials/x" in ent and "#str_boss_name" in ent
    assert f"#str_{S}" not in ent
    doc = json.loads((dst / "mod.json").read_text(encoding="utf-8"))
    assert "strings" not in doc
    assert A.read_catalogs(dst, doc) == {"en": {"boss_name": "Boss"}}
    assert doc == {"name": "T", "description": "d", "snapmap-plus": {"salt": S}}
    assert json.loads((dst / "gameplay/carriers.json").read_text()) == {"animation_events": []}
    # the engine's view of both layouts is the same: every request, every byte, every decl's text with engine names
    old, new = A.EngineView(src), A.EngineView(dst)
    assert old.engine_layout and not new.engine_layout and new.salt == S
    assert new.requests() == old.requests() == {r.lower() for r in files}
    for req, data in files.items():
        if req.endswith(".decl"):
            assert new.text(req).encode("latin-1") == data == old.text(req).encode("latin-1"), req
        else:
            assert new.path(req).read_bytes() == data, req
    assert new.path(f"GENERATED/image/mods/{S}/x.bimage").read_bytes() == IMAGE


def test_translate_folder_refuses_a_folder_without_a_salt_or_a_target_that_exists(tmp_path):
    src = tmp_path / "engine"
    _engine_folder(src)
    with pytest.raises(A.AuthoringError):                 # the target exists
        A.translate_folder(src, tmp_path)
    (src / "mod.json").write_text(json.dumps({"name": "T"}), encoding="utf-8")
    with pytest.raises(A.AuthoringError):                 # no salt
        A.translate_folder(src, tmp_path / "out")


def test_translate_in_place_swaps_the_folder_and_keeps_what_is_beside_it(tmp_path):
    src = tmp_path / "m"
    _engine_folder(src)
    (src / "note.txt").write_text("kept", encoding="utf-8")
    A.translate_in_place(src, lua=False)
    assert not (src / "assets").exists() and (src / "materials" / "x.decl").is_file()
    assert (src / "note.txt").read_text(encoding="utf-8") == "kept"
    assert not A.is_engine_folder(src)
    assert not (tmp_path / "m.engine-old").exists() and not (tmp_path / "m.author-work").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows open child handles control directory renames")
def test_translate_in_place_retries_when_a_reader_holds_the_original_folder(tmp_path, monkeypatch):
    folder = tmp_path / "m"
    _engine_folder(folder)
    (folder / "notes.txt").write_text("keep")
    replace = os.replace
    refused = []

    def transient_reader(src, dst):
        if src == folder and not refused:
            with (src / "mod.json").open("rb"):
                try:
                    return replace(src, dst)
                except PermissionError as error:
                    refused.append(error.winerror)
                    raise
        return replace(src, dst)

    monkeypatch.setattr(os, "replace", transient_reader)
    A.translate_in_place(folder, lua=False)
    assert refused == [5]
    assert not A.is_engine_folder(folder) and (folder / "notes.txt").read_text() == "keep"
    assert list(tmp_path.iterdir()) == [folder]


def test_the_lua_renames_apply_to_calls_and_methods_only():
    text = "fx('a')\nlocal x = e:pos()\nt.fx = 1\nlocal fx_table = {}\n"
    got = A.rename_lua(text)
    assert got.startswith("play_effect('a')") and "e:position()" in got and "t.fx = 1" in got and "fx_table" in got


# ------------------------------------------------------------------ parity regressions (modauthor.c / editor_layout.inc)

def test_engine_text_skips_quoted_arguments_of_native_calls():
    text = 'a = native("materials/foo"); b = native(  "effects/bar"); c = my_native("materials/baz"); d = "materials/qux";'
    got = A.engine_text(S, text, set())
    assert 'a = native("materials/foo");' in got
    assert 'b = native(  "effects/bar");' in got
    assert f'c = my_native("mods/{S}/baz");' in got
    assert f'd = "mods/{S}/qux";' in got
    # author_text also leaves native("...") untouched instead of prefixing native:
    names = A.ModNames(S)
    assert A.author_text(names, 'x = native("materials/foo");', "t") == 'x = native("materials/foo");'


def test_engine_view_overlays_tab_and_order_from_toybox_json(tmp_path):
    import hashlib
    from mounts.sdk.core.decl import decltext

    (tmp_path / "mod.json").write_text(json.dumps({"name": "T", "snapmap-plus": {"format": 2, "salt": S}}), encoding="utf-8")
    (tmp_path / "editor" / "strings").mkdir(parents=True)
    (tmp_path / "editor" / "strings" / "en.json").write_text(json.dumps({"my_title": "Boss"}), encoding="utf-8")
    toybox = {
        "tiles": {
            "custom_tab_tile": {
                "entity": "entities/boss",
                "title": "my_title",
                "tab": "my-custom-tab",
                "order": 250,
            },
            "shared_tab_tile": {
                "entity": "entities/boss",
                "tab": "shared/demons",
                "order": 10,
            },
            "builtin_custom_tile": {
                "entity": "entities/boss",
                "base": "demons/imp_enc",
                "tab": "snapmap-plus/custom",
            },
            "native_tag_tile": {
                "entity": "entities/boss",
                "tab": "#str_snapentity_category_demons",
            },
        }
    }
    (tmp_path / "editor" / "toybox.json").write_text(json.dumps(toybox), encoding="utf-8")
    view = A.EngineView(tmp_path)

    custom_txt = view.text(f"generated/decls/snapeditorentitydef/mods/{S}/custom_tab_tile.decl")
    custom_root = decltext.parse(custom_txt)
    expected_custom = f"#str_{S}_tab_{hashlib.sha256(b'my-custom-tab').hexdigest()}"
    assert decltext.unquote(custom_root.scalar("edit", "categoryNameTag")) == expected_custom
    assert decltext.unquote(custom_root.scalar("edit", "metaCategoryNameTag")) == "#str_snapentity_metacategory_toybox"
    assert custom_root.scalar("edit", "sortPriority") == "250"
    assert decltext.unquote(custom_root.scalar("edit", "displayNameTag")) == f"#str_{S}_my_title"

    shared_txt = view.text(f"generated/decls/snapeditorentitydef/mods/{S}/shared_tab_tile.decl")
    shared_root = decltext.parse(shared_txt)
    expected_shared = f"#str_smp_tab_{hashlib.sha256(b'shared/demons').hexdigest()}"
    assert decltext.unquote(shared_root.scalar("edit", "categoryNameTag")) == expected_shared
    assert decltext.unquote(shared_root.scalar("edit", "metaCategoryNameTag")) == "#str_snapentity_metacategory_toybox"
    assert shared_root.scalar("edit", "sortPriority") == "10"

    builtin_txt = view.text(f"generated/decls/snapeditorentitydef/mods/{S}/builtin_custom_tile.decl")
    builtin_root = decltext.parse(builtin_txt)
    assert decltext.unquote(builtin_root.scalar("edit", "categoryNameTag")) == "#str_sh_category_1"
    assert decltext.unquote(builtin_root.scalar("edit", "metaCategoryNameTag")) == "#str_snapentity_metacategory_toybox"

    native_txt = view.text(f"generated/decls/snapeditorentitydef/mods/{S}/native_tag_tile.decl")
    native_root = decltext.parse(native_txt)
    assert decltext.unquote(native_root.scalar("edit", "categoryNameTag")) == "#str_snapentity_category_demons"
    assert decltext.unquote(native_root.scalar("edit", "metaCategoryNameTag")) == "#str_snapentity_metacategory_toybox"


def test_engine_view_does_not_salt_stock_or_baked_string_edits(tmp_path):
    (tmp_path / "mod.json").write_text(json.dumps({"name": "T", "snapmap-plus": {"format": 2, "salt": S}}), encoding="utf-8")
    (tmp_path / "editor" / "strings").mkdir(parents=True)
    # Mix a baked key (sh_category_1), a DOOM 2016 stock key (snapentity_metacategory_toybox), and a mod-owned key.
    (tmp_path / "editor" / "strings" / "en.json").write_text(json.dumps({
        "sh_category_1": "Edited Custom",
        "snapentity_metacategory_toybox": "Edited Toybox",
        "mod_owned_label": "My Demon",
    }), encoding="utf-8")
    (tmp_path / "entities").mkdir()
    (tmp_path / "entities" / "test.decl").write_text(
        '{\n\tedit = {\n'
        '\t\ta = "#str_sh_category_1";\n'
        '\t\tb = "#str_snapentity_metacategory_toybox";\n'
        '\t\tc = "#str_mod_owned_label";\n'
        '\t}\n}\n',
        encoding="utf-8",
    )
    view = A.EngineView(tmp_path)
    assert "sh_category_1" not in view.own_keys
    assert "mod_owned_label" in view.own_keys
    out = view.text(f"generated/decls/entitydef/mods/{S}/test.decl")
    assert 'a = "#str_sh_category_1";' in out
    assert f'c = "#str_{S}_mod_owned_label";' in out
    # When strkeys_game.h is available from SNAPHAK_PRODUCT_ROOT, DOOM 2016 stock keys are also unsalted.
    if A.is_stock_string_key("snapentity_metacategory_toybox"):
        assert "snapentity_metacategory_toybox" not in view.own_keys
        assert 'b = "#str_snapentity_metacategory_toybox";' in out
        # The table holds whole keys of every prefix; a key is read in each form an author writes it.
        assert A.string_key_author("#str_snapentity_metacategory_toybox") == ("str", "snapentity_metacategory_toybox")
        assert A.string_key_author("swf_guis_bfgmarq3") == ("raw", "swf_guis_bfgmarq3")
    assert A.string_key_author("#swf_guis_bfgmarq3") == ("raw", "swf_guis_bfgmarq3")
    assert A.string_key_author("#str_mod_owned_label") == ("own", "mod_owned_label")
    assert A.string_key_author("mod_owned_label") == ("own", "mod_owned_label")
    assert A.string_key_author("#STR_SH_Category_1") == ("str", "SH_Category_1")


def test_author_modjson_rewrites_editor_values_and_preserves_keys():
    names = A.ModNames(S)
    names.add("entities/boss.decl")
    names.add("images/icon.bimage")
    names.own_keys.add("boss_name")
    doc = {
        "name": "T",
        "description": f"mods/{S}/boss",
        "tags": ["materials/tutorial"],
        "editor": {
            "tiles": {
                "effects/keep_key_unmodified": {
                    "entity": f"mods/{S}/boss",
                    "icon": f"mods/{S}/icon.tga",
                    "title": f"#str_{S}_boss_name",
                }
            },
            "sheets": {
                "materials/prop_key": [
                    {"label": f"#str_{S}_boss_name", "ref": f"mods/{S}/boss"}
                ]
            },
        },
        "snapmap-plus": {"format": 2, "salt": S},
    }
    out = A.author_modjson(names, doc)
    assert out["description"] == doc["description"] and out["tags"] == doc["tags"]
    # Object keys inside editor are preserved verbatim (not prefixed with native:)
    assert "effects/keep_key_unmodified" in out["editor"]["tiles"]
    tile = out["editor"]["tiles"]["effects/keep_key_unmodified"]
    assert tile == {"entity": "entities/boss", "icon": "images/icon.tga", "title": "#str_boss_name"}
    assert "materials/prop_key" in out["editor"]["sheets"]
    assert out["editor"]["sheets"]["materials/prop_key"] == [{"label": "#str_boss_name", "ref": "entities/boss"}]


def test_particle_and_effect_with_one_name_use_their_own_folders():
    from mounts.sdk.doom2016.modfolder.authoring import ModNames, author_text

    names = ModNames("abcd1234")
    names.add("effects/fx/wave.decl")
    names.add("particles/fx/wave.decl")
    text = 'fxDecl = "mods/abcd1234/fx/wave"; declPrt = "mods/abcd1234/fx/wave";'
    assert author_text(names, text, "test") == 'fxDecl = "effects/fx/wave"; declPrt = "particles/fx/wave";'
