"""Particle material references distinguish a null token from a resource name."""

from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.effects.fxbuild import DEFAULT_STAGE_MATERIAL, _default_material


@pytest.mark.parametrize("properties,material,expected", [
    ("", "", f'"{DEFAULT_STAGE_MATERIAL}"'),
    ("", "material = NULL;", f'"{DEFAULT_STAGE_MATERIAL}"'),
    ("", 'material = "effect/test";', '"effect/test"'),
    ("newSystem = true;", "material = NULL;", "NULL"),
    ("light = { isLight = true; }", "material = NULL;", "NULL"),
])
def test_legacy_material_default(properties, material, expected):
    stage = parse("{ " + properties + " systemProperties = { " + material + " } }")
    _default_material(SimpleNamespace(note=lambda *args: None), stage, "example")
    assert stage.scalar("systemProperties", "material") == expected


@pytest.mark.parametrize("material,expected", [
    ("", f'"{DEFAULT_STAGE_MATERIAL}"'),
    ('material = "effect/test";', '"effect/test"'),
])
def test_new_material_default(material, expected):
    stage = parse("{ newSystem = true; systemPropertiesNEW = { " + material + " } }")
    _default_material(SimpleNamespace(note=lambda *args: None), stage, "example")
    assert stage.scalar("systemPropertiesNEW", "material") == expected
    assert stage.get("systemProperties") is None
