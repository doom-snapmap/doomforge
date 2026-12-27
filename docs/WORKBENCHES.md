# Visual Authoring Workbenches

Doomforge's desktop IDE (`doomforge ui`) follows the shared `studio.css` design language established by Snapmap+ Studio: a quiet top menubar (`File`, `Tools`, `View`, `Settings`, active workspace switcher, `Reload in DOOM`, and `Verify`), a left project tree, an unobstructed full-height D3D11 3D viewport with a single shading-pass selector (`Lit PBR`, `Alpha & Backface Check`, `Emissive HDR`, `Collision Masks`, `Navigation Mesh`, `Wireframe & UVs`), and a right-hand inspector split cleanly into **`Visual` | `Logic` | `Timeline` | `Code` | `Properties`** sub-tabs.

Every visual workbench control routes through `df_wb_dispatch` (`src/workbenches/`) and writes non-destructive JSON recipes under `.studio/recipes/` plus comment-preserving 3-way CST merges (`df_ledger_merge_or_write_cooked`), so switching freely between **`Visual`** sliders, **`Code`** text editing, and **`Properties`** never clobbers your work.

---

## 1. Materials & FX Workbench (`Materials & FX`)

Combines physical material authoring, virtual-texture board packing, and multi-stage particle/FX timelines under an inline mode selector (`Material & Shader` vs `FX & Particles`):

- **PBR-to-idTech 6 Material Baker:** Drag-and-drop standard metallic-roughness or ORM textures; Doomforge automatically swizzles them into DOOM 2016's specular + smoothness channels, converts DirectX/OpenGL normal-map green orientation, checks `basicemissive` `color2` luminance, and prevents `opaque_alpha_card_hazard` black borders across mip levels.
- **Virtual-Texture (`.mega2`) & Special Surfaces:** Packs high-resolution surfaces into Snapmap+'s 30 shared `4096x4096` VT board records (`idjxr` HDP), configures Bink 1/2 `videoMap` materials (`movies/*.bk2` / `.bik`) for live 3D monitors, and builds projected `lightatlas` gobo cookies and `decalatlas` BC7 stamps.
- **Multi-Stage FX, Ribbons, Flares, Electric Bolts & `.fga` Vector Fields:** Visually authors `effects/*.decl` (`idDeclFX`), `particles/*.decl` (`idDeclParticle`), `decls/ribbon/`, `decls/flare/`, and `decls/ebolt/` (`idDeclElectricBolt` procedural lightning/BFG arcs), plus plain-ASCII CSV `.fga` 3D fluid/curl-noise vector fields (`idVectorFieldResource`) for GPU particle turbulence.

---

## 2. Actors, Ragdolls & Living Gore Workbench (`Actors`)

Powered by the 9-stage non-destructive **`MD6Doc`** compile stack (`.studio/recipes/actors/<name>.md6.json`):

- **255 / 248 Joint Budget Folder:** Imports rigged `.glb`/`.fbx` armatures and automatically folds excess helper, twist, and leaf bones into parent weights so skeletal meshes fit DOOM 2016's `<= 255` skeleton joint limit and `<= 248` animated clip joint limit (with automatic `8 < nj < 24` joint-table padding and `WEIGHTGROUP_TORSO` slot-2 enforcement for `idAI2`).
- **Dual-Rig Bone Socket Gizmos:** Interactive 3D socket gizmos (muzzles, chest aim targets, eye origins, FX attach points) automatically mirror across both the live combat `md6Def` and the `*_snapeditor.md6` Toybox preview rig so socket bindings never diverge.
- **20-Sphere Living Gore & Frontal Headshot X-Ray:** Visually positions DOOM 2016's `20` `wound3PosA..T` spheres (`16` general per-entity slots + `4` dedicated slots) and `3` `woundEllipsoidX..Z` axes, configures 64-bit `meshKits` stump visibility masks and 1-surface `.dmodel` dismemberment gibs, and runs the **Frontal Headshot Occlusion X-Ray** verifying torso/collar hit-spheres do not shield the head weakpoint from front-arc shots.
- **Plain-Text `idDeclAF` Custom Ragdoll Builder:** DOOM 2016 uses zero Havok binaries; ragdolls run 100% on plain-text `decls/articulatedfigure/<id>.decl`. Doomforge fits `box`, `cylinder`, `dodecahedron`, `cone`, `bone`, or `.bcm` `custom` capsules to bone skin weights and authors `hinge`, `ballAndSocketJoint`, `universalJoint`, and `fixed` constraints while enforcing child-local-Y hinge axis alignment (`|cos| >= 0.99`) and `<= 25.1 u` bind-length anchor bounds so corpses never spin or launch.
- **SnapMap Toybox AABB, `animWeb` & Frame-Event Timeline:** Tunes yellow SnapMap placement bounds, preview roar SFX, `animWeb` state graphs, 2-actor Glory Kill sync stages, and normalized clip frame events (`ae_aIPullTrigger`, `ae_sound`, `ae_fx`).

