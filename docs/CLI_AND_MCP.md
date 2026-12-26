# CLI, Converter Shims & MCP Reference

`doomforge.exe` provides a deterministic, scriptable command-line interface and a resident binary-stdio Model Context Protocol (`doomforge mcp`) server. Every CLI command accepts `--json` to emit a single structured JSON object on `stdout` with stable diagnostic codes and exit status (`0` = ok, `1` = build/audit/runtime error, `2` = usage error).

---

## 1. CLI Subcommands Reference

### Global Flags

- `--version`, `-v` -- Print `doomforge <version>` (supports `--json`).
- `--help`, `-h` -- Print top-level or per-verb usage guide.
- `--doom <path>` -- Override auto-detected DOOM 2016 Steam install root (`base\gameresources.pindex`).
- `--mods <path>` -- Override installed mods root (defaults to `%LOCALAPPDATA%\snapmap-plus\mods`).
- `--json` -- Emit machine-readable JSON output on `stdout`.

---

### `doomforge init`

Scaffold a new Rule-46 mod folder and `.studio/` workspace:

```powershell
doomforge init <mod-dir> [--id <8char-salt>] [--name <title>] [--author <name>]
               [--template <empty|enemy|weapon|module|hud|skin|prop>] [--json]
```

---

### `doomforge inspect`

Inspect a mod directory inventory, `.decl` / `.lua` file structure, DOOM 2016 binary asset header (`BIM\x07` `.bimage`, `BMD6` `.bmd6model`, `MD6S` `.bmd6skl`, `MA\x02&` `.bmd6anim`, `BCM8` `.bcm`, `AAS2` `.baas_*`, `SND\x0b` `.sbsp`, `BKHD` `.bnk`, `RIFF` `.wem`, `BSW\x17` `.bswf`), or stock DOOM 2016 archive resource:

```powershell
doomforge inspect <path-or-stock-resource> [<rel-path>] [--doom <root>] [--json]
```

---

### `doomforge patch`

Apply a transactional key-value or full-text patch to a `.decl`, `.json`, or text file inside a mod workspace, recording the prior file state in `.studio/local/undo.journal`:

```powershell
doomforge patch <mod-dir> <rel-path> [--set <key=value> ...] [--write-text <text>] [--actor <label>] [--json]
doomforge patch <mod-dir> --undo [--json]
```

---

### `doomforge cook`

Invoke Doomforge's native C/C++20 DOOM 2016 binary compilers directly:

```powershell
doomforge cook model --input <src> --output <dst> [--kind bmodel|md6|anim|dmodel|pmodel|rebind] [--skeleton <skl>] [--material <mat>] [--scale <f>] [--auto-uv1] [--json]
doomforge cook image --input <src> --output <dst> [--usage albedo|normal|specular|smoothness|roughness|mask|cubemap|ui] [--no-mips] [--preserve-alpha] [--json]
doomforge cook vt --albedo <img0> [--normal <img1>] [--specular <img2>] [--smoothness <img3>] [--roughness] --material <mat> --out-vmtr <p> --out-mega2 <p> [--json]
doomforge cook world --input <src> --out-dir <dir> [--name <module>] [--snap-portals] [--all-aas] [--json]
doomforge cook light --world-dir <dir> --output <ambientsh> [--grid <x,y,z>] [--ambient <r,g,b>] [--json]
doomforge cook wem --input <wav|ogg|flac> --output <wem> [--pcm16] [--loop] [--json]
doomforge cook bnk --bank-name <name> --output <bnk> [--event <name=wem_path> ...] [--no-embed-media] [--json]
doomforge cook swf --input <ui.json> --out-bswf <bswf> --out-atlas <bimage> [--json]
doomforge cook decompile-swf --input <bswf> --output <ui.json> [--json]
```

---

### `doomforge build`, `audit`, and `sim`

Package, offline-verify, and simulate a Rule-46 mod workspace:

