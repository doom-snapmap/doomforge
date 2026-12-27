"""Tests of doomforge.eternal.audit.timeline on hand-written decl text and recordings (no game data)."""

import json

import pytest

from mounts.doom_eternal.eternal.audit import timeline as tl
from mounts.doom_eternal.eternal.audit.core import DictMod, DictSource

CA = "md6/mods/abcd/m/clip_a.md6anim"
CB = "md6/mods/abcd/m/clip_b.md6anim"

ANIMWEB = f'''{{
\tstates {{
\t\tstate "idle" {{
\t\t}}
\t}}
\tsubWebs {{
\t\tsubWeb "shoot" {{
\t\t\tnode "one" {{
\t\t\t\tblendTrees {{
\t\t\t\t\ttree {{
\t\t\t\t\t\tanims {{
\t\t\t\t\t\t\talias {{
\t\t\t\t\t\t\t\tname "{CA}"
\t\t\t\t\t\t\t\twrap WRAP_LOOP
\t\t\t\t\t\t\t}}
\t\t\t\t\t\t}}
\t\t\t\t\t}}
\t\t\t\t}}
\t\t\t}}
\t\t\tnode "two" {{
\t\t\t\tblendTrees {{
\t\t\t\t\ttree {{
\t\t\t\t\t\tanims {{
\t\t\t\t\t\t\talias {{
\t\t\t\t\t\t\t\tname "{CA}"
\t\t\t\t\t\t\t}}
\t\t\t\t\t\t\talias {{
\t\t\t\t\t\t\t\tname "{CB}"
\t\t\t\t\t\t\t}}
\t\t\t\t\t\t}}
\t\t\t\t\t}}
\t\t\t\t}}
\t\t\t}}
\t\t}}
\t}}
}}
'''


def _ev(name, frame, row, *args):
    body = "".join(f"\t\t\t\t{k} {v}\n" for k, v in args)
    return f'\t\t\tevent "{name}" {{\n\t\t\t\tframe {frame}\n\t\t\t\trow {row}\n\t\t\t\tlocked 0\n{body}\t\t\t}}\n'


def _md6(clips):
    s = "{\n\tevents {\n"
    for clip, evs in clips.items():
        s += f'\t\tanim "{clip}" {{\n' + "".join(evs) + "\t\t}\n"
    return s + "\t}\n}\n"


EMIT = _md6({
    CA: [_ev("ae_sound", 3, 0, ("sound", '"mods/abcd/abcd_play_x"')),           # 100 ms
         _ev("ae_startFX", 6, 1, ("fxCondition_t", "FX_CINEMATIC_1")),          # 200 ms
         _ev("ae_notify", 9, 2, ("string", '"hello"')),                          # 300 ms
         _ev("ae_setFireMode", 12, 3, ("aiFireMode_t", "AIFIREMODE_WEAPON")),    # 400 ms
         _ev("ae_notify", 30, 4, ("string", '"late"')),                          # 1000 ms
         _ev("ae_notify", 15, 5, ("string", '"gone"'))],                         # 500 ms
    CB: [_ev("ae_notify", 3, 0, ("string", '"only_b"')), _ev("ae_notify", 6, 1, ("string", '"only_b2"'))],
})
SRC = _md6({
    "md6/m/clip_a.md6anim": [_ev("ae_sound", 3, 0, ("soundevent", '"play_x"')),
                             _ev("ae_startFX", 6, 1, ("fxCondition_t", "FX_CINEMATIC_1")),
                             _ev("ae_setFireMode", 12, 3, ("aiFireMode_t", "AIFIREMODE_WEAPON"))],
})


def _item(name, start, stop="FX_NONE", extra=""):
    return (f'\t\t\titem[N] = {{\n\t\t\t\tname = "{name}";\n\t\t\t\ttype = "FX_PARTICLE";\n'
            f'\t\t\t\tstartCondition = {{\n\t\t\t\t\tnum = 1;\n\t\t\t\t\titem[0] = "{start}";\n\t\t\t\t}}\n'
            f'\t\t\t\tstopCondition = {{\n\t\t\t\t\tnum = 1;\n\t\t\t\t\titem[0] = "{stop}";\n\t\t\t\t}}\n{extra}\t\t\t}}\n')


