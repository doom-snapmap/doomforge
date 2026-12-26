/* audit_layer2.c -- Layer 2: Decl Grammar, Inheritance & Semantic Contracts.
 * Parses all .decl files, verifies inherit parent closure against mod + warm stock,
 * checks list num == item_count, FX_RENDERPARM/parmBlock-aware basicemissive zero_color2,
 * idDeclAF (articulatedFigure) ragdoll rules ("origin"/"world" bodies, child-local-Y
 * hinge axis |cos| >= 0.99, <= 25.1 u constraint anchor stretch), and 20-sphere
 * living wound (wound3PosA..T + usewoundclip 0 depth pre-pass) consistency.
 */
#include "audit_internal.h"

#include "modlook.h"
#include "sdk.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void strip_quotes(const char *src, size_t n, char *out, size_t cap)
{
    if (!out || !cap) return;
    out[0] = '\0';
    if (!src || !n) return;
    while (n > 0 && isspace((unsigned char)*src)) { src++; n--; }
    while (n > 0 && isspace((unsigned char)src[n - 1])) n--;
    if (n >= 2 && ((src[0] == '"' && src[n - 1] == '"') || (src[0] == '\'' && src[n - 1] == '\''))) {
        src++;
        n -= 2;
    }
    size_t cp = n < cap - 1 ? n : cap - 1;
    memcpy(out, src, cp);
    out[cp] = '\0';
}

/* Classify a mod-relative .decl path into engine decl type and logical name. */
static int classify_decl_path(const df_audit_ctx_t *ctx, int file_idx, const char *rel,
                              char *out_type, size_t tcap, char *out_name, size_t ncap)
{
    out_type[0] = '\0';
    out_name[0] = '\0';

    /* 1. Prefer Rule-46 sh_mb_build classification when available (bundle.files is sorted by path). */
    if (ctx->bundle_inited && ctx->bundle.file_count > 0) {
        size_t lo = 0, hi = ctx->bundle.file_count;
        while (lo < hi) {
            size_t mid = lo + (hi - lo) / 2;
            const char *bp = ctx->bundle.files[mid].path ? ctx->bundle.files[mid].path : "";
            int cmp = _stricmp(bp, rel);
            if (cmp == 0) {
                const sh_mb_file *bf = &ctx->bundle.files[mid];
                if (bf->ptype && bf->pname) {
                    strncpy_s(out_type, tcap, bf->ptype, _TRUNCATE);
                    strncpy_s(out_name, ncap, bf->pname, _TRUNCATE);
                    df_audit_strtolower(out_name);
                    return 1;
                }
                break;
            }
            if (cmp < 0) lo = mid + 1;
            else hi = mid;
        }
    }

    /* 2. Direct path classification (works even when mod.json / sh_mb_build failed). */
    char norm[1024];
    strncpy_s(norm, sizeof(norm), rel, _TRUNCATE);
    for (char *p = norm; *p; p++) if (*p == '\\') *p = '/';
    if (!df_audit_ends_with_ci(norm, ".decl")) return 0;

    char stem[1024];
    size_t base_len = strlen(norm) - 5;
    strncpy_s(stem, sizeof(stem), norm, base_len);
    stem[base_len] = '\0';

    const char *salt = ctx->salt[0] ? ctx->salt : "dfaud001";

    static const struct { const char *folder; const char *dtype; } k_author_map[] = {
        { "editor/templates/",  "snapEditorEntityDef" },
        { "editor/inspectors/", "snapPropertyInspectorEntityDef" },
        { "entities/",          "entityDef" },
        { "materials/",         "material" },
        { "effects/",           "fx" },
        { "particles/",         "particle" },
        { "environments/",      "env" },
        { "wounds/",            "gorewounds" },
        { "sounds/",            "sound" },
        { "weapons/",           "weapon" }
    };
    for (size_t i = 0; i < sizeof(k_author_map) / sizeof(k_author_map[0]); i++) {
        size_t flen = strlen(k_author_map[i].folder);
        if (_strnicmp(stem, k_author_map[i].folder, flen) == 0) {
            const char *sub = stem + flen;
            strncpy_s(out_type, tcap, k_author_map[i].dtype, _TRUNCATE);
            if (df_audit_starts_with_ci(sub, "mods/")) {
                strncpy_s(out_name, ncap, sub, _TRUNCATE);
            } else {
                snprintf(out_name, ncap, "mods/%s/%s", salt, sub);
            }
            df_audit_strtolower(out_name);
            return 1;
        }
    }

    if (df_audit_starts_with_ci(stem, "map-modules/")) {
        const char *sub = stem + strlen("map-modules/");
        strncpy_s(out_type, tcap, "snapModule", _TRUNCATE);
        if (df_audit_starts_with_ci(sub, "maps/modules/")) {
            snprintf(out_name, ncap, "%s.decl", sub);
        } else if (df_audit_starts_with_ci(sub, "mods/")) {
            snprintf(out_name, ncap, "maps/modules/%s.decl", sub);
        } else {
            snprintf(out_name, ncap, "maps/modules/mods/%s/%s.decl", salt, sub);
        }
        df_audit_strtolower(out_name);
        return 1;
    }

    const char *gen_prefix = NULL;
    if (df_audit_starts_with_ci(stem, "assets/generated/decls/")) {
        gen_prefix = stem + strlen("assets/generated/decls/");
    } else if (df_audit_starts_with_ci(stem, "native/generated/decls/")) {
        gen_prefix = stem + strlen("native/generated/decls/");
    } else if (df_audit_starts_with_ci(stem, "generated/decls/")) {
        gen_prefix = stem + strlen("generated/decls/");
    } else if (df_audit_starts_with_ci(stem, "decls/")) {
        gen_prefix = stem + strlen("decls/");
    }
    if (gen_prefix) {
        const char *slash = strchr(gen_prefix, '/');
        if (slash) {
            size_t tn = (size_t)(slash - gen_prefix);
            size_t cp = tn < tcap - 1 ? tn : tcap - 1;
            memcpy(out_type, gen_prefix, cp);
            out_type[cp] = '\0';
            const char *sub = slash + 1;
            if (df_audit_starts_with_ci(stem, "decls/") &&
                !df_audit_starts_with_ci(sub, "mods/") &&
                !(ctx->core && ctx->core->has_doom_install && df_audit_decl_exists_anywhere(ctx, out_type, sub))) {
                snprintf(out_name, ncap, "mods/%s/%s", salt, sub);
            } else {
                strncpy_s(out_name, ncap, sub, _TRUNCATE);
            }
            df_audit_strtolower(out_name);
            return 1;
        }
    }

    if (df_audit_starts_with_ci(norm, "assets/maps/modules/") || df_audit_starts_with_ci(norm, "maps/modules/")) {
        const char *sub = df_audit_starts_with_ci(norm, "assets/") ? norm + 7 : norm;
        strncpy_s(out_type, tcap, "snapModule", _TRUNCATE);
        strncpy_s(out_name, ncap, sub, _TRUNCATE);
        df_audit_strtolower(out_name);
        return 1;
    }

    /* Fallback for meshes/*.md6.decl or arbitrary .decl */
    (void)file_idx;
    if (df_audit_ends_with_ci(norm, ".md6.decl")) {
        strncpy_s(out_type, tcap, "md6Def", _TRUNCATE);
        const char *sub = df_audit_starts_with_ci(stem, "meshes/") ? stem + 7 : stem;
        if (df_audit_starts_with_ci(sub, "mods/")) strncpy_s(out_name, ncap, sub, _TRUNCATE);
        else snprintf(out_name, ncap, "mods/%s/%s", salt, sub);
        df_audit_strtolower(out_name);
        return 1;
    }

    strncpy_s(out_type, tcap, "decl", _TRUNCATE);
    strncpy_s(out_name, ncap, stem, _TRUNCATE);
    df_audit_strtolower(out_name);
    return 1;
}

