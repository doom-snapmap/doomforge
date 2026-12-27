"""A pack member's layered files (doomforge.eternal.emit.pack) and a cut model brought within 2016's 64 shown
surfaces (doomforge.eternal.rules.gore.masks.fit). No game input."""

import pytest

from mounts.doom_eternal.eternal.emit.base import Carried
from mounts.doom_eternal.eternal.emit.pack import LayeredFiles
from mounts.doom_eternal.eternal.rules.gore import masks


def test_pack_skin_binds_mesh_ancestors_preview_and_cut_references_together(tmp_path):
    from types import SimpleNamespace
    from mounts.sdk.doom2016.modfolder.names import NameMap
    from mounts.doom_eternal.eternal.emit.variants import bind_skin

    names = NameMap("abcd1234")
    mesh = "md6/common/m.md6mesh"
    actor = "actor.md6"
    files = LayeredFiles({})
    member = SimpleNamespace(owner="new-body", names=names, recipe={"entity": {"model": actor}},
                             side=tmp_path / "test", report={"material_remaps": {mesh: {}}}, files=files)
    path = names.mesh_path(mesh)
    files[path] = Carried(path, b"geometry", "mesh", "converted")
    for name, cmd, target in [("base.md6", "mesh", mesh), ("parent.md6", "inherit", "base.md6"),
                              (actor, "inherit", "parent.md6"), ("editor_snapeditor.md6", "mesh", mesh)]:
        path = names.decl_path("md6def", name)
        text = 'init { ' + cmd + ' "' + names.salted(target) + '" }'
        files[path] = Carried(path, text.encode(), "decl", "animlayer")
    side = tmp_path / "test.sync-expected.json"
    side.write_bytes(b'["mods/abcd1234/base.md6", "mods/abcd1234/base.md6_extra"]')
    bind_skin(member)
    assert names.mesh_path(mesh) not in files
    assert files[names.mesh_path("md6/skins/new_body/common/m.md6mesh")].body == b"geometry"
    for name in ("skins/new_body/base.md6", "skins/new_body/parent.md6", actor, "editor_snapeditor.md6"):
        assert b"/skins/new_body/" in files[names.decl_path("md6def", name)].body
    assert side.read_bytes() == b'["mods/abcd1234/skins/new_body/base.md6", "mods/abcd1234/base.md6_extra"]'


def test_a_member_sees_the_pack_but_owns_only_its_files():
    pack = {"a": Carried("a", b"1", "decl", "emitter")}
    mine = LayeredFiles(pack)
    mine["b"] = Carried("b", b"2", "decl", "emitter")
    assert "a" in mine and "b" in mine and mine.get("a").body == b"1" and mine["a"].body == b"1"
    assert list(mine) == ["b"] and [c.path for c in mine.values()] == ["b"] and len(mine) == 1
    assert mine.get("zz") is None and not dict.__contains__(mine, "a")


def test_shared_body_material_uses_the_packs_bake_only_for_unbound_meshes():
    from types import SimpleNamespace
    from mounts.doom_eternal.eternal.emit.stages.board import _share_body_pages

    baked = {"kind": "body", "part": "metal"}
    other = {"kind": "body", "part": "explicit"}
    owner = SimpleNamespace(vt_materials={"metal": baked, "cap": {"kind": "wounds"}},
                            mesh_materials={"a": ["metal", "cap"]})
    missing = SimpleNamespace(vt_materials={}, mesh_materials={"b": ["Metal", "cap"]})
    explicit = SimpleNamespace(vt_materials={"metal": other}, mesh_materials={"c": ["metal"]})
    unrelated = SimpleNamespace(vt_materials={}, mesh_materials={"d": ["fabric"]})
    _share_body_pages([missing, owner, explicit, unrelated])
    assert missing.vt_materials == {"metal": baked}
    assert explicit.vt_materials["metal"] is other
    assert unrelated.vt_materials == {}


