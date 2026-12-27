"""Doomforge's test session (doomforge/ARCHITECTURE.md, "Tests").

Tests sit beside the stage they cover and carry four explicit tiers:
- ``unit``: fast hermetic tests requiring no installed game archives (applied automatically to unmarked tests).
- ``mounted``: tests that open installed game archives (``$DOOM_INSTALL``, ``$ETERNAL_INSTALL``, Dark Ages).
- ``slow``: end-to-end cooking or multi-archive tests taking more than a few seconds.
- ``live``: tests that drive or interrogate a running DOOM instance through the daemon.

The research checkout's pytest configuration gives each run a numbered, automatically pruned directory
under ``.local/doomforge/t/pytest``.
"""

import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "unit: fast hermetic tests needing no installed game archives or running DOOM",
    )
    config.addinivalue_line(
        "markers",
        "mounted: requires installed game archives (DOOM 2016, Eternal, or The Dark Ages)",
    )
    config.addinivalue_line(
        "markers",
        "slow: end-to-end cooking or multi-archive tests taking more than a few seconds",
    )
    config.addinivalue_line(
        "markers",
        "live: drives or interrogates the running DOOM instance through the daemon; never part of the offline "
        'loop: -m "not live"',
    )


def pytest_collection_modifyitems(config, items):
    non_unit = {"mounted", "slow", "live"}
    for item in items:
        if not any(item.get_closest_marker(name) for name in non_unit):
            item.add_marker(pytest.mark.unit)