static int is_custom_lexer_decl_type(const char *dtype)
{
    return _stricmp(dtype, "articulatedFigure") == 0 ||
           _stricmp(dtype, "md6Def") == 0 ||
           _stricmp(dtype, "table") == 0 ||
           _stricmp(dtype, "visemeSet") == 0 ||
           _stricmp(dtype, "cloth") == 0 ||
           _stricmp(dtype, "sound") == 0 ||
           _stricmp(dtype, "skins") == 0 ||
           _stricmp(dtype, "breakable") == 0;
}

static int check_brace_balance(const char *txt, size_t len, int *out_err_line)
{
    int depth = 0;
    int line = 1;
    int in_str = 0;
    for (size_t i = 0; i < len; i++) {
        char c = txt[i];
        if (c == '\n') line++;
        if (in_str) {
            if (c == '\\' && i + 1 < len) { i++; continue; }
            if (c == '"') in_str = 0;
            continue;
        }
        if (c == '/' && i + 1 < len && txt[i + 1] == '/') {
            while (i < len && txt[i] != '\n') i++;
            line++;
            continue;
        }
        if (c == '/' && i + 1 < len && txt[i + 1] == '*') {
            i += 2;
            while (i + 1 < len && !(txt[i] == '*' && txt[i + 1] == '/')) {
                if (txt[i] == '\n') line++;
                i++;
            }
            i++;
            continue;
        }
        if (c == '"') { in_str = 1; continue; }
        if (c == '{') depth++;
        else if (c == '}') {
            depth--;
            if (depth < 0) {
                if (out_err_line) *out_err_line = line;
                return 0;
            }
        }
    }
    if (in_str || depth != 0) {
        if (out_err_line) *out_err_line = line;
        return 0;
    }
    return 1;
}

static void extract_top_inherit(const sh_dt *tree, char *out, size_t cap)
{
    out[0] = '\0';
    if (!tree) return;
    sh_dt_node *root = sh_dt_root((sh_dt *)tree);
    if (!root) return;
    sh_dt_node *inh = sh_dt_child(root, "inherit");
    if (!inh) {
        sh_dt_node *init = sh_dt_child(root, "init");
        if (init) inh = sh_dt_child(init, "inherit");
    }
    if (inh && inh->val && inh->val_n > 0) {
        strip_quotes(inh->val, inh->val_n, out, cap);
        df_audit_strtolower(out);
    }
}

static void check_list_num_rec(df_audit_ctx_t *ctx, const char *rel, const sh_dt_node *n)
{
    if (!n) return;
    if (n->list && n->num_delta != 0) {
        char key_name[128] = {0};
        if (n->key && n->key_n > 0) {
            size_t cp = n->key_n < sizeof(key_name) - 1 ? n->key_n : sizeof(key_name) - 1;
            memcpy(key_name, n->key, cp);
        }
        char msg[256];
        snprintf(msg, sizeof(msg),
                 "Decl list '%s' has num mismatch (num minus actual item[] count = %ld).",
                 key_name[0] ? key_name : "<root>", n->num_delta);
        df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_DECL_LIST_NUM_MISMATCH", rel, 1, msg);
    }
    for (int i = 0; i < n->nkids; i++) {
        check_list_num_rec(ctx, rel, n->kids[i]);
    }
}

static void add_dynamic_emissive_ref(df_audit_ctx_t *ctx, const char *ref)
{
    if (!ref || !ref[0]) return;
    char low[128];
    strncpy_s(low, sizeof(low), ref, _TRUNCATE);
    df_audit_strtolower(low);
    for (size_t i = 0; i < ctx->dynamic_emissive_count; i++) {
        if (strcmp(ctx->dynamic_emissive_refs[i], low) == 0) return;
    }
    if (ctx->dynamic_emissive_count == ctx->dynamic_emissive_cap) {
        size_t next = ctx->dynamic_emissive_cap ? ctx->dynamic_emissive_cap * 2 : 32;
        char (*arr)[128] = (char (*)[128])realloc(ctx->dynamic_emissive_refs, next * sizeof(*arr));
        if (!arr) return;
        ctx->dynamic_emissive_refs = arr;
        ctx->dynamic_emissive_cap = next;
    }
    strncpy_s(ctx->dynamic_emissive_refs[ctx->dynamic_emissive_count++], 128, low, _TRUNCATE);
}

static int ci_contains(const char *hay, const char *needle)
{
    if (!hay || !needle || !needle[0]) return 0;
    size_t nl = strlen(needle);
    for (const char *p = hay; *p; p++) {
        if (_strnicmp(p, needle, nl) == 0) return 1;
    }
    return 0;
}

/* Scan FX decls, entityDef parmBlocks, and Lua scripts for active FX_RENDERPARM / parmBlock
 * overrides driving `color2` so Wolf/Marauder dynamic emissives never false-positive.
 */
static void collect_dynamic_color2_drivers(df_audit_ctx_t *ctx)
{
    for (size_t i = 0; i < ctx->decl_count; i++) {
        const df_audit_decl_t *d = &ctx->decls[i];
        size_t len = 0;
        const char *raw = (const char *)df_audit_read_file(ctx, (size_t)d->file_idx, &len);
        const char *txt = d->compiled_text ? d->compiled_text : raw;
        if (!txt) continue;

        if (_stricmp(d->type, "fx") == 0) {
            if ((ci_contains(txt, "FX_RENDERPARM") && ci_contains(txt, "color2")) ||
                (raw && ci_contains(raw, "render_parm") && ci_contains(raw, "color2")) ||
                (raw && ci_contains(raw, "renderparm") && ci_contains(raw, "color2"))) {
                ctx->has_global_color2_driver = 1;
                add_dynamic_emissive_ref(ctx, d->name);
            }
        } else if (ci_contains(txt, "parmBlock") || ci_contains(txt, "renderModelInfo") ||
                   ci_contains(txt, "customSkin") || _stricmp(d->type, "skins") == 0) {
            if (ci_contains(txt, "color2")) {
                ctx->has_global_color2_driver = 1;
                /* Also extract any quoted material names in the same decl */
                const char *p = txt;
                while ((p = strchr(p, '"')) != NULL) {
                    const char *q = strchr(p + 1, '"');
                    if (!q) break;
                    size_t sl = (size_t)(q - (p + 1));
                    if (sl > 0 && sl < 120) {
                        char tok[128];
                        memcpy(tok, p + 1, sl);
                        tok[sl] = '\0';
                        add_dynamic_emissive_ref(ctx, tok);
                    }
                    p = q + 1;
                }
            }
        }
    }

    for (size_t i = 0; i < ctx->file_count; i++) {
        if (!df_audit_ends_with_ci(ctx->files[i].rel_path, ".lua")) continue;
        size_t len = 0;
        const char *txt = (const char *)df_audit_read_file(ctx, i, &len);
        if (txt && ci_contains(txt, "color2") &&
            (ci_contains(txt, "render_parm") || ci_contains(txt, "set_parm") || ci_contains(txt, "emissive"))) {
            ctx->has_global_color2_driver = 1;
        }
    }
}