def test_shared_source_teleport_has_one_height_setting_per_placement():
    from types import SimpleNamespace
    from mounts.doom_eternal.eternal.rules.chassis.aibuild import _spawn_name

    a = SimpleNamespace(spawn_fx="fx/spawn_demo", entity="ai/demo/short")
    b = SimpleNamespace(spawn_fx="fx/spawn_demo", entity="ai/demo/tall")
    assert _spawn_name(a) != _spawn_name(b)
    assert _spawn_name(a) == "fx/spawn_demo/ai/demo/short"
    assert _spawn_name(SimpleNamespace(spawn_fx="")) == ""


def test_shared_virtual_page_carries_its_own_program_and_wound_layout():
    from types import SimpleNamespace
    from mounts.doom_eternal.eternal.emit.stages.board import BoardStage, _bind_board_materials

    def member(owner, part):
        row = dict(name=part, material="shared", blood=owner)
        return SimpleNamespace(recipe={"demon": owner}, vt_layout={"materials": [row]},
                               vt_materials={}, mesh_materials={"a": ["shared"]})

    a, b = member("a", "cap"), member("b", "derived")
    manifest = {"materials": [{"name": "a/cap", "kind": "wound"}]}
    names = {("a", "cap"): "a/cap", ("b", "derived"): "a/cap"}
    _bind_board_materials([a, b], manifest, names, "family")
    assert a.vt_materials["shared"] == b.vt_materials["shared"]
    assert b.vt_materials["shared"]["part"] == "cap"
    assert b.vt_materials["shared"]["layout"]["blood"] == "a"
    assert b.vt_layout["materials"][0]["blood"] == "b"
    b.pack = SimpleNamespace(members=[a, b])
    assert BoardStage._board_source(b, b.vt_materials["shared"]) is a


def test_shared_fragment_paths_distinguish_material_and_local_pose_changes():
    from mounts.doom_eternal.eternal.rules.gore.breakables import cooked_model_name

    source = "models/parts/shared"
    first = cooked_model_name(source, b"flesh:pose1")
    assert first == cooked_model_name(source, b"flesh:pose1")
    assert first != cooked_model_name(source, b"metal:pose1")
    assert first != cooked_model_name(source, b"flesh:pose2")


def _surface(name, triangles):
    return {"name": name, "verts": [0] * (3 * triangles), "idx": tuple(range(3 * triangles)), "nf": triangles}


def test_fit_leaves_a_model_within_the_limit_alone():
    surfaces = [_surface("skin", 10), _surface("skin@a", 4)]
    bindings = {"skin": b"m", "skin@a": b"m"}
    assert masks.fit(surfaces, bindings, 64) == (surfaces, bindings, [])


def test_fit_merges_unaddressed_surfaces_only_when_visibility_and_material_match():
    names = ["kit", "a", "b", "c", "d@cut", "e@cut", "f@leg"]
    surfaces = [_surface(name, 1) for name in names]
    bindings = {name: b"metal" if name == "c" else b"skin" for name in names}
    out, materials, merged = masks.fit(surfaces, bindings, 5, protected={"kit"})
    assert set(materials) == {"kit", "a", "c", "d@cut", "f@leg"}
    assert [row["wounds_no_longer_hiding"] for row in merged] == [[], []]
    assert sum(s["nf"] for s in out) == len(names)
    assert out[1]["idx"] == (0, 1, 2, 3, 4, 5)
    assert len(bindings) == len(surfaces) == len(names)


