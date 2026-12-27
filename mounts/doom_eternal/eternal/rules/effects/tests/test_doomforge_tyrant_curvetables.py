"""Curve tables of a particle decl: Eternal lists them per stage, 2016 once in the decl; each table becomes a 2016
table decl. Made-up decl text; no game data."""
from __future__ import annotations

import pytest

from mounts.doom_eternal.eternal.rules.effects import fxbuild as F
from mounts.sdk.core.decl.decltext import parse, write

PLAIN = """{
	edit = {
		table = {
			values = {
				times = {
					times[1] = 0.25;
					times[2] = 1;
				}
				values = {
					values[1] = 0.5;
					values[2] = 1;
				}
				numKnots = 3;
			}
		}
	}
}"""
SCALED = """{
	edit = {
		right = 10;
		table = {
			clamp = true;
			curveType = "SPLINE";
			_max = 60;
			values = {
				times = {
					times[1] = 0.5;
					times[2] = 1;
				}
				values = {
					values[0] = 0.25;
					values[2] = 1;
				}
				numKnots = 3;
			}
		}
	}
}"""
PARTICLE = """{
	edit = {
		maxSystemDuration = 500;
		stages = {
			num = 3;
			item[0] = {
				tableDecls = {
					num = 1;
					item[0] = "autogen/a/c_0";
				}
				size = {
					size = {
						size[0] = {
							val0 = 2;
							val1 = 0.5;
							tableIdx = 0;
							calcType = "PARTICLE_CALC_CURVE_GENERIC";
						}
					}
				}
			}
			item[1] = {
				tableDecls = {
					num = 2;
					item[0] = "effect/b";
					item[1] = "autogen/a/c_0";
				}
				size = {
					size = {
						size[0] = {
							val0 = 1;
							tableIdx = 1;
							calcType = "PARTICLE_CALC_CURVE_GENERIC";
						}
					}
				}
				texAnimation = {
					rate = {
						val0 = 40;
						tableIdx = 0;
						calcType = "PARTICLE_CALC_CURVE_GENERIC";
					}
				}
			}
			item[2] = {
				speed = {
					speed = {
						speed[2] = {
							val0 = 3;
							tableIdx = 0;
							calcType = "PARTICLE_CALC_GENERIC";
						}
					}
				}
				tableDecls = {
					num = 1;
					item[0] = "effect/gone";
				}
				size = {
					size = {
						size[0] = {
							val0 = 4;
							val1 = 1;
							tableIdx = 0;
							calcType = "PARTICLE_CALC_CURVE_GENERIC";
						}
					}
				}
			}
		}
	}
}"""


class _Src:
    TEXT = {"autogen/a/c_0": PLAIN, "effect/b": SCALED}

    def has(self, kind, name):
        return kind == "table" and name in self.TEXT

    def text(self, kind, name):
        return self.TEXT[name]


class _Ctx:
    def __init__(self):
        self.src, self.dropped, self.notes, self.rows = _Src(), [], [], []

    def drop(self, decl, t16, key, value, src, reason):
        self.dropped.append((key, value, reason))

    def note(self, subject, eternal, built):
        self.notes.append((subject, eternal, built))

    def row(self, decl, t16, key, value, src="", src_key="", src_value=None, rule="copied"):
        self.rows.append((decl, t16, rule))


def test_a_table_is_written_in_2016s_form_with_the_index_left_out_as_zero():
    assert F.table_text(PLAIN) == "{ min 0 max 1 left 0 right 1 { 0:0, 0.25:0.5, 1:1 } }\n"


def test_min_and_max_are_folded_into_the_points_and_the_flags_carried():
    # _max 60: the lookup is 60 x curve; the points are those values (2016's parser normalises them back itself)
    assert F.table_text(SCALED) == "{ clamp spline min 0 max 1 left 0 right 10 { 0:15, 0.5:0, 1:60 } }\n"


def test_model_action_size_and_distances_use_separate_native_tables():
    ctx = _Ctx()
    ev = parse('{ sizeTable = "effect/b"; offsetTableZ = "effect/b"; offsetTableX = "effect/b"; }')
    F._model_motion_tables(ctx, ev)
    size = ev.scalar("sizeTable")
    offset = ev.scalar("offsetTableZ")
    assert size == '"mods/{{salt}}/effect/b"'
    assert offset == ev.scalar("offsetTableX") == '"mods/{{salt}}/fx_offset_units/effect/b"'
    assert ctx.raw_decls == {
        ("table", "effect/b"): F.table_text(SCALED),
        ("table", "fx_offset_units/effect/b"):
            "{ clamp spline min 0 max 1 left 0 right 10 { 0:%s, 0.5:0, 1:%s } }\n"
            % (F._g(15 * F.UNITS_PER_METRE), F._g(60 * F.UNITS_PER_METRE)),
    }


