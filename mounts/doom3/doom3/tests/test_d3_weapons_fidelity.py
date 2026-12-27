"""Regression controls for native damage, shotgun spread and the return carrier."""
from types import SimpleNamespace

import pytest

from mounts.sdk.core import sources
from mounts.sdk.core.decl import decltext
from mounts.doom3.doom3 import emit, read, verify, weapon
from mounts.doom3.doom3.source import SOURCE


def edited(folder, path):
    return decltext.parse((folder / (path + ".decl")).read_text()).get("edit")


def test_world_model_hold_follows_source_class():
    from mounts.cod_waw.codwaw.weapon import hold_pose

    assert weapon.hold_pose("bullet", 1, "PISTOL_ATTACHER") == hold_pose("pistol") == "WEAPONANIM_PISTOL"
    assert weapon.hold_pose("bullet", 13, "shotgun_attacher") == hold_pose("spread") == "WEAPONANIM_SHOTGUN"
    assert weapon.hold_pose("rocket", 1, "") == hold_pose("rocketlauncher") == "WEAPONANIM_ROCKET_LAUNCHER"
    assert weapon.hold_pose("bullet", 1, "MGATTACHER") == hold_pose("smg") == "WEAPONANIM_RIFLE"
    assert weapon.hold_pose("rotary", 1, "") == "WEAPONANIM_CHAINGUN"
    assert weapon.hold_pose("saw", 1, "") == "WEAPONANIM_CHAINSAW"


def test_oblique_face_clearance_and_victim_multiplier():
    from mounts.doom3.doom3.enemy_emit import _face_clearance, _head_scale

    # A chest sphere that misses center from +X can cover the side of the head.
    assert _face_clearance((0, 0, 0), 5, (-3, 10, 0)) == pytest.approx(3)
    assert _face_clearance((0, 0, 0), 5, (0, 0, -12)) == pytest.approx(13)
    assert _head_scale({}) > 1 and _head_scale({"damage_scale head": "2"}) == 2


@pytest.mark.parametrize("precision,area,head", [(True, False, 1), (False, False, 1), (False, True, 0)])
def test_head_damage_is_multiplicative(tmp_path, precision, area, head):
    fields = {"damage": "14"}
    if area:
        fields["radius"] = "64"
    weapon._damage(tmp_path, "decls/damage/test", fields, precision=precision)
    parms = edited(tmp_path, "decls/damage/test").get("damageParms")
    assert int(parms.scalar("maxDamage")) == 42
    assert int(parms.scalar("minDamage")) == (0 if area else 42)
    assert int(parms.scalar("headshotAddDamageScale")) == head


@pytest.mark.mounted
def test_grabber_decl_families(tmp_path):
    try:
        root = SOURCE.locate()
    except sources.SourceError as exc:
        pytest.skip(str(exc))
    if not (root / "d3xp/pak000.pk4").exists():
        pytest.skip("Requires Resurrection of Evil")
    with read.Mount(root, "d3xp") as mount:
        w = read.weapon(mount, "weapon_grabber")
        weapon._returns(tmp_path, w, "test")
        recipe = emit._recipe(w, "test", {})
    assert recipe["range"] == pytest.approx(512)
    assert recipe["shock"] == 120
    assert sorted(v for k, v in recipe.items() if k.endswith("_catch")) == [450, 450, 600, 750, 750, 1125, 1200]
    for key, value in recipe.items():
        if not key.endswith("_catch"):
            continue
        damage = edited(tmp_path, "decls/damage/bullets/test/" + key)
        proj = edited(tmp_path, "decls/projectile/bullets/test/" + key)
        assert int(damage.scalar("damageParms", "maxDamage")) == value
        assert damage.scalar("damageParms", "nonInventoryDamage") == "true"
        assert proj.scalar("notHitscanInfo", "explodeOnImpact") == "true"
        assert float(proj.scalar("notHitscanInfo", "speed")) == pytest.approx(4000 / 3)


def test_reload_credit_and_source_timeline():
    w = SimpleNamespace(clip=8, kind="bullet", constants={"RELOADRATE": 2})
    mount = SimpleNamespace(text=lambda _: "numFrames 17\nframeRate 24")
    states = {k: dict(path=k, frames=17, fps=24) for k in ("reloadinto", "reload", "reloadout")}
    findings, audit = [], {}

    def inspect(frame):
        verify._check_timing(mount, w, states, 'event "ae_reloadWeaponRight" { frame %d' % frame, audit,
                             lambda ok, message: None if ok else findings.append(message))

    inspect(12)
    assert not findings and audit["reload_seconds"] == pytest.approx(2 / 3)
    states["reloadout"]["fps"] = 30
    inspect(15)
    assert findings == ["reload credit expected on frame 12", "wrong source timing for reloadout"]
