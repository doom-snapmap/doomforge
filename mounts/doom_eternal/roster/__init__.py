"""The roster-driven test harness: every demon Doomforge ports, and every pack, tested from its own data.

    python -m tools.roster list
    python -m tools.roster plan <demon|pack|all> [--json]
    python -m tools.roster offline <demon|pack|all>          emit and gate (no game)
    python -m tools.roster run <demon|pack|all> [--renderer vulkan|opengl|both] [--parts kills,wounds,...]
                                                  [--lane L] [--tag T] [--no-install] [--plan-only]

The roster is ``doomforge/demons/*/package.json`` (every package of kind ``enemy``) and the packs are
``doomforge/demons/*.mod.json``. A demon's cases come from what its own emit wrote, never from code that names it:

- **kills**: every sync kill of the emit's sync expectations (``<folder>.sync-expected.json``), its approach from the
  interaction's own validation (an in-air instigator only: from above; ``commonSlideMove`` sync_back / left / right:
  that side), a chainsaw kill by the weapon it requires, a berserk kill by its ``requiredBerserk``;
- **wounds**: every living wound of the gore expectations (``<folder>.gore-expected.json``) with the ``allowedDirections``
  its own gorewounds decl gives;
- **fight**: the brain's states (its converted combat graph) and its actions: the animWeb nodes its graph's states and
  its attack graph's entries pass through (``viaNode``), less the nodes they rest on (the combat idle);
- **deaths**: a plain death of the demon, and the burn and removal DOOM 2016's death path gives it;
- **snapmap**: its placed encounter, Toybox row and the stand-in the SnapMap contract chose (the emit report's
  ``snapmap``);
- **console**: a capture of the demon's life beside its stand-in's, for the gate's console section.

- **isolation**: one demon of a mod killed (staggered by damage, its own glory kill) while another demon of the same mod
  keeps fighting, and the control without the kill: two of the demon in its own mod, and in a pack every ordered pair
  of members (one mod's script state serves them all). It replaces work/LV8/brainkeep3.py. ``run`` drives the installed game through the daemon (one driver at a time, the daemon's lock), on each
renderer asked; ``plan`` and ``offline`` need no game. No case is written per demon: a new port with a package.json
and an emit is covered the day it lands.
"""