static int parse_vec_floats(const char *s, float *out, int max_count)
{
    if (!s) return 0;
    const char *open = strchr(s, '{');
    if (!open) open = strchr(s, '(');
    const char *p = open ? open + 1 : s;
    int count = 0;
    while (*p && count < max_count) {
        while (*p && (isspace((unsigned char)*p) || *p == ',')) p++;
        if (*p == '}' || *p == ')' || *p == '\0') break;
        char *endp = NULL;
        float v = strtof(p, &endp);
        if (endp == p) break;
        out[count++] = v;
        p = endp;
    }
    return count;
}

static void check_material_semantics(df_audit_ctx_t *ctx, const df_audit_decl_t *d)
{
    size_t raw_len = 0;
    const char *raw = (const char *)df_audit_read_file(ctx, (size_t)d->file_idx, &raw_len);
    const char *txt = d->compiled_text ? d->compiled_text : raw;
    const char *rel = ctx->files[d->file_idx].rel_path;
    if (!txt || !raw) return;

    int is_basicemissive = 0;
    int has_color2 = 0;
    float c2[4] = { 1.0f, 1.0f, 1.0f, 1.0f };
    int color2_line = 1;
    char color2_raw_line[256] = {0};
    int use_wound_clip_zero = 0;
    int has_wound_prepass = 0;

    /* Line-by-line scan of effective material text */
    int line_no = 1;
    const char *p = txt;
    while (*p) {
        const char *eol = strchr(p, '\n');
        size_t llen = eol ? (size_t)(eol - p) : strlen(p);
        char line[512];
        size_t cp = llen < sizeof(line) - 1 ? llen : sizeof(line) - 1;
        memcpy(line, p, cp);
        line[cp] = '\0';

        char *s = line;
        while (*s && isspace((unsigned char)*s)) s++;
        if (_strnicmp(s, "stageprogram", 12) == 0 || _strnicmp(s, "ambientprogram", 14) == 0) {
            if (ci_contains(s, "basicemissive")) is_basicemissive = 1;
        } else if (_strnicmp(s, "color2", 6) == 0 && (isspace((unsigned char)s[6]) || s[6] == '=' || s[6] == '{')) {
            float tmp[4] = {0};
            int nf = parse_vec_floats(s + 6, tmp, 4);
            if (nf >= 3) {
                has_color2 = 1;
                c2[0] = tmp[0]; c2[1] = tmp[1]; c2[2] = tmp[2];
                c2[3] = nf >= 4 ? tmp[3] : 1.0f;
                color2_line = line_no;
                /* trim trailing CR/LF for fix selector */
                size_t sl = strlen(s);
                while (sl > 0 && (s[sl - 1] == '\r' || s[sl - 1] == '\n' || isspace((unsigned char)s[sl - 1]))) sl--;
                size_t scp = sl < sizeof(color2_raw_line) - 1 ? sl : sizeof(color2_raw_line) - 1;
                memcpy(color2_raw_line, s, scp);
                color2_raw_line[scp] = '\0';
            }
        } else if (_strnicmp(s, "usewoundclip", 12) == 0 && isspace((unsigned char)s[12])) {
            const char *v = s + 12;
            while (*v && isspace((unsigned char)*v)) v++;
            if (*v == '0') use_wound_clip_zero = 1;
        } else if (ci_contains(s, "prezdrawwound") || ci_contains(s, "prezdrawdeathfade")) {
            has_wound_prepass = 1;
        } else if (_strnicmp(s, "rgbemissiveuv", 13) == 0 && isspace((unsigned char)s[13])) {
            float uv[4] = {0};
            int nf = parse_vec_floats(s + 13, uv, 4);
            if (nf >= 2 && (fabsf(uv[0]) < 1e-7f || fabsf(uv[1]) < 1e-7f)) {
                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_DEGENERATE_EMISSIVE_UV", rel, line_no,
                            "Material specifies degenerate zero-scale rgbemissiveuv.");
            }
        }

        if (!eol) break;
        p = eol + 1;
        line_no++;
    }

    if (is_basicemissive && has_color2 && c2[0] <= 0.0f && c2[1] <= 0.0f && c2[2] <= 0.0f) {
        int driven = ctx->has_global_color2_driver;
        if (!driven) {
            for (size_t i = 0; i < ctx->dynamic_emissive_count; i++) {
                if (_stricmp(ctx->dynamic_emissive_refs[i], d->name) == 0) {
                    driven = 1;
                    break;
                }
            }
        }
        if (!driven) {
            df_diag_add_fix(ctx->diags, 2, DF_SEV_ERROR, "L2_ZERO_COLOR2", rel, color2_line,
                            "basicemissive material sets color2 RGB to { 0, 0, 0 } with no active FX_RENDERPARM or parmBlock override (renders pitch black).",
                            color2_raw_line[0] ? "replace_substring" : NULL,
                            rel,
                            color2_raw_line,
                            "color2\t{ 1, 1, 1, 1 }",
                            "Set basicemissive color2 to { 1, 1, 1, 1 }.");
        }
    }

    if (use_wound_clip_zero && !has_wound_prepass) {
        df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_WOUND_MISSING_PREPASS", rel, 1,
                    "Wound cap material sets 'usewoundclip 0' without declaring 'prezdrawwound' or 'prezdrawdeathfade' depth pre-pass.");
    }
}

/* ---------------- idDeclAF (articulatedFigure) Ragdoll Checks ---------------- */

typedef struct af_body_s {
    char name[64];
    char joint[64];
    float origin[3];
    float angles[3];
    int has_origin;
    int has_angles;
    int line;
} af_body_t;

static const df_audit_skel_t *find_skel_for_af_model(const df_audit_ctx_t *ctx, const char *model_name)
{
    if (!ctx || ctx->skel_count == 0) return NULL;
    if (model_name && model_name[0]) {
        /* Check md6Def decl first to find exact mesh/skel stem */
        int md_idx = df_audit_find_decl(ctx, "md6Def", model_name);
        if (md_idx >= 0) {
            size_t len = 0;
            const char *txt = (const char *)df_audit_read_file((df_audit_ctx_t *)ctx,
                                                               (size_t)ctx->decls[md_idx].file_idx, &len);
            if (txt) {
                const char *mp = strstr(txt, "mesh");
                if (mp) {
                    const char *q1 = strchr(mp, '"');
                    const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                    if (q1 && q2) {
                        char mesh_ref[256] = {0};
                        size_t n = (size_t)(q2 - (q1 + 1));
                        if (n < sizeof(mesh_ref)) memcpy(mesh_ref, q1 + 1, n);
                        const char *base = strrchr(mesh_ref, '/');
                        base = base ? base + 1 : mesh_ref;
                        char stem[128];
                        strncpy_s(stem, sizeof(stem), base, _TRUNCATE);
                        char *dot = strchr(stem, '.');
                        if (dot) *dot = '\0';
                        for (size_t s = 0; s < ctx->skel_count; s++) {
                            if (ci_contains(ctx->skels[s].rel_path, stem)) return &ctx->skels[s];
                        }
                    }
                }
            }
        }
        const char *base = strrchr(model_name, '/');
        base = base ? base + 1 : model_name;
        char stem[128];
        strncpy_s(stem, sizeof(stem), base, _TRUNCATE);
        char *dot = strchr(stem, '.');
        if (dot) *dot = '\0';
        for (size_t s = 0; s < ctx->skel_count; s++) {
            if (ci_contains(ctx->skels[s].rel_path, stem)) return &ctx->skels[s];
        }
    }
    return ctx->skel_count == 1 ? &ctx->skels[0] : NULL;
}

