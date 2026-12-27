"""The player's hands animWeb as the engine is handed it once a mod's hands subwebs are composed into it.

A weapon's first-person animation is a subweb of one web every weapon shares (``player/fp_hands_mp``, and its twin
``player/fp_hands_mp_d1``, which the game loads beside it). A mod carries its subwebs as fragments
(``decls/hands_subweb/``) and the product composes them into the stock text of both when it serves them. Three things have to hold of the composed text before the weapon animates or fires at all, and each is
checked here on the bytes the product's own code produces (its ``tests/obj/served_cli.exe``, ``compose``), never on a
model of the composer:

* **2016 reads it** (``grammar.animweb``): one refused token withdraws the whole web, and every subweb a mod added
  goes with it (live: ``expected a string but found 'BLEND_EASEIN_EASEOUT'``).
* **the weapon can be drawn and put away**: the web moves between two weapons along edges only (the path search,
  VK 13954591 FUN_141702d80, visits the source and destination subwebs and follows their edges), and the stock web
  links every subweb's ``bringdown`` to every other's ``bringup`` (and ``bringup_intro`` where there is one: 419 and
  89 edges over its 21 subwebs). An added subweb needs the same edges in and out.
* **the weapon's own states are reachable**: every node of an added subweb reaches ``idle``, every state its nodes'
  edges name is a node, the web's ``states`` declare each, each tree's ``modelIndex`` is a model of the web, and each
  hands state the weapon's decls name (the emit report's ``weapon_checks``) is reached from ``idle`` and returns to it.

And the composition leaves stock alone: every stock subweb reads as the game's own but for the switch edges its
``bringdown`` gained.

Pure but for ``compose``, which runs the product's tool on a scratch copy of the folder. Grade: read (the stock web,
both grammars); the path rule is the engine's as read, modelled as plain reachability over edges (an edge's clip
filters are not modelled).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from mounts.sdk.doom2016.checks import grammar
from mounts.sdk.doom2016.weapon.hands import HANDS_SUBWEB_FOLDER, HANDS_WEB

# the webs the product composes a mod's fragments into (its SH_HS_TARGET_MP and SH_HS_TARGET_MP_D1)
HANDS_WEBS = (HANDS_WEB, HANDS_WEB + "_d1")


def web_request(web: str) -> str:
    return f"generated/decls/animweb/{web}.decl"


WEB_REQUEST = web_request(HANDS_WEB)
REBUILD = "powershell -NoProfile -ExecutionPolicy Bypass -File tests\\run-tests.ps1 -Only served_cli"
BRINGDOWN, BRINGUP, INTRO, IDLE = "bringdown", "bringup", "bringup_intro", "idle"


def _unq(tok: str) -> str:
    return tok[1:-1] if len(tok) >= 2 and tok[0] == '"' and tok[-1] == '"' else tok


class Web:
    """An animWeb's subwebs as the checks read them."""

    def __init__(self, data: bytes):
        self.root = grammar.parse(data)
        props = self.root.find("props")
        infos = props.find("modelInfos") if props is not None else None
        self.models = [_unq(c.head[0]) for c in (infos.children if infos is not None else []) if c.head]
        states = self.root.find("states")
        self.states = {c.name for c in (states.all("state") if states is not None else [])}
        subwebs = self.root.find("subWebs")
        self.subwebs = {sw.name: sw for sw in (subwebs.all("subWeb") if subwebs is not None else [])}

    def nodes(self, subweb: str) -> dict:
        return {n.name: n for n in self.subwebs[subweb].all("node")}

    def edges(self, subweb: str, node) -> list[tuple[str, str]]:
        """(destination subweb, state) of each edge of ``node``; an edge with no ``toSubWeb`` stays in its subweb."""
        block = node.find("edges")
        out = []
        for edge in (block.all("edge") if block is not None else []):
            to_state = next((_unq(c.head[1]) for c in edge.children if c.key == "toState" and len(c.head) > 1), None)
            to_subweb = next((_unq(c.head[1]) for c in edge.children if c.key == "toSubWeb" and len(c.head) > 1), None)
            if to_state:
                out.append((to_subweb or subweb, to_state))
        return out

    def reach(self, subweb: str, start: str) -> set[str]:
        """The nodes of ``subweb`` reached from ``start`` over edges that stay in it."""
        nodes = self.nodes(subweb)
        seen, todo = {start}, [start]
        while todo:
            node = nodes.get(todo.pop())
            for dest, state in (self.edges(subweb, node) if node is not None else ()):
                if dest == subweb and state not in seen:
                    seen.add(state)
                    todo.append(state)
        return seen


