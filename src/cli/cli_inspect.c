/* cli_inspect.c -- Structured JSON and human table inspector for Doomforge mod
 * directories, .studio/ sidecar state, DOOM 2016 binary magic headers, .decl/.lua
 * text assets, and stock archive resources via df_core_stock_read.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ctype.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cli_internal.h"

static uint16_t rd_u16be(const unsigned char *b)
{
    return (uint16_t)(((uint16_t)b[0] << 8) | (uint16_t)b[1]);
}

static uint16_t rd_u16le(const unsigned char *b)
{
    return (uint16_t)((uint16_t)b[0] | ((uint16_t)b[1] << 8));
}

static uint32_t rd_u32be(const unsigned char *b)
{
    return ((uint32_t)b[0] << 24) | ((uint32_t)b[1] << 16) |
           ((uint32_t)b[2] << 8)  | (uint32_t)b[3];
}

static uint32_t rd_u32le(const unsigned char *b)
{
    return (uint32_t)b[0] | ((uint32_t)b[1] << 8) |
           ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
}

static float rd_f32be(const unsigned char *b)
{
    uint32_t u = rd_u32be(b);
    float f = 0.0f;
    memcpy(&f, &u, sizeof(float));
    return f;
}

static int has_ext_icase(const char *path, const char *ext)
{
    size_t pn, en;
    if (!path || !ext) return 0;
    pn = strlen(path);
    en = strlen(ext);
    return pn >= en && _stricmp(path + pn - en, ext) == 0;
}

static const char *bimage_fmt_name(unsigned fmt)
{
    switch (fmt) {
    case 3:  return "RGBA8";
    case 5:  return "ALPHA8";
    case 6:  return "L8A8";
    case 10: return "BC1";
    case 11: return "BC3";
    case 19: return "ALPHA8_DYN";
    case 20: return "RGBA16F";
    case 22: return "BC6H_UF16";
    case 23: return "BC7";
    case 24: return "BC4";
    case 25: return "BC5";
    default: return "UNKNOWN";
    }
}

/* ---------------- Directory walk for mod inspection ---------------- */

typedef struct inv_item_s {
    char *rel_path;
    uint64_t bytes;
    const char *kind;
} inv_item_t;

typedef struct inv_list_s {
    inv_item_t *items;
    size_t count;
    size_t cap;
    uint64_t total_bytes;
} inv_list_t;

static const char *classify_rel_path(const char *rel)
{
    if (has_ext_icase(rel, ".decl")) return "decl";
    if (has_ext_icase(rel, ".lua")) return "lua";
    if (has_ext_icase(rel, ".bimage")) return "bimage";
    if (has_ext_icase(rel, ".bmodel")) return "bmodel";
    if (has_ext_icase(rel, ".bmd6model")) return "bmd6model";
    if (has_ext_icase(rel, ".bmd6skl")) return "bmd6skl";
    if (has_ext_icase(rel, ".bmd6anim")) return "bmd6anim";
    if (has_ext_icase(rel, ".dmodel")) return "dmodel";
    if (has_ext_icase(rel, ".pmodel")) return "pmodel";
    if (has_ext_icase(rel, ".bcm")) return "bcm";
    if (strstr(rel, ".baas_") != NULL) return "aas2";
    if (has_ext_icase(rel, ".sbsp")) return "sbsp";
    if (has_ext_icase(rel, ".ambientsh")) return "ambientsh";
    if (has_ext_icase(rel, ".mega2")) return "mega2";
    if (has_ext_icase(rel, ".bnk")) return "bnk";
    if (has_ext_icase(rel, ".wem")) return "wem";
    if (has_ext_icase(rel, ".wav")) return "wav";
    if (has_ext_icase(rel, ".bswf")) return "bswf";
    if (has_ext_icase(rel, ".json")) return "json";
    return "file";
}

static void inv_add(inv_list_t *list, const char *rel, uint64_t sz)
{
    char *copy;
    if (list->count == list->cap) {
        size_t nc = list->cap ? list->cap * 2 : 32;
        inv_item_t *grown = (inv_item_t *)realloc(list->items, nc * sizeof(inv_item_t));
        if (!grown) return;
        list->items = grown;
        list->cap = nc;
    }
    copy = df_cli_strdup(rel);
    if (!copy) return;
    df_cli_normalize_slashes(copy, '/');
    list->items[list->count].rel_path = copy;
    list->items[list->count].bytes = sz;
    list->items[list->count].kind = classify_rel_path(copy);
    list->count++;
    list->total_bytes += sz;
}

static int inv_cmp(const void *a, const void *b)
{
    const inv_item_t *ia = (const inv_item_t *)a;
    const inv_item_t *ib = (const inv_item_t *)b;
    return strcmp(ia->rel_path, ib->rel_path);
}

