"""DOOM 2016's teleport-in, and how a demon's entityDef sizes it.

The spawn (read, VK 13954591): a demon SnapMap spawns with teleport on (the encounter's "Use Teleport Visual Effect")
is hidden and shown by the teleport show (0x1403DE270), which calls 0x1403D9610: that spawns the entityDef named by
the demon's ``aiEditable.spawnSettings.spawnFXEntityDef`` at the demon's origin and axis and posts FX_SPAWN_START,
FX_TELEPORT_ENTER and FX_TELEPORT_EXIT to it, then removes it after 10 s. Nothing in the spawn passes a size: the size
is the spawned entity's own. That entity is an idEntityFx (``func/fx``): when it starts its effect (0x140834AB0,
0x140834DD0) it hands its ``fxSizeScalar`` key (idEntityFx field after ``fxEffect``) to idFXManager::SetSizeScalar
(0x1416ECBA0: refused unless above 0), and every item's size (its ``size``, or its size table) is multiplied by it
(0x1416EA8B0; the flare and model branches of the fx update 0x1416ECC80). Whether a light's radius follows it was not
read.

2016's own sizes (read, ``reference/snaphak_info/alldecls``): three teleport effects, each chosen by hand per demon
through its spawn entity: ``fx/creatures/rez/teleport_spawn`` (imp, zombies, soldiers, lost soul), ``..._hellknight``
(hell knight, pinky, revenant, archvile) and ``..._mancubus`` (mancubus, baron, cacodemon), with item sizes 1, 2 and 3
on the particles, 16, 16 and 24 on the flares, 128, 160 and 256 on the ground decal, lights 256, 256 and 512. No stock
spawn entity writes ``fxSizeScalar``; a stock map writes it on placed effects (1.5, ``argent_tower``) and one stock
entityDef on its own (``mp/demonpowers/groundpoundspike1``, 2).

The rule for a demon 2016 does not have: its spawn entity inherits 2016's largest teleport, the one named for the
Mancubus, the tallest demon it serves (clip height 144), and scales it by the demon's clip height over that. The
clip boxes do not order 2016's own three choices (the hell knight's box is the imp's, the baron's is lower than the
revenant's), so the largest effect scaled by height stands in for the hand-made ladder: at an imp's 96 units it gives
particles 2, flares 16 and a 171-unit decal, the hell knight effect's sizes. Its light radius and decal material stay
the large effect's.
"""

from __future__ import annotations

# 2016's spawn entity for its largest demons (entitydef/zion/ai/spawnfx/default_mancubus -> teleport_spawn_mancubus).
TELEPORT_ENTITYDEF = "zion/ai/spawnfx/default_mancubus"
# entitydef/ai/demon/mancubus_base: clipModelInfo.size.z, the tallest of the demons 2016 gives that teleport.
TELEPORT_REFERENCE_HEIGHT = 144.0


def teleport_size(clip_height: float) -> float:
    """``fxSizeScalar`` for a demon whose clip box is ``clip_height`` units tall (2016 refuses 0 and below)."""
    if clip_height <= 0:
        raise ValueError(f"a demon's clip height must be above 0, got {clip_height}")
    return clip_height / TELEPORT_REFERENCE_HEIGHT
