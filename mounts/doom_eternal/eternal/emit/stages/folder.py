"""Write converted engine assets into a SnapMap+ author mod folder."""
from __future__ import annotations

from typing import Any

from mounts.sdk.core import paths as P
from mounts.sdk.doom2016.modfolder.authoring import author_destination, translate_folder
from mounts.sdk.doom2016.modfolder.modjson import BLOCK_KEY, render
from mounts.sdk.doom2016.modfolder.weapon import emit_weapon_limits
from mounts.sdk.doom2016.snapmap.enemy_contract import order_sync_files
from .author_references import emit_author_references


class FolderStage:
    def _author_strings(self) -> dict[str, dict[str, str]]:
        """mod.json's ``strings``: English first, then every other language the mod has text in."""
        from mounts.sdk.doom2016.strings import DEFAULT

        return {lang: dict(sorted(rows.items())) for lang, rows in
                sorted(self.strings.items(), key=lambda kv: (kv[0] != DEFAULT, kv[0])) if rows}

    def _write(self) -> dict[str, Any]:
        author: dict[str, Any] = {}
        defaults = {}
        if self.existing:
            for key, value in self.existing.items():
                # the emit writes these itself; an earlier emit's are in the author's spelling
                if key not in (BLOCK_KEY, "version", "strings", "editor", "clip_events", "animation_events", "attachment_tags", "hands_subwebs"):
                    defaults[key] = value
        author["name"] = self.recipe["name"]
        author["description"] = self.recipe["description"]
        if self.recipe.get("requirements"):
            author["requirements"] = self.recipe["requirements"]
        author["strings"] = self._author_strings()
        if isinstance(self.recipe.get("editor"), dict) and self.recipe["editor"]:
            author["editor"] = self.recipe["editor"]
        clip_events = self._clip_events()
        if clip_events:
            # the mod's md6Def that adds event rows to its own clips played on a game model (the player's kill clips:
            # the camera attach and the release; DESIGN-clip-events.md, the product's clip-events capability)
            author["clip_events"] = clip_events
        else:
            author.pop("clip_events", None)
        attachment_tags = self._attachment_tags()
        if attachment_tags:
            # the mod's md6Def whose props give the tag info of the mod's own attachments on a game model (the arm
            # blade on the player's body or a 1P weapon on the player's hands)
            author["attachment_tags"] = attachment_tags
        else:
            author.pop("attachment_tags", None)
        hands_subwebs = self._hands_subwebs() if hasattr(self, "_hands_subwebs") else []
        if hands_subwebs:
            # standalone G1 hands animWeb subweb fragments registered for first-person weapons
            author["hands_subwebs"] = hands_subwebs
        else:
            author.pop("hands_subwebs", None)
        block = (self.existing or {}).get(BLOCK_KEY) or {"format": 2, "salt": self.salt}

        with P.work_directory() as raw:
            engine = P.io_path(raw)
            assets = engine / "assets"
            assets.mkdir()
            for carried in sorted(self.files.values(), key=lambda c: c.path):
                target = assets.joinpath(*carried.path.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(carried.body)
            (engine / "mod.json").write_text(render(author, block), encoding="utf-8")
            with author_destination(self.out) as ready:
                enemies = any(getattr(m, "kind", None) != "weapon" for m in getattr(self, "members", (self,)))
                self.author_layout = translate_folder(engine, P.io_path(ready), lua=False, flat_strings=enemies,
                                                      author_defaults=defaults)
                for member in getattr(self, "members", (self,)):
                    if refs := member.recipe.get("author_references"):
                        emit_author_references(P.io_path(ready), refs, member.by_name)
                emit_weapon_limits(P.io_path(ready))
                order_sync_files(P.io_path(ready))
        return {**defaults, **author}
