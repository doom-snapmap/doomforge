/* cli_internal.h -- Shared JSON builder/parser, filesystem helpers, and command
 * execution primitives across Doomforge CLI, converter shims, and MCP server.
 */
#ifndef DF_CLI_INTERNAL_H
#define DF_CLI_INTERNAL_H

#include <stddef.h>
#include <stdint.h>

#include "../core/df_core.h"
#include "../core/livelink/df_livelink.h"
#include "../episode/df_episode.h"
#include "../cook/df_cook.h"
#include "../audit/df_audit.h"
#include "../sim/df_sim.h"
#include "../vscript/df_vscript.h"
#include "../composer/df_composer.h"
#include "../codeintel/df_code_intel.h"
#include "../frontier/df_frontier.h"
#include "../workbenches/df_deep_tune.h"
#include "../workbenches/df_workbenches.h"
#include "../importers/df_importers.h"
#include "../mounts/df_mounts.h"
#include "df_cli.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ---------------- Dynamic JSON output buffer ---------------- */

typedef struct df_jbuf_s {
    char *p;
    size_t len;
    size_t cap;
    int oom;
} df_jbuf_t;

void df_jbuf_init(df_jbuf_t *b);
void df_jbuf_free(df_jbuf_t *b);
void df_jbuf_raw(df_jbuf_t *b, const char *s);
void df_jbuf_raw_n(df_jbuf_t *b, const char *s, size_t n);
void df_jbuf_printf(df_jbuf_t *b, const char *fmt, ...);
void df_jbuf_str(df_jbuf_t *b, const char *s);
void df_jbuf_str_n(df_jbuf_t *b, const char *s, size_t n);
void df_jbuf_bool(df_jbuf_t *b, int v);
void df_jbuf_i64(df_jbuf_t *b, int64_t v);
void df_jbuf_u64(df_jbuf_t *b, uint64_t v);
void df_jbuf_f64(df_jbuf_t *b, double v);

void df_jbuf_append_diags(df_jbuf_t *b, const df_diag_list_t *list);
void df_jbuf_append_diag_fields(df_jbuf_t *b, const df_diag_list_t *list);
void df_jbuf_append_build_obj(df_jbuf_t *b, const df_build_summary_t *sum);

/* ---------------- Recursive JSON DOM parser ---------------- */

typedef enum df_jtype_e {
    DF_JSON_NULL = 0,
    DF_JSON_BOOL = 1,
    DF_JSON_NUMBER = 2,
    DF_JSON_STRING = 3,
    DF_JSON_ARRAY = 4,
    DF_JSON_OBJECT = 5
} df_jtype_t;

typedef struct df_jval_s df_jval_t;

typedef struct df_jkv_s {
    char *key;
    df_jval_t *val;
} df_jkv_t;

struct df_jval_s {
    df_jtype_t type;
    int bval;
    double nval;
    int64_t ival;
    int is_int;
    char *sval;
    size_t slen;
    df_jval_t **items;
    df_jkv_t *pairs;
    size_t count;
    size_t cap;
};

df_jval_t *df_json_new(df_jtype_t type);
df_jval_t *df_json_new_str(const char *s);
df_jval_t *df_json_new_bool(int b);
df_jval_t *df_json_new_num(double n, int is_int, int64_t iv);
int df_json_arr_push(df_jval_t *arr, df_jval_t *item);
int df_json_obj_set(df_jval_t *obj, const char *key, df_jval_t *val);

df_jval_t *df_json_parse(const char *text, size_t len, char *err_buf, size_t err_cap);
void df_json_free(df_jval_t *v);
void df_json_serialize(const df_jval_t *v, df_jbuf_t *out, int pretty, int indent);

const df_jval_t *df_json_get(const df_jval_t *obj, const char *key);
df_jval_t *df_json_get_mut(df_jval_t *obj, const char *key);
const char *df_json_str(const df_jval_t *obj, const char *key, const char *def_val);
int df_json_bool(const df_jval_t *obj, const char *key, int def_val);
int64_t df_json_i64(const df_jval_t *obj, const char *key, int64_t def_val);
double df_json_f64(const df_jval_t *obj, const char *key, double def_val);

/* ---------------- Filesystem & path helpers ---------------- */

char *df_cli_strdup(const char *s);
char *df_cli_strndup(const char *s, size_t n);
int df_cli_file_exists(const char *path);
int df_cli_dir_exists(const char *path);
int df_cli_path_exists(const char *path);
int df_cli_ensure_dir_tree(const char *dir_path);
int df_cli_ensure_parent_dir(const char *file_path);
int df_cli_read_file(const char *path, unsigned char **out_bytes, size_t *out_len);
int df_cli_write_file_if_missing(const char *path, const char *text);
int df_cli_write_bytes(const char *path, const unsigned char *bytes, size_t len);
void df_cli_join_path(char *out, size_t cap, const char *a, const char *b);
void df_cli_normalize_slashes(char *s, char sep);
int df_cli_sanitize_asset_name(const char *raw, char *out, size_t cap);
void df_cli_stem_from_path(const char *path, char *out, size_t cap);