static int find_skel_joint(const df_audit_skel_t *sk, const char *joint_name)
{
    if (!sk || !joint_name || !joint_name[0]) return -1;
    for (unsigned j = 0; j < sk->nj; j++) {
        if (_stricmp(sk->joint_names[j], joint_name) == 0) return (int)j;
    }
    return -1;
}

static void local_y_from_angles_deg(const float ang[3], float out_y[3])
{
    const float deg2rad = 3.14159265358979323846f / 180.0f;
    float sp = sinf(ang[0] * deg2rad), cp = cosf(ang[0] * deg2rad);
    float sy = sinf(ang[1] * deg2rad), cy = cosf(ang[1] * deg2rad);
    float sr = sinf(ang[2] * deg2rad), cr = cosf(ang[2] * deg2rad);
    out_y[0] = sr * sp * cy - cr * sy;
    out_y[1] = sr * sp * sy + cr * cy;
    out_y[2] = sr * cp;
    float len = sqrtf(out_y[0] * out_y[0] + out_y[1] * out_y[1] + out_y[2] * out_y[2]);
    if (len > 1e-6f) {
        out_y[0] /= len; out_y[1] /= len; out_y[2] /= len;
    } else {
        out_y[0] = 0.0f; out_y[1] = 1.0f; out_y[2] = 0.0f;
    }
}

static int extract_first_quoted(const char *s, char *out, size_t cap)
{
    out[0] = '\0';
    const char *q1 = strchr(s, '"');
    if (!q1) return 0;
    const char *q2 = strchr(q1 + 1, '"');
    if (!q2) return 0;
    size_t n = (size_t)(q2 - (q1 + 1));
    size_t cp = n < cap - 1 ? n : cap - 1;
    memcpy(out, q1 + 1, cp);
    out[cp] = '\0';
    return 1;
}