---

## 3. Weapons & Multiplayer Skins Workbench (`Weapons & Skins`)

- **1P `fp_hands_mp` Rig & FOV Preview:** Mounts custom 1P weapon meshes and animations onto DOOM 2016's multiplayer/SnapMap first-person hands rig at exact play FOV (`90-110 deg`).
- **`idQuat` Hip-vs-ADS Sight Auto-Centering Solver:** Solves exact quaternion and translation view-offsets (`idHands + 0x17078` / weapon view decls) aligning iron sights or optic reticles with screen center on ADS transitions.
- **Equip-to-Fire Barrel-Pitch Curve Editor:** Plots muzzle world pitch across `bringup` / `quickdraw` / `fire` transitions and flags frames where `ae_aIPullTrigger` or Lua fire hooks execute before the barrel clears horizontal (eliminating `-63 deg` quickdraw floor shots).
- **3P Co-op `WEAPONANIM_*` Hold-Pose Matrix & 91-Joint MP Skin Validator:** Audits third-person co-op marine hold poses so remote peers see proper weapon alignment, and validates custom multiplayer/co-op player skins against DOOM 2016's 91-joint marine skeleton contract.

---

## 4. Zero-Wwise Audio & Lip-Sync VO Workbench (`Audio`)

- **Direct Audio DSP & `.wem` Encoder:** Imports `.wav`, `.ogg`, and `.flac` stems, applies loudness normalization, fade envelopes, and sample-exact loop points, and encodes Wwise v113 `0x0002` 4-bit IMA ADPCM or `0x0001` PCM16 `.wem` media with zero Wwise SDK dependencies.
- **Topological v113 `.bnk` Container & Attenuation Graph:** Visually wires Random/Sequence containers, Switch groups, 3D distance attenuation curves, and dynamic combat music state machines (`ambient -> tension -> combat -> victory`), emitting valid `BKHD` v113 (`0x71`) `.bnk` banks and `sounds/*.decl` (`idSoundShader`) declarations.
- **Phoneme Lip-Sync Facial `.bmd6anim` Baker:** Aligns dialogue transcripts and WAV envelopes into viseme curves and bakes additive facial `.bmd6anim` tracks + `voiceover` (`.vo`) declarations for speaking NPCs and radio transmissions.

---

## 5. Worlds, `OIDN` / 3-Basis RNM Lighting & Budget Workbench (`Worlds`)

Powered by the 6-stage non-destructive **`WorldDoc`** room pipeline (`.studio/recipes/rooms/<room>.module.json`):