/* Phase 0 fallback undo stack (.studio\local\cli_undo_fallback.bin), consulted
 * strictly when .studio\local\undo.journal is absent so p1-core-bridge owns undo
 * seamlessly after merge while standalone worktree tests revert files cleanly. */
void df_cli_undo_fallback_record(const char *mod_dir, const char *rel_path);
int df_cli_undo_fallback_revert(const char *mod_dir, char *out_reverted_path, size_t cap);

/* ---------------- Shared command operations (CLI & MCP) ---------------- */

typedef struct df_patch_kv_s {
    const char *key;
    const char *value;
} df_patch_kv_t;

int df_cli_do_init(const char *mod_dir, const char *mod_id, const char *title,
                   const char *author, const char *template_kind,
                   df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_inspect(df_core_ctx_t *core_opt, const char *doom_root,
                      const char *target_a, const char *target_b_opt,
                      int json_out, df_jbuf_t *out_json);

int df_cli_do_patch(const char *mod_dir, const char *rel_path,
                    const df_patch_kv_t *sets, size_t set_count,
                    const char *write_text, int has_write_text,
                    const char *actor, df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_undo(const char *mod_dir, df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_build(df_core_ctx_t *core, const char *mod_dir, int write_manifest,
                    df_build_summary_t *out_sum, df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_audit(df_core_ctx_t *core, const char *mod_dir, const df_audit_opts_t *opts,
                    df_audit_report_t *out_rep, df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_sim(df_core_ctx_t *core, const char *mod_dir, const df_sim_opts_t *opts,
                  df_sim_report_t *out_rep, df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_reload_live(const char *mod_dir, uint32_t target_pid, uint32_t timeout_ms,
                          df_jbuf_t *out_json, int *out_connected);

int df_cli_do_reload_live_ex(df_core_ctx_t *core_opt, const df_livelink_req_t *req,
                             df_livelink_report_t *out_rep, df_jbuf_t *out_json,
                             df_diag_list_t *diags);

int df_cli_do_episode_init(const char *episode_dir, const char *episode_id,
                           const char *title, const char *author,
                           df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_episode_audit(df_core_ctx_t *core_opt, const char *episode_dir,
                            df_episode_audit_report_t *out_rep, df_jbuf_t *out_json,
                            df_diag_list_t *diags);

int df_cli_do_sandbox(df_core_ctx_t *core_opt, const df_sandbox_req_t *req,
                      df_sandbox_report_t *out_rep, df_jbuf_t *out_json,
                      df_diag_list_t *diags);

int df_cli_do_debug(const df_dap_req_t *req, df_dap_report_t *out_rep,
                    df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_vscript_init(df_core_ctx_t *core_opt, const char *mod_dir,
                           const char *kind, const char *name,
                           const char *template_id, const char *target_decl_opt,
                           df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_vscript_compile(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                              const char *doc_or_dir_path, int compile_all_mod,
                              df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_worldedit(df_core_ctx_t *core_opt, const char *action,
                        const char *mod_dir, const char *room_name,
                        const char *template_id, const char *op_json,
                        const df_worldedit_brush_req_t *stroke_opt,
                        const char *nav_hull_opt,
                        df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_compose(df_core_ctx_t *core_opt, const char *action,
                      const char *domain, const char *mod_dir,
                      const char *name, const char *template_id,
                      const char *sidecar_path_opt, const char *doc_json_opt,
                      df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_code_intel(df_core_ctx_t *core_opt, df_code_intel_ctx_t *ci_opt,
                         const char *action, const char *mod_dir,
                         const char *rel_path, const char *buffer_text_opt,
                         int line_1based, int col_1based,
                         const char *active_rig_opt, const char *fix_json_opt,
                         int apply_fixes, df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_frontier(df_core_ctx_t *core_opt, const char *action,
                       const char *studio, const char *mod_dir,
                       const char *subkind, const char *slug,
                       const char *template_id, const char *sidecar_path_opt,
                       const char *payload_json_opt,
                       df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_tune(df_core_ctx_t *core_opt, const char *domain,
                   const char *action, const char *mod_dir,
                   const char *params_json_opt,
                   df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_do_hud_studio(df_core_ctx_t *core_opt, const char *action,
                         const char *mod_dir, const char *params_json_opt,
                         df_jbuf_t *out_json, df_diag_list_t *diags);

int df_cli_cook_from_json(const df_jval_t *args, df_jbuf_t *out_json, df_diag_list_t *diags);
int df_cli_convert_from_json(const df_jval_t *args, df_jbuf_t *out_json);
void df_cli_convert_catalog_json(df_jbuf_t *out_json);
void df_cli_templates_catalog_json(df_jbuf_t *out_json);

#ifdef __cplusplus
}
#endif

#endif /* DF_CLI_INTERNAL_H */
