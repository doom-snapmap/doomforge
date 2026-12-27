# Doomforge

**Doomforge** (`doomforge.exe`) is the standalone desktop mod authoring IDE, native C/C++20 asset compiler, 7-layer offline idTech 6 build-check verifier, offscreen D3D11/WARP 3D render-sheet oracle, multi-map campaign auditor, and headless CLI / Model Context Protocol (`doomforge mcp`) suite for **DOOM (2016)** and **Snapmap+**.

It unifies visual authoring for human creators and deterministic `--json` / MCP automation for AI agents over one shared Rule-46 mod folder + `.studio/` non-destructive workspace format, with zero Python or external SDK installation required.

---

## Product Boundary with Snapmap+ Studio

Doomforge and Snapmap+ Studio are completely independent applications that share only one contract: **a Format-2 mod folder on disk**. Neither app requires the other to be installed or running.

| Surface | Primary Responsibility |
|---|---|
| **Doomforge (`doomforge.exe`)** | Standalone offline desktop authoring IDE, native DCC asset compilers (`.glb`, `.fbx`, `.obj`, `.map`, `.png`/`.exr`, `.wav`/`.ogg`/`.flac`, `.ui.json`), clean-room local cross-game importers, 7-layer offline Build-Check, embedded Lua 5.4 Host/Client co-op simulator, D3D11/WARP 3D viewport & `render-sheet` visual oracle, OIDN/RNM room light baking, multi-map `episode.json` continuity auditing, 1-click ephemeral Sandbox Arena synthesis, and headless CLI / MCP automation. Output is a saved mod folder on disk (`Save`, `Save Mod As...`). |
| **Snapmap+ Studio (`snapmap-plus-ui.dll`)** | In-game SnapMap map & entity companion window (`Entities`, `Timelines`, `Console`, and `Mods` tabs), owning mod loading from disk, Workshop browsing, mod enable/disable toggles, Ed25519 publishing keys, screenshots, and Workshop release publishing. |

---

## Quickstart

### 1. Build from Source (Zero Python or CMake Required)

Requires 64-bit Windows 10/11 and **Visual Studio 2022 Build Tools** (Desktop development with C++):

```powershell
git clone --recurse-submodules https://github.com/doom-snapmap/doomforge.git
cd doomforge

# Incremental MSVC x64 build -> build\doomforge.exe
powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1

# Run all offline C/C++20, WARP D3D11, CLI, and MCP test suites
powershell -NoProfile -ExecutionPolicy Bypass -File tests\run-tests.ps1

# Assemble portable dist\doomforge\ bundle (exe + WebView2Loader.dll + Blender/TrenchBroom bridges)
powershell -NoProfile -ExecutionPolicy Bypass -File package.ps1
```

### 2. Launch the Desktop IDE

Double-click `doomforge.exe` in File Explorer (or drag a mod folder / `mod.json` onto it), or run from a terminal:

```powershell
.\build\doomforge.exe
.\build\doomforge.exe C:\Users\<you>\AppData\Local\snapmap-plus\mods\my-mod
.\build\doomforge.exe ui C:\Users\<you>\AppData\Local\snapmap-plus\mods\my-mod
```

### 3. Headless CLI & Offline Verification

Every CLI subcommand supports `--json` for deterministic scripting and CI gating:

```powershell
# Scaffold a new Rule-46 enemy, weapon, module, hud, skin, or prop workspace
doomforge init .\my-demon --name "Sentinel Bruiser" --author "YourName" --template enemy --json

# Run the 7-layer offline idTech 6 Build-Check (< 600 ms cold / < 150 ms warm)
doomforge audit .\my-demon --coop --json

# Run the embedded Lua 5.4.9 2-peer Host/Client co-op chaos simulator
doomforge sim .\my-demon --coop --ticks 300 --json

# Render an offscreen multi-angle D3D11/WARP contact sheet with visual anomaly assertions
doomforge render-sheet .\my-demon --preset enemy-sheet --assert --out .\sheet.png --json

# Synthesize a 1-click ephemeral SnapMap test arena in %TEMP%\doomforge-sandbox\
doomforge sandbox .\my-demon --preset enemy --json

# Scaffold, compile, and inspect Phase 6 visual logic graphs, AI state machines, and frame timelines
doomforge vscript init .\my-demon --kind fsm --name boss_brain --template enemy-boss --json
doomforge vscript compile .\my-demon --all --json

# Compose from-scratch HUDs, kitbashed/custom-rigged enemies, weapon feel curves, FX, and 3D worlds
doomforge compose init enemy .\my-demon --name aegis_knight --template kitbash_shield_knight --json
doomforge compose compile enemy .\my-demon --name aegis_knight --json
doomforge worldedit preview .\my-demon --room arena_01 --hull monster48 --json

# Query smart code intelligence, Frontier Creation Studios (1..6), and Deep Fine-Tuning (7..9)
doomforge code-intel complete .\my-demon --file scripts/main.lua --line 1 --col 1 --json
doomforge frontier list .\my-demon --studio playable --json
doomforge tune material-paint .\my-demon --slug uac_armor --bake-mega2 --json
doomforge tune choreo .\my-demon --slug hk_sync --bake-editor-preview --json
doomforge tune skin-matrix .\my-demon --skin player/skins/praetor.decl --fov 110 --fix-weights --json

# Save a standalone copy or clean Format-2 mod folder (omitting .studio metadata)
doomforge save-as .\my-demon "$env:LOCALAPPDATA\snapmap-plus\mods\my-demon" --clean --json
```

