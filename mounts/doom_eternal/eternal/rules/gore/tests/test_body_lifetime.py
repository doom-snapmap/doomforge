"""Source helper lifetimes can be omitted or contain just one timer."""

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.gore.graph import build_sig_entity


def test_articulated_helper_without_fade_uses_the_callers_stock_lifetime():
    body = build_sig_entity("m", "f", "g", "figure", parse("{ edit = {} }"))
    assert body.find("edit", "fadeAndRemoval") is None
    assert body.scalar("edit", "afProperties", "articulatedFigure") == '"figure"'


def test_preserve_a_partial_source_lifetime_without_a_missing_scalar():
    source = parse("{ edit = { fadeAndRemoval = { fadeAfterMS = 3500; } } }")
    body = build_sig_entity("m", "f", "g", "", source)
    assert body.scalar("edit", "fadeAndRemoval", "fadeAfterMS") == "3500"
    assert body.find("edit", "fadeAndRemoval", "removeAfterMS") is None
