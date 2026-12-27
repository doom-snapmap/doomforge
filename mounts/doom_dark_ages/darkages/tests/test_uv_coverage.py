from itertools import product
from types import SimpleNamespace

import numpy as np
import pytest

from mounts.doom_dark_ages.darkages.gore import Tile
from mounts.doom_dark_ages.darkages.materials import MARGIN, P, _coverage


def scalar_bitmap(draw, tile, cap, bitmap):
    def ranges(lo, hi):
        lo, hi = lo % 1., hi - np.floor(lo)
        if cap or hi <= 1:
            return [(lo, hi)]
        return [(0., 1.)] if hi-lo >= 1 else [(lo, 1.), (0., hi-1.)]

    for uv in draw.uvs[draw.indices.reshape(-1, 3)]:
        lo, hi = uv.min(axis=0), uv.max(axis=0)
        for x, y in product(ranges(lo[0], hi[0]), ranges(lo[1], hi[1])):
            x0, x1 = np.floor((np.array(x) * tile.width + tile.left + MARGIN) / P).astype(int)
            y0, y1 = np.floor((np.array(y) * tile.height + tile.top + MARGIN) / P).astype(int)
            bitmap[max(0, y0-1):y1+2, max(0, x0-1):x1+2] = True


@pytest.mark.parametrize("dtype", [np.float32, np.float64])
@pytest.mark.parametrize("cap", [False, True])
def test_coverage_matches_scalar_at_seams_and_page_boundaries(dtype, cap):
    rng = np.random.default_rng(7230)
    tile = Tile(480, 240, 2048, 1024, (2, 2))
    edges = np.array([-.01, 0., .9999, 1., 1.01, 2., (P-MARGIN)/tile.width], dtype=dtype)
    edges = np.r_[np.nextafter(edges, -np.inf), edges, np.nextafter(edges, np.inf)]
    for _ in range(30):
        uvs = rng.choice(edges, (30, 2))
        draw = SimpleNamespace(uvs=uvs, indices=np.arange(len(uvs)), name="boundary")
        expected = rng.random((64, 64)) < .01
        actual = expected.copy()
        scalar_bitmap(draw, tile, cap, expected)
        _coverage(draw, tile, cap, actual)
        np.testing.assert_array_equal(actual, expected)
