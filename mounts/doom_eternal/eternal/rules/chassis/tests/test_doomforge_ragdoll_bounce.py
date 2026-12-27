"""mounts.doom_eternal.eternal.rules.chassis.aibuild.ragdoll_impact_sounds: a ragdoll's bounce table keeps the stock
table's soundInterval (R-GK3: without it 2016's 100 ms default let the ragdoll post its fall ~18 times in 4 s)."""

from __future__ import annotations

import re

from mounts.doom_eternal.eternal.rules.chassis.aibuild import ragdoll_impact_sounds

# the shipped ragdoll/humanoid text form, shortened (every stock 2016 demon ragdoll inherits it)
STOCK = ('{\n\tedit = {\n\t\tmetalSound = "Play_body_fall_med";\n\t\tstoneSound = "Play_body_fall_med";\n'
         '\t\tfleshSound = "Play_body_fall_med";\n\t\tsoundInterval = 300;\n\t}\n}')
REF = "mods/salt/salt_play_body_fall_heavy"


def test_every_slot_names_the_sound_and_the_stock_interval_is_kept():
    text, interval, why = ragdoll_impact_sounds(STOCK, REF, None)
    assert re.findall(r'(\w+Sound) = "([^"]*)";', text) == [(k, REF) for k in ("metalSound", "stoneSound", "fleshSound")]
    assert "soundInterval = 300;" in text and interval == 300 and "degrade" in why


def test_eternals_zero_interval_is_not_carried():
    # Eternal's impact effect constructor leaves soundInterval 0 (no time limit); 2016 would retrigger freely
    text, interval, _ = ragdoll_impact_sounds(STOCK, REF, 0)
    assert "soundInterval = 300;" in text and interval == 300


def test_a_nonzero_eternal_interval_replaces_the_stock_one():
    text, interval, why = ragdoll_impact_sounds(STOCK, REF, 450)
    assert "soundInterval = 450;" in text and "300" not in text and interval == 450 and "Eternal" in why


def test_a_stock_table_without_an_interval_gains_eternals_inside_the_edit_block():
    stock = '{\n\tedit = {\n\t\tmetalSound = "a";\n\t}\n}\n'
    text, interval, _ = ragdoll_impact_sounds(stock, REF, 250)
    assert text == '{\n\tedit = {\n\t\tmetalSound = "%s";\n\t\tsoundInterval = 250;\n\t}\n}\n' % REF
    text, interval, why = ragdoll_impact_sounds(stock, REF, None)
    assert "soundInterval" not in text and interval is None and "100 ms" in why