def test_a_table_with_no_knots_or_an_unknown_curve_is_refused():
    with pytest.raises(ValueError):
        F.table_text("{ edit = { table = { values = { numKnots = 0; } } } }")
    with pytest.raises(ValueError):
        F.table_text(PLAIN.replace("values = {\n\t\t\t\ttimes", 'curveType = "BEZIER";\n\t\t\tvalues = {\n\t\t\t\ttimes'))
    with pytest.raises(ValueError):
        F.table_text("{ edit = { } }")


def test_the_stage_lists_become_the_decls_list_and_every_index_is_renumbered():
    ctx = _Ctx()
    edit = parse(PARTICLE).get("edit")
    order = F.hoist_tables(ctx, edit, "character/x/burst", "particle/character/x/burst")
    assert order == ["autogen/a/c_0", "effect/b"]
    td = edit.get("tableDecls")
    assert edit.children[0] is td and td.scalar("num") == "2"
    assert td.scalar("item[0]") == '"mods/{{salt}}/autogen/a/c_0"' and td.scalar("item[1]") == '"mods/{{salt}}/effect/b"'
    stages = edit.get("stages")
    idx = lambda *path: stages.find(*path).scalar("tableIdx")
    assert idx("item[0]", "size", "size", "size[0]") == "0"
    assert idx("item[1]", "size", "size", "size[0]") == "0"          # its stage's table 1 is the decl's table 0
    assert idx("item[1]", "texAnimation", "rate") == "1"             # its stage's table 0 is the decl's table 1
    # a table the source does not have: its parms lose the index, and that is said
    assert idx("item[2]", "size", "size", "size[0]") is None and idx("item[2]", "speed", "speed", "speed[2]") is None
    assert ("edit.stages.item[2].tableDecls.item[0]", '"effect/gone"', "the curve table is not in the Eternal source") in ctx.dropped
    assert sum(1 for d in ctx.dropped if d[2] == "its table is not carried") == 2
    # each table once, as this mod's own decl
    assert set(ctx.raw_decls) == {("table", "autogen/a/c_0"), ("table", "effect/b")}
    assert ctx.raw_decls[("table", "autogen/a/c_0")] == F.table_text(PLAIN)
    assert [r[0] for r in ctx.rows] == ["autogen/a/c_0", "effect/b"]
    assert "2 table(s)" in ctx.notes[0][1]


def test_particle_tables_outside_an_inventory_use_the_same_archive_as_the_effect():
    from types import SimpleNamespace

    ctx = _Ctx()
    calls = []

    def fetch(folder, name):
        calls.append((folder, name))
        return SCALED

    ctx.effects = SimpleNamespace(assets=SimpleNamespace(decl_text=fetch))
    edit = parse(PARTICLE).get("edit")
    assert F.hoist_tables(ctx, edit, "p", "particle/p") == ["autogen/a/c_0", "effect/b", "effect/gone"]
    assert calls == [("table", "effect/gone")]
    assert ctx.raw_decls[("table", "effect/gone")] == F.table_text(SCALED)
    assert edit.get("stages").find("item[2]", "size", "size", "size[0]").scalar("tableIdx") == "2"
    assert not ctx.dropped


def test_an_index_past_its_stages_list_is_removed_and_a_decl_without_tables_is_left_alone():
    ctx = _Ctx()
    text = PARTICLE.replace('tableIdx = 1;', 'tableIdx = 7;')
    edit = parse(text).get("edit")
    F.hoist_tables(ctx, edit, "p", "particle/p")
    assert edit.get("stages").find("item[1]", "size", "size", "size[0]").scalar("tableIdx") is None
    assert ("edit.stages.item[1].size.size.size[0].tableIdx", "7", "names no table of its stage") in ctx.dropped
    bare = parse("{ edit = { stages = { num = 1; item[0] = { size = { aspectRatio = { val0 = 1; } } } } } }").get("edit")
    before = write(bare)
    assert F.hoist_tables(_Ctx(), bare, "q", "particle/q") == [] and write(bare) == before
