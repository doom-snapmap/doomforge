"""The Eternal side of the coverage ledger: what a demon's closure holds, and what the rules did with it.

**Items** (``enumerate``), one per thing of the closure a conversion reads, keyed on Eternal's own data:

| kind | what | from |
|---|---|---|
| ``decl.field`` | every scalar of every text decl (dotted path, list positions kept) | ``doomforge.core.decl.decltext`` |
| ``fx.item`` | every item of an fx decl's ``editEvents`` (its name and type) | the fx decl |
| ``md6.event`` | every frame command row of every md6Def clip | ``doomforge.eternal.audit.events.parse_events`` |
| ``graph.state`` / ``graph.link`` / ``graph.object`` / ``graph.param`` | every state, link, nested class object and parameter of the demon's aifsmmanager graph | the brain's converted module (``brain_check/graph_dump.lua``) |
| ``figure.setting`` / ``figure.body`` / ``figure.constraint`` | an articulated figure's settings, and the bodies and constraints of the havok ragdoll it names | the figure decl, ``eternal.read.ragdoll`` |
| ``sound.event`` | every sound event decl | the closure |
| ``decl`` | a decl the ledger does not open field by field (an animWeb; a text outside the brace grammar; a type that is not the enemy) | the closure |

**Claims** (``resolve``), each from what a rule did, never from a list of items:

- the decl generator's conversion table (``conversion-table.json``: every value it copied or converted, and the rule)
  and its drops (``decls-report.json`` ``not_expressible``: the reason, sorted by ``policy.category``);
- tracked reads: every value a rule read from a tree the reader handed it (``EternalDecls.tree``), and the decls a rule
  read as whole text (``EternalDecls.text``: credited "read as text", below every other claim);
- the brain: the decls its description carries into Lua (``brain.json`` ``sources``), each field credited when the
  behaviour library names it (``luakeys``), and the graph's states, links, class objects and parameters against the
  library's classes;
- the emitted mod: md6 rows matched clip by clip (``audit.events.match_clip``), a script hook credited when the library
  names it; figure settings, bodies and constraints against the emitted figure; sound events against the bank's decls;
  whole decls by name.

Grade: what the ledger says is read from the data and the code it ran; "read" means a rule read the value, not that
it was used as Eternal uses it (the brain checker and the stock checks judge that).
"""

from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Callable, Mapping

from mounts.sdk.core import paths as P
from mounts.sdk.core.decl.decltext import DeclSyntaxError, Node, parse, unquote
from mounts.sdk.core.ledger import (BORROW, CARRIED, DEVIATION, DROPPED, GATE, READ, TRANSFORMED, Ledger)
from mounts.doom_eternal.eternal.ledger import policy
from mounts.doom_eternal.eternal.ledger.luakeys import LuaKeys, library

HERE = Path(__file__).resolve().parent
LUA = HERE.parent / "lua"
GRAPH_DUMP = HERE.parent / "brain_check" / "graph_dump.lua"
REPO = Path(__file__).resolve().parents[4]

STRUCTURED = {"md6def", "aifsmmanager", "articulatedfigure", "soundevent", "animweb"}
GENERATOR = "decl generator"
_INDEX = re.compile(r"\[\d+\]")


def _short(value: str | None) -> str | None:
    if value is None:
        return None
    return value if len(value) <= 120 else value[:117] + "..."


def leaves(root: Node, prefix: str = ""):
    for c in root.children or ():
        p = f"{prefix}.{c.key}" if prefix else c.key
        if c.is_block:
            yield from leaves(c, p)
        else:
            yield p, c.value


