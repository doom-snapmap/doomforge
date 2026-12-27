"""The target and damage check: a ported demon picks, switches and damages targets as DOOM 2016's demons do (R-TG1).

The owner saw ported demons ignore SnapMap bots, never switch targets and deal no damage to a demon of another team,
where stock demons do all three (owner, 2026-11-23; docs/PLATFORM.md, Isolation). Read in the engine (13954591, both
renderers): a demon's senses keep its social relations every think (players, bots and demons of other teams, the
faction graph's teams and the percepts of who hurt it), its state machines pick the enemy from them with
Shared_SocialRelationAvailable, and its Damage applies the team rule to the attacker it is given. The rule built on
that: a script reads who to fight from the engine's relations (Snapmap+'s ``ai:relations``, the Enemy SDK's
``enemy_target``), and every hit a script deals names its attacker, so the product sends it through the victim's own
Damage, whatever the victim is.

This check finds Lua that breaks the rule, in an emitted mod's scripts and the product's SDK libraries:

- ``players``: a target chosen by listing players (player.all(), ``players()``, ``rawget(_G, "players")``): bots of another team
  and demons go unseen, and the team rule is a script's copy;
- ``closest player``: ``set_enemy()`` with no entity (the engine's ``setPlayerEnemy`` closest), ``setPlayerEnemy``;
- ``team field``: a team read off an entity to decide who is hostile (``:get("team")``, ``"gameTeam"``): the engine's
  relations already carry it;
- ``no attacker``: a hit dealt without its attacker (``damage(victim, decl)``, ``x:damage(decl)``, ``hitscan`` without
  its fifth argument, ``radius_damage`` without its third, ``explode`` without its fourth, the adapter's
  ``A.damage`` / ``A.explode`` likewise): without one the victim takes its damage event, which credits no attacker,
  so the team rule, the percepts that make it hate whoever hurt it and the kill credit never see the hit.

A finding is a row {file, line, rule, text}. Grade: the rule is read (the engine); the check reads the scripts as
tokens (comments and strings cannot trigger it); a call through a renamed local is not seen (stated, not hidden).
"""

from __future__ import annotations

from pathlib import Path

from mounts.sdk.doom2016.checks.product_api import references, tokens

# the least number of arguments a damage call needs to carry its attacker (a method call counts the receiver)
ATTACKER_AT = {"damage": 3, "hitscan": 5, "radius_damage": 3, "explode": 4}
API_ATTACKER_AT = {("render", "hitscan"): 1, ("weapon", "radius_damage"): 3, ("weapon", "explode"): 4}
METHOD_ATTACKER_AT = {"damage": 2}
TEAM_FIELDS = {'"team"', "'team'", '"gameTeam"', "'gameTeam'"}


def _args(toks, opening):
    """Split the call's arguments at their outermost commas."""
    args, arg, depth = [], [], 0
    for i in range(opening + 1, len(toks)):
        token = toks[i]
        if token.kind == "op":
            if token.text == ")" and depth == 0:
                return args + [arg] if arg else args
            if token.text == "," and depth == 0:
                args.append(arg)
                arg = []
                continue
            if token.text in "([{":
                depth += 1
            elif token.text in ")]}":
                depth -= 1
        arg.append(token.text)
    return args


def check_text(path: str, text: str) -> list[dict]:
    fields = set(references(text).fields)
    toks = tokens(text)
    rows = []

    def row(i, rule, what):
        rows.append({"file": path, "line": toks[i].line, "rule": rule, "text": what})

    for i, tk in enumerate(toks):
        if tk.kind != "name":
            continue
        prev = toks[i - 1] if i else None
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        is_call = nxt is not None and nxt.kind == "op" and nxt.text == "("
        after_dot = prev is not None and prev.kind == "op" and prev.text == "."
        after_colon = prev is not None and prev.kind == "op" and prev.text == ":"
        defining = prev is not None and prev.kind == "kw" and prev.text == "function"
        # a function definition (function players(), function x:damage(...), function a.b.damage(...)) is no call
        if defining or any(toks[k].kind == "kw" and toks[k].text == "function"
                           and all(toks[m].kind == "name" or toks[m].text in ".:" for m in range(k + 1, i))
                           for k in range(max(0, i - 6), i)):
            continue
        # Match only the adapter or an unshadowed product field. For example, on.damage registers an event.
        api_need = None
        if after_dot and i >= 2 and toks[i - 2].text != "A":
            namespace = toks[i - 2].text
            if (namespace, tk.text, tk.line) not in fields:
                continue
            if is_call and namespace == "player" and tk.text == "all":
                row(i, "players", "player.all(): a target chosen by listing players")
            api_need = API_ATTACKER_AT.get((namespace, tk.text))
            if api_need is None:
                continue
        if tk.text == "players" and is_call and not after_dot and not after_colon:
            row(i, "players", "players(): a target chosen by listing players")
        elif tk.text == "rawget" and is_call and i + 4 < len(toks) and toks[i + 4].text in ('"players"', "'players'"):
            row(i, "players", 'rawget(_G, "players"): a target chosen by listing players')
        elif tk.text == "setPlayerEnemy":
            row(i, "closest player", "setPlayerEnemy: the closest player, not the engine's choice")
        elif tk.text == "set_enemy" and is_call and after_colon:
            if not _args(toks, i + 1):
                row(i, "closest player", "set_enemy() with no entity: the closest player, not the engine's choice")
        elif tk.text == "get" and is_call and after_colon and i + 2 < len(toks) and toks[i + 2].text in TEAM_FIELDS:
            row(i, "team field", f"get({toks[i + 2].text}): a team read to decide who is hostile")
        elif is_call and (tk.text in ATTACKER_AT or tk.text in METHOD_ATTACKER_AT):
            args = _args(toks, i + 1)
            if api_need is not None:
                need = api_need
            elif after_colon and tk.text in METHOD_ATTACKER_AT:
                need = METHOD_ATTACKER_AT[tk.text]
            elif after_colon:
                continue
            else:
                need = ATTACKER_AT[tk.text]   # a global, or the adapter's A.<name> with the same arguments
            if len(args) < need or [t for t in args[need - 1] if t not in ("(", ")")] == ["nil"]:
                row(i, "no attacker", f"{tk.text}(...): the hit names no attacker")
    return rows


def check(scripts: dict[str, str], sdk_lua: Path | None = None) -> list[dict]:
    """Every finding in the emitted scripts and the product's Enemy SDK libraries (``sdk_lua``)."""
    rows = []
    for path in sorted(scripts):
        rows += check_text(path, scripts[path])
    if sdk_lua and Path(sdk_lua).is_dir():
        for p in sorted(Path(sdk_lua).glob("enemy*.lua")):
            rows += check_text(f"sdk:{p.name}", p.read_text(encoding="utf-8", errors="replace"))
    return rows


def text(rows: list[dict]) -> str:
    head = (f"targets: {len(rows)} finding(s): a target picked or a hit dealt outside the engine's rule"
            if rows else "targets: every target is the engine's and every hit names its attacker")
    return "\n".join([head] + [f"  {r['file']}:{r['line']} [{r['rule']}] {r['text']}" for r in rows])


__all__ = ["check", "check_text", "text", "ATTACKER_AT", "METHOD_ATTACKER_AT"]