def test_fit_folds_the_cheapest_cells_and_never_hides_more():
    surfaces = [_surface("skin", 100), _surface("skin@a", 40), _surface("skin@b", 30), _surface("skin@a+b", 2),
                _surface("plate@a", 5), _surface("plate", 50)]
    bindings = {s["name"]: (b"p" if s["name"].startswith("plate") else b"m") for s in surfaces}
    out, bind, merged = masks.fit(surfaces, bindings, 5)
    names = [s["name"] for s in out]
    # the 2-triangle cell both wounds hide is folded into a cell one of them hides: its skin stays for the other
    assert "skin@a+b" not in names and len(out) == 5 and set(bind) == set(names)
    assert merged == [{"cell": "skin@a+b", "into": "skin@a", "triangles": 2, "wounds_no_longer_hiding": ["b"]}]
    assert next(s for s in out if s["name"] == "skin@a")["nf"] == 42
    assert sum(s["nf"] for s in out) == sum(s["nf"] for s in surfaces)          # no triangle is lost
    out, bind, merged = masks.fit(surfaces, bindings, 3)
    assert len(out) == 3 and sum(s["nf"] for s in out) == sum(s["nf"] for s in surfaces)
    for fold in merged:                                                          # a fold only goes to fewer wounds
        assert set(masks.cell_wounds(fold["into"])) < set(masks.cell_wounds(fold["cell"]))
    assert masks.cell_wounds("skin@a+b@c") == ["a", "b", "c"]


def test_a_pack_composes_the_kill_md6defs_two_members_write_and_refuses_any_other_differ():
    """R-SK1: a pack serves every member what its own emit serves. The player body's md6Def both members' kills extend is
    composed from both; a file with no composition rule stays in ``differs`` and refuses the pack's emit."""
    from mounts.doom_eternal.eternal.emit.publication import refusals
    from mounts.doom_eternal.eternal.emit.base import Carried
    from mounts.doom_eternal.eternal.emit.pack import Pack

    def body(clip):
        return ('{\n\tinit {\n\t}\n\tevents {\n\t\tanim "%s" {\n\t\t\tevent "ae_syncEnd" {\n\t\t\t\tframe 4\n'
                '\t\t\t}\n\t\t}\n\t}\n}\n' % clip).encode()
    p = Pack.__new__(Pack)
    p.composed, p.not_composed = {}, []
    path = "generated/decls/md6def/mods/abcdefgh/player/human/base/tp_body.md6.decl"
    first, later = Carried(path, body("k/t/kill.md6anim"), "decl", "emitter"), Carried(path, body("k/a/cut.md6anim"),
                                                                                       "decl", "emitter")
    c = p.compose(first, later)
    assert c is not None and b"k/t/kill.md6anim" in c.body and b"k/a/cut.md6anim" in c.body
    assert p.composed == {path: 2}
    mat = "generated/decls/material/mods/abcdefgh/effect/x.decl"
    assert p.compose(Carried(mat, b"{ a }", "decl", "emitter"), Carried(mat, b"{ b }", "decl", "emitter")) is None
    report = {"differs": [{"path": mat, "kept": "tyrant", "other": "arachnotron"}],
              "members": {"tyrant": {"ledger": {"gate": "pass"}}, "arachnotron": {"ledger": {"gate": "fail", "unhandled": 3}}}}
    why = refusals(report)
    assert len(why) == 2 and "write differently" in why[0] and "arachnotron's coverage ledger" in why[1]
    assert refusals({"differs": [], "members": {"tyrant": {"ledger": {"gate": "pass"}}}}) == []


