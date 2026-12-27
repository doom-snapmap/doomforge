"""The research commit a piece of machine state was made from, and whether the files that decide it changed since.

An emit records the commit it ran at (``made_at``) beside its ledger; a check that re-reads that state later
(``changed_since``) can then say "re-emit <folder>: emitted at <commit>, ledger rules changed since" instead of only
failing on the stale result. Both answer None when git or the repository is not there.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from mounts.sdk.core import paths as P


def _git(*args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(P.REPO), *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.rstrip("\r\n") if r.returncode == 0 else None


def made_at() -> dict | None:
    """{"commit": the HEAD commit, "dirty": [tracked paths below doomforge/ changed in the working tree]}."""
    head = _git("rev-parse", "--short=10", "HEAD")
    if head is None:
        return None
    dirty = _git("status", "--porcelain", "--untracked-files=no", "--", "doomforge")
    return {"commit": head, "dirty": [line[3:] for line in (dirty or "").splitlines() if line.strip()]}


def changed_since(commit: str, paths: list[str]) -> list[str] | None:
    """The files under ``paths`` (repository-relative) that differ between ``commit`` and the working tree; None when
    git cannot tell (the commit is unknown here)."""
    out = _git("diff", "--name-only", commit, "--", *paths)
    return None if out is None else [line for line in out.splitlines() if line.strip()]


__all__ = ["made_at", "changed_since"]
