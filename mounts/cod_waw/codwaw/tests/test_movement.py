import pytest

from mounts.cod_waw.codwaw.movement import movement_fields
from mounts.cod_waw.codwaw.read.weapon import WeaponDef


@pytest.mark.parametrize("hip,ads,hip_speed,aimed_speed", [
    (1, 1.3, 1, .52), (.8, 1.3, .8, .52), (.8, 0, .8, .4),
    (0, .8, .8, .32), (0, 0, 1, .4),
])
def test_standing_weapon_speed(hip, ads, hip_speed, aimed_speed):
    raw = {"moveSpeedScale": str(hip), "adsMoveSpeedScale": str(ads)}
    weapon = WeaponDef("test", dict(raw))
    fields = movement_fields(weapon)
    assert fields["movementSpeedScale"] == pytest.approx(hip_speed)
    assert hip_speed * fields["movementSpeedScaleZoomed"] == pytest.approx(aimed_speed)
    assert weapon.fields == raw
