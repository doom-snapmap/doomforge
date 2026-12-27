# Doomforge Architecture

Doomforge (`doomforge.exe`) is a single-binary Win32 C/C++20 application combining an interactive WebView2 + DirectComposition D3D11 authoring IDE, native DOOM 2016 (`13954591`) binary compilers, a 7-layer offline verifier, an offscreen visual oracle, and a resident Model Context Protocol (`doomforge mcp`) server.

---

## 1. Repository Layout & Zero-Drift `libsnapmap_core` Parity

```text
doomforge/
+-- build.ps1, package.ps1           # Incremental MSVC x64 build & portable dist/ packager
+-- third_party/
|   +-- snapmap_format/              # Vendored pure Format-2/SDK/Lua/Zstd/studio.css slice
|   +-- cgltf/, ufbx/                # Single-file MIT glTF 2.0/GLB & FBX 7.x readers
|   +-- stb/, tinyexr/, bc7enc_rdo/  # Image/audio readers, TrueType SDF, SIMD BC1-BC7 encoders
|   \-- idjxr/                       # BSD-2 JPEG XR / DOOM 2016 HDP virtual-texture codec
+-- src/
|   +-- core/                        # Warm archive bridge, .studio/ CST 3-way merger, undo, IPC, livelink
|   +-- cook/                        # Native C/C++20 compilers (model, image, world, light, audio, swf)
|   +-- audit/                       # Unified 7-layer offline idTech 6 Build-Check (< 600 ms cold)
|   +-- sim/                         # Embedded C Lua 5.4.9 engine-parity & 2-peer co-op simulator
|   +-- render/                      # D3D11 + WARP 7-.rp HLSL SM5 viewport & 15-80 ms render-sheet
|   +-- workbenches/                 # C++20 JSON-RPC authoring backends for all visual workbenches
|   +-- episode/                     # Multi-map episode.json continuity auditor & sandbox arena
|   +-- importers/                   # Clean-room local game importers (stock2016, eternal, darkages, doom3, codwaw)
|   +-- cli/                         # Headless --json CLI, 17 convert shims, and stdio MCP server
|   \-- ui/                          # Win32/C++20 WebView2 desktop shell & studio.css frontend
+-- integrations/                    # Blender 4.2-5.3+ (io_snapmap_studio) & TrenchBroom bridges
\-- tests/                           # Auto-discovered parallel native C/C++20 regression suites
```

### Zero-Drift Runtime Sharing (`libsnapmap_core`)

Doomforge never forks or re-implements Snapmap+'s runtime rules. `build.ps1` compiles Rule-46 packaging (`modbundle`, `SH_MB_RULES = 46`), Graphics & Entity SDK compilers (`sdk*`, `modlook`, `modprog`), content-addressed unit slicing (`modunit`), 7-mode serving parity (`modserve` with `-DSH_MODSERVE_PURE`), format-3 `.rawmap` carriers (`map_carrier`, `modmanifest`), 12-counter SnapMap budget math (`budget_table` with `-DSH_BUDGET_TABLE_PURE`), cheat/realm tables (`cheatkeep`), stock archive readers (`archive_index`, `modstock`), and embedded **Lua 5.4.9** directly from the vendored `third_party/snapmap_format` slice (synced via `tools/sync_format_sdk.ps1`).

If a mod builds and passes `doomforge audit`, it is guaranteed byte-and-rule compatible with the in-game `xinput1_4.dll` runtime.

---

## 2. The Non-Clobbering `.studio/` Workspace & 3-Way CST Merger

Every Doomforge project is a standard Rule-46 Snapmap+ mod folder (`mod.json`, `entities/`, `materials/`, `meshes/`, `animations/`, `map-modules/`, `sounds/`, `movies/`, `scripts/`) augmented by an excluded `.studio/` sidecar workspace (`modui.c` ignores `.studio/` during game scans):

