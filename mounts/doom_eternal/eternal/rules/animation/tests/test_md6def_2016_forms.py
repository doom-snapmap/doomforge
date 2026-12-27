"""An md6Def converted for DOOM 2016 keeps only what its parser reads: a row's own meta keys, and a weight group
named."""
from __future__ import annotations

from mounts.sdk.doom2016.anim.editor import md6def_tail_problem
from mounts.sdk.doom2016.checks import grammar as G
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, write
from mounts.doom_eternal.eternal.rules.animation.md6def import DeclNamer, convert_events, convert_md6def

CLIP = "md6/objects/weapons/alpha/shoot.md6anim"


def test_joint_throw_keeps_the_projectile_and_flags_on_the_native_row():
    from mounts.doom_eternal.eternal.audit.events import parse_events

    def event(flags, projectile):
        return f'''event "ae_throwProjectile" {{
            frame 12
            row 2
            flags ANIM_EVENT_FLAG_{flags}
            string "LeftHand"
            projectile "{projectile}"
            aimPoint_t AIMPOINT_HEAD
        }}'''

    ref = "projectile/ai/sample/shot"
    source = ('{\nevents {\nanim "' + CLIP + '" {\n' + event("LOCKED", ref) + "\n"
              + event("DISABLED", ref) + "\n" + event("LOCKED", "") + "\n}\n}\n}")
    events = parse_events(source)[CLIP]
    assert events[0]["locked"] == "1" and events[1]["disabled"]
    names = DeclNamer({})
    out, rep, rows = convert_events(parse_text(source).find("events"), {CLIP}, {CLIP: 30}, names, actor=True)
    assert not rep["problems"] and len(rows) == 1
    assert rep["stats"]["dropped_empty_projectile"] == rep["stats"]["dropped_disabled_in_eternal"] == 1
    assert names.seen["projectile", ref] in write(out)
    assert 'string "LeftHand"' in write(out) and "aimPoint_t" not in write(out)


def test_a_rows_eternal_only_meta_keys_are_left_out():
    events = parse_text("{\nevents {\n" + f'''anim "{CLIP}" {{
  event "ae_notify" {{
    frame 3
    row 0
    locked 0
    skipAnimTotalWeight 0.5
    criticalFrameOffset 2
    string "shot"
  }}
}}''' + "\n}\n}").find("events")
    out, rep, rows = convert_events(events, {CLIP}, {CLIP: 30}, DeclNamer({}), actor=False)
    text = write(out)
    assert "skipAnimTotalWeight" not in text and "criticalFrameOffset" not in text
    assert rep["stats"]["meta_dropped_skipAnimTotalWeight"] == 1
    assert rep["stats"]["meta_dropped_criticalFrameOffset"] == 1
    assert rows[0]["args"] == ['"shot"'] and rep["problems"] == []
    findings: list[dict] = []
    G.md6_rows("meshes/alpha.md6.decl", G.parse_text("{\n" + text + "}\n"), findings)
    assert findings == []


SOURCE = """{
init { mesh "md6/sample.md6mesh" }
events {}
jointGroups {}
aliases {}
props {}
%s}"""


def test_a_converted_md6def_names_a_weight_group():
    for own in ("", "userChannelWeightGroupOverride {\n}\n"):
        text, _rep, _rows = convert_md6def(SOURCE % own, set(), {}, DeclNamer({}))
        assert '"MD6_WEIGHTGROUP_ALL"' in text, own
        assert md6def_tail_problem(text) is None
        findings: list[dict] = []
        G.md6_blocks("meshes/sample.md6.decl", G.parse_text(text), findings)
        assert [f for f in findings if f["where"] == "userChannelWeightGroupOverride"] == []
    kept, _rep, _rows = convert_md6def(
        SOURCE % 'userChannelWeightGroupOverride {\n"MD6_WEIGHTGROUP_UPPER"\n}\n', set(), {}, DeclNamer({}))
    assert '"MD6_WEIGHTGROUP_UPPER"' in kept and "MD6_WEIGHTGROUP_ALL" not in kept
