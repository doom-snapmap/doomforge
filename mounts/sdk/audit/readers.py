"""Read small declaration files in bounded batches, preserving diagnostic order."""

from concurrent.futures import ThreadPoolExecutor


def _read(path):
    return path, path.read_text(encoding="utf-8", errors="replace")


def declarations(files):
    if len(files) < 64:
        yield from map(_read, files)
        return
    with ThreadPoolExecutor(max_workers=8) as pool:
        for start in range(0, len(files), 128):
            yield from pool.map(_read, files[start:start + 128])
