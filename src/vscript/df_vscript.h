/* df_vscript.h -- Doomforge Phase 6 Visual Authoring Layer:
 *   1. Schema-driven 784-API + 16-Kit Visual Node Catalog (parsed from
 *      third_party/snapmap_format/src/sdk/api and kit_types.json with embedded fallback).
 *   2. Branch-and-Plug Event/Filter/Action Graph (.studio/logic/*.graph.json -> scripts/*.lua
 *      + .sourcemap.json + optional Custom SnapMap Logic Tile decl).
 *   3. Visual AI & Boss State/Phase Machine (.studio/fsm/*.state.json -> scripts/*_fsm.lua).
 *   4. Multi-Track Frame & Curve Dope-Sheet Timeline (.studio/timelines/*.timeline.json
 *      -> frame-clamped md6Def / idDeclFX / weapon CST decl patches).
 *   5. Read-only Hand-Authored Lua Visual Inspector & 3D Viewport Spatial Gizmo Patcher.
 *
 * Pure 7-bit ASCII.
 */
#ifndef DF_VSCRIPT_H
#define DF_VSCRIPT_H

#include <stddef.h>
#include <stdint.h>

#include "../core/df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct df_vscript_compile_report_s {
    int ok;
    char kind[32];              /* "logic", "fsm", or "timeline" */
    char input_path[1024];      /* .studio/logic/*.graph.json, .state.json, or .timeline.json */
    char out_primary_path[1024];/* emitted scripts/*.lua or patched *.decl */
    char out_sourcemap_path[1024];
    char out_tile_decl_path[1024];
    int node_count;
    int wire_count;
    int state_count;
    int transition_count;
    int track_count;
    int marker_count;
    int clamped_frame_events;
    int generated_lines;
    int coop_sim_passed;
    double elapsed_ms;
} df_vscript_compile_report_t;

typedef struct df_vscript_gizmo_req_s {
    const char *mod_dir;
    const char *target_rel_path;/* e.g. entities/sentinel_striker.decl or .studio/recipes/... */
    const char *gizmo_kind;     /* "socket", "wound_sphere", "editor_bounds", "weapon_sight", "room_anchor" */
    const char *item_id;        /* e.g. "fx_hand_r", "wound3PosA", "bounds", "ads_offset", "door_north" */
    float pos[3];               /* X, Y, Z in DOOM game units */
    float ext[3];               /* optional half-extents / maxs or euler angles */
    float radius;               /* sphere radius when gizmo_kind == "wound_sphere" */
} df_vscript_gizmo_req_t;

typedef struct df_vscript_gizmo_report_s {
    int ok;
    char patched_rel_path[512];
    char gizmo_kind[32];
    char item_id[128];
    float pos[3];
    float ext[3];
    float radius;
    uint64_t undo_tx_id;
} df_vscript_gizmo_report_t;

/* 1. Query the 784-function Snapmap+ Lua Engine API + 16 SDK Kits + Structural
 *    Event/Branch/Math/Co-op/SnapMap/CustomLua visual node catalog.
 *    Returns a malloc'd UTF-8 JSON object `{"ok":true,"total_nodes":N,"categories":[...],"nodes":[...]}`
 *    (caller frees with `free()`). */
char *df_vscript_catalog_query_json(df_core_ctx_t *core_opt,
                                    const char *query_opt,
                                    const char *module_opt,
                                    const char *realm_opt,
                                    df_diag_list_t *diags);

/* 2. Scaffold a starter visual document under `<mod_dir>/.studio/{logic,fsm,timelines}/`:
 *    - kind == "logic":    `<mod_dir>/.studio/logic/<name>.graph.json`
 *      templates: "weapon-proc", "enemy-hooks", "custom-tile", "coop-event", "hud-reactive"
 *    - kind == "fsm":      `<mod_dir>/.studio/fsm/<name>.state.json`
 *      templates: "enemy-boss", "enemy-ranged", "companion", "dynamic-music"
 *    - kind == "timeline": `<mod_dir>/.studio/timelines/<name>.timeline.json`
 *      templates: "weapon-reload", "actor-attack", "glory-kill", "fx-curve"
 *    Writes resolved path into `out_json_path` (`out_cap` bytes) and returns 1 on success. */
int df_vscript_init_doc(df_core_ctx_t *core_opt,
                        const char *mod_dir,
                        const char *kind,
                        const char *name,
                        const char *template_id,
                        const char *target_decl_rel_opt,
                        char *out_json_path,
                        size_t out_cap,
                        df_diag_list_t *diags);

/* 3. Validate and compile a single `.graph.json`, `.state.json`, or `.timeline.json`
 *    into idiomatic `scripts/*.lua` (with `-- @df:node <id>` + `.sourcemap.json`)
 *    or non-destructive 3-way CST-merged `*.decl` files. */