static void walk_mod_inventory(const char *root_dir, const char *rel_prefix, int skip_dots, inv_list_t *out)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    snprintf(pattern, sizeof(pattern), "%s\\*", root_dir);
    h = FindFirstFileA(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        char child_full[1200];
        char child_rel[1024];
        if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
        if (skip_dots && fd.cFileName[0] == '.') continue;
        snprintf(child_full, sizeof(child_full), "%s\\%s", root_dir, fd.cFileName);
        if (rel_prefix && rel_prefix[0]) {
            snprintf(child_rel, sizeof(child_rel), "%s/%s", rel_prefix, fd.cFileName);
        } else {
            snprintf(child_rel, sizeof(child_rel), "%s", fd.cFileName);
        }
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            walk_mod_inventory(child_full, child_rel, 0, out);
        } else {
            uint64_t sz = ((uint64_t)fd.nFileSizeHigh << 32) | (uint64_t)fd.nFileSizeLow;
            inv_add(out, child_rel, sz);
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static size_t count_files_in_dir(const char *dir_path)
{
    inv_list_t tmp;
    size_t n, i;
    if (!df_cli_dir_exists(dir_path)) return 0;
    memset(&tmp, 0, sizeof(tmp));
    walk_mod_inventory(dir_path, "", 0, &tmp);
    n = tmp.count;
    for (i = 0; i < tmp.count; i++) free(tmp.items[i].rel_path);
    free(tmp.items);
    return n;
}

static int inspect_mod_directory(df_core_ctx_t *core_opt, const char *mod_dir, int json_out, df_jbuf_t *out_json)
{
    char mod_json_path[1200];
    char studio_dir[1200];
    char proj_json_path[1200];
    char cook_state_path[1200];
    char undo_path[1200];
    char sources_dir[1200];
    char recipes_dir[1200];
    int has_mod_json = 0;
    int has_studio = 0;
    int has_proj_json = 0;
    int has_cook_state = 0;
    int has_undo = 0;
    size_t source_count = 0;
    size_t recipe_count = 0;
    char mod_name[256] = "";
    char mod_author[256] = "";
    char mod_version[64] = "";
    char mod_salt[64] = "";
    char proj_template[64] = "";
    int mod_format = 0;
    inv_list_t inv;
    size_t i;

    df_cli_join_path(mod_json_path, sizeof(mod_json_path), mod_dir, "mod.json");
    df_cli_join_path(studio_dir, sizeof(studio_dir), mod_dir, DF_STUDIO_DIR);
    df_cli_join_path(proj_json_path, sizeof(proj_json_path), mod_dir, ".studio\\project.json");
    df_cli_join_path(cook_state_path, sizeof(cook_state_path), mod_dir, DF_STUDIO_COOK_STATE);
    df_cli_join_path(undo_path, sizeof(undo_path), mod_dir, DF_STUDIO_UNDO_FILE);
    df_cli_join_path(sources_dir, sizeof(sources_dir), mod_dir, DF_STUDIO_SOURCES);
    df_cli_join_path(recipes_dir, sizeof(recipes_dir), mod_dir, DF_STUDIO_RECIPES);

    has_mod_json = df_cli_file_exists(mod_json_path);
    has_studio = df_cli_dir_exists(studio_dir);
    has_proj_json = df_cli_file_exists(proj_json_path);
    has_cook_state = df_cli_file_exists(cook_state_path);
    has_undo = df_cli_file_exists(undo_path);
    source_count = count_files_in_dir(sources_dir);
    recipe_count = count_files_in_dir(recipes_dir);

    if (has_mod_json) {
        unsigned char *bytes = NULL;
        size_t len = 0;
        if (df_cli_read_file(mod_json_path, &bytes, &len)) {
            df_jval_t *doc = df_json_parse((const char *)bytes, len, NULL, 0);
            if (doc && doc->type == DF_JSON_OBJECT) {
                const df_jval_t *sp;
                snprintf(mod_name, sizeof(mod_name), "%s", df_json_str(doc, "name", ""));
                snprintf(mod_author, sizeof(mod_author), "%s", df_json_str(doc, "author", ""));
                snprintf(mod_version, sizeof(mod_version), "%s", df_json_str(doc, "version", ""));
                sp = df_json_get(doc, "snapmap-plus");
                if (sp && sp->type == DF_JSON_OBJECT) {
                    snprintf(mod_salt, sizeof(mod_salt), "%s", df_json_str(sp, "salt", ""));
                    mod_format = (int)df_json_i64(sp, "format", 0);
                }
            }
            df_json_free(doc);
            free(bytes);
        }
    }

    if (has_proj_json) {
        unsigned char *bytes = NULL;
        size_t len = 0;
        if (df_cli_read_file(proj_json_path, &bytes, &len)) {
            df_jval_t *doc = df_json_parse((const char *)bytes, len, NULL, 0);
            if (doc && doc->type == DF_JSON_OBJECT) {
                snprintf(proj_template, sizeof(proj_template), "%s", df_json_str(doc, "template", ""));
            }
            df_json_free(doc);
            free(bytes);
        }
    }

    memset(&inv, 0, sizeof(inv));
    walk_mod_inventory(mod_dir, "", 1, &inv);
    if (inv.count > 1) {
        qsort(inv.items, inv.count, sizeof(inv_item_t), inv_cmp);
    }

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":true,\"command\":\"inspect\",\"kind\":\"mod_directory\",\"target\":");
        df_jbuf_str(out_json, mod_dir);
        df_jbuf_raw(out_json, ",\"has_mod_json\":");
        df_jbuf_bool(out_json, has_mod_json);
        df_jbuf_raw(out_json, ",\"mod\":{\"id\":");
        df_jbuf_str(out_json, mod_salt);
        df_jbuf_raw(out_json, ",\"name\":");
        df_jbuf_str(out_json, mod_name);
        df_jbuf_raw(out_json, ",\"author\":");
        df_jbuf_str(out_json, mod_author);
        df_jbuf_raw(out_json, ",\"version\":");
        df_jbuf_str(out_json, mod_version);
        df_jbuf_printf(out_json, ",\"format\":%d}", mod_format);
        df_jbuf_raw(out_json, ",\"studio\":{\"present\":");
        df_jbuf_bool(out_json, has_studio);
        df_jbuf_raw(out_json, ",\"project_json\":");
        df_jbuf_bool(out_json, has_proj_json);
        df_jbuf_raw(out_json, ",\"template\":");
        df_jbuf_str(out_json, proj_template);
        df_jbuf_raw(out_json, ",\"cook_state\":");
        df_jbuf_bool(out_json, has_cook_state);
        df_jbuf_raw(out_json, ",\"undo_journal\":");
        df_jbuf_bool(out_json, has_undo);
        df_jbuf_printf(out_json, ",\"source_count\":%zu,\"recipe_count\":%zu}", source_count, recipe_count);
        df_jbuf_printf(out_json, ",\"file_count\":%zu,\"total_bytes\":%llu,\"files\":[",
                       inv.count, (unsigned long long)inv.total_bytes);
        for (i = 0; i < inv.count; i++) {
            if (i > 0) df_jbuf_raw(out_json, ",");
            df_jbuf_raw(out_json, "{\"path\":");
            df_jbuf_str(out_json, inv.items[i].rel_path);
            df_jbuf_printf(out_json, ",\"bytes\":%llu,\"kind\":", (unsigned long long)inv.items[i].bytes);
            df_jbuf_str(out_json, inv.items[i].kind);
            df_jbuf_raw(out_json, "}");
        }
        df_jbuf_raw(out_json, "]");
        if (has_mod_json) {
            df_diag_list_t udiags;
            char *uc_json;
            df_diag_list_init(&udiags);
            uc_json = df_core_inspect_unit_assets_json(core_opt, mod_dir, 0, &udiags);
            df_diag_list_free(&udiags);
            if (uc_json && uc_json[0]) {
                df_jbuf_raw(out_json, ",\"unit_assets\":");
                df_jbuf_raw(out_json, uc_json);
            }
            free(uc_json);
        }
        df_jbuf_raw(out_json, ",\"errors\":0,\"warnings\":0,\"diagnostics\":[]}");
    }

    if (!json_out && !out_json) {
        printf("Mod Directory: %s\n", mod_dir);
        printf("  mod.json   : %s (id=%s, name=\"%s\", author=\"%s\")\n",
               has_mod_json ? "present" : "missing",
               mod_salt[0] ? mod_salt : "none",
               mod_name, mod_author);
        printf("  .studio/   : %s (template=%s, sources=%zu, recipes=%zu, cook-state=%s, undo=%s)\n",
               has_studio ? "present" : "absent",
               proj_template[0] ? proj_template : "none",
               source_count, recipe_count,
               has_cook_state ? "yes" : "no",
               has_undo ? "yes" : "no");
        printf("  Inventory  : %zu file(s), %llu byte(s)\n",
               inv.count, (unsigned long long)inv.total_bytes);
        for (i = 0; i < inv.count; i++) {
            printf("    %-12s %10llu B  %s\n",
                   inv.items[i].kind,
                   (unsigned long long)inv.items[i].bytes,
                   inv.items[i].rel_path);
        }
    }

    for (i = 0; i < inv.count; i++) free(inv.items[i].rel_path);
    free(inv.items);
    return 1;
}

