"""A target kill clip's ae_kill goes one frame after its ragdoll start (web.kill_with_ragdoll, R-GK4 section 1)."""
from mounts.sdk.doom2016.anim import naming
from mounts.doom_eternal.eternal.rules.sync import web as SW

CLIP = "md6/k/kill_above_demon.md6anim"
OTHER = "md6/k/kill_front_demon.md6anim"


def _md6(clip_rows: dict) -> str:
    out = ["{", "\tinit {", "\t}", "\tevents {"]
    for clip, rows in clip_rows.items():
        out.append('\t\tanim "%s" {' % naming.resource(clip))
        for name, f in rows:
            out += ['\t\t\tevent "%s" {' % name, "\t\t\t\tframe %d" % f, "\t\t\t\trow 9", "\t\t\t\tlocked 0", "\t\t\t}"]
        out.append("\t\t}")
    out += ["\t}", "}", ""]
    return "\n".join(out)


def _frames(text: str, clip: str) -> dict:
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq
    root = parse_text(text)
    top = root.children[0] if root.children and root.children[0].block and not root.children[0].head else root
    anim = next(a for a in top.find("events").all("anim") if unq(a.head[1]) == naming.resource(clip))
    return {unq(e.head[1]): int(float(e.value("frame"))) for e in anim.children if e.key == "event"}


def test_the_kill_moves_one_frame_after_the_ragdoll_start():
    text = _md6({CLIP: [("ae_aFBeginSync", 176), ("ae_kill", 150), ("ae_sound", 132), ("ae_startRagdoll", 178)]})
    out, notes = SW.kill_with_ragdoll(text, {CLIP}, {CLIP: 200})
    f = _frames(out, CLIP)
    assert f["ae_kill"] == 179 and f["ae_startRagdoll"] == 178 and f["ae_aFBeginSync"] == 176 and f["ae_sound"] == 132
    assert notes == [{"clip": CLIP, "command": "ae_kill", "from": 150, "to": 179, "result": notes[0]["result"]}]


def test_a_clip_that_ragdolls_with_or_before_its_kill_and_other_clips_are_left_alone():
    text = _md6({CLIP: [("ae_aFBeginSync", 88), ("ae_aFStart", 88), ("ae_kill", 88)],
                 OTHER: [("ae_kill", 10), ("ae_startRagdoll", 40)]})
    out, notes = SW.kill_with_ragdoll(text, {CLIP}, {CLIP: 100})
    assert notes == [] and out == text
    out2, notes2 = SW.kill_with_ragdoll(_md6({CLIP: [("ae_kill", 10)]}), {CLIP})
    assert notes2 == []


def test_the_moved_kill_stays_off_the_clips_last_frame():
    # a row on a clip's last frame misfires in 2016 (md6def.last_row_frame): the kill goes no later than the frame before
    text = _md6({CLIP: [("ae_kill", 90), ("ae_startRagdoll", 97)]})
    out, notes = SW.kill_with_ragdoll(text, {CLIP}, {CLIP: 100})
    assert _frames(out, CLIP)["ae_kill"] == 98 and notes[0]["to"] == 98
