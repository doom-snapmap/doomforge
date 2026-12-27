"""Timed inventory effects use the live after_damage payload."""

import subprocess
from types import SimpleNamespace

import pytest

from mounts.sdk.core import paths
from mounts.doom_eternal.eternal.emit.stages.brain import _inventory_effects
from mounts.doom_eternal.eternal.read import decls


def test_only_landed_damage_from_the_owning_mod_grants_the_item(tmp_path, monkeypatch):
    host = paths.lua_host()
    if not host.is_file():
        pytest.skip("Lua test host is not built")
    row = SimpleNamespace(scalar=lambda *args: '"timed/slow"')
    source = SimpleNamespace(tree=lambda *args: row, has=lambda *args: True)
    monkeypatch.setattr(decls, "EternalDecls", lambda inventory: source)
    names = SimpleNamespace(salted=lambda key: "mods/thispack/" + key)
    lua = _inventory_effects({"inventory_modifiers": ["damage/bite"]}, None, names)
    harness = tmp_path / "after_damage.lua"
    harness.write_text("""
local handler, grants = nil, 0
on = {after_damage = function(key, fn) handler = fn end}
local victim = {run_event = function(self, event, item, count)
    assert(event == "giveInventoryItem" and item == "mods/thispack/timed/slow" and count == 1)
    grants = grants + 1
end}
""" + lua + """
handler(victim, {damage="mods/elsewhere/damage/bite", dealt=25})
handler(victim, {damage="damage/bite", dealt=25})
handler(victim, {damage="mods/thispack/damage/bite", dealt=0, amount=25})
assert(grants == 0)
handler(victim, {damage="mods/thispack/damage/bite", dealt=25})
assert(grants == 1)
""", encoding="utf-8")
    subprocess.run([host, harness], check=True)