```powershell
# Build Rule-46 manifest (.build/manifest.json) and compute bundle SHA-256
doomforge build <mod-dir> [--no-write] [--doom <root>] [--json]

# Run the 7-layer offline idTech 6 Build-Check (< 600 ms cold / < 150 ms warm)
doomforge audit <mod-dir> [--coop] [--all-installed] [--fix] [--max-layer <1..7>] [--doom <root>] [--json]

# Run the embedded Lua 5.4.9 engine-parity & 2-peer Host/Client co-op chaos simulator
doomforge sim <mod-dir> [--coop] [--ticks <n>] [--loss <pct>] [--reorder <pct>] [--seed <u32>] [--doom <root>] [--json]
```

---

### `doomforge render-sheet` and `bake-icon`

Offscreen D3D11 / `WARP` 7-`.rp` visual verification and exact-alpha Toybox icon baking:

```powershell
doomforge render-sheet <mod-dir> [<target>] [--preset <auto|enemy-sheet|weapon-sheet|module-sheet|prop-sheet|hud-sheet>]
                       [--assert] [--warp] [--debug-mode <0..5>] [--tile-width <px>] [--tile-height <px>]
                       [--out <png>] [--out-json <json>] [--json]

doomforge bake-icon <mod-dir> [<target>] [--size <px>] [--out <png>] [--bimage <out.bimage>] [--warp] [--json]
```

---

### `doomforge import`

Detect local Steam game installations and run clean-room local archive imports into `.studio/` workspaces with 3-way CST re-cook preservation:

```powershell
doomforge import detect [--json]
doomforge import <stock2016|eternal|darkages|doom3|codwaw> <asset-spec> --into <mod-dir> [--source <game-root>] [--as <name>] [--json]
```

---

### `doomforge episode`

Initialize and audit multi-map `type episode` campaign workspaces (`episode.json`):

```powershell
doomforge episode init <episode-dir> [--id <slug>] [--name <title>] [--author <author>] [--json]
doomforge episode audit <episode-dir> [--doom <root>] [--mods <root>] [--json]
```

`episode audit` checks `entry_chapter` existence, `save_slots` (`1..3`), BFS reachability from `entry_chapter` (flagging `EP_UNREACHABLE_ORPHAN_CHAPTER`), transition `to`/`from` IDs and destination `spawn` anchor tags (`EP_TRANSITION_MISSING_SPAWN_ANCHOR`), DFS hub-and-spoke backtracking cycles, `progression_schema` stat caps and typed flags (`bool` / bounded `int`), referenced chapter `.rawmap` SnapMap JSON + format-3 carriers, and deduplicated SHA-256 `unit_closure` across `shared_mods`.

---

### `doomforge vscript`

Query the 784+ Snapmap+ Engine API + 16 SDK Kit visual node catalog, scaffold starter `.studio/{logic,fsm,timelines}/` visual documents, compile visual graphs/state-machines/timelines into idiomatic Lua 5.4.9 + `.sourcemap.json` and comment-preserving 3-way CST-merged `.decl` files, and inspect any hand-authored or generated `.lua` script without modifying disk:

```powershell
doomforge vscript catalog [--query <text>] [--module <name>] [--realm <server|client|shared>] [--json]
doomforge vscript init <mod-dir> --kind <logic|fsm|timeline> --name <slug> [--template <id>] [--target <decl-rel>] [--json]
doomforge vscript compile <doc-json-or-mod-dir> [--mod <mod-dir>] [--all] [--json]
doomforge vscript inspect <lua-path-or-mod-dir> [<rel-lua-path>] [--mod <mod-dir>] [--json]
```

---

### `doomforge worldedit`

From-scratch 3D World & Terrain Builder (`.studio/worlds/<room>.world.json` -> Valve-220 `.map` + full 6-stage SnapMap room module cook):

