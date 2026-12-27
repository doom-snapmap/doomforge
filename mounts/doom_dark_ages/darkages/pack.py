"""Cook a Dark Ages pack from its members under one stable SnapMap identity."""

import filecmp
import json
import re

from mounts.sdk.core import cachefs, paths
from mounts.sdk.core.decl.decltext import parse, write
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.member import Member
from mounts.doom_dark_ages.darkages.playable import write_actor
from mounts.doom_dark_ages.darkages.verification import summary
from mounts.sdk.doom2016.modfolder import modjson
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.modfolder.weapon import emit_weapon_limits
from mounts.sdk.doom2016.snapmap.enemy_contract import order_sync_files
from mounts.sdk.doom2016.snapmap import contract, stock as snapstock
from mounts.sdk.local_paths import resolve_local_path


def _merge(first, incoming, field):
    if first == incoming:
        return first
    if isinstance(first, dict) and isinstance(incoming, dict):
        for key, value in incoming.items():
            first[key] = _merge(first[key], value, f"{field}.{key}") if key in first else value
        return first
    if isinstance(first, list) and isinstance(incoming, list):
        first.extend(item for item in incoming if item not in first)
        return first
    raise SourceError(f"Pack members define different values for {field}.")


def _merge_conductor(target, incoming, stock):
    base = snapstock.StockText(stock).tree(snapstock.CONDUCTOR)
    combined = parse(target.read_text(encoding="utf-8"))
    change = parse(incoming)
    for field in ("aiTypeList", "globalAIMods"):
        original = base.find("edit", field)
        rows = change.find("edit", field)
        dest = combined.find("edit", field)
        old_count = len(snapstock.items(original))
        additions = snapstock.items(rows)[old_count:]
        for row in additions:
            rows.remove(row.key)
            row.key = f"item[{len(snapstock.items(dest))}]"
            dest.children.append(row)
        dest.set("num", str(len(snapstock.items(dest))))
        rows.set("num", str(old_count))
    if write(change) != write(base):
        raise SourceError("A pack member changed existing stock conductor fields.")
    return write(combined)


