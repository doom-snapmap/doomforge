"""Install source AI components supported by DOOM 2016 and record their field coverage."""

from functools import lru_cache
import json

from mounts.sdk.core.decl.decltext import Node, quote, unquote, write
from mounts.doom_dark_ages.darkages.extract import actor_inheritance
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, edit, items
from mounts.sdk.doom2016.anim.vocab import REPO
from mounts.sdk.doom2016.decls import typeinfo
from mounts.sdk.doom2016.units import metres_to_units


@lru_cache(maxsize=1)
def _slots():
    table = json.loads((REPO / "reference/enumvals_schema.json").read_bytes())["constants"]
    return {k: v["value"] for k, v in table.items() if k.startswith("AICOMPONENT_") and k != "AICOMPONENT_MAX"}


def _scale(node):
    for child in node.children or ():
        if child.key != "num":
            _scale(child)
    if not node.is_block:
        node.value = f"{metres_to_units(float(node.value)):.9g}"


def _wave_emitter(catalog, name):
    chain = actor_inheritance(catalog, name)[0]
    source = actor_edit(catalog, chain)
    graphs = [unquote(row.scalar("decl")) for row in items(source.get("logicFXList"))
              if row and row.scalar("enabled", default="true") == "true"]
    report = {"entity": name, "inheritance": chain, "graphs": graphs}
    if chain[-1] == "func/fx" and not graphs and not source.scalar("fxEffect"):
        report["status"] = "source effect entity has no effect binding"
        return "func/fx", report
    report["status"] = "source effect graph needs a native emitter lifecycle"
    report["dependencies"] = {g: sorted(r.name for r in catalog.find("logicFX", g).archive.dependencies_for(
        catalog.find("logicFX", g).entry) if r.asset_type == "particle") for g in graphs}
    return None, report


def _wave(catalog, out, field, row, damage_refs):
    waves = []
    for source in items(field):
        dst = Node(source.key, children=[source.get("name").copy()])
        data = dst.ensure("sphereData")
        audit = {"name": unquote(source.scalar("name")), "emitters": {}, "fields": {}, "untranslated": {}}
        for value in source.get("sphereData").children:
            name = value.key
            if name in ("leadEmitter", "postEmitter", "preEmitter"):
                target, receipt = _wave_emitter(catalog, unquote(value.value))
                audit["emitters"][name] = receipt
                if target:
                    data.set(name, quote(target))
            elif name == "wavefrontDamage":
                target = damage_refs.get(unquote(value.value))
                if target:
                    data.set(name, quote(target))
                else:
                    audit["untranslated"][name] = value.value
            elif name in ("radius", "speed", "frontEffectHeight", "startOffset", "leadOffset"):
                new = value.copy()
                _scale(new)
                data.children.append(new)
                audit["fields"][name] = float(new.value)
            elif name in ("arcAngle", "leadEnergySpeedMultiplier", "telegraphTime", "lifetime", "growthMultiplier"):
                data.children.append(value.copy())
                audit["fields"][name] = float(value.value)
            else:
                audit["untranslated"][name] = value.value if not value.is_block else write(value)
        waves.append(dst)
        row.setdefault("spheres", []).append(audit)
    target = out.ensure("sphereList")
    target.set("num", str(len(waves)))
    target.children.extend(waves)


def install(catalog, folder, entity, plan, damage_refs):
    ledger = {}
    for key, binding in plan.component_sources.items():
        kind = binding["type"]
        source = edit(catalog, kind, binding["decl"])
        row = ledger[key] = {**binding, "slot": _slots().get(key), "native_fields": [],
                             "source_fields": [v.key for v in source.children]}
        out = Node("edit", children=[])
        if key == "AICOMPONENT_ATTACK":
            for value in source.children:
                if value.key == "useNewChainSystem":
                    out.children.append(value.copy())
                elif value.key == "attackExpansions":
                    expansions = value.copy()
                    for probe in items(expansions):
                        for name in ("origins", "distances"):
                            if position := probe.get(name):
                                _scale(position)
                    out.children.append(expansions)
        elif key == "AICOMPONENT_WAVEBLAST" and (spheres := source.get("sphereList")):
            _wave(catalog, out, spheres, row, damage_refs)
        elif key == "AICOMPONENT_HELLKNIGHT":
            for value in source.children:
                if value.key.startswith("rage") and typeinfo.lookup("idDeclAIComponent_Hellknight", value.key):
                    out.children.append(value.copy())
            if source.get("comboData"):
                row["script_fields"] = ["comboData"]
        elif key == "AICOMPONENT_PATH_MANAGER":
            if flags := source.get("ignoreObstaclesFlags"):
                valid = typeinfo.enum_with("PATHMANAGERFLAG_NONE")
                kept = [flag for flag in unquote(flags.value).split() if flag in valid]
                if kept:
                    out.set("ignoreObstaclesFlags", quote(" ".join(kept)))
        elif key == "AICOMPONENT_POSITION_AWARENESS":
            sets = items(source.get("infoSets"))
            default = next((s for s in sets if s and not unquote(s.scalar("name"))), None)
            if default and (moves := default.get("moveOffsets")):
                offsets = moves.copy()
                _scale(offsets)
                out.children.append(offsets)
                if scale := default.get("moveOffsetScale"):
                    out.children.append(scale.copy())
                row["default_set"] = "moveOffsets, moveOffsetScale"
            row["source_sets"] = [unquote(s.scalar("name")) or "default" for s in sets]
        if out.children:
            decl = "decls/" + kind + "/components/" + kind.removeprefix("aicomponent_")
            tree = Node("", children=[])
            if key == "AICOMPONENT_PATH_MANAGER":
                tree.set("inherit", quote("aicomponent/pathmanager/base"))
            tree.children.append(out)
            dest = folder / (decl + ".decl")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(write(tree), encoding="utf-8")
            slot = entity.get("edit").ensure("aiConstants").ensure("components").ensure("ptr")
            slot.ensure(f"ptr[{row['slot']}]").set("componentDecl", quote(decl))
            row["target"] = decl
            row["native_fields"] = [v.key for v in out.children]
        row["untranslated_fields"] = sorted(set(row["source_fields"]) - set(row["native_fields"])
                                            - set(row.get("script_fields", ())))
        if not source.children:
            row["status"] = "no authored overrides"
        elif row.get("target"):
            row["status"] = "native component"
        elif row["slot"] is None:
            row["status"] = "component absent from DOOM 2016"
        else:
            row["status"] = "source fields absent from DOOM 2016 component"
    plan.coverage["mounted_components"] = {"list": plan.component_list, "count": len(ledger), "entries": ledger}
