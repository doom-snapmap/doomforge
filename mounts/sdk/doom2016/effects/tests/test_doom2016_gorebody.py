"""mounts.sdk.doom2016.effects.gorebody: how DOOM 2016's own gore bodies end once they ragdoll, read from the installed
game (R-AR4 task 7; the timing watched by R-LV8 on a stock Baron body)."""
from __future__ import annotations

from pathlib import Path

import pytest

from mounts.sdk.doom2016.effects import gorebody

pytestmark = pytest.mark.mounted


def _doom():
    from mounts.sdk.local_paths import resolve_local_path

    try:
        root = Path(resolve_local_path("DOOM_INSTALL"))
    except RuntimeError:
        return None
    return root if (root / "base" / "snap_gameresources.pindex").is_file() else None


def test_the_stock_gore_bodies_end_four_seconds_after_their_ragdoll_and_go_a_second_later():
    root = _doom()
    if root is None:
        pytest.skip("needs the installed DOOM 2016 (DOOM_INSTALL)")
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex

    end = gorebody.stock(StockIndex(root))
    assert (end.fade_after_ms, end.remove_after_ms, end.condition) == (4000, 1000, "FX_START_DEATH_2")
    assert end.shared_by > end.bodies / 2


def test_a_body_is_gone_two_fades_and_a_removal_after_it_enters_the_game():
    """VK 0x1408E9CA0: the fade starts fadeAfterMS after the spawn, runs fadeAfterMS, and the removal is posted
    fadeAfterMS + removeAfterMS after the fade's start (watched: the port's bodies leave after 9.1 to 9.2 s)."""
    assert gorebody.BodyEnd(4000, 1000, "FX_START_DEATH_2", 194, 220).gone_ms == 9000


def test_no_stock_body_is_an_error():
    class Empty:
        rows = []

        def has_path(self, _p):
            return False

    with pytest.raises(ValueError):
        gorebody.stock(Empty())