def _fx(*items):
    body = "".join(it.replace("item[N]", f"item[{i}]") for i, it in enumerate(items))
    return f"{{\n\tedit = {{\n\t\teditEvents = {{\n\t\t\tnum = {len(items)};\n{body}\t\t}}\n\t}}\n}}\n"


FXDECL = _fx(_item("puff", "FX_CINEMATIC_1", "FX_CINEMATIC_2"), _item("spark", "FX_CINEMATIC_1", "FX_CINEMATIC_2"),
             _item("other", "FX_CINEMATIC_3"))


def _mod():
    return DictMod({("md6def", "mods/abcd/m/x.md6"): EMIT, ("animweb", "mods/abcd/m/web"): ANIMWEB,
                    ("fx", "mods/abcd/fx/x"): FXDECL})


def _src():
    return DictSource({("md6def", "md6def/m/x"): SRC})


ENUMS = """// enum values
static const int FX_CINEMATIC_1 = 215;
static const int FX_CINEMATIC_2 = 216;
static const int FX_CINEMATIC_3 = 217;
static const int FX_CINEMATIC_5 = 219;
static const int B_FALSE = 0;
static const int NOT_AN_ENUM_LINE;
"""


@pytest.fixture(autouse=True)
def enum_file(tmp_path, monkeypatch):
    p = tmp_path / "enumvals.hpp"
    p.write_text(ENUMS)
    monkeypatch.setattr(tl, "ENUMVALS_PATH", p)
    return p


ENT = {"name": "mods/abcd/ai/x_1", "def": "mods/abcd/ai/x"}
_seq = [0]


def R(kind, t, rel="self", f=None, **kw):
    _seq[0] += 1
    return {"seq": _seq[0], "f": f if f is not None else t // 16, "t": t, "kind": kind, "rel": rel, "ent": ENT,
            "at": [0, 0, 0], **kw}


def node(t, sub, nd, start=None):
    return R("anim.node", t, subweb=sub, node=nd, start=t if start is None else start, start_frame=0, web="mods/abcd/m/web")


def aev(t, name, *args):
    return R("anim.event", t, event=name, args=list(args), anim="0x1", node=None, subweb=None, node_ms=0)


def _row(rep, ev_name, nth=0):
    rows = [r for g in rep["groups"] for r in g["rows"] if r["event"] == ev_name]
    return rows[nth]


# ------------------------------------------------------------------ 1, 2, 3
def test_node_clips():
    nc = tl.node_clips(ANIMWEB)
    assert nc == {"shoot/one": [CA], "shoot/two": [CA, CB]}


def test_expected_rows_and_tags():
    e = tl.expected(_mod(), _src())
    rows = e.clips[CA]["rows"]
    assert [r["eternal"] for r in rows] == ["same", "same", "added", "same", "added", "added"]
    assert e.fps == 30 and "default 30 fps" in e.fps_source
    assert e.node_clips["shoot/two"] == [CA, CB]
    assert [i["name"] for i in e.fx["mods/abcd/fx/x"]] == ["puff", "spark", "other"]
    assert e.fx["mods/abcd/fx/x"][0]["start"] == ["FX_CINEMATIC_1"]
    json.dumps(e.to_dict())
    assert {r["eternal"] for r in tl.expected(_mod(), None).clips[CA]["rows"]} == {"unknown"}


def test_groups_split_and_late_node_record():
    recs = [aev(100, "ae_x"), node(120, "shoot", "one", start=100), aev(150, "ae_y"), node(400, "shoot", "two")]
    g = tl.groups(recs)
    assert [x.clip for x in g] == ["shoot/one", "shoot/two"]
    assert [x.start_t for x in g] == [100, 400] and g[0].end_t == 400 and g[1].end_t is None
    assert [r["event"] for r in g[0].records if r["kind"] == "anim.event"] == ["ae_x", "ae_y"]
    pre = tl.groups([aev(10, "ae_a"), node(500, "shoot", "one")])
    assert pre[0].clip is None and len(pre[0].records) == 1