static void check_articulated_figure(df_audit_ctx_t *ctx, const df_audit_decl_t *d)
{
    size_t len = 0;
    const char *txt = (const char *)df_audit_read_file(ctx, (size_t)d->file_idx, &len);
    const char *rel = ctx->files[d->file_idx].rel_path;
    if (!txt) return;

    char af_model[256] = {0};
    af_body_t bodies[128];
    int body_count = 0;

    enum { BLK_NONE = 0, BLK_SETTINGS, BLK_BODY, BLK_HINGE, BLK_CON } blk = BLK_NONE;
    int depth = 0;
    int blk_depth = 0;
    int line_no = 1;

    af_body_t cur_body;
    memset(&cur_body, 0, sizeof(cur_body));

    char con_name[64] = {0};
    char con_b1[64] = {0};
    char con_b2[64] = {0};
    char con_anchor_joint[64] = {0};
    float con_anchor_vec[3] = {0};
    int con_has_anchor_vec = 0;
    int con_has_anchor_joint = 0;
    float con_axis[3] = {0};
    int con_has_axis = 0;
    int con_line = 1;

    const char *p = txt;
    while (*p) {
        const char *eol = strchr(p, '\n');
        size_t llen = eol ? (size_t)(eol - p) : strlen(p);
        char line[512];
        size_t cp = llen < sizeof(line) - 1 ? llen : sizeof(line) - 1;
        memcpy(line, p, cp);
        line[cp] = '\0';

        /* strip // comment */
        char *cmt = strstr(line, "//");
        if (cmt) *cmt = '\0';
        char *s = line;
        while (*s && isspace((unsigned char)*s)) s++;

        int opens = 0, closes = 0;
        int in_q = 0;
        for (const char *c = s; *c; c++) {
            if (*c == '"') in_q = !in_q;
            else if (!in_q && *c == '{') opens++;
            else if (!in_q && *c == '}') closes++;
        }

        if (*s) {
            if (blk == BLK_NONE && opens > closes) {
                if (_strnicmp(s, "settings", 8) == 0 && (isspace((unsigned char)s[8]) || s[8] == '{')) {
                    blk = BLK_SETTINGS;
                    blk_depth = depth + 1;
                } else if (_strnicmp(s, "body", 4) == 0 && (isspace((unsigned char)s[4]) || s[4] == '"')) {
                    blk = BLK_BODY;
                    blk_depth = depth + 1;
                    memset(&cur_body, 0, sizeof(cur_body));
                    extract_first_quoted(s + 4, cur_body.name, sizeof(cur_body.name));
                    cur_body.line = line_no;
                } else if (_strnicmp(s, "hinge", 5) == 0 && (isspace((unsigned char)s[5]) || s[5] == '"')) {
                    blk = BLK_HINGE;
                    blk_depth = depth + 1;
                    extract_first_quoted(s + 5, con_name, sizeof(con_name));
                    con_b1[0] = con_b2[0] = con_anchor_joint[0] = '\0';
                    con_has_anchor_vec = con_has_anchor_joint = con_has_axis = 0;
                    con_line = line_no;
                } else if ((_strnicmp(s, "ballAndSocketJoint", 18) == 0 && (isspace((unsigned char)s[18]) || s[18] == '"')) ||
                           (_strnicmp(s, "universalJoint", 14) == 0 && (isspace((unsigned char)s[14]) || s[14] == '"')) ||
                           (_strnicmp(s, "spring", 6) == 0 && (isspace((unsigned char)s[6]) || s[6] == '"')) ||
                           (_strnicmp(s, "fixed", 5) == 0 && (isspace((unsigned char)s[5]) || s[5] == '"')) ||
                           (_strnicmp(s, "slider", 6) == 0 && (isspace((unsigned char)s[6]) || s[6] == '"'))) {
                    blk = BLK_CON;
                    blk_depth = depth + 1;
                    extract_first_quoted(s, con_name, sizeof(con_name));
                    con_b1[0] = con_b2[0] = con_anchor_joint[0] = '\0';
                    con_has_anchor_vec = con_has_anchor_joint = con_has_axis = 0;
                    con_line = line_no;
                }
            } else if (blk == BLK_SETTINGS) {
                if (_strnicmp(s, "model", 5) == 0 && isspace((unsigned char)s[5])) {
                    extract_first_quoted(s + 5, af_model, sizeof(af_model));
                } else if (_strnicmp(s, "doOverrideJointMods", 19) == 0 ||
                           _strnicmp(s, "overrideJointMod", 16) == 0) {
                    df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_AF_ETERNAL_SETTINGS_TOKEN", rel, line_no,
                                "DOOM 2016 idDeclAF rejects Eternal settings token doOverrideJointMods/overrideJointMod; set 'mod' per body.");
                }
            } else if (blk == BLK_BODY) {
                if (_strnicmp(s, "joint", 5) == 0 && (isspace((unsigned char)s[5]) || s[5] == '"')) {
                    extract_first_quoted(s + 5, cur_body.joint, sizeof(cur_body.joint));
                } else if (_strnicmp(s, "origin", 6) == 0 && (isspace((unsigned char)s[6]) || s[6] == '(')) {
                    if (parse_vec_floats(s + 6, cur_body.origin, 3) == 3) cur_body.has_origin = 1;
                } else if (_strnicmp(s, "angles", 6) == 0 && (isspace((unsigned char)s[6]) || s[6] == '(')) {
                    if (parse_vec_floats(s + 6, cur_body.angles, 3) == 3) cur_body.has_angles = 1;
                }
            } else if (blk == BLK_HINGE || blk == BLK_CON) {
                if (_strnicmp(s, "body1", 5) == 0 && (isspace((unsigned char)s[5]) || s[5] == '"')) {
                    extract_first_quoted(s + 5, con_b1, sizeof(con_b1));
                } else if (_strnicmp(s, "body2", 5) == 0 && (isspace((unsigned char)s[5]) || s[5] == '"')) {
                    extract_first_quoted(s + 5, con_b2, sizeof(con_b2));
                } else if ((_strnicmp(s, "anchor", 6) == 0 && (isspace((unsigned char)s[6]) || s[6] == '(')) ||
                           (_strnicmp(s, "anchor1", 7) == 0 && (isspace((unsigned char)s[7]) || s[7] == '('))) {
                    const char *arg = s + (s[6] == '1' ? 7 : 6);
                    if (ci_contains(arg, "joint")) {
                        if (extract_first_quoted(arg, con_anchor_joint, sizeof(con_anchor_joint))) {
                            con_has_anchor_joint = 1;
                        }
                    } else if (parse_vec_floats(arg, con_anchor_vec, 3) == 3) {
                        con_has_anchor_vec = 1;
                    }
                } else if (_strnicmp(s, "axis", 4) == 0 && (isspace((unsigned char)s[4]) || s[4] == '(')) {
                    if (ci_contains(s + 4, "bone") || ci_contains(s + 4, "joint")) {
                        /* bone/joint expression axis */
                    } else if (parse_vec_floats(s + 4, con_axis, 3) == 3) {
                        con_has_axis = 1;
                    }
                }
            }
        }

        depth += opens - closes;
        if (blk != BLK_NONE && depth < blk_depth) {
            const df_audit_skel_t *sk = find_skel_for_af_model(ctx, af_model);
            if (blk == BLK_BODY) {
                if (_stricmp(cur_body.name, "origin") == 0 || _stricmp(cur_body.name, "world") == 0) {
                    char msg[256];
                    snprintf(msg, sizeof(msg),
                             "idDeclAF body name '%s' is forbidden by DOOM 2016 ('origin' and 'world' are reserved).",
                             cur_body.name);
                    df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_AF_FORBIDDEN_BODY_NAME", rel, cur_body.line, msg);
                }
                for (int b = 0; b < body_count; b++) {
                    if (_stricmp(bodies[b].name, cur_body.name) == 0) {
                        char msg[256];
                        snprintf(msg, sizeof(msg), "Duplicate idDeclAF body name '%s'.", cur_body.name);
                        df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_AF_DUPLICATE_BODY_NAME", rel, cur_body.line, msg);
                        break;
                    }
                }
                if (body_count < 128) bodies[body_count++] = cur_body;
            } else if (blk == BLK_HINGE || blk == BLK_CON) {
                const af_body_t *b1 = NULL;
                for (int b = 0; b < body_count; b++) {
                    if (_stricmp(bodies[b].name, con_b1) == 0) { b1 = &bodies[b]; break; }
                }
                /* 1. Hinge axis alignment with child joint's bind-pose local Y (|cos| >= 0.99) */
                if (blk == BLK_HINGE && con_has_axis) {
                    float alen = sqrtf(con_axis[0] * con_axis[0] + con_axis[1] * con_axis[1] + con_axis[2] * con_axis[2]);
                    if (alen < 1e-6f) {
                        df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_AF_HINGE_AXIS_MISALIGNED", rel, con_line,
                                    "idDeclAF hinge has zero-length axis vector.");
                    } else {
                        float ax[3] = { con_axis[0] / alen, con_axis[1] / alen, con_axis[2] / alen };
                        float child_y[3] = { 0.0f, 1.0f, 0.0f };
                        int have_ref_y = 0;
                        if (sk && b1 && b1->joint[0]) {
                            int j = find_skel_joint(sk, b1->joint);
                            if (j >= 0) {
                                /* Column 1 of 3x4 row-major world_mat is local Y in model space */
                                float yx = sk->world_mat[j][1];
                                float yy = sk->world_mat[j][5];
                                float yz = sk->world_mat[j][9];
                                float yl = sqrtf(yx * yx + yy * yy + yz * yz);
                                if (yl > 1e-6f) {
                                    child_y[0] = yx / yl; child_y[1] = yy / yl; child_y[2] = yz / yl;
                                    have_ref_y = 1;
                                }
                            }
                        }
                        if (!have_ref_y && b1) {
                            if (b1->has_angles) local_y_from_angles_deg(b1->angles, child_y);
                            have_ref_y = 1;
                        }
                        if (have_ref_y) {
                            float cos_val = fabsf(ax[0] * child_y[0] + ax[1] * child_y[1] + ax[2] * child_y[2]);
                            if (cos_val < 0.99f) {
                                char msg[320];
                                snprintf(msg, sizeof(msg),
                                         "idDeclAF hinge '%s' axis (%.3f, %.3f, %.3f) misaligned with child '%s' local Y (|cos| = %.4f < 0.99; causes 313.2 rad/s limb spin).",
                                         con_name, ax[0], ax[1], ax[2],
                                         b1 ? b1->name : con_b1, cos_val);
                                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_AF_HINGE_AXIS_MISALIGNED", rel, con_line, msg);
                            }
                        }
                    }
                }

                /* 2. Constraint anchor distance <= 25.1 units from child bind position */
                if (b1 && (con_has_anchor_vec || con_has_anchor_joint)) {
                    float child_pos[3] = {0};
                    int have_child_pos = 0;
                    if (sk && b1->joint[0]) {
                        int j = find_skel_joint(sk, b1->joint);
                        if (j >= 0) {
                            child_pos[0] = sk->world_mat[j][3];
                            child_pos[1] = sk->world_mat[j][7];
                            child_pos[2] = sk->world_mat[j][11];
                            have_child_pos = 1;
                        }
                    }
                    if (!have_child_pos && b1->has_origin) {
                        child_pos[0] = b1->origin[0];
                        child_pos[1] = b1->origin[1];
                        child_pos[2] = b1->origin[2];
                        have_child_pos = 1;
                    }

                    float anchor_pos[3] = {0};
                    int have_anchor_pos = 0;
                    if (con_has_anchor_vec) {
                        anchor_pos[0] = con_anchor_vec[0];
                        anchor_pos[1] = con_anchor_vec[1];
                        anchor_pos[2] = con_anchor_vec[2];
                        have_anchor_pos = 1;
                    } else if (con_has_anchor_joint && sk) {
                        int aj = find_skel_joint(sk, con_anchor_joint);
                        if (aj >= 0) {
                            anchor_pos[0] = sk->world_mat[aj][3];
                            anchor_pos[1] = sk->world_mat[aj][7];
                            anchor_pos[2] = sk->world_mat[aj][11];
                            have_anchor_pos = 1;
                        }
                    }

                    if (have_child_pos && have_anchor_pos) {
                        float dx = anchor_pos[0] - child_pos[0];
                        float dy = anchor_pos[1] - child_pos[1];
                        float dz = anchor_pos[2] - child_pos[2];
                        float dist = sqrtf(dx * dx + dy * dy + dz * dz);
                        if (dist > 25.1f) {
                            char msg[320];
                            snprintf(msg, sizeof(msg),
                                     "idDeclAF constraint '%s' anchor distance %.2f u exceeds 25.1 u limit from child body '%s'.",
                                     con_name, dist, b1->name);
                            df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_AF_ANCHOR_DISTANCE_EXCEEDED", rel, con_line, msg);
                        }
                    }
                }
            }
            blk = BLK_NONE;
        }

        if (!eol) break;
        p = eol + 1;
        line_no++;
    }
}

