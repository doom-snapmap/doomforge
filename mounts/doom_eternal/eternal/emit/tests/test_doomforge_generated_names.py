"""The tables the emitter generates beside a demon's brain carry the names the demon's own Lua asks for (R-UC1).

The Soldier's package is ``soldier_blaster`` and its brain ``soldier``: the emitter named its gore, sync and
breakables tables by the package id while its spec and entry asked for ``soldier_*``, so all three were lost in every
mode. Every package's own Lua (``doomforge/demons/<demon>/lua``) is read here for each literal naming a generated
table, and the emitter's name for that kind must be it. No emit is needed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from mounts.doom_eternal.eternal.emit.base import load_recipe
from mounts.doom_eternal.eternal.emit.stages.brain import BrainStage
from mounts.doom_eternal.eternal.rules.brain import scripts as BS

DEMONS = Path(__file__).resolve().parents[3] / "packages" / "demons"
PACKAGES = sorted(p.parent.name for p in DEMONS.glob("*/package.json")
                  if json.loads(p.read_text(encoding="utf-8"))["source"]["game"] == "doom-eternal")
ASKED = re.compile(r"""["']([A-Za-z0-9_-]+_(%s))["']""" % "|".join(BS.GENERATED_KINDS))


def _scripted(demon: str) -> dict | None:
    recipe = load_recipe(demon)
    return recipe if "--brain" in ((recipe.get("scripts") or {}).get("args") or []) else None


@pytest.mark.parametrize("demon", PACKAGES)
def test_generated_tables_carry_the_names_the_demons_lua_asks_for(demon):
    recipe = _scripted(demon)
    if recipe is None:
        pytest.skip(f"{demon} carries no brain")
    names = BrainStage._generated_names(SimpleNamespace(recipe=recipe))
    shared = {n[: -len(".lua")] for n in BS.ETERNAL}      # the behaviour library's own modules (eternal_sync)
    asked = [(m.group(1), m.group(2), p.name) for p in sorted((DEMONS / demon / "lua").rglob("*.lua"))
             for m in ASKED.finditer(p.read_text(encoding="utf-8")) if m.group(1) not in shared]
    for name, kind, where in asked:
        assert name == names[kind], f"{demon}: {where} asks for {name}; the emitter writes the {kind} table as {names[kind]}"


def test_the_brain_name_is_the_spec_modules_not_the_package_id():
    brain = json.loads((DEMONS / "soldier_blaster" / "brain.json").read_text(encoding="utf-8"))
    assert brain["demon"] == "soldier_blaster"
    assert BS.brain_name(brain) == "soldier"
    assert {k: BS.generated_module(brain, k) for k in BS.GENERATED_KINDS} == {
        "gore": "soldier_gore", "sync": "soldier_sync", "destructibles": "soldier_destructibles",
        "wound_pains": "soldier_wound_pains"}
    with pytest.raises(BS.ScriptsError):
        BS.brain_name({"demon": "x", "library": ["a_brain.lua", "b_brain.lua"]})
