# Doomforge Game Mounts

Doomforge uses an s&box-style **Game Mount** layout so every source game stays cleanly isolated, open, and easy to contribute to via pull requests.

## Layout

| Folder | Purpose |
|---|---|
| `mounts/sdk/` | Source-neutral compiler SDK (`core/`, `doom2016/` writer, `emit/`, `audit/`, `sim/`). Never imports any mount. |
| `mounts/doom2016/` | Stock DOOM (2016) zero-redistribution archive pointers and custom world modules. |
| `mounts/doom_eternal/` | DOOM Eternal (`idTech 7`) IDCL v12 mount, runtime-loaded Oodle codec, 20 demons, and 2 weapons. |
| `mounts/doom_dark_ages/` | DOOM: The Dark Ages (`idTech 8`) IDCL v13 mount, Cosmic Realm demons, and prop pack manifest. |
| `mounts/doom3/` | DOOM 3 / RoE / BFG (`idTech 4`) `.pk4` mount, MD5 rigs, 49 demons, 15 weapons, visor HUD, and `d3dm1`. |
| `mounts/cod_waw/` | Call of Duty: World at War (`IW 3.0 / T4`) `.iwd`/FastFile mount, 38 weapons, and `nacht`. |

## Authoring a New Mount

1. Create `mounts/<mount_id>/mount.json` with `schema: "doomforge.mount.v1"`, `id`, `title`, `engine`, `native_kind`, `aliases`, `env_vars`, `local_path_vars`, `steam_app_ids`, and `signatures`.
2. Add your clean-room adapter module (`mounts/<mount_id>/<adapter>/source.py`) exposing `SOURCE = ...` implementing `SourceGame`.
3. Put declarative asset recipes under `mounts/<mount_id>/packages/{demons,weapons,worlds}/<slug>/package.json` and multi-member packs under `mounts/<mount_id>/packs/*.mod.json`.
4. Never commit copyrighted game assets, `.png`/`.bimage` rips, or proprietary DLLs (`oo2core_*_win64.dll`). Mounts always read from the user's own local game installation at runtime.
5. Keep every source and data file pure 7-bit ASCII (`byte <= 127`, no UTF-8 BOM).

## CLI & Discovery

```powershell
doomforge mount list --json
doomforge mount packages --json
doomforge mount catalog doom_eternal --filter arachnotron --json
doomforge mount import doom3 models/md5/monsters/imp/imp.md5mesh --into .\my-mod --json
doomforge mount build doom_eternal marauder --out .\.local\mods\marauder --json
python -m pytest mounts -m unit
```
