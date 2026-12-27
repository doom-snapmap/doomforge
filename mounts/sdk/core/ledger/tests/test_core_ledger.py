"""The coverage ledger's bookkeeping and tracked reads (doomforge.core.ledger). Each gate case seeds the fault it
must catch: a value no rule reads, a value only a key gate removed, a drop without a reason."""

from __future__ import annotations

import pytest

from mounts.sdk.core.decl.decltext import Node, parse, write
from mounts.sdk.core.ledger import (ACCEPTED, BORROW, CARRIED, DEVIATION, DROPPED, GATE, READ, TRANSFORMED, UNHANDLED,
                                   Ledger, LedgerError, TrackedNode, session, track)
from mounts.sdk.core.ledger import report

TEXT = """{
    edit = {
        minThrowDot = 0.5;
        speed = 6;
        sub = { a = 1; b = 2; }
        list = { num = 2; item[0] = "x"; item[1] = "y"; }
    }
}"""


def _items(ledger: Ledger, src: str = "behavior/x") -> None:
    from mounts.sdk.core.decl.decltext import walk

    root = parse(TEXT)

    def visit(node, prefix=""):
        for c in node.children:
            p = f"{prefix}.{c.key}" if prefix else c.key
            if c.is_block:
                visit(c, p)
            else:
                ledger.item("decl.field", src, p, c.value)

    visit(root)


def rule_reads_speed(tree):
    return tree.scalar("edit", "speed")


def rule_looks_but_does_not_read(tree):
    return tree.find("edit", "minThrowDot") is not None


def rule_copies_sub(tree):
    return tree.find("edit", "sub").copy()


def test_a_value_no_rule_reads_is_unhandled_and_one_a_rule_reads_is_attributed_to_it():
    led = Ledger("t")
    _items(led)
    with session(led):
        tree = track(parse(TEXT), "behavior/x")
        assert isinstance(tree, TrackedNode) and isinstance(tree, Node)
        assert rule_reads_speed(tree) == "6"
        assert rule_looks_but_does_not_read(tree)
        rule_copies_sub(tree)
    led.apply_observed()
    rows = {r["key"]: r for r in led.rows()}
    assert rows["edit.speed"]["fate"] == READ
    assert rows["edit.speed"]["rules"] == [f"{__name__}.rule_reads_speed"]
    assert rows["edit.minThrowDot"]["fate"] == UNHANDLED          # looked up, never read: the seeded fault
    assert rows["edit.minThrowDot"]["why"] == "no rule reads it"
    assert rows["edit.sub.a"]["fate"] == READ and rows["edit.sub.b"]["rules"] == [f"{__name__}.rule_copies_sub"]
    ok, bad = led.gate()
    assert not ok and {r["key"] for r in bad} == {"edit.minThrowDot", "edit.list.num", "edit.list.item[0]",
                                                 "edit.list.item[1]"}


def test_tracking_is_off_without_a_session_and_a_tracked_tree_writes_and_copies_as_the_plain_one():
    root = parse(TEXT)
    assert track(root, "behavior/x") is root
    led = Ledger("t")
    with session(led):
        t = track(parse(TEXT), "behavior/x")
        assert write(t) == write(root)
        assert write(t.copy()) == write(root) and type(t.copy()) is Node
        t.find("edit", "speed").value = "7"
        assert t.scalar("edit", "speed") == "7"


def test_a_recorded_module_does_not_count_as_a_reader():
    led = Ledger("t")
    _items(led)
    led.recorded = (__name__,)
    with session(led):
        rule_reads_speed(track(parse(TEXT), "behavior/x"))
    led.apply_observed()
    assert {r["key"]: r["fate"] for r in led.rows()}["edit.speed"] == UNHANDLED


def test_a_read_inside_untracked_credits_nothing():
    from mounts.sdk.core.ledger import untracked
    led = Ledger("t")
    _items(led)
    with session(led):
        tree = track(parse(TEXT), "behavior/x")
        with untracked():
            rule_reads_speed(tree)          # a name scan: looks at the value, carries nothing
            write(tree)
    led.apply_observed()
    assert {r["key"]: r["fate"] for r in led.rows()}["edit.speed"] == UNHANDLED


def test_a_gate_drop_alone_is_unhandled_a_reasoned_drop_is_not_and_a_carry_beats_a_drop():
    led = Ledger("t")
    _items(led)
    led.claim("decl.field", "behavior/x", "edit.minThrowDot", "keygate", DROPPED, "no 2016 decl writes this key", GATE)
    led.claim("decl.field", "behavior/x", "edit.speed", "keygate", DROPPED, "no 2016 decl writes this key", GATE)
    led.claim("decl.field", "behavior/x", "edit.speed", "brain.pack", CARRIED)
    led.claim("decl.field", "behavior/x", "edit.sub.a", "units", TRANSFORMED)
    led.claim("decl.field", "behavior/x", "edit.sub.b", "fx", DROPPED, "borrowed from DOOM 2016", BORROW)
    led.claim("decl.field", "behavior/x", "edit.list.num", "lists", DROPPED, "2016 counts its own lists", DEVIATION)
    rows = {r["key"]: r for r in led.rows()}
    assert rows["edit.minThrowDot"]["fate"] == UNHANDLED and "dropped by keygate" in rows["edit.minThrowDot"]["why"]
    assert rows["edit.speed"]["fate"] == CARRIED
    assert rows["edit.sub.a"]["fate"] == TRANSFORMED
    assert rows["edit.sub.b"]["fate"] == DROPPED and rows["edit.sub.b"]["category"] == BORROW
    assert rows["edit.list.num"]["fate"] == DROPPED


def test_a_drop_without_a_reason_or_category_is_refused():
    led = Ledger("t")
    with pytest.raises(LedgerError):
        led.claim("decl.field", "a", "b", "r", DROPPED, "", GATE)
    with pytest.raises(LedgerError):
        led.claim("decl.field", "a", "b", "r", DROPPED, "why", "")


def test_the_package_accepts_unhandled_items_only_with_a_reason_and_the_gate_then_passes(tmp_path):
    led = Ledger("t")
    _items(led)
    led.claim_under("decl.field", "behavior/x", "edit.sub", "r", READ)
    led.claim("decl.field", "behavior/x", "edit.speed", "r", READ)
    with pytest.raises(LedgerError):
        led.accept([{"kind": "decl.field", "key": "edit.list.*"}])
    led.accept([{"kind": "decl.field", "source": "behavior/*", "key": "edit.list.*", "reason": "lists are rebuilt"}])
    assert not led.gate()[0]                                     # minThrowDot is still unhandled
    led.accept([{"key": "edit.minThrowDot", "reason": "the brain owner carries it"}])
    ok, bad = led.gate()
    assert ok and not bad
    s = report.write(led, tmp_path / "x")
    assert s["gate"] == "pass" and s["fates"][ACCEPTED] == 4
    txt = (tmp_path / "x.ledger.txt").read_text(encoding="utf-8")
    assert "ACCEPTED  decl.field behavior/x edit.minThrowDot = 0.5: the brain owner carries it" in txt
    assert report.load(tmp_path / "x.ledger.json")["summary"]["items"] == 7


def test_a_claim_made_before_the_item_is_enumerated_still_counts():
    led = Ledger("t")
    led.claim("md6.event", "m", "clip@3 ae_x", "anim", CARRIED)
    led.item("md6.event", "m", "clip@3 ae_x")
    assert led.rows()[0]["fate"] == CARRIED