```powershell
doomforge worldedit init <mod-dir> [--room <name>] [--template <arena_starter|outdoor_canyon|two_floor_facility|empty_grid>] [--json]
doomforge worldedit mutate <mod-dir> [--room <name>] --op <op-json> [--json]
doomforge worldedit sculpt <mod-dir> [--room <name>] [--stroke-op <raise|lower|flatten|smooth|ramp_grade|noise_crags|paint_layer>]
                           [--terrain <id>] [--center <x,y>] [--end <x,y>] [--radius <f>] [--strength <f>] [--target-z <f>] [--layer <0..3>] [--seed <u32>] [--json]
doomforge worldedit preview <mod-dir> [--room <name>] [--hull <monster48|monster96|monster128|botplayer>] [--json]
doomforge worldedit export <mod-dir> [--room <name>] [--json]
```

---

### `doomforge compose`

From-scratch Visual HUD & 3D World-Screen, Enemy & Projectile, Weapon Feel, and Particle/Ribbon/Vector-Field FX Composers (`.studio/{huds,actors,weapons,fx}/<name>.<domain>.json`):

```powershell
doomforge compose init <hud|enemy|weapon|fx> <mod-dir> [--name <slug>] [--template <id>] [--json]
doomforge compose preview <hud|enemy|weapon|fx> [<mod-dir>] [--file <sidecar-json> | --doc-json <json> | --name <slug>] [--json]
doomforge compose compile [<hud|enemy|weapon|fx>] <mod-dir> [--file <sidecar-json> | --name <slug>] [--json]
```

Supported domain starter templates (`16` total):

- **`hud`:** `visor_combat`, `boss_arena_hud`, `arcade_terminal_3d`, `coop_squad_hud`
- **`enemy`:** `kitbash_shield_knight`, `kitbash_cyber_imp`, `custom_rig_boss`, `flying_artillery`
- **`weapon`:** `plasma_burst_rifle`, `tactical_scatter_shotgun`, `arc_rail_cannon`, `melee_crucible`
- **`fx`:** `vortex_portal_fga`, `plasma_muzzle_burst`, `hellfire_updraft`, `gore_blood_mist`

---

### `doomforge code-intel`, `frontier`, and `tune`

Headless `--json` access to Phase 8 Smart Code Intelligence, Frontier Creation Studios (Studios 1..6), and Deep Engine Fine-Tuning Studios (Studios 7..9):

```powershell
# 1. Smart Code Intelligence (263 decl schemas, 860 Lua APIs + 17 kits, .md6 rig symbols, Tier-A lint)
doomforge code-intel <complete|hover|signature|resolve-def|rig-symbols|lint> <mod-dir>
                     [--file <rel-path>] [--line <L>] [--col <C>] [--rig <rel>] [--apply-fixes] [--json]

# 2. Frontier Creation Studios (Studios 1..6: playable, items, kiosk, narrative, atmosphere, director)
doomforge frontier list    <mod-dir> [--studio <playable|items|kiosk|narrative|atmosphere|director>] [--json]
doomforge frontier init    <mod-dir> --studio <S> --subkind <K> --slug <name> [--template <T>] [--json]
doomforge frontier preview <mod-dir> --sidecar <.studio/frontier/...json> [--json]
doomforge frontier compile <mod-dir> --sidecar <.studio/frontier/...json> [--json]

# 3. Deep Engine Fine-Tuning Studios (Studios 7..9: material-paint, choreo, skin-matrix)
doomforge tune material-paint <mod-dir> [--sidecar <rel>] [--slug <name>] [--stroke <json>] [--bake-mega2] [--json]
doomforge tune choreo         <mod-dir> [--sidecar <rel>] [--slug <name>] [--bake-editor-preview] [--json]
doomforge tune skin-matrix    <mod-dir> [--skin <decl-rel>] [--fov <80..130>] [--hands-scale <0.50..1.20>] [--fix-weights] [--json]
```