/* ---------------- Binary & Text Asset Buffer Inspector ---------------- */

static int is_mostly_text(const unsigned char *buf, size_t len)
{
    size_t i;
    size_t check = len < 512 ? len : 512;
    for (i = 0; i < check; i++) {
        unsigned char c = buf[i];
        if (c == 0) return 0;
        if (c < 0x09 || (c > 0x0D && c < 0x20)) return 0;
    }
    return 1;
}

static void inspect_decl_text(const char *text, size_t len, df_jbuf_t *jb,
                              char *out_sdk_type, size_t sdk_cap,
                              int *out_lines, int *out_balanced)
{
    size_t i = 0;
    int lines = 1;
    int depth = 0;
    int balanced = 1;
    size_t key_count = 0;

    if (out_sdk_type && sdk_cap > 0) out_sdk_type[0] = '\0';
    if (jb) df_jbuf_raw(jb, ",\"top_keys\":[");

    while (i < len) {
        char c = text[i];
        if (c == '\n') { lines++; i++; continue; }
        if (isspace((unsigned char)c)) { i++; continue; }
        if (c == '/' && i + 1 < len && text[i + 1] == '/') {
            while (i < len && text[i] != '\n') i++;
            continue;
        }
        if (c == '/' && i + 1 < len && text[i + 1] == '*') {
            i += 2;
            while (i + 1 < len && !(text[i] == '*' && text[i + 1] == '/')) {
                if (text[i] == '\n') lines++;
                i++;
            }
            if (i + 1 < len) i += 2;
            continue;
        }
        if (c == '"') {
            i++;
            while (i < len && text[i] != '"') {
                if (text[i] == '\\' && i + 1 < len) i++;
                if (text[i] == '\n') lines++;
                i++;
            }
            if (i < len) i++;
            continue;
        }
        if (c == '{') { depth++; i++; continue; }
        if (c == '}') {
            depth--;
            if (depth < 0) balanced = 0;
            i++;
            continue;
        }
        if (isalpha((unsigned char)c) || c == '_') {
            size_t start = i;
            while (i < len && (isalnum((unsigned char)text[i]) || text[i] == '_' || text[i] == '.')) i++;
            if (depth == 1) {
                size_t klen = i - start;
                if (klen == 4 && strncmp(text + start, "type", 4) == 0) {
                    size_t j = i;
                    while (j < len && (text[j] == ' ' || text[j] == '\t' || text[j] == '=')) j++;
                    if (j < len && (isalpha((unsigned char)text[j]) || text[j] == '"' || text[j] == '_')) {
                        int quoted = (text[j] == '"');
                        size_t vs = quoted ? j + 1 : j;
                        size_t ve = vs;
                        while (ve < len && (quoted ? text[ve] != '"' : (isalnum((unsigned char)text[ve]) || text[ve] == '_'))) ve++;
                        if (out_sdk_type && sdk_cap > 0 && out_sdk_type[0] == '\0') {
                            size_t tn = ve - vs;
                            if (tn >= sdk_cap) tn = sdk_cap - 1;
                            memcpy(out_sdk_type, text + vs, tn);
                            out_sdk_type[tn] = '\0';
                        }
                    }
                }
                if (jb && key_count < 32) {
                    if (key_count > 0) df_jbuf_raw(jb, ",");
                    df_jbuf_str_n(jb, text + start, klen);
                }
                key_count++;
                /* Skip rest of scalar value on the same line unless brace opens */
                while (i < len && text[i] != '\n' && text[i] != ';' && text[i] != '{' && text[i] != '}') {
                    if (text[i] == '"') {
                        i++;
                        while (i < len && text[i] != '"') {
                            if (text[i] == '\\' && i + 1 < len) i++;
                            if (text[i] == '\n') lines++;
                            i++;
                        }
                        if (i < len) i++;
                    } else {
                        i++;
                    }
                }
            }
            continue;
        }
        i++;
    }
    if (depth != 0) balanced = 0;
    if (jb) df_jbuf_raw(jb, "]");
    if (out_lines) *out_lines = lines;
    if (out_balanced) *out_balanced = balanced;
}

