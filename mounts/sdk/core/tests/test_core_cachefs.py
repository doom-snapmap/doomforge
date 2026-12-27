"""Cache entries several processes build and read at once (doomforge.core.cachefs, R-RF1: three pack emits on one
machine rebuilt one demon's shared animation-layer folder together). Real processes, no game input."""

from __future__ import annotations

import json
import multiprocessing as mp
from pathlib import Path

import pytest

from mounts.sdk.core import cachefs


def _payload(n: int) -> str:
    # large enough that a write in place is seen half done by a reader
    return json.dumps({"writer": n, "rows": [f"row {n} {i}" for i in range(20000)]})


def test_missing_report_preserves_the_last_complete_build(tmp_path, monkeypatch):
    from mounts.sdk.core import paths

    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    folder = tmp_path / "mod"
    def build(revision, include_report):
        with cachefs.build_directory(folder, "manifest", sidecars=(".json",)) as stage:
            stage.mkdir()
            (stage / "manifest").write_text(revision)
            if include_report:
                stage.with_suffix(".json").write_text(revision)

    build("original", True)
    with pytest.raises(ValueError, match="Incompatible build output"):
        build("incomplete", False)
    assert (folder / "manifest").read_text() == "original"
    assert folder.with_suffix(".json").read_text() == "original"


def _writer(path: str, n: int, rounds: int) -> None:
    for _ in range(rounds):
        cachefs.atomic_write_text(path, _payload(n))


def _reader(path: str, rounds: int, q) -> None:
    bad = 0
    seen = set()
    for _ in range(rounds):
        doc = cachefs.read_json(path)
        if doc is None:
            bad += Path(path).exists()          # a present entry must always read whole
            continue
        if doc["rows"] != [f"row {doc['writer']} {i}" for i in range(20000)]:
            bad += 1
        seen.add(doc["writer"])
    q.put((bad, sorted(seen)))


def test_two_writers_of_one_entry_never_show_a_reader_half_an_entry(tmp_path):
    path = str(tmp_path / "entry.json")
    cachefs.atomic_write_text(path, _payload(0))
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_writer, args=(path, n, 30)) for n in (1, 2)]
    procs += [ctx.Process(target=_reader, args=(path, 200, q)) for _ in range(2)]
    for p in procs:
        p.start()
    results = [q.get(timeout=120) for _ in range(2)]
    for p in procs:
        p.join(timeout=120)
        assert p.exitcode == 0
    assert all(bad == 0 for bad, _seen in results), results
    assert json.loads(Path(path).read_text(encoding="utf-8"))["writer"] in (1, 2)
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]        # no temporary left behind


def _build_once(path: str, counter: str) -> None:
    """A rebuild that must not run twice: under the entry's lock, built only when the entry is still missing."""
    with cachefs.entry_lock(path):
        if cachefs.read_json(path) is not None:
            return
        with open(counter, "a", encoding="utf-8") as fh:
            fh.write("built\n")
        cachefs.atomic_write_text(path, _payload(7))


def test_a_locked_rebuild_runs_once_however_many_runs_ask(tmp_path):
    path, counter = str(tmp_path / "table.json"), str(tmp_path / "count.txt")
    ctx = mp.get_context("spawn")
    procs = [ctx.Process(target=_build_once, args=(path, counter)) for _ in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=120)
        assert p.exitcode == 0
    assert Path(counter).read_text(encoding="utf-8").splitlines() == ["built"]
    assert cachefs.read_json(path)["writer"] == 7


def _layer(root: str, n: int, rounds: int) -> None:
    """An animation layer built in a private folder and moved onto the shared one, as the emit does."""
    for r in range(rounds):
        built = Path(root).parent / f"private-{n}-{r}"
        built.mkdir(parents=True)
        files = [f"decls/md6def/x_{i}.decl" for i in range(40)]
        for f in files:
            cachefs.atomic_write_text(built / f, f"writer {n} round {r} file {f}\n" * 50)
        cachefs.atomic_write_text(built / "animlayer.manifest.json",
                                  json.dumps({"writer": n, "round": r, "decls": [{"file": f} for f in files]}))
        cachefs.publish_dir(built, root)


def _layer_reader(root: str, rounds: int, q) -> None:
    import time

    bad, read = 0, 0
    deadline = time.monotonic() + 120
    while read < rounds and time.monotonic() < deadline:
        with cachefs.entry_lock(root):
            m = cachefs.read_json(Path(root) / "animlayer.manifest.json")
            if m is None:
                continue
            for e in m["decls"]:
                text = (Path(root) / e["file"]).read_text(encoding="utf-8")
                if text != f"writer {m['writer']} round {m['round']} file {e['file']}\n" * 50:
                    bad += 1
            read += 1
    q.put((bad, read))


def test_two_builds_of_one_layer_publish_whole_folders_a_reader_finds_consistent(tmp_path):
    root = str(tmp_path / "shared" / "animlayer")
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_layer, args=(root, n, 6)) for n in (1, 2)]
    procs.append(ctx.Process(target=_layer_reader, args=(root, 8, q)))
    for p in procs:
        p.start()
    bad, read = q.get(timeout=300)
    for p in procs:
        p.join(timeout=300)
        assert p.exitcode == 0
    assert bad == 0 and read > 0
    final = cachefs.read_json(Path(root) / "animlayer.manifest.json")
    assert final["writer"] in (1, 2) and len(list((Path(root) / "decls" / "md6def").iterdir())) == 40
    assert not [p for p in (tmp_path / "shared").iterdir() if p.name.startswith((".animlayer.old", "private-"))]


def test_a_half_written_entry_reads_as_none_and_is_rebuilt(tmp_path):
    path = tmp_path / "keys.json"
    path.write_text('{"schema": "x", "types": {', encoding="utf-8")          # what a crash mid-write leaves
    assert cachefs.read_json(path) is None
    assert cachefs.read_json(tmp_path / "missing.json") is None