def _text(node) -> list:
    """A node's tree as nested lists, for comparing two readings of one block."""
    return [node.head, [_text(c) for c in node.children]] if node.block else [node.head]


def _stock_form(web: Web, subweb: str, added: set[str]) -> list:
    """A subweb's nodes with the edges its bringdown has into ``added`` subwebs taken out."""
    out = []
    for node in web.subwebs[subweb].children:
        if node.key == "node" and node.name == BRINGDOWN:
            kept = []
            for child in node.children:
                if child.key == "edges":
                    edges = [e for e in child.children
                             if not any(c.key == "toSubWeb" and len(c.head) > 1 and _unq(c.head[1]) in added
                                        for c in e.children)]
                    if edges:
                        kept.append([child.head, [_text(e) for e in edges]])
                else:
                    kept.append(_text(child))
            out.append([node.head, kept])
        else:
            out.append(_text(node))
    return out


def fragment_subwebs(folder: Path) -> dict[str, list[str]]:
    """{subweb: its fragment's models} of every hands subweb fragment of an emitted folder (author names)."""
    out: dict[str, list[str]] = {}
    for path in sorted((Path(folder) / "decls" / HANDS_SUBWEB_FOLDER).glob("*.decl")):
        root = grammar.parse(path.read_bytes())
        infos = root.find("modelInfos")
        models = [_unq(c.head[0]) for c in (infos.children if infos is not None else []) if c.head]
        subwebs = root.find("subWebs")
        for sw in (subwebs.all("subWeb") if subwebs is not None else []):
            out[sw.name] = models
    return out


