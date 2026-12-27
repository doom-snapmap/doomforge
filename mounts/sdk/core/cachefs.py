"""Cache files several emits can share at once (R-RF1).

Every cache under ``.local/doomforge/cache`` (a demon's ``cache/<demon>/``, the game-wide ``cache/_shared/``) can be
read and written by more than one process: several owners emit the same demon or pack at the same time. A cache file
is therefore never written in place:

* :func:`atomic_write_bytes` / :func:`atomic_write_text` write a temporary file of a name no other writer uses (the
  process id and a random part) beside the entry and move it onto the entry's name in one step (``os.replace``), so a
  reader sees the old entry or the whole new one, never half of one. When the move is refused because another process
  holds the entry open (Windows), the entry another writer just made is kept: an entry's name says what it was built
  from (its inputs' hash, a schema version), so the two are the same.
* :func:`read_json` reads an entry, answering None for one that is missing or cannot be read, so a caller rebuilds it.
* :func:`entry_lock` holds an exclusive lock on ``<entry>.lock`` (msvcrt on Windows, fcntl elsewhere) for a
  read-modify-write of a shared index or a rebuild that must not run twice.
* :func:`publish_dir` moves a folder built privately onto a shared folder's name under that lock.

Source-neutral; used by both sides' readers and stages.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Iterator


def _temp_name(path: Path) -> Path:
    return path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")


def _replace(tmp: Path, path: Path, attempts: int = 20) -> None:
    for i in range(attempts):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if path.exists() and i >= 2:
                # held open by another process (a reader, or a memory map): that writer's entry is this one's
                with contextlib.suppress(OSError):
                    tmp.unlink()
                return
            time.sleep(0.05 * (i + 1))
    with contextlib.suppress(OSError):
        tmp.unlink()
    raise PermissionError(f"could not move {tmp.name} onto {path}")


def atomic_write_bytes(path: Path | str, data: bytes) -> Path:
    """``data`` as the whole of ``path``, in one step (see the module text)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_name(path)
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    _replace(tmp, path)
    return path


def atomic_write_text(path: Path | str, text: str, encoding: str = "utf-8", newline: str | None = None) -> Path:
    """``text`` as the whole of ``path``, in one step. ``newline`` as ``open``'s (None: the platform's)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_name(path)
    with open(tmp, "w", encoding=encoding, newline=newline) as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    _replace(tmp, path)
    return path


def atomic_save(path: Path | str, save) -> Path:
    """An entry written by a library's own saver (``save(temp_path)``: PIL's ``Image.save``, ``numpy.save``), in one
    step."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_name(path)
    save(tmp)
    _replace(tmp, path)
    return path


def atomic_copy(src: Path | str, path: Path | str) -> Path:
    """A copy of ``src`` as ``path``, in one step."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_name(path)
    shutil.copyfile(src, tmp)
    _replace(tmp, path)
    return path


def read_bytes(path: Path | str, attempts: int = 20) -> bytes:
    """The entry's bytes. On Windows an entry another process is moving into place refuses to open for a moment
    (PermissionError): the read is tried again then, so a reader sees the old entry or the new one."""
    for i in range(attempts):
        try:
            return Path(path).read_bytes()
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.02 * (i + 1))
    raise AssertionError("unreachable")


def read_json(path: Path | str) -> Any | None:
    """The entry's JSON, or None when it is missing or cannot be read (then the caller rebuilds it)."""
    try:
        return json.loads(read_bytes(path).decode("utf-8"))
    except (OSError, ValueError):
        return None


@contextlib.contextmanager
def entry_lock(path: Path | str, timeout: float = 3600.0) -> Iterator[None]:
    """An exclusive lock on ``<path>.lock`` across processes, held while the block runs; waits up to ``timeout``
    seconds. The lock file stays (an empty file), the lock itself goes with the process, so a crashed holder leaves
    none."""
    lock = Path(str(path) + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock, "a+b")
    start = time.monotonic()
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() - start > timeout:
                    raise TimeoutError(f"the cache entry {path} stayed locked for {timeout:.0f} s")
                time.sleep(0.2)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


