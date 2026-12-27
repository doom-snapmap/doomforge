import pytest

from mounts.sdk.doom2016.model import skeleton_edit as sk


def test_torso_slot_preserves_other_tables_and_channel_offsets():
    inverse = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
    source = sk.build(["origin", "Body", "tip"], [-1, 0, 1], [(0, 0, 0, 1)] * 3, [(1, 1, 1)] * 3,
                      [(0, 0, 0)] * 3, [inverse] * 3, 127, channel_names=["blink"],
                      channel_defaults=[0.5], channel_values=[2])
    with pytest.raises(sk.SkeletonEditError, match="existing"):
        sk.add_torso_group(source, ["absent"])
    out = sk.add_torso_group(source, ["body"])
    a, b = sk._parse(source), sk._parse(out)
    assert b["weights"][b["jw"][2]][:3] == bytes([0, 255, 0])
    assert b["weights"][b["jw"][0]] == a["weights"][a["jw"][0]]
    assert b["jw"][1] == b["jw"][2] and b["jw"][3:] == [b["uw"][0]] * 5
    for k in ("names", "parent", "user_weights", "user_defaults", "channel_names", "inverse", "rest"):
        assert b[k] == a[k]
    assert sk.add_torso_group(out, ["tip"]) == out