def test_a_decl_one_member_converts_with_a_reference_the_other_could_not_carry_is_composed():
    """R-RF1: the Soldier's closure follows only the inherit of the shared weapon/ai/assault_rifle, so its generator drops
    the rifle ammo the Arachnotron's closure carries; the pack carries that ammo, and the text naming it serves both."""
    from mounts.doom_eternal.eternal.emit.pack import Pack

    p = Pack.__new__(Pack)
    p.composed, p.not_composed, p.salt = {}, [], "abcdefgh"
    ammo = "generated/decls/ammo/mods/abcdefgh/ammo/ai/rifle.decl"
    p.files = {ammo: Carried(ammo, b"{ }", "decl", "emitter")}
    path = "generated/decls/weapon/mods/abcdefgh/weapon/ai/assault_rifle.decl"
    full = (b'{\n\tedit = {\n\t\tnumHands = 2;\n\t\tinitialAmmoDecl = "mods/abcdefgh/ammo/ai/rifle";\n'
            b'\t\tvalidAmmoClips = {\n\t\t\tnum = 1;\n\t\t\titem[0] = {\n\t\t\t\tvalidAmmoDecl = "mods/abcdefgh/ammo/ai/rifle";\n'
            b'\t\t\t\tclipSize = 40;\n\t\t\t}\n\t\t}\n\t}\n}\n')
    lean = (b'{\n\tedit = {\n\t\tnumHands = 2;\n\t\tvalidAmmoClips = {\n\t\t\tnum = 1;\n\t\t\titem[0] = {\n'
            b'\t\t\t\tclipSize = 40;\n\t\t\t}\n\t\t}\n\t}\n}\n')
    for first, later in ((full, lean), (lean, full)):
        c = p.compose(Carried(path, first, "decl", "emitter"), Carried(path, later, "decl", "emitter"))
        assert c is not None and c.body == full
    # a value of its own that differs, or a reference the pack does not carry, is no composition
    other = lean.replace(b"clipSize = 40", b"clipSize = 30")
    assert p.compose(Carried(path, full, "decl", "emitter"), Carried(path, other, "decl", "emitter")) is None
    p.files = {}
    assert p.compose(Carried(path, full, "decl", "emitter"), Carried(path, lean, "decl", "emitter")) is None


def test_a_pack_member_reads_its_binaries_with_its_own_ledger(monkeypatch):
    """R-RF1: a pack member's begin-time reads (the model kits read every entityDef of the closure) go to that member's
    ledger, which begin closes again so the next member begins with its own and stages() opens it again."""
    from types import SimpleNamespace

    import mounts.doom_eternal.eternal.ledger.collect as collect
    from mounts.sdk.core.ledger.ledger import active
    from mounts.doom_eternal.eternal.emit import emitter as E
    from mounts.doom_eternal.eternal.emit.stages import ledger as LS

    class FakeLedger:
        def __init__(self, demon, *_a, **_k):
            self.ledger = SimpleNamespace(demon=demon)

        def enumerate(self):
            pass

    monkeypatch.setattr(collect, "EternalLedger", FakeLedger)
    monkeypatch.setattr(LS, "_sdk_lua", lambda: "sdk")
    seen = {}

    def member(demon):
        em = E.Emitter.__new__(E.Emitter)
        em.pack, em.log, em.report = object(), lambda *_: None, {}
        em.recipe = {"demon": demon, "md6defs": {}, "meshes": [], "skeletons": []}
        em.salt, em.salt_reused, em.out, em.inventory_path = "abcdefgh", True, "out", "inventory"
        em._load = lambda: None
        em._convert_binaries = lambda: seen.setdefault(demon, active())
        em._blade = lambda: None
        return em

    a, b = member("a"), member("b")
    a.begin()
    b.begin()
    assert seen["a"].demon == "a" and seen["b"].demon == "b" and active() is None
    from mounts.doom_eternal.eternal.emit.pack import _plan_boards

    a._board_plan = lambda: seen.setdefault("plan_a", active())
    b._board_plan = lambda: seen.update(plan_b=active())
    assert _plan_boards([a, b]) == [a]
    assert seen["plan_a"] is seen["a"] and seen["plan_b"] is seen["b"] and active() is None

    def bad_plan():
        assert active() is seen["b"]
        raise ValueError("invalid plan")

    b._board_plan = bad_plan
    with pytest.raises(ValueError, match="invalid plan"):
        _plan_boards([b])
    assert active() is None
    a._ledger_open()
    assert active().demon == "a"
    a._ledger_close()
    assert active() is None

    failed = member("c")

    def fail_conversion():
        raise ValueError("invalid mesh")

    failed._convert_binaries = fail_conversion
    with pytest.raises(ValueError, match="invalid mesh"):
        failed.begin()
    assert active() is None
