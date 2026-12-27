"""A limb-loss wound a demon lives through must not bleed it out in DOOM 2016's injury system (R-LV6: one rocket on a
ported demon's cannon opened its living limb-loss wound and 2016 killed it with a 249,422 bleed-out).
doomforge.eternal.rules.gore.injury holds the evidence."""

from __future__ import annotations

from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import parse, write
from mounts.doom_eternal.eternal.rules.chassis import aibuild
from mounts.doom_eternal.eternal.rules.chassis.core import OutDecl
from mounts.doom_eternal.eternal.rules.gore import injury


def _wound(types: str, flags: str, groups: list[str]):
    items = "".join(f'item[{i}] = "{g}";' for i, g in enumerate(groups))
    return parse(f'{{ edit = {{ woundType = "{types}"; woundFlags = "{flags}"; damageRequirements = {{ '
                 f'damageGroups = {{ num = {len(groups)}; {items} }} totalDamageRequiredToGore = 800; }} }} }}')


ALIVE_LIMB = _wound("GORETYPE_LIMBLOSS GORETYPE_BIG_WOUND", "WOUND_FLAGS_ALLOW_WHEN_ALIVE", ["cannon"])
DEAD_LIMB = _wound("GORETYPE_LIMBLOSS", "", ["arm"])
ALIVE_BIG = _wound("GORETYPE_REALLY_BIG_WOUND", "WOUND_FLAGS_ALLOW_WHEN_ALIVE", ["leg"])


def test_only_living_limb_loss_wounds_name_groups_to_survive():
    assert injury.survived_groups([ALIVE_LIMB, DEAD_LIMB, ALIVE_BIG]) == ["cannon"]
    assert injury.survived_groups([]) == []


def _ctx(wounds):
    rows = []
    ctx = SimpleNamespace(out={("gorewounds", f"w{i}"): OutDecl("gorewounds", f"w{i}", w, [])
                               for i, w in enumerate(wounds)},
                          names=SimpleNamespace(entity_damage="ai/x/base"),
                          row=lambda *a: rows.append(a))
    return ctx, rows


DAMAGE = """{ edit = { damageGroups = { num = 3;
  item[0] = { groupName = "cannon"; locationArmor = 800; maxHealthFraction = 1; }
  item[1] = { groupName = "leg"; maxHealthFraction = 1; }
  item[2] = { groupName = "arm"; maxHealthFraction = 1; } } } }"""


def test_the_entity_damage_gives_a_survived_group_a_dismembered_level_that_does_not_kill():
    ctx, rows = _ctx([ALIVE_LIMB, DEAD_LIMB, ALIVE_BIG])
    root = parse(DAMAGE)
    aibuild._survived_limb_loss(ctx, root, "entitydamage/ai/x/base")
    text = write(root)
    cannon = root.find("edit", "damageGroups", "item[0]")
    info = cannon.find("goreLevelInfo", "item[0]")
    assert info is not None and info.scalar("goreLevel") == '"GORELEVEL_DISMEMBERED"' and info.scalar("causesDeath") == "false"
    # a group no living limb-loss wound names keeps 2016's default (no row): nothing changes for it
    assert root.find("edit", "damageGroups", "item[1]", "goreLevelInfo") is None
    assert root.find("edit", "damageGroups", "item[2]", "goreLevelInfo") is None
    assert text.count("goreLevelInfo") == 1 and len(rows) == 1


def test_a_demon_with_no_living_limb_loss_wound_has_its_entity_damage_unchanged():
    ctx, rows = _ctx([DEAD_LIMB, ALIVE_BIG])
    root = parse(DAMAGE)
    before = write(root)
    aibuild._survived_limb_loss(ctx, root, "entitydamage/ai/x/base")
    assert write(root) == before and rows == []
