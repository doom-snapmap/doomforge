"""The reference clip may have frame commands before its md6Def alias."""

from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.doom_eternal.eternal.emit.stages.animation import _with_pose_alias


MODEL = b"""{
    anims {
        anim "idle.md6anim" {
            frame 3
        }
    }
    aliases {
        alias {
            name "combat/idle"
            anim "idle.md6anim"
        }
    }
}
"""


def test_walk_pose_uses_alias_instead_of_frame_commands():
    result = _with_pose_alias(MODEL, "idle.md6anim")
    root = parse_text(result.decode())
    assert root.find("anims").find("anim").value("frame") == "3"
    pose, original = root.find("aliases").all("alias")
    assert pose.find("name").name == "misc/af_pose"
    assert original.find("name").name == "combat/idle"
    assert pose.find("anim").name == original.find("anim").name == "idle.md6anim"
    assert _with_pose_alias(result, "idle.md6anim") == result


def test_unaliased_frame_block_is_left_intact():
    source = MODEL.replace(b'anim "idle.md6anim"\n', b'anim "other.md6anim"\n')
    assert _with_pose_alias(source, "idle.md6anim") == source
