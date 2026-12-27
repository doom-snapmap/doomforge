from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.decls.keys2016 import Corpus
from mounts.doom_eternal.eternal.rules.chassis.aibuild import build_lasers
from mounts.doom_eternal.eternal.rules.chassis.core import Ctx


@pytest.mark.parametrize("field,carried,in_closure,archive,stock,expected", [
    ("sample/sight", True, True, True, True, '"mods/{{salt}}/converted/sight"'),
    ("sample/sight", False, False, False, True, '"sample/sight"'),
    ("sample/sight", False, False, "placeholder", True, '"sample/sight"'),
    ("sample/sight", False, False, True, True, None),
    ("sample/sight", False, True, False, True, None),
    ("sample/sight", False, False, False, False, None),
    (None, False, False, False, True, None),
    ("", False, False, False, True, None),
])
def test_explicit_pinpoint_borrows_only_an_unresolved_same_named_recipient_ribbon(
        field, carried, in_closure, archive, stock, expected):
    line = f'laserPinpoint_ribbonDecl = "{field}";' if field is not None else ""
    src = SimpleNamespace(tree=lambda *_: parse("{ edit = { " + line + " } }"),
                          has=lambda kind, name: kind == "ribbon2" and name == field and in_closure)
    target = SimpleNamespace(has_name=lambda name, kind: kind == "ribbon" and name == "sample/sight" and stock)
    corpus = Corpus({"names":{}, "types":{"aiComponent_LaserTargeter":{
        "edit":{"block":1, "scalar":0, "enum":[]},
        "edit.laserPinpoint_ribbonDecl":{"block":0, "scalar":1, "enum":[]}}}})
    ctx = Ctx(src, corpus, target, set())
    if carried:
        ctx.carried["ribbon2",field] = "converted/sight"
    ctx.names = SimpleNamespace(lasers="other/source")
    install = SimpleNamespace(decl_key=lambda kind, name: (kind,name) if archive else None,
                              best=lambda ident: object() if archive is True else None)
    ctx.effects = SimpleNamespace(assets=SimpleNamespace(install=install))
    build_lasers(ctx)
    out = ctx.out["aiComponent_LaserTargeter","other/source"]
    assert out.root.scalar("edit", "laserPinpoint_ribbonDecl") == expected
    assert ctx.stock_refs == ({("ribbon", "sample/sight")} if expected == '"sample/sight"' else set())
