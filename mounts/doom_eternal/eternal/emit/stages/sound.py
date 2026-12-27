"""Write standalone Wwise banks and sound declarations. A pack groups its members' events after composition."""

from __future__ import annotations

from ..base import (  # noqa: F401 - the names the stage methods use, as in the one-file emitter
    dataclasses,
    hashlib,
    json,
    os,
    re,
    shutil,
    tempfile,
    time,
    Path,
    Any,
    Iterable,
    Mapping,
    BLOCK_KEY,
    folder_salt,
    new_salt,
    read_existing,
    render,
    store_salts,
    NameMap,
    clean_image_name,
    cooked,
    StockIndex,
    P,
    REPO,
    RECIPE_SCHEMA,
    REPORT_SCHEMA,
    _IMAGE_SLOTS,
    _MATERIAL_TAIL,
    CONDUCTOR,
    EmitError,
    Carried,
    _sha,
    _MappedFile,
    _read_object,
    fallback_bimage,
    _layout_images,
    load_recipe,
    _doom_root,
    _append_list_item,
    WOUND_LAYER_KEYS,
    is_wound_layer,
    strip_wound_layer_keys,
    _lua_value,
    destructibles_lua,
)


class SoundStage:
    # ---------------------------------------------------------- sound
    def _sound(self) -> None:
        """The demon's bank for this salt (``doomforge.eternal.rules.sound``):
        ``sound/soundbanks/pc/<salt>_<owner>.bnk`` and one sound decl
        ``mods/<salt>/<event>_<salt>`` per event, which the engine resolves to
        the bank event ``play_<event>_<salt>``.  Encoded media do not depend on
        the salt and are cached; the bank bytes do.  ``bank_check`` re-reads
        the result with its own reader; every sound decl a carried decl names
        must be one the bank carries (checked with the other references)."""

        spec = self.recipe.get("sound")
        if not spec:
            return
        from mounts.doom_eternal.eternal.rules import sound as EP

        audio = self.inventory.get("audio")
        if not audio:
            raise EmitError(f"{self.inventory_path} has no audio section (the bank needs the event closure)")
        names = list(audio["events_recovered"]) + [n for n in audio["events_failed"] if n != "null"]
        names += list(spec.get("extra_events", []))
        alternatives = spec.get("clip_event_fallbacks", {})
        names += [event for event in alternatives if event not in names]
        names += [event for event in alternatives.values() if event not in names]
        requested = self._generator_sound_requests()
        # the glory kills' host sounds the animation layer put on the player's clips (doomforge.eternal.rules.sync.sounds)
        requested += [n for n in ((getattr(self, "sync_layer", None) or {}).get("sound_requests") or [])
                      if n not in requested]
        requested += [n for n in (getattr(self, "weapon_sound_requests", None) or [])
                      if n not in requested]
        names += [n for n in requested if n not in names]
        owner = self.recipe["slots"]["bank"]
        if self.pack is not None:
            closure = EP.build_closure(_read_object(audio["sfx_pck"]), names)
            self.pack_sound_events = set(closure.events)
            for event in closure.events:
                rel = EP.decl_path(event, self.salt)
                self._put(Carried(rel, EP.SOUND_DECL.encode(), "decl", "sound", "eternal_port"))
            self.report["sound"] = {"events": len(closure.events), "decls": len(closure.events),
                                    "missing_events": closure.missing_events, "banks": []}
        else:
            self.report["sound"] = self._sound_bank(owner, names, self.cache / "sound-port")
        report = self.report["sound"]
        if spec.get("voice") and report["missing_events"]:
            self._voice_bank(owner, spec["voice"], report)
        if spec.get("voice_category_fallbacks") and report["missing_events"]:
            self._voice_category_fallbacks(spec["voice_category_fallbacks"], report)
        if alternatives and report["missing_events"]:
            self._clip_event_fallbacks(alternatives, report)
        self._silent_sound_rows(report["missing_events"])

    def _clip_event_fallbacks(self, alternatives, report):
        """Keep a missing clip event on its frame with an available cue from the same action."""
        from mounts.doom_eternal.eternal.rules.sound import decl_name

        absent = set(report["missing_events"])
        bank = {c.path.lower().removeprefix("generated/decls/sound/").removesuffix(".decl")
                for c in self.files.values() if c.path.lower().startswith("generated/decls/sound/")}
        for name, alternate in alternatives.items():
            old = decl_name(name, self.salt).lower()
            new = decl_name(alternate, self.salt).lower()
            if name not in absent or old in bank:
                continue
            if new not in bank:
                raise EmitError(f"missing clip sound alternate {alternate} for {name}")
            for carried in self.files.values():
                if not carried.path.lower().startswith("generated/decls/md6def/"):
                    continue
                original = f'sound "{old}"'.encode()
                count = carried.body.count(original)
                if count:
                    carried.body = carried.body.replace(original, f'sound "{new}"'.encode())
                    report.setdefault("clip_event_fallbacks", []).append({
                        "model": carried.path, "missing": name, "alternate": alternate, "frames": count})


    def _voice_category_fallbacks(self, choices, report):
        """Use a package-selected alternate from the same voice table only
        when its original event is absent and the bank supplies the alternate."""
        from mounts.sdk.core.decl.decltext import parse, unquote, write
        from mounts.doom_eternal.eternal.rules.sound import decl_name

        absent = {decl_name(n, self.salt).lower() for n in report["missing_events"]}
        bank = {c.path.lower().removeprefix("generated/decls/sound/").removesuffix(".decl")
                for c in self.files.values() if c.path.lower().startswith("generated/decls/sound/")}
        for carried in self.files.values():
            if not carried.path.lower().startswith("generated/decls/aivoiceover/"):
                continue
            root = parse(carried.body.decode("utf-8"))
            slots = root.find("edit", "categories", "ptr")
            if slots is None:
                continue
            bindings = {unquote(c.scalar("categoryType")): c.get("soundShader")
                        for c in slots.children if c.get("soundShader") is not None}
            changed = False
            for category, alternate in choices.items():
                target, donor = bindings.get(category), bindings.get(alternate)
                if target is None:
                    continue
                original = unquote(target.value).lower()
                if original not in absent or original in bank:
                    continue
                if donor is None or unquote(donor.value).lower() not in bank:
                    raise EmitError(f"{carried.path}: missing voice alternate {alternate} for {category}")
                target.value = donor.value
                changed = True
                report.setdefault("voice_category_fallbacks", []).append({
                    "table": carried.path, "category": category, "missing": original,
                    "alternate": alternate, "sound": unquote(donor.value),
                })
            if changed:
                carried.body = write(root).encode("utf-8")

    def _voice_bank(self, owner, voice, report):
        """Look up absent events in the requested language's object graph.

        Voice media have their own patch series. Keep this bank on the
        requesting actor's layer, separate from the pack's shared effects.
        """
        from mounts.doom_eternal.eternal.rules import sound as EP
        from mounts.sdk.local_paths import resolve_local_path

        package = voice["package"]
        if not re.fullmatch(r"vo_[\w()-]+", package):
            raise EmitError(f"invalid voice package {package!r}")
        pc = Path(resolve_local_path("ETERNAL_INSTALL")) / "base" / "sound" / "soundbanks" / "pc"
        pck = (pc / (package + ".pck")).read_bytes()
        closure = EP.build_closure(pck, report["missing_events"])
        if not closure.events:
            return
        detail = self._sound_bank(owner + "_voice", sorted(closure.events), self.cache / "sound-port" / package,
                                  voice_pck=pck, media_stem=voice["media"])
        if detail["missing_events"]:
            raise EmitError(f"voice bank lost events: {detail['missing_events']}")
        report["voice_bank"] = detail
        report["missing_events"] = closure.missing_events
        if self.pack is not None:
            report["banks"].append(detail)
            for field in ("decls", "events"):
                report[field] += detail[field]

    def _sound_bank(self, owner, names, keep, *, voice_pck=None, media_stem="sfx"):
        from mounts.sdk.local_paths import resolve_local_path
        from mounts.sdk.doom2016.sound import bank_check
        from mounts.doom_eternal.eternal.rules import sound as EP

        audio = self.inventory["audio"]
        spec = self.recipe["sound"]
        pck = voice_pck if voice_pck is not None else _read_object(audio["sfx_pck"])
        eternal_pc = Path(resolve_local_path("ETERNAL_INSTALL")) / "base" / "sound" / "soundbanks" / "pc"
        doom_pc = self.doom_root / "base" / "sound" / "soundbanks" / "pc"
        stem = self.names.bank_stem(owner)
        if EP.bank_stem(self.salt, owner) != stem:
            raise EmitError(f"sound: the port names the bank {EP.bank_stem(self.salt, owner)}, the emitter {stem}")
        work = Path(tempfile.mkdtemp(prefix="sound-", dir=self._scratch()))
        try:
            self.log(f"sound: building {stem}.bnk ({len(names)} events)")
            port = EP.build(
                salt=self.salt, owner=owner, event_names=names, sfx_pck=pck, eternal_pc=eternal_pc,
                doom_pc=doom_pc, out=work, trims=spec.get("trims"), codec=spec.get("codec", "adpcm"),
                media_cache=self.cache / "sound-media" / media_stem if voice_pck is not None else self.cache / "sound-media",
                media_stem=media_stem, progress=lambda *a: None,
                flatten_switches=bool(spec.get("flatten_switches", self.recipe.get("kind") == "weapon")),
                switch_choices=spec.get("switch_choices"),
            )
            # a git-ignored, machine-local decoder: a linked worktree reads the main checkout's
            from mounts.sdk.core.checkout import local_input
            vgm = local_input(spec.get("vgmstream", "tools/sound/bin/vgmstream-cli.exe"))
            check = bank_check.check(work, doom_pc, vgm if vgm.is_file() else None)
            if not check["ok"]:
                raise EmitError("sound: the bank fails bank_check: " + "; ".join(check["errors"][:5]))
            bank_rel = port["bank"]["path"]
            self._put(Carried(bank_rel, (work / bank_rel).read_bytes(), "bank", "sound", "eternal_port"))
            if self.pack is None or voice_pck is not None:
                for rel in port["decls"]:
                    self._put(Carried(rel, (work / rel).read_bytes(), "decl", "sound", "eternal_port"))
            from mounts.sdk.core.cachefs import atomic_copy

            for name in ("sound_port.json", "sound_events.json"):
                atomic_copy(work / name, keep / name)     # the record another run may read: written whole (R-RF1)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return {
            "bank": bank_rel,
            "bank_bytes": port["bank"]["bytes"],
            "bank_sha256": port["bank"]["sha256"],
            "served_as": port["bank"]["served_as"],
            "events": port["counts"]["events"],
            "decls": len(port["decls"]),
            "media": port["counts"]["media"],
            "missing_events": port["missing_events"],
            "residuals": len(port["residuals"]),
            "trims": port["trims_applied"],
            "bank_check": {"ok": True, "counts": check["counts"], "bank_id": check["bank_id"],
                           "served_bank_id": check["served_bank_id"]},
            "manifest": str(keep / "sound_port.json"),
            "event_table": str(keep / "sound_events.json"),
        }

    def _silent_sound_rows(self, missing: list[str]) -> None:
        """A clip row that plays an event Eternal's sound banks do not hold plays nothing in Eternal (the audio
        closure's missing events, doomforge.eternal.read.audio.closure): the row is not written, each event reported
        once (R-SO1: the third ported demon's clips name three such voice events)."""
        import re

        if not missing:
            return
        salt = self.salt
        names = {f"mods/{salt}/{m.rsplit('/', 1)[-1]}_{salt}".lower(): m for m in missing}
        block = re.compile(r'\n[ \t]*event "ae_sound\w*" \{[^{}]*?\bsound "([^"]+)"[^{}]*?\}', re.S)
        dropped: dict[str, int] = {}
        for key, carried in list(self.files.items()):
            if carried.kind != "decl" or not carried.path.lower().startswith("generated/decls/md6def/"):
                continue
            text = carried.body.decode("utf-8")

            def cut(m):
                event = names.get(m.group(1).lower())
                if event is None:
                    return m.group(0)
                dropped[event] = dropped.get(event, 0) + 1
                return ""
            new = block.sub(cut, text)
            if new != text:
                carried.body = new.encode("utf-8")
        for event, n in sorted(dropped.items()):
            self._degrade(event, f"no bank of Eternal's sfx.pck holds this event: {n} clip row(s) that play it are not "
                                 "written (Eternal plays nothing there)")

    def _generator_sound_requests(self) -> list[str]:
        """The sound events the generators' decls name (``sound_requests.json`` beside each generated
        contribution folder, written by ``doomforge.eternal.rules.chassis.decls``)."""

        out: list[str] = []
        for contrib in getattr(self, "generated_contribs", []):
            path = Path(contrib).parent / "sound_requests.json"
            if path.is_file():
                for name in json.loads(path.read_text(encoding="utf-8")).get("events", []):
                    if name not in out:
                        out.append(name)
        self.report["sound_requests"] = len(out)
        return out
