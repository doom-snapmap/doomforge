"""Unit tests for core weapon package kind, weapon packs, facets, checklist surfaces, and CLI."""

from __future__ import annotations

import json

import pytest

from mounts import __main__ as cli
from mounts.sdk.core import check as core_check, kinds, package


def _weapon_pkg(tmp_path, ident="test_blaster", **overrides):
    folder = tmp_path / ident
    folder.mkdir(parents=True, exist_ok=True)
    body = {
        "schema": package.SCHEMA,
        "kind": "weapon",
        "id": ident,
        "name": "Test Blaster",
        "description": "Synthetic player weapon package",
        "source": {"game": "doom-eternal", "weapon": "weapon/player/test_blaster"},
        "target": {"game": "doom-2016"},
        "facets": {
            "identity": {"status": "ported"},
            "view_model": {"status": "partial"},
            "world_model": {"status": "open"},
            "motion": {"status": "open"},
            "fire_modes": {"status": "ported"},
            "projectiles": {"status": "ported"},
            "voice": {"status": "open"},
            "hud": {"status": "open"},
            "pickup": {"status": "open"},
        },
    }
    body.update(overrides)
    path = folder / "package.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def test_weapon_facets_and_checklist_surfaces():
    expected_facets = {
        "identity",
        "view_model",
        "world_model",
        "motion",
        "fire_modes",
        "projectiles",
        "voice",
        "hud",
        "pickup",
    }
    assert set(kinds.WEAPON_FACETS) == expected_facets
    areas = {s.area for s in kinds.WEAPON_SURFACES}
    assert {"hands_prop", "hands_subweb", "pickup_row", "picker_row"} <= areas
    assert all(s.who in ("engine", "emit", "lua") for s in kinds.WEAPON_SURFACES)
    assert all(s.proof in ("live", "offline", "stated", "partial", "open") for s in kinds.WEAPON_SURFACES)
    assert set(kinds.KINDS) == {"enemy", "weapon"}
    assert kinds.get_kind("weapon") is kinds.WEAPON_KIND


def test_weapon_package_discovery_and_mod_pack(tmp_path, monkeypatch):
    weapons_dir = tmp_path / "weapons"
    demons_dir = tmp_path / "demons"
    weapons_dir.mkdir()
    demons_dir.mkdir()
    pkg_path = _weapon_pkg(weapons_dir, "alpha_rifle")
    pack_path = weapons_dir / "arsenal.mod.json"
    pack_path.write_text(
        json.dumps({
            "schema": package.MOD_SCHEMA,
            "id": "arsenal",
            "name": "Test Arsenal",
            "packages": ["alpha_rifle"],
        }),
        encoding="utf-8",
    )

    monkeypatch.setattr(package, "DEMONS", demons_dir)
    monkeypatch.setattr(package, "WEAPONS", weapons_dir)
    monkeypatch.setitem(package.KIND_DIRS, "enemy", demons_dir)
    monkeypatch.setitem(package.KIND_DIRS, "weapon", weapons_dir)

    assert package.find("alpha_rifle") == pkg_path
    loaded = package.load("alpha_rifle")
    assert loaded.kind == "weapon" and loaded.id == "alpha_rifle"
    assert package.iter_packages("weapon") == [pkg_path]
    assert package.iter_packages() == [pkg_path]

    mod = package.load_mod("arsenal")
    assert mod.id == "arsenal" and [p.id for p in mod.packages] == ["alpha_rifle"]
    assert isinstance(package.build_target("arsenal"), package.ModSpec)
    assert isinstance(package.build_target("alpha_rifle"), package.Package)


def test_weapon_check_validates_facets_and_missing_refs(tmp_path):
    good = package.load(_weapon_pkg(tmp_path, "good_gun"))
    report = kinds.check_weapon(good, read_source=False)
    assert report["problems"] == []
    assert report["brain_gap"] is None
    assert report["facets"]["fire_modes"] == "ported"

    bad = package.load(
        _weapon_pkg(
            tmp_path,
            "bad_gun",
            target={"game": "quake"},
            facets={
                "identity": {"status": "ported", "recipe": "missing/emit.json"},
                "mind": {"status": "open"},
            },
        )
    )
    bad_report = kinds.check_weapon(bad, read_source=False)
    text = "\n".join(bad_report["problems"])
    assert "target.game is quake" in text
    assert "facets.mind is not a facet of a weapon" in text
    assert "facets.identity.recipe names missing/emit.json" in text


def test_weapon_cli_surfaces_check_and_list(tmp_path, monkeypatch, capsys):
    assert core_check.main(["surfaces", "weapon"]) == 0
    out = capsys.readouterr().out
    assert "hands_prop" in out and "hands_subweb" in out and "pickup_row" in out and "picker_row" in out

    pkg_path = _weapon_pkg(tmp_path, "cli_gun")
    assert core_check.main(["check", str(pkg_path), "--offline"]) == 0
    out = capsys.readouterr().out
    assert "Test Blaster (weapon) from doom-eternal to doom-2016" in out

    assert cli.main(["surfaces", "weapon"]) == 0
    assert "hands_subweb" in capsys.readouterr().out
