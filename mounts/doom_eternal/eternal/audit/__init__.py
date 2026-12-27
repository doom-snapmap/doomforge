"""mounts.doom_eternal.eternal.audit: item-by-item comparison of an Eternal demon with its emitted DOOM 2016 mod.

    python -m doomforge.eternal.audit <demon> --mod <emitted mod folder> --out <dir>

writes ``ledger.json`` and ``ledger.md`` (sections: events, fx, particles, tags and aim, weapons, gore).

    python -m doomforge.eternal.audit timeline <demon> --mod <mod> --events <recording.json> --out <dir>

compares one entity's inspector recording with the decls (timeline.json, timeline.md).
"""