static void inspect_buffer_details(const char *display_path, const char *source_kind,
                                   const unsigned char *buf, size_t len,
                                   int json_out, df_jbuf_t *out_json)
{
    const char *format = "binary";
    const char *magic_name = "NONE";
    df_jbuf_t extra;
    char human_summary[512] = "";

    df_jbuf_init(&extra);

    /* 1. BIM (.bimage): retail 42-byte header has 0x074D4942 BE at offset 4, or synthetic "BIM" at 0/4 */
    if ((len >= 8 && (rd_u32be(buf + 4) == 0x074D4942u || memcmp(buf + 4, "BIM", 3) == 0)) ||
        (len >= 4 && memcmp(buf, "BIM", 3) == 0)) {
        uint32_t tex_type = 0, width = 0, height = 0, mips = 0;
        unsigned pfmt = 0;
        int ver = 7;
        format = "bimage";
        magic_name = "BIM";
        if (len >= 42 && (rd_u32be(buf + 4) == 0x074D4942u || memcmp(buf + 4, "BIM", 3) == 0)) {
            ver = (buf[4] == 'B') ? (int)buf[7] : (int)buf[4];
            tex_type = rd_u32be(buf + 8);
            width = rd_u32be(buf + 12);
            height = rd_u32be(buf + 16);
            mips = rd_u32be(buf + 24);
            pfmt = (unsigned)buf[32];
        } else if (len >= 16 && memcmp(buf, "BIM", 3) == 0) {
            ver = (int)buf[3];
            width = rd_u32le(buf + 4);
            height = rd_u32le(buf + 8);
            mips = rd_u32le(buf + 12);
        }
        df_jbuf_printf(&extra, ",\"version\":%d,\"width\":%u,\"height\":%u,\"mip_count\":%u,"
                               "\"texture_type\":\"%s\",\"pixel_format_id\":%u,\"pixel_format\":\"%s\"",
                       ver, width, height, mips,
                       tex_type == 2 ? "cubic" : "2d",
                       pfmt, bimage_fmt_name(pfmt));
        snprintf(human_summary, sizeof(human_summary), "BIM v%d %ux%u (%u mips, %s)",
                 ver, width, height, mips, bimage_fmt_name(pfmt));
    }
    /* 2. BMD6 (.bmd6model): retail "\x2b\x02MM" or "MM\x02\x2b" or "BMD6" */
    else if (len >= 4 && (memcmp(buf, "\x2b\x02MM", 4) == 0 ||
                          memcmp(buf, "MM\x02\x2b", 4) == 0 ||
                          memcmp(buf, "BMD6", 4) == 0)) {
        char skel[256] = "";
        format = "bmd6model";
        magic_name = "BMD6";
        if (len >= 16 && memcmp(buf, "\x2b\x02MM", 4) == 0) {
            uint32_t slen = rd_u32le(buf + 12);
            if (slen > 0 && slen < sizeof(skel) && 16u + slen <= len) {
                memcpy(skel, buf + 16, slen);
                skel[slen] = '\0';
            }
        }
        df_jbuf_raw(&extra, ",\"skeleton\":");
        df_jbuf_str(&extra, skel);
        snprintf(human_summary, sizeof(human_summary), "MD6 skinned mesh (skeleton=%s)",
                 skel[0] ? skel : "header-only");
    }
    /* 3. MD6S (.bmd6skl): retail "\x0e\x02SM" / "MS\x02\x0e" or "MD6S" */
    else if (len >= 4 && (memcmp(buf, "\x0e\x02SM", 4) == 0 ||
                          memcmp(buf, "MS\x02\x0e", 4) == 0 ||
                          memcmp(buf, "MD6S", 4) == 0)) {
        uint16_t nj = 0, nc = 0, crc = 0;
        format = "bmd6skl";
        magic_name = "MD6S";
        if (len >= 20 && (memcmp(buf, "\x0e\x02SM", 4) == 0 || memcmp(buf, "MS\x02\x0e", 4) == 0)) {
            nj = rd_u16be(buf + 14);
            nc = rd_u16be(buf + 16);
            crc = rd_u16be(buf + 18);
        }
        df_jbuf_printf(&extra, ",\"joint_count\":%u,\"user_channel_count\":%u,\"skel_crc\":%u",
                       (unsigned)nj, (unsigned)nc, (unsigned)crc);
        snprintf(human_summary, sizeof(human_summary), "MD6 skeleton (%u joints, crc=0x%04x)",
                 (unsigned)nj, (unsigned)crc);
    }
    /* 4. MD6A (.bmd6anim): retail "\x26\x02AM" / "MA\x02\x26" or "MD6A" */
    else if (len >= 4 && (memcmp(buf, "\x26\x02AM", 4) == 0 ||
                          memcmp(buf, "MA\x02\x26", 4) == 0 ||
                          memcmp(buf, "MD6A", 4) == 0)) {
        char skel[256] = "";
        format = "bmd6anim";
        magic_name = "MD6A";
        if (len >= 16 && memcmp(buf, "\x26\x02AM", 4) == 0) {
            uint32_t slen = rd_u32le(buf + 12);
            if (slen > 0 && slen < sizeof(skel) && 16u + slen <= len) {
                memcpy(skel, buf + 16, slen);
                skel[slen] = '\0';
            }
        }
        df_jbuf_raw(&extra, ",\"skeleton\":");
        df_jbuf_str(&extra, skel);
        snprintf(human_summary, sizeof(human_summary), "MD6 R1 animation clip (skeleton=%s)",
                 skel[0] ? skel : "header-only");
    }
    /* 5. BMODEL (.bmodel): retail "\x1bLMB" or "\x1aLMB" or "BMDL" */
    else if (len >= 4 && (memcmp(buf, "\x1bLMB", 4) == 0 ||
                          memcmp(buf, "\x1aLMB", 4) == 0 ||
                          memcmp(buf, "BMDL", 4) == 0)) {
        uint32_t surf_count = 0;
        char first_mat[256] = "";
        format = "bmodel";
        magic_name = "LMB";
        if (len >= 12 && (buf[1] == 'L' && buf[2] == 'M' && buf[3] == 'B')) {
            surf_count = rd_u32be(buf + 8);
            if (surf_count > 0 && len >= 16) {
                uint32_t mlen = rd_u32le(buf + 12);
                if (mlen > 0 && mlen < sizeof(first_mat) && 16u + mlen <= len) {
                    memcpy(first_mat, buf + 16, mlen);
                    first_mat[mlen] = '\0';
                }
            }
        }
        df_jbuf_printf(&extra, ",\"surface_count\":%u,\"first_material\":", surf_count);
        df_jbuf_str(&extra, first_mat);
        snprintf(human_summary, sizeof(human_summary), "Static BMODEL (%u surfaces)", surf_count);
    }
    /* 6. DMODEL (.dmodel): retail 0x02024D44 */
    else if (len >= 4 && (rd_u32be(buf) == 0x02024D44u || memcmp(buf, "DM\x02\x02", 4) == 0)) {
        format = "dmodel";
        magic_name = "DM";
        snprintf(human_summary, sizeof(human_summary), "Discrete breakable DMODEL");
    }
    /* 7. PMODEL (.pmodel): retail "\x01LMP" */
    else if (len >= 4 && memcmp(buf, "\x01LMP", 4) == 0) {
        uint32_t vcount = len >= 12 ? rd_u32be(buf + 8) : (len >= 8 ? rd_u32be(buf + 4) : 0);
        format = "pmodel";
        magic_name = "LMP";
        df_jbuf_printf(&extra, ",\"vertex_count\":%u,\"quad_count\":%u", vcount, vcount / 4u);
        snprintf(human_summary, sizeof(human_summary), "Static particle PMODEL (%u quads)", vcount / 4u);
    }
    /* 8. BCM8 (.bcm) */
    else if (len >= 4 && memcmp(buf, "BCM8", 4) == 0) {
        int trailer_ok = (len >= 8 && memcmp(buf + len - 4, "BCM8", 4) == 0);
        uint32_t contents = len >= 53 ? rd_u32be(buf + 49) : 0;
        uint32_t nodes = len >= 61 ? rd_u32be(buf + 57) : 0;
        format = "bcm";
        magic_name = "BCM8";
        df_jbuf_printf(&extra, ",\"valid_trailer\":%s,\"contents_mask\":%u,\"node_count\":%u",
                       trailer_ok ? "true" : "false", contents, nodes);
        snprintf(human_summary, sizeof(human_summary), "BCM8 collision (contents=0x%x, nodes=%u, trailer=%s)",
                 contents, nodes, trailer_ok ? "ok" : "missing");
    }
    /* 9. AAS2 (.baas_*): retail "2SAA" or "AAS2" */
    else if (len >= 4 && (memcmp(buf, "2SAA", 4) == 0 || memcmp(buf, "AAS2", 4) == 0)) {
        int ver_maj = len >= 6 ? (int)buf[4] : 3;
        int ver_min = len >= 6 ? (int)buf[5] : 29;
        int mwidth = len >= 254 ? (int)(rd_f32be(buf + 250) * 2.0f + 0.5f) : 0;
        format = "aas2";
        magic_name = "AAS2";
        df_jbuf_printf(&extra, ",\"version\":\"%d.%d\",\"monster_width\":%d", ver_maj, ver_min, mwidth);
        snprintf(human_summary, sizeof(human_summary), "AAS2 v%d.%d navigation (width=%d)",
                 ver_maj, ver_min, mwidth);
    }
    /* 10. SBSP (.sbsp): retail "SND\x0b" or "SBSP" */
    else if (len >= 4 && (memcmp(buf, "SND\x0b", 4) == 0 || memcmp(buf, "SBSP", 4) == 0)) {
        uint32_t planes = len >= 8 ? rd_u32be(buf + 4) : 0;
        int trailer_ok = (len >= 8 && (memcmp(buf + len - 4, "SND\x0b", 4) == 0 ||
                                       memcmp(buf + len - 4, "SBSP", 4) == 0));
        format = "sbsp";
        magic_name = "SBSP";
        df_jbuf_printf(&extra, ",\"version\":11,\"plane_count\":%u,\"valid_trailer\":%s",
                       planes, trailer_ok ? "true" : "false");
        snprintf(human_summary, sizeof(human_summary), "Sound BSP v11 (%u planes)", planes);
    }
    /* 11. MEGA2 (.mega2): retail LE 0xA63FBB21 */
    else if (len >= 8 && rd_u32le(buf) == 0xA63FBB21u) {
        uint32_t ver = rd_u32le(buf + 4);
        uint32_t pages = len >= 0x50 ? rd_u32le(buf + 0x48) : 0;
        uint32_t cells = len >= 0x50 ? rd_u32le(buf + 0x4C) : 0;
        format = "mega2";
        magic_name = "MEGA2";
        df_jbuf_printf(&extra, ",\"version\":%u,\"page_count\":%u,\"cell_count\":%u", ver, pages, cells);
        snprintf(human_summary, sizeof(human_summary), "MEGA2 v%u virtual texture (%u pages)", ver, pages);
    }
    /* 12. AMBIENTSH (.ambientsh): retail BE 0x21155702 */
    else if (len >= 12 && rd_u32be(buf) == 0x21155702u) {
        uint32_t nodes = rd_u32be(buf + 4);
        uint32_t samples = rd_u32be(buf + 8);
        format = "ambientsh";
        magic_name = "AMBIENTSH";
        df_jbuf_printf(&extra, ",\"node_count\":%u,\"sample_count\":%u", nodes, samples);
        snprintf(human_summary, sizeof(human_summary), "AmbientSH light probe tree (%u nodes, %u samples)",
                 nodes, samples);
    }
    /* 13. BKHD (.bnk Wwise soundbank) */
    else if (len >= 8 && memcmp(buf, "BKHD", 4) == 0) {
        uint32_t bkhd_len = rd_u32le(buf + 4);
        uint32_t wwise_ver = len >= 12 ? rd_u32le(buf + 8) : 0;
        uint32_t bank_id = len >= 16 ? rd_u32le(buf + 12) : 0;
        uint32_t hirc_objs = 0;
        size_t pos = 0;
        size_t chunk_idx = 0;
        format = "bnk";
        magic_name = "BKHD";
        df_jbuf_printf(&extra, ",\"wwise_version\":%u,\"bank_id\":%u,\"bkhd_bytes\":%u,\"chunks\":[",
                       wwise_ver, bank_id, bkhd_len);
        while (pos + 8 <= len && chunk_idx < 32) {
            char tag[5];
            uint32_t clen = rd_u32le(buf + pos + 4);
            memcpy(tag, buf + pos, 4);
            tag[4] = '\0';
            if (!isupper((unsigned char)tag[0])) break;
            if (chunk_idx > 0) df_jbuf_raw(&extra, ",");
            df_jbuf_str(&extra, tag);
            if (memcmp(tag, "HIRC", 4) == 0 && pos + 12 <= len) {
                hirc_objs = rd_u32le(buf + pos + 8);
            }
            chunk_idx++;
            if (clen > len - pos - 8) break;
            pos += 8 + (size_t)clen;
        }
        df_jbuf_printf(&extra, "],\"hirc_object_count\":%u", hirc_objs);
        snprintf(human_summary, sizeof(human_summary), "Wwise v%u soundbank (id=0x%08x, hirc=%u)",
                 wwise_ver, bank_id, hirc_objs);
    }
    /* 14. RIFF (.wem / .wav) */
    else if (len >= 12 && memcmp(buf, "RIFF", 4) == 0 && memcmp(buf + 8, "WAVE", 4) == 0) {
        uint16_t codec = 0, channels = 0, bits = 0;
        uint32_t rate = 0, data_bytes = 0;
        size_t pos = 12;
        magic_name = "RIFF";
        while (pos + 8 <= len) {
            uint32_t clen = rd_u32le(buf + pos + 4);
            if (memcmp(buf + pos, "fmt ", 4) == 0 && pos + 24 <= len) {
                codec = rd_u16le(buf + pos + 8);
                channels = rd_u16le(buf + pos + 10);
                rate = rd_u32le(buf + pos + 12);
                bits = rd_u16le(buf + pos + 22);
            } else if (memcmp(buf + pos, "data", 4) == 0) {
                data_bytes = clen;
            }
            if (clen > len - pos - 8) break;
            pos += 8 + (size_t)clen + ((clen & 1u) ? 1u : 0u);
        }
        format = (has_ext_icase(display_path, ".wem") || codec == 0x0002 || codec == 0xFFFF) ? "wem" : "wav";
        df_jbuf_printf(&extra, ",\"codec_tag\":%u,\"channels\":%u,\"sample_rate\":%u,"
                               "\"bits_per_sample\":%u,\"data_bytes\":%u",
                       (unsigned)codec, (unsigned)channels, rate, (unsigned)bits, data_bytes);
        snprintf(human_summary, sizeof(human_summary), "RIFF/%s audio (codec=0x%04x, %u Hz, %u ch, %u B)",
                 format, (unsigned)codec, rate, (unsigned)channels, data_bytes);
    }
    /* 15. BSW (.bswf Scaleform / idSWF v23) */
    else if (len >= 4 && ((memcmp(buf, "BSW", 3) == 0) ||
                          (buf[1] == 'W' && buf[2] == 'S' && buf[3] == 'B'))) {
        int ver = (memcmp(buf, "BSW", 3) == 0) ? (int)buf[3] : (int)buf[0];
        format = "bswf";
        magic_name = "BSW";
        df_jbuf_printf(&extra, ",\"version\":%d", ver);
        snprintf(human_summary, sizeof(human_summary), "idSWF BSW v%d movie", ver);
    }
    /* 16. Text declarations, Lua scripts, and JSON configs */
    else if (has_ext_icase(display_path, ".json") || (len > 0 && is_mostly_text(buf, len) && buf[0] == '{' && strstr((const char *)buf, "\":") != NULL)) {
        char err[128] = "";
        df_jval_t *doc = df_json_parse((const char *)buf, len, err, sizeof(err));
        format = "json";
        magic_name = "TEXT";
        df_jbuf_raw(&extra, ",\"valid_json\":");
        df_jbuf_bool(&extra, doc != NULL);
        if (doc && doc->type == DF_JSON_OBJECT) {
            size_t k;
            df_jbuf_raw(&extra, ",\"keys\":[");
            for (k = 0; k < doc->count; k++) {
                if (k > 0) df_jbuf_raw(&extra, ",");
                df_jbuf_str(&extra, doc->pairs[k].key);
            }
            df_jbuf_raw(&extra, "]");
        }
        df_json_free(doc);
        snprintf(human_summary, sizeof(human_summary), "JSON document (%s)", err[0] ? err : "valid");
    }
    else if (has_ext_icase(display_path, ".lua")) {
        int lines = 1;
        size_t i;
        int has_api = (strstr((const char *)buf, "api = 1") != NULL || strstr((const char *)buf, "api=1") != NULL);
        for (i = 0; i < len; i++) if (buf[i] == '\n') lines++;
        format = "lua";
        magic_name = "TEXT";
        df_jbuf_printf(&extra, ",\"line_count\":%d,\"has_api_1\":%s", lines, has_api ? "true" : "false");
        snprintf(human_summary, sizeof(human_summary), "Lua 5.4 script (%d lines, api=1: %s)",
                 lines, has_api ? "yes" : "no");
    }
    else if (has_ext_icase(display_path, ".decl") || (len > 0 && is_mostly_text(buf, len))) {
        char sdk_type[64] = "";
        int lines = 1;
        int balanced = 1;
        format = has_ext_icase(display_path, ".decl") ? "decl" : "text";
        magic_name = "TEXT";
        inspect_decl_text((const char *)buf, len, &extra, sdk_type, sizeof(sdk_type), &lines, &balanced);
        df_jbuf_printf(&extra, ",\"line_count\":%d,\"brace_balanced\":%s,\"sdk_type\":",
                       lines, balanced ? "true" : "false");
        df_jbuf_str(&extra, sdk_type);
        snprintf(human_summary, sizeof(human_summary), "%s (%d lines, sdk_type=%s, braces=%s)",
                 format, lines, sdk_type[0] ? sdk_type : "raw", balanced ? "balanced" : "unbalanced");
    }
    else {
        snprintf(human_summary, sizeof(human_summary), "Raw binary (%zu bytes)", len);
    }

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":true,\"command\":\"inspect\",\"kind\":\"asset\",\"source\":");
        df_jbuf_str(out_json, source_kind);
        df_jbuf_raw(out_json, ",\"target\":");
        df_jbuf_str(out_json, display_path);
        df_jbuf_printf(out_json, ",\"bytes\":%zu,\"format\":", len);
        df_jbuf_str(out_json, format);
        df_jbuf_raw(out_json, ",\"magic\":");
        df_jbuf_str(out_json, magic_name);
        if (extra.p && extra.len > 0) df_jbuf_raw(out_json, extra.p);
        df_jbuf_raw(out_json, ",\"errors\":0,\"warnings\":0,\"diagnostics\":[]}");
    }

    if (!json_out && !out_json) {
        printf("Asset      : %s (%s)\n", display_path, source_kind);
        printf("  Format   : %s (magic=%s)\n", format, magic_name);
        printf("  Size     : %zu bytes\n", len);
        printf("  Summary  : %s\n", human_summary);
    }

    df_jbuf_free(&extra);
}

