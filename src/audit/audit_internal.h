/* audit_internal.h -- Shared types and prototypes for the sidecar-free
 * 7-Layer Offline idTech 6 Build-Check.
 */
#ifndef DF_AUDIT_INTERNAL_H
#define DF_AUDIT_INTERNAL_H

#include "df_audit.h"
#include "modbundle.h"
#include "decl_tree.h"

#include <stddef.h>
#include <stdint.h>

typedef struct df_audit_file_s {
    char *rel_path;             /* forward-slash mod-relative path */
    char *abs_path;             /* native Win32 path */
    uint64_t size;
    uint64_t mtime;
    unsigned char *cached_bytes;
    size_t cached_len;
    int cached_loaded;
    unsigned char prefix_bytes[2048];
    size_t prefix_len;
} df_audit_file_t;

typedef struct df_audit_decl_s {
    char *type;                 /* canonical engine decl type */
    char *name;                 /* logical decl name (lowercase) */
    char *inherit;              /* top-level inherit target if present (lowercase) */
    int file_idx;               /* index in ctx->files */
    sh_dt *tree;                /* parsed decl_tree if brace grammar */
    int is_sdk_source;          /* 1 if Graphics SDK / look source */
    char *compiled_text;        /* compiled engine decl text if SDK/look */
    size_t compiled_len;
    sh_dt *compiled_tree;       /* parsed decl_tree of compiled_text */
    int next_by_name;           /* O(1) hash chain by lowercase name */
} df_audit_decl_t;

typedef struct df_audit_skel_s {
    int file_idx;
    char *rel_path;
    char *logical_name;         /* lowercase stem / resource key */
    unsigned nj;
    unsigned num_user_channels;
    char (*joint_names)[64];
    int16_t *parent;
    float (*world_mat)[12];     /* 3x4 model-space bind-pose matrix per joint */
} df_audit_skel_t;

typedef struct df_audit_anim_s {
    int file_idx;
    char *rel_path;
    char *logical_name;
    int num_frames;
    int fps;
    int num_anim_joints;
    int valid;
    int next_by_stem;           /* O(1) hash chain by lowercase stem */
} df_audit_anim_t;

typedef struct df_audit_frame_ev_s {
    char anim_ref[260];
    int frame;
    int line;
    char cmd[64];
    char arg[128];
} df_audit_frame_ev_t;

typedef struct df_audit_rig_s {
    int decl_idx;
    int file_idx;
    char *name;                 /* logical md6Def name (lowercase) */
    char *mesh_ref;             /* referenced .bmd6model */
    int skel_idx;               /* index into ctx->skels, or -1 */
    int is_snapeditor;
    char (*tags)[64];
    char (*tag_parents)[64];
    int *tag_lines;
    int tag_count;
    int tag_cap;
    df_audit_frame_ev_t *events;
    int event_count;
    int event_cap;
} df_audit_rig_t;

typedef struct df_audit_mat_usage_s {
    int decl_idx;
    int file_idx;
    char *name;                 /* logical material name (lowercase) */
    int is_opaque_pass;         /* 1 = opaque layered/skinvmtr/outside without cutout/blend */
    int has_alphatest;
    int is_translucent;
    int is_basicblend;
    int is_sky;
    int uses_wound_clip_off;    /* usewoundclip 0 */
    int has_wound_prepass;      /* prezdrawwound or prezdrawdeathfade */
    char (*image_refs)[260];
    int image_ref_count;
    int image_ref_cap;
} df_audit_mat_usage_t;

typedef struct df_audit_ctx_s {
    df_core_ctx_t *core;
    const char *mod_dir;
    const df_audit_opts_t *opts;
    df_audit_report_t *report;
    df_diag_list_t *diags;

    char salt[65];
    int has_studio_dir;
    uint64_t tree_digest;

    sh_mb_bundle bundle;
    int bundle_inited;
    int bundle_ok;

    df_audit_file_t *files;
    size_t file_count;
    size_t file_cap;

    df_audit_decl_t *decls;
    size_t decl_count;
    size_t decl_cap;
    int *decl_buckets;
    size_t decl_bucket_mask;

    df_audit_skel_t *skels;
    size_t skel_count;
    size_t skel_cap;

    df_audit_anim_t *anims;
    size_t anim_count;
    size_t anim_cap;
    int *anim_buckets;
    size_t anim_bucket_mask;

    df_audit_rig_t *rigs;
    size_t rig_count;
    size_t rig_cap;

    df_audit_mat_usage_t *mats;
    size_t mat_count;
    size_t mat_cap;

    /* Materials or renderParms dynamically driven by FX_RENDERPARM / parmBlock / Lua */
    char (*dynamic_emissive_refs)[128];
    size_t dynamic_emissive_count;
    size_t dynamic_emissive_cap;
    int has_global_color2_driver;
} df_audit_ctx_t;

/* audit_scan.c */
char *df_audit_strdup(const char *s);
char *df_audit_strndup(const char *s, size_t n);
void df_audit_strtolower(char *s);
int df_audit_ends_with_ci(const char *s, const char *suffix);
int df_audit_starts_with_ci(const char *s, const char *prefix);
int df_audit_scan_workspace(df_audit_ctx_t *ctx);
void df_audit_parallel_prefetch(df_audit_ctx_t *ctx);
const unsigned char *df_audit_read_file(df_audit_ctx_t *ctx, size_t file_idx, size_t *out_len);
const unsigned char *df_audit_peek_prefix(df_audit_ctx_t *ctx, size_t file_idx, size_t want, size_t *out_got);
int df_audit_read_prefix(const char *abs_path, unsigned char *buf, size_t want, size_t *out_got);
int df_audit_find_file_rel(const df_audit_ctx_t *ctx, const char *rel_path);
void df_audit_rebuild_decl_index(df_audit_ctx_t *ctx);
uint32_t df_audit_hash_ci(const char *s);
int df_audit_find_decl(const df_audit_ctx_t *ctx, const char *type_opt, const char *name);
int df_audit_decl_exists_anywhere(const df_audit_ctx_t *ctx, const char *type, const char *name);
int df_audit_apply_fixes(df_audit_ctx_t *ctx, const df_diag_list_t *source_diags);
void df_audit_ctx_free(df_audit_ctx_t *ctx);

/* Layer runners */
void df_audit_preindex_skels_and_anims(df_audit_ctx_t *ctx);
void df_audit_run_layer1(df_audit_ctx_t *ctx);
void df_audit_run_layer2(df_audit_ctx_t *ctx);
void df_audit_run_layer3_rig_img(df_audit_ctx_t *ctx);
void df_audit_run_layer3_world_media(df_audit_ctx_t *ctx);
void df_audit_run_layer4(df_audit_ctx_t *ctx);
void df_audit_run_layer6_static(df_audit_ctx_t *ctx);
void df_audit_run_layer7(df_audit_ctx_t *ctx);

#endif /* DF_AUDIT_INTERNAL_H */
