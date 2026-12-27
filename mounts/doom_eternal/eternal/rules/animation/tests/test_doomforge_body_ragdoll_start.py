"""A body's ragdoll start and Eternal's forced burn start in the md6Def converter (R-TY7; synthetic, no game data).

DOOM 2016 answers ``ae_startRagdoll`` only through the AI's death; no class of idGoreEntity's dispatch chain has a case
for it, so a gore body that a kill leaves (the pre-cut body of the Tyrant's front, back and berserk front kills) held its
clip's last pose: after the berserk front kill the body stayed upright, 130 units high, until its burn removed it (the
owner's "left floating there"). A body's row is written ``ae_aFStart``, as 2016's own gore bodies write it."""
from __future__ import annotations

from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, write
from mounts.doom_eternal.eternal.rules.animation.md6def import AF_START, RAGDOLL_START, DeclNamer, convert_events

CLIP = "md6/player/human/base/motion/mechanics/syncmelee/berserk/x/berserk_front_upper_x.md6anim"
ROWS = f'''
anim "{CLIP}" {{
  event "ae_aFBeginSync" {{
    frame 40
    row 1
    locked 0
  }}
  event "ae_startRagdoll" {{
    frame 43
    row 2
    locked 0
    int 0
    int 0
    int 0
  }}
  event "ae_forceStartBurnFade" {{
    frame 60
    row 3
    locked 0
  }}
}}'''


def _convert(actor: bool):
    ev = parse_text("{\nevents {\n" + ROWS + "\n}\n}").find("events")
    out, rep, rows = convert_events(ev, {CLIP}, {CLIP: 71}, DeclNamer({}), actor=actor)
    return write(parse_text("{\n" + write(out) + "}\n")), rep, rows


def test_a_body_starts_its_ragdoll_with_the_animated_entitys_event():
    text, rep, rows = _convert(actor=False)
    assert rep["problems"] == []
    assert f'event "{AF_START}"' in text and f'event "{RAGDOLL_START}"' not in text
    assert 'event "ae_aFBeginSync"' in text
    start = next(r for r in rows if r["command"] == RAGDOLL_START)
    assert (start["command_2016"], start["args"], start["frame_2016"]) == (AF_START, [], 43)
    assert "int 0" not in text            # ae_aFStart takes no argument
    assert rep["stats"]["ragdoll_start_written_af_start"] == 1


def test_the_demon_itself_keeps_eternals_ragdoll_start():
    text, rep, rows = _convert(actor=True)
    assert f'event "{RAGDOLL_START}"' in text and f'event "{AF_START}"' not in text
    assert next(r for r in rows if r["command"] == RAGDOLL_START).get("command_2016") == RAGDOLL_START


def test_eternals_forced_burn_start_is_not_carried():
    for actor in (True, False):
        text, rep, rows = _convert(actor)
        assert "forceStartBurnFade" not in text and "ae_notify" not in text
        assert all(r["command"] != "ae_forceStartBurnFade" for r in rows)
        assert rep["dropped_borrowed_from_2016"]["ae_forceStartBurnFade"]["rows"] == 1
        assert rep["stats"]["dropped_borrowed_from_2016"] == 1
