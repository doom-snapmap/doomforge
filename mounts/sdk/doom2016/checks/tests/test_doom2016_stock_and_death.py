"""The stock checks (doomforge.doom2016.checks.stock_population) and the death path (doomforge.doom2016.checks.death):
each case seeds the fault the live passes found and requires it to be caught from data alone; the installed-game
cases read the real stock population and skip plainly without DOOM 2016."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from mounts.sdk.doom2016.checks import death as D
from mounts.sdk.doom2016.checks import stock_population as SP


def pop(values: dict) -> SP.Population:
    return SP.Population({"schema": SP.SCHEMA, "types": {t: {p: SP._summary(v) for p, v in paths.items()}
                                                         for t, paths in values.items()}})


AF_TEXT = """{
settings {
\tmodel "x.md6"
\tnoMoveTranslation %s
\tsuspendSpeed 20, 30, 40, 60
}
body "hips" {
\tjoint "hips"
\tmod both
\tmodel box( ( -44, -18, -18 ), ( 44, 18, 18 ) )
}
}
"""


def test_a_length_at_52_times_every_stock_figure_is_far():
    # the seeded fault: a figure's noMoveTranslation written x 52.49 (R-LV8: 524.93 against 10; R-ST1 writes 2016's own)
    p = pop({"articulatedfigure": {"settings.noMoveTranslation": [10.0] * 150 + [9.0],
                                   "settings.suspendSpeed": [20.0, 30, 40, 60] * 40,
                                   "body.box": [5.0 + i % 120 for i in range(900)],
                                   "body.box_side": [3.0 + i % 60 for i in range(2700)]}})
    rows = SP.check({("articulatedfigure", "x"): AF_TEXT % "524.934"}, p)
    far = [r for r in rows if r["far"]]
    assert [r["path"] for r in far] == ["settings.noMoveTranslation"]
    assert far[0]["stock"]["max"] == 10.0 and "52.5 x above the largest" in far[0]["how"]
    assert not [r for r in SP.check({("articulatedfigure", "x"): AF_TEXT % "10"}, p) if not r.get("rare")]


def test_a_particle_stage_far_brighter_than_any_stock_stage_is_caught_through_its_look():
    stage = """{ edit = { stages = { num = 1; item[0] = { systemProperties = { material = "m/spark"; totalParticles = 100; }
        size = { size = { size[0] = { val0 = 3.6; } } } genericParm = { genericParm = { genericParm[0] = { val0 = 0.6; } } } } } } }"""
    p = pop({"particle": {"<stage brightness>": [1 + 10 * (i % 100) / 100 for i in range(1000)] + [1001.0],
                          "<stage light>": [float(10 + i) for i in range(1000)]}})
    look = "{\n\ttype\tparticle\n\tglow\t50\n}"
    rows = SP.check({("particle", "p"): stage}, p, material_of=lambda m: look if m == "m/spark" else None)
    bright = [r for r in rows if r["path"].startswith("<stage brightness>")]
    assert bright and bright[0]["value"] == pytest.approx(50 * (1 + 200 * 0.6)) and bright[0]["far"]
    # the same stage on 2016's own program (1 + 10 gp0 = 7) is ordinary
    rows = SP.check({("particle", "p"): stage}, p, material_of=lambda m: None)
    assert not [r for r in rows if r["path"].startswith("<stage brightness>")]


STAGE = """{ edit = { stages = { num = 2;
    item[0] = { systemProperties = { material = "m/a"; totalParticles = 10; diversity = %s; }
                friction = { friction = { friction[0] = { val0 = %s; val1 = %s; } } }
                colorAttributes = { fadeColor = { x = %s; y = 0.3; } } }
    item[1] = { systemProperties = { material = "m/a"; totalParticles = 10; } } } } }"""


def _particle_pop(defaults: bool = True) -> SP.Population:
    """A stock population as Population.build reads it: stage numbers, and the reset value of every key a stage
    leaves out."""
    stock = [STAGE % (1 + i % 900, 0.1 + (i % 9) / 10, 0.1 + (i % 9) / 10, 0.05 + (i % 19) / 20) for i in range(400)]
    vals: dict[str, list[float]] = {}
    for text in stock:
        for path, v in SP.decl_numbers(text):
            vals.setdefault(SP.fold(path), []).append(SP.engine_value("particle", path, v))
        for path, v in (SP.decl_defaults("particle", text) if defaults else ()):
            vals.setdefault(path, []).append(v)
    return pop({"particle": vals})


def test_a_key_a_stock_stage_leaves_out_counts_at_the_engines_reset_value():
    """R-ST1: 2016's texts never write a reset value (fadeColor 0: VK 0x1418EDD30), so a stage fading to near black
    was judged below every stock stage although thousands of stock stages fade to 0."""
    dark = STAGE % (7, 0.5, 0.5, 0.000106)
    rows = lambda p: [r for r in SP.check({("particle", "p"): dark}, p) if "fadeColor.x" in r["path"] and r["far"]]
    assert rows(_particle_pop(defaults=False))                   # the population without the reset: far
    assert not rows(_particle_pop())
    st = _particle_pop().stats("particle", "edit.stages.item[].colorAttributes.fadeColor.w")
    assert st["n"] == 800 and st["max"] == 0.0                   # w: written by no stage, 0 on every one
    fx = '{ edit = { editEvents = { num = 2; item[0] = { type = "FX_DECAL"; fadeOutTime = 0.5; } item[1] = { type = "FX_LIGHT"; } } } }'
    assert sorted(SP.decl_defaults("fx", fx)) == [("edit.editEvents.item[].fadeInTime", 0.0)] * 2 + \
        [("edit.editEvents.item[].fadeOutTime", 0.0)]


def test_a_number_is_judged_as_the_engine_reads_it():
    """R-ST1: a stage friction past 1 draws as 1 in both games (clamped, VK 0x1419B8080); a diversity is a seed
    (& 0x7fff into an LCG, VK 0x1419B1400), never a magnitude."""
    p = _particle_pop()
    outside = lambda text: {r["path"].rsplit(".", 1)[-1] for r in SP.check({("particle", "p"): text}, p)
                            if not r["rare"]}
    assert outside(STAGE % (31961, 7, 7, 0.3)) == set()         # Eternal's friction 7, a copy's seed 31,961
    assert outside(STAGE % (-3, 0.5, 0.5, 0.3)) == {"diversity"}  # not a seed the engine reads
    assert outside(STAGE % (12.5, 0.5, 0.5, 0.3)) == {"diversity"}
    assert [r["far"] for r in SP.check({("particle", "p"): STAGE % (-3, 0.5, 0.5, 0.3)}, p) if not r["rare"]] == [True]
    assert SP.engine_value("particle", "edit.stages.item[4].friction.friction.friction[2].val1", 7.0) == 1.0
    assert SP.engine_value("particle", "edit.stages.item[4].size.size.size[0].val0", 7.0) == 7.0


def test_a_value_inside_the_stock_range_is_never_a_failure_and_a_rare_one_is_marked_rare():
    st = SP._summary([float(i) for i in range(1, 1001)])
    assert SP.judge(st, 500.0) is None
    rare = SP.judge(st, 999.9)
    assert rare is not None and rare["rare"] and not rare["far"]
    assert SP.judge(st, 1500.0) is None              # inside RANGE_FACTOR of the largest
    assert SP.judge(st, 5000.0)["far"] is False or SP.judge(st, 5000.0)["ratio"] == 5.0
    signed = SP._summary([float(i) for i in range(-50, 51)])
    assert SP.judge(signed, 120.0) is not None and SP.judge(signed, 60.0) is None


# ------------------------------------------------------------------ the death path
STOCK_BURN = [{"name": "death_fade", "type": "FX_RENDERPARM", "delay": "0", "starts": ["FX_START_DEATH_2"]},
              {"name": "sound_burn_away", "type": "FX_SOUND", "delay": "0", "starts": ["FX_START_DEATH_2"]}]


def stock() -> D.Stock:
    return D.Stock(burn=STOCK_BURN, burn_shared_by=7, body_end=(4000, 1000, "FX_START_DEATH_2"),
                   body_end_counts={"(4000, 1000, 'FX_START_DEATH_2')": 194},
                   ragdoll_start=Counter({"ae_aFStart": 1166, "ae_startRagdoll": 1}),
                   after_start=Counter({"ae_sound": 210, "ae_unbind": 72}), gore_clips=1167, leads=[0.0, 1.0])


def fx(items: list[tuple[str, str, str]]) -> str:
    body = "".join(f'item[{i}] = {{ name = "{n}"; type = "{t}"; startCondition = {{ num = 1; item[0] = "{c}"; }} '
                   f'renderParm = "deathfadeopacity"; }}' for i, (n, t, c) in enumerate(items))
    return f"{{ edit = {{ editEvents = {{ num = {len(items)}; {body} }} }} }}"


def mod(body_fx, ai_fx, body_end="fadeAndRemoval = { fadeAfterMS = 4000; removeAfterMS = 1000; fxCondition = \"FX_START_DEATH_2\"; }",
        body_rows="", ai_rows=""):
    return {
        ("entitydef", "ai/x"): '{ class = "idAI2"; edit = { fxDecl = "mods/abcdefgh/fx/x"; '
                               'renderModelInfo = { model = "mods/abcdefgh/x.md6"; } } }',
        ("entitydef", "gore/x_body"): '{ class = "idGoreEntity"; edit = { fxDecl = "mods/abcdefgh/fx/body"; '
                                      'renderModelInfo = { model = "mods/abcdefgh/x_body.md6"; } '
                                      'afProperties = { articulatedFigure = "mods/abcdefgh/x_body"; } ' + body_end + ' } }',
        ("fx", "fx/x"): ai_fx, ("fx", "fx/body"): body_fx,
        ("md6def", "x.md6"): '{ events {\n anim "md6/mods/abcdefgh/kill/k.md6anim" {\n' + ai_rows + "\n}\n}\n}",
        ("md6def", "x_body.md6"): '{ events {\n anim "md6/mods/abcdefgh/kill/k.md6anim" {\n' + body_rows + "\n}\n}\n}",
    }


def row(name, frame):
    return f'event "{name}" {{\n frame {frame}\n row 0\n}}\n'


GOOD_BURN = fx([("death_fade", "FX_RENDERPARM", "FX_START_DEATH_2"), ("sound_burn_away", "FX_SOUND", "FX_START_DEATH_2")])


def test_a_port_on_2016s_single_sequence_has_no_difference():
    m = mod(GOOD_BURN, GOOD_BURN, body_rows=row("ae_hideRenderModel", 0) + row("ae_showRenderModel", 1) +
            row("ae_aFBeginSync", 40) + row("ae_aFStart", 43) + row("ae_sound", 50),
            ai_rows=row("ae_hideRenderModel", 2))
    assert D.check(m, stock()) == []


def test_each_seeded_death_fault_is_caught_with_the_stock_rows_beside_it():
    # Eternal's burn carried (fire particles, no sound), a whole-model fade on the first death condition (the
    # second demon's disappear-reappear), Eternal's ragdoll event on a gore body, the burn and removal rows after
    # the ragdoll start (R-LV8), Eternal's body timer, and the AI hidden before its body shows
    eternal_burn = fx([("burn_away_fire", "FX_PARTICLE", "FX_START_DEATH_2"),
                       ("death_fade", "FX_FADE_PARENT", "FX_START_DEATH_1")])
    m = mod(eternal_burn, GOOD_BURN,
            body_end="fadeAndRemoval = { fadeAfterMS = 10000; removeAfterMS = 10000; }",
            body_rows=row("ae_hideRenderModel", 0) + row("ae_showRenderModel", 30) + row("ae_startRagdoll", 43) +
                      row("ae_startFX", 69) + row("ae_removeTime", 70),
            ai_rows=row("ae_hideRenderModel", 1))
    what = sorted(r["what"] for r in D.check(m, stock()))
    assert what == ["body end", "burn", "fade before the burn", "ragdoll start", "rows after the ragdoll start",
                    "visibility handoff"]
    rows = {r["what"]: r for r in D.check(m, stock())}
    assert rows["rows after the ragdoll start"]["mine"] == ["ae_startFX", "ae_removeTime"]
    assert rows["body end"]["stock"] == ["(4000, 1000, 'FX_START_DEATH_2')"]
    assert "lead -29" in rows["visibility handoff"]["mine"][0]


def _doom():
    from mounts.sdk.local_paths import resolve_local_path

    try:
        root = Path(resolve_local_path("DOOM_INSTALL"))
    except RuntimeError:
        return None
    return root if (root / "base" / "snap_gameresources.pindex").is_file() else None


@pytest.mark.mounted
def test_the_installed_games_sequence_and_population_are_read():
    root = _doom()
    if root is None:
        pytest.skip("needs the installed DOOM 2016 (DOOM_INSTALL)")
    st = D.Stock.read(root)
    assert st.body_end == (4000, 1000, "FX_START_DEATH_2") and st.burn_shared_by >= 7
    assert st.ragdoll_start.most_common(1)[0][0] == "ae_aFStart" and st.gore_clips > 1000
    assert {"death_fade", "sound_burn_away"} <= {i["name"] for i in st.burn}
    p = SP.Population.build(root, types=("fx",))
    nm = p.stats("articulatedfigure", "settings.noMoveTranslation")
    assert nm["n"] > 100 and nm["max"] <= 20


def test_a_figure_far_heavier_than_any_stock_figure_is_caught_by_its_derived_mass():
    """R-AR4b: a body's mass (its box volume x its density) and the figure's total are judged against stock, which a
    density or a box side inside the stock range cannot show."""
    heavy = AF_TEXT.replace("\tmod both\n", "\tmod both\n\tdensity 0.2\n") % "10"
    vals = dict(SP.af_numbers(heavy))
    assert vals["<body mass>"] == pytest.approx(88 * 36 * 36 * 0.2) and vals["<figure mass>"] == vals["<body mass>"]
    p = pop({"articulatedfigure": {"<body mass>": [1.0 + i % 50 for i in range(500)],
                                   "<figure mass>": [20.0 + i % 80 for i in range(100)],
                                   "body.density": [0.0005, 0.002, 0.2] * 100,
                                   "body.box": [5.0 + i % 120 for i in range(900)],
                                   "body.box_side": [3.0 + i % 60 for i in range(2700)],
                                   "settings.noMoveTranslation": [10.0] * 151}})
    far = {r["path"] for r in SP.check({("articulatedfigure", "x"): heavy}, p) if r["far"]}
    assert far == {"<body mass>", "<figure mass>"}
    # a figure with a body that is not a box gives no figure mass
    mixed = heavy.replace('}\n}\n', '}\nbody "b" {\n\tmodel bone( ( 0, 0, 0 ), ( 0, 0, 9 ), 2 )\n\tdensity 0.002\n}\n}\n')
    assert "<figure mass>" not in dict(SP.af_numbers(mixed))
