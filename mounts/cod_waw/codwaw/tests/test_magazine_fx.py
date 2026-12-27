"""Regress the tactical reload selecting the empty clip after every brass ejection."""
from types import SimpleNamespace

from mounts.cod_waw.codwaw import effects, impactfx
from mounts.sdk.core.decl.decltext import parse


def test_firing_starts_both_effects_at_their_own_tags(tmp_path, monkeypatch):
    def effect(asset):
        return SimpleNamespace(stages=(SimpleNamespace(kind="sound", asset=asset),))

    fields = {"viewFlashEffect": "muzzle", "worldFlashEffect": "muzzle",
              "viewShellEjectEffect": "eject", "worldShellEjectEffect": "eject",
              "impactType": "bullet_small"}
    graph = {"muzzle": effect("muzzle-sound"), "eject": effect("case-sound")}
    monkeypatch.setattr(effects, "_graph", lambda *_: graph)
    monkeypatch.setattr(impactfx, "write_impacts", lambda *_: ({}, {}))
    weapon = SimpleNamespace(name="fixture", fields=fields)
    slots = effects.write_weapon_fx([], weapon, tmp_path, "01234567", zones=[], iwd=None,
                                    material_map={}, sound_map={n: "sounds/" + n for n in ("muzzle-sound", "case-sound")})
    for slot in ("weaponFX", "thirdPersonWeaponFX"):
        tree = parse((tmp_path / (slots[slot] + ".decl")).read_text())
        rows = tree.get("edit").get("editEvents")
        for i, (tag, sound) in enumerate((("tag_flash", "muzzle-sound"), ("tag_brass", "case-sound"))):
            event = rows.get(f"item[{i}]")
            assert event.get("tagNames").get("item[0]").value == f'"{tag}"'
            assert event.get("startCondition").get("item[0]").value == '"FX_WEAPON_START_FIRE"'
            assert event.get("soundParms").get("sound").value == f'"sounds/{sound}"'
