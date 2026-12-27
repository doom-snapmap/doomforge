import pytest

from mounts.cod_waw.codwaw.read.weapon import WeaponDef
from mounts.cod_waw.codwaw.spread import GROUND_MOVE_MIN_RATIO, hip_spread


def test_standing_and_crouched_recovery():
    source = WeaponDef("test", {
        "hipSpreadStandMin": "2", "hipSpreadMax": "5", "hipSpreadDuckedMin": "1.75",
        "hipSpreadDuckedMax": "4.5", "hipSpreadDecayRate": "4", "hipSpreadDuckedDecay": "1",
        "hipSpreadFireAdd": ".52", "hipSpreadMoveAdd": "4", "hipSpreadTurnAdd": "0", "adsSpread": "0",
    })
    fields, (span, ticks) = hip_spread(source)
    assert fields["spreadReturnDelay"] == 0 and fields["spreadReturnTime"] == ticks == 240
    assert fields["spreadIncreasedByMovement"] == 0
    assert GROUND_MOVE_MIN_RATIO == pytest.approx(11 / 190)
    assert fields["spreadAdditionPerShot"] == pytest.approx(1.56)
    assert fields["spread"] + fields["spreadAdditionMax"] == 5
    assert fields["spreadBaseCrouch"] + span == 4.5
    assert fields["spreadBaseZoom"] == fields["spreadAdditionMaxZoom"] == 0
    source.fields["hipSpreadDuckedDecay"] = "2"
    assert hip_spread(source)[1] == (2.75, 120)
    source.fields["hipSpreadDuckedMax"] = "1"
    with pytest.raises(ValueError, match="stance limits"):
        hip_spread(source)
