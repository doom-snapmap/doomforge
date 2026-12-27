"""A sync's player release comes before its sync model's ae_syncEnd (web.release_before_end; R-RF1, R-LV9's
kill_above_back): 2016 stops the player's clip at the sync's end, so a release on the end's frame never fires."""
from types import SimpleNamespace

from mounts.sdk.doom2016.anim import naming
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq
from mounts.doom_eternal.eternal.rules.sync import web as SW
from mounts.doom_eternal.eternal.rules.sync.plan import GAME_MODELS, SyncNode, Tree

PLAYER = "md6/k/kill_above_back_player.md6anim"
SYNC = "md6/k/kill_above_back_sync11.md6anim"
EARLY = "md6/k/kill_back_upper_player.md6anim"
EARLY_SYNC = "md6/k/kill_back_upper_sync11.md6anim"
SYNC_MODEL = "objects/syncentities/syncentity11.md6"


def _md6(clip_rows: dict) -> str:
    out = ["{", "\tinit {", "\t}", "\tevents {"]
    for clip, rows in clip_rows.items():
        out.append('\t\tanim "%s" {' % naming.resource(clip))
        for name, f, row in rows:
            out += ['\t\t\tevent "%s" {' % name, "\t\t\t\tframe %d" % f, "\t\t\t\trow %d" % row, "\t\t\t\tlocked 0",
                    "\t\t\t}"]
        out.append("\t\t}")
    out += ["\t}", "}", ""]
    return "\n".join(out)


def _rows(text: str, clip: str) -> list[tuple[str, int]]:
    root = parse_text(text)
    top = root.children[0] if root.children and root.children[0].block and not root.children[0].head else root
    anim = next(a for a in top.find("events").all("anim") if unq(a.head[1]) == naming.resource(clip))
    return [(unq(e.head[1]), int(float(e.value("frame")))) for e in anim.children if e.key == "event"]


def _plan():
    player = next(iter(GAME_MODELS))
    nodes = {"killedByPlayer/kill_above_back": SyncNode("killedByPlayer", "kill_above_back",
                                                        [Tree(0, SYNC_MODEL, SYNC, ""), Tree(2, player, PLAYER, "")]),
             "killedByPlayer/kill_back_upper": SyncNode("killedByPlayer", "kill_back_upper",
                                                        [Tree(0, SYNC_MODEL, EARLY_SYNC, ""), Tree(2, player, EARLY, "")])}
    return SimpleNamespace(model=SYNC_MODEL, nodes=nodes)


def test_sync_ends_pairs_each_player_clip_with_its_nodes_sync_end():
    sync_rows = [{"clip": SYNC, "command": "ae_syncEnd", "frame_2016": 88},
                 {"clip": SYNC, "command": "ae_animSyncBoundsJointReference", "frame_2016": 0},
                 {"clip": EARLY_SYNC, "command": "ae_syncEnd", "frame_2016": 102}]
    assert SW.sync_ends(_plan(), sync_rows) == {PLAYER: 88, EARLY: 102}


def test_a_release_on_the_sync_ends_frame_goes_to_the_frame_before_with_its_camera_rows():
    # the second ported demon's kill_above_back: clip of 90 frames, Eternal's rows at 89 clamped to 88, the sync's end
    # at 88 too; R-LV9 recorded the end and none of the three player rows
    text = _md6({PLAYER: [("ae_attachCamera", 0, 0), ("ae_sound", 60, 6), ("ae_setViewAnglesFromCamera", 88, 1),
                          ("ae_detachCamera", 88, 2), ("ae_releasePlayerFromSync", 88, 3)],
                 EARLY: [("ae_detachCamera", 59, 2), ("ae_releasePlayerFromSync", 59, 1)]})
    out, notes = SW.release_before_end(text, {PLAYER: 88, EARLY: 102})
    assert _rows(out, PLAYER) == [("ae_attachCamera", 0), ("ae_sound", 60), ("ae_setViewAnglesFromCamera", 87),
                                  ("ae_detachCamera", 87), ("ae_releasePlayerFromSync", 87)]
    assert _rows(out, EARLY) == [("ae_detachCamera", 59), ("ae_releasePlayerFromSync", 59)]
    assert [(n["clip"], n["sync_end"], n["to"]) for n in notes] == [(PLAYER, 88, 87)]
    assert notes[0]["moved"] == ["88 ae_setViewAnglesFromCamera", "88 ae_detachCamera", "88 ae_releasePlayerFromSync"]


def test_a_release_before_its_end_and_a_clip_without_a_release_are_left_alone():
    text = _md6({PLAYER: [("ae_releasePlayerFromSync", 87, 1), ("ae_sound", 88, 9)],
                 EARLY: [("ae_sound", 120, 9)]})
    out, notes = SW.release_before_end(text, {PLAYER: 88, EARLY: 102})
    assert notes == [] and out == text


def test_the_moved_rows_follow_the_rows_already_on_the_frame_before():
    text = _md6({PLAYER: [("ae_sound", 87, 4), ("ae_releasePlayerFromSync", 88, 1), ("ae_detachCamera", 89, 2)]})
    out, _notes = SW.release_before_end(text, {PLAYER: 88})
    assert _rows(out, PLAYER) == [("ae_sound", 87), ("ae_releasePlayerFromSync", 87), ("ae_detachCamera", 87)]
