"""Sound-bank sources of one demon across every Eternal sfx container.

Eternal keeps all SFX Wwise banks in ``sfx.pck`` (HIRC only), the event
catalogue in ``soundmetadata.bin`` and the streamed media in ``sfx.snd`` plus
``sfx_patch_1..N.snd``.  The single-archive extractor read only ``sfx.snd``.
Here each media source id is resolved newest container first (patch N ..
patch 1, base), and the container that supplied it is recorded.

Events are recovered with the maintained graph reader
(:mod:`doomforge.eternal.read.audio.graph`).  An event the catalogue does not
carry, or whose graph fails, is reported with its reason instead of sinking
the run.
"""

from __future__ import annotations

import re
from pathlib import Path

from mounts.doom_eternal.eternal.read.audio import graph as G


def _snd_order(folder: Path) -> list[Path]:
    patches = []
    for path in folder.glob("sfx_patch_*.snd"):
        match = re.fullmatch(r"sfx_patch_(\d+)\.snd", path.name)
        if match:
            patches.append((int(match.group(1)), path))
    return [path for _n, path in sorted(patches, reverse=True)] + [folder / "sfx.snd"]


def extract_audio(install: Path, event_names, store, inert_action_types=(7683,)) -> dict:
    folder = install / "base" / "sound" / "soundbanks" / "pc"
    soundmetadata = (folder / "soundmetadata.bin").read_bytes()
    sfx_pck = (folder / "sfx.pck").read_bytes()
    snd_files = [(path.name, path.read_bytes()) for path in _snd_order(folder)]
    metadata = G.parse_soundmetadata_v23(soundmetadata)
    embedded = G.parse_embedded_hirc_v135(sfx_pck)
    source_container: dict[int, str] = {}

    def resolver(source_id: int, codec_framing: str):
        last = None
        for name, data in snd_files:
            try:
                media = G.resolve_snd_media(data, source_id, codec_framing=codec_framing)
            except G.EternalAudioError as exc:
                last = exc
                continue
            source_container[source_id] = name
            return media
        raise last  # type: ignore[misc]

    known = metadata.by_name()
    events_ok, events_failed, media = [], {}, {}
    for name in event_names:
        if name.casefold() not in {k.casefold() for k in known}:
            events_failed[name] = "absent from soundmetadata.bin"
            continue
        graph = None
        for inert in (tuple(inert_action_types), ()):
            try:
                graph = G._recover_audio_graph(
                    metadata,
                    embedded,
                    sfx_snd_identity={"byte_length": 0, "sha256": "multi-container"},
                    media_resolver=resolver,
                    complete_media_ids=None,
                    event_names=[name],
                    inert_action_types=inert,
                    inert_hirc_types=(),
                )
                break
            except G.EternalAudioError as exc:
                if getattr(exc, "code", "").endswith("_stale") or "policy contains types absent" in str(exc):
                    continue
                events_failed[name] = str(exc)
                break
        if graph is None:
            events_failed.setdefault(name, "graph not recovered")
            continue
        events_ok.append(name)
        for row in graph["media"]:
            media[row["source_id"]] = row

    snd_by_name = dict(snd_files)
    media_rows = []
    total = 0
    for source_id in sorted(media):
        row = media[source_id]
        container = source_container.get(source_id, "sfx.snd")
        data = snd_by_name[container]
        payload = data[row["payload_offset"]:row["payload_offset"] + row["payload_length"]]
        stored = store.put(payload)
        total += len(payload)
        media_rows.append(
            {
                "source_id": source_id,
                "container": container,
                "codec_framing": row["codec_framing"],
                "pcm_size": row["pcm_size"],
                **stored,
            }
        )
    return {
        "containers": [name for name, _ in snd_files],
        "soundmetadata": store.put(soundmetadata),
        "sfx_pck": store.put(sfx_pck),
        "events_requested": len(list(event_names)),
        "events_recovered": sorted(events_ok),
        "events_failed": events_failed,
        "media": media_rows,
        "summary": {
            "events_recovered": len(events_ok),
            "events_failed": len(events_failed),
            "media": len(media_rows),
            "media_bytes": total,
            "media_from_patches": sum(1 for r in media_rows if r["container"] != "sfx.snd"),
        },
    }
