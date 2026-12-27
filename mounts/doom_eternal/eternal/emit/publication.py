"""Publish a complete mod and its reports together after conversion succeeds."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from mounts.sdk.core import cachefs, paths
from mounts.sdk.doom2016.modfolder import modjson


def refusals(report: dict) -> list[str]:
    reasons = []
    if report.get("differs"):
        first = report["differs"][0]
        reasons.append(f"{len(report['differs'])} path(s) two members write differently, including {first['path']} "
                       f"({first['kept']} and {first['other']})")
    for name, member in report.get("members", {"": report}).items():
        ledger = member.get("ledger") or {}
        if ledger.get("gate") == "fail":
            who = f"{name}'s coverage ledger" if name else "the coverage ledger"
            reasons.append(f"{who} fails: {ledger['unhandled']} unhandled source item(s)")
    return reasons


def _record_paths(report: dict, destination: Path, reports_dir: Path) -> None:
    for member in [report, *report.get("members", {}).values()]:
        member["folder"] = str(destination)
        for key in ("sync_expected", "gore_expected"):
            if member.get(key):
                member[key] = str(reports_dir / Path(member[key]).name)
        ledger = member.get("ledger", {})
        if "files" in ledger:
            ledger["files"] = [str(reports_dir / Path(p).name) for p in ledger["files"]]


def _old_sidecars(folder: Path) -> set[Path]:
    suffixes = ("emit.json", "ledger.json", "ledger.txt", "gore-expected.json", "sync-expected.json",
                "gate.json", "gate.txt", "gate.ledger.json", "gate.ledger.txt")
    report = cachefs.read_json(folder.with_name(folder.name + ".emit.json")) or {}
    names = [folder.name, *(f"{folder.name}.{name}" for name in report.get("packages", [])
                            if name and Path(name).name == name)]
    return {file for name in names for suffix in suffixes if (file := folder.with_name(f"{name}.{suffix}")).is_file()}


def publish(folder: Path, build, report_path: Path | None = None) -> dict:
    folder = paths.output_path(folder)
    reserved = {"sources", "cache", "mods", "t", "tools", "bench", "proof"}
    if (folder.parent == paths.home() and folder.name.casefold() in reserved) or (folder.exists() and not folder.is_dir()):
        raise ValueError(f"Choose a mod destination with its own folder: {folder}")
    report_path = paths.output_path(report_path) if report_path else folder.with_name(folder.name + ".emit.json")
    if report_path.is_dir() or folder.is_relative_to(report_path) or report_path.is_relative_to(folder):
        raise ValueError("The build report needs its own file outside the mod folder.")
    with cachefs.build_lock(folder), paths.work_directory() as work:
        if folder.is_dir() and any(folder.iterdir()) and not (folder / "mod.json").is_file():
            raise ValueError(f"The destination already contains other files: {folder}")
        candidate = work / "new" / folder.name
        candidate.mkdir(parents=True)
        if (folder / "mod.json").is_file():
            # Carry the same author inputs into the private build for both layouts.
            # No old game payload or compiled files belong in this directory.
            if (folder / "gameplay").exists() or (folder / "player").exists():
                inputs = modjson.read_sources(folder)
                (candidate / "mod.json").write_text(json.dumps(inputs), encoding="utf-8")
            else:
                shutil.copyfile(folder / "mod.json", candidate / "mod.json")
        report = build(candidate)
        failure = paths.cache("_failures") / folder.relative_to(paths.home())
        if refusals(report):
            # Keep diagnostics for the latest refusal without publishing a failed mod.
            shutil.rmtree(paths.io_path(candidate))
            _record_paths(report, folder, failure)
            report["diagnostics"] = str(failure / "emit.json")
            (candidate.parent / "emit.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
            cachefs.publish_dir(candidate.parent, failure)
            return report
        _record_paths(report, folder, folder.parent)
        (candidate.parent / (folder.name + ".emit.json")).write_text(json.dumps(report, indent=1), encoding="utf-8")
        new = {folder.parent / p.name: p for p in candidate.parent.iterdir()}
        standard = folder.with_name(folder.name + ".emit.json")
        obsolete = _old_sidecars(folder)
        if report_path != standard:
            custom = work / "report.json"
            shutil.copyfile(new[standard], custom)
            if report_path in new or report_path in obsolete:
                raise ValueError(f"Report would overwrite another build output: {report_path}")
            new[report_path] = custom
        if failure.is_dir():
            obsolete.add(failure)
        cachefs.replace_outputs(new, obsolete, work / "previous")
        return report
