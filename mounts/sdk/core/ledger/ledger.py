"""The ledger's bookkeeping: items, claims, acceptances and the verdict. Source-neutral.

An **item** is one thing of the source game a conversion reads: ``(kind, source, key)``, for example
``("decl.field", "aibehavior/behaviors/x/default", "edit.minThrowDot")`` or ``("md6.event", "<md6Def>", "<clip>@22
ae_selectAimFocusPoint")``. Kinds are the adapter's; the ledger only counts them.

A **claim** says what a named rule did with an item:

- ``carried``: written into the target as it is;
- ``transformed``: written after a rule changed it (a unit, a name, a form);
- ``read``: a rule read it and decides itself what it means (a tracked read, or a run-time library that names it);
- ``dropped``: left out on purpose, with its reason and a category: ``borrow`` (a host convention docs/PLATFORM.md
  names), ``deviation`` (a rule's written reason), or ``gate`` (removed because the target has no such key: no rule
  decided it, so a gate drop alone leaves the item unhandled).

The **verdict** of an item: the strongest claim wins (a rule that carries, transforms or reads it handles it, whatever a
gate dropped on the way); then a borrow or deviation drop; then a package acceptance (``accepted``); else
``unhandled``, with what was last done to it. :meth:`Ledger.gate` lists the unhandled items no acceptance covers.
"""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
import functools
import re
from collections import Counter
from typing import Iterable, Iterator

CARRIED, TRANSFORMED, READ, DROPPED = "carried", "transformed", "read", "dropped"
ACCEPTED, UNHANDLED = "accepted", "unhandled"
FATES = (CARRIED, TRANSFORMED, READ, DROPPED, ACCEPTED, UNHANDLED)
BORROW, DEVIATION, GATE = "borrow", "deviation", "gate"
TEXT = "text"           # a read claim on a decl a rule read as whole text: below every other claim
_HANDLING = (CARRIED, TRANSFORMED, READ)


class LedgerError(ValueError):
    pass


@dataclasses.dataclass(frozen=True)
class Claim:
    rule: str
    fate: str
    reason: str = ""
    category: str = ""          # for a drop: borrow, deviation or gate


@functools.lru_cache(maxsize=None)
def _glob(pattern: str) -> "re.Pattern":
    """A pattern whose only wildcard is ``*`` (any text): a key's ``[3]`` and ``[*]`` are literal brackets."""
    return re.compile(".*".join(re.escape(part) for part in pattern.split("*")), re.S)


@dataclasses.dataclass(frozen=True)
class Accept:
    """A package's acceptance of unhandled items: patterns on kind, source and key (``*`` the only wildcard), and the
    reason."""
    kind: str
    source: str
    key: str
    reason: str

    def covers(self, kind: str, source: str, key: str) -> bool:
        return _glob(self.kind).fullmatch(kind) is not None and _glob(self.source).fullmatch(source) is not None             and _glob(self.key).fullmatch(key) is not None

    @classmethod
    def parse(cls, row: dict) -> "Accept":
        reason = (row.get("reason") or "").strip()
        if not reason:
            raise LedgerError(f"a ledger acceptance needs a reason: {row}")
        return cls(row.get("kind", "*"), row.get("source", "*"), row.get("key", "*"), reason)


@dataclasses.dataclass
class Entry:
    kind: str
    source: str
    key: str
    value: str | None = None
    claims: list[Claim] = dataclasses.field(default_factory=list)

    def verdict(self, accepts: Iterable[Accept] = ()) -> tuple[str, list[Claim], str]:
        """(fate, the claims that decided it, the reason line)."""
        handling = [c for c in self.claims if c.fate in _HANDLING and c.category != TEXT]
        if handling:
            best = next((f for f in (TRANSFORMED, CARRIED, READ) if any(c.fate == f for c in handling)))
            return best, handling, ""
        decided = [c for c in self.claims if c.fate == DROPPED and c.category in (BORROW, DEVIATION)]
        if decided:
            return DROPPED, decided, decided[0].reason
        gate = [c for c in self.claims if c.fate == DROPPED]
        text = [c for c in self.claims if c.fate == READ and c.category == TEXT]
        if text and not gate:
            # a rule read the whole decl as text and parsed it itself: handled as far as the ledger can see
            return READ, text, "read as whole text by " + ", ".join(sorted({c.rule for c in text}))
        for a in accepts:
            if a.covers(self.kind, self.source, self.key):
                return ACCEPTED, gate, a.reason
        if gate:
            return UNHANDLED, gate, f"dropped by {gate[0].rule} ({gate[0].reason}) and no rule carries it elsewhere"
        return UNHANDLED, [], "no rule reads it"


