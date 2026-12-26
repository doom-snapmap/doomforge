/* df_composer.h -- Doomforge Phase 7 From-Scratch Game-Engine Visual Authoring Suite:
 *   1. 3D World & Terrain Builder (.studio/worlds/<room>.world.json -> .map + 6-stage
 *      SnapMap room module: _world.bmodel, world.bcm, 8-class .baas_*, .sbsp, .ambientsh,
 *      environments/*.decl):
 *        - Pull-and-stretch CSG brushes (box, hollow_room, stairs, ramp, arch, cylinder,
 *          subtract_carver, doorway_512x256) on snapped DOOM unit grids (8u..128u).
 *        - Interactive 3D Heightfield Terrain Patches & Sculpt/Paint Brushes (raise,
 *          lower, flatten, smooth, ramp_grade, noise_crags, paint_layer).
 *        - Functional Volumes: Collision (0x19 solid, player_clip, 0x18 shoot_through,
 *          0x01 bullet_only), Native AI Traversal (climb, jump, drop, flight, nav_exclude),
 *          Fog/Playable Bounds, SBSP Acoustic Zones, and Shadow-Budgeted Scene Lights.
 *        - DOOM 2016 Scale Reference Mannequins (Slayer 56x56x83u eye / 72u crouch / 112u
 *          jump, monster48, monster96, monster128, 512x256 SnapMap doorway guides).
 *        - Live 3D Walkable AAS2 Navmesh + Parabolic Traversal Arc Preview Mesh.
 *   2. WYSIWYG Snap-Grid HUD & 3D World-Screen Compiler (.studio/huds/<name>.hud.json
 *      -> player/huds/*.json + BSW v23 .ui.json/.bswf/.bimage + scripts/*_hud.lua).
 *   3. From-Scratch Enemy & Projectile Composer (.studio/actors/<name>.enemy.json
 *      -> stock kitbash or custom rig entities/*.decl, projectiles/*.decl,
 *         snapeditorentitydef/*.decl, .state.json -> scripts/*_fsm.lua, 3D trajectory preview).
 *   4. Visual Weapon Feel, Spread & Recoil Composer (.studio/weapons/<name>.weapon.json
 *      -> weapons/*.decl, cheatkeep-safe ammo decls, scripts/*_weapon.lua, spread/recoil preview).
 *   5. Visual Particle, Ribbon & 3D Vector-Field FX Composer (.studio/fx/<name>.fx.json
 *      -> effects/*.decl, particles/*.decl, ASCII fga/*.fga, 3D particle/field preview).
 *
 * Every visual document preserves a clean, human-readable low-level code representation
 * (.map, .decl, .fga, .json, .lua) viewable and editable directly in the `Code` tab.
 * Pure 7-bit ASCII.
 */
#ifndef DF_COMPOSER_H
#define DF_COMPOSER_H

#include <stddef.h>
#include <stdint.h>

#include "../core/df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Exact DOOM 2016 player & AI hull physical scale constants (game units; 1m = 52.4934u) */
#define DF_DOOM_UNITS_PER_METER      52.4934f
#define DF_DOOM_PLAYER_WIDTH         56.0f
#define DF_DOOM_PLAYER_HEIGHT        92.0f
#define DF_DOOM_PLAYER_EYE_HEIGHT    83.0f
#define DF_DOOM_PLAYER_CROUCH_HEIGHT 52.0f
#define DF_DOOM_PLAYER_MAX_STEP      18.0f
#define DF_DOOM_PLAYER_JUMP_Z        112.0f
#define DF_DOOM_PLAYER_DBL_JUMP_Z    180.0f
#define DF_DOOM_DOORWAY_WIDTH        512.0f
#define DF_DOOM_DOORWAY_HEIGHT       256.0f

/* ---------------- 1. 3D World & Terrain Builder (`df_worldedit_*`) ---------------- */

typedef struct df_worldedit_brush_req_s {
    const char *op;             /* "raise", "lower", "flatten", "smooth", "ramp_grade", "noise_crags", "paint_layer" */
    const char *terrain_id;     /* target terrain patch id (NULL/"" = primary terrain patch) */
    float center_xy[2];         /* world X, Y of brush stroke center */
    float end_xy[2];            /* world X, Y end point for "ramp_grade" */
    float radius;               /* brush radius in DOOM units (e.g. 256.0f) */
    float strength;             /* delta Z units or [0..1] blend strength */
    float target_z;             /* target elevation for "flatten" */
    int paint_layer;            /* 0=rock, 1=ash_dirt, 2=tech_metal, 3=hell_lava */
    uint32_t seed;              /* deterministic seed for "noise_crags" */
} df_worldedit_brush_req_t;

typedef struct df_worldedit_export_report_s {
    int ok;
    char room_name[128];
    char world_json_path[1024]; /* .studio/worlds/<room>.world.json */
    char map_source_path[1024]; /* .studio/sources/rooms/<room>.map */
    char module_decl_path[1024];/* map-modules/<room>.decl */
    char bmodel_path[1024];     /* map-modules/<room>/_combo/_world.bmodel */
    char bcm_path[1024];        /* map-modules/<room>/_combo/world.bcm */
    char env_decl_path[1024];   /* environments/<room>_env.decl */
    int brush_count;
    int terrain_patch_count;
    int volume_count;
    int traversal_link_count;
    int light_count;
    int shadow_slices_used;
    int walkable_nav_polys;
    int steep_unwalkable_cells;
    double objects_budget_pct;
    double elapsed_ms;
} df_worldedit_export_report_t;