int df_vscript_compile_file(df_core_ctx_t *core_opt,
                            const char *mod_dir_opt,
                            const char *doc_json_path,
                            df_vscript_compile_report_t *out_rep,
                            df_diag_list_t *diags);

/* 4. Compile all `.studio/logic/*.graph.json`, `.studio/fsm/*.state.json`, and
 *    `.studio/timelines/*.timeline.json` documents inside `mod_dir`, then run
 *    offline Layer 1-6 + 2-peer Lua Co-op verification. */
int df_vscript_compile_mod(df_core_ctx_t *core_opt,
                           const char *mod_dir,
                           int *out_docs_compiled,
                           df_diag_list_t *diags);

/* 5. Read-only visual inspection of any hand-authored or generated `.lua` script:
 *    extracts `requires`, `enemies`, `weapons`, `events`, `functions`, `api_calls`,
 *    `realm_summary`, `has_visual_sidecar`, `sidecar_rel_path`, and `node_line_map`
 *    from `-- @df:node <id>` annotations without mutating the file.
 *    Returns malloc'd UTF-8 JSON object (caller frees with `free()`). */
char *df_vscript_inspect_lua_json(df_core_ctx_t *core_opt,
                                  const char *mod_dir_opt,
                                  const char *lua_path,
                                  df_diag_list_t *diags);

/* 6. Apply a 3D Viewport Spatial Gizmo drag/edit (`socket`, `wound_sphere`,
 *    `editor_bounds`, `weapon_sight`, `room_anchor`) to the mod's `.decl` / `.studio`
 *    recipe via 3-way comment-preserving CST merge + atomic `undo.journal` entry.
 *    Also supports enumerating active 3D gizmos for an open workspace/file as JSON. */
int df_vscript_apply_gizmo(df_core_ctx_t *core_opt,
                           const df_vscript_gizmo_req_t *req,
                           df_vscript_gizmo_report_t *out_rep,
                           df_diag_list_t *diags);

char *df_vscript_list_gizmos_json(df_core_ctx_t *core_opt,
                                  const char *mod_dir,
                                  const char *active_rel_path_opt,
                                  df_diag_list_t *diags);

/* -------------------------------------------------------------------------
 * WebView2 <-> C++ Bridge JSON RPC Protocol (Shared by Lane 2 & Lane 3):
 *
 * Requests (JS -> C++ `post({ cmd: ... })`):
 *   1. `{ cmd: "vscriptCatalog", query: "", module: "", realm: "" }`
 *      -> posts `{ kind: "vscriptCatalogResult", catalog: <df_vscript_catalog_query_json> }`
 *   2. `{ cmd: "vscriptListDocs" }`
 *      -> posts `{ kind: "vscriptDocsList", logic: [...relPaths], fsm: [...relPaths], timelines: [...relPaths] }`
 *   3. `{ cmd: "vscriptInitDoc", docKind: "logic"|"fsm"|"timeline", name: "slug", templateId: "...", targetDecl: "" }`
 *      -> posts `{ kind: "vscriptDocLoaded", ok: true, docKind: "...", relPath: ".studio/...", doc: {...} }`
 *   4. `{ cmd: "vscriptLoadDoc", relPath: ".studio/..." }`
 *      -> posts `{ kind: "vscriptDocLoaded", ok: true, docKind: "...", relPath: "...", doc: {...}, sourcemap: {...} }`
 *   5. `{ cmd: "vscriptSaveCompile", relPath: ".studio/...", content: "{...json...}" }`
 *      -> writes sidecar, calls `df_vscript_compile_file`, refreshes file tree + open code if matching,
 *         posts `{ kind: "vscriptCompileResult", ok: bool, relPath: "...", outPrimaryRel: "scripts/...",
 *                  sourcemap: {...}, report: {...}, diagnostics: [...] }`
 *   6. `{ cmd: "vscriptInspectLua", relPath: "scripts/main.lua" }`
 *      -> posts `{ kind: "vscriptInspectResult", relPath: "...", info: <df_vscript_inspect_lua_json> }`
 *   7. `{ cmd: "gizmoList", relPath: "entities/..." }`
 *      -> posts `{ kind: "gizmoListResult", gizmos: [...] }`
 *   8. `{ cmd: "gizmoApply", targetRelPath: "...", gizmoKind: "...", itemId: "...", pos: [x,y,z], ext: [x,y,z], radius: r }`
 *      -> calls `df_vscript_apply_gizmo`, updates viewport gizmo state, posts `{ kind: "gizmoApplied", ok: bool, report: {...} }`
 * ------------------------------------------------------------------------- */

#ifdef __cplusplus
}
#endif

#endif /* DF_VSCRIPT_H */