# ------------------------------------------------------------------ 4 rows
def _cmp(recs, **kw):
    return tl.compare(tl.expected(_mod(), _src()), recs, **kw)


def test_row_verdicts():
    recs = [node(1000, "shoot", "one"),
            aev(1100, "ae_sound", "mods/abcd/abcd_play_x"),         # frame 3 = 100 ms: delta 0
            aev(1220, "ae_startFX", 215),                           # 220 vs 200: delta +20
            aev(1330, "ae_notify", "hello"),                        # 330 vs 300: delta +30
            aev(1700, "ae_setFireMode", 1),                         # 700 vs 400: delta +300, far from the offset
            aev(1500, "ae_notify", "unasked"),                      # extra
            node(1800, "shoot", "one")]                             # the stay is 800 ms; frame 30 (1000 ms) not reached
    rep = _cmp(recs)
    g = rep["groups"][0]
    assert g["clip_chosen"] == CA and g["clip_offset_ms"] == 25.0   # median of 0, 20, 30, 300
    assert _row(rep, "ae_sound")["verdict"] == "seen" and _row(rep, "ae_sound")["delta_ms"] == -25
    assert _row(rep, "ae_startFX")["verdict"] == "seen" and _row(rep, "ae_startFX")["raw_delta_ms"] == 20
    fm = _row(rep, "ae_setFireMode")
    assert fm["verdict"] == "wrong_frame" and fm["delta_ms"] == 275 and fm["raw_delta_ms"] == 300
    gone = [r for r in g["rows"] if r["args"] == [["string", "gone"]]][0]
    assert gone["verdict"] == "missing"
    assert [r["verdict"] for r in g["rows"] if r["args"] == [["string", "late"]]] == ["not_reached"]
    assert [x["args"] for x in g["extra"]] == [["unasked"]]
    from collections import Counter
    c = Counter(r["verdict"] for r in g["rows"])
    assert (c["seen"], c["wrong_frame"], c["missing"], c["not_reached"], len(g["extra"])) == (3, 1, 1, 1, 1)
    assert rep["summary"][CA]["rows_seen"] == 3                    # the empty second stay adds only not_reached rows
    assert rep["summary"][CA]["clip_offset_ms"] == 25.0            # the second stay paired nothing and is left out
    assert rep["totals"]["stays"] == 2


def test_clip_offset_shifts_the_whole_stay():
    two = _md6({CA: [_ev("ae_notify", 3, 0, ("string", '"a"')), _ev("ae_notify", 6, 1, ("string", '"b"')),
                     _ev("ae_notify", 9, 2, ("string", '"c"')), _ev("ae_notify", 30, 3, ("string", '"d"')),
                     _ev("ae_notify", 12, 4, ("string", '"e"'))]})
    mod = DictMod({("md6def", "mods/abcd/t.md6"): two, ("animweb", "mods/abcd/w"): ANIMWEB})
    recs = [node(0, "shoot", "one"), aev(400, "ae_notify", "a"), aev(500, "ae_notify", "b"), aev(600, "ae_notify", "c"),
            aev(1000, "ae_notify", "e"),                            # 400 expected, 1000 recorded: 600 raw, 300 off the offset
            node(1200, "shoot", "one")]
    rep = tl.compare(tl.expected(mod, None), recs)
    g = rep["groups"][0]
    v = {r["args"][0][1]: r for r in g["rows"]}
    assert g["clip_offset_ms"] == 300.0
    assert [v[k]["verdict"] for k in "abc"] == ["seen"] * 3 and v["a"]["delta_ms"] == 0
    assert v["e"]["verdict"] == "wrong_frame" and v["e"]["delta_ms"] == 300 and v["e"]["raw_delta_ms"] == 600
    assert v["d"]["verdict"] == "not_reached"                       # 1000 + 300 ms is past the 1200 ms stay
    assert "clip_offset_ms" in tl.render(rep).splitlines()[2] or "offset" in tl.render(rep).splitlines()[2]
    assert any("clip_offset_ms" in n for n in rep["notes"])