/* Initialize a from-scratch `.studio/worlds/<room_name>.world.json` scene with
 * a template ("arena_starter", "outdoor_canyon", "two_floor_facility", "empty_grid"),
 * including starter brushes, cardinal 512x256 doorway sockets, a Slayer 83u scale
 * mannequin, and optional heightfield terrain patch. */
int df_worldedit_init(df_core_ctx_t *core_opt,
                      const char *mod_dir,
                      const char *room_name,
                      const char *template_id,
                      char *out_world_json_path,
                      size_t out_cap,
                      df_diag_list_t *diags);

/* Mutate a `.world.json` scene atomically (recording `df_undo_record` for Ctrl+Z):
 * `op_json` supports:
 *   - `{"op":"add_brush","shape":"box|hollow_room|stairs|ramp|arch|cylinder|subtract|doorway_512x256","mins":[x,y,z],"maxs":[x,y,z],"material":"...","step_count":12,"wall_thickness":32}`
 *   - `{"op":"extrude_face","id":"b1","face":"+x|-x|+y|-y|+z|-z","delta":64.0,"grid":16.0}`
 *   - `{"op":"update_item","id":"...","mins":[...],"maxs":[...],"material":"...","mask":"0x18",...}`
 *   - `{"op":"delete_item","id":"..."}`
 *   - `{"op":"add_terrain","id":"t1","origin":[-1024,-1024,0],"size":[2048,2048],"cells_x":32,"cells_y":32}`
 *   - `{"op":"add_volume","kind":"collision_solid|collision_player_clip|collision_shoot_through|collision_bullet_only|traversal_climb|traversal_jump|traversal_flight|nav_exclude|fog_bounds|acoustic_zone|light_point|light_spot|scale_ref",...}`
 * Returns malloc'd updated scene summary JSON (caller frees with `free()`). */
char *df_worldedit_mutate_json(df_core_ctx_t *core_opt,
                               const char *mod_dir,
                               const char *room_name,
                               const char *op_json,
                               df_diag_list_t *diags);

/* Apply a 3D Terrain Sculpt / Splat Paint brush stroke onto `<room_name>.world.json`
 * (`record_undo = 1` on stroke commit / CLI call, `0` on intermediate interactive drag ticks). */
int df_worldedit_sculpt_terrain(df_core_ctx_t *core_opt,
                                const char *mod_dir,
                                const char *room_name,
                                const df_worldedit_brush_req_t *stroke,
                                int record_undo,
                                df_diag_list_t *diags);

/* Build a fast (< 15 ms) 3D viewport preview payload JSON for `<room_name>.world.json`:
 * includes triangulated CSG brushes, terrain grid elevations/normals/splat-colors/steep-flags,
 * translucent volumes, Slayer 83u + monster48/96/128 scale mannequins, live walkable AAS2
 * navmesh polygons (`hull`: "monster48"|"monster96"|"monster128"|"botplayer"), parabolic
 * climb/jump traversal arcs, and shadow-slice budget telemetry! Caller frees with `free()`. */
char *df_worldedit_preview_json(df_core_ctx_t *core_opt,
                                const char *mod_dir,
                                const char *room_name,
                                const char *nav_hull_opt,
                                df_diag_list_t *diags);

/* Export `<room_name>.world.json` to readable Valve-220 `.studio/sources/rooms/<room>.map`
 * AND execute the full 6-stage SnapMap room module cook (`_world.bmodel`, `world.bcm` with
 * exact 0x19/0x18/0x01 collision masks, all 8 `.baas_*` navmeshes + off-mesh traversal links,
 * `.sbsp`, `.ambientsh`, `environments/<room>_env.decl`, and `map-modules/<room>.decl`). */
int df_worldedit_export_module(df_core_ctx_t *core_opt,
                               const char *mod_dir,
                               const char *room_name,
                               df_worldedit_export_report_t *out_rep,
                               df_diag_list_t *diags);

/* ---------------- 2. From-Scratch HUD, Enemy, Weapon & FX Composers ---------------- */

typedef struct df_composer_report_s {
    int ok;
    char domain[32];            /* "hud", "enemy", "weapon", or "fx" */
    char name[128];
    char sidecar_path[1024];    /* .studio/{huds,actors,weapons,fx}/<name>.<domain>.json */
    char primary_out_path[1024];/* primary generated .json / .decl path */
    char script_out_path[1024]; /* generated scripts/*.lua (when applicable) */
    char extra_out_path[1024];  /* generated .bswf, projectiles/*.decl, or fga/*.fga */
    int files_written;
    double elapsed_ms;
} df_composer_report_t;

