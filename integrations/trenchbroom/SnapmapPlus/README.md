# TrenchBroom Integration for DOOM 2016 (Doomforge & Snapmap+)

First-party TrenchBroom v8 game configuration (`GameConfig.cfg`) and Forge Game Data (`SnapmapPlus.fgd`) for authoring native **DOOM 2016 SnapMap Blueprint Room Modules**.

## Features

- **Dual `.map` Format Support:** Author fresh chambers in TrenchBroom's UV-locked `Valve` (`Valve 220`) format or open existing idTech 4/6 `Doom3` (`brushDef3`) `.map` files directly on native integer DOOM grid units (`16`, `32`, `64`, `128`, `256`, `384`, `512`).
- **Multi-Mask `BCM8` Collision Routing:**
  - `tools/caulk` seals `0x01` solid structural collision while stripping unseen faces from the render `.bmodel`.
  - `tools/nodraw` strips faces from both render and collision.
  - `func_clip` with `tools/clip_shoot_through` (or visible `*grate*` / `*railing*` materials) compiles to **`0x18` (`PLAYERCLIP | MONSTERCLIP`)** so iron bars, railings, and stair-smoothing ramps block players and demons while letting bullets and projectiles pass cleanly.
  - `tools/trigger_flight` / `volume_flight` compiles `0x4000` `volume_flight_N.bcm` volumes for flying demons.
  - `snd_zone` compiles multi-zone `SND v11` `.sbsp` room acoustics.
- **Zero Committed Binary PNGs:** `install_trenchbroom.ps1` (and `generate_proxies.py`) procedurally generate `Icon.png` and crisp color-coded `256x256` `tools/*.png` utility proxy textures at install or package time.

## Installation

```powershell
powershell -ExecutionPolicy Bypass -File .\install_trenchbroom.ps1
```

To compile a `.map` directly into a SnapMap Blueprint module directory:

```powershell
doomforge.exe cook world --input chamber.map --out-dir .\map-modules\chamber --name chamber --snap-portals --all-aas
```