1. **Stage 1 -- Geometry & Material Remap:** Converts Blender meters (`52.493438x`) or integer TrenchBroom `.map` brushes (`1.0x`), strips `tools/caulk` and `tools/nodraw` from render surfaces, upgrades legacy 2D fire-sprite cards to native 3D `effects/*.decl` anchors, caps open sky roofs with linear skybox materials, and binds `materials/*.decl` looks.
2. **Stage 2 -- Cardinal `512x256` Doorway Portals:** Performs full-wall CSG subtraction for `0 / 90 / 180 / 270 deg` `512x256` (or `384x256`) SnapMap portal apertures with approach-box clearance, writing matching portal descriptors into `map-modules/<id>.decl` and `decls/snapmoduleinfo/<id>.decl`.
3. **Stage 3 -- Multi-Mask `BCM8` Collision & Ballistic Probe:** Paints `0x01` solid walls, **`0x18` (`PLAYERCLIP | MONSTERCLIP`) shoot-through grates/railings/stairs**, `0x10` monsterclip, `0x4000` `volume_flight_N.bcm` 3D flyer volumes, and `0..41` footstep surface types, verified instantly with an interactive 3D ballistic vs player/AI raycast probe.
4. **Stage 4 -- 8-Class `AAS2` Navigation & Off-Mesh Traversals:** Compiles `.baas_monster48`, `.baas_monster96`, `.baas_monster128`, `.baas_botplayer`, and `.baas_player` (`numNodes >= 2`, `treeDepth <= 128`, 4-yaw portal seam joins) and injects animated climb/jump/drop/vault `traversalPoints`.
5. **Stage 5 -- Multi-Zone `SND v11` `.sbsp` Acoustics:** Compiles room and corridor reverb zones into big-endian `SND\x0b` acoustic BSP trees.
6. **Stage 6 -- Hybrid `OIDN` + 3-Basis RNM Lighting, Atmosphere & Budget Optimizer:**
   - **4-Class Light Mobility:** `static` (`0` runtime entities/lights/slices -- 100% baked!), `stationary_unshadowed`, `stationary_shadowed` (`1`-slice `spotLight` / `6`-slice hero `pointLight`), and `dynamic`.
   - **Baked Outputs:** Path-traced + denoised 3-basis directional RNM vertex irradiance (`vofi_TexCoord8..9`, zero wall light-leak and full normal-map bump relief in both Editor and Play), optional UV2 `.mega2` lightmap+AO stamping, scene-captured `128x128` `BC6H_UF16` specular `lightprobes`, raytraced 9-band `.ambientsh`, and `environments/*.decl` volumetric height/inscatter fog.
   - **Dual-Profile 12-Counter Budget Profiler & 1-Click Auto-Optimizer:** Displays both `Vanilla 100%` and `Snapmap+ PC Expanded` (`editor + 0x23670`) budgets alongside un-swapped physical engine pools (`16,382` entities, `16,384` renderModels, `4,096` lights, `256` visible shadow slices), with 1-click optimization to promote static fill lights to GI, fuse static dressing props into `.bmodel`, cluster probes (`340 u` XY / `120 u` Z) and speakers (`260 u`), generate `networkStatic = true` editor decls for `SH_BT_MISS` leaks, and decimate `> 1,024 u` exterior vistas.

---

## 6. HUD, `idf+` Fonts & `bswfc` v23 3D GUIs Workbench (`HUD & UI`)

- **Multi-Aspect Praetor Visor Canvas (`16:9`, `16:10`, `21:9`):** Authors hot-reloadable Lua `sdk.hud` themes (`player/huds/*.decl` + `scripts/*.lua`) with 9-anchor safe-frame guides, 4-corner `hud.quad` 2.5D visor-curvature gizmos, custom weapon reticles, and live telemetry scrubbers (health, armor, ammo, boss bars, cooldowns).
- **`.ttf` / `.otf` Distance-Field Font Baker (`idf+`):** Rasterizes TrueType/OpenType fonts into signed-distance-field `.bimage` atlases + glyph metric tables with zero stock SnapMap font-blacklist collisions.
- **`bswfc` (`BSW v23` `.bswf`) Interactive 3D World Terminals:** Compiles declarative `.ui.json` hierarchies (shapes, dynamic text, hitboxes, keyframes, ActionScript 2 state bindings) into native `BSW\x17` `.bswf` binaries + `FMT_DXT5` `.bimage` atlases for interactive in-world `idGuiEntity` keypads, security PDAs, and arcade screens.

---

## 7. Gameplay, Stock-Decl Diff & Prefab Kits Workbench (`Gameplay`)

- **351-Type Reflected Inspector & Stock 263-Decl Diff Editor:** Edits damage, projectile, status-effect, encounter, and environment declarations using reflected `13954591` field schemas, storing clean structural overrides rather than monolithic copies.
- **Read-Only `superScriptObjects` Catalog:** Exposes DOOM 2016's 287 compiled C++ `idSSObject` classes and 1,114 typed fields (highlighting `horde_enemy_tracking` omniscient aggro inheritance so ambush Lua demons can opt out cleanly).
- **Scene Choreographer & Pinned Prefab-Mod Kits:** Authors multi-actor companion/cinematic sequences and packages reusable `.zip` Prefab-Mod Gameplay Kits (`prefab_mods.c` format 3) carrying SnapMap logic + Lua modules + SHA-256-pinned `requires` dependencies without duplicating upstream binary assets.

