"""The brain checker: a ported demon's emitted brain against DOOM Eternal's own evaluator and classes, offline
(docs/PLATFORM.md, "Correct on the first port"). ``oracle`` answers as Eternal does from Eternal's data; ``probe.lua``
and ``replay.lua`` ask the shipped brain the same; ``trace`` checks a brain's transitions over time (a live
recording or the replay); ``check`` runs them all. ``python -m doomforge.eternal.brain_check <demon>``."""
