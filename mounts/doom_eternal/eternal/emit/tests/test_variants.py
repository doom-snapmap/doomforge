from types import SimpleNamespace

from mounts.sdk.doom2016.modfolder.names import NameMap
from mounts.doom_eternal.eternal.emit.base import Carried
from mounts.doom_eternal.eternal.emit.pack import LayeredFiles
from mounts.doom_eternal.eternal.emit.variants import bind_skin


def test_removed_armor_owns_its_cut_mesh_and_shared_sync_participants(tmp_path):
    names = NameMap("abcdefgh")
    root, skin = names.prefix, names.prefix + "skins/child/"
    cut = "md6/cut.md6mesh"
    base = {}
    files = LayeredFiles(base)
    files[names.mesh_path(cut)] = Carried(names.mesh_path(cut), b"armored", "mesh", "converted")
    for name, cls, ref in [("body", "idAI", "helper"), ("helper", "idSyncEntity", "part"),
                          ("part", "idGoreEntity", "part.md6")]:
        path = names.decl_path("entitydef", name)
        text = f'class = "{cls}"; edit = {{ item[0] = "{root}{ref}"; }}'
        files[path] = Carried(path, text.encode(), "decl", "converted")
        base[path] = Carried(path, b"other", "decl", "converted")
    model = names.decl_path("md6def", "part.md6")
    files[model] = Carried(model, f'{{ init {{ mesh "md6/{root}cut.md6mesh" }} }}'.encode(), "decl", "animlayer")
    script = root + "scripts/lib/child_sync.lua"
    files[script] = Carried(script, b'["part"] = { graph = "ai/part" }, ["part"] = false', "script", "converted")
    m = SimpleNamespace(files=files, names=names, owner="child", side=tmp_path / "child",
                        recipe={"entity": {"model": "child.md6"}},
                        report={"material_remaps": {}, "missing_armor": {cut: ["mask"]}})
    bind_skin(m)
    assert (skin + "helper").encode() in files[names.decl_path("entitydef", "body")].body
    assert (skin + "part").encode() in files[names.decl_path("entitydef", skin + "helper")].body
    assert (skin + "part.md6").encode() in files[names.decl_path("entitydef", skin + "part")].body
    assert files[names.decl_path("entitydef", "part")].body == b"other"
    assert (skin + "cut.md6mesh").encode() in files[names.decl_path("md6def", skin + "part.md6")].body
    assert files[script].body == b'["skins/child/part"] = { graph = "ai/part" }, ["part"] = false'


def test_baked_skin_owns_cut_mesh_and_secondary_models_without_rewriting_shared_motion(tmp_path):
    names = NameMap("abcdefgh")
    root = names.prefix
    skin = root + "skins/dark_red/"
    mesh = "md6/body.md6mesh"
    cooked = names.mesh_path(mesh)
    old = {cooked: Carried(cooked, b"base mesh", "mesh", "converted")}
    files = LayeredFiles(old)
    files[cooked] = Carried(cooked, b"red mesh", "mesh", "converted")
    for name, field in (("base.md6", f'mesh "md6/{root}body.md6mesh"'),
                        ("red.md6", f'inherit "{root}base.md6"'),
                        ("cut.md6", f'inherit "{root}base.md6"'),
                        ("red_snapeditor.md6", f'inherit "{root}red.md6"')):
        path = names.decl_path("md6def", name)
        text = f'{{ init {{ {field} skeleton "md6/{root}body.md6skl" }} }}'
        files[path] = Carried(path, text.encode(), "decl", "animlayer")
    entity = names.decl_path("entitydef", "ragdoll")
    text = f'"{root}cut.md6" "{root}cut.md6.foo" "md6/{root}body.md6anim"'
    files[entity] = Carried(entity, text.encode(), "decl", "converted")
    expected = tmp_path / "member.gore-expected.json"
    expected.write_text(f'["{root}cut.md6"]')
    m = SimpleNamespace(files=files, names=names, owner="dark-red", side=tmp_path / "member",
                        recipe={"entity": {"model": "red.md6"}}, report={"material_remaps": {mesh: {}}})

    bind_skin(m)

    assert files[cooked].body == b"base mesh" and cooked not in files.keys()
    assert files[names.mesh_path("md6/" + skin + "body.md6mesh")].body == b"red mesh"
    assert names.decl_path("md6def", "base.md6") not in files
    assert names.decl_path("md6def", "cut.md6") not in files
    assert names.decl_path("md6def", "red_snapeditor.md6") in files
    assert (skin + "base.md6").encode() in files[names.decl_path("md6def", "red.md6")].body
    base = files[names.decl_path("md6def", skin + "base.md6")].body.decode()
    assert f'mesh "md6/{skin}body.md6mesh"' in base
    assert f'skeleton "md6/{root}body.md6skl"' in base
    assert files[entity].body.decode() == text.replace(root, skin, 1)
    assert expected.read_text() == f'["{skin}cut.md6"]'


