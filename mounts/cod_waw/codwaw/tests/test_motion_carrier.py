from pathlib import Path

import numpy as np
import pytest

from mounts.cod_waw.codwaw.weapon_models import STOCK_HANDS, _stock_hands
from mounts.cod_waw.codwaw.weapon_models import _motion_tree, _trees
from mounts.sdk.doom2016.anim.anim_tracks import sample
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.model.skeleton_edit import bind_pose
from mounts.sdk.local_paths import resolve_local_path


@pytest.mark.mounted
def test_stock_hand_motion_and_camera_space_rest_alignment():
    install = resolve_local_path("DOOM_INSTALL")
    if not install or not (Path(install) / "base").is_dir():
        pytest.skip("DOOM 2016 stock hands are required")
    stock, carrier, host = _stock_hands(install)
    camera = carrier.profile.resolve_joint("camera")
    camera_q, camera_t = bind_pose(stock.read(STOCK_HANDS))[camera]
    r, t = sample(carrier.stationary(2, 30))[0]
    axis = quat_matrix(r[carrier.joint])
    np.testing.assert_allclose(axis @ carrier.mount_t + t[carrier.joint], camera_t, atol=.003)
    # md6Def prop tag rot uses idQuat::ToMat3() == quat_matrix(q).T.
    np.testing.assert_allclose(axis @ quat_matrix(carrier.mount_q).T, quat_matrix(camera_q), atol=.0002)
    assert carrier.hidden_tracks == {} and set(t) == {carrier.joint, 0}
    for name in ("jump", "fall", "fall_loop", "land_sm", "land_med", "land_lg"):
        node = next(n for n in host.nodes if n.name == name)
        tree = next(t for t in node.trees if t.model_index == 0)
        source = stock.read(tree.anims[0].clip)
        source_frames = sample(source)
        output = sample(carrier.moving(source))
        assert len(output) == len(source_frames)
        positions = []
        for (qr, tr), (qs, ts) in zip(output, source_frames):
            np.testing.assert_allclose(tr[carrier.joint], ts[carrier.joint], atol=.001)
            np.testing.assert_allclose(quat_matrix(qr[carrier.joint]), quat_matrix(qs[carrier.joint]), atol=.0002)
            positions.append(tr[carrier.joint])
        assert np.ptp(positions, axis=0).max() > .02


@pytest.mark.mounted
def test_source_and_stock_idle_each_have_one_motion_owner():
    install = resolve_local_path("DOOM_INSTALL")
    if not install or not (Path(install) / "base").is_dir():
        pytest.skip("stock first-person hands required")
    stock, carrier, host = _stock_hands(install)
    actions = {s: _trees((s + "_hands", s, s + "_ads"), 1, True, allow_zoom=True)
               for s in ("idle", "idle_empty")}
    tree = next(t for n in host.nodes if n.name == "jump" for t in n.trees if t.model_index == 0)
    mixed = _motion_tree(tree, actions, lambda role, ads, p: p)
    assert [a.clip for a in mixed.anims] == [tree.anims[i].clip for i in (0, 2, 1, 2)]
    for alias in mixed.anims:
        frames = sample(carrier.moving(stock.read(alias.clip), align_start=True))
        r, t = frames[0]
        np.testing.assert_allclose(t[carrier.joint], carrier.idle_t, atol=.003)
        np.testing.assert_allclose(quat_matrix(r[carrier.joint]), quat_matrix(carrier.idle_q), atol=.0002)
        assert np.ptp([p[carrier.joint] for _, p in frames], axis=0).max() > .005
