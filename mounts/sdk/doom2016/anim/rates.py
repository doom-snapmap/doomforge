"""The rates DOOM 2016 plays clips at, where they are not the clip's own 30 frames a second.

``PLAYER_SYNC_CLIP_RATE``: in a sync kill the player's clip events fire at about this fraction of their 30 fps
times: a stock Baron kill (release at frame 41, 1,367 ms, fired at +1,248 ms: 0.913) and three ported kills (0.916,
0.915, 0.906), while the demon's own clip events fire near their 30 fps times; the clips' headers all say 30
(R-GK1 section 10.2; the inspector judges by the same number, tools/daemon/inspector/sections/sync.py). Cause
(read R-GK3, watched R-GK5): DOOM 2016's adaptive tick re-anchors running animations when the game rate changes and
rounds the start earlier for the player's and the sync's animators (g_fixupForAdaptiveTick_PrecisionMode 1, "precise
for AI only"); with the mode at 2 the player, the sync entity and the cut body's stand-in fired at 0.985 in the same
kill. There is one game clock (frameParms.isClient is 0 in SnapMap Play). A model that must keep step with the
player's clip on its own clock is resampled by this number: an animated attachment starts its clip at game time at
rate 1.0 (VK 0x14076a650, read) and, measured live (R-GK5), plays at about 30 fps beside the player clip's 32.5.
"""

from __future__ import annotations

PLAYER_SYNC_CLIP_RATE = 0.913

__all__ = ["PLAYER_SYNC_CLIP_RATE"]
