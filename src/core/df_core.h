/* df_core.h -- Warm libsnapmap_core bridge, .studio/ sidecar workspace,
 * structured diagnostics, 3-way CST merger, and transactional undo journal.
 */
#ifndef DF_CORE_H
#define DF_CORE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#ifndef DOOMFORGE_VERSION
#define DOOMFORGE_VERSION "0.1.0-dev"
#endif

#define DF_STUDIO_DIR        ".studio"
#define DF_STUDIO_SOURCES    ".studio\\sources"
#define DF_STUDIO_RECIPES    ".studio\\recipes"
#define DF_STUDIO_LEDGER_DIR ".studio\\ledger"
#define DF_STUDIO_COOK_STATE ".studio\\ledger\\cook-state.json"
#define DF_STUDIO_LOCAL_DIR  ".studio\\local"
#define DF_STUDIO_UNDO_FILE  ".studio\\local\\undo.journal"

typedef enum df_severity_e {
    DF_SEV_INFO = 0,
    DF_SEV_WARNING = 1,
    DF_SEV_ERROR = 2
} df_severity_t;

typedef struct df_fix_s {
    char *kind;        /* e.g. "patch_decl", "repack_image", "rebuild_mod" */
    char *target_path; /* mod-relative path */
    char *selector;    /* optional CST key path or byte selector */
    char *replacement; /* optional replacement payload */
    char *summary;     /* human/agent readable fix summary */
} df_fix_t;

typedef struct df_diag_s {
    int layer;              /* 0 = general/core, 1..7 = 7-layer build-check */
    df_severity_t severity; /* info, warning, error */
    char *code;             /* stable machine code, e.g. "L3_OPAQUE_ALPHA_CARD" */
    char *file;             /* mod-relative or absolute path */
    int line;               /* 1-based line number, or 0 */
    char *message;          /* diagnostic text */
    df_fix_t fix;           /* optional machine-applicable suggested fix */
    int has_fix;
} df_diag_t;

typedef struct df_diag_list_s {
    df_diag_t *items;
    size_t count;
    size_t cap;
    size_t error_count;
    size_t warning_count;
} df_diag_list_t;

void df_diag_list_init(df_diag_list_t *list);
void df_diag_list_free(df_diag_list_t *list);
void df_diag_add(df_diag_list_t *list, int layer, df_severity_t sev,
                 const char *code, const char *file, int line, const char *message);
void df_diag_add_fix(df_diag_list_t *list, int layer, df_severity_t sev,
                     const char *code, const char *file, int line, const char *message,
                     const char *fix_kind, const char *target_path,
                     const char *selector, const char *replacement, const char *fix_summary);
char *df_diag_list_to_json(const df_diag_list_t *list, int ok_override);

/* Warm libsnapmap_core context: keeps DOOM 2016 stock archive indexes warm across calls. */
typedef struct df_core_ctx_s {
    int initialized;
    int has_doom_install;
    char doom_root[1024];
    char mods_root[1024];
} df_core_ctx_t;

int df_core_auto_detect_doom(char *out_buf, size_t cap);
int df_core_default_mods_root(char *out_buf, size_t cap);
int df_core_init(df_core_ctx_t *ctx, const char *doom_root, const char *mods_root, df_diag_list_t *diags);
void df_core_shutdown(df_core_ctx_t *ctx);

/* Stock archive queries & HDP offline page decoding via third_party/idjxr/hdp.c. */
int df_core_stock_exists(const df_core_ctx_t *ctx, const char *resource_path);
int df_core_stock_read(const df_core_ctx_t *ctx, const char *resource_path,
                       unsigned char **out_bytes, size_t *out_len);
int df_core_hdp_decode_plane(const unsigned char *stream, int len,
                             int subversion, int overlap, int rbswap, int alpha,
                             int cf, int bd, int trimflex,
                             int width, int height, int rgb_order,
                             unsigned char *out_rgba);

/* Rule-46 mod build wrapper around libsnapmap_core (modbundle + SDK + look + Lua check). */
typedef struct df_build_summary_s {
    char id[64];
    char hash[65];
    size_t file_count;
    uint64_t total_size;
    int placeable;
} df_build_summary_t;

int df_core_build_mod(df_core_ctx_t *ctx, const char *mod_dir, int write_manifest,
                      df_build_summary_t *out_summary, df_diag_list_t *diags);

/* .studio/ sidecar workspace creation, 3-way structural CST merge, and undo journal. */
int df_studio_ensure_layout(const char *mod_dir, df_diag_list_t *diags);
int df_studio_init_project(const char *mod_dir, const char *mod_id,
                           const char *title, const char *author,
                           const char *template_kind, df_diag_list_t *diags);

/* Comment-preserving 3-way structural CST merge for idTech 6 decls and JSON configs.
 * Preserves hand-authored edits in `ours_text` while merging newly cooked keys in `theirs_text`
 * relative to `base_text` (from .studio/ledger/cook-state.json). */
int df_cst_merge_3way(const char *base_text, const char *theirs_text, const char *ours_text,
                      char **out_merged, int *out_conflict_count, df_diag_list_t *diags);

/* Transactional undo journal (.studio/local/undo.journal). */
int df_undo_record_write(const char *mod_dir, const char *rel_path,
                         const unsigned char *new_bytes, size_t new_len,
                         const char *actor_label, df_diag_list_t *diags);
int df_undo_revert_last(const char *mod_dir, char *out_reverted_path, size_t cap, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_CORE_H */
