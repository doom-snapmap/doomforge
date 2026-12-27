import json
from pathlib import Path

import pytest

from mounts.doom_dark_ages.darkages import prop_icons as pi
from src import corpus_validator
from mounts.sdk.doom2016.rawmap.codec import deserialize, serialize
from tools.mods import campaign_tile_icons_capture as cap


def test_distant_fx_uses_real_placement_and_full_reaim_plate():
    tile = pi.t.TileSpec("ring", "mods/s/ring", "mods/s/ring", pi.FX_ENTITY_CLASS, "pack",
                         (900., 900., 900.), (0., 0., -450.), "emitter envelope", False)
    crop = dict(grid_size=[32768, 32768, 26624], phase_ms=8250, origin=(-15600, -14300, 512),
                yaw=106., subjects=[(10776.82, 15201.105, 18709.597, 924), (12656.96, 15443.962, 19888.96, 561)],
                target=(11500, 15201, 19150), distance=5000, back_y=16280)
    plan = pi.plan_prop_studio([tile], fx_crops={"ring": crop})
    assert plan["geometry_audit"]["violation_count"] == 0
    st, = plan["batches"][0]
    assert st["isolated"] and st["fx_phase_ms"] == 8250
    assert st["pose"]["angles"] == (0., 90., 0.)
    assert st["pose"]["eye"] == (11500, 10201, 19150)
    base = json.loads(Path("tests/fixtures/maps/test_baseline_small_13k.json").read_text())
    for backdrop in pi.t.BACKDROPS:
        raw, rows = pi.build_prop_studio_rawmap([st], backdrop, base, salt="s")
        doc = deserialize(raw)
        assert doc["snapmap-plus"]["settings"] == {"bounds": "1;32671"}
        assert deserialize(serialize(doc)) == doc
        assert not corpus_validator.validate_rawmap(doc).fatals()
        uid = rows[0]["tile"]
        ent = next(e["entityDef"] for e in doc["entities"] if e["uniqueId"] == uid)
        assert ent["state"]["edit"]["spawnPosition"] == {"x": -15600, "y": -14300, "z": 512}
        assert set(ent["state"]["edit"]) == {"spawnPosition", "spawnOrientation"}
        assert ent["className"] == pi.FX_ENTITY_CLASS and ent["inherit"] == "mods/s/ring"
        refs = doc["references"]["entityEntRefs"]["keyValues"]
        assert refs[uid+1] - refs[uid] == 1
    with pytest.raises(ValueError, match="capture room"):
        pi.plan_prop_studio([tile], fx_crops={"ring": dict(crop, origin=(-17000, 0, 512))})
    with pytest.raises(ValueError, match="crosses"):
        pi.plan_prop_studio([tile], fx_crops={"ring": dict(crop, distance=150)})


def test_room_bounds_account_for_module_translation_and_reject_unreachable_sizes():
    base = json.loads(Path("tests/fixtures/maps/test_baseline_small_13k.json").read_text())
    room = base["instances"][0]
    assert not pi.grid_needs_unlocked_bounds(room, (29696, 28672, 16000))
    for requested in [(29697, 28672, 16000), (29696, 28673, 16000), (29696, 28672, 16001), pi.MAX_GRID_SIZE]:
        assert pi.grid_needs_unlocked_bounds(room, requested)
    with pytest.raises(ValueError, match="32671"):
        pi.grid_needs_unlocked_bounds(room, (32768, 32768, 32768))
    giant = pi.t.TileSpec("giant", "m", "m", "idProp2", "example", (60000, 60000, 1000))
    plan = pi.plan_prop_studio([giant], per_studio=1)
    assert not plan["batches"] and plan["unplaced"][0]["slug"] == "giant"


def test_fx_crop_pins_zero_on_load_and_advances_to_source_phase(tmp_path, monkeypatch):
    cfg = cap.CaptureConfig(run_dir=tmp_path)
    cap._write(tmp_path / "plan.json", {"fx_batches": [0], "batches": [[{"slug": "ring", "fx_phase_ms": 8250}]]})
    (tmp_path / "studio-00-black.rawmap.json").write_bytes(b"{}")
    calls = []

    class Client:
        def guard(self, _):
            return {"stage": "EDITOR"}, {}

        def call(self, path, body=None, **kwargs):
            calls.append((path, body))
            if path.startswith("/read/cvar_read"):
                return {"cvars": {"g_stopTime": {"string": "1"}}}
            return {"ok": True, "verdict": "CLEAN"}

    monkeypatch.setattr(cap.time, "sleep", lambda seconds: calls.append(("sleep", seconds)))
    monkeypatch.setattr(cap, "ensure_object_mode", lambda client: None)
    cap.load_studio(cfg, Client(), 0, "black")
    assert calls[0] == ("/step/editor_anim_freeze", {"freeze": True, "time_ms": 0})
    assert calls[-4:] == [("/step/console", {"command": "g_stopTime 0"}), ("sleep", 8.25),
                          ("/step/editor_anim_freeze", {"freeze": True, "time_ms": 8250}),
                          ("/step/console", {"command": "g_stopTime 1"})]
    assert cap._read(tmp_path / "load-00-black.json")["fx_phase"]["requested_ms"] == 8250