---

### `doomforge sandbox`

Synthesize a deterministic 1-click ephemeral SnapMap test `.rawmap` (`ind_totally_blank_room_4x` or custom room module) in `%TEMP%\doomforge-sandbox\` (or `--out <path>`) with embedded format-3 Rule-46 mod dependency headers and zero user-folder side effects:

```powershell
doomforge sandbox [<mod-dir>] [--preset <auto|enemy|weapon|prop|gui|module>] [--target <def>] [--out <rawmap>] [--seed <u32>] [--json]
```

---

### `doomforge reload-live` and `doomforge debug`

Pre-gated `< 50 ms` Live-Link hot-reload (`\\.\pipe\snapmap-plus-livelink.<pid>`) and Lua 5.4.9 DAP / `0x32` co-op wire debugging (`\\.\pipe\snapmap-plus-dap.<pid>`):

```powershell
# Runs offline build + audit pre-gate first; aborts before opening pipe if broken
doomforge reload-live [<mod-dir>] [--pid <pid>] [--pipe <path>] [--timeout <ms>] [--no-preserve] [--domain <name> ...] [--json]

# Standard JSON-RPC / DAP requests + netWireStats 0x32 telemetry
doomforge debug <setBreakpoints|continue|next|stepIn|stepOut|stackTrace|scopes|variables|evaluate|netWireStats>
                [--pid <pid>] [--pipe <path>] [--mod <salt>] [--file <scripts/main.lua>] [--line <n> ...]
                [--condition <lua-expr>] [--expr <lua-expr>] [--frame <id>] [--var-ref <id>] [--thread <id>]
                [--content-length] [--timeout <ms>] [--json]