class EternalLedger:
    def __init__(self, demon: str, inventory: Path, *, package_dir: Path | None = None, sdk_lua: Path | None = None,
                 lua_dir: Path = LUA):
        from mounts.doom_eternal.eternal.read.decls import EternalDecls

        self.demon = demon
        self.ledger = Ledger(demon)
        # the reader that hands rules their trees is infrastructure; the generic tree transform's reads are recorded
        # by its own conversion table and drops (doomforge.core.ledger.track)
        self.ledger.infrastructure = ("mounts.doom_eternal.eternal.read.decls", "mounts.doom_eternal.eternal.read.gore",
                                      "mounts.doom_eternal.eternal.ledger.")
        # the expected wound table is a record of Eternal's data for the gate and the inspector, not a carry: what it
        # reads is credited only where a rule carries it
        self.ledger.recorded = ("mounts.doom_eternal.eternal.rules.chassis.core", "mounts.doom_eternal.eternal.rules.gore.expected")
        self.decls = EternalDecls(Path(inventory))
        try:
            audio = json.loads(Path(inventory).read_text(encoding="utf-8")).get("audio") or {}
        except (OSError, ValueError):
            audio = {}
        # the sound events Eternal's own sound metadata lacks (the extraction's audio section): a row that plays one
        # plays nothing in Eternal, and the sound stage writes none (emit/stages/sound.py _silent_sound_rows)
        self.silent_events = {k.lower() for k in (audio.get("events_failed") or {})}
        if package_dir is not None:
            self.package_dir = Path(package_dir)
            self.package_kind = "enemy"
        else:
            from mounts.sdk.core import package as _pkg

            try:
                loaded = _pkg.load(demon)
                self.package_dir = loaded.path.parent
                self.package_kind = loaded.kind
            except _pkg.PackageError:
                self.package_dir = REPO / "doomforge" / "demons" / demon
                self.package_kind = "enemy"
        self.keys: LuaKeys = library(lua_dir, self.package_dir / "lua", sdk_lua)
        self.sources: dict[str, tuple[str, str]] = {}        # source id -> (type folder, name)

    # ------------------------------------------------------------ items
    def enumerate(self) -> None:
        L = self.ledger
        out_of_scope = policy.NOT_THE_WEAPON if getattr(self, "package_kind", "enemy") == "weapon" else policy.NOT_THE_ENEMY
        for (t, name) in sorted(self.decls.rows):
            src = f"{t}/{name}"
            self.sources[src] = (t, name)
            if t in out_of_scope:
                L.item("decl", src, "")
                L.claim("decl", src, "", "ledger policy", DROPPED,
                        f"out of scope: {out_of_scope[t]} (docs/PLATFORM.md)",
                        DEVIATION)
                continue
            if t in policy.BORROWED_TYPES:
                L.item("decl", src, "")
                L.claim("decl", src, "", "ledger policy", DROPPED, policy.BORROWED_TYPES[t], BORROW)
                continue
            text = self.decls._read(t, name) if hasattr(self.decls, "_read") else self.decls.text(t, name)
            if t == "md6def":
                self._md6_items(src, text)
            elif t == "articulatedfigure":
                self._figure_items(src, text)
            elif t in ("soundevent", "animweb", "aifsmmanager"):
                L.item("decl" if t != "soundevent" else "sound.event", src, "")
            else:
                try:
                    root = parse(text)
                except DeclSyntaxError:
                    L.item("decl", src, "")
                    continue
                for path, value in leaves(root):
                    L.item("decl.field", src, path, _short(value))
                    why = policy.editor_only(t, path)
                    if why:
                        L.claim("decl.field", src, path, "ledger policy", DROPPED, f"Eternal's editor data: {why}",
                                DEVIATION)
                if t == "fx":
                    for item in self._fx_items(root):
                        L.item("fx.item", src, item)

    @staticmethod
    def _fx_items(root: Node) -> list[str]:
        events = root.find("edit", "editEvents")
        out = []
        for c in (events.children if events is not None and events.is_block else []):
            if c.key.startswith("item[") and c.is_block:
                out.append(f"{c.key} {c.scalar('name') or ''} {c.scalar('type') or c.scalar('fxType') or ''}".strip())
        return out

    def _md6_items(self, src: str, text: str) -> None:
        from mounts.doom_eternal.eternal.audit.events import parse_events

        try:
            events = parse_events(text)
        except Exception:                      # noqa: BLE001 - a text outside the md6 grammar is one decl item
            self.ledger.item("decl", src, "")
            return
        for clip, evs in events.items():
            for e in evs:
                self.ledger.item("md6.event", src, f"{clip}#{e['i']} {e['name']}@{e['frame']:g}",
                                 _short(" ".join(f"{k} {v}" for k, v in e["args"])))

    def _figure_items(self, src: str, text: str) -> None:
        from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq

        L = self.ledger
        try:
            root = parse_text(text)
        except Exception:                      # noqa: BLE001
            L.item("decl", src, "")
            return
        settings = root.find("settings")
        hkt = None
        for path, value in _af_leaves(settings):
            L.item("figure.setting", src, path, _short(value))
            if path == "havokragdoll":
                hkt = unq(value)
        if hkt:
            body = self._binary(hkt)
            if body is not None:
                from mounts.doom_eternal.eternal.read import ragdoll

                try:
                    rd = ragdoll.parse(body)
                except ragdoll.HktFormatError:
                    rd = None
                if rd is not None:
                    for b in rd.bodies:
                        L.item("figure.body", src, b.joint, b.name)
                    joint_of = {b.name: b.joint for b in rd.bodies}
                    for c in rd.constraints:
                        # 2016's figure names a constraint by the joint of its child body
                        L.item("figure.constraint", src, c.name, joint_of.get(c.child, c.child))

    def _binary(self, name: str) -> bytes | None:
        row = self.decls.asset(name)
        if not row or not row.get("body"):
            return None
        p = P.object_file(row["body"]["object"])
        return p.read_bytes() if p.is_file() else None

    # ------------------------------------------------------------ claims
    def inputs(self, generator_dirs: list[Path] = ()) -> dict:
        """What the conversion recorded that the folder does not hold: every tracked read and the decl generator's
        table and drops. The emit saves it in the ledger file, so the gate resolves the ledger again without
        converting again."""
        gens = []
        for d in generator_dirs:
            table, report = Path(d) / "conversion-table.json", Path(d) / "decls-report.json"
            gens.append({"table": json.loads(table.read_text(encoding="utf-8")) if table.is_file() else [],
                         "drops": (json.loads(report.read_text(encoding="utf-8")).get("not_expressible", {})
                                   .get("rows", []) if report.is_file() else [])})
        return {"observed": [[k, s, key, r, n] for (k, s, key, r), n in self.ledger.observed.items()],
                "generator": gens}

    def resolve(self, emitted: Mapping[tuple[str, str], str], scripts: Mapping[str, str] | None = None,
                generator: list[dict] = (), brain: dict | None = None, accept: list[dict] = (),
                graph_dir: Path | None = None, observed: list | None = None,
                joint_renames: Mapping[str, str] | None = None) -> Ledger:
        """``emitted``: the mod's decl texts by (2016 type folder, name below ``mods/<salt>/``); ``scripts``: the mod's
        script files by path below ``scripts/``; ``generator``: the decl generator's tables and drops (``inputs``);
        ``brain``: the demon's brain description; ``graph_dir``: a folder holding the brain's converted modules;
        ``observed``: the tracked reads of an earlier conversion (``inputs``), when this ledger did not track them."""
        if observed is not None:
            for k, s, key, r, n in observed:
                if r == "mounts.doom_eternal.eternal.rules.chassis.plan._scalars":
                    continue  # historical ledgers counted reference discovery as conversion
                self.ledger.observed[(k, s, key, r)] += n
        self._observed_text()
        self.ledger.apply_observed()
        for g in generator:
            self._generator(g, emitted)
        if brain:
            self._brain(brain, graph_dir)
        self._md6(emitted, {src: clips for g in generator for src, clips in g.get("animation_rates", {}).items()})
        self._figures(emitted, joint_renames)
        self._animation_fields(emitted)
        self._sounds(emitted)
        self._whole(emitted)
        self._fx_from_fields()
        self.ledger.accept(accept)
        return self.ledger

    def _observed_text(self) -> None:
        L = self.ledger
        texts = [(k, n) for k, n in L.observed.items() if k[0] == "decl.text"]
        for (kind, source, _key, rule), _n in texts:
            for kd in ("decl", "decl.field", "fx.item", "figure.setting"):
                L.claim_under(kd, source, "", rule, READ, "read as whole text (its fields are not tracked)", "text")
            del L.observed[(kind, source, _key, rule)]

    def _generator(self, gen: dict, emitted) -> None:
        """The decl generator's record: each table row a carry or a transform by its rule, each drop by its reason."""
        L = self.ledger
        for r in gen.get("table", []):
            src, key = r.get("eternal_decl") or "", r.get("eternal_key") or ""
            if not src:
                continue
            label = r.get("rule") or "copied"
            fate = CARRIED if label.startswith("copied") else TRANSFORMED
            rule = f"{GENERATOR}: {label}"
            if L.has("decl.field", src, key):
                L.claim("decl.field", src, key, rule, fate)
            else:
                L.claim_under("decl.field", src, key, rule, fate)
        from mounts.doom_eternal.eternal.rules.effects.status import DAZE_REASON

        for r in gen.get("drops", []):
            src = r.get("eternal_decl") or ""
            if not src:
                continue
            key = (r.get("key") or "").split(" (", 1)[0].strip()
            reason = r.get("reason") or "dropped"
            cat = policy.category(reason)
            if reason == DAZE_REASON and r.get("type") == "fx" and (particle := r.get("value")):
                # Only the particle named by this omitted action, and only if no other action carried it.
                if ("particle", particle) not in emitted:
                    L.claim_under("decl.field", "particle/" + particle, "", GENERATOR, DROPPED, reason, cat)
            if L.has("decl.field", src, key):
                L.claim("decl.field", src, key, GENERATOR, DROPPED, reason, cat)
            elif not L.claim_under("decl.field", src, key, GENERATOR, DROPPED, reason, cat) and not key:
                L.claim_under("decl", src, "", GENERATOR, DROPPED, reason, cat)

    # ------------------------------------------------------------ the brain
    def _brain(self, brain: dict, graph_dir: Path | None) -> None:
        for spec in brain.get("sources", []):
            mode, out = spec.get("mode"), spec.get("output", "")
            src = self._source_of(spec.get("candidates", []))
            if src is None:
                continue
            if mode == "fsm":
                if graph_dir is not None:
                    self._graph(src, Path(graph_dir), out[:-4] if out.endswith(".lua") else out)
                continue
            self._credit_carried(src, out, [""] if mode in ("raw", "tokens") else spec.get("keys", []))
        # The positioning decls the brain's positionings module carries by name (rules/brain/pack.py positioning_lua):
        # every one its graph names, the AI's own beside them. One a source row carries already keeps that row's credit.
        pos = brain.get("positionings")
        if pos and graph_dir is not None and (Path(graph_dir) / pos).is_file():
            from mounts.doom_eternal.eternal.rules.brain.pack import positioning_module_decls

            named = {self._source_of(spec.get("candidates", [])) for spec in brain.get("sources", [])}
            text = (Path(graph_dir) / pos).read_text(encoding="utf-8", errors="replace")
            for name in positioning_module_decls(text):
                src = self._source_of([f"aipositioningparms/{name}.decl"])
                if src is not None and src not in named:
                    self._credit_carried(src, pos, [""])

    def _credit_carried(self, src: str, out: str, keys: list[str]) -> None:
        """Each field of decl ``src`` under ``keys`` (``""`` for all) that the brain's module ``out`` carries: read
        when the library names it, else a gate drop with the reason. The brain carries a decl as its inherit chain
        resolves it (rules/brain/pack.py resolved_text, R-UC1), so a field an ancestor in the closure sets and no
        nearer decl of the chain overrides is carried too, and each ``inherit`` of the chain is the rule's input."""
        L = self.ledger
        fields = {}

        def of(s):
            if s not in fields:
                fields[s] = [e for e in L.items("decl.field") if e.source == s]
            return fields[s]

        chain, seen_src = [src], {src}
        folder = src.split("/", 1)[0]
        while True:
            parent = next((unquote(e.value or "") for e in of(chain[-1]) if e.key == "inherit"), "")
            nxt = self._source_of([f"{folder}/{parent}.decl"]) if parent else None
            if nxt is None or nxt in seen_src:
                break
            chain.append(nxt)
            seen_src.add(nxt)
        # every inherit of the chain, the last one's too: its parent outside the closure (Eternal's root decl of the
        # type) is read from the install by the brain pack (rules/brain/scripts.py ensure_decls)
        for s in chain:
            if any(e.key == "inherit" for e in of(s)):
                L.claim("decl.field", s, "inherit", f"brain.pack ({out}): read through its inherit chain", TRANSFORMED)
        for prefix in keys:
            nearer: set[str] = set()
            for s in chain:
                for e in [e for e in of(s) if e.key != "inherit" and e.key not in nearer and
                          (not prefix or e.key == prefix or e.key.startswith(prefix + "."))]:
                    if self.keys.reads(None, e.key):
                        L.claim("decl.field", s, e.key, f"brain library (carried in {out})", READ)
                    elif why := policy.unread_component(s, e.key, e.value):
                        L.claim("decl.field", s, e.key, f"brain.pack ({out})", DROPPED, why, DEVIATION)
                    else:
                        L.claim("decl.field", s, e.key, f"brain.pack ({out})", DROPPED,
                                f"carried into the brain's {out}, but no library code names '{_leaf(e.key)}'", GATE)
                nearer |= {e.key for e in of(s)}

    def _source_of(self, candidates: list[str]) -> str | None:
        for c in candidates:
            c = c[:-5] if c.endswith(".decl") else c
            t, _, name = c.partition("/")
            if (t.lower(), name) in self.decls.rows:
                return f"{t.lower()}/{name}"
        return None

    def _graph(self, src: str, graph_dir: Path, module: str) -> None:
        from mounts.doom_eternal.eternal.audit.brain import lua_exe

        L = self.ledger
        exe = lua_exe()
        if not exe or not (graph_dir / f"{module}.lua").is_file():
            return
        from mounts.sdk.local_paths import lua_env

        r = subprocess.run([exe, str(GRAPH_DUMP), str(graph_dir), module], capture_output=True, text=True, timeout=120,
                           env=lua_env())
        if r.returncode:
            raise RuntimeError("graph_dump.lua failed: " + r.stderr[-400:])
        g = json.loads(r.stdout)
        L.claim("decl", src, "", f"brain.fsm_lua ({module})", TRANSFORMED)
        graph_objects = []
        for s in g["states"]:
            name = f"{s['fsm']}/{s['name']}"
            graph_objects.append(("graph.state", name, s["class"], s["disabled"], s["params"], f"state {name}"))
        for l in g["links"]:
            name = f"{l['pos']} {l['name']}"
            graph_objects.append(("graph.link", name, l["class"], l["disabled"], l["params"], f"link {name}"))
        for o in g["objects"]:
            graph_objects.append(("graph.object", f"{o['owner']} :: {o['path']}", o["class"], False, o["params"], o["owner"]))
        # Two snippets in the same state can set the same parameter differently on entry and exit.
        counts = Counter((owner, cls, path) for _, _, cls, _, params, owner in graph_objects
                         for path, _ in _param_leaves(params))
        for kind, key, cls, disabled, params, owner in graph_objects:
            self._graph_object(kind, src, key, cls, disabled, params, owner, counts)

    def _graph_object(self, kind: str, src: str, key: str, cls: str, disabled: bool, params, owner: str,
                      counts: Counter) -> None:
        L = self.ledger
        L.item(kind, src, key, cls)
        if disabled:
            L.claim(kind, src, key, "brain.fsm_lua", DROPPED, "switched off in Eternal (DEBUGFLAG_DISABLED_*): "
                    "the evaluator skips it as Eternal does", DEVIATION)
        elif self.keys.implemented(cls):
            L.claim(kind, src, key, f"eternal_classes.lua {cls}", READ)
        for path, value in _param_leaves(params):
            identity = key if kind == "graph.object" and counts[owner, cls, path] > 1 else owner
            pkey = f"{identity} :: {cls}.{path}"
            L.item("graph.param", src, pkey, _short(str(value)))
            if disabled:
                L.claim("graph.param", src, pkey, "brain.fsm_lua", DROPPED, "its state or link is switched off in Eternal",
                        DEVIATION)
            elif self.keys.reads(cls, path):
                L.claim("graph.param", src, pkey, f"brain library ({cls})", READ)

    # ------------------------------------------------------------ the emitted mod
    def _known_wound_names(self, emitted: Mapping[tuple[str, str], str], model: str) -> set[str] | None:
        """Recheck the converter's absent-name decision against both sides of the port."""
        from mounts.doom_eternal.eternal.rules.gore.graph import model_wounds
        from mounts.doom_eternal.eternal.rules.model.kits import skin_prefix

        # An assembled pack can carry the same wound name on another body.
        # Only graphs bound to this model can receive its frame command.
        # The converter flattens a model lineage. The intermediate MD6
        # may never be named by an entity, yet its clips run on the actor
        # with that exact cooked mesh. Never take a sibling skin's wounds.
        def body(name):
            text = emitted.get(("md6def", name)) or ""
            match = re.search(r'\bmesh\s+"([^"]+)"', text)
            return match[1] if match else None

        bound, same_body = set(), set()
        target = body(model)
        for (kind, _), text in emitted.items():
            if kind != "entitydef" or not text or "goreGraph" not in text:
                continue
            entity = parse(text)
            mesh = unquote(entity.scalar("edit", "renderModelInfo", "model") or "")
            graph = unquote(entity.scalar("edit", "goreComponent", "goreGraph") or "")
            name = re.sub(r"^mods/[^/]+/", "", mesh)
            if graph and (name == model or target and target == body(name)):
                (bound if name == model else same_body).add(re.sub(r"^mods/[^/]+/", "", graph))
        if not bound:
            bound = same_body
        graphs = {name: text for (kind, name), text in emitted.items() if kind == "goregraph" and text}
        if bound - graphs.keys():
            return None
        containers = [(t, n) for t, n in self.decls.rows if t == "gorecontainer"]
        if not graphs or not containers:
            return None
        known = {name for key in (bound or graphs) for name in re.findall(r'\bname\s*=\s*"([^"]+)"', graphs[key])}
        trees = []
        for t, n in containers:
            text = self.decls._read(t, n) if hasattr(self.decls, "_read") else self.decls.text(t, n)
            trees.append(parse(text))
        # The installed entity references the baked skin. The inventory
        # names the same model by its original, unscoped source path.
        return known | model_wounds(trees, model.removeprefix(skin_prefix(self.demon)))

    def _md6(self, emitted: Mapping[tuple[str, str], str], clocks=None) -> None:
        from mounts.doom_eternal.eternal.audit.events import match_clip, parse_events
        from mounts.doom_eternal.eternal.rules.animation import md6def as MD
        from mounts.doom_eternal.eternal.rules.animation.playback import RATES
        from mounts.doom_eternal.eternal.rules.effects.status import DAZE_REASON, daze_rows
        from mounts.doom_eternal.eternal.rules.model.kits import skin_prefix

        L = self.ledger
        by_src: dict[str, list] = {}
        for e in L.items("md6.event"):
            by_src.setdefault(e.source, []).append(e)
        clips = {a["name"].lower() for a in self.decls.assets if a.get("family") == "anim"}
        clip_frames = {a["name"].lower(): int(a["verify"]["frames"]) for a in self.decls.assets
                       if a.get("family") == "anim" and isinstance((a.get("verify") or {}).get("frames"), (int, float))}
        for src, rows in by_src.items():
            t, name = self.sources[src]
            out_name = name[len("md6def/"):] if name.startswith("md6def/") else name
            variant = skin_prefix(self.demon) + out_name
            if ("md6def", variant) in emitted:
                out_name = variant
            text = emitted.get(("md6def", out_name))
            if text is None:
                # a model the port does not carry (another skin, the player's own): one line for the md6Def, not one
                # per row
                for e in rows:
                    del L.entries[(e.kind, e.source, e.key)]
                L.item("decl", src, "", f"{len(rows)} frame command rows")
                L.claim("decl", src, "", "animation layer", DROPPED, "the md6Def is not carried", GATE)
                continue
            known_wounds = (self._known_wound_names(emitted, out_name)
                            if any("ae_goreEnableByName@" in r.key for r in rows) else None)
            norm = _Norm(text)
            skin = "md6/" + skin_prefix(self.demon)
            emit = {norm.clip(k).replace(skin, "md6/", 1): v for k, v in parse_events(text).items()}
            source = parse_events(self.decls._read(t, name) if hasattr(self.decls, "_read") else self.decls.text(t, name))
            for clip, evs in source.items():
                clock = (clocks or {}).get(src, {}).get(clip)
                projected = [dict(s, frame=f) for s, f in zip(evs, clock["frames"], strict=True)] if clock else evs
                written = emit.get(clip, [])
                indicators = daze_rows(
                    (s["name"], [v for _, v in s["args"]]) if not s["disabled"] else ("", []) for s in evs)
                res = match_clip(projected, written, norm)
                for s, r in zip(evs, res):
                    key = f"{clip}#{s['i']} {s['name']}@{s['frame']:g}"
                    status = r["status"]
                    rule = "animation layer (md6def.convert_events)"
                    if clock and s["name"] in RATES and not s["disabled"]:
                        L.claim("md6.event", src, key, "animation.playback: baked into clip and event times", TRANSFORMED)
                    elif s["name"] in {"ae_holsterInventoryItem", "ae_hideInventory"} and self._slot_commands(
                            projected[s["i"]], written):
                        L.claim("md6.event", src, key, "animation layer: native attachment slots", TRANSFORMED)
                    elif status == "same":
                        e = r["emitted"]
                        L.claim("md6.event", src, key, rule, CARRIED if e["name"] == s["name"] and not clock
                                and e["frame"] == s["frame"] else TRANSFORMED)
                    elif status == "changed":
                        L.claim("md6.event", src, key, rule, TRANSFORMED)
                    elif status == "hook":
                        msg = r["emitted"]["args"][0][1] if r["emitted"]["args"] else ""
                        hook = _hook_name(msg)
                        # the library dispatches a hook by its name, or by the Eternal command it stands for
                        if hook and (hook in self.keys.shared or "ae_" + hook in self.keys.shared):
                            L.claim("md6.event", src, key, f"script hook '{msg}'", TRANSFORMED)
                        else:
                            L.claim("md6.event", src, key, rule, DROPPED,
                                    f"written as the script hook '{msg}', which no library code reads", GATE)
                    elif s["name"] == MD.RAGDOLL_START and any(
                            e["name"] == MD.AF_START and e["row"] == s["row"] and abs(e["frame"] - s["frame"]) <= 1.5
                            for e in emit.get(clip, [])):
                        L.claim("md6.event", src, key, f"{rule}: a body's ragdoll start is {MD.AF_START} (R-TY7)",
                                TRANSFORMED)
                    elif s["i"] in indicators:
                        L.claim("md6.event", src, key, rule, DROPPED, DAZE_REASON, BORROW)
                    elif s["disabled"]:
                        L.claim("md6.event", src, key, rule, DROPPED, "switched off in Eternal", DEVIATION)
                    elif (clip.lower() in clip_frames and s["frame"] >= clip_frames[clip.lower()]
                          and s["name"] not in MD.PAST_EOF_CLAMP_COMMANDS):
                        L.claim("md6.event", src, key, rule, DROPPED,
                                f"past clip end (frame {s['frame']:g} >= {clip_frames[clip.lower()]} frames) and not a "
                                "sentinel command (md6def.PAST_EOF_CLAMP_COMMANDS)", DEVIATION)
                    elif any(e["name"] == MD.AF_START and e["frame"] < round(s["frame"]) for e in emit.get(clip, [])):
                        L.claim("md6.event", src, key, rule, DROPPED, "after the body's ragdoll start, where 2016 stops "
                                "a body's clip (md6def._ragdoll_last, R-LV8): its end is the entity's timer", DEVIATION)
                    elif (s["name"].startswith("ae_sound") and self.silent_events
                          and any(str(v).strip('"').rsplit("/", 1)[-1].lower() in self.silent_events
                                  for _k, v in s["args"])):
                        L.claim("md6.event", src, key, rule, DROPPED, "plays a sound event Eternal's own sound "
                                "metadata lacks: it plays nothing in Eternal, and the row is not written", DEVIATION)
                    elif s["name"] in MD.BORROWED_FROM_2016:
                        L.claim("md6.event", src, key, rule, DROPPED, MD.BORROWED_FROM_2016[s["name"]], BORROW)
                    elif any(MD.enum_unknown(str(k), str(v)) for k, v in s["args"]):
                        L.claim("md6.event", src, key, rule, DROPPED, "an enum argument names only values 2016's "
                                "enum lacks: the row would do nothing in 2016 but warn (md6def.enum_unknown)", DEVIATION)
                    elif (s["name"] == "ae_goreEnableByName" and known_wounds is not None
                          and (wound := dict(s["args"]).get("string")) and wound not in known_wounds):
                        L.claim("md6.event", src, key, "gore._check_wound_commands", DROPPED,
                                "no such wound on this source model or in output graphs", DEVIATION)
                    elif s["name"] == "ae_throwProjectile" and ("projectile", "") in s["args"]:
                        L.claim("md6.event", src, key, rule, DROPPED,
                                "empty projectile decl on the source throw, no projectile to launch", DEVIATION)
                    elif MD.empty_trace_damage(s["name"], s["args"]):
                        L.claim("md6.event", src, key, rule, DROPPED,
                                "empty damage decl: 2016 rejects the sphere trace before it starts", DEVIATION)
                    elif s["name"] == "ae_voiceOver" and all(v in ("", None) for _k, v in s["args"]):
                        L.claim("md6.event", src, key, rule, DROPPED, "an empty voice-over row (plays nothing in Eternal)",
                                DEVIATION)
                    elif clip.lower() not in clips:
                        L.claim("md6.event", src, key, rule, DROPPED, "not the demon's clip: the md6Def is shared with "
                                "other demons or the player, and this clip is not in the demon's closure", DEVIATION)
                    elif clip not in emit:
                        L.claim("md6.event", src, key, rule, DROPPED, "its clip's rows are not in the emitted md6Def",
                                GATE)
                    else:
                        L.claim("md6.event", src, key, rule, DROPPED, "the animation layer wrote no row for it", GATE)

    def _slot_commands(self, event, written):
        from mounts.doom_eternal.eternal.rules.animation.md6def import inventory_slots

        package = self.package_dir / "package.json"
        if not package.is_file() or event["disabled"]:
            return False
        actor = json.loads(package.read_text(encoding="utf-8"))["source"].get("entity")
        slots = inventory_slots(lambda k, n: self.decls.tree(k, n) if self.decls.has(k, n) else None, actor)
        if event["name"] == "ae_holsterInventoryItem":
            pair = slots.get(int(event["args"][0][1]))
            command, tags = "ae_holsterItem", {pair[0]} if pair else set()
        else:
            command, tags = "ae_hideAttachment", {hip for _, hip in slots.values()}
        found = {e["args"][0][1] for e in written if e["name"] == command and e["args"]
                 and e["row"] == event["row"] and abs(e["frame"] - event["frame"]) <= .5001}
        return bool(tags) and tags == found

    def _figure_target(self, name: str) -> str:
        """Follow only the entity's own inherited AF to its skeleton-checked output."""
        from mounts.sdk.core.decl.inherit import resolved
        from mounts.doom_eternal.eternal.read.gore import EternalGore
        from mounts.doom_eternal.eternal.rules.gore.build import figures

        package = self.package_dir / "package.json"
        if not package.is_file():
            return name
        actor = json.loads(package.read_text(encoding="utf-8"))["source"].get("entity")
        if not actor or not self.decls.has("entitydef", actor):
            return name
        entity = resolved(lambda k, n: self.decls.tree(k, n) if self.decls.has(k, n) else None, "entitydef", actor)
        edit = entity.get("edit") or entity
        if unquote(edit.scalar("afProperties", "articulatedFigure") or "") != name:
            return name
        g = EternalGore(self.decls.inventory_path)
        if not g.figures.get(name, {}).get("inherited"):
            return name
        return next(key for key, (_, _, _, src) in figures(g, name, "").items() if src == name)

    def _figures(self, emitted: Mapping[tuple[str, str], str], joint_renames=None) -> None:
        from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq
        from mounts.doom_eternal.eternal.rules.gore.ragdoll import override_joint_mod
        from mounts.doom_eternal.eternal.rules.model.kits import skin_prefix

        L = self.ledger
        rule = "gore.ragdoll.build_af"
        # The leg stage rewrites whole joint names in every figure. Require
        # each renamed joint and constraint in the emitted figure itself.
        renamed = {old.lower(): new.lower() for old, new in (joint_renames or {}).items()}

        def joint(name):
            key = (name or "").lower()
            return renamed.get(key, key)

        for src in sorted({e.source for e in L.items() if e.kind.startswith("figure.")}):
            _t, name = self.sources[src]
            name = self._figure_target(name)
            text = emitted.get(("articulatedfigure", skin_prefix(self.demon) + name))
            if text is None:
                text = emitted.get(("articulatedfigure", name))
            if text is None:
                for kind in ("figure.setting", "figure.body", "figure.constraint"):
                    L.claim_under(kind, src, "", rule, DROPPED, "the figure is not carried", GATE)
                continue
            root = parse_text(text)
            settings = dict(_af_leaves(root.find("settings")))
            joints, constraints = set(), set()
            mods = []
            for c in root.children:
                head = c.head if hasattr(c, "head") else [c.key]
                if c.key == "body":
                    mod = c.find("mod")
                    mods.append(unq(" ".join(mod.head[1:])).lower() if mod is not None else None)
                    j = c.find("joint")
                    if j is not None:
                        joints.add(unq(" ".join(j.head[1:])).lower())
                elif len(head) > 1 and c.key in ("ballAndSocketJoint", "universalJoint", "hinge", "fixed", "slider",
                                                 "spring", "twistJoint"):
                    constraints.add(unq(head[1]).lower())
            fields = [e for e in L.items("figure.setting") if e.source == src]
            override = override_joint_mod({e.key: e.value for e in fields})
            expected = {joint(e.key) for e in L.items("figure.body") if e.source == src}
            applied = override and mods and expected <= joints and all(m == override for m in mods)
            for e in fields:
                if e.key in settings:
                    L.claim("figure.setting", src, e.key, rule, CARRIED if settings[e.key] == e.value else TRANSFORMED)
                elif applied and e.key in ("doOverrideJointMods", "overrideJointMod"):
                    L.claim("figure.setting", src, e.key, f"{rule}: mod {override} on every body", TRANSFORMED)
                elif e.key in ("havokragdoll",):
                    L.claim("figure.setting", src, e.key, rule, TRANSFORMED)    # its bodies are the figure's bodies
            for e in list(L.items("figure.body")):
                if e.source == src and joint(e.key) in joints:
                    L.claim("figure.body", src, e.key, f"{rule} (capsule -> box)", TRANSFORMED)
            for e in list(L.items("figure.constraint")):
                if e.source == src and joint(e.value) in constraints:
                    L.claim("figure.constraint", src, e.key, rule, TRANSFORMED)

    def _animation_fields(self, emitted):
        """Check the animation layer's separate writers against the decls in the pack."""
        from mounts.doom_eternal.eternal.rules.animation.table import load_table
        from mounts.doom_eternal.eternal.rules.animation.voiceover import eternal_to_2016
        from mounts.doom_eternal.eternal.rules.model.kits import skin_prefix

        # The layer writes the package's chosen output stems. A source such
        # as twitchpain/<folder>/<name> can have a different basename.
        targets = {}
        recipe = self.package_dir / "emit.json"
        if recipe.is_file():
            table_path = json.loads(recipe.read_text(encoding="utf-8")).get("animlayer_table")
            if table_path:
                table = load_table(table_path, self.demon)
                stem = table["decl_stem"]
                for field in ("pain_graph", "twitch_pain", "voiceover"):
                    source = table.get(field)
                    if source:
                        target = table.get("voiceover_stem", stem) if field == "voiceover" else stem
                        targets[source.lower()] = target.lower()

        groups = {}
        for e in self.ledger.items("decl.field"):
            t, _, name = e.source.partition("/")
            if t in ("aivoiceover", "twitchpain", "aipaingraph"):
                groups.setdefault((t, name), {})[e.key] = e.value
        for (t, name), fields in groups.items():
            out = targets.get(t + "/" + name, name.removeprefix(t + "/"))
            text = emitted.get((t, out))
            if not text:
                continue
            target = parse(text)
            norm = _Norm(text, skin_prefix(self.demon))
            for path, value in fields.items():
                if t == "aivoiceover":
                    m = re.fullmatch(r"edit.categories.ptr.ptr\[(\d+)\].soundEvent", path)
                    if not m:
                        continue
                    index = eternal_to_2016(int(m[1]))
                    found = target.scalar("edit", "categories", "ptr", f"ptr[{index}]", "soundShader")
                    matches = found and norm.norm(unquote(found)) == unquote(value).lower()
                elif t == "twitchpain":
                    found = target.scalar(*path.split("."))
                    matches = found is not None and found == value
                else:
                    matches = _pain_field(target, fields, path, value, norm)
                if matches:
                    self.ledger.claim("decl.field", t + "/" + name, path, "animation layer: " + t,
                                      CARRIED if t == "twitchpain" else TRANSFORMED)

    def _sounds(self, emitted: Mapping[tuple[str, str], str]) -> None:
        L = self.ledger
        bank = {n.rsplit("/", 1)[-1].lower() for (t, n) in emitted if t == "sound"}
        named = set()
        for (t, n), text in emitted.items():
            named.update(m.lower() for m in re.findall(r"play_[A-Za-z0-9_]+|stop_[A-Za-z0-9_]+", text))
        for e in list(L.items("sound.event")):
            event = e.source.split("/", 1)[1].lower()
            if any(b == event or b.endswith("_" + event) or (b.startswith(event + "_") and len(b) == len(event) + 9)
                   for b in bank):
                L.claim("sound.event", e.source, "", "sound port (the bank's decls)", TRANSFORMED)
            elif any(n == event or n.endswith(event) or (n.startswith(event + "_") and len(n) == len(event) + 9)
                     for n in named):
                L.claim("sound.event", e.source, "", "sound port", DROPPED, "named by a carried decl or clip, "
                        "but the bank carries no decl for it", GATE)
            else:
                L.claim("sound.event", e.source, "", "sound port", DROPPED,
                        "nothing the port carries plays it (the closure reached it through a decl that is not carried)",
                        DEVIATION)

    def _whole(self, emitted: Mapping[tuple[str, str], str]) -> None:
        from mounts.doom_eternal.eternal.rules.model.kits import skin_prefix

        L = self.ledger
        prefix = skin_prefix(self.demon)
        # Another skin can carry its own graph under the same basename.
        # Only the selected skin contributes its scoped declarations.
        names = {n.lower() for (_t, n) in emitted if not n.startswith("skins/")}
        bound = {(kind, n.rsplit("/", 1)[-1].lower()) for kind, n in emitted if n.startswith(prefix)}
        tails = {n.lower().rsplit("/", 1)[-1] for n in names}
        for e in list(L.items("decl")):
            if any(c.fate != DROPPED for c in e.claims) or any(c.category in (BORROW, DEVIATION) for c in e.claims):
                continue
            _t, name = self.sources.get(e.source, ("", e.source))
            low = name.lower()
            tail = low.rsplit("/", 1)[-1]
            if low in names or (_t in ("animweb", "aifsmmanager") and (tail in tails or (_t, tail) in bound)):
                L.claim("decl", e.source, "", "emit (the whole decl, by name)", TRANSFORMED)

    def _fx_from_fields(self) -> None:
        """An fx item is handled when a rule carried or read any of its fields; dropped when every field was dropped
        on purpose; else unhandled with what was done to its fields."""
        L = self.ledger
        rows = {(r["source"], r["key"]): r for r in L.rows() if r["kind"] == "decl.field"}
        for e in list(L.items("fx.item")):
            item = e.key.split(" ", 1)[0]
            prefix = f"edit.editEvents.{item}"
            mine = [r for (s, k), r in rows.items() if s == e.source and (k == prefix or k.startswith(prefix + "."))]
            handled = [r for r in mine if r["fate"] in (CARRIED, TRANSFORMED, READ)]
            if handled:
                fate = TRANSFORMED if any(r["fate"] == TRANSFORMED for r in handled) else CARRIED
                L.claim("fx.item", e.source, e.key, "fx conversion (its fields)", fate)
                continue
            drops = [r for r in mine if r["fate"] == DROPPED]
            if mine and len(drops) == len(mine):
                L.claim("fx.item", e.source, e.key, drops[0]["rules"][0] if drops[0]["rules"] else GENERATOR, DROPPED,
                        drops[0]["why"], drops[0]["category"] or DEVIATION)