/* Scaffold a starter visual sidecar under `<mod_dir>/.studio/{huds,actors,weapons,fx}/`:
 *   - domain == "hud":    templates "visor_combat", "boss_arena_hud", "arcade_terminal_3d", "coop_squad_hud"
 *   - domain == "enemy":  templates "kitbash_shield_knight", "kitbash_cyber_imp", "custom_rig_boss", "flying_artillery"
 *   - domain == "weapon": templates "plasma_burst_rifle", "tactical_scatter_shotgun", "arc_rail_cannon", "melee_crucible"
 *   - domain == "fx":     templates "vortex_portal_fga", "plasma_muzzle_burst", "hellfire_updraft", "gore_blood_mist" */
int df_composer_init_doc(df_core_ctx_t *core_opt,
                         const char *mod_dir,
                         const char *domain,
                         const char *name,
                         const char *template_id,
                         char *out_sidecar_path,
                         size_t out_cap,
                         df_diag_list_t *diags);

/* Compile a `.hud.json`, `.enemy.json`, `.weapon.json`, or `.fx.json` sidecar into
 * clean, comment-preserving Snapmap+ declarations, scripts, BSW v23 / .fga assets,
 * and `.state.json` / `.graph.json` companions. */
int df_composer_compile_doc(df_core_ctx_t *core_opt,
                            const char *mod_dir,
                            const char *sidecar_json_path,
                            df_composer_report_t *out_rep,
                            df_diag_list_t *diags);

/* Compute deterministic real-time 2D/3D visual preview data JSON for a composer sidecar
 * (`enemy` -> 3D projectile trajectory arcs, splash spheres & bone attachments;
 *  `weapon` -> 10m/25m pellet spread distribution points & recoil kick curve samples;
 *  `fx` -> 3D particle positions, ribbon trail points & `.fga` vector-field velocity arrows;
 *  `hud` -> evaluated widget boxes across 16:9 / 16:10 / 21:9 aspect ratios & telemetry state).
 * Caller frees returned JSON string with `free()`. */
char *df_composer_preview_json(df_core_ctx_t *core_opt,
                               const char *mod_dir_opt,
                               const char *domain,
                               const char *doc_json_text,
                               df_diag_list_t *diags);

/* -------------------------------------------------------------------------
 * Phase 7 WebView2 <-> C++ Bridge JSON RPC Protocol (Shared by Lane 3 & Lane 4):
 *
 * World & Terrain Builder (`post({ cmd: ... })`):
 *   - `{ cmd: "worldeditInit", roomName: "...", templateId: "arena_starter" }`
 *     -> posts `{ kind: "worldeditScene", ok: bool, roomName: "...", doc: {...}, preview: {...} }`
 *   - `{ cmd: "worldeditLoad", roomName: "..." }`
 *     -> posts `{ kind: "worldeditScene", ok: bool, roomName: "...", doc: {...}, preview: {...}, rooms: [...] }`
 *   - `{ cmd: "worldeditMutate", roomName: "...", op: {...}, navHull: "monster48" }`
 *     -> updates viewport 3D world scene immediately, posts `{ kind: "worldeditScene", ok: bool, roomName: "...", doc: {...}, preview: {...} }`
 *   - `{ cmd: "worldeditSculpt", roomName: "...", stroke: {...}, commit: bool }`
 *     -> sculpts terrain heightfield at 60 fps in viewport, posts `{ kind: "worldeditSculpted", ok: bool, commit: bool, preview: {...} }`
 *   - `{ cmd: "worldeditExport", roomName: "..." }`
 *     -> exports `.map` + cooks full 6-stage SnapMap module, refreshes file tree,
 *        posts `{ kind: "worldeditExportResult", ok: bool, report: {...}, diagnostics: [...] }`
 *
 * From-Scratch HUD, Enemy, Weapon & FX Composers:
 *   - `{ cmd: "composerList", domain: "hud"|"enemy"|"weapon"|"fx" }`
 *     -> posts `{ kind: "composerListResult", domain: "...", docs: [...relPaths] }`
 *   - `{ cmd: "composerInit", domain: "...", name: "...", templateId: "..." }`
 *     -> posts `{ kind: "composerDocLoaded", ok: bool, domain: "...", relPath: "...", doc: {...}, preview: {...} }`
 *   - `{ cmd: "composerLoad", domain: "...", relPath: ".studio/..." }`
 *     -> posts `{ kind: "composerDocLoaded", ok: bool, domain: "...", relPath: "...", doc: {...}, preview: {...} }`
 *   - `{ cmd: "composerPreview", domain: "...", docJson: "{...}" }`
 *     -> updates 3D viewport overlays (trajectories/particles/vector-field), posts `{ kind: "composerPreviewResult", domain: "...", preview: {...} }`
 *   - `{ cmd: "composerSaveCompile", domain: "...", relPath: ".studio/...", content: "{...}" }`
 *     -> writes sidecar, compiles all low-level `.decl`/`.lua`/`.bswf`/`.fga` outputs, refreshes file tree,
 *        posts `{ kind: "composerCompileResult", ok: bool, domain: "...", report: {...}, diagnostics: [...] }`
 * ------------------------------------------------------------------------- */

#ifdef __cplusplus
}
#endif

#endif /* DF_COMPOSER_H */