---

## 8. Multi-Map Episodes, Sandbox Arena & Live Lua Debugger

- **Multi-Map `type episode` Campaigns (`episode.json`):** Connects 2 to 32 `.rawmap` chapters into linear missions or non-linear hub-and-spoke campaigns with named destination `spawns` (`spawn_tag`), `1..3` persistent save slots (`sdk.campaign` over `script_store.c`), host-clamped co-op `progression_schema` weapon/stat/flag whitelists, BFS/DFS Progression Continuity auditing (`doomforge episode audit`), and cross-chapter SHA-256 unit-slice deduplication (`df_core_slice_units`).
- **1-Click Ephemeral Sandbox Arena (`doomforge sandbox`):** Synthesizes a clean `ind_totally_blank_room_4x` (or custom room module) `.rawmap` in `%TEMP%\doomforge-sandbox\` with embedded format-3 Rule-46 mod headers, ballistic/`0x18`-railing/`CombatSetPain` puppet stations (`weapon` mode), or center arena + observer spawn (`enemy` mode), never touching saved user maps.
- **Lua 5.4.9 DAP Debugger & `0x32` Co-op Wire Inspector (`doomforge debug`):** Attaches to `\\.\pipe\snapmap-plus-dap.<pid>` in solo dev sessions for breakpoints, conditional expressions, call stacks, local/upvalue watches, watchdog-compensated pauses, and live per-peer `0x32` reliable-queue (`/ 8,000 B` drop cliff) & backpressure (`/ 16,384 B`) telemetry.

---

## 9. Visual Scripting, AI State Machines, Dope-Sheet Timelines & 3D Gizmos (`Logic` & `Timeline`)

- **784+ Engine API + 16 SDK Kit Visual Node Catalog:** Schema-driven from `third_party/snapmap_format/src/sdk/api/**/*.json` and `kit_types.json` with 7-tone semantic coloring, Lucide icons, typed ports (`exec`, `entity`, `player`, `vec3`, `number`, `boolean`, `string`, `asset`, `table`, `any`), and `< 2 ms` cached queries (`doomforge vscript catalog`).
- **Branch-and-Plug Logic Graph Transpiler (`.studio/logic/*.graph.json` -> `scripts/*.lua`):** Validates port compatibility, execution/data cycle freedom, co-op realm safety (`VS_REALM_SERVER_IN_CLIENT_HOOK` + automatic `if net.is_host() then` wrapping on shared hooks), and `cheatkeep` ammo bounds, emitting clean indented Lua 5.4.9 with `-- @df:node <id>` bidirectional `.sourcemap.json` files and optional 3-way CST-merged Custom SnapMap Logic Tile declarations (`decls/snapeditorentitydef/<slug>.decl`).
- **Visual AI & Boss State/Phase Machine Compiler (`.studio/fsm/*.state.json` -> `scripts/*_fsm.lua`):** Compiles state cards (`anim`, `cooldown_ms`, `phase_hp_pct`, entry/tick/exit actions) and prioritized transition conditions (`distance_lt`, `distance_gt`, `hp_pct_le`, `has_los`, `pain_taken`, `timer_ms`, `custom_lua`) into host-authoritative `idAI2` Lua scripts.
- **Multi-Track Frame & Curve Timeline Compiler (`.studio/timelines/*.timeline.json`):** Authors `sound`, `fx`, `hit_window`, `gore_vis`, `weapon_sync`, and `renderparm_curve` tracks, clamping every event to `frame <= max(0, num_frames - 2)` so DOOM 2016 blend-out never skips `last_row_frame`, and merging non-destructively into `target_decl` preserving all author comments.
- **Read-Only Lua Inspector & 3D Spatial Gizmo Patcher:** Scans hand-authored `.lua` files without overwriting them and patches 3D `socket`, `wound_sphere`, `editor_bounds`, `weapon_sight`, and `room_anchor` coordinates directly into `.decl` and `.studio/recipes/*.json` files with full `undo.journal` rollback.

---

## 10. From-Scratch 3D World Builder & Visual Asset Composers (`worldedit` & `compose`)

- **3D World & Terrain Builder (`.studio/worlds/<room>.world.json`):** Pull-and-stretch CSG brushes (`box`, `hollow_room`, `stairs`, `ramp`, `arch`, `cylinder`, `subtract`, `doorway_512x256`) on snapped DOOM unit grids, interactive 3D heightfield terrain sculpt/paint brushes (`raise`, `lower`, `flatten`, `smooth`, `ramp_grade`, `noise_crags`, `paint_layer`), collision/traversal/fog/acoustic/light volumes, Slayer `83 u` + `monster48`/`96`/`128` scale mannequins, live walkable `AAS2` navmesh + parabolic traversal-arc preview, and 1-click export to Valve-220 `.map` + full 6-stage SnapMap room module binaries (`doomforge worldedit` / `doomforge_world_builder`).
- **WYSIWYG Snap-Grid HUD & 3D World-Screen Compiler (`.studio/huds/<name>.hud.json`):** Templates `visor_combat`, `boss_arena_hud`, `arcade_terminal_3d`, and `coop_squad_hud`; evaluates 9-anchor widget layouts across `16:9` (`1920x1080`), `16:10` (`1920x1200`), and `21:9` (`2560x1080`) with Praetor 3D visor-tilt corners and live telemetry simulation (`progress_bar`, `radial_meter`, `sdf_text`, `icon_sprite`, `reticle`, `coop_card`, `world_button`), compiling into `player/huds/<name>.decl`, BSW v23 `movies/guis/<name>.bswf` + `.bimage` (when world-screen or custom SWF is enabled), and co-op safe `scripts/<name>_hud.lua`.
- **From-Scratch Enemy & Projectile Composer (`.studio/actors/<name>.enemy.json`):** Templates `kitbash_shield_knight`, `kitbash_cyber_imp`, `custom_rig_boss`, and `flying_artillery`; supports both Stock Chassis Kitbashing (`base_standin`, scale, emissive tint overrides, bone-socketed shield/weapon/weakpoint attachments, breakable weakpoint phase triggers, stagger/Glory-Kill thresholds) and Custom `.glb`/`.fbx` Rig Role Mapping (`origin`, `hips`, `spine`, `head`, `hand_l`, `hand_r`, `muzzle`, 20 `wound3PosA..T` hit spheres, Zero-Havok `idDeclAF` ragdoll), plus 3D ballistic/gravity/homing/burst-fan trajectory previews and compilation into `entities/<name>.decl`, `decls/projectile/<name>_proj.decl`, `decls/snapeditorentitydef/actors_<name>.decl`, and `.studio/fsm/<name>.state.json` -> `scripts/<name>_fsm.lua`.
- **Visual Weapon Feel, Spread & Recoil Composer (`.studio/weapons/<name>.weapon.json`):** Templates `plasma_burst_rifle`, `tactical_scatter_shotgun`, `arc_rail_cannon`, and `melee_crucible`; computes deterministic `10 m` and `25 m` pellet/burst spread impact coordinates and 30-shot recoil-kick + recovery curve samples, compiling into `cheatkeep`-safe `entities/<name>.decl` (`L6_CHEAT_AMMO_DECL_MISMATCH`-free) and equip-guarded `scripts/<name>_weapon.lua`.
- **Visual Particle, Ribbon & 3D Vector-Field FX Composer (`.studio/fx/<name>.fx.json`):** Templates `vortex_portal_fga`, `plasma_muzzle_burst`, `hellfire_updraft`, and `gore_blood_mist`; simulates deterministic 3D particle clouds, ribbon trail polylines, and 3D `.fga` velocity arrow grids (`vortex`, `updraft`, `radial_blast`, `curl_noise`), compiling into multi-stage `effects/<name>.decl` (with non-zero HDR `color2` curves), `particles/<name>.decl`, plain-ASCII F-805 `.fga` vector fields, and `scripts/<name>_fx.lua`.

---

## 11. Frontier Creation Studios (Studios 1..6) & Deep Engine Fine-Tuning (Studios 7..9)

All nine Phase 8 studios integrate directly into the existing 8 calm `#domainTabstrip` tabs via flush hairline sub-mode selectors (`.studio/frontier/<studio>/` and `.studio/deep_tune/`):

- **Studio 1 (`playable` -- `Actors` & `Gameplay`):** Playable Demon (`8` native `idDemonPlayer` classes + custom MD6 avatars), 3P spring-arm boom + `320x180` PiP inset, possession beam/dart/pad policies, and mountable Vehicles & Turrets with spherical yaw/pitch clamp cones and `56x56x92 u` dismount safe-hull clearance checks.
- **Studio 2 (`items` -- `Weapons & Skins`):** Throwable 1P bounce-arc equipment, all `18` C++ `idStatusEffect` classes with an interactive `18x18` mutual-exclusion matrix and `runningOutLeadMs` lifetime scrubber, perks/jumpboots, and a 1,000-trial deterministic Pinata Monte Carlo yield simulator.
- **Studio 3 (`kiosk` -- `HUD & UI` & `Gameplay`):** Diegetic 3D touchscreens (`gui_look_anchor` frustum + Zero-Flash Lua cursor hitboxes + Bink2 `.bk2` `videoMap` inspector) and cryptographically SHA-256 unit-sliced `prefabs/<slug>.sh_prefab.zip` Prefab-Mod Kits.
- **Studio 4 (`narrative` -- `Audio`):** Bar/beat-quantized 8-stem interactive Combat Music mixer (`on.before_snapmap_action` hook), 60 Hz `sound:amplitude()` co-op transmissions across all `11` shipped DOOM 2016 languages (`de`, `en`, `es`, `es-419`, `fr`, `it`, `ja`, `pl`, `pt`, `ru`, `zh-Hant`), and a WYSIWYG 6-page GUI 26 Datapad Codex designer.
- **Studio 5 (`atmosphere` -- `Materials & FX`):** Interactive split-screen A/B post-process grade & fog wipe, linear-RGBA8 (`srgb = 0`) DeGamma sky baker, weather presets, spatial AABB zone priorities, and Schroeder/FDN `soundEnv` reverb curves.
- **Studio 6 (`director` -- `Gameplay`):** Friendly AI `botDef` Marine squadmates (`type recolourable` armor + `botplayer` AAS2 leash) and a Roguelike/Horde Wave Director modeling SnapMap's hard 12-concurrent-AI ceiling and lowering to a drop-in `type logic_node` Toybox tile.
- **Studio 7 (`material_mixer` -- `Materials & FX > 4-Layer & Mask Paint`):** 4-layer height-blended PBR stack + Curvature/AO/World-Z/Wetness procedural masks, semantic 5-channel `type recolourable` armor brush painter (`R>130` primary, `R<125` emissive, `B>130` secondary, `B<125` pattern, `G` scratches, `128/128` neutral deadband), hard 2-aux-slot & 32-VK-tex/8-UBO budget guard, and 1-click BC7 `.bimage` + HDP `.vmtr`/`.mega2` baking.
- **Studio 8 (`choreographer` -- `Actors > Choreography & Sync`):** Multi-actor 91-joint Slayer (`mp.md6skl`, `crc=8090`) + `320x180` 1P `syncCameraJoint` PiP + Target Demon + up to 6 companions, polar approach wedges, real-time `0 <= wound_open < player_release <= numFrames - 2` soft-lock/final-frame-skip and chainsaw fuel-pip guards, and 1-click CPU-skinned pose-baked static `.bmodel` + `ci_editor_prop_0..N` `carriers.json` SnapMap Editor previews.
- **Studio 9 (`skin_matrix` -- `Weapons & Skins > Skins > Matrix & 91-Joint Audit`):** 1P Weapon-Matrix switcher across all 10 stock DOOM 2016 weapons + mod weapons across `FOV 80..130` and `handsFovScale 0.50..1.20` with `Z_cam < 3.0 u` sleeve clip & `> 18 deg` wrist-twist warnings, 3P 91-joint (`crc=8090`) weight normalizer (`|sum - 1.0| <= 0.005`, `<= 4` influences), and `< 180 ms` 24-pose co-op/Glory-Kill self-intersection sweep.