def test_no_eternal_row_and_one_recorded_event_serves_one_row():
    recs = [node(0, "shoot", "one"), aev(300, "ae_notify", "hello"), node(2000, "shoot", "one")]
    g = _cmp(recs)["groups"][0]
    assert [r["args"] for r in g["no_eternal_row"]] == [[["string", "hello"]]]
    twice = _md6({CA: [_ev("ae_notify", 3, 0, ("string", '"h"')), _ev("ae_notify", 4, 1, ("string", '"h"'))]})
    mod = DictMod({("md6def", "mods/abcd/t.md6"): twice, ("animweb", "mods/abcd/w"): ANIMWEB})
    rep = tl.compare(tl.expected(mod, None), [node(0, "shoot", "one"), aev(110, "ae_notify", "h"), node(900, "shoot", "one")])
    assert sorted(r["verdict"] for r in rep["groups"][0]["rows"]) == ["missing", "seen"]


def test_argument_rules():
    assert tl.arg_equal("int", "4", 4.0005) and not tl.arg_equal("int", "4", 4.01)
    assert tl.arg_equal("string", "Combo", "combo")
    assert tl.arg_equal("sound", "mods/abcd/abcd_play_x", "mods/zzzz/zzzz_play_x")
    assert tl.arg_equal("sound", "play_x", "mods/abcd/abcd_play_x")
    assert not tl.arg_equal("sound", "mods/abcd/abcd_play_x", "mods/abcd/abcd_play_y")
    assert tl.arg_equal("fxCondition_t", "FX_CINEMATIC_5", 219) and not tl.arg_equal("fxCondition_t", "FX_CINEMATIC_5", 215)
    assert tl.arg_equal("animEventBool_t", "B_FALSE", 0) and not tl.arg_equal("animEventBool_t", "B_TRUE", 0)
    assert tl.args_equal([["int", "1"]], [1]) and not tl.args_equal([["int", "1"]], [1, 2])


def test_enum_table_and_wildcard(enum_file, monkeypatch):
    t = tl.enum_table()
    assert t["FX_CINEMATIC_5"] == 219 and "NOT_AN_ENUM_LINE" not in t
    assert not tl.arg_equal("fxCondition_t", "FX_CINEMATIC_1", 219)
    wild = tl.Counter()
    assert tl.arg_equal("aiFoci_t", "AIFOCI_AIM", 7, wild) and wild == {"aiFoci_t": 1}   # absent from the table
    assert not tl.arg_equal("aiFoci_t", "AIFOCI_AIM", "x")
    monkeypatch.setattr(tl, "ENUMVALS_PATH", enum_file.parent / "missing.hpp")
    assert tl.enum_table() == {} and tl.arg_equal("fxCondition_t", "FX_CINEMATIC_5", 1)
    rep = _cmp([node(0, "shoot", "one"), node(900, "shoot", "one")])
    assert any("absent" in n for n in rep["notes"])


def test_clip_choice_between_two_candidates():
    recs = [node(0, "shoot", "two"), aev(100, "ae_notify", "only_b"), aev(200, "ae_notify", "only_b2"), node(900, "shoot", "one")]
    g = _cmp(recs)["groups"][0]
    assert g["clip_candidates"] == [CA, CB] and g["clip_chosen"] == CB
    assert [r["verdict"] for r in g["rows"]] == ["seen", "seen"]
    assert _cmp([node(0, "shoot", "one"), node(900, "shoot", "one")])["groups"][0]["clip_chosen"] == CA


# ------------------------------------------------------------------ fx
def _fxrec(t, cond="FX_CINEMATIC_1", items=("puff", "spark"), origin=(0, 0, 0), decl="mods/abcd/fx/x", **kw):
    out = [R("fx.start", t, decl=decl, cond=cond, extra=0, tag=-1, origin=list(origin), **kw)]
    for i, n in enumerate(items):
        out.append(R("fx.item", t, decl=decl, item=i, name=n, type="FX_PARTICLE", tag=-1, origin=list(origin),
                     axis=[1, 0, 0, 0, 1, 0, 0, 0, 1], delay=0, **kw))
    return out


