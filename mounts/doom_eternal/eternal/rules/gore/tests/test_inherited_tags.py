"""A child rig inherits the parent tags and may replace a named frame."""
from types import SimpleNamespace

from mounts.doom_eternal.eternal.rules.gore import breakables


def test_breakable_tags_come_from_the_same_model_chain_as_the_skeleton(monkeypatch):
    def tag(name, joint):
        return f'tag "{name}" {{ trans (0 0 0) rot (0 0 0 1) parent "{joint}" }}'

    chain = tag("keep", "a") + tag("overridden", "a") + tag("overridden", "b")
    monkeypatch.setattr(breakables, "skeleton_bind", lambda _: {})
    g = SimpleNamespace(model_text=lambda _: chain, md6def_skeleton=lambda _: "s",
                        skeleton_paths={"s": "path"}, body=lambda _: b"")
    ctx = SimpleNamespace(names=SimpleNamespace(md6="model.md6"), demon="test")
    b = breakables.Breakables(ctx, g, None, None)
    assert b.tags["main"]["keep"]["parent"] == "a"
    assert b.tags["main"]["overridden"]["parent"] == "b"