/* ---------------- 20-Sphere Living Wound (wound3PosA..T) Checks ---------------- */

static void check_wound_semantics(df_audit_ctx_t *ctx, const df_audit_decl_t *d)
{
    size_t len = 0;
    const char *raw = (const char *)df_audit_read_file(ctx, (size_t)d->file_idx, &len);
    const char *txt = d->compiled_text ? d->compiled_text : raw;
    const char *rel = ctx->files[d->file_idx].rel_path;
    if (!txt) return;

    /* 1. Scan any explicit wound3Pos<X> tokens for invalid suffix outside A..T */
    const char *p = txt;
    while ((p = strstr(p, "wound3Pos")) != NULL) {
        char suffix = p[9];
        if (isalpha((unsigned char)suffix)) {
            char up = (char)toupper((unsigned char)suffix);
            if (up < 'A' || up > 'T' || isalnum((unsigned char)p[10])) {
                char bad_tok[32] = {0};
                size_t k = 0;
                while (k < sizeof(bad_tok) - 1 && (isalnum((unsigned char)p[k]) || p[k] == '_')) {
                    bad_tok[k] = p[k];
                    k++;
                }
                char msg[256];
                snprintf(msg, sizeof(msg),
                         "Invalid wound renderParm '%s': DOOM 2016 supports exactly 20 sphere parms wound3PosA..wound3PosT (16 general A..H/K..R + 4 special I,J,S,T).",
                         bad_tok);
                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_WOUND_PARM_INVALID", rel, 1, msg);
            }
        }
        p += 9;
    }

    /* 2. Check clippingSpheres / goreGraph sphere count <= 16 general / <= 20 total and positive radius */
    if (_stricmp(d->type, "gorewounds") == 0 || _stricmp(d->type, "goreGraph") == 0) {
        const sh_dt *tree = d->compiled_tree ? d->compiled_tree : d->tree;
        if (tree) {
            sh_dt_node *edit = sh_dt_child(sh_dt_root((sh_dt *)tree), "edit");
            sh_dt_node *cs = edit ? sh_dt_child(edit, "clippingSpheres") : NULL;
            if (cs) {
                int sphere_items = 0;
                for (int i = 0; i < cs->nkids; i++) {
                    sh_dt_node *it = cs->kids[i];
                    if (it->key && _strnicmp(it->key, "item[", 5) == 0) {
                        sphere_items++;
                        sh_dt_node *rad = sh_dt_child(it, "radius");
                        if (!rad) rad = sh_dt_child(it, "sphereRadius");
                        if (rad && rad->val) {
                            float r = strtof(rad->val, NULL);
                            if (r <= 0.0f) {
                                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_WOUND_INVALID_SPHERE_RADIUS", rel, 1,
                                            "gorewounds clippingSpheres entry has non-positive radius (<= 0).");
                            }
                        }
                    }
                }
                if (sphere_items > 16) {
                    char msg[256];
                    snprintf(msg, sizeof(msg),
                             "gorewounds defines %d clippingSpheres, exceeding idGoreComponent's 16-slot general pool (wound3PosA..H, K..R).",
                             sphere_items);
                    df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_WOUND_SPHERE_CAP_EXCEEDED", rel, 1, msg);
                }
            }
            sh_dt_node *wounds_list = edit ? sh_dt_child(edit, "wounds") : NULL;
            if (wounds_list) {
                int count = 0;
                for (int i = 0; i < wounds_list->nkids; i++) {
                    if (wounds_list->kids[i]->key && _strnicmp(wounds_list->kids[i]->key, "item[", 5) == 0) count++;
                }
                if (count > 20) {
                    /* Only flag if > 20 concurrent sphere-bearing wounds without replacement */
                    int active_spheres = 0;
                    for (int i = 0; i < wounds_list->nkids; i++) {
                        sh_dt_node *it = wounds_list->kids[i];
                        if (!it->val || !it->val_n) continue;
                        char wref[256];
                        strip_quotes(it->val, it->val_n, wref, sizeof(wref));
                        int widx = df_audit_find_decl(ctx, "gorewounds", wref);
                        if (widx >= 0) {
                            const sh_dt *wt = ctx->decls[widx].compiled_tree ? ctx->decls[widx].compiled_tree : ctx->decls[widx].tree;
                            sh_dt_node *we = wt ? sh_dt_child(sh_dt_root((sh_dt *)wt), "edit") : NULL;
                            sh_dt_node *wcs = we ? sh_dt_child(we, "clippingSpheres") : NULL;
                            if (wcs) {
                                for (int k = 0; k < wcs->nkids; k++) {
                                    if (wcs->kids[k]->key && _strnicmp(wcs->kids[k]->key, "item[", 5) == 0) active_spheres++;
                                }
                            }
                        }
                    }
                    if (active_spheres > 20) {
                        char msg[256];
                        snprintf(msg, sizeof(msg),
                                 "goreGraph references %d total wound clipping spheres across wounds, exceeding the 20-parm hardware wound3PosA..T ceiling.",
                                 active_spheres);
                        df_diag_add(ctx->diags, 2, DF_SEV_WARNING, "L2_WOUND_TOTAL_SPHERES_HIGH", rel, 1, msg);
                    }
                }
            }
        }
    }
}

static int push_decl(df_audit_ctx_t *ctx, const char *dtype, const char *dname, int file_idx)
{
    if (ctx->decl_count == ctx->decl_cap) {
        size_t next = ctx->decl_cap ? ctx->decl_cap * 2 : 64;
        df_audit_decl_t *arr = (df_audit_decl_t *)realloc(ctx->decls, next * sizeof(*arr));
        if (!arr) return -1;
        ctx->decls = arr;
        ctx->decl_cap = next;
    }
    int idx = (int)ctx->decl_count++;
    df_audit_decl_t *d = &ctx->decls[idx];
    memset(d, 0, sizeof(*d));
    d->type = df_audit_strdup(dtype);
    d->name = df_audit_strdup(dname);
    d->file_idx = file_idx;
    return idx;
}