def test_fx_items_far_and_stops():
    recs = [node(0, "shoot", "one"), aev(200, "ae_startFX", 215)]
    recs += _fxrec(200, items=("puff", "ghost"), origin=(1000, 0, 0))
    recs += [R("fx.stop", 800, decl="mods/abcd/fx/x", cond="FX_CINEMATIC_2", extra=0, immediate=0), node(500, "shoot", "one")]
    rep = _cmp(recs)
    f = rep["groups"][0]["fx"][0]
    v = {i["name"]: i for i in f["items"]}
    assert v["puff"]["verdict"] == "seen" and v["puff"]["far_from_owner"] == 1000.0
    assert v["ghost"]["verdict"] == "extra" and v["spark"]["verdict"] == "missing"
    assert not f["open_at_end"] and f["outlived_clip"] == 300
    assert rep["totals"]["fx_outlived_clip"] == 1 and rep["totals"]["fx_far_from_owner"] == 2
    assert rep["groups"][0]["fx_without_event"] == []


def test_fx_open_wrong_stop_and_stop_all_and_without_event():
    base = [node(0, "shoot", "one")]
    open_ = base + _fxrec(200) + [R("fx.stop", 300, decl="mods/abcd/fx/x", cond="FX_CINEMATIC_3", extra=0, immediate=0),
                                  node(900, "shoot", "one")]
    rep = _cmp(open_)
    f = rep["groups"][0]["fx"][0]
    assert f["open_at_end"] and "outlived_clip" not in f           # FX_CINEMATIC_3 is not a stop of the start's items
    assert len(rep["groups"][0]["fx_without_event"]) == 1          # no ae_startFX around it
    closed = base + _fxrec(200) + [R("fx.stop_all", 300, decl="mods/abcd/fx/x", immediate=1), node(900, "shoot", "one")]
    assert not _cmp(closed)["groups"][0]["fx"][0]["open_at_end"]
    # a start of an unknown decl: any stop of the entity and decl ends it, items are unchecked
    unk = base + _fxrec(200, decl="mods/abcd/fx/unknown") + [
        R("fx.stop", 250, decl="mods/abcd/fx/unknown", cond="FX_NONE", extra=0, immediate=0), node(900, "shoot", "one")]
    fu = _cmp(unk)["groups"][0]["fx"][0]
    assert not fu["decl_known"] and not fu["open_at_end"] and {i["verdict"] for i in fu["items"]} == {"unchecked"}


def test_one_shot_fx():
    decl = _fx(_item("pop", "FX_CINEMATIC_1"), _item("pop2", "FX_CINEMATIC_1", "FX_NONE"))
    mod = DictMod({("md6def", "mods/abcd/m/x.md6"): EMIT, ("animweb", "mods/abcd/m/web"): ANIMWEB, ("fx", "mods/abcd/fx/x"): decl})
    recs = [node(0, "shoot", "one")] + _fxrec(200, items=("pop", "pop2")) + [node(500, "shoot", "one")]
    rep = tl.compare(tl.expected(mod, None), recs)
    f = rep["groups"][0]["fx"][0]
    assert f["one_shot"] and not f["open_at_end"] and "outlived_clip" not in f
    assert rep["totals"]["fx_one_shot"] == 1 and rep["totals"]["fx_open_at_end"] == 0
    # an unknown decl is never one_shot (unchecked)
    unk = [node(0, "shoot", "one")] + _fxrec(200, decl="mods/abcd/fx/nope") + [node(500, "shoot", "one")]
    fu = tl.compare(tl.expected(mod, None), unk)["groups"][0]["fx"][0]
    assert not fu["one_shot"] and fu["open_at_end"]