```

---

### `doomforge ui`

Launch the Win32/C++20 + WebView2 + DirectComposition D3D11 Desktop IDE:

```powershell
doomforge ui [<mod-dir>] [--theme <dark|light>] [--warp] [--width <px>] [--height <px>]
```

---

## 2. All 17 `doomforge convert <verb>` Compatibility Shims

Run `doomforge convert list [--json]` or `doomforge convert <verb> help` at any time. Every verb supports `--dry-run --json` to preview planned output paths and conflicts without touching disk:

| # | Verb | Input Formats | Planned Outputs |
|---:|---|---|---|
| 1 | `bmodel` | `.obj`, `.fbx`, `.glb`, `.gltf` | `meshes/<name>.bmodel` |
| 2 | `md6` | Rigged `.fbx`, `.glb`, `.gltf`, or `.obj` | `meshes/<name>.bmd6model`, `.bmd6skl`, `.md6.decl` |
| 3 | `animation` | `.fbx`, `.glb`, `.gltf`, or JSON tracks | `animations/<name>.bmd6anim` |
| 4 | `rebind` | Cooked inline `.bmodel` | `meshes/<name>.bmodel` (or material slot listing) |
| 5 | `breakable` | Multi-piece `.obj`, `.fbx`, `.glb` (`<= 255` pieces) | `meshes/<name>.dmodel`, `decls/breakable/<name>.decl` |
| 6 | `particle` | Low-poly quad `.obj`, `.fbx`, `.glb` (`<= 34` quads) | `meshes/<name>.pmodel` |
| 7 | `collision` | Mesh, capsule JSON, or `.bcm` (`--validate`) | `collision/<name>.bcm` or `map-modules/<id>/_combo/world.bcm` + floor `.bcm` |
| 8 | `sbsp` | Room mesh, `.bcm`, zone JSON, or `.sbsp` (`--validate`) | `<name>.sbsp` or `map-modules/<id>/<id>.sbsp` |
| 9 | `nav` | Room mesh, `world.bcm`, or `.baas_*` (`--validate`) | `map-modules/<id>/<id>.baas_monster48`, `96`, `128` |
| 10 | `module` | Room mesh (`.obj`, `.fbx`, `.glb`, `.bmodel`) | Complete Blueprint module (`decls/snapmoduleinfo/`, `map-modules/`, `.bmodel`, `.bcm`, `.sbsp`, `.baas_*`, `.ambientsh`) |
| 11 | `texture` | `.png`, `.tga`, `.jpg`, `.webp` | `images/<name>.bimage` (+ optional `materials/<name>.decl`) |
| 12 | `material` | Albedo + optional normal / specular / roughness / ORM | `materials/<name>.decl` + four `images/<name>_*.bimage` maps |
| 13 | `vmtr` | DOOM 2016 `virtualtextures/` + atlas material path | `materials/<name>.decl` + extracted `.bimage` / `.mega2` maps |
| 14 | `cubemap` | Directory of 6 square `px, nx, py, ny, pz, nz` faces | `images/<name>.bimage` (+ sky `materials/<name>.decl` with `--sky`) |
| 15 | `decal` | Transparent diffuse + optional `--normal` / `--specular` | `atlases/decals/decals/<name>*.bimage`, `images/decals/<name>*.bimage`, `materials/decals/<name>.decl` |
| 16 | `icon` | Transparent `.png`, `.tga`, `.webp` | `256x256` `images/icons/<name>.bimage` + `materials/icons/<name>.decl` |
| 17 | `wem` | 16-bit PCM `.wav` (`1, 2, 3, 4, 6` channels) | Wwise v113 `<name>.wem` |

---

## 3. Model Context Protocol Server (`doomforge mcp`)

`doomforge mcp [--doom <root>] [--mods <root>]` runs a resident JSON-RPC 2.0 MCP server (`protocolVersion: "2024-11-05"`) over binary `stdin`/`stdout`. It automatically detects and replies in the caller's framing mode (`Content-Length: <N>\r\n\r\n` or newline-delimited JSON-RPC 2.0).

### Exposed MCP Tools (`21` Tools in `tools/list`)

| Tool Name | Required Arguments | Optional Arguments | Purpose |
|---|---|---|---|
| `project_init` | `mod_dir` | `id`, `name`, `author`, `template` | Initialize a `.studio/` Rule-46 mod workspace. |
| `project_inspect` | *(one of `path`, `mod_dir`, `target`)* | `rel_path` | Inspect mod inventory, `.decl`/`.lua`, binary magic header, or stock archive file. |
| `project_patch` | `mod_dir`, `rel_path` | `set` (object or `k=v` array), `write_text`, `actor` | Transactional CST/text patch recorded in `undo.journal`. |
| `project_undo` | `mod_dir` | -- | Revert the last recorded write transaction in `undo.journal`. |
| `asset_cook` | `domain` | `input_path`, `output_path`, `kind`, `usage`, `skeleton_path`, `material_path`, `scale` | Compile models, images, VTs, worlds, lights, `.wem`, `.bnk`, or `.bswf`. |
| `asset_convert` | `verb`, `input_path` | `output_dir`, `mod_dir`, `name`, `scale`, `z_up`, `material`, `portals`, `validate`, `dry_run`, `force` | Execute or `--dry-run` any of the 17 `snapmap-converters` workflows. |
| `mod_build` | `mod_dir` | `write_manifest` | Build Rule-46 bundle and return salt, 64-char SHA-256, file count, size, and placeable flag. |
| `mod_audit` | `mod_dir` | `coop`, `all_installed`, `fix`, `max_layer` | Run the 7-layer offline Build-Check, budget projection, and safe auto-fixes. |
| `mod_sim` | `mod_dir` | `coop`, `ticks`, `loss_pct`, `reorder_pct`, `seed` | Run the embedded Lua 5.4.9 solo or 2-peer co-op chaos simulator. |
| `live_reload` | -- | `mod_dir`, `pid`, `pipe`, `preserve_state`, `timeout_ms` | Pre-validate and send a Live-Link reload/ping frame if DOOM 2016 is running. |
| `doomforge_episode_audit` | `episode_dir` | -- | Run the multi-map `episode.json` continuity, reachability, `.rawmap`, and unit-dedup auditor. |
| `doomforge_sandbox` | -- | `mod_dir`, `preset`, `target_def`, `out_rawmap_path`, `seed` | Synthesize a 1-click ephemeral SnapMap test `.rawmap` in `%TEMP%\doomforge-sandbox\`. |
| `doomforge_live_reload` | -- | `mod_dir`, `pid`, `pipe`, `preserve_state`, `domains`, `timeout_ms` | Pre-gate a mod workspace and push a `< 50 ms` `EndFrame` reload batch over `\\.\pipe\snapmap-plus-livelink.<pid>`. |
| `doomforge_vscript_catalog` | -- | `query`, `module`, `realm` | Query the 784+ Snapmap+ Engine API + 16 SDK Kit + Structural visual node catalog. |
| `doomforge_vscript_compile` | *(one of `path`, `doc_path`, `mod_dir`)* | `mod_dir`, `all` | Validate and compile `.graph.json`, `.state.json`, or `.timeline.json` visual documents into Lua 5.4.9 + sourcemaps and CST-merged `.decl` files. |
| `doomforge_vscript_inspect` | *(one of `lua_path`, `path`, `rel_path`)* | `mod_dir`, `rel_path` | Read-only structural inspection of any `.lua` script (`requires`, `enemies`, `weapons`, `events`, `api_calls`, `realm_summary`, `node_line_map`). |
| `doomforge_world_builder` | `action`, `mod_dir` | `room_name`, `template_id`, `op`, `stroke`, `nav_hull` | Initialize, mutate CSG/volumes, sculpt 3D terrain, preview AAS2 navmesh & traversal arcs, or export `.map` + 6-stage SnapMap room module. |
| `doomforge_compose_entity` | `action` | `domain`, `mod_dir`, `name`, `template_id`, `sidecar_path`, `doc_json` | Initialize, preview, or compile visual `.hud.json`, `.enemy.json`, `.weapon.json`, and `.fx.json` sidecars into Rule-46 assets and co-op Lua scripts. |
| `doomforge_code_intel` | `action` | `mod_dir`, `rel_path`, `buffer_text`, `line`, `col`, `active_rig`, `fix` | Context-aware Decl/Lua/.map/.fga/JSON completions, signature help, hover docs, Ctrl+Click definition & visual-node resolution, `.md6` rig symbols, and `< 8 ms` Tier-A lints + quick-fixes. |
| `doomforge_frontier_studio` | `studio`, `action`, `mod_dir` | `subkind`, `slug`, `template_id`, `sidecar_path`, `payload` | Author, simulate (`< 12 ms` preview), and compile any of the 6 Frontier Studios (`playable`, `items`, `kiosk`, `narrative`, `atmosphere`, `director`). |
| `doomforge_deep_tune` | `domain`, `action`, `mod_dir` | `target_path`, `params` | Headlessly drive Studios 7, 8, and 9 (`material_mixer` 5-channel mask paint & `.mega2` bake, `choreographer` sync guard & pose-baked `.bmodel`, `skin_matrix` 10-weapon FOV clip audit & 91-joint weight normalizer). |

### Exposed MCP Resources (`resources/list` & `resources/read`)

- `doomforge://info/server` -- Server version, warm DOOM 2016 install detection status, `doom_root`, `mods_root`, converter count (`17`), and tool count (`21`).
- `doomforge://catalog/converters` -- Full catalog of all 17 converter verbs, inputs, outputs, and examples.
- `doomforge://catalog/templates` -- Catalog of all 7 Rule-46 project starter templates.
- `doomforge://stock/<resource_path>` -- Query existence and byte size of any stock resource inside DOOM 2016's `gameresources` / `snap_gameresources` archives.
