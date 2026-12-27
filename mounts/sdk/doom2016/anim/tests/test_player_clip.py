"""Unit and mounted-archive tests for DOOM 2016 player-skeleton clip import (Phase 4 Lane C1)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from mounts.sdk.doom2016.anim import anim_frames, anim_tracks, player_clip


def test_omni_roll_mp_male_roundtrip():
    raw = player_clip.build_omni_roll_clip(
        player_clip.MP_MALE_PROFILE,
        direction_deg=0.0,
        distance=160.0,
        duration=0.55,
        fps=30,
    )
    info = player_clip.verify_player_clip(raw, player_clip.MP_MALE_PROFILE)
    assert info["crc"] == 0x9AF9
    assert info["num_frames"] >= 16
    assert 0 in info["animT"]
    assert 8 in info["animR"]  # hips

    # Verify origin root-motion translation decodes accurately from 0 -> +160 along +X
    c = player_clip.parse_container(raw)
    blob = anim_frames.AnimBlob(c["blob"], ">")
    _r0, t0 = anim_frames.decode_frame(blob, 0, "msb_stored", "contiguous")
    _rn, tn = anim_frames.decode_frame(blob, blob.h["numFrames"] - 1, "msb_stored", "contiguous")
    assert math.isclose(t0[0][0], 0.0, abs_tol=1e-3)
    assert math.isclose(tn[0][0], 160.0, abs_tol=1e-2)
    assert math.isclose(tn[0][1], 0.0, abs_tol=1e-2)

    # Verify anim_tracks.rebuild preserves byte-level validity
    rebuilt = anim_tracks.rebuild(raw)
    assert player_clip.verify_player_clip(rebuilt, player_clip.MP_MALE_PROFILE)["crc"] == 0x9AF9


def test_melee_slash_tp_body_and_multi_frameset():
    # 90 frames forces multi-frameset splitting via native_framesets()
    raw = player_clip.build_melee_slash_clip(
        player_clip.TP_BODY_PROFILE,
        arc_deg=120.0,
        lunge_distance=50.0,
        duration=1.5,
        fps=60,
    )
    info = player_clip.verify_player_clip(raw, player_clip.TP_BODY_PROFILE)
    assert info["crc"] == 0x1F9A
    assert info["num_frames"] == 91
    assert info["num_frame_sets"] >= 2


def test_short_dense_motion_obeys_interpolation_window():
    from mounts.sdk.doom2016.anim.framesets import WINDOW_BYTES

    count = 59
    translations = {joint: [(float(frame), float(joint), frame * .5) for frame in range(count)]
                    for joint in range(35)}
    raw = player_clip.build_player_clip(player_clip.MP_MALE_PROFILE, count, translations=translations)
    blob = anim_frames.AnimBlob(player_clip.parse_container(raw)["blob"], ">")
    assert all(block["totalSize"] + blob.h["nextSize"] <= WINDOW_BYTES for block in blob.fs)
    assert blob.fs[-1]["frameRange"] == 1
    poses = anim_tracks.sample(raw)
    for frame, (_, pose) in enumerate(poses):
        for joint, track in translations.items():
            assert tuple(pose[joint]) == track[frame]


def test_json_clip_and_alias_snippet(tmp_path: Path):
    spec = {
        "profile": "mp_male",
        "num_frames": 6,
        "fps": 30,
        "translations": {
            "origin": [[i * 10.0, 0.0, 0.0] for i in range(6)],
        },
        "rotations": {
            "spine": [list(player_clip.quat_from_euler_xyz(0.0, i * 8.0, 0.0)) for i in range(6)],
        },
    }
    raw = player_clip.build_clip_from_json(spec)
    info = player_clip.verify_player_clip(raw, player_clip.MP_MALE_PROFILE)
    assert info["num_frames"] == 6

    snippet = player_clip.build_md6_alias_snippet("darksoul", {"roll_fwd": "roll_fwd.bmd6anim"})
    assert 'name "roll_fwd"' in snippet
    assert 'anim "md6/mods/darksoul/roll_fwd.md6anim"' in snippet


@pytest.mark.mounted
def test_profile_matches_installed_doom2016_skeleton():
    from mounts.sdk.local_paths import resolve_local_path
    try:
        doom_root = Path(resolve_local_path("DOOM_INSTALL"))
    except RuntimeError:
        pytest.skip("DOOM_INSTALL not configured")
    if not (doom_root / "base" / "snap_gameresources.pindex").is_file():
        pytest.skip("DOOM 2016 not installed at configured DOOM_INSTALL")
    from mounts.sdk.doom2016.modfolder import stock2016

    idx = stock2016.StockIndex(doom_root)
    skl_bytes = idx.read("generated/skeleton/md6/characters/humans/mp_male/assets/mesh/mp_uac_striker.bmd6skl")
    prof = player_clip.profile_from_bmd6skl(
        skl_bytes,
        b"md6/characters/humans/male/base/assets/mesh/base.md6skl",
        md6_def_path="zion/characters/humans/mp_male/mp_uac_striker.md6",
        name="mp_male_mounted",
    )
    assert prof.joint_count == player_clip.MP_MALE_PROFILE.joint_count
    assert prof.crc == player_clip.MP_MALE_PROFILE.crc
    for jname, jidx in player_clip.MP_MALE_PROFILE.joint_indices.items():
        assert prof.resolve_joint(jname) == jidx
