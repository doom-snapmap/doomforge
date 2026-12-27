from dataclasses import replace
from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.package import load
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import effects, legacy_fx, particles, preview_fx, render_preview
from mounts.doom_dark_ages.darkages.extract import model_binding
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.anim import decltree
from mounts.sdk.doom2016.model.skeleton_edit import joint_table
from mounts.sdk.doom2016.units import metres_to_units


def test_missing_authored_preview_identifies_the_asset():
    model = parse('{ edit = { aliasMap = { "model_viewer/idle" = "missing"; "combat/idle" = "other"; } } }')
    catalog = SimpleNamespace(find=lambda *_: None, level_assets=lambda *_: {})
    with pytest.raises(ValueError, match="model_viewer/idle references a missing animation: missing"):
        render_preview._idle(catalog, model, None, [])


def test_preview_does_not_omit_an_effect_with_a_missing_socket(tmp_path):
    row = parse('{ name = "eye light"; tagNames = { num = 1; item[0] = "eye"; } }')
    with pytest.raises(ValueError, match="eye light.*missing model tags: eye"):
        preview_fx.Preview(rows=[row]).write(tmp_path, None, "idle", set())


def test_one_source_event_emits_its_native_condition_once(monkeypatch, tmp_path):
    source = SimpleNamespace(actor="test", events={"idle": []})
    cmd = {}
    for idx in (1, 2):
        source.events["idle"].append({"id": idx, "frame": 5., "row": idx, "handle": "ae_startFX",
                                     "enabled": True, "arguments": [{"fxCondition_t": "FX_CINEMATIC_20"}]})
        cmd["idle", idx] = ("ae_startFX", [("fxCondition_t", "FX_CINEMATIC_20")])
    monkeypatch.setattr(legacy_fx, "actor_rows", lambda *_: ("", ()))
    converted = SimpleNamespace(actor_fx=None, commands=cmd)
    plan = preview_fx.resolve(None, tmp_path, parse("{}"), "idle", 10, 30, source, converted)
    assert plan.calls == [(5, "start", "FX_CINEMATIC_20")] * 2


@pytest.mark.mounted
@pytest.mark.parametrize("viewer", [True, False], ids=["authored_viewer", "actor_without_viewer"])
def test_elemental_preview_carries_only_its_idle_effects(tmp_path, viewer):
    try:
        mount = SOURCE.open_package(load("cosmic-elemental"))
    except SourceError as exc:
        pytest.skip(str(exc))
    with mount as catalog:
        source = effects.read_presentation(catalog, "ai/superheavy/painelemental")
        data, mesh = model_binding(catalog, source.model)
        model = parse(data.decode("utf-8-sig"))
        skeleton, surfaces = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        draws = default_surfaces(surfaces, data.decode("utf-8-sig"))
        if not viewer:
            model.find("edit", "aliasMap").remove('"model_viewer/idle"')
        alias = "model_viewer/idle" if viewer else "combat/idle"
        idle = unquote(model.scalar("edit", "aliasMap", f'"{alias}"'))
        selected = replace(source, events={idle: source.events.get(idle, [])})
        fx, commands, _, cues = particles.actor_presentation(catalog, tmp_path, selected, effects.tags(model))
        converted = SimpleNamespace(actor_fx=fx, commands=commands, effect_cues=cues)
        tile = parse('{ edit = { renderInfo = { } eventInfo = { } } }')
        for name in ("meshes", "animations", "decls/animweb"):
            (tmp_path/name).mkdir(parents=True)
        receipt = render_preview.write(catalog, tmp_path, "test0001", model, skeleton, draws,
                                       {d.material: d.material for d in draws}, tile, presentation=(source, converted))
        if viewer:
            from mounts.sdk.core.decl.decltext import write
            from mounts.doom_dark_ages.darkages.animation_assets import verify_preview
            templates = tmp_path / "editor/templates"
            templates.mkdir(parents=True)
            (templates / "encounter.decl").write_text(write(tile), encoding="utf-8")
            assert verify_preview(catalog, model, tmp_path, receipt) == {"source": idle, "joints": 227, "frames": 60}
            with pytest.raises(ValueError, match="source selects model_viewer/idle"):
                verify_preview(catalog, model, tmp_path, {**receipt, "alias": "combat/idle"})
            path = tmp_path / "animations/editor_preview.bmd6anim"
            path.write_bytes(path.read_bytes()[:-1])
            with pytest.raises(ValueError, match="cooked Toybox animation"):
                verify_preview(catalog, model, tmp_path, receipt)
    preview = decltree.parse_text((tmp_path/"meshes/editor_preview.md6.decl").read_text())
    native = preview.find("events").find("anim", "animations/editor_preview.md6anim")
    if viewer:
        assert receipt["alias"] == alias and not (native and native.children)
        fx = unquote(tile.scalar("edit", "fxInfo", "fxDecl"))
        rows = items(parse((tmp_path / (fx + ".decl")).read_text()).find("edit", "editEvents"))
        assert len(rows) == 1 and rows[0].scalar("type") == '"FX_LIGHT"'
        assert [unquote(tag.value) for tag in items(rows[0].get("tagNames"))] == ["fx_eye"]
        return
    scheduled = [(int(e.value("frame")), e.name, e.value("fxCondition_t")) for e in native.children]
    assert {name for _, name, _ in scheduled} == {"ae_startFX", "ae_stopFX"}
    assert [fr for fr, op, slot in scheduled if slot == "FX_CINEMATIC_20" and op == "ae_startFX"] == [5, 61]
    assert {fr for fr, _, slot in scheduled if slot != "FX_CINEMATIC_20"} == {5, 61, 124, 176}
    ref = unquote(tile.scalar("edit", "fxInfo", "fxDecl"))
    rows = items(parse((tmp_path/(ref + ".decl")).read_text()).find("edit", "editEvents"))
    assert all("BUFF" not in c for row in rows for c in legacy_fx.conditions(row, "startCondition"))
    light, = [r for r in rows if legacy_fx.conditions(r, "startCondition") == ("FX_NONE",)]
    assert light.scalar("type") == '"FX_LIGHT"' and light.scalar("looping") == "true"
    assert float(light.scalar("lightParms", "radius", "x")) == pytest.approx(metres_to_units(1.5))
    assert (tmp_path / (unquote(light.scalar("lightParms", "lightMtr"))+".decl")).is_file()
    mouth, = [r for r in rows if r.scalar("particleParms", "declPrt", default="").endswith('ambient_mouth"')]
    assert float(mouth.scalar("duration")) == 1.8 and float(mouth.scalar("rotOffsetAngles", "pitch")) == 100
    assert float(mouth.scalar("offset", "z")) == pytest.approx(metres_to_units(-.3))
    props = preview.find("props").find("prop", "_info")
    parents = {t.name: decltree.unq(t.value("parent")) for t in props.all("tag")}
    assert parents == {"fx_eye": "eye_result_md", "fx_mouth": "body_part01_md"}
    bones = dict(joint_table((tmp_path/"meshes/editor_preview.bmd6skl").read_bytes()))
    assert set(parents.values()) <= bones.keys() and "spit_lostsoul" not in parents
    assert receipt["effects"]["rows"] == len(rows)
    assert any("spatial_strip" in r.get("host_driven_paths", ()) for r in receipt["effects"]["limits"])