def test_graph_references_respect_their_decl_type_and_the_helper_sync_table(tmp_path):
    names = NameMap("abcdefgh")
    root = names.prefix
    skin = root + "skins/pale/"
    files = {}
    for kind, name in (("articulatedfigure", "body"), ("animweb", "body"), ("fkgraph", "body"),
                       ("aimovementgraph", "body"), ("goregraph", "ai/part"), ("goregraph", "ai/pale")):
        path = names.decl_path(kind, name)
        files[path] = Carried(path, b"{}", "decl", "converted")
    entity = names.decl_path("entitydef", "actor")
    fields = (f'fkGraph = "{root}body"; animWebs[0] = "{root}body"; articulatedFigure = "{root}body"; '
              f'goreGraph = "{root}ai/part"; factionName = "{root}body"; movementGraph = "{root}body";')
    files[entity] = Carried(entity, fields.encode(), "decl", "converted")
    behavior = names.decl_path("aibehavior", "body")
    links = (f'webNode = "{root}body/pain/front"; webPath = "{root}body/aim"; '
             f'item[0] = "{root}body/run"; entityDef = "{root}body/cut";')
    files[behavior] = Carried(behavior, links.encode(), "decl", "converted")
    script = root + "scripts/lib/part.lua"
    files[script] = Carried(script, b'{ graph = "ai/part", node = "ai/part" }', "script", "converted")
    m = SimpleNamespace(files=files, names=names, owner="pale", side=tmp_path / "member",
                        recipe={"entity": {"model": "pale.md6"}}, report={"material_remaps": {}})
    bind_skin(m)
    assert files[entity].body.decode() == fields.replace(root, skin, 4)
    assert files[behavior].body.decode() == links.replace(root, skin, 3)
    assert names.decl_path("aimovementgraph", "body") in files
    assert names.decl_path("goregraph", "ai/pale") in files
    assert names.decl_path("goregraph", "skins/pale/ai/part") in files
    assert files[script].body == b'{ graph = "skins/pale/ai/part", node = "ai/part" }'


def test_baked_rig_keeps_its_clip_payload_and_its_own_cooked_skeleton(tmp_path):
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container, serialize_2016
    from mounts.sdk.doom2016.model.md6_codec import Md6MeshFile, parse_mesh, serialize_mesh

    names = NameMap("abcdefgh")
    skeleton, mesh = "md6/base.md6skl", "md6/body.md6mesh"
    clip, other = "md6/bend.md6anim", "md6/observer.md6anim"
    base = names.salted(skeleton).encode()
    files = LayeredFiles({})

    def put(path, kind, body, source):
        files[path] = Carried(path, body, kind, "converted", source)

    put(names.skeleton_path(skeleton), "skeleton", b"rig", skeleton)
    put(names.mesh_path(mesh), "mesh", serialize_mesh(Md6MeshFile(skeleton_name=base)), mesh)
    for asset, rig in [(clip, base), (other, b"md6/stock.md6skl")]:
        put(names.anim_path(asset), "anim", serialize_2016(1, 2, rig, (0,)*6, (1,)*6, b"tracks", b"tail"), asset)
    model = names.decl_path("md6def", "actor.md6")
    put(model, "decl", f'init {{ mesh "{names.salted(mesh)}" }} anim "{names.salted(clip)}"'.encode(), "actor.md6")
    m = SimpleNamespace(files=files, names=names, owner="pale", side=tmp_path / "member",
                        recipe={"entity": {"model": "actor.md6"}, "skeletons": [skeleton]},
                        report={"material_remaps": {mesh: {}}, "leg_rig": {"carried": True}})
    bind_skin(m)
    rig = names.salted("md6/skins/pale/base.md6skl")
    assert files[names.skeleton_path(rig)].body == b"rig"
    assert parse_mesh(files[names.mesh_path("md6/skins/pale/body.md6mesh")].body).skeleton_name == rig.encode()
    data = parse_container(files[names.anim_path("md6/skins/pale/bend.md6anim")].body)
    assert (data["skel"], data["blob"], data["trailing"]) == (rig.encode(), b"tracks", b"tail")
    assert b"/skins/pale/bend.md6anim" in files[model].body
    assert parse_container(files[names.anim_path(other)].body)["skel"] == b"md6/stock.md6skl"
    assert names.anim_path(clip) not in files and names.skeleton_path(skeleton) not in files
