"""Compatibility checkout helpers for standalone Doomforge mounts."""
from __future__ import annotations

from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]


def repo_root() -> Path:
    return _REPO


def main_checkout() -> Path:
    return _REPO


def local_paths_file() -> Path:
    for cand in (
        _REPO / ".local" / "local-paths.md",
        _REPO / ".re-discipline" / "local-paths.md",
        _REPO.parent / "snaphak-re" / ".re-discipline" / "local-paths.md",
    ):
        if cand.is_file():
            return cand
    return _REPO / ".local" / "local-paths.md"


def local_input(rel: str | Path) -> Path:
    for base in (_REPO, _REPO.parent / "snaphak-re"):
        cand = base / rel
        if cand.exists():
            return cand
    return _REPO / rel
