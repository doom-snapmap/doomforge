"""Emit a converted demon as a Snapmap+ mod folder in the one shape.

    python -m doomforge.eternal.emit <demon> --out <folder> [--contrib DIR ...]

See :mod:`doomforge.eternal.emit.emitter`.
"""

from mounts.doom_eternal.eternal.emit.emitter import EmitError, Emitter, emit, load_recipe

__all__ = ["EmitError", "Emitter", "emit", "load_recipe"]
