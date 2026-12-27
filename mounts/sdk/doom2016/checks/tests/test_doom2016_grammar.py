"""mounts.sdk.doom2016.checks.grammar and the two converter rules it guards (R-RF1): synthetic, no game input.

The pack refused at boot on 2026-11-24 carried two lines 2016's parsers refuse: an md6Def row ``vec3`` with no value
(the second ported demon's rush_swipe clip) and an animWeb node key ``debugFlags`` (the third ported demon's web)."""
from __future__ import annotations

from pathlib import Path

from mounts.sdk.doom2016.anim import vocab
from mounts.sdk.doom2016.checks import grammar as G
from mounts.doom_eternal.eternal.rules.animation.animweb import convert_animweb
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, write
from mounts.doom_eternal.eternal.rules.animation.md6def import DeclNamer, convert_events

CLIP = "md6/characters/monsters/arachnotron/base/motion/combat/rush_swipe.md6anim"
ROW = '''{{
	events {{
		anim "{clip}" {{
			event "ae_aDC_TranslationMaxCorrectionPerFrame" {{
				frame 0
				row 0
				locked 0
				vec3 {value}
			}}
		}}
	}}
}}
'''


def _rows(text: str) -> list[dict]:
    out: list[dict] = []
    G.md6_rows("x.md6.decl", G.parse_text(text), out)
    return out


def test_a_vec3_row_without_its_value_is_refused_and_with_it_reads():
    bare = _rows(ROW.format(clip=CLIP, value="").replace("vec3 \n", "vec3\n"))
    assert [f["fault"] for f in bare] == ["value"] and "'vec3' has no value" in bare[0]["detail"]
    assert _rows(ROW.format(clip=CLIP, value="( 2.5 0 -1 )")) == []
    assert [f["fault"] for f in _rows(ROW.format(clip=CLIP, value="1"))] == ["value"]   # not ( x y z )


def test_a_row_token_must_fit_its_format_and_count():
    text = ROW.format(clip=CLIP, value="( 1 2 3 )").replace("vec3 ( 1 2 3 )", "float 1")
    assert [f["fault"] for f in _rows(text)] == ["format"]
    text = ROW.format(clip=CLIP, value="( 1 2 3 )").replace("vec3 ( 1 2 3 )", "vec3 ( 1 2 3 )\n\t\t\t\tint 2")
    assert [f["fault"] for f in _rows(text)] == ["arity"]


def test_the_converter_keeps_a_vec3_value():
    ev = parse_text("{\nevents {\n" + f'''anim "{CLIP}" {{
  event "ae_aDC_TranslationMaxCorrectionPerFrame" {{
    frame 0
    row 0
    locked 0
    vec3 ( 0.25 0 0 )
  }}
}}''' + "\n}\n}").find("events")
    out, rep, rows = convert_events(ev, {CLIP}, {CLIP: 30}, DeclNamer({}))
    text = write(out)
    assert "vec3 ( 0.25 0 0 )" in text
    assert rows[0]["args"] == ["( 0.25 0 0 )"]
    assert rep["problems"] == []


def test_vocab_reads_the_row_tokens_as_the_parser_does():
    # the converter's table and the gate's agree on every token the parser compares
    for tok, (_shape, fits) in G.ROW_TOKENS.items():
        if fits is None:
            assert vocab.token_accepts(tok, "x")
            continue
        for ch in "bifva2s15d":
            assert vocab.token_accepts(tok, ch) == (ch in fits), (tok, ch)
    assert "vector" not in vocab.ACCEPTS                  # the parser compares "vec3"; "vector" is an unknown arg
    for decl in ("sound", "projectile", "md6Def", "entityDef", "particle"):
        assert vocab.is_decl_token(decl) and vocab.token_accepts(decl, "d")
        assert G._row_token(decl) == ("token", "d")
    assert vocab.is_enum_token("fxCondition_t") and G._row_token("fxCondition_t") == ("enum", "i")


WEB = '''{
	props {
		gridSize 32
	}
	states {
		state "a" {
		}
	}
	subWebs {
		subWeb "main" {
			node "a" {
				props {
					delta DELTA_DEFAULT
					pos ( 0 0 0 )
					stopTransition
					debugFlags DISABLED
				}
				blendTrees {
				}
				edges {
				}
			}
		}
	}
}
'''


def test_a_node_props_key_2016_does_not_read_is_refused():
    out: list[dict] = []
    G.animweb("w.decl", G.parse_text(WEB), out)
    assert [(f["fault"], f["detail"].split("'")[1]) for f in out] == [("key", "debugFlags")]
    out = []
    G.animweb("w.decl", G.parse_text(WEB.replace("\t\t\t\t\tdebugFlags DISABLED\n", "")), out)
    assert out == []


def test_the_converter_drops_a_node_props_key_2016_does_not_read():
    text, rep = convert_animweb(WEB, set())
    assert "debugFlags" not in text and "stopTransition" in text
    assert rep["node_props_dropped"] == {"debugFlags DISABLED": 1}
    out: list[dict] = []
    G.animweb("w.decl", G.parse_text(text), out)
    assert out == []


def test_blocks_out_of_order_are_refused():
    out: list[dict] = []
    swapped = WEB.replace("\t\t\t\tblendTrees {\n\t\t\t\t}\n\t\t\t\tedges {\n\t\t\t\t}\n",
                          "\t\t\t\tedges {\n\t\t\t\t}\n\t\t\t\tblendTrees {\n\t\t\t\t}\n")
    G.animweb("w.decl", G.parse_text(swapped.replace("\t\t\t\t\tdebugFlags DISABLED\n", "")), out)
    assert [f["fault"] for f in out] == ["order"]


def test_a_folder_is_read_whole_and_never_written(tmp_path: Path):
    md6 = tmp_path / "meshes" / "x" / "a.md6.decl"
    web = tmp_path / "decls" / "animweb" / "a.decl"
    other = tmp_path / "decls" / "damage" / "b.decl"
    for p, body in ((md6, ROW.format(clip=CLIP, value="")), (web, WEB), (other, "{\n\tdamage 5\n")):
        p.parent.mkdir(parents=True)
        p.write_text(body, encoding="utf-8")
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    out = G.check_folder(tmp_path)
    assert out["counts"] == {"md6def": 1, "animweb": 1, "handsweb": 0, "decl": 1, "rows": 1}
    assert sorted(f["fault"] for f in out["findings"]) == ["key", "parse", "value"]
    assert {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")} == before
