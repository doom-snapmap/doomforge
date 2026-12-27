"""One Eternal Demons mod (docs/PLATFORM.md, Fidelity): every finished enemy package is a member of the pack the owner
installs, so a demon ported without joining the pack fails here. Reads the repository's package files only."""

import json
from pathlib import Path

DEMONS = Path(__file__).resolve().parents[3] / "packages" / "demons"
PACK = DEMONS / "eternal-demons.mod.json"


def _enemies() -> set[str]:
    enemies = set()
    for path in DEMONS.glob("*/package.json"):
        spec = json.loads(path.read_text(encoding="utf-8"))
        if spec["kind"] == "enemy" and spec["source"]["game"] == "doom-eternal":
            enemies.add(path.parent.name)
    return enemies


def test_every_finished_enemy_package_is_in_the_eternal_demons_pack():
    members = json.loads(PACK.read_text(encoding="utf-8"))["packages"]
    assert len(members) == len(set(members)), members
    assert set(members) == _enemies()


def test_shared_enemy_sounds_have_one_calibration():
    """The roster shares gore and player events. Check their bank settings before a full bake."""
    members = json.loads(PACK.read_text(encoding="utf-8"))["packages"]
    profiles = {}
    for member in members:
        recipe = json.loads((DEMONS / member / "emit.json").read_text(encoding="utf-8"))
        sound = recipe["sound"]
        profile = (sound.get("codec", "adpcm"), json.dumps(sound.get("trims") or {}, sort_keys=True))
        profiles.setdefault(profile, []).append(member)
    assert len(profiles) == 1, profiles