void df_audit_run_layer2(df_audit_ctx_t *ctx)
{
    /* 1. Index & parse every .decl file in the mod */
    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rel = ctx->files[i].rel_path;
        if (!df_audit_ends_with_ci(rel, ".decl")) continue;

        char dtype[64], dname[512];
        if (!classify_decl_path(ctx, (int)i, rel, dtype, sizeof(dtype), dname, sizeof(dname))) continue;

        int didx = push_decl(ctx, dtype, dname, (int)i);
        if (didx < 0) continue;
        df_audit_decl_t *d = &ctx->decls[didx];

        size_t len = 0;
        const char *txt = (const char *)df_audit_read_file(ctx, i, &len);
        if (!txt) {
            df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_DECL_UNREADABLE", rel, 0,
                        "Could not read .decl file.");
            continue;
        }

        /* Run SDK / look compiler on material, fx, env, gorewounds */
        if (_stricmp(dtype, "material") == 0 ||
            _stricmp(dtype, "fx") == 0 ||
            _stricmp(dtype, "env") == 0 ||
            _stricmp(dtype, "gorewounds") == 0) {
            char sdk_req[600];
            char low_type[64];
            strncpy_s(low_type, sizeof(low_type), dtype, _TRUNCATE);
            df_audit_strtolower(low_type);
            snprintf(sdk_req, sizeof(sdk_req), "generated/decls/%s/%s.decl", low_type, dname);

            char *out_txt = NULL;
            size_t out_len = 0;
            char why[512] = {0};
            char *notes = NULL;
            char *needs = NULL;
            int rc = sh_sdk_build_compile(sdk_req, txt, len, &out_txt, &out_len, why, sizeof(why), &notes, &needs, 0);
            if (rc == SH_LOOK_SAME && _stricmp(dtype, "material") == 0) {
                rc = sh_look_compile_notes(rel, txt, len, &out_txt, &out_len, why, sizeof(why), &notes);
            }
            free(notes);
            free(needs);
            if (rc == SH_LOOK_MISTAKE) {
                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_SDK_DECL_COMPILE_ERROR", rel, 1,
                            why[0] ? why : "Graphics SDK decl failed to compile.");
                free(out_txt);
            } else if (rc == SH_LOOK_CHANGED && out_txt) {
                d->is_sdk_source = 1;
                d->compiled_text = out_txt;
                d->compiled_len = out_len;
                char ccause[SH_DT_CAUSE_CAP] = {0};
                d->compiled_tree = sh_dt_parse(out_txt, out_len, ccause, sizeof(ccause));
            } else {
                free(out_txt);
            }
        }

        if (is_custom_lexer_decl_type(dtype)) {
            int err_line = 1;
            if (!check_brace_balance(txt, len, &err_line)) {
                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_DECL_PARSE_ERROR", rel, err_line,
                            "Unbalanced braces or unclosed string literal in declaration.");
            } else if (_stricmp(dtype, "md6Def") == 0 || len > 65536) {
                /* Extract init { inherit "..." } directly without building a 100k-node decl_tree on 16k-line md6Defs */
                const char *ip = strstr(txt, "inherit");
                if (ip && (size_t)(ip - txt) < 512) {
                    const char *q1 = strchr(ip + 7, '"');
                    const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                    if (q1 && q2 && (size_t)(q2 - (q1 + 1)) < 380) {
                        char inh[384] = {0};
                        memcpy(inh, q1 + 1, (size_t)(q2 - (q1 + 1)));
                        df_audit_strtolower(inh);
                        d->inherit = df_audit_strdup(inh);
                    }
                }
            } else {
                char cause[SH_DT_CAUSE_CAP] = {0};
                d->tree = sh_dt_parse(txt, len, cause, sizeof(cause));
            }
        } else {
            char cause[SH_DT_CAUSE_CAP] = {0};
            d->tree = sh_dt_parse(txt, len, cause, sizeof(cause));
            if (!d->tree) {
                int err_line = 1;
                if (_strnicmp(cause, "line ", 5) == 0) err_line = atoi(cause + 5);
                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_DECL_PARSE_ERROR", rel,
                            err_line > 0 ? err_line : 1,
                            cause[0] ? cause : "Declaration grammar parse error.");
            }
        }

        if (d->tree) {
            char inh[384];
            extract_top_inherit(d->tree, inh, sizeof(inh));
            if (inh[0]) d->inherit = df_audit_strdup(inh);
            check_list_num_rec(ctx, rel, sh_dt_root(d->tree));
        } else if (d->compiled_tree) {
            char inh[384];
            extract_top_inherit(d->compiled_tree, inh, sizeof(inh));
            if (inh[0]) d->inherit = df_audit_strdup(inh);
            check_list_num_rec(ctx, rel, sh_dt_root(d->compiled_tree));
        }
    }

    /* Build O(1) decl name hash index before cross-decl queries */
    df_audit_rebuild_decl_index(ctx);

    /* 2. Collect dynamic color2 drivers across all FX decls, parmBlocks, and Lua scripts */
    collect_dynamic_color2_drivers(ctx);

    /* 3. Per-decl semantic checks: inherit closure, basicemissive zero_color2, idDeclAF, 20-sphere wounds, aiMovementGraph */
    for (size_t i = 0; i < ctx->decl_count; i++) {
        const df_audit_decl_t *d = &ctx->decls[i];
        const char *rel = ctx->files[d->file_idx].rel_path;

        /* Inherit parent closure & cycle detection */
        if (d->inherit && d->inherit[0]) {
            if (_stricmp(d->inherit, d->name) == 0) {
                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_INHERIT_CYCLE", rel, 1,
                            "Declaration inherits from itself.");
            } else {
                /* Walk local inherit chain up to 32 hops to detect cycles */
                int cur = df_audit_find_decl(ctx, d->type, d->inherit);
                int hops = 0;
                while (cur >= 0 && hops < 32) {
                    if (cur == (int)i) {
                        df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_INHERIT_CYCLE", rel, 1,
                                    "Cyclic inherit chain detected across mod declarations.");
                        break;
                    }
                    const char *next_inh = ctx->decls[cur].inherit;
                    if (!next_inh || !next_inh[0]) break;
                    cur = df_audit_find_decl(ctx, d->type, next_inh);
                    hops++;
                }

                if (!df_audit_decl_exists_anywhere(ctx, d->type, d->inherit)) {
                    char msg[512];
                    snprintf(msg, sizeof(msg),
                             "%s '%s' inherits from missing parent '%s'.",
                             d->type, d->name, d->inherit);
                    df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_MISSING_INHERIT_PARENT", rel, 1, msg);
                }
            }
        }

        if (_stricmp(d->type, "material") == 0) {
            check_material_semantics(ctx, d);
        } else if (_stricmp(d->type, "articulatedFigure") == 0) {
            check_articulated_figure(ctx, d);
        } else if (_stricmp(d->type, "aiMovementGraph") == 0) {
            size_t len = 0;
            const char *txt = (const char *)df_audit_read_file(ctx, (size_t)d->file_idx, &len);
            if (txt && !strstr(txt, "subGraph")) {
                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_AIMOVEMENTGRAPH_EMPTY", rel, 1,
                            "aiMovementGraph has zero subGraph blocks (crashes reading subGraph[0] on spawn).");
            }
        }

        if (_stricmp(d->type, "gorewounds") == 0 ||
            _stricmp(d->type, "goreGraph") == 0 ||
            _stricmp(d->type, "goreBehavior") == 0 ||
            _stricmp(d->type, "material") == 0) {
            check_wound_semantics(ctx, d);
        }
    }

    /* 4. Player HUD Theme Gating Rule (Layer 2):
     *    Custom 2D player-HUD primitive painting and stock widget suppression are forbidden on
     *    Default HUD; mods must either register a theme gated by a Player HUD logic node
     *    (hud.register_theme / ui.player_hud()) or drive DOOM 2016 native widgets via
     *    hud.publish_weapon / hud.publish_demon / hud.publish_equipment.
     */
    {
        int has_player_hud_catalog = 0;
        for (size_t i = 0; i < ctx->file_count; i++) {
            const char *rel = ctx->files[i].rel_path;
            if (df_audit_starts_with_ci(rel, "player/huds/") && df_audit_ends_with_ci(rel, ".decl")) {
                has_player_hud_catalog = 1;
                break;
            }
            if (_stricmp(rel, "mod.json") == 0) {
                size_t mlen = 0;
                const char *mtxt = (const char *)df_audit_read_file(ctx, i, &mlen);
                if (mtxt && strstr(mtxt, "\"player_huds\"") != NULL) {
                    has_player_hud_catalog = 1;
                    break;
                }
            }
        }

        for (size_t i = 0; i < ctx->file_count; i++) {
            const char *rel = ctx->files[i].rel_path;
            if (!df_audit_ends_with_ci(rel, ".lua")) continue;
            size_t len = 0;
            const char *raw = (const char *)df_audit_read_file(ctx, i, &len);
            if (!raw || len == 0) continue;

            /* Strip Lua comments and string literals while preserving newlines and identifier boundaries */
            char *clean = (char *)malloc(len + 1);
            if (!clean) continue;
            size_t p = 0;
            while (p < len) {
                if (p + 1 < len && raw[p] == '-' && raw[p + 1] == '-') {
                    if (p + 3 < len && raw[p + 2] == '[' && raw[p + 3] == '[') {
                        clean[p++] = ' '; clean[p++] = ' '; clean[p++] = ' '; clean[p++] = ' ';
                        while (p < len && !(p + 1 < len && raw[p] == ']' && raw[p + 1] == ']')) {
                            clean[p] = (raw[p] == '\n') ? '\n' : ' ';
                            p++;
                        }
                        if (p + 1 < len) { clean[p++] = ' '; clean[p++] = ' '; }
                    } else {
                        while (p < len && raw[p] != '\n') clean[p++] = ' ';
                    }
                    continue;
                }
                if (raw[p] == '"' || raw[p] == '\'') {
                    char q = raw[p];
                    clean[p++] = q;
                    while (p < len && raw[p] != q) {
                        if (raw[p] == '\\' && p + 1 < len) {
                            clean[p] = (raw[p] == '\n') ? '\n' : ' ';
                            p++;
                        }
                        clean[p] = (raw[p] == '\n') ? '\n' : ' ';
                        p++;
                    }
                    if (p < len) clean[p++] = q;
                    continue;
                }
                clean[p] = raw[p];
                p++;
            }
            clean[len] = '\0';

            /* 4a. Nonexistent legacy HUD calls */
            const char *bad_api = strstr(clean, "hud.set_widget");
            if (!bad_api) bad_api = strstr(clean, "hud.box");
            if (bad_api) {
                int ln = 1;
                for (const char *c = clean; c < bad_api; c++) if (*c == '\n') ln++;
                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_HUD_NONEXISTENT_API", rel, ln,
                            "Lua script calls nonexistent HUD primitive (hud.set_widget / hud.box); use hud.register_theme or hud.publish_*.");
            }

            /* 4b. Detect 2D player-HUD primitive draws or stock widget suppression */
            static const char *const k_paint_tokens[] = {
                "hud.rect", "hud.quad", "hud.bar", "hud.text", "hud.image", "hud.image_rot",
                "hud.line", "hud.outline", "hud.circle", "hud.arc", "hud.panel",
                "hud.reticle", "hud.crosshair", "hud.player_hud", "hud.weapon_hud",
                "hud.suppress", "ui.hide_widget", "ui.set_stock_mask"
            };
            const char *first_paint = NULL;
            for (size_t k = 0; k < sizeof(k_paint_tokens) / sizeof(k_paint_tokens[0]); k++) {
                const char *hit = strstr(clean, k_paint_tokens[k]);
                while (hit) {
                    size_t tlen = strlen(k_paint_tokens[k]);
                    char prev = (hit > clean) ? hit[-1] : ' ';
                    char next = hit[tlen];
                    if (!(isalnum((unsigned char)prev) || prev == '_') &&
                        !(isalnum((unsigned char)next) || next == '_')) {
                        if (!first_paint || hit < first_paint) first_paint = hit;
                        break;
                    }
                    hit = strstr(hit + tlen, k_paint_tokens[k]);
                }
            }

            int has_hud_paint_hook = (strstr(clean, "on.hud_paint") != NULL);
            if (!first_paint && has_hud_paint_hook && strstr(clean, "world_to_screen") == NULL) {
                static const char *const k_surf_methods[] = {
                    ".rect(", ".quad(", ".bar(", ".text(", ".image(", ".image_rot(",
                    ".line(", ".outline(", ".circle(", ".arc(",
                    ":rect(", ":quad(", ":bar(", ":text(", ":image(", ":image_rot(",
                    ":line(", ":outline(", ":circle(", ":arc("
                };
                for (size_t k = 0; k < sizeof(k_surf_methods) / sizeof(k_surf_methods[0]); k++) {
                    const char *hit = strstr(clean, k_surf_methods[k]);
                    if (hit && (!first_paint || hit < first_paint)) first_paint = hit;
                }
            }

            int has_reg_theme = (strstr(clean, "register_theme") != NULL);
            int has_player_hud_gate = has_reg_theme ||
                                      (strstr(clean, "ui.player_hud") != NULL) ||
                                      (strstr(clean, "ui.active_player_hud") != NULL) ||
                                      (strstr(clean, "player_hud_changed") != NULL) ||
                                      df_audit_starts_with_ci(rel, "scripts/crosshairs/") ||
                                      (strstr(raw, "owns(\"player_huds/") != NULL) ||
                                      (strstr(raw, "owns('player_huds/") != NULL) ||
                                      (strstr(raw, "owns(\"crosshairs/") != NULL) ||
                                      (strstr(raw, "owns('crosshairs/") != NULL);
            int is_cursor_terminal = (strstr(clean, "ui.set_cursor") != NULL) &&
                                     (strstr(clean, "hud_paint") != NULL);
            int paints_in_tick_only = (first_paint != NULL) &&
                                      (strstr(clean, "on.tick") != NULL) &&
                                      (strstr(clean, "hud_paint") == NULL) &&
                                      !has_reg_theme;

            if (first_paint && (paints_in_tick_only || (!has_player_hud_gate && !is_cursor_terminal))) {
                int ln = 1;
                for (const char *c = clean; c < first_paint; c++) if (*c == '\n') ln++;
                df_diag_add(ctx->diags, 2, DF_SEV_ERROR, "L2_HUD_PAINT_UNGATED", rel, ln,
                            "Script paints 2D player-HUD primitives or suppresses stock widgets outside a Player HUD-gated theme.");
            }

            if (has_reg_theme && !has_player_hud_catalog) {
                df_diag_add(ctx->diags, 2, DF_SEV_WARNING, "L2_HUD_THEME_MISSING_DECL", rel, 1,
                            "Script registers a HUD theme via hud.register_theme, but the mod defines no player/huds/*.decl for a Player HUD node.");
            }

            free(clean);
        }
    }
}
