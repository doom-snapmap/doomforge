# Optional Blender & TrenchBroom DCC Bridges

Core `doomforge.exe` compiles `.glb`/`.gltf`, `.fbx`, `.obj`, and `.map` files natively with zero external software required. For 3D artists and level designers working interactively in **Blender** or **TrenchBroom**, Doomforge ships two optional first-party live-sync integrations under `integrations/` (packaged automatically into `dist\doomforge\integrations\` by `package.ps1`).

---

## 1. Blender `4.2 - 5.3+` Bridge (`io_snapmap_studio`)

**Source:** `integrations/blender/io_snapmap_studio/`  
**Packaged Extension ZIP:** `dist\doomforge\integrations\blender\io_snapmap_studio.zip`

`io_snapmap_studio` is a pure-Python Blender `4.2+` extension (`schema_version = "1.0.0"`, compatible with Blender `4.2`, `4.4`, and `5.3+` including layered Action/Slot animation APIs) with zero binary `.pyd` dependencies.

### Installation in Blender

1. Run `powershell -NoProfile -ExecutionPolicy Bypass -File package.ps1` (or zip `integrations/blender/io_snapmap_studio`).
2. Open Blender (`4.2` through `5.3+`) -> **Edit -> Preferences -> Get Extensions** (or **Add-ons**).
3. Click the top-right chevron menu -> **Install from Disk...** and select `dist\doomforge\integrations\blender\io_snapmap_studio.zip`.
4. Open the 3D Viewport `N`-panel -> **Doomforge** tab and point **Mod Workspace** at your Doomforge mod folder.

### Capabilities & 1-Click Preflight Auto-Fixes

- **Scale & Unit Helpers (`52.493438` DOOM Units / Meter):** Exports standard metric Blender scenes directly at DOOM 2016 engine scale without manual rescaling in your `.blend` file.
- **DOOM 2016 Preflight Audit & 1-Click Auto-Fix Operators:**
  - **4-Weight Skin Pruner (`fix_skin_4w_objects`):** Prunes skinned vertices exceeding DOOM 2016's `MD6_MAX_WEIGHTS_PER_VERT = 4` hardware skinning limit and renormalizes weights to `1.0`.
  - **248-Joint Rig Budget Folder (`fix_rig_248_objects`):** Marks excess non-deforming, twist, IK/FK helper, and leaf bones with `snapmap_fold_on_cook = True` so `MD6Doc` folds them non-destructively into parent bones on cook without mutating your Blender rig.
  - **Surface Vertex & Portal Checks:** Flags static meshes approaching `.bmodel`'s `65,535`-vertex per-surface index limit and verifies `512x256` SnapMap doorway portal clearances.
- **Authoring Helper Empties:** Spawns pre-configured helper empties for MD6 bone sockets (`socket_*`), `wound3Pos` living-gore clipping spheres (`gore_sphere_*`), SnapMap Toybox placement AABBs, and `512x256` cardinal doorway portals.
- **`< 500 ms` Named-Pipe Live Sync:** Clicking **Sync Collection to Doomforge** exports the active collection to `.studio/sources/<collection>.glb` carrying `extras.snapmap_studio` glTF metadata and notifies `\\.\pipe\doomforge-<hash16>`, triggering an immediate 3-way CST-preserving re-cook and 3D viewport refresh in Doomforge (and `< 50 ms` Live-Link push if DOOM 2016 Auto-Sync is enabled).

---

## 2. TrenchBroom v8 Bridge (`DOOM2016_SnapmapPlus`)

**Source:** `integrations/trenchbroom/SnapmapPlus/` (`GameConfig.cfg`, `SnapmapPlus.fgd`, `install_trenchbroom.ps1`)  
**Packaged Bundle:** `dist\doomforge\integrations\trenchbroom\DOOM2016_SnapmapPlus\`

Allows level designers to block out, texture, and light custom **DOOM 2016 SnapMap Blueprint Room Modules** on crisp integer DOOM grids (`16`, `32`, `64`, `128`, `256`, `384`, `512` units).

### Installation

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\integrations\trenchbroom\SnapmapPlus\install_trenchbroom.ps1
```

When invoked without `-TargetDir`, `install_trenchbroom.ps1` installs `GameConfig.cfg` and `SnapmapPlus.fgd` directly into `%APPDATA%\TrenchBroom\games\DOOM2016_SnapmapPlus\` and procedurally generates `Icon.png` plus crisp color-coded `256x256` `tools/*.png` utility proxy textures (keeping zero binary PNGs committed in Git).

### Brush Formats, Tool Materials & FGD Entities

- **Dual `.map` Format Support:** Supports both TrenchBroom's UV-locked **`Valve` (`Valve 220`)** format and classic idTech **`Doom3` (`brushDef3`)** `.map` files.
- **Multi-Mask `BCM8` Tool Textures:**
  - `tools/caulk` -- Compiles `0x01` solid structural collision while stripping unseen faces from the render `.bmodel`.
  - `tools/nodraw` -- Strips faces from both render geometry and collision.
  - `tools/clip_player` / `tools/clip_monster` -- Invisible player or AI movement blockers.
  - `func_clip` + `tools/clip_shoot_through` (or `*grate*` / `*railing*` surface names) -- Compiles **`0x18` (`PLAYERCLIP | MONSTERCLIP`)** collision so catwalk railings, iron bars, and stair-smoothing ramps block players and demons while allowing bullets, pellets, and projectiles to pass cleanly.
  - `tools/sky` -- Marks open exterior ceilings for linear skybox dome emission.
- **Point & Brush Entities (`SnapmapPlus.fgd`):**
  - `info_snap_portal` -- Marks cardinal (`0 / 90 / 180 / 270 deg`) `512x256` or `384x256` SnapMap doorway portals for automatic CSG wall cutting and AAS2 portal seam joining.
  - `light` / `light_spot` -- Carries explicit **`mobility`** (`static` bake-only `0`-cost GI, `stationary_unshadowed`, `stationary_shadowed` hero `1`-slice spot / `6`-slice point, or `dynamic`), color, intensity, and radius for Doomforge's `OIDN` + 3-basis RNM light baker.
  - `light_probe` -- Specular `128x128` `BC6H_UF16` scene-captured cubemap probe anchor.
  - `volume_flight` (`tools/trigger_flight`) -- Compiles `0x4000` `volume_flight_N.bcm` 3D navigation volumes for flying demons (Cacodemon, Lost Soul, custom flyers).
  - `snd_zone` -- Acoustic room/corridor volume compiled into multi-zone `SND v11` `.sbsp`.
  - `ai_traversal_link` -- Authors off-mesh `climb`, `jump`, `drop`, or `vault` `AAS2` `traversalPoints` between elevations.

### Compiling a TrenchBroom `.map` into a Mod Workspace

Save your `.map` under `<mod-dir>\.studio\sources\rooms\<room>.map` (where Doomforge's `ReadDirectoryChangesW` watcher automatically detects and re-cooks it through `WorldDoc`), or compile headlessly from the CLI:

```powershell
doomforge cook world --input .\.studio\sources\rooms\chamber.map --out-dir .\map-modules\chamber --name chamber --snap-portals --all-aas --json
```
