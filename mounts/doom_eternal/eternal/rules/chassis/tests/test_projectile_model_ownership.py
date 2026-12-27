from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse, quote
from mounts.doom_eternal.eternal.rules.chassis.core import Ctx, OutDecl
from mounts.doom_eternal.eternal.rules.model import rocket


def test_no_rocket_for_an_unrelated_field_type_or_stock_model():
    ctx = Ctx(None, None, None, set())
    target = quote(ctx.ref(rocket.MD6DEF))
    for kind, name, text in [
        ("entityDef", "future/stock", f'{{ edit = {{ renderModelInfo = {{ model = "{rocket.MD6DEF}"; }} }} }}'),
        ("entityDef", "future/sound", f"{{ edit = {{ sound = {target}; }} }}"),
        ("fx", "future/effect", f"{{ edit = {{ renderModelInfo = {{ model = {target}; }} }} }}"),
    ]:
        ctx.add(OutDecl(kind, name, parse(text), []))
    assert rocket.build(ctx, None, "abcdwxyz") is None


def test_a_carried_template_with_the_model_requires_the_real_archive_asset():
    ctx = Ctx(None, None, None, set())
    ctx.add(OutDecl("entityDef", "future/derived", parse('{ inherit = "mods/{{salt}}/future/template"; }'), []))
    model = quote(ctx.ref(rocket.MD6DEF))
    ctx.add(OutDecl("entityDef", "future/template",
                    parse(f"{{ edit = {{ renderModelInfo = {{ model = {model}; }} }} }}"), []))
    absent = SimpleNamespace(decl_text=lambda *_: None, model=lambda _: None, skeleton=lambda _: None)
    with pytest.raises(ValueError, match="rocket model is not in the archives"):
        rocket.build(ctx, absent, "abcdwxyz")


def test_projectile_retains_a_model_supplied_by_its_animation_table(monkeypatch):
    from mounts.doom_eternal.eternal.rules.chassis import build

    name = "md6def/objects/prop.md6"
    ctx = Ctx(SimpleNamespace(tree=lambda t, n: parse(
        '{ edit = { renderModelInfo = { model = "' + n + '"; } } }')), None, None, set())
    ctx.plan = {"projectile_ents": [name, "md6def/other/prop.md6"]}
    monkeypatch.setattr(build, "_projectile_models", lambda recipe: {name: "objects/prop.md6"})
    monkeypatch.setattr(build, "transform", lambda ctx, root, *args: root)
    build.build_projectile_ents(ctx)
    model = ctx.out["entityDef", name].root.scalar("edit", "renderModelInfo", "model")
    assert model == quote(ctx.ref("objects/prop.md6"))
    assert not ctx.out["entityDef", "md6def/other/prop.md6"].root.scalar("edit", "renderModelInfo", "model")
    assert ctx.projectile_models == {"objects/prop.md6"}
