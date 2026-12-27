"""The coverage ledger stage: every item of the demon's Eternal closure and the rule that carried, transformed or
dropped it (doomforge.core.ledger, doomforge.eternal.ledger; docs/PLATFORM.md "Correct on the first port").

A stage of the Eternal emit: methods of :class:`doomforge.eternal.emit.emitter.Emitter`. ``_ledger_begin`` (called by
``begin``) enumerates the closure and makes the ledger active, so every tree a rule reads through
``EternalDecls.tree`` is tracked and every decl a rule reads as text is noted; ``_ledger`` (the last of ``stages``)
closes it, resolves every item against what the rules recorded and what the folder carries, applies the package's
acceptances (the package's ``ledger.json`` ``accept``: kind, source and key patterns and a reason), and writes
``<folder>.ledger.json`` and ``<folder>.ledger.txt`` beside the folder. The report's ``ledger`` says whether the gate
passes; ``python -m doomforge emit`` exits 4 and installs nothing when it does not.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path


class LedgerStage:
    def _ledger_begin(self) -> None:
        from mounts.sdk.core.ledger import open_session
        from mounts.doom_eternal.eternal.ledger.collect import EternalLedger

        self._ledger_token = None
        sdk = _sdk_lua()
        if sdk is None:
            # the ledger credits a value the library reads, and the product's SDK is part of that library: judged
            # without it, every field only the SDK reads would read as unhandled (R-SK1)
            from mounts.doom_eternal.eternal.emit.base import EmitError

            raise EmitError("the coverage ledger reads the product's script SDK and none was found: set "
                            "SNAPMAP_SDK_LUA (or $SNAPMAP_SDK_LUA in .re-discipline/local-paths.md) to a snapmap-plus "
                            "checkout's src/sdk/lua")
        try:
            self._ledger_eternal = EternalLedger(self.recipe["demon"], self.inventory_path, sdk_lua=sdk)
        except (FileNotFoundError, KeyError, ValueError) as exc:     # no closure to account for: say so, go on
            self._ledger_eternal = None
            self.report["ledger"] = {"skipped": f"the closure could not be read: {exc}"}
            return
        self._ledger_eternal.enumerate()
        # active from here, so the reads of the member's binaries (its models' kits read every entityDef of the
        # closure: doomforge.eternal.rules.model.kits) are credited. A pack's members begin one after another before
        # any runs its stages: each closes its ledger at the end of its begin (Emitter.begin) and opens it again in
        # stages(). Without that, a pack member's begin-time reads went to no ledger (R-RF1: the third ported demon's 3p sync
        # entity, shield variant and chainsaw and crucible models read only by the kits rule, 7 items unhandled).
        self._ledger_token = open_session(self._ledger_eternal.ledger)

    def _ledger_open(self) -> None:
        from mounts.sdk.core.ledger import open_session

        eternal = getattr(self, "_ledger_eternal", None)
        if eternal is not None and getattr(self, "_ledger_token", None) is None:
            self._ledger_token = open_session(eternal.ledger)

    def _ledger_close(self) -> None:
        from mounts.sdk.core.ledger import close_session

        token = getattr(self, "_ledger_token", None)
        if token is not None:
            close_session(token)
            self._ledger_token = None

    def _ledger(self) -> None:
        from mounts.sdk.core.ledger import report as LR
        from mounts.doom_eternal.eternal.ledger.collect import emitted_from_files, write_scripts

        self._ledger_close()
        eternal = getattr(self, "_ledger_eternal", None)
        if eternal is None:
            return
        decls, scripts = emitted_from_files(self.files, self.salt)
        runs = [Path(r["contrib"]).parent for r in self.report.get("generators", []) if r.get("ran")]
        brain = _brain_description(self.recipe)
        lib = write_scripts(scripts, self._run_folder() / "ledger-lib")
        from mounts.doom_eternal.eternal.ledger.collect import acceptances

        accept = acceptances(eternal.package_dir)
        inputs = eternal.inputs(runs)
        if self.report.get("animation_rates"):
            inputs["generator"].append({"animation_rates": self.report["animation_rates"]})
        renamed = (self.report.get("leg_rig") or {}).get("renamed")
        if renamed:
            inputs["joint_renames"] = renamed
        eternal.resolve(decls, scripts, inputs["generator"], brain, accept, graph_dir=lib, joint_renames=renamed)
        shutil.rmtree(lib, ignore_errors=True)
        from mounts.sdk.core import revision

        # the commit this ledger was resolved at: a check that re-reads it later names a stale folder by it
        summary = LR.write(eternal.ledger, self.side, extra={"inputs": inputs, "made_at": revision.made_at()})
        self.report["ledger"] = dict(summary, files=[str(self.side) + ".ledger.json", str(self.side) + ".ledger.txt"])
        self.log(f"ledger: {summary['items']} source items, {summary['unhandled']} unhandled; gate {summary['gate']}")


def _brain_description(recipe: dict) -> dict | None:
    from mounts.sdk.core import paths as P

    args = (recipe.get("scripts") or {}).get("args", [])
    if "--brain" in args:
        path = P.resolve(args[args.index("--brain") + 1], recipe.get("demon"))
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    return None


def _sdk_lua():
    """The product's script SDK, by the one resolver every reader uses (doomforge.local_paths.sdk_lua)."""
    from mounts.sdk.local_paths import sdk_lua

    return sdk_lua()
