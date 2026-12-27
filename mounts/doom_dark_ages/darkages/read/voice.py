"""Resolve named animation voice categories against the Dark Ages reflected enum."""

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages.read.presentation import edit


# DOOMTheDarkAges 26773411, idDeclAIVoiceOver::aiVoiceOverCategory_t.
CATEGORIES = ("DEATH", "DEATH_LONG", "PAIN", "MELEE", "CALL_FOR_REINFORCEMENTS", "SPAWN_IN",
              "THROW_ATTACK", "THROW_ATTACK_SPECIAL", "CHARGE", "CHATTER", "ENEMY_LOST", "JUMP",
              "JUMP_LAND", "LUNGE", "RESPOND", "TRILL_NOTARGET", "ROAR", "ROAR_LONG", "ATTACK",
              "ANGER", "RAGE", "PAIN_GLORY_KILL", "DEATH_GLORY_KILL", "ALERT", "ALERT_CIN", "SWING")


def categories(catalog, name):
    table = edit(catalog, "aiVoiceOver", name).find("categories", "ptr")
    if table is None:
        return {}
    result = {}
    for row in table.children:
        index = int(row.key.removeprefix("ptr[").removesuffix("]"))
        if not 0 <= index < len(CATEGORIES):
            raise ValueError(f"Unexpected voice category {index} in {name}")
        cue = unquote(row.scalar("soundEvent", default=""))
        if cue:
            result[CATEGORIES[index]] = cue
    return result