```text
<mod-dir>/
+-- mod.json                         # Rule-46 metadata & 8-character lowercase alphanumeric salt
+-- entities/, materials/, scripts/  # Human-editable text declarations & Lua 5.4 scripts
+-- meshes/, images/, sounds/        # Cooked DOOM 2016 binary resources
\-- .studio/
    +-- project.json                 # Template & workspace preferences
    +-- sources/                     # Imported raw DCC sources (.glb, .fbx, .map, .wav, .ui.json)
    +-- recipes/                     # Non-destructive MD6Doc, WorldDoc, Audio & GUI compile stacks
    +-- ledger/cook-state.json       # Last-cooked base text snapshots & SHA-256 ledger
    \-- local/
        +-- undo.journal             # Multi-actor transactional Ctrl+Z undo log
        +-- redo.journal             # Multi-level Ctrl+Y redo stack
        \-- proposals/               # Staged AI Before/After change proposals
```

### Comment-Preserving 3-Way Structural CST Merger (`df_cst_merge_3way`)

Traditional game asset cookers overwrite `.decl` files on re-import, wiping out hand-tuned combat numbers, sound references, and author comments. Doomforge solves this via a Concrete Syntax Tree (CST) 3-way structural merger:

1. Whenever a compiler or importer generates a declaration, it records the generated text as **`base`** in `.studio/ledger/cook-state.json`.
2. If the author or an AI agent hand-edits `entities/enemy.decl` (adding comments or tweaking `health 750`), that on-disk file is **`ours`**.
3. When the author later re-exports geometry or re-runs a workbench stage producing **`theirs`**, `df_ledger_merge_or_write_cooked` merges `(base, theirs, ours)` at the CST key-path level -- updating newly cooked socket/mesh keys from `theirs` while preserving every hand-authored key, comment, and formatting choice in `ours`.

Every write through the IDE, CLI (`doomforge patch`), workbenches, or MCP (`project_patch`) appends a prior-image record to `.studio/local/undo.journal` tagged with the actor name (`ide`, `cli`, `mcp`, `blender`), making both human and agent edits 1-keystroke undoable.

---

## 3. Native C/C++20 Compilers (`src/cook/`)

All binary asset compilation runs in native C/C++20 with zero external toolchains:

- **Models & Skeletal MD6 (`src/cook/model/`):** Compiles `.glb`/`.gltf` (`cgltf`), `.fbx` (`ufbx`), and `.obj` into static `.bmodel` (`<= 65,535` vertices/surface auto-chunking + material `rebind`), skinned `.bmd6model` + `.bmd6skl` (`MS\x02\x0e`, `<= 255` joints, `<= 4` normalized weights/vertex, `8 < nj < 24` joint-table padding), quantized R1 `.bmd6anim` (`MA\x02&`, `<= 248` animated joints), 1-surface-per-hull `.dmodel` breakables (satisfying Vulkan 256-byte UBO alignment), and `.pmodel` (`\x01LMP`) static particle meshes.
- **Images & Virtual Textures (`src/cook/image/`):** Encodes `BIM\x07` `.bimage` files across `RGBA8`, `RGBA16F` (Graphics SDK look parameter blocks), `BC1`, `BC3`/`FMT_DXT5`, `BC4`, `BC5`, `BC6H_UF16` (HDR cubemap lightprobes), and `bc7enc_rdo` `BC7`, with automatic PBR metallic-roughness to idTech 6 specular-smoothness swizzling, normal-map green-channel orientation, and `idjxr` HDP `.vmtr`/`.mega2` 12-level quadtree packing.
- **Worlds, Multi-Mask `BCM8`, 8-Class `AAS2` & `SBSP` (`src/cook/world/`):** Parses `Valve 220` and `brushDef3` `.map` files as well as 3D meshes; compiles multi-mask `BCM8` collision (`0x01` solid structural, `0x18` shoot-through player+monster clip for grates/railings, `0x10` monsterclip, `0x4000` flight volumes, auto-splitting KD leaves to obey DOOM's `<= 928`-byte visited-bitset scratch buffer), all 8 native `AAS2` v3.29 navigation classes (`.baas_monster48`, `96`, `128`, `.baas_botplayer`, `.baas_player`, etc.) with 4-yaw `512x256` portal seam joins and off-mesh `traversalPoints`, and multi-zone `SND\x0b` v11 `.sbsp` acoustic trees.
- **Hybrid Path-Traced `OIDN` & 3-Basis RNM Lighting (`src/cook/light/`):** Evaluates multi-bounce raytraced indirect lighting with auxiliary Albedo + World-Normal feature denoising, emitting 9-band fp16 `.ambientsh` (`0x21155702`) octrees, scene-captured `128x128` 7-mip `BC6H_UF16` specular `lightprobes`, backward-compatible 3-basis directional Radiosity Normal Mapping (`vertex.color` + `vertex.color2` -> `vofi_TexCoord8..9`), and worst-case camera-frustum shadow-slice audits (`<= 256` default, `819` GL / `1,024` VK extended caps).
- **Zero-Wwise Audio (`src/cook/audio/`):** Encodes `.wav`, `.ogg`, and `.flac` directly into Wwise v113 `.wem` (`0x0002` 4-bit IMA ADPCM with `cbSize = 6`, or `0x0001` PCM16) and topological `BKHD` v113 (`0x71`) `.bnk` soundbanks (`DIDX`, `DATA`, `HIRC` Sound -> RanSeqCntr -> Action -> Event order) without Wwise authoring software.
- **Scaleform `BSW v23` GUIs (`src/cook/swf/`):** Compiles declarative `.ui.json` (and raw `.swf`) into big-endian `BSW\x17` (v23) `.bswf` streams paired with mandatory `FMT_DXT5` `.bimage` atlases for 2.5D visor overlays and interactive `idGuiEntity` in-world touchscreens.

---

## 4. Unified 7-Layer Offline Build-Check & Co-op Simulator

`df_audit_mod` (`doomforge audit`) evaluates any raw or `.studio/` mod workspace in **`< 600 ms` cold / `< 150 ms` warm** (backed by an 8-slot thread-safe tree-digest cache) across 7 deterministic layers:

1. **Layer 1 -- Packaging & SDK Parity:** Rule-46 `sh_mb_build` manifest validation, 8-char salt check, `modlook` Graphics SDK compilation, Entity SDK expansion, and Lua 5.4 syntax + `api = 1` header check.
2. **Layer 2 -- Declaration Grammars:** Reflected `idDeclTypeInfo` brace-grammar checks (covering 326 `.tdef` types plus `ebolt`, `flare`, `ribbon`, `voiceover`, `walkIK`, `goreGraph`, `gorewounds`, `goreBehavior`) and all 16 custom `idLexer` grammars (`idDeclAF` ragdoll body/hinge axis alignment & `<= 25.1 u` anchor stretch, `animWeb`, `md6Def`, `particle`, `fx`, `material`, `sound`).
3. **Layer 3 -- Binary Codecs & Cross-Asset Closure:** Magic/version/alignment verification across all binary assets, per-rig bone-socket existence across both combat and `*_snapeditor.md6` preview rigs, `opaque_alpha_card_hazard` mip coverage histograms, `basicemissive` zeroed `color2` detection, particle flipbook `last_row_frame` bounds, 1-surface `.dmodel` Vulkan UBO alignment, and `BCM8` `<= 928 B` bitset scratch limits.
4. **Layer 4 -- 7-Mode Serving & Multi-Mod Collision Parity:** Runs `libsnapmap_core`'s `modserve` parity checks and optional cross-mod namespace collision detection across `%LOCALAPPDATA%\snapmap-plus\mods`.
5. **Layer 5 -- Skeletal-Coupled Solo Lua 5.4.9 Runtime:** Executes a 60-tick embedded Lua 5.4.9 simulation coupled to actual `.bmd6anim` bone poses and frame events (`ae_aIPullTrigger`).
6. **Layer 6 -- 2-Peer Host/Client Co-op Chaos & `0x32` Wire Guard:** Simulates a 2-peer Host + Client session under packet loss and reordering (`df_sim_mod`), enforcing `cheatkeep.h` server/client API realm boundaries, `8,000`-byte reliable-queue headroom, and deterministic state convergence.
7. **Layer 7 -- Static 12-Counter SnapMap 5-Meter Budget & Engine Pools:** Projects exact `budget_table.c` ratios across `MEMORY`, `NETWORK`, `OBJECTS` (accounting for retail `13954591`'s swapped `OBJECTS`/`MEMORY` HUD labels), `DEMONS`, and `DECALS`, plus hard `Error6` pool margins (`16,382` entities, `16,384` renderModels, `4,096` renderLights) and Vulkan/OpenGL shadow-atlas slice budgets.

Diagnostics carry stable machine codes and optional `suggested_fix` payloads applied deterministically via `doomforge audit --fix`.

---

## 5. Swapchainless D3D11 + WARP `.rp` Visual Oracle (`src/render/`)

Offline binary checks cannot see visual regressions unless pixels and world-space transforms are rendered. `libstudio_render` translates Snapmap+'s 7 platform render programs (`layered`, `particle`, `hair`, `ribbon`, `modelframes`, `softsurface`, `refraction`) to HLSL Shader Model 5 and renders multi-angle contact sheets (`enemy-sheet`, `weapon-sheet`, `module-sheet`, `prop-sheet`, `hud-sheet`) in **`15-80 ms`** on hardware D3D11 GPUs or headless CI's `D3D_DRIVER_TYPE_WARP` software rasterizer.

Passing `--assert` evaluates automated pixel and geometric anomaly assertions catching all 6 historical playtest fault classes offline:
- Opaque black alpha-card borders (`black_alpha_card_border_pct`),
- Zeroed `color2` dark emissive surfaces (`max_emissive_luminance`),
- Unbound socket FX spawning at `(0, 0, 0)` actor feet (`fx_at_feet_detected`),
- Premature quickdraw weapon fire while barrel is pitched into the floor (`first_fire_muzzle_pitch_deg`),
- Clipped or microscopic SnapMap Toybox preview AABBs (`editor_aabb_fill_ratio`), and
- `0x01` solid grates blocking ballistic hitscan rays instead of `0x18` shoot-through (`solid_grate_ballistic_blocked`).

`doomforge bake-icon` uses the same renderer over dual black/white backdrops to extract exact analytical alpha mattes for `256x256` `FMT_DXT5` Toybox icons without needing a live game capture.

---

## 6. Named-Pipe IPC, `< 50 ms` Pre-Gated Live-Link & Lua DAP

Doomforge uses four lightweight Win32 loopback named pipes (zero TCP sockets, zero background daemons, zero firewall prompts):

| Named Pipe | Direction | Protocol & Role |
|---|---|---|
| `\\.\pipe\doomforge-<hash16>` | CLI / MCP / Blender / TrenchBroom -> Doomforge IDE | Per-workspace co-editing bus (`<hash16>` = first 16 hex chars of canonical workspace SHA-256). Coordinates `ReadDirectoryChangesW` expected-SHA self-write suppression, `Ctrl+Z`/`Ctrl+Y`, live DCC `.glb`/`.map` re-cooks (`< 500 ms`), and Split-Viewport Before/After AI Proposal Review. |
| `\\.\pipe\doomforge-studio` | Snapmap+ Studio (`Mods` tab) -> Doomforge IDE | Receives `{"cmd":"openWorkspace","modDir":"..."}` when the user clicks **`Open in Doomforge`** on a local mod inside DOOM 2016, switching the active Doomforge workspace and focusing the window without `CreateProcess` or `ShellExecute`. |
| `\\.\pipe\snapmap-plus-livelink.<pid>` | Doomforge (`df_livelink_push`) -> DOOM 2016 (`xinput1_4.dll`) | **Mandatory Offline Pre-Gate:** Runs `df_core_build_mod` + `df_audit_mod` *before* opening the pipe. If any binary header, `.decl` grammar, or Lua chunk is invalid, Doomforge aborts immediately so DOOM's `ResourceGenericLoad` never triggers `ResourceReconstruct` (`staticResource == 4 -> 1` lifetime demotion). On pass, pushes `{"op":"reload","modDir":"...","preserveState":true,"domains":[...]}` drained at DOOM's main-thread `EndFrame` barrier inside Process Heap 0 in **`1..35 ms` (`< 50 ms`)**. |
| `\\.\pipe\snapmap-plus-dap.<pid>` | Doomforge (`df_dap_request`) / VS Code -> DOOM 2016 (`script_debug.c`) | Standard JSON-RPC / Debug Adapter Protocol (`setBreakpoints`, `continue`, `next`, `stepIn`, `stepOut`, `stackTrace`, `scopes`, `variables`, `evaluate`, plus `netWireStats`). Enforces solo-dev gating (`sh_script_dev_locked() == 0`), O(1) line bitsets (0% overhead when detached), and `m->wall_start += (qpc() - t_pause)` watchdog clock compensation so pausing at a breakpoint never trips the `5,000 ms` script watchdog. |
