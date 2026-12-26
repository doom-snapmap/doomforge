/* df_episode.h -- Multi-map `type episode` campaign workspace, Progression
 * Continuity & Graph Reachability Auditor, deduplicated SHA-256 unit-slice
 * closure calculator, and 1-Click Ephemeral Sandbox Arena synthesizer.
 */
#ifndef DF_EPISODE_H
#define DF_EPISODE_H

#include <stddef.h>
#include <stdint.h>

#include "../core/df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ---------------- `episode.json` DOM & Continuity Auditor ---------------- */

typedef struct df_episode_chapter_s {
    char id[128];
    char title[256];
    char map_rel[512];
    char **spawns;
    size_t spawn_count;
    int par_time_s;
} df_episode_chapter_t;

typedef struct df_episode_transition_s {
    char from_chapter[128];
    char exit_id[128];
    char to_chapter[128];
    char spawn_tag[128];
} df_episode_transition_t;

typedef struct df_episode_flag_spec_s {
    char name[128];
    char kind[32]; /* "bool" or "int" */
    int min_val;
    int max_val;
} df_episode_flag_spec_t;

typedef struct df_episode_schema_s {
    int present;
    int carry_weapons;
    int carry_ammo;
    int carry_armor_and_max_stats;
    int carry_perks;
    int max_health_cap;
    int max_armor_cap;
    char **allowed_weapons;
    size_t allowed_weapon_count;
    df_episode_flag_spec_t *flags;
    size_t flag_count;
} df_episode_schema_t;

typedef struct df_episode_doc_s {
    int format;
    char episode_id[128];
    char title[256];
    char version[64];
    char entry_chapter[128];
    int save_slots; /* 1..3 */
    char **shared_mods;
    size_t shared_mod_count;
    df_episode_chapter_t *chapters;
    size_t chapter_count;
    df_episode_transition_t *transitions;
    size_t transition_count;
    df_episode_schema_t progression_schema;
} df_episode_doc_t;

typedef struct df_episode_closure_s {
    size_t resolved_mod_count;
    size_t total_unit_references;   /* chapter_count * mod units before SHA-256 dedup */
    size_t unique_unit_count;       /* deduplicated unit count across the entire episode */
    uint64_t total_bytes_unshared;  /* byte footprint if duplicated per chapter */
    uint64_t deduplicated_bytes;    /* byte footprint after SHA-256 unit deduplication */
    uint64_t bytes_saved;           /* total_bytes_unshared - deduplicated_bytes */
    char (*unique_unit_hashes)[65]; /* malloc'd array of unique 64-hex SHA-256 unit hashes */
    char **unique_unit_roots;       /* malloc'd parallel array of mod:root identifiers */
} df_episode_closure_t;

typedef struct df_episode_audit_report_s {
    int passed;
    char episode_id[128];
    char entry_chapter[128];
    int save_slots;
    size_t chapter_count;
    size_t reachable_chapter_count;
    size_t unreachable_chapter_count;
    size_t transition_count;
    size_t broken_transition_count;
    size_t rawmaps_verified;
    int has_hub_backtracking;
    double elapsed_ms;
    df_episode_closure_t closure;
} df_episode_audit_report_t;

/* Scaffold a new multi-map episode workspace with episode.json, .studio/project.json,
 * and starter validated SnapMap .rawmap chapter files under chapters/. */
int df_episode_init(const char *episode_dir, const char *episode_id,
                    const char *title, const char *author, df_diag_list_t *diags);

/* Load and structurally parse <episode_dir>/episode.json (or a direct episode.json path). */
int df_episode_load(const char *episode_dir_or_json, df_episode_doc_t *out_doc, df_diag_list_t *diags);
void df_episode_free(df_episode_doc_t *doc);

/* Compute deduplicated SHA-256 unit-slice closure across shared_mods via df_core_slice_units. */
int df_episode_slice_closure(df_core_ctx_t *core_opt, const char *episode_dir,
                             const df_episode_doc_t *doc, df_episode_closure_t *out_closure,
                             df_diag_list_t *diags);
void df_episode_closure_free(df_episode_closure_t *closure);

/* Full Progression Continuity & Graph Reachability Audit on an episode workspace. */
int df_episode_audit(df_core_ctx_t *core_opt, const char *episode_dir,
                     df_episode_audit_report_t *out_report, df_diag_list_t *diags);
void df_episode_audit_report_free(df_episode_audit_report_t *report);

/* ---------------- 1-Click Ephemeral Sandbox Arena Synthesizer ---------------- */

typedef struct df_sandbox_req_s {
    const char *mod_dir;            /* optional Rule-46 mod directory to embed in carrier header */
    const char *preset;             /* "auto", "enemy", "weapon", "prop", "gui", or "module" */
    const char *target_def;         /* optional explicit placeable/module decl override */
    const char *out_rawmap_path;    /* optional output path; NULL/"" writes under %TEMP%\doomforge-sandbox\ */
    uint32_t seed;                  /* deterministic arena seed (default 1) */
} df_sandbox_req_t;

typedef struct df_sandbox_report_s {
    int ok;
    char preset_used[32];
    char mod_id[64];
    char mod_name[256];
    char mod_hash[65];
    char module_decl[256];
    char primary_target_def[256];
    char out_rawmap_path[1024];
    size_t entity_count;
    size_t station_count;
    float player_world_pos[3];
} df_sandbox_report_t;

/* Synthesize a deterministic, self-contained SnapMap test .rawmap JSON
 * (ind_totally_blank_room_4x test chamber or custom room module) in %TEMP%\doomforge-sandbox\
 * or caller's explicit path, embedding the active mod's format-3 Rule-46 dependency carrier
 * without ever modifying the user's saved maps or mod directory. */
int df_sandbox_synthesize_arena(df_core_ctx_t *core_opt, const df_sandbox_req_t *req,
                                df_sandbox_report_t *out_report, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_EPISODE_H */
