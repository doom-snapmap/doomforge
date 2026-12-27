from mounts.sdk.doom2016.checks import render_programs


def test_ribbon_and_particle_looks_are_effects_and_unknown_looks_fail(tmp_path, monkeypatch):
    monkeypatch.setattr(render_programs, "vt_rows", lambda _: [])
    materials = tmp_path / "decls/material"
    materials.mkdir(parents=True)
    for kind in ("particle", "ribbon", "particle_unknown"):
        (materials / f"{kind}.decl").write_text("{\ntype " + kind + "\n}\n")
    rows = render_programs.table(tmp_path, {})
    assert [r["material"] for r in rows if r["kind"] == "effect"] == ["particle", "ribbon"]
    assert [r["material"] for r in render_programs.violations(rows, set())] == ["particle_unknown"]