def _pain_field(target, fields, path, value, norm):
    """2016 groups pain links by starting node. Match named owners, never global value hits."""
    root = target.find("edit", "subGraphs")
    if not root:
        return False
    if path == "edit.subGraphs.num":
        return str(len(root.children)) == value
    if path.startswith("edit.links."):
        links = [link for sg in root.children if sg.get("links")
                 for group in sg.get("links").children for link in group.children]
        if path == "edit.links.num":
            return str(len(links)) == value
        prefix, _, key = path.partition(".object.")
        for link in links:
            if link.scalar("object", "object", "name") == fields.get(prefix + ".object.name"):
                return key in ("name", "startNode", "endNode") and (
                    link.scalar(key) if key != "name" else link.scalar("object", "object", "name")) == value
        return False
    prefix, _, key = path.partition(".object.")
    sg = next((g for g in root.children if g.scalar("object", "object", "name") == fields.get(prefix + ".object.name")), None)
    if not sg:
        return False
    if key == "nodes.num":
        return sg.get("nodes") and str(len(sg.get("nodes").children)) == value
    if not key.startswith("nodes.item["):
        return sg.scalar("object", "object", *key.split(".")) == value
    owner, _, leaf = key.partition(".object.")
    node_name = fields.get(prefix + ".object." + owner + ".object.name")
    if not sg.get("nodes") or not node_name:
        return False
    node = next((n.find("object", "object") for n in sg.get("nodes").children
                 if n.scalar("object", "object", "name") == node_name), None)
    if not node:
        return False
    result = node.scalar(*leaf.split("."))
    if result and leaf.endswith(".webNode"):
        return norm.norm(unquote(result)) == unquote(value).removeprefix("animweb/")
    return result is not None and result == value


