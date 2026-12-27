"""A wound's spray condition 2016 does not name is carried under a free cinematic condition (R-LV1)."""
from __future__ import annotations

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.gore import build as B

MAIN = """{
	edit = {
		editEvents = {
			num = 2;
			item[0] = { name = "a"; startCondition = { num = 1; item[0] = "FX_CINEMATIC_1"; } }
			item[1] = { name = "b"; startCondition = { num = 1; item[0] = "FX_SPAWN_START"; }
			            stopCondition = { num = 1; item[0] = "FX_CINEMATIC_3"; } }
		}
	}
}"""


def test_free_conditions_skip_the_ones_the_demons_fx_uses():
    conds = {f"FX_CINEMATIC_{i}" for i in range(1, 12)} | {"FX_SPAWN_START"}
    free = B._free_conditions(parse(MAIN), conds)
    assert "FX_CINEMATIC_1" not in free and "FX_CINEMATIC_3" not in free      # started, stopped by the demon's fx
    assert "FX_CINEMATIC_9" in free
    assert free[0] == "FX_CINEMATIC_2" and "FX_CINEMATIC_11" in free and "FX_CINEMATIC_12" not in free  # 2016's only


class _Ctx:
    class names:
        fx = "x/demon"

    def __init__(self, main):
        self.out = {("fx", "x/demon"): type("O", (), {"root": main})()}


def test_no_spray_outside_2016s_list_changes_nothing():
    wounds = {"w": parse('{ edit = { visuals = { goreSpray = { sprayFX = "FX_GORE_SPRAY_1"; tagJoint = "j"; } } } }')}
    rows = []
    assert B.carry_wound_sprays(_Ctx(parse(MAIN)), rows, wounds, "x/demon", {"FX_GORE_SPRAY_1"}) == {} and rows == []


def test_a_condition_any_clip_wound_or_other_decl_names_is_not_free():
    conds = {f"FX_CINEMATIC_{i}" for i in range(1, 12)}
    named = 'event "ae_startFX" { fxCondition_t FX_CINEMATIC_2 }\nsprayFX = "FX_CINEMATIC_4";\nitem[0] = "FX_CINEMATIC_5";'
    free = B._free_conditions(parse(MAIN), conds, named)
    assert not {"FX_CINEMATIC_2", "FX_CINEMATIC_4", "FX_CINEMATIC_5"} & set(free)
    assert free[0] == "FX_CINEMATIC_6"


def test_unknown_wound_condition_uses_one_named_manager(monkeypatch):
    from types import SimpleNamespace
    from mounts.sdk.core.decl.decltext import unquote

    def effect(name, cond):
        return parse('{ edit = { editEvents = { num = 1; item[0] = { name = "' + name +
                     '"; startCondition = { num = 1; item[0] = "' + cond + '"; } } } } }')

    first, second = "other/plate", "other/entity"
    unknown = "FX_VEH_START_MONSTERBASHER"
    src = {first: effect("shards", unknown), second: effect("step", unknown)}
    ctx = SimpleNamespace(names=SimpleNamespace(fx=second),
                          src=SimpleNamespace(tree=lambda _, n: src[n], has=lambda _, n: n in src),
                          out={("fx", first): SimpleNamespace(root=parse(MAIN))})
    wounds = {"split": parse('{ edit = { visuals = { goreSpray = { sprayFX = "' + unknown + '"; } } } }')}
    converted = []
    monkeypatch.setattr(B, "_carry_events", lambda ctx, picks, *rest:
                        converted.extend((owner, unquote(row.scalar("name"))) for owner, row in picks))
    assert B.carry_wound_sprays(ctx, [], wounds, first, {"FX_CINEMATIC_2"})
    assert converted == [(first, "shards")]
    src[first] = effect("quiet", "FX_NONE")
    converted.clear()
    assert not B.carry_wound_sprays(ctx, [], wounds, first, {"FX_CINEMATIC_2"})
    assert not B.carry_wound_sprays(ctx, [], wounds, "", {"FX_CINEMATIC_2"})
    assert converted == []


def test_gore_container_inherits_its_fx_even_when_model_and_wounds_are_complete():
    from mounts.doom_eternal.eternal.read.gore import EternalGore

    data = {"lineage": '{ edit = { fxDecl = "odd/path/fumes"; } }',
            "child": '{ inherit = "lineage"; edit = { model = "new"; wounds = { num = 0; } } }',
            "clear": '{ inherit = "child"; edit = { fxDecl = ""; } }'}
    class Corpus(EternalGore):
        def __init__(self):
            pass

        def has_decl(self, kind, name):
            return name in data

        def decl(self, kind, name):
            return parse(data[name])

    source = Corpus()
    assert source.model_container("child").scalar("edit", "fxDecl") == '"odd/path/fumes"'
    assert source.model_container("clear").scalar("edit", "fxDecl") == '""'


def test_wound_gate_resolves_the_exact_gore_and_actor_fx_owners(monkeypatch):
    from mounts.doom_eternal.eternal import treatment
    from mounts.doom_eternal.eternal.read import decls as source_decls

    def fx(name):
        return '{ edit = { editEvents = { num = 1; item[0] = { name = "' + name + '"; ' + \
               'startCondition = { num = 1; item[0] = "FX_CINEMATIC_9"; } } } } }'

    wound = '{ edit = { visuals = { goreSpray = { sprayFX = "FX_CINEMATIC_9"; } } } }'
    source = {("gorecontainer","pod"): '{ inherit = "old/chassis"; edit = {} }',
              ("gorecontainer","old/chassis"): '{ edit = { fxDecl = "fx/gore/dust"; } }',
              ("fx","fx/gore/dust"): fx("shards"), ("gorewounds","capacitor/split"): wound,
              ("fx","sibling/common"): fx("wrong"), ("fx","actor/common"): fx("footstep")}

    class Corpus:
        def __init__(self, path):
            pass

        def names(self, kind):
            return [n for t,n in source if t == kind]

        def has(self, kind, name):
            return (kind,name) in source

        def tree(self, kind, name):
            return parse(source[kind,name])

    monkeypatch.setattr(source_decls, "EternalDecls", Corpus)
    decls = {("entitydef","my/pod"): 'fxDecl = "effects/actor/common";',
             ("goregraph","ai/pod"): 'fxDecl = "effects/fx/gore/dust"; areaWoundDecl = "decls/gorewounds/wounds/pod/split";',
             ("gorewounds","wounds/pod/split"): wound, ("fx","fx/gore/dust"): fx("shards")}

    def result():
        rows = []
        treatment.wound_fx(rows, decls, {"container":"pod"}, "abcdefgh", "pod",
                           {"names":{"entitydef":"mods/abcdefgh/my/pod"}})
        return rows[-1]["ok"]

    assert result()
    decls["fx","fx/gore/dust"] = fx("footstep")
    assert not result()
    source["fx","fx/gore/dust"] = fx("nothing").replace("FX_CINEMATIC_9","FX_NONE")
    assert not result()
    decls["fx","fx/gore/dust"] = fx("quiet").replace("FX_CINEMATIC_9","FX_NONE")
    assert result()
    del source["fx","fx/gore/dust"]
    assert result()
