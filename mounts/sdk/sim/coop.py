"""Read the authored co-op surface once for both the static and Lua gates.

An absent serializedState supplies no evidence of the native class's policy.
For simulation we conservatively exercise that entity as a replicated object.
Explicit local-only intent may never be used to justify a wire reference.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from mounts.sdk.core import paths
from mounts.sdk.core.decl import decltext
from mounts.sdk.doom2016.modfolder import modjson, module_sources
from mounts.sdk.doom2016.modfolder.weapon import weapon_contract
from mounts.sdk.local_paths import lua_env
from .runner import SimReport, _run, mod_entry_scripts
from . import coop_fidelity


@dataclass
class Contract:
    rows: list[tuple] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    inventory: dict = field(default_factory=dict)

    def add(self, *row):
        if any(re.search(r"[\r\n\t\x00]", str(v)) for v in row):
            raise ValueError("Invalid control character in co-op input")
        self.rows.append(row)

    def fail(self, kind: str, file: str, why: str):
        self.findings.append(dict(kind="coop." + kind, file=file, message=why))

    def stream(self):
        # Data only, never executable Lua. Large rooms exceed Windows command-line limits.
        return "".join("\t".join(map(str, row)) + "\n" for row in self.rows)


def _module(plan: Contract, root: Path, path: Path, meta: dict):
    name = path.relative_to(root).as_posix()
    recipe = meta.get("module_sources", {}).get("modules", {}).get(path.stem)
    if recipe and not module_sources.materialized(root, path.stem, recipe):
        from hashlib import sha256

        key = recipe["files"][name]["sha256"]
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("Invalid map module derivative digest")
        path = paths.shared_cache() / "module-derivatives" / key
        if sha256(path.read_bytes()).hexdigest() != key:
            raise ValueError("Wrong map module derivative")
    module = decltext.parse(path.read_text(encoding="utf-8-sig")).find("edit", "module")
    if module is None or (entities := module.get("entities")) is None:
        raise ValueError("Missing module.entities")
    count = int(entities.scalar("num"))
    if count < 0 or len(entities.children) != count + 1:
        raise ValueError("Module entity count differs from its ordered records")
    bounds = [float(module.scalar("bounds", "b", f"b[{i}]", axis, default=str(1024 if i else -1024)))
              for i in (0, 1) for axis in "xyz"]
    plan.add("room", Path(name).stem, *bounds)
    seen = set()
    for i in range(count):
        row = entities.get(f"item[{i}]")
        if row is None:
            raise ValueError(f"Missing entity item[{i}]")
        uid = int(row.scalar("uniqueId"))
        if uid in seen:
            raise ValueError(f"Duplicate module entity uniqueId {uid}")
        seen.add(uid)
        text = json.loads(row.scalar("text"))
        obj = decltext.parse(text)
        base = decltext.unquote(obj.scalar("inherit")) or decltext.unquote(obj.scalar("class"))
        if not base:
            raise ValueError(f"Missing class or inherit for entity item[{i}]")
        if re.search(r'\b(?:serverOnly|clientOnly)\s*=\s*(?:true|1)\b', text):
            plan.fail("map_spawn", name, f"Peer-dependent allocation at item[{i}]")
        xyz = [float(obj.scalar("edit", "spawnPosition", axis, default="0")) for axis in "xyz"]
        plan.add("placed", uid, decltext.unquote(row.scalar("name")) or "", base, *xyz,
                 int("CLIPMODEL_CUSTOM" in text), int("synchronized = true" in text))


# idEntity +0xb4c. Only ESS_SEND sets bit 24 for automatic registration.
# A received forced id follows a different path. Do not infer that the
# presence of a serializer virtual grants an object a networked id.
_STATES = ("ESS_NETWORK_SYNCED", "ESS_WAITING_TO_SYNC", "ESS_SEND", "ESS_CLIENT_PREDICTED", "ESS_NEVER_SEND")
_STATE = re.compile(r'\bserializedState\s*=\s*"?(\w+)')
_GAMEPLAY = re.compile(r"id(?:AI2|Player|Weapon\w*|Projectile\w*)$")
_ATTR = re.compile(r'\b(class|inherit)\s*=\s*"([^"]+)"')
_LINK = re.compile(r'\b(\w+)\s*=\s*"entities/([^"]+)"')


def _entities(plan: Contract, root: Path):
    entities = {}
    for folder in ("entities", "decls/entitydef", "native/generated/decls/entitydef"):
        for path in sorted((root / folder).rglob("*.decl")):
            name = path.relative_to(root / folder).with_suffix("").as_posix()
            rel = path.relative_to(root).as_posix()
            text = re.sub(r'//[^\n]*|/\*.*?\*/', "", path.read_text(encoding="utf-8-sig", errors="replace"), flags=re.S)
            attrs = dict(_ATTR.findall(text))
            if re.search(r'\b(?:networkSerialize|networkSync)\s*=', text):
                plan.fail("serialization", rel, "Unknown network flag. Use a native class with the required policy")
            flags = set()
            for value in _STATE.findall(text):
                if value not in _STATES and value not in ("0", "1", "2", "3", "4"):
                    plan.fail("serialization", rel, f"Unknown serializedState {value}")
                flags.add(value in ("ESS_SEND", "2"))
            if len(flags) > 1:
                plan.fail("serialization", rel, "Conflicting local and serialized entity settings")
            if name in entities:
                plan.fail("identity", rel, f"Duplicate entity identity {name}")
            entities[name] = rel, attrs, next(iter(flags), None), _LINK.findall(text)
            if re.search(r'\btype\s+weapon\b', text):
                plan.add("weapon", name, 0)
    local = set()
    for name, (rel, _, _, _) in entities.items():
        current, seen, kind, serialized = name, set(), "", None
        while current in entities:
            if current in seen:
                plan.fail("identity", rel, f"Cyclic inheritance at {current}")
                break
            seen.add(current)
            _, attrs, policy, _ = entities[current]
            kind = kind or attrs.get("class")
            if serialized is None:
                serialized = policy
            base = attrs.get("inherit", "")
            if not base.startswith("entities/"):
                if not kind and base.startswith("ai/") and "/attachments/" not in base:
                    kind = "idAI2"
                break
            current = base[9:]
        kind = kind or "idEntity"
        if serialized is False:
            local.add(name)
            if _GAMEPLAY.fullmatch(kind):
                plan.fail("serialization", rel, f"{kind} marked local-only")
        plan.add("entity", name, kind, int(serialized is not False))
    for name, (rel, _, _, links) in entities.items():
        for key, target in links:
            if key != "inherit" and target in local and name not in local:
                plan.fail("local_reference", rel, f"{key} refers to local-only entities/{target}")


def _catalog(plan: Contract, sdk: Path | None):
    """Use the same server-only call list as the product, including its exceptions."""
    directory = sdk or Path(lua_env()["SNAPMAP_SDK_LUA"])
    catalog = sorted((directory.parent / "api").glob("*/*.json"))
    if not catalog:
        raise ValueError("Missing product src/sdk/api authority catalog beside SDK Lua")
    for path in catalog:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        for api in data.get("api", []):
            if api.get("realm") == "server" and not api.get("client_callable"):
                plan.add("server", api["form"], api["name"])
    # A shared binding can dispatch a different operation for each key.
    # Use the same positive permissions as console_cvar and the bundle gate.
    for path in sorted((directory.parent / "ledger").glob("*.json")):
        for row in json.loads(path.read_text(encoding="utf-8-sig")).get("rows", []):
            policy = row.get("route", {}).get("policy", {})
            if row["kind"] != "cvar" or policy.get("access") != "write_restore":
                continue
            if policy["realm"] in ("server", "client"):
                for key in row["set"]["members"]:
                    plan.add("cvar", key, policy["realm"])


def _primary_shot(root: Path, salt: str, text: str):
    """Read authored primary fire examples. Leave stock or inherited modes opaque."""
    def read(node, kind, *key):
        ref = decltext.unquote(node.scalar("edit", *key)) or ""
        prefix = f"decls/{kind}/"
        if ref.startswith(f"mods/{salt}/"):
            ref = prefix + ref.split("/", 2)[2]
        if ref.startswith(prefix) and ".." not in Path(ref).parts:
            path = root / (ref + ".decl")
            if path.is_file():
                return ref[len(prefix):], decltext.parse(path.read_text(encoding="utf-8-sig"))
        return "", None

    weapon = decltext.parse(text)
    ammo_name, ammo = read(weapon, "ammo", "initialAmmoDecl")
    if ammo is None:
        ammo_name, ammo = read(weapon, "ammo", "validAmmoClips", "item[0]", "validAmmoDecl")
    if ammo is None:
        return ()
    maximum = ammo.scalar("edit", "maxCount") or ""
    name, shot = read(ammo, "projectile", "projectileDecl")
    if shot is None:
        return maximum, "", "", "", "", "", ammo_name
    entity = decltext.unquote(shot.scalar("edit", "notHitscanInfo", "entityDef")) or ""
    return (maximum, name, shot.scalar("edit", "hitscan") or "", entity.removeprefix("entities/"),
            shot.scalar("edit", "notHitscanInfo", "speed") or "", shot.scalar("edit", "spawnCount") or "", ammo_name)


def contract(folder: str | Path, sdk: Path | None = None, *, inventory: dict | None = None) -> Contract:
    plan = Contract()
    root = paths.io_path(Path(folder).resolve())
    try:
        meta = modjson.read_sources(root)
        # A source folder can be checked before the product assigns its salt.
        salt = (meta.get("snapmap-plus") or {}).get("salt") or "unsalted"
        plan.add("salt", salt)
        _catalog(plan, sdk)
        presentation = {r[1] for r in plan.rows if r[0] == "cvar" and r[2] == "client"}
        requirements = meta.get("requirements") or {}
        for key, value in requirements.get("cvars", {}).items():
            if key.lower() in {"g_useresourceblacklist", "g_useimageblacklist"} and str(value) == "0":
                continue
            if key not in presentation:
                plan.fail("authority", "requirements", f"Shared maps cannot require {key}")
        commands = requirements.get("commands", {})
        if commands.get("activate") or commands.get("deactivate"):
            plan.fail("authority", "mod.json", "Shared maps cannot run console command requirements")
        _entities(plan, root)
        for path in sorted((root / "scripts/lib").glob("*_curse_status.lua")):
            plan.add("curse_status", path.stem)
        coop_fidelity.check_groups(plan, root)
        for row in meta.get("player_skins", []):
            body, hands = row.get("third_person"), row.get("first_person")
            for key in (body, hands):
                if key and key.startswith(("entities/", "meshes/")):
                    file = key + ".decl" if key.startswith("entities/") or key.endswith(".md6") else key
                    if ".." in Path(file).parts or not (root / file).is_file():
                        plan.fail("skin", row["id"], f"Missing skin resource {file}")
            plan.add("skin", f"mods/{salt}/player_skins/{row['id']}", body or "", hands or "")
        for row in meta.get("player_huds", []):
            plan.add("theme", row["id"])
        folder = root / "decls/weapon"
        if folder.is_dir() or (root / "decls/throwable").is_dir():
            plan.inventory = inventory if inventory is not None else weapon_contract(root)
            plan.findings.extend(plan.inventory["findings"])
            coop_fidelity.check_damage(plan, root)
        for path in sorted((root / "decls/throwable").rglob("*.decl")):
            node = decltext.parse(path.read_text(encoding="utf-8-sig"))
            cooldown = node.scalar("edit", "quickUseCoolDown")
            if cooldown is not None:
                if not cooldown.isdigit() or int(cooldown) > 0x7fffffff:
                    plan.fail("cooldown", path.name, f"Invalid quickUseCoolDown {cooldown}")
                else:
                    plan.add("throw", path.stem, int(cooldown))
        for path in sorted(folder.rglob("*.decl")):
            text = path.read_text(encoding="utf-8-sig")
            if "handsModelMD6" in text or re.search(r"\btype\s+weapon\b", text):
                coop_fidelity.check_pose(plan, root, path, text)
                def count(key):
                    found = re.search(rf"\b{key}\s*=\s*([^;\s]+)", text)
                    if not found:
                        return -1
                    if not re.fullmatch(r"-?\d+", found[1]) or not -1 <= int(found[1]) <= 0x7fffffff:
                        plan.fail("ammo", path.name, f"Invalid {key} {found[1]}")
                        return -1
                    return int(found[1])

                plan.add("weapon", path.relative_to(folder).with_suffix("").as_posix(),
                         count("clipSize"), count("ammoPerReload"), *_primary_shot(root, salt, text))
        for path in sorted((root / "map-modules").glob("*/*.baas_*")):
            try:
                plan.add("navigation", path.name, *coop_fidelity.route_bounds(path.read_bytes()))
            except (ValueError, OSError) as exc:
                plan.fail("navigation", path.name, str(exc))
        for path in sorted((root / "map-modules").glob("*.decl")):
            try:
                _module(plan, root, path, meta)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                plan.fail("map_spawn", path.name, str(exc))
    except (OSError, KeyError, ValueError, TypeError) as exc:
        plan.fail("input", str(root), str(exc))
    return plan


def run_coop_sim(folder: str | Path, *, sdk: Path | None = None, plan: Contract | None = None,
                 timeout_s: float = 30) -> SimReport:
    root = paths.resolved_path(folder)
    plan = plan or contract(root, sdk)
    if plan.findings:
        return SimReport(False, 0, {"coop": {"ok": False, "findings": plan.findings}}, "", "")
    args = ["--mod", str(root), "--mode", "coop"]
    for entry in mod_entry_scripts(root):
        args.extend(["--entry", str(entry)])
    temp = paths.home() / "t"
    temp.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="coop-", dir=temp) as directory:
        config = Path(directory) / "plan.tsv"
        config.write_text(plan.stream(), encoding="utf-8", newline="\n")
        args.extend(["--plan", str(config)])
        return _run(args, timeout_s=timeout_s, include_repo_lua=False, sdk=sdk)