class _Norm:
    """The audit's name normaliser for an emitted md6Def (``mods/<salt>/``, ``<salt>_``, and ``_<salt>`` stripped)."""

    def __init__(self, text: str, skin: str = ""):
        self.skin = skin
        match = re.search(r"\bmods/([a-z0-9]{8})/", text)
        self.salt = match[1] if match else None

    def clip(self, path: str) -> str:
        # A clip keeps its entire source basename. Only its namespace changes.
        return re.sub(rf"^(md6/)?mods/{self.salt}/", r"\1", path) if self.salt else path

    def norm(self, s: str) -> str:
        if not self.salt:
            return s
        if self.skin:
            s = s.replace(f"mods/{self.salt}/{self.skin}", f"mods/{self.salt}/")
        s = re.sub(rf"((?<=\W)|^)(md6/)?mods/{self.salt}/", lambda m: m.group(2) or "", s)
        s = re.sub(rf"((?<=[/\"])|^){self.salt}_", "", s)
        return re.sub(rf"_{self.salt}(?=([\"./\s]|$))", "", s)


def _hook_name(msg: str) -> str:
    """The name a script hook string is dispatched by: ``eternal:<name>:...`` -> ``<name>``, ``<name>:...`` ->
    ``<name>``."""
    parts = msg.split(":")
    if parts and parts[0] == "eternal" and len(parts) > 1:
        return parts[1]
    return parts[0] if parts else ""