### 4. s&box-Style Game Mounts (`mounts/`)

Doomforge ships clean-room, community-contributable **Game Mounts** modeled after s&box under [`mounts/`](mounts/README.md) (`doom2016`, `doom_eternal`, `doom_dark_ages`, `doom3`, and `cod_waw`). Mounts discover your own local game installs (Steam VDF, env vars, or gitignored `.local/local-paths.md`) and never redistribute copyrighted game assets or proprietary codec DLLs:

```powershell
doomforge mount list --json
doomforge mount packages --json
doomforge mount catalog doom_eternal --filter arachnotron --json
doomforge mount import doom3 models/md5/monsters/imp/imp.md5mesh --into .\my-mod --json
doomforge mount build doom_eternal marauder --out .\.local\mods\marauder --json
```

### 5. `snapmap-converters` Compatibility Shims

Doomforge supersedes the standalone `snapmap-converters` scripts with built-in native C/C++20 commands for all 17 workflows (`bmodel`, `md6`, `animation`, `rebind`, `breakable`, `particle`, `collision`, `sbsp`, `nav`, `module`, `texture`, `material`, `vmtr`, `cubemap`, `decal`, `icon`, `wem`):

```powershell
doomforge convert list
doomforge convert module room.obj .\my-mod --name hall --z-up --portals four_way --dry-run --json
```

### 6. Resident Model Context Protocol (`doomforge mcp`) Server

AI coding assistants and studio tools can attach to Doomforge's resident binary-stdio JSON-RPC 2.0 MCP server (keeping DOOM 2016 archive indexes warm across calls):

```json
{
  "mcpServers": {
    "doomforge": {
      "command": "C:\\path\\to\\doomforge.exe",
      "args": ["mcp"]
    }
  }
}
```

---

## Documentation

- [Architecture & Non-Clobbering `.studio/` Engine](docs/ARCHITECTURE.md) -- `libsnapmap_core` parity, 3-way CST merger, 7-layer Build-Check, D3D11/WARP `.rp` visual oracle, and Live-Link / DAP IPC.
- [Visual Authoring Workbenches](docs/WORKBENCHES.md) -- Guide to all 8 authoring domains (`Materials & FX`, `Actors / Ragdolls / Living Gore`, `Weapons & Skins`, `Audio & Lip-Sync VO`, `Worlds & OIDN/RNM Lighting`, `HUD, idf+ Fonts & 3D GUIs`, `Gameplay & Prefab Kits`, and `Multi-Map Episodes`).
- [CLI, Converter Shims & MCP Reference](docs/CLI_AND_MCP.md) -- Complete `--json` CLI command flags, all 17 `convert <verb>` shims, and all 21 `doomforge mcp` tool schemas.
- [Blender & TrenchBroom Bridges](docs/DCC_BRIDGES.md) -- Optional Blender `4.2-5.3+` (`io_snapmap_studio`) and TrenchBroom v8 (`GameConfig.cfg` + `SnapmapPlus.fgd`) live-sync workflows.
- [Contributing & Clean-Room Policy](docs/CONTRIBUTING.md) -- Clean-room ground rules, pure 7-bit ASCII & zero-binary CI gates, commit style, and test runner guide.

---

## License

MIT License (see [LICENSE](LICENSE)). Vendored third-party libraries under `third_party/` retain their respective permissive MIT, BSD-2-Clause, Apache-2.0, and Public Domain / Unlicense notices. No copyrighted game assets are distributed in this repository.