def test_near_fx_not_judged_and_other_counts():
    recs = [node(0, "shoot", "one"), R("fx.start", 50, rel="near", decl="d", cond="FX_NONE", extra=0, tag=-1, origin=[0, 0, 0]),
            R("fire.pull", 60), R("mystery.kind", 70), node(900, "shoot", "one")]
    g = _cmp(recs)["groups"][0]
    assert g["fx"] == [] and g["other"] == {"fx.start[near]": 1, "fire.pull": 1, "mystery.kind": 1}


# ------------------------------------------------------------------ sounds, projectiles
def test_sounds_and_projectiles():
    recs = [node(0, "shoot", "one"), aev(100, "ae_sound", "mods/abcd/abcd_play_x"),
            R("sound.start", 100, decl="mods/abcd/abcd_play_x", event=1, pos=[0, 0, 0], playing_source="post_result", playing=7, **{"for": "x"}),
            R("sound.start", 500, decl="mods/abcd/abcd_play_y", event=2, pos=[0, 0, 0], playing_source="post_result", playing=0, **{"for": "x"}),
            R("proj.launch", 600, rel="owned", decl="mods/abcd/projectile/p", owner=ENT, origin=[3, 4, 0], dir=[1, 0, 0], from_target=1.0),
            node(900, "shoot", "one")]
    rep = _cmp(recs)
    g = rep["groups"][0]
    assert [s["verdict"] for s in g["sounds"]] == ["played", "refused"]
    assert len(g["sound_without_event"]) == 1 and g["sound_without_event"][0]["decl"].endswith("play_y")
    assert g["projectiles"] == [{"seq": g["projectiles"][0]["seq"], "t": 600, "decl": "mods/abcd/projectile/p", "distance": 5.0}]
    assert rep["totals"]["sounds_refused"] == 1 and rep["totals"]["projectiles"] == 1


def test_legacy_sound_channel_sample_is_unobserved():
    records = [node(0, "shoot", "one"), R("sound.start", 100, decl="sound", playing=0), node(900, "shoot", "one")]
    totals = _cmp(records)["totals"]
    assert totals["sounds_unobserved"] == 1
    assert totals["sounds_refused"] == totals["sounds_played"] == 0


# ------------------------------------------------------------------ render and CLI
def test_render_counts_and_details():
    recs = [node(1000, "shoot", "one"), aev(1100, "ae_sound", "mods/abcd/abcd_play_x"), node(1800, "shoot", "one")]
    rep = _cmp(recs)
    text = tl.render(rep)
    text.encode("ascii")
    line = [x for x in text.splitlines() if x.startswith("TOTAL")][0]
    assert line.split()[1:4] == ["2", "1", "0"]                     # stays, seen, wrong
    assert "ae_setFireMode" in text and "missing" in text and "not_reached" in text


def test_run_timeline_writes_files(tmp_path):
    ev_file = tmp_path / "rec.json"
    ev_file.write_text(json.dumps([node(0, "shoot", "one"), aev(100, "ae_sound", "mods/abcd/abcd_play_x"), node(900, "shoot", "one")]))
    out = tmp_path / "out"
    rep = tl.run_timeline("x", None, ev_file, out, mod=_mod(), source=_src())
    assert rep["totals"]["rows_seen"] == 1 and rep["eternal_source"]
    assert json.loads((out / "timeline.json").read_text())["totals"]["stays"] == 2
    md = (out / "timeline.md").read_text()
    assert md.count("```") == 2 and "TOTAL" in md
    rep2 = tl.run_timeline("x", None, ev_file, tmp_path / "o2", mod=_mod(), no_source=True)
    assert not rep2["eternal_source"]
    assert {r["eternal"] for g in rep2["groups"] for r in g["rows"]} == {"unknown"}


def test_cli_dispatch(monkeypatch):
    from mounts.doom_eternal.eternal.audit import __main__ as m
    seen = {}
    monkeypatch.setattr(tl, "run_timeline", lambda *a, **k: seen.update(a=a) or {"totals": {"stays": 0}})
    assert m.main(["timeline", "x", "--mod", "m", "--events", "e.json", "--out", "o", "--no-source", "--tolerance-ms", "50"]) == 0
    assert seen["a"][0] == "x" and seen["a"][4:7] == (50.0, tl.REACH, True)
