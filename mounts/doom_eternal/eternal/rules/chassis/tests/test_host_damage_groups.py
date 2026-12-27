"""Location damage tables use the host weapons, independent of group order."""

from mounts.sdk.core.decl.decltext import parse, write
from mounts.doom_eternal.eternal.rules.chassis.aibuild import _headshot_tables


def test_head_overrides_and_reordered_face_use_host_scalars_only():
    host = parse('''{ edit = { damageGroups = {
        item[0] = { groupName = "head"; damageGroupScalarInfo = {
            num = 2;
            item[0] = { damageScale = 1.2; damageFlags = { headShot = true; } }
            item[1] = { damageScale = 2; damageDecl = "damage/test"; }
        } }
        item[1] = { groupName = "arm"; }
    } } }''')
    root = parse('''{ edit = { damageGroups = {
        item[0] = { softTarget = true; damageGroupScalarInfo = {
            num = 3; item[2] = { damageScale = 1; }
        } }
        item[1] = { groupName = "face"; damageGroupScalarInfo = {
            num = 1; item[0] = { damageFlags = { headShot = true; } }
        } }
        item[2] = { groupName = "arm"; locationArmor = 80; damageGroupScalarInfo = {
            num = 1; item[0] = { damageFlags = { headShot = false; } }
        } }
    } } }''')
    groups = root.find("edit", "damageGroups")
    arm = write(groups.get("item[2]"))
    assert _headshot_tables(root, host) == ["item[0]", "item[1]"]
    native = host.find("edit", "damageGroups", "item[0]", "damageGroupScalarInfo")
    for key in ("item[0]", "item[1]"):
        copied = groups.find(key, "damageGroupScalarInfo")
        assert copied is not native and write(copied) == write(native)
    assert groups.scalar("item[0]", "softTarget") == "true"
    assert groups.scalar("item[1]", "groupName") == '"face"'
    assert write(groups.get("item[2]")) == arm