def check(composed: bytes, stock: bytes, added: list[str], named: list[dict] | None = None,
          web_name: str = HANDS_WEB) -> dict:
    """The composed hands web against the three conditions and the stock web. ``added``: the subwebs the mod's
    fragments add; ``named``: rows ``{"decl", "field", "state", "subweb"}`` of the hands states its weapon decls name."""
    findings: list[dict] = []

    def fault(kind: str, where: str, detail: str) -> None:
        findings.append({"fault": kind, "where": where, "detail": detail})

    grammar_findings: list[dict] = []
    web = Web(composed)
    grammar.animweb(web_request(web_name), web.root, grammar_findings)
    for row in grammar_findings:
        fault("grammar", row["where"], row["detail"])
    base = Web(stock)
    add = set(added)
    missing = sorted(add - set(web.subwebs))
    for name in missing:
        fault("composed", name, "the fragment's subweb is not in the composed web")
    present = [name for name in added if name in web.subwebs]

    for name in base.subwebs:
        if name not in web.subwebs:
            fault("stock", name, "the stock subweb is gone from the composed web")
        elif _stock_form(web, name, add) != _stock_form(base, name, set()):
            fault("stock", name, "the stock subweb reads otherwise than the game's own beyond its switch edges")
    if web.models[:len(base.models)] != base.models:
        fault("stock", "modelInfos", "the stock models changed place: every stock tree's modelIndex names another model")

    switch_edges = 0
    for name in present:
        nodes = web.nodes(name)
        for node_name, node in nodes.items():
            where = f"{name}::{node_name}"
            if node_name not in web.states:
                fault("state", where, "the web's states block does not declare this node's state")
            trees = node.find("blendTrees")
            for tree in (trees.all("tree") if trees is not None else []):
                index = next((int(c.head[1]) for c in tree.children if c.key == "modelIndex" and len(c.head) > 1), 0)
                if not 0 <= index < len(web.models):
                    fault("model", where, f"modelIndex {index} is no model of the web ({len(web.models)} models)")
            for dest, state in web.edges(name, node):
                if dest not in web.subwebs or state not in web.nodes(dest):
                    fault("edge", where, f"an edge names {dest}::{state}, which is no node")
        for need in (BRINGDOWN, BRINGUP, IDLE):
            if need not in nodes:
                fault("switch", name, f"no '{need}' node: the weapon cannot be drawn, held or put away")
        if not {BRINGDOWN, BRINGUP, IDLE} <= set(nodes):
            continue
        wants = [BRINGUP] + ([INTRO] if INTRO in nodes else [])
        out_edges = set(web.edges(name, nodes[BRINGDOWN]))
        for other in web.subwebs:
            if other == name:
                continue
            theirs = web.nodes(other)
            if BRINGDOWN in theirs:
                into = set(web.edges(other, theirs[BRINGDOWN]))
                for state in wants:
                    if (name, state) in into:
                        switch_edges += 1
                    else:
                        fault("switch", f"{other}::{BRINGDOWN}", f"no edge to {name}::{state}: the weapon is never "
                              f"drawn from '{other}'")
            for state in (s for s in (BRINGUP, INTRO) if s in theirs):
                if (other, state) in out_edges:
                    switch_edges += 1
                else:
                    fault("switch", f"{name}::{BRINGDOWN}", f"no edge to {other}::{state}: the weapon is never put "
                          f"away for '{other}'")
        for entry in wants:
            if IDLE not in web.reach(name, entry):
                fault("path", f"{name}::{entry}", "idle is not reached from it")
        from_idle = web.reach(name, IDLE)
        for node_name in nodes:
            if IDLE not in web.reach(name, node_name):
                fault("path", f"{name}::{node_name}", "no path back to idle: the hands stay in this state")
        for row in (named or ()):
            if row.get("subweb") != name:
                continue
            state = row["state"]
            if state not in nodes:
                fault("named", f"{name}::{state}", f"weapon {row['decl']} names it ({row['field']}) and the subweb has "
                      "no such node")
            elif state not in from_idle:
                fault("named", f"{name}::{state}", f"weapon {row['decl']} names it ({row['field']}) and no path leads "
                      "there from idle")
    return {
        "web": web_name,
        "subwebs": {"stock": len(base.subwebs), "composed": len(web.subwebs), "added": present},
        "models": {"stock": len(base.models), "composed": len(web.models)},
        "switch_edges": switch_edges,
        "states_named": len(named or ()),
        "findings": findings,
    }


def served_cli(product: Path | None) -> tuple[Path | None, str]:
    """The product checkout's built ``served_cli.exe``, or None and why."""
    if product is None:
        return None, "no product checkout: pass --product <snapmap-plus checkout>"
    exe = Path(product) / "tests" / "obj" / "served_cli.exe"
    if not exe.is_file():
        return None, f"no served_cli.exe built in {product} (run {REBUILD} there)"
    return exe, ""


def compose(folder: Path, product: Path, doom: Path, work: Path, web_name: str = HANDS_WEB
            ) -> tuple[bytes | None, str]:
    """The hands web the product serves a map that declares the mod in ``folder``: its ``served_cli`` builds a scratch
    copy of the folder under ``work`` (the folder itself is never written) and writes the composed web out."""
    exe, why = served_cli(product)
    if exe is None:
        return None, why
    root = Path(work) / "mods"
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(folder, root / Path(folder).name, ignore=shutil.ignore_patterns(".build"))
    out = Path(work) / f"{web_name.rsplit('/', 1)[-1]}.composed.decl"
    out.unlink(missing_ok=True)
    listing = Path(work) / "served.txt"
    listing.unlink(missing_ok=True)
    run = subprocess.run([str(exe), f"root={root}", f"out={listing}", f"doom={doom}",
                          f"open={web_request(web_name)}", f"to={out}"], capture_output=True, text=True)
    if run.returncode or not out.is_file():
        cause = (run.stderr or run.stdout).strip()[-300:]
        if listing.is_file():
            with listing.open(encoding="utf-8", errors="replace") as stream:
                cause = next((line.rstrip() for line in stream if line.startswith("!") or "\tNOT SERVED\t" in line), cause)
        return None, f"served_cli could not serve the mod (exit {run.returncode}): {cause}"
    return out.read_bytes(), ""