def _leaf(key: str) -> str:
    from mounts.doom_eternal.eternal.ledger.luakeys import leaf

    return leaf(key)


def _af_leaves(node, prefix: str = ""):
    """(dotted key, value) of an articulated figure's ``settings`` block (the bare ``key value`` grammar)."""
    if node is None:
        return
    for c in node.children:
        key = f"{prefix}.{c.key}" if prefix else c.key
        if c.children:
            yield from _af_leaves(c, key)
        else:
            yield key, " ".join(c.head[1:])


def _param_leaves(params, prefix: str = ""):
    if isinstance(params, dict):
        if "@class" in params and len(params) == 1:
            return
        for k, v in params.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, (dict, list)) and not (isinstance(v, dict) and set(v) == {"value"}):
                yield from _param_leaves(v, p)
            else:
                yield p, v["value"] if isinstance(v, dict) else v
    elif isinstance(params, list):
        for i, v in enumerate(params):
            yield from _param_leaves(v, f"{prefix}.{i + 1}" if prefix else str(i + 1))


# ---------------------------------------------------------------- the emitted texts
def served_files(files: Mapping[str, object]) -> dict:
    """What the mod folder serves for an emitter: its own carried files and, for a member of a pack (its files a
    ``LayeredFiles`` over the pack's), every file the earlier members carry. A path an earlier member wrote with the
    same bytes is stored once (doomforge.eternal.emit.pack) and is this member's too, so its ledger reads it as the
    gate reads the whole folder (emitted_from_mod). R-SK1: the pack's second member's sound events whose decls the
    first stored were reported unhandled."""
    served = dict(getattr(files, "base", None) or {})
    served.update(dict.items(files) if isinstance(files, dict) else files.items())   # a member's own over the pack's
    return served