class Ledger:
    def __init__(self, subject: str = ""):
        self.subject = subject
        self.entries: dict[tuple[str, str, str], Entry] = {}
        self.accepts: list[Accept] = []
        # claims on items not (yet) enumerated: kept so a claim made before the enumeration still counts
        self._pending: dict[tuple[str, str, str], list[Claim]] = {}
        self.observed: Counter = Counter()          # (kind, source, key, rule) -> reads
        # module prefixes the tracked reads skip over to find the rule (a source game's readers) and those whose
        # reads do not count because the adapter records their decisions itself (doomforge.core.ledger.track)
        self.infrastructure: tuple[str, ...] = ()
        self.recorded: tuple[str, ...] = ()

    # ------------------------------------------------------------ items
    def item(self, kind: str, source: str, key: str, value: str | None = None) -> Entry:
        k = (kind, source, key)
        e = self.entries.get(k)
        if e is None:
            e = self.entries[k] = Entry(kind, source, key, value)
            e.claims.extend(self._pending.pop(k, ()))
        return e

    def items(self, kind: str | None = None) -> Iterator[Entry]:
        return (e for e in self.entries.values() if kind is None or e.kind == kind)

    def has(self, kind: str, source: str, key: str) -> bool:
        return (kind, source, key) in self.entries

    # ------------------------------------------------------------ claims
    def claim(self, kind: str, source: str, key: str, rule: str, fate: str, reason: str = "",
              category: str = "") -> None:
        if fate not in (CARRIED, TRANSFORMED, READ, DROPPED):
            raise LedgerError(f"no such fate {fate!r}")
        if fate == DROPPED and category not in (BORROW, DEVIATION, GATE):
            raise LedgerError(f"a drop names its category (borrow, deviation or gate): {kind} {source} {key}")
        if fate == DROPPED and not reason:
            raise LedgerError(f"a drop names its reason: {kind} {source} {key}")
        c = Claim(rule, fate, reason, category)
        e = self.entries.get((kind, source, key))
        target = e.claims if e is not None else self._pending.setdefault((kind, source, key), [])
        if c not in target:
            target.append(c)

    def claim_under(self, kind: str, source: str, prefix: str, rule: str, fate: str, reason: str = "",
                    category: str = "") -> int:
        """Claim every enumerated item of ``source`` whose key is ``prefix`` or below it (``prefix.``...). Returns
        how many items it claimed."""
        n = 0
        for e in list(self.entries.values()):
            if e.kind == kind and e.source == source and (not prefix or e.key == prefix or e.key.startswith(prefix + ".")):
                self.claim(kind, source, e.key, rule, fate, reason, category)
                n += 1
        return n

    def observe(self, kind: str, source: str, key: str, rule: str) -> None:
        """A tracked read (doomforge.core.ledger.track): the rule read the item's value."""
        self.observed[(kind, source, key, rule)] += 1

    def apply_observed(self) -> None:
        """Every tracked read becomes a ``read`` claim of its rule (an observation of a key under a block counts
        for the block's items)."""
        for (kind, source, key, rule) in self.observed:
            if self.has(kind, source, key):
                self.claim(kind, source, key, rule, READ)
            else:
                self.claim_under(kind, source, key, rule, READ)

    def accept(self, rows: Iterable[dict]) -> None:
        self.accepts.extend(Accept.parse(r) for r in rows)

    # ------------------------------------------------------------ verdicts
    def rows(self) -> list[dict]:
        out = []
        # Large literal manifests have one entry per decision. Keep the original
        # ordered search whenever a wildcard could match a different tuple.
        exact = {}
        for a in self.accepts:
            if "*" in a.kind or "*" in a.source or "*" in a.key:
                exact = None
                break
            exact.setdefault((a.kind, a.source, a.key), []).append(a)
        for e in self.entries.values():
            candidates = self.accepts if exact is None else exact.get((e.kind, e.source, e.key), ())
            fate, claims, why = e.verdict(candidates)
            out.append({"kind": e.kind, "source": e.source, "key": e.key, "value": e.value, "fate": fate,
                        "rules": sorted({c.rule for c in claims}), "why": why,
                        "category": claims[0].category if fate == DROPPED and claims else ""})
        out.sort(key=lambda r: (r["kind"], r["source"], r["key"]))
        return out

    def unhandled(self) -> list[dict]:
        return [r for r in self.rows() if r["fate"] == UNHANDLED]

    def gate(self) -> tuple[bool, list[dict]]:
        bad = self.unhandled()
        return not bad, bad

    def summary(self) -> dict:
        rows = self.rows()
        by_kind: dict[str, Counter] = {}
        for r in rows:
            by_kind.setdefault(r["kind"], Counter())[r["fate"]] += 1
        return {"subject": self.subject, "items": len(rows),
                "fates": dict(Counter(r["fate"] for r in rows)),
                "by_kind": {k: dict(v) for k, v in sorted(by_kind.items())}}


_ACTIVE: contextvars.ContextVar[Ledger | None] = contextvars.ContextVar("doomforge_ledger", default=None)


def active() -> Ledger | None:
    """The ledger of the conversion running now, or None (then every tracked read is a no-op)."""
    return _ACTIVE.get()


def open_session(ledger: Ledger):
    """Make ``ledger`` the active one until :func:`close_session` (for a conversion whose stages run as separate
    calls); returns the token."""
    return _ACTIVE.set(ledger)


def close_session(token) -> None:
    _ACTIVE.reset(token)


@contextlib.contextmanager
def session(ledger: Ledger):
    token = _ACTIVE.set(ledger)
    try:
        yield ledger
    finally:
        _ACTIVE.reset(token)