int df_cli_do_inspect(df_core_ctx_t *core_opt, const char *doom_root,
                      const char *target_a, const char *target_b_opt,
                      int json_out, df_jbuf_t *out_json)
{
    char resolved[1200];
    unsigned char *bytes = NULL;
    size_t len = 0;
    df_diag_list_t diags;
    df_core_ctx_t local_core;
    df_core_ctx_t *core = core_opt;
    int owns_core = 0;

    df_diag_list_init(&diags);

    if (!target_a || !target_a[0]) {
        df_diag_add(&diags, 0, DF_SEV_ERROR, "DF_INSPECT_MISSING_TARGET", "", 0,
                    "doomforge inspect requires a path or stock resource name.");
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"inspect\"");
            df_jbuf_append_diag_fields(out_json, &diags);
            df_jbuf_raw(out_json, "}");
        }
        df_diag_list_free(&diags);
        return 0;
    }

    if (target_b_opt && target_b_opt[0]) {
        df_cli_join_path(resolved, sizeof(resolved), target_a, target_b_opt);
    } else {
        snprintf(resolved, sizeof(resolved), "%s", target_a);
    }

    if (df_cli_dir_exists(resolved)) {
        int ok = inspect_mod_directory(core, resolved, json_out, out_json);
        df_diag_list_free(&diags);
        return ok;
    }

    if (df_cli_file_exists(resolved)) {
        if (!df_cli_read_file(resolved, &bytes, &len)) {
            df_diag_add(&diags, 0, DF_SEV_ERROR, "DF_INSPECT_READ_FAILED", resolved, 0,
                        "Could not read file from disk.");
            if (out_json) {
                df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"inspect\"");
                df_jbuf_append_diag_fields(out_json, &diags);
                df_jbuf_raw(out_json, "}");
            }
            df_diag_list_free(&diags);
            return 0;
        }
        inspect_buffer_details(resolved, "disk", bytes, len, json_out, out_json);
        free(bytes);
        df_diag_list_free(&diags);
        return 1;
    }

    /* Fall back to stock DOOM 2016 archive lookup via df_core_stock_read */
    if (!core) {
        memset(&local_core, 0, sizeof(local_core));
        df_core_init(&local_core, doom_root, NULL, &diags);
        core = &local_core;
        owns_core = 1;
    }

    if (core && df_core_stock_exists(core, resolved) && df_core_stock_read(core, resolved, &bytes, &len)) {
        inspect_buffer_details(resolved, "stock", bytes, len, json_out, out_json);
        free(bytes);
        if (owns_core) df_core_shutdown(&local_core);
        df_diag_list_free(&diags);
        return 1;
    }

    if (owns_core) df_core_shutdown(&local_core);
    df_diag_add(&diags, 0, DF_SEV_ERROR, "DF_INSPECT_NOT_FOUND", resolved, 0,
                "Target path was not found on disk or in stock DOOM 2016 archives.");
    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"inspect\",\"target\":");
        df_jbuf_str(out_json, resolved);
        df_jbuf_append_diag_fields(out_json, &diags);
        df_jbuf_raw(out_json, "}");
    } else if (!json_out) {
        fprintf(stderr, "error: target '%s' not found on disk or in stock DOOM archives\n", resolved);
    }
    df_diag_list_free(&diags);
    return 0;
}