def check_folder(folder: Path, product: Path, doom: Path, work: Path) -> dict:
    """Compose an emitted folder's hands subwebs with the product and check the result against the installed game's
    web. The emit report beside the folder (``<folder>.emit.json``) gives the hands states the weapon decls name."""
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex

    folder = Path(folder)
    added = fragment_subwebs(folder)
    report = folder.with_name(folder.name + ".emit.json")
    named = []
    if report.is_file():
        data = json.loads(report.read_text(encoding="utf-8"))
        for member in data.get("members", {"": data}).values():
            named.extend(member.get("weapon_checks", {}).get("hands_states_named", []))
    if not added and not named:
        return {"folder": str(folder), "skipped": "the folder carries no hands subweb fragment", "findings": []}
    stock = StockIndex(doom)
    webs: list[dict] = []
    findings = [{"fault": "fragment", "where": subweb, "detail": "weapon decl names a subweb with no fragment"}
                for subweb in sorted({row["subweb"] for row in named} - added.keys())]
    for web_name in HANDS_WEBS:
        composed, why = compose(folder, product, doom, work, web_name)
        if composed is None:
            findings.append({"fault": "compose", "where": web_name, "detail": why})
            continue
        one = check(composed, stock.read(web_request(web_name)), list(added), named, web_name)
        one["composed"] = str(Path(work) / f"{web_name.rsplit('/', 1)[-1]}.composed.decl")
        findings += [{**row, "where": f"{web_name}: {row['where']}"} for row in one.pop("findings")]
        webs.append(one)
    return {"folder": str(folder), "webs": webs, "findings": findings}


def text(out: dict) -> str:
    if out.get("skipped"):
        return f"hands web: {out['skipped']}\n"
    findings = out["findings"]
    lines = []
    for one in out.get("webs", ()):
        s = one["subwebs"]
        lines.append(f"hands web: {one['web']} composed by the product, {s['stock']} stock subwebs + {len(s['added'])} "
                     f"added ({', '.join(s['added'])}), {one['models']['composed']} models, {one['switch_edges']} "
                     f"weapon-switch edges of the added subwebs, {one['states_named']} named hands states")
    lines.append(f"hands web: {len(findings)} finding(s)")
    for row in findings[:40]:
        lines.append(f"  {row['fault']}: [{row['where']}] {row['detail']}")
    if len(findings) > 40:
        lines.append(f"  ... {len(findings) - 40} more")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    import argparse

    from mounts.sdk.core import paths as P
    from mounts.sdk.local_paths import resolve_local_path

    ap = argparse.ArgumentParser(prog="python -m doomforge.doom2016.checks.hands_web", description=__doc__.split("\n")[0])
    ap.add_argument("folder", type=Path, help="an emitted mod folder")
    ap.add_argument("--product", type=Path, required=True, help="a snapmap-plus checkout with tests\\obj\\served_cli.exe built")
    ap.add_argument("--doom", type=Path, default=None, help="the DOOM 2016 install (default: $DOOM_INSTALL)")
    ap.add_argument("--work", type=Path, default=None, help="a scratch folder (default: the home's t/hands-web)")
    args = ap.parse_args(argv)
    doom = args.doom or Path(resolve_local_path("DOOM_INSTALL"))
    work = args.work or P.home() / "t" / "hands-web"
    work.mkdir(parents=True, exist_ok=True)
    out = check_folder(args.folder, args.product, doom, work)
    sys.stdout.write(text(out))
    return 1 if out["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

__all__ = ["HANDS_WEBS", "WEB_REQUEST", "Web", "check", "check_folder", "compose", "fragment_subwebs", "served_cli",
           "text", "web_request"]