def path_key(path: Path) -> str:
    from .paths import resolved_path

    return hashlib.sha256(os.path.normcase(str(resolved_path(path))).encode()).hexdigest()[:20]


def build_lock(path: Path):
    """Serialize work on the same generated output, including readers of its reports."""
    from .paths import scratch

    # A bounded set of locks also serves comparisons with disposable output names.
    return entry_lock(scratch() / "locks" / path_key(path)[:2])


def _move_dir(source: Path, target: Path) -> None:
    for attempt in range(20):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1 * (attempt + 1))


def replace_dir(built: Path, final: Path, *, rollback_parent: Path | None = None) -> Path:
    """Install a completed same-volume directory while the caller holds its destination lock."""
    from .paths import io_path

    old = (rollback_parent or final.parent) / f".{final.name}.old.{os.getpid()}.{uuid.uuid4().hex[:8]}"
    if final.exists():
        _move_dir(final, old)
    try:
        _move_dir(built, final)
    except OSError:
        if old.exists() and not final.exists():
            _move_dir(old, final)
        raise
    shutil.rmtree(io_path(old), ignore_errors=True)
    return final


def publish_dir(built: Path | str, final: Path | str) -> Path:
    """Move a privately built cache folder onto its final name under the entry lock."""
    final = Path(final)
    final.parent.mkdir(parents=True, exist_ok=True)
    with entry_lock(final):
        return replace_dir(Path(built), final)


def replace_outputs(new: dict[Path, Path], obsolete: set[Path], previous: Path) -> None:
    """Replace one build's files and folders under its writer lock, rolling back an incomplete install."""
    destinations = set(new) | obsolete
    for dest in destinations:
        if any(parent in destinations for parent in dest.parents):
            raise ValueError(f"Overlapping output destinations: {dest}")
    for dest, source in new.items():
        if not source.exists() or dest.exists() and dest.is_dir() != source.is_dir():
            raise ValueError(f"Incompatible build output: {dest}")
    previous.mkdir()
    saved = {}
    installed = []
    try:
        for dest in sorted(destinations):
            if dest.exists():
                backup = previous / str(len(saved))
                _move_dir(dest, backup)
                saved[dest] = backup
        for dest, source in new.items():
            dest.parent.mkdir(parents=True, exist_ok=True)
            _move_dir(source, dest)
            installed.append(dest)
    except BaseException:
        for dest in reversed(installed):
            _move_dir(dest, new[dest])
        for dest, backup in saved.items():
            _move_dir(backup, dest)
        raise


@contextlib.contextmanager
def build_directory(folder: Path, manifest: str, *, sidecars: tuple[str, ...] = (), obsolete_sidecars=()) -> Iterator[Path]:
    """Publish a built directory and any named report suffixes in one transaction."""
    from . import paths

    folder = paths.output_path(folder)
    with build_lock(folder), paths.work_directory() as tmp:
        if folder.exists() and (not folder.is_dir() or any(folder.iterdir()) and not (folder / manifest).is_file()):
            raise ValueError(f"The destination already contains other files: {folder}")
        work = paths.io_path(tmp / "new")
        yield work
        if not (work / manifest).is_file():
            raise ValueError(f"Build did not produce {manifest}")
        outputs = {folder: work}
        for suffix in sidecars:
            outputs[folder.with_name(folder.name + suffix)] = work.with_name(work.name + suffix)
        obsolete = {old for suffix in obsolete_sidecars
                    if (old := folder.with_name(folder.name + suffix)).is_file()}
        replace_outputs(outputs, obsolete, tmp / "previous")


__all__ = ["atomic_write_bytes", "atomic_write_text", "atomic_save", "atomic_copy", "read_json", "entry_lock",
           "publish_dir", "replace_dir", "replace_outputs", "build_lock", "build_directory"]