def emitted_from_files(files: Mapping[str, object], salt: str) -> tuple[dict, dict]:
    """(decl texts by (type, name below mods/<salt>/), scripts by path below scripts/) from what the folder serves for
    an emitter (served_files)."""
    decls, scripts = {}, {}
    pre = f"mods/{salt}/"
    for c in served_files(files).values():
        path = c.path
        m = re.fullmatch(r"generated/decls/([^/]+)/(.+)\.decl", path)
        if m and m.group(2).lower().startswith(pre):
            decls[(m.group(1).lower(), m.group(2)[len(pre):])] = c.body.decode("utf-8", "replace")
        elif path.startswith(pre + "scripts/"):
            scripts[path[len(pre + "scripts/"):]] = c.body.decode("utf-8", "replace")
    return decls, scripts


def emitted_from_mod(folder: Path) -> tuple[dict, dict, str]:
    """The same from an emitted mod folder (either layout), and its salt."""
    from mounts.doom_eternal.eternal.audit.core import Mod

    mod = Mod(Path(folder))
    pre = f"mods/{mod.salt}/"
    decls = {}
    for t, refs in mod.decl_dirs().items():
        for r in refs:
            if r.lower().startswith(pre):
                decls[(t.lower(), r[len(pre):])] = mod.text_of(t, r) or ""
    scripts = {}
    for req in mod.files():
        if req.startswith(pre + "scripts/") and req.endswith(".lua"):
            scripts[req[len(pre + "scripts/"):]] = (mod.view.text(req) or "")
    return decls, scripts, mod.salt


def acceptances(package_dir: Path) -> list[dict]:
    """The package's acceptances of unhandled items: ``doomforge/demons/<demon>/ledger.json`` ``accept`` rows
    (``kind``, ``source``, ``key`` fnmatch patterns and a ``reason``, else the file's own; doomforge.core.ledger.Accept)."""
    f = Path(package_dir) / "ledger.json"
    if not f.is_file():
        return []
    data = json.loads(f.read_text(encoding="utf-8"))
    return [dict(r, reason=r.get("reason") or r.get("why") or data.get("reason", "")) for r in data.get("accept", [])]


def write_scripts(scripts: Mapping[str, str], folder: Path) -> Path:
    """The mod's ``scripts/lib`` modules written to ``folder`` (for the Lua dumps); returns the lib folder."""
    lib = Path(folder)
    lib.mkdir(parents=True, exist_ok=True)
    for rel, text in scripts.items():
        if rel.startswith("lib/"):
            (lib / rel[4:]).write_text(text, encoding="utf-8")
    return lib


__all__ = ["EternalLedger", "served_files", "emitted_from_files", "emitted_from_mod", "write_scripts", "acceptances", "STRUCTURED"]
