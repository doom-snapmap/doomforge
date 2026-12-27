import pytest

from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.doom_eternal.eternal.rules.animation.inherited import flatten, inherit_events


def test_variant_merges_at_source_precision_and_retains_duplicate_local_events():
    def event(name, frame, row):
        return f'event "{name}" {{\nframe {frame}\nrow {row}\n}}\n'

    def events(*rows):
        return 'events { anim "lash" {\n' + "".join(rows) + '} }'

    parent = '{' + events(event("hit", 1, 2), event("context", 0.9977, 12)) + '}'
    child = '{init { inherit "base" }' + events(
        event("new", 1.0, 2), event("notify", 1, 2), event("fx", 1, 12)) + '}'
    seeded = inherit_events(child, parent)
    assert inherit_events(seeded, parent) == seeded

    def commands(text):
        clip = parse_text(text).find("events").find("anim", "lash")
        return [e.name for e in clip.all("event")]

    assert commands(seeded) == ["new", "notify", "fx", "context"]
    assert commands(flatten([("child", child), ("base", parent)])) == commands(seeded)
    # A control trimmed after source resolution must not reappear at bind.
    sync = '{init { inherit "base" }' + events(event("sync", 3, 0)) + '}'
    assert commands(flatten([("child", sync), ("base", parent)], resolved_events=True)) == ["sync"]


def test_variant_gets_inherited_damage_mesh_tags_and_only_one_event_list_per_clip():
    base = """{
        init {
            mesh "body.md6mesh"
        }
        jointGroups {
            damageGroup "chest" { origin spine }
            hitTestGroup "head" { eyes }
        }
        props {
            prop "_info" {
                tag "root" { parent "origin" }
                tag "tip" { parent "hand" }
            }
        }
        events {
            anim "raise" { event "old" {} }
            anim "idle" {}
        }
        aliases {
            alias {
                name "turn"
                anim "left"
            }
            alias {
                name "step"
                anim "right"
            }
        }
        meshKits { Gore 2 {} }
    }"""
    body = """{
        init { inherit "base" }
        jointGroups { hitTestGroup "head" { brow } }
        props { prop "_info" { tag "tip" { parent "wrist" } } }
        events { anim "raise" { event "new" {} } }
        aliases {
            alias {
                name "turn"
                anim "back"
            }
        }
    }"""
    child = """{
        init { inherit "body" }
        meshKits { Gore 1 {} }
        props { prop "_info" { tag "extra" { parent "origin" } } }
    }"""
    model = parse_text(flatten([("child", child), ("body", body), ("base", base)]))
    assert model.find("init").find("mesh").name == "body.md6mesh"
    assert model.find("init").find("inherit") is None
    assert model.find("jointGroups").find("damageGroup", "chest").find("origin")
    assert model.find("jointGroups").find("hitTestGroup", "head").find("brow")
    tags = model.find("props").find("prop", "_info").all("tag")
    assert [(n.name, n.find("parent").name) for n in tags] == [
        ("root", "origin"), ("tip", "wrist"), ("extra", "origin")]
    assert [a.name for a in model.find("events").all("anim")] == ["raise", "idle"]
    assert model.find("events").find("anim", "raise").find("event").name == "new"
    assert [a.find("anim").name for a in model.find("aliases").all("alias")] == ["back", "right"]
    assert [k.name for k in model.find("meshKits").all("Gore")] == ["1"]
    with pytest.raises(ValueError, match="incomplete model chain"):
        flatten([("child", child), ("body", body)])
