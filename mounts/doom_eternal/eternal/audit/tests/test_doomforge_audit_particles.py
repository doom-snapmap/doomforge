"""The particle census comparator (doomforge.eternal.audit.particles). Made-up decl text and records; no game data."""
from __future__ import annotations

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.audit import particles as PC

DECL = """{
    edit = {
        stages = {
            num = 4;
            item[0] = {
                systemProperties = { totalParticles = 12; particleLife = 2; material = "effect/smoke/a"; }
            }
            item[1] = {
                systemProperties = { totalParticles = 3; particleLife = 1; material = "effect/misc/b"; }
            }
            item[2] = {
                systemProperties = { totalParticles = 1; }
                light = { isLight = true; }
            }
            item[3] = {
                newSystem = true;
                systemPropertiesNEW = {
                    material = "effect/debris/c";
                    lifeTime = { baseValue = 0.4; modifiers = { num = 1;
                        item[0] = { className = "idParticleScalarModifierVariance"; object = { variance = 2; } } } }
                    spawnMode = "PSPAWN_MODE_AMOUNT";
                    cpuSpawnRate = { baseValue = 1600; }
                    emissionTime = 0.1;
                }
            }
        }
    }
}"""


def ev(t, stages, prt="mods/abc/fx/p", decl="mods/abc/fx/f", name="item"):
    return {"kind": "fx.stages", "t": t, "decl": decl, "name": name, "prt": prt, "ent": {"name": "e1"},
            "stages": stages}


def rows(events):
    tree = parse(DECL)
    return {r.stage: r for r in PC.compare(events, lambda n: tree if n == "fx/p" else None)}


def test_expectations_read_legacy_new_and_light_stages():
    exp = {e.stage: e for e in PC.expect_particle(parse(DECL))}
    assert exp[0].kind == "legacy" and exp[0].count == 12 and exp[0].life == 2
    assert exp[2].kind == "light" and exp[2].count == 0
    assert exp[3].kind == "new" and exp[3].count == 1600 and abs(exp[3].life - 1.2) < 1e-6
    assert PC.eternal_name("mods/abc/fx/p") == "fx/p" and PC.eternal_name("fx/p") == "fx/p"


def test_a_stage_that_draws_enough_for_long_enough_is_drawn():
    r = rows([ev(t, [[0, 11, -1, None], [1, 3, -1, None], [3, 1500, -1, None]]) for t in range(0, 2100, 100)])
    assert r[0].verdict == "drawn" and r[0].drawn_max == 11 and (r[0].drawn_first_ms, r[0].drawn_last_ms) == (0, 2000)
    assert r[1].verdict == "drawn" and r[3].verdict == "drawn" and r[2].verdict == "light"


def test_missing_few_many_short_and_extra_are_flagged():
    r = rows([ev(0, [[0, 0, -1, None], [1, 9, -1, None], [3, 170, -1, None], [7, 4, -1, None]]),
              ev(100, [[0, 0, -1, None], [1, 9, -1, None], [3, 170, -1, None], [7, 4, -1, None]])])
    assert r[0].verdict == "missing"                 # recorded, never a particle
    assert r[1].verdict == "many"                    # 9 against Eternal's 3
    assert r[3].verdict == "few"                     # 170 against 1600
    assert r[7].verdict == "extra"
    r = rows([ev(0, [[0, 12, -1, None]])])
    assert r[0].verdict == "short"                   # 100 ms of a 2 s life
    r = rows([ev(0, [[1, 3, -1, None]]), ev(100, [[1, 3, -1, None]])])
    assert r[0].verdict == "missing" and not r[0].recorded   # no draw record at all
    r = rows([ev(0, [[0, 0, -1, None]])])
    assert r[0].verdict == "unsampled"               # one sample only: the play ran past the recording


TRAIL = """{ edit = { stages = { num = 1; item[0] = {
    systemProperties = { totalParticles = 15; particleLife = 2; material = "effect/smoke/w"; }
    orientation = { type = "POR_TRAIL"; numTrails = 5; } } } } }"""


def test_a_trail_counts_quads_up_to_its_segments():
    tree = parse(TRAIL)
    def verdict(n):
        evs = [ev(t, [[0, n, -1, None]]) for t in range(0, 2100, 100)]
        return PC.compare(evs, lambda name: tree)[0].verdict
    assert verdict(15) == "drawn" and verdict(90) == "drawn"     # 15 particles of up to 6 quads
    assert verdict(181) == "many" and verdict(7) == "few"


def test_split_copies_are_summed_back_into_their_stage():
    tree = parse(DECL)
    evs = [ev(t, [[3, 170, -1, None], [4, 170, -1, None], [5, 160, -1, None]]) for t in (0, 100)]
    r = {x.stage: x for x in PC.compare(evs, lambda n: tree, copies={"fx/p": {4: 3, 5: 3}})}
    assert r[3].drawn_max == 500 and 4 not in r and 5 not in r


def test_place_and_size_against_the_bounds():
    b = ((-1.0, -1.0, 0.0), (1.0, 1.0, 2.0))                     # metres: 105 x 105 units
    m = lambda w, h, x, z: {"frames": 3, "width": w, "height": h, "right": x, "up": z}  # noqa: E731
    assert PC.judge_place(b, 1.0, m(80, 90, 0, 50))[0] == "placed"
    assert PC.judge_place(b, 1.0, m(80, 90, 300, 50))[0] == "misplaced"
    assert PC.judge_place(b, 1.0, m(400, 90, 0, 50))[0] == "large"
    assert PC.judge_place(b, 1.0, m(10, 12, 0, 50))[0] == "small"
    assert PC.judge_place(b, 2.0, m(160, 180, 0, 100))[0] == "placed"   # the fx item's size scales the bounds
    assert PC.judge_place(b, 1.0, None)[0] == "unseen"


def test_the_table_has_one_line_per_stage():
    text = PC.table(PC.compare([ev(0, [[0, 12, -1, None]])], lambda n: parse(DECL)))
    assert text.count("\n") == 1 + 4 and "| fx/p | 3 | new |" in text
