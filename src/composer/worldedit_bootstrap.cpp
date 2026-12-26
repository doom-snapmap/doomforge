/* worldedit_bootstrap.cpp -- Initial compilable baseline for df_worldedit_* on main
 * while parallel Phase 7 lanes build out the full CSG/terrain/volume/navmesh engine.
 * Replaced by src/composer/worldedit_*.cpp in Lane 1. Pure 7-bit ASCII.
 */
#include "df_composer.h"

#include <cstdlib>
#include <cstring>

static char *we_dup(const char *s)
{
    size_t n = s ? std::strlen(s) : 0;
    char *p = (char *)std::malloc(n + 1);
    if (p) {
        if (n) std::memcpy(p, s, n);
        p[n] = '\0';
    }
    return p;
}

extern "C" int df_worldedit_init(df_core_ctx_t *core_opt,
                                 const char *mod_dir,
                                 const char *room_name,
                                 const char *template_id,
                                 char *out_world_json_path,
                                 size_t out_cap,
                                 df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)room_name; (void)template_id; (void)diags;
    if (out_world_json_path && out_cap > 0) out_world_json_path[0] = '\0';
    return 0;
}

extern "C" char *df_worldedit_mutate_json(df_core_ctx_t *core_opt,
                                          const char *mod_dir,
                                          const char *room_name,
                                          const char *op_json,
                                          df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)room_name; (void)op_json; (void)diags;
    return we_dup("{\"ok\":true,\"brushes\":[],\"terrains\":[],\"volumes\":[]}");
}

extern "C" int df_worldedit_sculpt_terrain(df_core_ctx_t *core_opt,
                                           const char *mod_dir,
                                           const char *room_name,
                                           const df_worldedit_brush_req_t *stroke,
                                           int record_undo,
                                           df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)room_name; (void)stroke; (void)record_undo; (void)diags;
    return 0;
}

extern "C" char *df_worldedit_preview_json(df_core_ctx_t *core_opt,
                                           const char *mod_dir,
                                           const char *room_name,
                                           const char *nav_hull_opt,
                                           df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)room_name; (void)nav_hull_opt; (void)diags;
    return we_dup("{\"ok\":true,\"brushes\":[],\"terrains\":[],\"volumes\":[],\"scale_refs\":[],\"nav_polys\":[],\"traversal_arcs\":[]}");
}

extern "C" int df_worldedit_export_module(df_core_ctx_t *core_opt,
                                          const char *mod_dir,
                                          const char *room_name,
                                          df_worldedit_export_report_t *out_rep,
                                          df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)room_name; (void)diags;
    if (out_rep) std::memset(out_rep, 0, sizeof(*out_rep));
    return 0;
}