def join_member_assets(staging, folder, member, stock):
    """Move a member's cooked assets to its final authored names under the pack salt."""
    keys = {key for file in (staging / "editor").glob("strings*.json") for key in json.loads(file.read_bytes())}
    keys.update(key for file in (staging / "editor/strings").glob("*.json") for key in json.loads(file.read_bytes()))
    for path in staging.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(staging).as_posix()
        target = folder / member.author(relative)
        if relative.startswith("scripts/") and path.parent.name == "scripts":
            target = folder / "scripts" / member.flat(path.name)
        elif relative in {f"scripts/lib/{name}.lua" for name in ("combat_data", "combat_fsm", "attack_graph", "native_lifecycle_data")}:
            target = folder / "scripts/lib" / member.flat(path.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        if relative.startswith("editor/") and path.suffix == ".json":
            incoming = json.loads(path.read_bytes())
            if relative == "editor/strings.json" or relative.startswith("editor/strings/"):
                incoming = {member.string(k): value for k, value in incoming.items()}
            else:
                incoming = member.values(incoming, keys)
                if "tiles" in incoming:
                    incoming["tiles"] = {member.asset(k): row for k, row in incoming["tiles"].items()}
            joined = _merge(json.loads(target.read_bytes()), incoming, relative) if target.exists() else incoming
            target.write_text(json.dumps(joined, indent=2) + "\n", encoding="utf-8")
        elif path.suffix == ".decl":
            incoming = member.text(path.read_text(encoding="utf-8"), keys)
            if target.exists() and relative == "native/" + contract.CONDUCTOR_FILE:
                incoming = _merge_conductor(target, incoming, stock)
            elif target.exists() and target.read_text(encoding="utf-8") != incoming:
                raise SourceError(f"Pack members write different declarations at {relative}.")
            target.write_text(incoming, encoding="utf-8", newline="\n")
        elif not target.exists():
            path.replace(target)
        elif not filecmp.cmp(path, target, shallow=False):
            raise SourceError(f"Pack members write different assets at {relative}.")


def child_staging(staging, name):
    """Temporary source-relative output for a non-placeable child of an actor."""
    Member().child(name)
    path = staging.with_name(staging.name + ".children") / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def join_children(staging, folder, member, stock):
    root = staging.with_name(staging.name + ".children")
    if root.is_dir():
        for child in sorted(root.iterdir()):
            if child.is_dir() and not child.name.endswith(".children"):
                names = member.child(child.name)
                join_member_assets(child, folder, names, stock)
                join_children(child, folder, names, stock)


def emit_pack(adapter, spec, destination):
    member_ids = [pkg.id for pkg in spec.packages]
    if any(not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name, re.ASCII) for name in member_ids):
        raise SourceError(f"A package ID in {spec.name} is not a safe asset name.")
    destination = paths.output_path(destination)
    sidecars = (".emit.json", *(f".{name}.gore-expected.json" for name in member_ids))
    obsolete = []
    with cachefs.build_directory(destination, "mod.json", sidecars=sidecars, obsolete_sidecars=obsolete) as folder:
        old = modjson.read_existing(destination)
        existing = modjson.folder_salt(old)
        if spec.salt is not None:
            modjson.folder_salt({modjson.BLOCK_KEY: {"format": 2, "salt": spec.salt}})
            if existing and existing != spec.salt:
                raise SourceError(f"{destination} already belongs to a different mod ({existing}).")
        salt = spec.salt or existing or modjson.new_salt(modjson.store_salts())
        prior = cachefs.read_json(destination.with_name(destination.name + ".emit.json"))
        previous = prior.get("packages") if isinstance(prior, dict) and prior.get("pack") == spec.id else None
        for name in previous if isinstance(previous, list) else ():
            if not isinstance(name, str) or not re.fullmatch(r"[\w-]+", name, re.ASCII):
                continue
            if name not in member_ids:
                obsolete.append(f".{name}.gore-expected.json")
            obsolete.append(f".{name}.verification.json")
        meta = {"name": spec.name, "description": f"{spec.name} includes {', '.join(p.name for p in spec.packages)}."}
        report = {"pack": spec.id, "salt": salt, "packages": member_ids, "members": {}}
        stock = StockIndex(resolve_local_path("DOOM_INSTALL"))
        # Cook the root package first, then native-combat units before summoners so shared summons inherit cleanly.
        ordered = sorted(
            spec.packages,
            key=lambda pkg: (
                pkg.id != spec.root_package,
                0 if (pkg.facet("combat") and pkg.facet("combat").provider == "native") else 1,
            ),
        )
        shared_units = {}
        for i, pkg in enumerate(ordered):
            print(f"Cooking {pkg.name} ({i + 1}/{len(ordered)})", flush=True)
            member = Member("" if pkg.id == spec.root_package else pkg.id, i)
            staging = folder.parent / "members" / pkg.id if member.scope else folder
            staging.mkdir(parents=True, exist_ok=True)
            with adapter.open_package(pkg) as catalog:
                actor_meta, receipt = write_actor(
                    catalog, stock, pkg, staging, salt, member=member,
                    shared_units=shared_units, pack_folder=folder)
            staging.with_name(staging.name + ".gore-expected.json").replace(
                folder.with_name(f"{folder.name}.{pkg.id}.gore-expected.json"))
            if member.scope:
                join_member_assets(staging, folder, member, stock)
            join_children(staging, folder, member, stock)
            _merge(meta, member.values({k: v for k, v in actor_meta.items() if k not in ("name", "description")}), "mod.json")
            report["members"][pkg.id] = {**receipt, "scope": member.scope}
        modjson.write_sources(folder, meta, salt)
        emit_weapon_limits(folder)
        order_sync_files(folder)
        folder.with_name(folder.name + ".emit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for pkg in spec.packages:
        print(f"{pkg.name}: {summary(report['members'][pkg.id]['verification'])}")
    return salt


def verify_pack(adapter, spec, folder):
    receipt = cachefs.read_json(folder.with_name(folder.name + ".emit.json"))
    salt = modjson.folder_salt(modjson.read_existing(folder))
    names = [pkg.id for pkg in spec.packages]
    if (not isinstance(receipt, dict) or receipt.get("pack") != spec.id or receipt.get("packages") != names
            or not isinstance(receipt.get("members"), dict) or set(receipt["members"]) != set(names) or not salt
            or receipt.get("salt") != salt or (spec.salt and spec.salt != salt)):
        raise ValueError(f"The mod folder and its conversion report do not identify the current {spec.name} pack.")
    for name in names:
        if receipt["members"][name].get("scope", "") != ("" if name == spec.root_package else name):
            raise ValueError(f"The conversion report has a different asset namespace for {name}.")
    member_rc = max(adapter.verify_mod(pkg, folder) for pkg in spec.packages)
    from mounts.sdk.doom2016.checks import native_gate
    native = native_gate.run(folder)
    print(native_gate.summary(native))
    cachefs.atomic_write_text(
        folder.with_name(folder.name + ".native-gate.json"),
        json.dumps(native, indent=2, default=str) + "\n",
    )
    return 1 if not native["ok"] else member_rc
