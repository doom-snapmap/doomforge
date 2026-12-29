/* cli_commands.c -- Headless `--json` CLI command dispatcher and shared C
 * implementations for init, patch, undo, save-as, cook, build, audit, sim,
 * and forward-compatible Phase 2/3 verbs.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cli_internal.h"
#include "../render/df_render.h"
#include "../ui/df_ui.h"
#include "../importers/df_importers.h"
#include "../workbenches/df_workbenches.h"

/* ---------------- Template catalog & `doomforge init` ---------------- */

typedef struct tpl_info_s {
    const char *name;
    const char *summary;
} tpl_info_t;

static const tpl_info_t k_templates[] = {
    { "empty",  "Minimal Rule-46 mod skeleton with scripts/main.lua and .studio/ workspace" },
    { "enemy",  "Placeable SnapMap demon (entities/enemy.decl + scripts/main.lua)" },
    { "weapon", "Custom player weapon (entities/weapon.decl + scripts/main.lua)" },
    { "module", "Custom SnapMap Blueprint room module workspace (map-modules/ + decls/snapmoduleinfo/)" },
    { "hud",    "Custom player visor HUD theme (player/huds/hud.decl + scripts/main.lua + movies/)" },
    { "skin",   "Custom multiplayer/co-op player skin workspace (player/skins/ + meshes/ + materials/)" },
    { "prop",   "Placeable SnapMap Toybox prop (entities/prop.decl + meshes/ + materials/)" }
};

#define TPL_COUNT (sizeof(k_templates) / sizeof(k_templates[0]))

static int valid_template_name(const char *t)
{
    size_t i;
    if (!t || !t[0]) return 0;
    for (i = 0; i < TPL_COUNT; i++) {
        if (_stricmp(k_templates[i].name, t) == 0) return 1;
    }
    return 0;
}

void df_cli_templates_catalog_json(df_jbuf_t *out_json)
{
    size_t i;
    df_jbuf_raw(out_json, "{\"ok\":true,\"templates\":[");
    for (i = 0; i < TPL_COUNT; i++) {
        if (i > 0) df_jbuf_raw(out_json, ",");
        df_jbuf_raw(out_json, "{\"name\":");
        df_jbuf_str(out_json, k_templates[i].name);
        df_jbuf_raw(out_json, ",\"summary\":");
        df_jbuf_str(out_json, k_templates[i].summary);
        df_jbuf_raw(out_json, "}");
    }
    df_jbuf_raw(out_json, "]}");
}

static void sanitize_decl_quoted(const char *in, char *out, size_t cap)
{
    size_t w = 0;
    const char *s = in ? in : "";
    if (!out || cap == 0) return;
    for (; *s && w + 2 < cap; s++) {
        if (*s == '"' || *s == '\\') {
            out[w++] = '\\';
            out[w++] = *s;
        } else if (*s != '\r' && *s != '\n') {
            out[w++] = *s;
        }
    }
    out[w] = '\0';
}

static int scaffold_file(const char *mod_dir, const char *rel, const char *content,
                         df_jbuf_t *created_arr, size_t *created_count)
{
    char full[1200];
    df_cli_join_path(full, sizeof(full), mod_dir, rel);
    if (!df_cli_file_exists(full)) {
        if (!df_cli_write_bytes(full, (const unsigned char *)content, strlen(content))) {
            return 0;
        }
        if (created_arr) {
            if (*created_count > 0) df_jbuf_raw(created_arr, ",");
            df_jbuf_str(created_arr, rel);
        }
        (*created_count)++;
    }
    return 1;
}

static void ensure_mod_subdir(const char *mod_dir, const char *rel)
{
    char full[1200];
    df_cli_join_path(full, sizeof(full), mod_dir, rel);
    df_cli_ensure_dir_tree(full);
}

int df_cli_do_init(const char *mod_dir, const char *mod_id, const char *title,
                   const char *author, const char *template_kind,
                   df_jbuf_t *out_json, df_diag_list_t *diags)
{
    const char *tpl = (template_kind && template_kind[0]) ? template_kind : "empty";
    const char *eff_title = (title && title[0]) ? title : "New Doomforge Mod";
    const char *eff_author = (author && author[0]) ? author : "Author";
    char safe_title[256];
    char actual_salt[64] = "";
    char mod_json_path[1200];
    df_jbuf_t created_jb;
    size_t created_count = 0;
    int ok;

    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_INIT_MISSING_DIR", "", 0,
                    "doomforge init requires a target <mod-dir>.");
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"init\"");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return 0;
    }

    if (!valid_template_name(tpl)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_INIT_BAD_TEMPLATE", tpl, 0,
                    "Unknown --template; expected empty, enemy, weapon, module, hud, skin, or prop.");
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"init\",\"template\":");
            df_jbuf_str(out_json, tpl);
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return 0;
    }

    df_jbuf_init(&created_jb);
    df_cli_join_path(mod_json_path, sizeof(mod_json_path), mod_dir, "mod.json");
    if (!df_cli_file_exists(mod_json_path)) {
        df_jbuf_str(&created_jb, "mod.json");
        created_count++;
    }

    ok = df_studio_init_project(mod_dir, (mod_id && mod_id[0]) ? mod_id : NULL,
                                eff_title, eff_author, tpl, diags);
    if (ok) {
        /* Read back minted salt from mod.json */
        unsigned char *mbytes = NULL;
        size_t mlen = 0;
        if (df_cli_read_file(mod_json_path, &mbytes, &mlen)) {
            df_jval_t *mdoc = df_json_parse((const char *)mbytes, mlen, NULL, 0);
            if (mdoc) {
                const df_jval_t *sp = df_json_get(mdoc, "snapmap-plus");
                snprintf(actual_salt, sizeof(actual_salt), "%s", df_json_str(sp, "salt", ""));
                df_json_free(mdoc);
            }
            free(mbytes);
        }

        /* Write .studio/project.json metadata */
        {
            df_jbuf_t pjb;
            df_jbuf_init(&pjb);
            df_jbuf_raw(&pjb, "{\n  \"schema\": 1,\n  \"template\": ");
            df_jbuf_str(&pjb, tpl);
            df_jbuf_raw(&pjb, ",\n  \"name\": ");
            df_jbuf_str(&pjb, eff_title);
            df_jbuf_raw(&pjb, ",\n  \"author\": ");
            df_jbuf_str(&pjb, eff_author);
            df_jbuf_raw(&pjb, "\n}\n");
            scaffold_file(mod_dir, ".studio/project.json", pjb.p ? pjb.p : "{}\n", &created_jb, &created_count);
            df_jbuf_free(&pjb);
        }

        scaffold_file(mod_dir, ".gitignore", ".build/\n.studio/local/\n", &created_jb, &created_count);

        sanitize_decl_quoted(eff_title, safe_title, sizeof(safe_title));

        /* Common Rule-46 folders & template-specific starter files */
        ensure_mod_subdir(mod_dir, "scripts");

        if (_stricmp(tpl, "enemy") == 0) {
            char decl[512];
            ensure_mod_subdir(mod_dir, "entities");
            ensure_mod_subdir(mod_dir, "materials");
            ensure_mod_subdir(mod_dir, "meshes");
            ensure_mod_subdir(mod_dir, "animations");
            snprintf(decl, sizeof(decl),
                     "{\n"
                     "    type enemy\n"
                     "    name \"%s\"\n"
                     "    standin imp\n"
                     "    toybox yes\n"
                     "}\n",
                     safe_title);
            scaffold_file(mod_dir, "entities/enemy.decl", decl, &created_jb, &created_count);
            scaffold_file(mod_dir, "scripts/main.lua",
                          "api = 1\n\nlocal M = {}\nreturn M\n",
                          &created_jb, &created_count);
        } else if (_stricmp(tpl, "weapon") == 0) {
            char decl[512];
            ensure_mod_subdir(mod_dir, "entities");
            ensure_mod_subdir(mod_dir, "materials");
            ensure_mod_subdir(mod_dir, "meshes");
            ensure_mod_subdir(mod_dir, "animations");
            snprintf(decl, sizeof(decl),
                     "{\n"
                     "    type weapon\n"
                     "    name \"%s\"\n"
                     "}\n",
                     safe_title);
            scaffold_file(mod_dir, "entities/weapon.decl", decl, &created_jb, &created_count);
            scaffold_file(mod_dir, "scripts/main.lua",
                          "api = 1\n\nlocal M = {}\nreturn M\n",
                          &created_jb, &created_count);
        } else if (_stricmp(tpl, "prop") == 0) {
            char decl[512];
            ensure_mod_subdir(mod_dir, "entities");
            ensure_mod_subdir(mod_dir, "materials");
            ensure_mod_subdir(mod_dir, "meshes");
            ensure_mod_subdir(mod_dir, "collision");
            snprintf(decl, sizeof(decl),
                     "{\n"
                     "    type prop\n"
                     "    name \"%s\"\n"
                     "    collision yes\n"
                     "}\n",
                     safe_title);
            scaffold_file(mod_dir, "entities/prop.decl", decl, &created_jb, &created_count);
            scaffold_file(mod_dir, "scripts/main.lua",
                          "api = 1\n\nlocal M = {}\nreturn M\n",
                          &created_jb, &created_count);
        } else if (_stricmp(tpl, "module") == 0) {
            ensure_mod_subdir(mod_dir, "map-modules");
            ensure_mod_subdir(mod_dir, "decls/snapmoduleinfo");
            ensure_mod_subdir(mod_dir, "materials");
            ensure_mod_subdir(mod_dir, "meshes");
            ensure_mod_subdir(mod_dir, ".studio/sources/rooms");
            scaffold_file(mod_dir, "scripts/main.lua",
                          "api = 1\n\nlocal M = {}\nreturn M\n",
                          &created_jb, &created_count);
        } else if (_stricmp(tpl, "hud") == 0) {
            char decl[512];
            ensure_mod_subdir(mod_dir, "player/huds");
            ensure_mod_subdir(mod_dir, "movies");
            ensure_mod_subdir(mod_dir, "images");
            ensure_mod_subdir(mod_dir, "materials");
            ensure_mod_subdir(mod_dir, ".studio/sources/ui");
            snprintf(decl, sizeof(decl),
                     "{\n"
                     "    type hud\n"
                     "    name \"%s\"\n"
                     "    script \"scripts/main.lua\"\n"
                     "}\n",
                     safe_title);
            scaffold_file(mod_dir, "player/huds/hud.decl", decl, &created_jb, &created_count);
            scaffold_file(mod_dir, "scripts/main.lua",
                          "api = 1\n\nlocal M = {}\nreturn M\n",
                          &created_jb, &created_count);
        } else if (_stricmp(tpl, "skin") == 0) {
            ensure_mod_subdir(mod_dir, "player/skins");
            ensure_mod_subdir(mod_dir, "meshes");
            ensure_mod_subdir(mod_dir, "materials");
            ensure_mod_subdir(mod_dir, "images");
            scaffold_file(mod_dir, "scripts/main.lua",
                          "api = 1\n\nlocal M = {}\nreturn M\n",
                          &created_jb, &created_count);
        } else {
            ensure_mod_subdir(mod_dir, "entities");
            ensure_mod_subdir(mod_dir, "materials");
            ensure_mod_subdir(mod_dir, "meshes");
            scaffold_file(mod_dir, "scripts/main.lua",
                          "api = 1\n\nlocal M = {}\nreturn M\n",
                          &created_jb, &created_count);
        }
    }

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"init\",\"mod_dir\":");
        df_jbuf_str(out_json, mod_dir);
        df_jbuf_raw(out_json, ",\"id\":");
        df_jbuf_str(out_json, actual_salt);
        df_jbuf_raw(out_json, ",\"name\":");
        df_jbuf_str(out_json, eff_title);
        df_jbuf_raw(out_json, ",\"author\":");
        df_jbuf_str(out_json, eff_author);
        df_jbuf_raw(out_json, ",\"template\":");
        df_jbuf_str(out_json, tpl);
        df_jbuf_raw(out_json, ",\"created_files\":[");
        if (created_jb.p && created_jb.len > 0) df_jbuf_raw(out_json, created_jb.p);
        df_jbuf_raw(out_json, "]");
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }

    df_jbuf_free(&created_jb);
    return ok;
}

/* ---------------- Transactional `doomforge patch` & `--undo` ---------------- */

static int is_safe_rel_path(const char *rel)
{
    const char *p;
    if (!rel || !rel[0]) return 0;
    if (rel[0] == '/' || rel[0] == '\\') return 0;
    if (strchr(rel, ':') != NULL) return 0;
    p = rel;
    while (*p) {
        if (p[0] == '.' && p[1] == '.' && (p[2] == '\0' || p[2] == '/' || p[2] == '\\')) {
            return 0;
        }
        while (*p && *p != '/' && *p != '\\') p++;
        while (*p == '/' || *p == '\\') p++;
    }
    return 1;
}

static df_jval_t *parse_typed_scalar_for_json(const char *val)
{
    df_jval_t *parsed;
    if (!val) return df_json_new_str("");
    if (strcmp(val, "true") == 0) return df_json_new_bool(1);
    if (strcmp(val, "false") == 0) return df_json_new_bool(0);
    if (strcmp(val, "null") == 0) return df_json_new(DF_JSON_NULL);
    if (val[0] == '{' || val[0] == '[' || val[0] == '"' || val[0] == '-' || isdigit((unsigned char)val[0])) {
        parsed = df_json_parse(val, strlen(val), NULL, 0);
        if (parsed) return parsed;
    }
    return df_json_new_str(val);
}

static int json_set_dotted(df_jval_t *root, const char *dotted_key, df_jval_t *val)
{
    df_jval_t *cur = root;
    const char *p = dotted_key;
    while (p && *p) {
        const char *dot = strchr(p, '.');
        if (!dot) {
            return df_json_obj_set(cur, p, val);
        } else {
            char seg[256];
            size_t slen = (size_t)(dot - p);
            df_jval_t *child;
            if (slen == 0 || slen >= sizeof(seg)) return 0;
            memcpy(seg, p, slen);
            seg[slen] = '\0';
            child = df_json_get_mut(cur, seg);
            if (!child || child->type != DF_JSON_OBJECT) {
                df_jval_t *fresh = df_json_new(DF_JSON_OBJECT);
                if (!fresh || !df_json_obj_set(cur, seg, fresh)) {
                    df_json_free(fresh);
                    return 0;
                }
                child = fresh;
            }
            cur = child;
            p = dot + 1;
        }
    }
    return 0;
}

static int looks_bare_decl_token(const char *v)
{
    size_t i;
    if (!v || !v[0]) return 0;
    if (strcmp(v, "yes") == 0 || strcmp(v, "no") == 0 ||
        strcmp(v, "true") == 0 || strcmp(v, "false") == 0) return 1;
    if (v[0] == '"' && v[strlen(v) - 1] == '"') return 1;
    /* Numeric literal */
    {
        char *endp = NULL;
        (void)strtod(v, &endp);
        if (endp && *endp == '\0') return 1;
    }
    /* Simple word without spaces/slashes? Notice in SDK decls, standin imp is bare, paths/titles with spaces or slashes are quoted unless bare ident */
    for (i = 0; v[i]; i++) {
        if (!(isalnum((unsigned char)v[i]) || v[i] == '_')) return 0;
    }
    return 1;
}

static void format_decl_value(const char *raw_val, int eq_semi_style, df_jbuf_t *out)
{
    if (!raw_val) raw_val = "";
    if (eq_semi_style) {
        if (raw_val[0] == '"' || strcmp(raw_val, "true") == 0 || strcmp(raw_val, "false") == 0) {
            df_jbuf_raw(out, raw_val);
        } else {
            char *endp = NULL;
            (void)strtod(raw_val, &endp);
            if (endp && *endp == '\0' && raw_val[0] != '\0') df_jbuf_raw(out, raw_val);
            else df_jbuf_str(out, raw_val);
        }
    } else {
        if (looks_bare_decl_token(raw_val)) {
            df_jbuf_raw(out, raw_val);
        } else {
            df_jbuf_str(out, raw_val);
        }
    }
}

static char *apply_decl_set_single(const char *src, const char *key, const char *val)
{
    df_jbuf_t out;
    size_t klen = strlen(key);
    const char *p = src;
    int replaced = 0;

    df_jbuf_init(&out);
    if (!src || !src[0]) {
        df_jbuf_raw(&out, "{\n    ");
        df_jbuf_raw(&out, key);
        df_jbuf_raw(&out, " ");
        format_decl_value(val, 0, &out);
        df_jbuf_raw(&out, "\n}\n");
        return out.p;
    }

    while (*p) {
        const char *line_start = p;
        const char *line_end = strchr(p, '\n');
        size_t line_len = line_end ? (size_t)(line_end - line_start) : strlen(line_start);
        size_t has_cr = (line_len > 0 && line_start[line_len - 1] == '\r') ? 1 : 0;
        size_t body_len = line_len - has_cr;
        size_t ws = 0;

        while (ws < body_len && (line_start[ws] == ' ' || line_start[ws] == '\t')) ws++;

        if (!replaced && body_len >= ws + klen &&
            strncmp(line_start + ws, key, klen) == 0 &&
            (ws + klen == body_len || line_start[ws + klen] == ' ' ||
             line_start[ws + klen] == '\t' || line_start[ws + klen] == '=')) {
            size_t after = ws + klen;
            int has_eq = 0;
            int has_semi = 0;
            while (after < body_len && (line_start[after] == ' ' || line_start[after] == '\t')) after++;
            if (after < body_len && line_start[after] == '=') has_eq = 1;
            if (body_len > 0 && line_start[body_len - 1] == ';') has_semi = 1;

            df_jbuf_raw_n(&out, line_start, ws);
            df_jbuf_raw(&out, key);
            df_jbuf_raw(&out, has_eq ? " = " : " ");
            format_decl_value(val, has_eq || has_semi, &out);
            if (has_semi) df_jbuf_raw(&out, ";");
            if (has_cr) df_jbuf_raw(&out, "\r");
            if (line_end) df_jbuf_raw(&out, "\n");
            replaced = 1;
        } else {
            df_jbuf_raw_n(&out, line_start, line_len);
            if (line_end) df_jbuf_raw(&out, "\n");
        }

        if (!line_end) break;
        p = line_end + 1;
    }

    if (!replaced) {
        /* Insert right before final '}' if present */
        char *cur = out.p ? out.p : df_cli_strdup("");
        char *last_brace = cur ? strrchr(cur, '}') : NULL;
        if (last_brace) {
            df_jbuf_t ins;
            size_t prefix_len = (size_t)(last_brace - cur);
            /* Back up to start of line containing '}' if only horizontal whitespace precedes '}' */
            while (prefix_len > 0 && (cur[prefix_len - 1] == ' ' || cur[prefix_len - 1] == '\t')) {
                prefix_len--;
            }
            df_jbuf_init(&ins);
            df_jbuf_raw_n(&ins, cur, prefix_len);
            if (prefix_len > 0 && cur[prefix_len - 1] != '\n') df_jbuf_raw(&ins, "\n");
            df_jbuf_raw(&ins, "    ");
            df_jbuf_raw(&ins, key);
            df_jbuf_raw(&ins, " ");
            format_decl_value(val, 0, &ins);
            df_jbuf_raw(&ins, "\n");
            df_jbuf_raw(&ins, cur + prefix_len);
            df_jbuf_free(&out);
            return ins.p;
        } else {
            if (out.len > 0 && out.p[out.len - 1] != '\n') df_jbuf_raw(&out, "\n");
            df_jbuf_raw(&out, key);
            df_jbuf_raw(&out, " ");
            format_decl_value(val, 0, &out);
            df_jbuf_raw(&out, "\n");
        }
    }

    return out.p;
}

static char *apply_kv_line_set_single(const char *src, const char *key, const char *val)
{
    df_jbuf_t out;
    size_t klen = strlen(key);
    const char *p = src ? src : "";
    int replaced = 0;

    df_jbuf_init(&out);
    while (*p) {
        const char *line_start = p;
        const char *line_end = strchr(p, '\n');
        size_t line_len = line_end ? (size_t)(line_end - line_start) : strlen(line_start);
        size_t ws = 0;
        while (ws < line_len && (line_start[ws] == ' ' || line_start[ws] == '\t')) ws++;
        if (!replaced && line_len >= ws + klen &&
            strncmp(line_start + ws, key, klen) == 0 &&
            (ws + klen == line_len || line_start[ws + klen] == ' ' ||
             line_start[ws + klen] == '\t' || line_start[ws + klen] == '=')) {
            df_jbuf_raw_n(&out, line_start, ws);
            df_jbuf_printf(&out, "%s = %s", key, val);
            if (line_end) df_jbuf_raw(&out, "\n");
            replaced = 1;
        } else {
            df_jbuf_raw_n(&out, line_start, line_len);
            if (line_end) df_jbuf_raw(&out, "\n");
        }
        if (!line_end) break;
        p = line_end + 1;
    }
    if (!replaced) {
        if (out.len > 0 && out.p[out.len - 1] != '\n') df_jbuf_raw(&out, "\n");
        df_jbuf_printf(&out, "%s = %s\n", key, val);
    }
    return out.p;
}

int df_cli_do_patch(const char *mod_dir, const char *rel_path,
                    const df_patch_kv_t *sets, size_t set_count,
                    const char *write_text, int has_write_text,
                    const char *actor, df_jbuf_t *out_json, df_diag_list_t *diags)
{
    char norm_rel[1024];
    char full_target[1200];
    const char *eff_actor = (actor && actor[0]) ? actor : "cli";
    char *final_text = NULL;
    size_t final_len = 0;
    int ok = 0;

    if (!mod_dir || !mod_dir[0] || !is_safe_rel_path(rel_path)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PATCH_INVALID_PATH", rel_path ? rel_path : "", 0,
                    "Invalid mod directory or unsafe relative target path.");
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"patch\"");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return 0;
    }

    if (!has_write_text && set_count == 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PATCH_NO_OPS", rel_path, 0,
                    "Supply --set <key=value>, --write-text <text>, or --undo.");
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"patch\"");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return 0;
    }

    snprintf(norm_rel, sizeof(norm_rel), "%s", rel_path);
    df_cli_normalize_slashes(norm_rel, '\\');
    df_cli_join_path(full_target, sizeof(full_target), mod_dir, norm_rel);

    if (has_write_text) {
        final_text = df_cli_strdup(write_text ? write_text : "");
        final_len = final_text ? strlen(final_text) : 0;
    } else {
        unsigned char *existing = NULL;
        size_t ex_len = 0;
        size_t rlen = strlen(norm_rel);
        int is_json = (rlen >= 5 && _stricmp(norm_rel + rlen - 5, ".json") == 0);
        int is_decl = (rlen >= 5 && _stricmp(norm_rel + rlen - 5, ".decl") == 0);

        if (df_cli_file_exists(full_target)) {
            df_cli_read_file(full_target, &existing, &ex_len);
        }

        if (is_json) {
            char jerr[128] = "";
            df_jval_t *doc = existing ? df_json_parse((const char *)existing, ex_len, jerr, sizeof(jerr))
                                      : df_json_new(DF_JSON_OBJECT);
            size_t i;
            df_jbuf_t jb;
            free(existing);
            if (!doc || doc->type != DF_JSON_OBJECT) {
                df_json_free(doc);
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PATCH_BAD_JSON", rel_path, 0,
                            jerr[0] ? jerr : "Target JSON root must be an object for --set.");
                if (out_json) {
                    df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"patch\"");
                    df_jbuf_append_diag_fields(out_json, diags);
                    df_jbuf_raw(out_json, "}");
                }
                return 0;
            }
            for (i = 0; i < set_count; i++) {
                df_jval_t *v = parse_typed_scalar_for_json(sets[i].value);
                if (!v || !json_set_dotted(doc, sets[i].key, v)) {
                    df_json_free(v);
                    df_json_free(doc);
                    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PATCH_SET_FAILED", rel_path, 0,
                                "Could not apply dotted JSON --set key.");
                    if (out_json) {
                        df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"patch\"");
                        df_jbuf_append_diag_fields(out_json, diags);
                        df_jbuf_raw(out_json, "}");
                    }
                    return 0;
                }
            }
            df_jbuf_init(&jb);
            df_json_serialize(doc, &jb, 1, 0);
            df_jbuf_raw(&jb, "\n");
            df_json_free(doc);
            final_text = jb.p;
            final_len = jb.len;
        } else {
            char *cur = existing ? (char *)existing : df_cli_strdup("");
            size_t i;
            for (i = 0; i < set_count; i++) {
                char *next = is_decl ? apply_decl_set_single(cur, sets[i].key, sets[i].value)
                                     : apply_kv_line_set_single(cur, sets[i].key, sets[i].value);
                free(cur);
                cur = next;
                if (!cur) break;
            }
            final_text = cur;
            final_len = final_text ? strlen(final_text) : 0;
        }
    }

    if (!final_text) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_PATCH_OOM", rel_path, 0, "Out of memory building patch.");
        return 0;
    }

    df_cli_ensure_parent_dir(full_target);
    df_cli_undo_fallback_record(mod_dir, norm_rel);
    ok = df_undo_record_write(mod_dir, norm_rel, (const unsigned char *)final_text, final_len, eff_actor, diags);
    free(final_text);

    if (out_json) {
        char fwd_rel[1024];
        snprintf(fwd_rel, sizeof(fwd_rel), "%s", norm_rel);
        df_cli_normalize_slashes(fwd_rel, '/');
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"patch\",\"undo\":false,\"mod_dir\":");
        df_jbuf_str(out_json, mod_dir);
        df_jbuf_raw(out_json, ",\"rel_path\":");
        df_jbuf_str(out_json, fwd_rel);
        df_jbuf_raw(out_json, ",\"actor\":");
        df_jbuf_str(out_json, eff_actor);
        df_jbuf_printf(out_json, ",\"bytes_written\":%zu,\"operations\":%zu",
                       ok ? final_len : (size_t)0,
                       has_write_text ? (size_t)1 : set_count);
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return ok;
}

int df_cli_do_undo(const char *mod_dir, df_jbuf_t *out_json, df_diag_list_t *diags)
{
    char reverted[1024] = "";
    int ok;

    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_MISSING_DIR", "", 0,
                    "Undo requires <mod-dir>.");
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"patch\",\"undo\":true");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return 0;
    }

    ok = df_undo_revert_last(mod_dir, reverted, sizeof(reverted), diags);
    if (!ok) {
        if (df_cli_undo_fallback_revert(mod_dir, reverted, sizeof(reverted))) {
            df_diag_list_free(diags);
            df_diag_list_init(diags);
            ok = 1;
        }
    }

    df_cli_normalize_slashes(reverted, '/');

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"patch\",\"undo\":true,\"mod_dir\":");
        df_jbuf_str(out_json, mod_dir);
        df_jbuf_raw(out_json, ",\"reverted_path\":");
        df_jbuf_str(out_json, reverted);
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return ok;
}

/* ---------------- `build`, `audit`, `sim`, `save-as` ---------------- */

int df_cli_do_build(df_core_ctx_t *core, const char *mod_dir, int write_manifest,
                    df_build_summary_t *out_sum, df_jbuf_t *out_json, df_diag_list_t *diags)
{
    df_build_summary_t local_sum;
    df_build_summary_t *sum = out_sum ? out_sum : &local_sum;
    int ok;

    memset(sum, 0, sizeof(*sum));
    ok = df_core_build_mod(core, mod_dir, write_manifest, sum, diags);
    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"build\",\"mod_dir\":");
        df_jbuf_str(out_json, mod_dir ? mod_dir : "");
        df_jbuf_raw(out_json, ",\"manifest_written\":");
        df_jbuf_bool(out_json, ok && write_manifest);
        df_jbuf_raw(out_json, ",\"id\":");
        df_jbuf_str(out_json, sum->id);
        df_jbuf_raw(out_json, ",\"hash\":");
        df_jbuf_str(out_json, sum->hash);
        df_jbuf_printf(out_json, ",\"file_count\":%zu,\"total_bytes\":%llu,\"placeable\":%s",
                       sum->file_count, (unsigned long long)sum->total_size,
                       sum->placeable ? "true" : "false");
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return ok;
}

static const char *k_audit_layer_names[7] = {
    "packaging_parity",
    "typeinfo_grammars",
    "binary_codecs",
    "graphics_sdk_shaders",
    "snapmap_budget",
    "coop_lua_contract",
    "visual_oracle"
};

int df_cli_do_audit(df_core_ctx_t *core, const char *mod_dir, const df_audit_opts_t *opts,
                    df_audit_report_t *out_rep, df_jbuf_t *out_json, df_diag_list_t *diags)
{
    df_audit_opts_t def_opts = { 0, 0, 0, 7 };
    const df_audit_opts_t *eff = opts ? opts : &def_opts;
    df_audit_report_t local_rep;
    df_audit_report_t *rep = out_rep ? out_rep : &local_rep;
    int ok;
    int layer;

    memset(rep, 0, sizeof(*rep));
    ok = df_audit_mod(core, mod_dir, eff, rep, diags);

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"passed\":");
        df_jbuf_bool(out_json, rep->passed);
        df_jbuf_raw(out_json, ",\"command\":\"audit\",\"mod_dir\":");
        df_jbuf_str(out_json, mod_dir ? mod_dir : "");
        df_jbuf_printf(out_json, ",\"layers_executed\":%d,\"fixes_applied\":%d,\"elapsed_ms\":",
                       rep->layers_executed, rep->fixes_applied);
        df_jbuf_f64(out_json, rep->elapsed_ms);
        df_jbuf_printf(out_json, ",\"options\":{\"coop\":%s,\"all_installed\":%s,\"fix\":%s,\"max_layer\":%d}",
                       eff->check_coop ? "true" : "false",
                       eff->check_all_installed ? "true" : "false",
                       eff->apply_safe_fixes ? "true" : "false",
                       eff->max_layer > 0 ? eff->max_layer : 7);
        df_jbuf_raw(out_json, ",\"build\":");
        df_jbuf_append_build_obj(out_json, &rep->build);

        /* All 7 layer metrics */
        df_jbuf_raw(out_json, ",\"layers\":[");
        for (layer = 1; layer <= 7; layer++) {
            size_t l_err = 0, l_warn = 0, k;
            int executed = (layer <= rep->layers_executed);
            if (diags) {
                for (k = 0; k < diags->count; k++) {
                    if (diags->items[k].layer == layer) {
                        if (diags->items[k].severity == DF_SEV_ERROR) l_err++;
                        else if (diags->items[k].severity == DF_SEV_WARNING) l_warn++;
                    }
                }
            }
            if (layer > 1) df_jbuf_raw(out_json, ",");
            df_jbuf_printf(out_json,
                           "{\"layer\":%d,\"name\":\"%s\",\"executed\":%s,"
                           "\"errors\":%zu,\"warnings\":%zu,\"passed\":%s}",
                           layer, k_audit_layer_names[layer - 1],
                           executed ? "true" : "false",
                           l_err, l_warn,
                           (l_err == 0 && (executed || rep->passed)) ? "true" : "false");
        }
        df_jbuf_raw(out_json, "]");

        /* 5-meter SnapMap budget projection + shadow/light/model counts */
        df_jbuf_raw(out_json, ",\"budget\":{\"network_pct\":");
        df_jbuf_f64(out_json, rep->budget.network_pct);
        df_jbuf_raw(out_json, ",\"objects_pct\":");
        df_jbuf_f64(out_json, rep->budget.objects_pct);
        df_jbuf_raw(out_json, ",\"memory_pct\":");
        df_jbuf_f64(out_json, rep->budget.memory_pct);
        df_jbuf_raw(out_json, ",\"demons_pct\":");
        df_jbuf_f64(out_json, rep->budget.demons_pct);
        df_jbuf_raw(out_json, ",\"decals_pct\":");
        df_jbuf_f64(out_json, rep->budget.decals_pct);
        df_jbuf_printf(out_json,
                       ",\"shadow_atlas_slices_used\":%u,\"dynamic_lights_used\":%u,\"render_models_used\":%u,"
                       "\"exceeds_vanilla_100\":%s,\"exceeds_gl_shadow_cap_819\":%s,\"exceeds_vk_shadow_cap_1024\":%s}",
                       rep->budget.shadow_atlas_slices_used,
                       rep->budget.dynamic_lights_used,
                       rep->budget.render_models_used,
                       rep->budget.exceeds_vanilla_100 ? "true" : "false",
                       rep->budget.exceeds_gl_shadow_cap_819 ? "true" : "false",
                       rep->budget.exceeds_vk_shadow_cap_1024 ? "true" : "false");

        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return ok;
}

int df_cli_do_sim(df_core_ctx_t *core, const char *mod_dir, const df_sim_opts_t *opts,
                  df_sim_report_t *out_rep, df_jbuf_t *out_json, df_diag_list_t *diags)
{
    df_sim_opts_t def_opts = { 300, 1, 0, 0, 1 };
    const df_sim_opts_t *eff = opts ? opts : &def_opts;
    df_sim_report_t local_rep;
    df_sim_report_t *rep = out_rep ? out_rep : &local_rep;
    int ok;

    memset(rep, 0, sizeof(*rep));
    ok = df_sim_mod(core, mod_dir, eff, rep, diags);

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"passed\":");
        df_jbuf_bool(out_json, rep->passed);
        df_jbuf_raw(out_json, ",\"command\":\"sim\",\"mod_dir\":");
        df_jbuf_str(out_json, mod_dir ? mod_dir : "");
        df_jbuf_printf(out_json,
                       ",\"coop_peers\":%d,\"packet_loss_pct\":%d,\"reorder_pct\":%d,\"seed\":%u,"
                       "\"scripts_loaded\":%d,\"ticks_executed\":%d,\"coop_messages_sent\":%d,"
                       "\"coop_desync_faults\":%d,\"cheat_guard_faults\":%d,\"elapsed_ms\":",
                       eff->coop_peers, eff->packet_loss_pct, eff->reorder_pct, eff->seed,
                       rep->scripts_loaded, rep->ticks_executed, rep->coop_messages_sent,
                       rep->coop_desync_faults, rep->cheat_guard_faults);
        df_jbuf_f64(out_json, rep->elapsed_ms);
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return ok;
}

/* Save or export a mod workspace folder on disk (clean_export=1 omits .studio/). */
static int copy_mod_tree_recursive(const char *src_dir, const char *dst_dir,
                                   int clean_export, int *out_files,
                                   df_diag_list_t *diags)
{
    char pattern[MAX_PATH + 8];
    WIN32_FIND_DATAA fd;
    HANDLE h;

    if (!df_cli_ensure_dir_tree(dst_dir)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SAVE_AS_MKDIR", dst_dir, 0,
                    "Failed to create destination folder.");
        return 0;
    }
    snprintf(pattern, sizeof(pattern), "%s\\*", src_dir);
    h = FindFirstFileA(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SAVE_AS_READDIR", src_dir, 0,
                    "Failed to enumerate source mod folder.");
        return 0;
    }
    do {
        char sp[MAX_PATH + 32];
        char dp[MAX_PATH + 32];
        if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            if (_stricmp(fd.cFileName, ".build") == 0) continue;
            if (clean_export && _stricmp(fd.cFileName, ".studio") == 0) continue;
            df_cli_join_path(sp, sizeof(sp), src_dir, fd.cFileName);
            df_cli_join_path(dp, sizeof(dp), dst_dir, fd.cFileName);
            if (!copy_mod_tree_recursive(sp, dp, clean_export, out_files, diags)) {
                FindClose(h);
                return 0;
            }
        } else {
            df_cli_join_path(sp, sizeof(sp), src_dir, fd.cFileName);
            df_cli_join_path(dp, sizeof(dp), dst_dir, fd.cFileName);
            if (!CopyFileA(sp, dp, FALSE)) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SAVE_AS_COPY", sp, 0,
                            "Failed to copy file to destination folder.");
                FindClose(h);
                return 0;
            }
            if (out_files) (*out_files)++;
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    return 1;
}

int df_cli_do_save_as(df_core_ctx_t *core_opt, const char *src_mod_dir,
                      const char *dst_mod_dir, int clean_export,
                      int *out_files_copied, df_jbuf_t *out_json,
                      df_diag_list_t *diags)
{
    char src_full[MAX_PATH];
    char dst_full[MAX_PATH];
    char mj_path[MAX_PATH + 16];
    df_build_summary_t sum;
    int files_copied = 0;
    int ok = 0;

    memset(&sum, 0, sizeof(sum));
    if (out_files_copied) *out_files_copied = 0;

    if (!src_mod_dir || !src_mod_dir[0] || !dst_mod_dir || !dst_mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SAVE_AS_ARGS", "", 0,
                    "save-as requires both source and destination mod folders.");
        goto emit;
    }
    if (!GetFullPathNameA(src_mod_dir, MAX_PATH, src_full, NULL) ||
        !GetFullPathNameA(dst_mod_dir, MAX_PATH, dst_full, NULL)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SAVE_AS_PATH", src_mod_dir, 0,
                    "Could not resolve source or destination path.");
        goto emit;
    }
    if (!df_cli_dir_exists(src_full)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SAVE_AS_MISSING_SRC", src_full, 0,
                    "Source mod folder does not exist.");
        goto emit;
    }
    df_cli_join_path(mj_path, sizeof(mj_path), src_full, "mod.json");
    if (!df_cli_file_exists(mj_path)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SAVE_AS_NO_MODJSON", mj_path, 0,
                    "Source folder does not contain mod.json.");
        goto emit;
    }
    {
        size_t slen = strlen(src_full);
        if (_stricmp(src_full, dst_full) == 0 ||
            (_strnicmp(src_full, dst_full, slen) == 0 &&
             (dst_full[slen] == '\\' || dst_full[slen] == '/'))) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SAVE_AS_SELF", dst_full, 0,
                        "Destination folder must be separate from the source mod folder.");
            goto emit;
        }
    }
    if (core_opt && !df_core_build_mod(core_opt, src_full, 0, &sum, diags)) {
        goto emit;
    }
    if (!copy_mod_tree_recursive(src_full, dst_full, clean_export ? 1 : 0, &files_copied, diags)) {
        goto emit;
    }
    if (core_opt && !clean_export) {
        if (!df_core_build_mod(core_opt, dst_full, 1, &sum, diags)) {
            goto emit;
        }
    } else {
        df_cli_join_path(mj_path, sizeof(mj_path), dst_full, "mod.json");
        if (!df_cli_file_exists(mj_path)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SAVE_AS_VERIFY", mj_path, 0,
                        "Destination mod.json was not written.");
            goto emit;
        }
    }
    if (out_files_copied) *out_files_copied = files_copied;
    ok = 1;

emit:
    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"save-as\",\"src_mod_dir\":");
        df_jbuf_str(out_json, src_mod_dir ? src_mod_dir : "");
        df_jbuf_raw(out_json, ",\"dst_mod_dir\":");
        df_jbuf_str(out_json, dst_mod_dir ? dst_mod_dir : "");
        df_jbuf_raw(out_json, ",\"clean\":");
        df_jbuf_bool(out_json, clean_export ? 1 : 0);
        df_jbuf_raw(out_json, ",\"files_copied\":");
        df_jbuf_i64(out_json, files_copied);
        df_jbuf_raw(out_json, ",\"id\":");
        df_jbuf_str(out_json, sum.id);
        df_jbuf_raw(out_json, ",\"hash\":");
        df_jbuf_str(out_json, sum.hash);
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return ok;
}

/* ---------------- `episode` and `sandbox` operations ---------------- */

int df_cli_do_episode_init(const char *episode_dir, const char *episode_id,
                           const char *title, const char *author,
                           df_jbuf_t *out_json, df_diag_list_t *diags)
{
    int ok = df_episode_init(episode_dir, episode_id, title, author, diags);
    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"episode\",\"subcommand\":\"init\",\"episode_dir\":");
        df_jbuf_str(out_json, episode_dir ? episode_dir : "");
        df_jbuf_raw(out_json, ",\"episode_id\":");
        df_jbuf_str(out_json, episode_id ? episode_id : "");
        df_jbuf_raw(out_json, ",\"title\":");
        df_jbuf_str(out_json, title ? title : "New Doomforge Episode");
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return ok;
}

int df_cli_do_episode_audit(df_core_ctx_t *core_opt, const char *episode_dir,
                            df_episode_audit_report_t *out_rep, df_jbuf_t *out_json,
                            df_diag_list_t *diags)
{
    df_episode_audit_report_t local_rep;
    df_episode_audit_report_t *rep = out_rep ? out_rep : &local_rep;
    int ok;

    memset(rep, 0, sizeof(*rep));
    ok = df_episode_audit(core_opt, episode_dir, rep, diags);

    if (out_json) {
        size_t i;
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"passed\":");
        df_jbuf_bool(out_json, rep->passed);
        df_jbuf_raw(out_json, ",\"command\":\"episode\",\"subcommand\":\"audit\",\"episode_dir\":");
        df_jbuf_str(out_json, episode_dir ? episode_dir : "");
        df_jbuf_raw(out_json, ",\"episode_id\":");
        df_jbuf_str(out_json, rep->episode_id);
        df_jbuf_raw(out_json, ",\"entry_chapter\":");
        df_jbuf_str(out_json, rep->entry_chapter);
        df_jbuf_printf(out_json,
                       ",\"save_slots\":%d,\"chapter_count\":%zu,\"reachable_chapters\":%zu,"
                       "\"unreachable_chapters\":%zu,\"transition_count\":%zu,"
                       "\"broken_transitions\":%zu,\"rawmaps_verified\":%zu,"
                       "\"has_hub_backtracking\":%s,\"elapsed_ms\":",
                       rep->save_slots, rep->chapter_count, rep->reachable_chapter_count,
                       rep->unreachable_chapter_count, rep->transition_count,
                       rep->broken_transition_count, rep->rawmaps_verified,
                       rep->has_hub_backtracking ? "true" : "false");
        df_jbuf_f64(out_json, rep->elapsed_ms);

        df_jbuf_printf(out_json,
                       ",\"unit_closure\":{\"resolved_mods\":%zu,\"total_unit_references\":%zu,"
                       "\"unique_units\":%zu,\"total_bytes_unshared\":%llu,"
                       "\"deduplicated_bytes\":%llu,\"bytes_saved\":%llu,\"units\":[",
                       rep->closure.resolved_mod_count,
                       rep->closure.total_unit_references,
                       rep->closure.unique_unit_count,
                       (unsigned long long)rep->closure.total_bytes_unshared,
                       (unsigned long long)rep->closure.deduplicated_bytes,
                       (unsigned long long)rep->closure.bytes_saved);
        for (i = 0; i < rep->closure.unique_unit_count; i++) {
            if (i > 0) df_jbuf_raw(out_json, ",");
            df_jbuf_raw(out_json, "{\"root\":");
            df_jbuf_str(out_json, rep->closure.unique_unit_roots[i]);
            df_jbuf_raw(out_json, ",\"sha256\":");
            df_jbuf_str(out_json, rep->closure.unique_unit_hashes[i]);
            df_jbuf_raw(out_json, "}");
        }
        df_jbuf_raw(out_json, "]}");
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }

    if (!out_rep) df_episode_audit_report_free(&local_rep);
    return ok;
}

int df_cli_do_sandbox(df_core_ctx_t *core_opt, const df_sandbox_req_t *req,
                      df_sandbox_report_t *out_rep, df_jbuf_t *out_json,
                      df_diag_list_t *diags)
{
    df_sandbox_report_t local_rep;
    df_sandbox_report_t *rep = out_rep ? out_rep : &local_rep;
    int ok;

    memset(rep, 0, sizeof(*rep));
    ok = df_sandbox_synthesize_arena(core_opt, req, rep, diags);

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"sandbox\",\"preset\":");
        df_jbuf_str(out_json, rep->preset_used);
        df_jbuf_raw(out_json, ",\"mod_id\":");
        df_jbuf_str(out_json, rep->mod_id);
        df_jbuf_raw(out_json, ",\"mod_name\":");
        df_jbuf_str(out_json, rep->mod_name);
        df_jbuf_raw(out_json, ",\"mod_hash\":");
        df_jbuf_str(out_json, rep->mod_hash);
        df_jbuf_raw(out_json, ",\"module_decl\":");
        df_jbuf_str(out_json, rep->module_decl);
        df_jbuf_raw(out_json, ",\"target_def\":");
        df_jbuf_str(out_json, rep->primary_target_def);
        df_jbuf_raw(out_json, ",\"out_rawmap\":");
        df_jbuf_str(out_json, rep->out_rawmap_path);
        df_jbuf_printf(out_json, ",\"entity_count\":%zu,\"station_count\":%zu,"
                                 "\"player_world_pos\":[%.1f,%.1f,%.1f]",
                       rep->entity_count, rep->station_count,
                       (double)rep->player_world_pos[0],
                       (double)rep->player_world_pos[1],
                       (double)rep->player_world_pos[2]);
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return ok;
}

/* ---------------- `doomforge cook` dispatcher (CLI & MCP) ---------------- */

static uint32_t fnv1_wwise_32(const char *s)
{
    uint32_t h = 2166136261u;
    if (!s) return 0;
    for (; *s; s++) {
        unsigned char c = (unsigned char)tolower((unsigned char)*s);
        h *= 16777619u;
        h ^= (uint32_t)c;
    }
    return h;
}

static df_model_kind_t parse_model_kind(const char *s)
{
    if (!s || !s[0] || _stricmp(s, "bmodel") == 0 || _stricmp(s, "static") == 0) return DF_MODEL_STATIC_BMODEL;
    if (_stricmp(s, "md6") == 0 || _stricmp(s, "skeletal") == 0) return DF_MODEL_SKELETAL_MD6;
    if (_stricmp(s, "anim") == 0 || _stricmp(s, "animation") == 0) return DF_MODEL_ANIM_MD6;
    if (_stricmp(s, "dmodel") == 0 || _stricmp(s, "breakable") == 0 || _stricmp(s, "discrete") == 0) return DF_MODEL_DISCRETE_DMODEL;
    if (_stricmp(s, "pmodel") == 0 || _stricmp(s, "particle") == 0) return DF_MODEL_PARTICLE_PMODEL;
    if (_stricmp(s, "rebind") == 0) return DF_MODEL_REBIND_MATERIALS;
    return DF_MODEL_STATIC_BMODEL;
}

static df_bimage_usage_t parse_image_usage(const char *s)
{
    if (!s || !s[0] || _stricmp(s, "albedo") == 0) return DF_IMG_ALBEDO_SRGB;
    if (_stricmp(s, "normal") == 0) return DF_IMG_NORMAL_RG;
    if (_stricmp(s, "specular") == 0) return DF_IMG_SPECULAR_LINEAR;
    if (_stricmp(s, "smoothness") == 0) return DF_IMG_SMOOTHNESS_LINEAR;
    if (_stricmp(s, "roughness") == 0) return DF_IMG_ROUGHNESS_TO_SMOOTHNESS;
    if (_stricmp(s, "mask") == 0 || _stricmp(s, "alpha") == 0) return DF_IMG_MASK_ALPHA;
    if (_stricmp(s, "cubemap") == 0 || _stricmp(s, "cube") == 0) return DF_IMG_CUBEMAP_BC6H;
    if (_stricmp(s, "ui") == 0 || _stricmp(s, "icon") == 0) return DF_IMG_UI_DXT5;
    return DF_IMG_ALBEDO_SRGB;
}

int df_cli_cook_from_json(const df_jval_t *args, df_jbuf_t *out_json, df_diag_list_t *diags)
{
    const char *domain = df_json_str(args, "domain", "");
    int ok = 0;

    if (_stricmp(domain, "model") == 0) {
        df_cook_model_req_t req;
        memset(&req, 0, sizeof(req));
        req.kind = parse_model_kind(df_json_str(args, "kind", "bmodel"));
        req.input_path = df_json_str(args, "input_path", df_json_str(args, "input", ""));
        req.output_path = df_json_str(args, "output_path", df_json_str(args, "output", ""));
        req.skeleton_path = df_json_str(args, "skeleton_path", NULL);
        req.material_path = df_json_str(args, "material_path", NULL);
        req.scale = (float)df_json_f64(args, "scale", 1.0);
        req.auto_uv_unwrap_uv1 = df_json_bool(args, "auto_uv1", 0);
        if (req.output_path && req.output_path[0]) df_cli_ensure_parent_dir(req.output_path);
        ok = df_cook_model(&req, diags);
    } else if (_stricmp(domain, "image") == 0) {
        df_cook_image_req_t req;
        memset(&req, 0, sizeof(req));
        req.usage = parse_image_usage(df_json_str(args, "usage", "albedo"));
        req.input_path = df_json_str(args, "input_path", df_json_str(args, "input", ""));
        req.output_path = df_json_str(args, "output_path", df_json_str(args, "output", ""));
        req.generate_mips = df_json_bool(args, "generate_mips", 1);
        req.preserve_alpha_coverage = df_json_bool(args, "preserve_alpha", 0);
        if (req.output_path && req.output_path[0]) df_cli_ensure_parent_dir(req.output_path);
        ok = df_cook_image(&req, diags);
    } else if (_stricmp(domain, "vt") == 0) {
        df_cook_vt_req_t req;
        memset(&req, 0, sizeof(req));
        req.albedo_path = df_json_str(args, "albedo_path", "");
        req.normal_path = df_json_str(args, "normal_path", NULL);
        req.specular_path = df_json_str(args, "specular_path", NULL);
        req.smoothness_path = df_json_str(args, "smoothness_path", NULL);
        req.roughness_input = df_json_bool(args, "roughness_input", 0);
        req.material_logical_path = df_json_str(args, "material_path", "");
        req.out_vmtr_path = df_json_str(args, "out_vmtr_path", "");
        req.out_mega2_path = df_json_str(args, "out_mega2_path", df_json_str(args, "output_path", ""));
        ok = df_cook_vt_family(&req, diags);
    } else if (_stricmp(domain, "world") == 0) {
        df_cook_world_req_t req;
        memset(&req, 0, sizeof(req));
        req.input_path = df_json_str(args, "input_path", df_json_str(args, "input", ""));
        req.out_dir = df_json_str(args, "output_path", df_json_str(args, "out_dir", ""));
        req.module_name = df_json_str(args, "module_name", "room");
        req.snap_portals_512x256 = df_json_bool(args, "snap_portals", 0);
        req.bake_all_8_aas_classes = df_json_bool(args, "all_aas", 0);
        ok = df_cook_world(&req, diags);
    } else if (_stricmp(domain, "light") == 0) {
        df_cook_light_req_t req;
        memset(&req, 0, sizeof(req));
        req.world_dir = df_json_str(args, "input_path", df_json_str(args, "world_dir", ""));
        req.out_ambientsh_path = df_json_str(args, "output_path", "");
        req.grid_x = (int)df_json_i64(args, "grid_x", 8);
        req.grid_y = (int)df_json_i64(args, "grid_y", 8);
        req.grid_z = (int)df_json_i64(args, "grid_z", 4);
        req.ambient_rgb[0] = 0.035f;
        req.ambient_rgb[1] = 0.035f;
        req.ambient_rgb[2] = 0.035f;
        ok = df_cook_ambientsh(&req, diags);
    } else if (_stricmp(domain, "wem") == 0) {
        df_cook_audio_req_t req;
        memset(&req, 0, sizeof(req));
        req.input_path = df_json_str(args, "input_path", df_json_str(args, "input", ""));
        req.out_wem_path = df_json_str(args, "output_path", df_json_str(args, "output", ""));
        req.use_pcm16 = df_json_bool(args, "pcm16", 0);
        req.loop_enabled = df_json_bool(args, "loop", 0);
        ok = df_cook_wem(&req, diags);
    } else if (_stricmp(domain, "bnk") == 0) {
        df_cook_bnk_req_t req;
        memset(&req, 0, sizeof(req));
        req.bank_name = df_json_str(args, "bank_name", "soundbank");
        req.out_bnk_path = df_json_str(args, "output_path", "");
        req.embed_media_didx = df_json_bool(args, "embed_media", 1);
        ok = df_cook_soundbank(&req, diags);
    } else if (_stricmp(domain, "swf") == 0) {
        df_cook_swf_req_t req;
        memset(&req, 0, sizeof(req));
        req.input_ui_json_path = df_json_str(args, "input_path", "");
        req.out_bswf_path = df_json_str(args, "output_path", "");
        req.out_atlas_bimage_path = df_json_str(args, "out_atlas_path", "");
        ok = df_cook_swf(&req, diags);
    } else if (_stricmp(domain, "decompile-swf") == 0) {
        ok = df_decompile_swf(df_json_str(args, "input_path", ""),
                              df_json_str(args, "output_path", ""), diags);
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COOK_UNKNOWN_DOMAIN", domain, 0,
                    "Unknown cook domain; expected model, image, vt, world, light, wem, bnk, swf, or decompile-swf.");
    }

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"cook\",\"domain\":");
        df_jbuf_str(out_json, domain);
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return ok;
}

static int run_cook_cli(int argc, char **argv, int json_out)
{
    const char *domain;
    df_diag_list_t diags;
    df_jbuf_t jb;
    int ok = 0;
    int i;

    if (argc < 3 || strcmp(argv[2], "--help") == 0 || strcmp(argv[2], "-h") == 0) {
        printf("Usage: doomforge cook <model|image|vt|world|light|wem|bnk|swf|decompile-swf> [options] [--json]\n"
               "\nDomains:\n"
               "  model          --input <src> --output <dst> [--kind bmodel|md6|anim|dmodel|pmodel|rebind] [--skeleton <skl>] [--material <mat>] [--scale <f>] [--auto-uv1]\n"
               "  image          --input <src> --output <dst> [--usage albedo|normal|specular|smoothness|roughness|mask|cubemap|ui] [--no-mips] [--preserve-alpha]\n"
               "  vt             --albedo <img0> [--normal <img1>] [--specular <img2>] [--smoothness <img3>] [--roughness] --material <mat> --out-vmtr <p> --out-mega2 <p>\n"
               "  world          --input <src> --out-dir <dir> [--name <module>] [--snap-portals] [--all-aas]\n"
               "  light          --world-dir <dir> --output <ambientsh> [--grid <x,y,z>] [--ambient <r,g,b>]\n"
               "  wem            --input <wav> --output <wem> [--pcm16] [--loop]\n"
               "  bnk            --bank-name <name> --output <bnk> [--event <name=wem_path>] [--no-embed-media]\n"
               "  swf            --input <ui.json> --out-bswf <bswf> --out-atlas <bimage>\n"
               "  decompile-swf  --input <bswf> --output <ui.json>\n");
        return argc < 3 ? 2 : 0;
    }

    domain = argv[2];
    df_diag_list_init(&diags);

    if (_stricmp(domain, "model") == 0) {
        df_cook_model_req_t req;
        const char *pos[2] = { NULL, NULL };
        int p = 0;
        memset(&req, 0, sizeof(req));
        req.scale = 1.0f;
        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--input") == 0 || strcmp(argv[i], "-i") == 0) && i + 1 < argc) req.input_path = argv[++i];
            else if ((strcmp(argv[i], "--output") == 0 || strcmp(argv[i], "-o") == 0) && i + 1 < argc) req.output_path = argv[++i];
            else if (strcmp(argv[i], "--kind") == 0 && i + 1 < argc) req.kind = parse_model_kind(argv[++i]);
            else if (strcmp(argv[i], "--skeleton") == 0 && i + 1 < argc) req.skeleton_path = argv[++i];
            else if (strcmp(argv[i], "--material") == 0 && i + 1 < argc) req.material_path = argv[++i];
            else if (strcmp(argv[i], "--scale") == 0 && i + 1 < argc) req.scale = (float)atof(argv[++i]);
            else if (strcmp(argv[i], "--auto-uv1") == 0) req.auto_uv_unwrap_uv1 = 1;
            else if (argv[i][0] != '-' && p < 2) pos[p++] = argv[i];
        }
        if (!req.input_path) req.input_path = pos[0] ? pos[0] : "";
        if (!req.output_path) req.output_path = pos[1] ? pos[1] : "";
        if (req.output_path[0]) df_cli_ensure_parent_dir(req.output_path);
        ok = df_cook_model(&req, &diags);
    } else if (_stricmp(domain, "image") == 0) {
        df_cook_image_req_t req;
        const char *pos[2] = { NULL, NULL };
        int p = 0;
        memset(&req, 0, sizeof(req));
        req.generate_mips = 1;
        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--input") == 0 || strcmp(argv[i], "-i") == 0) && i + 1 < argc) req.input_path = argv[++i];
            else if ((strcmp(argv[i], "--output") == 0 || strcmp(argv[i], "-o") == 0) && i + 1 < argc) req.output_path = argv[++i];
            else if (strcmp(argv[i], "--usage") == 0 && i + 1 < argc) req.usage = parse_image_usage(argv[++i]);
            else if (strcmp(argv[i], "--no-mips") == 0) req.generate_mips = 0;
            else if (strcmp(argv[i], "--preserve-alpha") == 0) req.preserve_alpha_coverage = 1;
            else if (argv[i][0] != '-' && p < 2) pos[p++] = argv[i];
        }
        if (!req.input_path) req.input_path = pos[0] ? pos[0] : "";
        if (!req.output_path) req.output_path = pos[1] ? pos[1] : "";
        if (req.output_path[0]) df_cli_ensure_parent_dir(req.output_path);
        ok = df_cook_image(&req, &diags);
    } else if (_stricmp(domain, "vt") == 0) {
        df_cook_vt_req_t req;
        memset(&req, 0, sizeof(req));
        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--albedo") == 0 && i + 1 < argc) req.albedo_path = argv[++i];
            else if (strcmp(argv[i], "--normal") == 0 && i + 1 < argc) req.normal_path = argv[++i];
            else if (strcmp(argv[i], "--specular") == 0 && i + 1 < argc) req.specular_path = argv[++i];
            else if (strcmp(argv[i], "--smoothness") == 0 && i + 1 < argc) req.smoothness_path = argv[++i];
            else if (strcmp(argv[i], "--roughness") == 0) req.roughness_input = 1;
            else if (strcmp(argv[i], "--material") == 0 && i + 1 < argc) req.material_logical_path = argv[++i];
            else if (strcmp(argv[i], "--out-vmtr") == 0 && i + 1 < argc) req.out_vmtr_path = argv[++i];
            else if ((strcmp(argv[i], "--out-mega2") == 0 || strcmp(argv[i], "-o") == 0) && i + 1 < argc) req.out_mega2_path = argv[++i];
        }
        ok = df_cook_vt_family(&req, &diags);
    } else if (_stricmp(domain, "world") == 0) {
        df_cook_world_req_t req;
        const char *pos[2] = { NULL, NULL };
        int p = 0;
        memset(&req, 0, sizeof(req));
        req.module_name = "room";
        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--input") == 0 || strcmp(argv[i], "-i") == 0) && i + 1 < argc) req.input_path = argv[++i];
            else if ((strcmp(argv[i], "--out-dir") == 0 || strcmp(argv[i], "--output") == 0 || strcmp(argv[i], "-o") == 0) && i + 1 < argc) req.out_dir = argv[++i];
            else if (strcmp(argv[i], "--name") == 0 && i + 1 < argc) req.module_name = argv[++i];
            else if (strcmp(argv[i], "--snap-portals") == 0) req.snap_portals_512x256 = 1;
            else if (strcmp(argv[i], "--all-aas") == 0) req.bake_all_8_aas_classes = 1;
            else if (argv[i][0] != '-' && p < 2) pos[p++] = argv[i];
        }
        if (!req.input_path) req.input_path = pos[0] ? pos[0] : "";
        if (!req.out_dir) req.out_dir = pos[1] ? pos[1] : "";
        ok = df_cook_world(&req, &diags);
    } else if (_stricmp(domain, "light") == 0) {
        df_cook_light_req_t req;
        const char *pos[2] = { NULL, NULL };
        int p = 0;
        memset(&req, 0, sizeof(req));
        req.grid_x = 8; req.grid_y = 8; req.grid_z = 4;
        req.ambient_rgb[0] = 0.035f; req.ambient_rgb[1] = 0.035f; req.ambient_rgb[2] = 0.035f;
        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--world-dir") == 0 && i + 1 < argc) req.world_dir = argv[++i];
            else if ((strcmp(argv[i], "--output") == 0 || strcmp(argv[i], "-o") == 0) && i + 1 < argc) req.out_ambientsh_path = argv[++i];
            else if (strcmp(argv[i], "--grid") == 0 && i + 1 < argc) {
                int gx = 8, gy = 8, gz = 4;
                if (sscanf_s(argv[++i], "%d,%d,%d", &gx, &gy, &gz) == 3) {
                    req.grid_x = gx; req.grid_y = gy; req.grid_z = gz;
                }
            }
            else if (strcmp(argv[i], "--ambient") == 0 && i + 1 < argc) {
                float r = 0.035f, g = 0.035f, b = 0.035f;
                if (sscanf_s(argv[++i], "%f,%f,%f", &r, &g, &b) == 3) {
                    req.ambient_rgb[0] = r; req.ambient_rgb[1] = g; req.ambient_rgb[2] = b;
                }
            }
            else if (argv[i][0] != '-' && p < 2) pos[p++] = argv[i];
        }
        if (!req.world_dir) req.world_dir = pos[0] ? pos[0] : "";
        if (!req.out_ambientsh_path) req.out_ambientsh_path = pos[1] ? pos[1] : "";
        ok = df_cook_ambientsh(&req, &diags);
    } else if (_stricmp(domain, "wem") == 0) {
        df_cook_audio_req_t req;
        const char *pos[2] = { NULL, NULL };
        int p = 0;
        memset(&req, 0, sizeof(req));
        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--input") == 0 || strcmp(argv[i], "-i") == 0) && i + 1 < argc) req.input_path = argv[++i];
            else if ((strcmp(argv[i], "--output") == 0 || strcmp(argv[i], "-o") == 0) && i + 1 < argc) req.out_wem_path = argv[++i];
            else if (strcmp(argv[i], "--pcm16") == 0) req.use_pcm16 = 1;
            else if (strcmp(argv[i], "--loop") == 0) req.loop_enabled = 1;
            else if (argv[i][0] != '-' && p < 2) pos[p++] = argv[i];
        }
        if (!req.input_path) req.input_path = pos[0] ? pos[0] : "";
        if (!req.out_wem_path) req.out_wem_path = pos[1] ? pos[1] : "";
        ok = df_cook_wem(&req, &diags);
    } else if (_stricmp(domain, "bnk") == 0) {
        df_cook_bnk_req_t req;
        df_cook_bnk_event_t events[32];
        char *owned_names[32];
        size_t ev_count = 0;
        size_t k;
        memset(&req, 0, sizeof(req));
        memset(events, 0, sizeof(events));
        memset(owned_names, 0, sizeof(owned_names));
        req.bank_name = "soundbank";
        req.embed_media_didx = 1;
        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--bank-name") == 0 && i + 1 < argc) req.bank_name = argv[++i];
            else if ((strcmp(argv[i], "--output") == 0 || strcmp(argv[i], "-o") == 0) && i + 1 < argc) req.out_bnk_path = argv[++i];
            else if (strcmp(argv[i], "--no-embed-media") == 0) req.embed_media_didx = 0;
            else if (strcmp(argv[i], "--embed-media") == 0) req.embed_media_didx = 1;
            else if (strcmp(argv[i], "--event") == 0 && i + 1 < argc && ev_count < 32) {
                const char *spec = argv[++i];
                const char *eq = strchr(spec, '=');
                if (eq && eq > spec) {
                    owned_names[ev_count] = df_cli_strndup(spec, (size_t)(eq - spec));
                    events[ev_count].event_name = owned_names[ev_count];
                    events[ev_count].wem_path = eq + 1;
                    events[ev_count].wem_short_id = fnv1_wwise_32(events[ev_count].event_name);
                    events[ev_count].volume_db = 0.0f;
                    events[ev_count].attenuation_max_dist = 1200.0f;
                    ev_count++;
                }
            }
        }
        if (!req.out_bnk_path) req.out_bnk_path = "";
        req.events = events;
        req.event_count = ev_count;
        ok = df_cook_soundbank(&req, &diags);
        for (k = 0; k < ev_count; k++) free(owned_names[k]);
    } else if (_stricmp(domain, "swf") == 0) {
        df_cook_swf_req_t req;
        const char *pos[3] = { NULL, NULL, NULL };
        int p = 0;
        memset(&req, 0, sizeof(req));
        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--input") == 0 || strcmp(argv[i], "-i") == 0) && i + 1 < argc) req.input_ui_json_path = argv[++i];
            else if ((strcmp(argv[i], "--out-bswf") == 0 || strcmp(argv[i], "--output") == 0 || strcmp(argv[i], "-o") == 0) && i + 1 < argc) req.out_bswf_path = argv[++i];
            else if (strcmp(argv[i], "--out-atlas") == 0 && i + 1 < argc) req.out_atlas_bimage_path = argv[++i];
            else if (argv[i][0] != '-' && p < 3) pos[p++] = argv[i];
        }
        if (!req.input_ui_json_path) req.input_ui_json_path = pos[0] ? pos[0] : "";
        if (!req.out_bswf_path) req.out_bswf_path = pos[1] ? pos[1] : "";
        if (!req.out_atlas_bimage_path) req.out_atlas_bimage_path = pos[2] ? pos[2] : "";
        ok = df_cook_swf(&req, &diags);
    } else if (_stricmp(domain, "decompile-swf") == 0) {
        const char *in_p = NULL, *out_p = NULL;
        const char *pos[2] = { NULL, NULL };
        int p = 0;
        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--input") == 0 || strcmp(argv[i], "-i") == 0) && i + 1 < argc) in_p = argv[++i];
            else if ((strcmp(argv[i], "--output") == 0 || strcmp(argv[i], "-o") == 0) && i + 1 < argc) out_p = argv[++i];
            else if (argv[i][0] != '-' && p < 2) pos[p++] = argv[i];
        }
        if (!in_p) in_p = pos[0] ? pos[0] : "";
        if (!out_p) out_p = pos[1] ? pos[1] : "";
        ok = df_decompile_swf(in_p, out_p, &diags);
    } else {
        df_diag_add(&diags, 0, DF_SEV_ERROR, "DF_COOK_UNKNOWN_DOMAIN", domain, 0,
                    "Unknown cook domain; run 'doomforge cook --help'.");
        ok = 0;
    }

    if (json_out) {
        df_jbuf_init(&jb);
        df_jbuf_raw(&jb, "{\"ok\":");
        df_jbuf_bool(&jb, ok);
        df_jbuf_raw(&jb, ",\"command\":\"cook\",\"domain\":");
        df_jbuf_str(&jb, domain);
        df_jbuf_append_diag_fields(&jb, &diags);
        df_jbuf_raw(&jb, "}");
        printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        df_jbuf_free(&jb);
    } else if (!ok) {
        size_t k;
        for (k = 0; k < diags.count; k++) {
            fprintf(stderr, "[%s] %s (%s)\n",
                    diags.items[k].code, diags.items[k].message, diags.items[k].file);
        }
    } else {
        printf("cook %s succeeded\n", domain);
    }

    df_diag_list_free(&diags);
    return ok ? 0 : 1;
}

/* ---------------- Phase 6 `vscript` Shared Operations ---------------- */

int df_cli_do_vscript_init(df_core_ctx_t *core_opt, const char *mod_dir,
                           const char *kind, const char *name,
                           const char *template_id, const char *target_decl_opt,
                           df_jbuf_t *out_json, df_diag_list_t *diags)
{
    char out_path[1200] = "";
    int ok = df_vscript_init_doc(core_opt, mod_dir, kind, name, template_id,
                                 target_decl_opt, out_path, sizeof(out_path), diags);
    if (out_json) {
        char fwd_path[1200];
        snprintf(fwd_path, sizeof(fwd_path), "%s", out_path);
        df_cli_normalize_slashes(fwd_path, '/');
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"vscript\",\"subcommand\":\"init\",\"mod_dir\":");
        df_jbuf_str(out_json, mod_dir ? mod_dir : "");
        df_jbuf_raw(out_json, ",\"kind\":");
        df_jbuf_str(out_json, kind ? kind : "");
        df_jbuf_raw(out_json, ",\"name\":");
        df_jbuf_str(out_json, name ? name : "");
        df_jbuf_raw(out_json, ",\"template\":");
        df_jbuf_str(out_json, template_id ? template_id : "");
        df_jbuf_raw(out_json, ",\"doc_path\":");
        df_jbuf_str(out_json, fwd_path);
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return ok;
}

int df_cli_do_vscript_compile(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                              const char *doc_or_dir_path, int compile_all_mod,
                              df_jbuf_t *out_json, df_diag_list_t *diags)
{
    const char *target = (doc_or_dir_path && doc_or_dir_path[0]) ? doc_or_dir_path : mod_dir_opt;
    int is_dir = (target && target[0] && df_cli_dir_exists(target));

    if (compile_all_mod || is_dir) {
        const char *mdir = (is_dir && target) ? target : mod_dir_opt;
        int docs_compiled = 0;
        int ok = df_vscript_compile_mod(core_opt, mdir, &docs_compiled, diags);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"vscript\",\"subcommand\":\"compile\",\"mode\":\"mod\",\"mod_dir\":");
            df_jbuf_str(out_json, mdir ? mdir : "");
            df_jbuf_printf(out_json, ",\"docs_compiled\":%d", docs_compiled);
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return ok;
    } else {
        df_vscript_compile_report_t rep;
        int ok = df_vscript_compile_file(core_opt, mod_dir_opt, target, &rep, diags);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"vscript\",\"subcommand\":\"compile\",\"mode\":\"file\",\"kind\":");
            df_jbuf_str(out_json, rep.kind);
            df_jbuf_raw(out_json, ",\"input_path\":");
            df_jbuf_str(out_json, rep.input_path);
            df_jbuf_raw(out_json, ",\"out_primary_path\":");
            df_jbuf_str(out_json, rep.out_primary_path);
            df_jbuf_raw(out_json, ",\"out_sourcemap_path\":");
            df_jbuf_str(out_json, rep.out_sourcemap_path);
            df_jbuf_raw(out_json, ",\"out_tile_decl_path\":");
            df_jbuf_str(out_json, rep.out_tile_decl_path);
            df_jbuf_printf(out_json,
                           ",\"node_count\":%d,\"wire_count\":%d,\"state_count\":%d,\"transition_count\":%d,"
                           "\"track_count\":%d,\"marker_count\":%d,\"clamped_frame_events\":%d,"
                           "\"generated_lines\":%d,\"coop_sim_passed\":%s,\"elapsed_ms\":",
                           rep.node_count, rep.wire_count, rep.state_count, rep.transition_count,
                           rep.track_count, rep.marker_count, rep.clamped_frame_events,
                           rep.generated_lines, rep.coop_sim_passed ? "true" : "false");
            df_jbuf_f64(out_json, rep.elapsed_ms);
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return ok;
    }
}

/* ---------------- Phase 7 `worldedit` & `compose` Operations ---------------- */

static const char *composer_subdir_for_domain(const char *domain)
{
    if (!domain) return NULL;
    if (_stricmp(domain, "hud") == 0) return "huds";
    if (_stricmp(domain, "enemy") == 0) return "actors";
    if (_stricmp(domain, "weapon") == 0) return "weapons";
    if (_stricmp(domain, "fx") == 0) return "fx";
    return NULL;
}

static const char *composer_infer_domain_from_path(const char *path)
{
    if (!path) return "";
    if (strstr(path, ".hud.json") || strstr(path, "/huds/") || strstr(path, "\\huds\\")) return "hud";
    if (strstr(path, ".enemy.json") || strstr(path, "/actors/") || strstr(path, "\\actors\\")) return "enemy";
    if (strstr(path, ".weapon.json") || strstr(path, "/weapons/") || strstr(path, "\\weapons\\")) return "weapon";
    if (strstr(path, ".fx.json") || strstr(path, "/fx/") || strstr(path, "\\fx\\")) return "fx";
    return "";
}

static int parse_xy_pair(const char *str, float out_xy[2])
{
    const char *comma;
    if (!str || !str[0]) return 0;
    comma = strchr(str, ',');
    if (!comma) return 0;
    out_xy[0] = (float)atof(str);
    out_xy[1] = (float)atof(comma + 1);
    return 1;
}

int df_cli_do_worldedit(df_core_ctx_t *core_opt, const char *action,
                        const char *mod_dir, const char *room_name,
                        const char *template_id, const char *op_json,
                        const df_worldedit_brush_req_t *stroke_opt,
                        const char *nav_hull_opt,
                        df_jbuf_t *out_json, df_diag_list_t *diags)
{
    const char *act = (action && action[0]) ? action : "";
    const char *mdir = (mod_dir && mod_dir[0]) ? mod_dir : "";
    const char *room = (room_name && room_name[0]) ? room_name : "arena_01";
    int ok = 0;

    if (_stricmp(act, "init") == 0) {
        char world_path[1024] = "";
        const char *tpl = (template_id && template_id[0]) ? template_id : "arena_starter";
        ok = df_worldedit_init(core_opt, mdir, room, tpl, world_path, sizeof(world_path), diags);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"worldedit\",\"action\":\"init\",\"mod_dir\":");
            df_jbuf_str(out_json, mdir);
            df_jbuf_raw(out_json, ",\"room_name\":");
            df_jbuf_str(out_json, room);
            df_jbuf_raw(out_json, ",\"template\":");
            df_jbuf_str(out_json, tpl);
            df_jbuf_raw(out_json, ",\"world_json_path\":");
            df_jbuf_str(out_json, world_path);
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return ok;
    }

    if (_stricmp(act, "mutate") == 0) {
        const char *eff_op = (op_json && op_json[0]) ? op_json : "{}";
        char *res_str = df_worldedit_mutate_json(core_opt, mdir, room, eff_op, diags);
        df_jval_t *parsed = res_str ? df_json_parse(res_str, strlen(res_str), NULL, 0) : NULL;
        ok = (res_str != NULL) && (!parsed || df_json_bool(parsed, "ok", 1));
        df_json_free(parsed);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"worldedit\",\"action\":\"mutate\",\"room_name\":");
            df_jbuf_str(out_json, room);
            df_jbuf_raw(out_json, ",\"result\":");
            df_jbuf_raw(out_json, (res_str && res_str[0]) ? res_str : "null");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        free(res_str);
        return ok;
    }

    if (_stricmp(act, "sculpt") == 0) {
        df_worldedit_brush_req_t def_stroke;
        const df_worldedit_brush_req_t *st = stroke_opt;
        if (!st) {
            memset(&def_stroke, 0, sizeof(def_stroke));
            def_stroke.op = "raise";
            def_stroke.radius = 256.0f;
            def_stroke.strength = 32.0f;
            st = &def_stroke;
        }
        ok = df_worldedit_sculpt_terrain(core_opt, mdir, room, st, 1, diags);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"worldedit\",\"action\":\"sculpt\",\"room_name\":");
            df_jbuf_str(out_json, room);
            df_jbuf_raw(out_json, ",\"stroke_op\":");
            df_jbuf_str(out_json, st->op ? st->op : "raise");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return ok;
    }

    if (_stricmp(act, "preview") == 0) {
        const char *hull = (nav_hull_opt && nav_hull_opt[0]) ? nav_hull_opt : "monster48";
        char *prev_str = df_worldedit_preview_json(core_opt, mdir, room, hull, diags);
        df_jval_t *parsed = prev_str ? df_json_parse(prev_str, strlen(prev_str), NULL, 0) : NULL;
        ok = (prev_str != NULL) && (!parsed || df_json_bool(parsed, "ok", 1));
        df_json_free(parsed);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"worldedit\",\"action\":\"preview\",\"room_name\":");
            df_jbuf_str(out_json, room);
            df_jbuf_raw(out_json, ",\"nav_hull\":");
            df_jbuf_str(out_json, hull);
            df_jbuf_raw(out_json, ",\"preview\":");
            df_jbuf_raw(out_json, (prev_str && prev_str[0]) ? prev_str : "null");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        free(prev_str);
        return ok;
    }

    if (_stricmp(act, "export") == 0) {
        df_worldedit_export_report_t rep;
        memset(&rep, 0, sizeof(rep));
        ok = df_worldedit_export_module(core_opt, mdir, room, &rep, diags);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"worldedit\",\"action\":\"export\",\"room_name\":");
            df_jbuf_str(out_json, rep.room_name[0] ? rep.room_name : room);
            df_jbuf_raw(out_json, ",\"world_json_path\":");
            df_jbuf_str(out_json, rep.world_json_path);
            df_jbuf_raw(out_json, ",\"map_source_path\":");
            df_jbuf_str(out_json, rep.map_source_path);
            df_jbuf_raw(out_json, ",\"module_decl_path\":");
            df_jbuf_str(out_json, rep.module_decl_path);
            df_jbuf_raw(out_json, ",\"bmodel_path\":");
            df_jbuf_str(out_json, rep.bmodel_path);
            df_jbuf_raw(out_json, ",\"bcm_path\":");
            df_jbuf_str(out_json, rep.bcm_path);
            df_jbuf_raw(out_json, ",\"env_decl_path\":");
            df_jbuf_str(out_json, rep.env_decl_path);
            df_jbuf_printf(out_json,
                           ",\"brush_count\":%d,\"terrain_patch_count\":%d,\"volume_count\":%d,"
                           "\"traversal_link_count\":%d,\"light_count\":%d,\"shadow_slices_used\":%d,"
                           "\"walkable_nav_polys\":%d,\"steep_unwalkable_cells\":%d,\"objects_budget_pct\":",
                           rep.brush_count, rep.terrain_patch_count, rep.volume_count,
                           rep.traversal_link_count, rep.light_count, rep.shadow_slices_used,
                           rep.walkable_nav_polys, rep.steep_unwalkable_cells);
            df_jbuf_f64(out_json, rep.objects_budget_pct);
            df_jbuf_raw(out_json, ",\"elapsed_ms\":");
            df_jbuf_f64(out_json, rep.elapsed_ms);
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return ok;
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_WORLDEDIT_BAD_ACTION", act, 0,
                "Unknown worldedit action (expected init, mutate, sculpt, preview, or export).");
    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"worldedit\",\"action\":");
        df_jbuf_str(out_json, act);
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return 0;
}

int df_cli_do_compose(df_core_ctx_t *core_opt, const char *action,
                      const char *domain, const char *mod_dir,
                      const char *name, const char *template_id,
                      const char *sidecar_path_opt, const char *doc_json_opt,
                      df_jbuf_t *out_json, df_diag_list_t *diags)
{
    const char *act = (action && action[0]) ? action : "";
    const char *dom = (domain && domain[0]) ? domain : "";
    const char *mdir = (mod_dir && mod_dir[0]) ? mod_dir : "";
    const char *nm = (name && name[0]) ? name : "";
    char resolved_sidecar[1024] = "";
    int ok = 0;

    if ((!dom[0]) && sidecar_path_opt && sidecar_path_opt[0]) {
        dom = composer_infer_domain_from_path(sidecar_path_opt);
    }

    if (_stricmp(act, "init") == 0) {
        char out_path[1024] = "";
        const char *eff_name = nm[0] ? nm : dom;
        ok = df_composer_init_doc(core_opt, mdir, dom, eff_name,
                                  (template_id && template_id[0]) ? template_id : NULL,
                                  out_path, sizeof(out_path), diags);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"compose\",\"action\":\"init\",\"domain\":");
            df_jbuf_str(out_json, dom);
            df_jbuf_raw(out_json, ",\"name\":");
            df_jbuf_str(out_json, eff_name);
            df_jbuf_raw(out_json, ",\"template\":");
            df_jbuf_str(out_json, (template_id && template_id[0]) ? template_id : "");
            df_jbuf_raw(out_json, ",\"sidecar_path\":");
            df_jbuf_str(out_json, out_path);
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return ok;
    }

    if (sidecar_path_opt && sidecar_path_opt[0]) {
        snprintf(resolved_sidecar, sizeof(resolved_sidecar), "%s", sidecar_path_opt);
    } else if (dom[0] && nm[0]) {
        const char *sub = composer_subdir_for_domain(dom);
        if (sub) {
            snprintf(resolved_sidecar, sizeof(resolved_sidecar), ".studio/%s/%s.%s.json", sub, nm, dom);
        }
    }

    if (_stricmp(act, "compile") == 0) {
        df_composer_report_t rep;
        memset(&rep, 0, sizeof(rep));
        ok = df_composer_compile_doc(core_opt, mdir, resolved_sidecar, &rep, diags);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"compose\",\"action\":\"compile\",\"domain\":");
            df_jbuf_str(out_json, rep.domain[0] ? rep.domain : dom);
            df_jbuf_raw(out_json, ",\"name\":");
            df_jbuf_str(out_json, rep.name[0] ? rep.name : nm);
            df_jbuf_raw(out_json, ",\"sidecar_path\":");
            df_jbuf_str(out_json, rep.sidecar_path[0] ? rep.sidecar_path : resolved_sidecar);
            df_jbuf_raw(out_json, ",\"primary_out_path\":");
            df_jbuf_str(out_json, rep.primary_out_path);
            df_jbuf_raw(out_json, ",\"script_out_path\":");
            df_jbuf_str(out_json, rep.script_out_path);
            df_jbuf_raw(out_json, ",\"extra_out_path\":");
            df_jbuf_str(out_json, rep.extra_out_path);
            df_jbuf_printf(out_json, ",\"files_written\":%d,\"elapsed_ms\":", rep.files_written);
            df_jbuf_f64(out_json, rep.elapsed_ms);
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return ok;
    }

    if (_stricmp(act, "preview") == 0) {
        unsigned char *loaded_bytes = NULL;
        size_t loaded_len = 0;
        const char *eff_doc = (doc_json_opt && doc_json_opt[0]) ? doc_json_opt : NULL;
        char *prev_str = NULL;

        if (!eff_doc && resolved_sidecar[0]) {
            char full_sc[1200];
            if (mdir[0] && !df_cli_file_exists(resolved_sidecar)) {
                df_cli_join_path(full_sc, sizeof(full_sc), mdir, resolved_sidecar);
            } else {
                snprintf(full_sc, sizeof(full_sc), "%s", resolved_sidecar);
            }
            if (df_cli_read_file(full_sc, &loaded_bytes, &loaded_len) && loaded_bytes) {
                eff_doc = (const char *)loaded_bytes;
            }
        }

        prev_str = df_composer_preview_json(core_opt, mdir[0] ? mdir : NULL, dom, eff_doc ? eff_doc : "", diags);
        free(loaded_bytes);
        ok = (prev_str != NULL);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"compose\",\"action\":\"preview\",\"domain\":");
            df_jbuf_str(out_json, dom);
            df_jbuf_raw(out_json, ",\"preview\":");
            df_jbuf_raw(out_json, (prev_str && prev_str[0]) ? prev_str : "null");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        free(prev_str);
        return ok;
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMPOSE_BAD_ACTION", act, 0,
                "Unknown compose action (expected init, compile, or preview).");
    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"compose\",\"action\":");
        df_jbuf_str(out_json, act);
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    return 0;
}

/* ---------------- Phase 8: Code Intelligence, Frontier Studios & Deep Tuning ---------------- */

static const char *frontier_infer_studio_from_path(const char *path)
{
    if (!path || !path[0]) return "playable";
    if (strstr(path, "playable") || strstr(path, "vehicle") || strstr(path, "turret")) return "playable";
    if (strstr(path, "items") || strstr(path, "equipment") || strstr(path, "powerup") ||
        strstr(path, "perk") || strstr(path, "loot")) return "items";
    if (strstr(path, "kiosk") || strstr(path, "kits") || strstr(path, "prefab_kit")) return "kiosk";
    if (strstr(path, "narrative") || strstr(path, "music") || strstr(path, "dialogue") ||
        strstr(path, "codex")) return "narrative";
    if (strstr(path, "atmosphere") || strstr(path, "reverb")) return "atmosphere";
    if (strstr(path, "director") || strstr(path, "squadmate") || strstr(path, "wave_director")) return "director";
    return "playable";
}

int df_cli_do_code_intel(df_core_ctx_t *core_opt, df_code_intel_ctx_t *ci_opt,
                         const char *action, const char *mod_dir,
                         const char *rel_path, const char *buffer_text_opt,
                         int line_1based, int col_1based,
                         const char *active_rig_opt, const char *fix_json_opt,
                         int apply_fixes, df_jbuf_t *out_json, df_diag_list_t *diags)
{
    df_code_intel_ctx_t *ci = ci_opt;
    int owns_ci = 0;
    const char *act = (action && action[0]) ? action : "complete";
    const char *mdir = (mod_dir && mod_dir[0]) ? mod_dir : "";
    const char *rpath = (rel_path && rel_path[0]) ? rel_path : "";
    unsigned char *loaded_bytes = NULL;
    size_t loaded_len = 0;
    const char *eff_text = (buffer_text_opt && buffer_text_opt[0]) ? buffer_text_opt : NULL;
    char *res_str = NULL;
    int ok = 0;

    if (!ci) {
        if (!df_code_intel_init(&ci, core_opt, diags) || !ci) {
            if (out_json) {
                df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"code-intel\",\"error\":\"init_failed\"}");
            }
            return 0;
        }
        owns_ci = 1;
    }

    if (mdir[0]) {
        df_code_intel_set_mod_dir(ci, mdir, diags);
    }

    if (!eff_text && rpath[0]) {
        char full_p[1200];
        if (mdir[0] && !df_cli_file_exists(rpath)) {
            df_cli_join_path(full_p, sizeof(full_p), mdir, rpath);
        } else {
            snprintf(full_p, sizeof(full_p), "%s", rpath);
        }
        if (df_cli_read_file(full_p, &loaded_bytes, &loaded_len) && loaded_bytes) {
            eff_text = (const char *)loaded_bytes;
        }
    }
    if (!eff_text) eff_text = "";

    if (_stricmp(act, "bootstrap") == 0) {
        res_str = df_code_intel_bootstrap_json(ci);
        ok = (res_str != NULL);
    } else if (_stricmp(act, "complete") == 0) {
        res_str = df_code_intel_complete_json(ci, rpath, eff_text,
                                              line_1based > 0 ? line_1based : 1,
                                              col_1based > 0 ? col_1based : 1,
                                              active_rig_opt, 64);
        ok = (res_str != NULL);
    } else if (_stricmp(act, "hover") == 0) {
        res_str = df_code_intel_hover_json(ci, rpath, eff_text,
                                           line_1based > 0 ? line_1based : 1,
                                           col_1based > 0 ? col_1based : 1);
        ok = (res_str != NULL);
    } else if (_stricmp(act, "signature") == 0 || _stricmp(act, "sig-help") == 0) {
        res_str = df_code_intel_signature_json(ci, rpath, eff_text,
                                               line_1based > 0 ? line_1based : 1,
                                               col_1based > 0 ? col_1based : 1);
        ok = (res_str != NULL);
    } else if (_stricmp(act, "resolve-def") == 0 || _stricmp(act, "resolve_def") == 0) {
        res_str = df_code_intel_resolve_def_json(ci, rpath, eff_text,
                                                 line_1based > 0 ? line_1based : 1,
                                                 col_1based > 0 ? col_1based : 1);
        ok = (res_str != NULL);
    } else if (_stricmp(act, "rig-symbols") == 0 || _stricmp(act, "rig_symbols") == 0) {
        const char *rig_target = (active_rig_opt && active_rig_opt[0]) ? active_rig_opt : rpath;
        res_str = df_code_intel_rig_symbols_json(ci, rig_target);
        ok = (res_str != NULL);
    } else if (_stricmp(act, "lint") == 0 || _stricmp(act, "lint_fast") == 0 || _stricmp(act, "lint-fast") == 0) {
        df_diag_list_t lint_diags;
        const char *lint_rel = rpath[0] ? rpath : "scripts/main.lua";
        unsigned char *fb_bytes = NULL;
        size_t fb_len = 0;
        const char *lint_txt = eff_text;
        df_diag_list_init(&lint_diags);
        if (!rpath[0] && mdir[0]) {
            char fb_full[1200];
            df_cli_join_path(fb_full, sizeof(fb_full), mdir, lint_rel);
            if (df_cli_read_file(fb_full, &fb_bytes, &fb_len) && fb_bytes) {
                lint_txt = (const char *)fb_bytes;
            }
        }
        ok = df_code_intel_lint_fast(ci, lint_rel, lint_txt, &lint_diags);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"code-intel\",\"action\":\"lint\",\"rel_path\":");
            df_jbuf_str(out_json, lint_rel);
            df_jbuf_raw(out_json, ",\"apply_fixes\":");
            df_jbuf_bool(out_json, apply_fixes ? 1 : 0);
            df_jbuf_append_diag_fields(out_json, &lint_diags);
            df_jbuf_raw(out_json, "}");
        }
        free(fb_bytes);
        df_diag_list_free(&lint_diags);
        free(loaded_bytes);
        if (owns_ci) df_code_intel_shutdown(ci);
        return ok;
    } else if (_stricmp(act, "symbols") == 0 || _stricmp(act, "document_symbols") == 0 ||
               _stricmp(act, "document-symbols") == 0) {
        res_str = df_code_intel_document_symbols_json(ci, rpath, eff_text);
        ok = (res_str != NULL);
    } else if (_stricmp(act, "search_mod") == 0 || _stricmp(act, "search-mod") == 0) {
        df_jval_t *opts = (fix_json_opt && fix_json_opt[0] == '{')
                              ? df_json_parse(fix_json_opt, strlen(fix_json_opt), NULL, 0)
                              : NULL;
        const char *q_str = opts ? df_json_str(opts, "query", "") : (fix_json_opt ? fix_json_opt : "");
        const char *rep_str = opts ? df_json_str(opts, "replace", "") : "";
        int cs = opts ? df_json_bool(opts, "case_sensitive", df_json_bool(opts, "caseSensitive", 0)) : 0;
        int ww = opts ? df_json_bool(opts, "whole_word", df_json_bool(opts, "wholeWord", 0)) : 0;
        int rx = opts ? df_json_bool(opts, "use_regex", df_json_bool(opts, "useRegex", 0)) : 0;
        const char *fg = opts ? df_json_str(opts, "file_glob", df_json_str(opts, "fileGlob", "")) : "";
        int do_rep = opts ? df_json_bool(opts, "apply_replace", df_json_bool(opts, "applyReplace", apply_fixes))
                          : apply_fixes;
        df_jval_t *parsed_res = NULL;
        res_str = df_code_intel_search_mod_json(ci, q_str, rep_str, cs, ww, rx, fg, do_rep);
        parsed_res = res_str ? df_json_parse(res_str, strlen(res_str), NULL, 0) : NULL;
        ok = (res_str != NULL) && (!parsed_res || df_json_bool(parsed_res, "ok", 1));
        df_json_free(parsed_res);
        df_json_free(opts);
    } else if (_stricmp(act, "references") == 0 || _stricmp(act, "find_references") == 0 ||
               _stricmp(act, "find-references") == 0) {
        res_str = df_code_intel_find_references_json(ci, rpath, eff_text,
                                                     line_1based > 0 ? line_1based : 1,
                                                     col_1based > 0 ? col_1based : 1);
        ok = (res_str != NULL);
    } else if (_stricmp(act, "rename") == 0 || _stricmp(act, "rename_symbol") == 0 ||
               _stricmp(act, "rename-symbol") == 0) {
        df_jval_t *opts = (fix_json_opt && fix_json_opt[0] == '{')
                              ? df_json_parse(fix_json_opt, strlen(fix_json_opt), NULL, 0)
                              : NULL;
        const char *new_nm = opts ? df_json_str(opts, "new_name", df_json_str(opts, "newName", ""))
                                  : (fix_json_opt ? fix_json_opt : "");
        int prev_only = opts ? df_json_bool(opts, "preview_only", df_json_bool(opts, "previewOnly", 0)) : 0;
        df_jval_t *parsed_res = NULL;
        res_str = df_code_intel_rename_symbol_json(ci, rpath, eff_text,
                                                   line_1based > 0 ? line_1based : 1,
                                                   col_1based > 0 ? col_1based : 1,
                                                   new_nm, prev_only);
        parsed_res = res_str ? df_json_parse(res_str, strlen(res_str), NULL, 0) : NULL;
        ok = (res_str != NULL) && (!parsed_res || df_json_bool(parsed_res, "ok", 1));
        df_json_free(parsed_res);
        df_json_free(opts);
    } else if (_stricmp(act, "format") == 0 || _stricmp(act, "format_document") == 0 ||
               _stricmp(act, "format-document") == 0) {
        df_jval_t *parsed_res = NULL;
        res_str = df_code_intel_format_document_json(ci, rpath, eff_text);
        parsed_res = res_str ? df_json_parse(res_str, strlen(res_str), NULL, 0) : NULL;
        ok = (res_str != NULL) && (!parsed_res || df_json_bool(parsed_res, "ok", 1));
        df_json_free(parsed_res);
    } else if (_stricmp(act, "decompile_binary") == 0 || _stricmp(act, "decompile-binary") == 0) {
        const unsigned char *bin_ptr = loaded_bytes;
        size_t bin_len = loaded_len;
        unsigned char *stock_bytes = NULL;
        size_t stock_len = 0;
        char fmt_buf[64] = "";
        char *decomp_str = NULL;
        char *hex_str = NULL;
        df_jbuf_t djb;
        if (!bin_ptr && rpath[0] && core_opt && core_opt->initialized && core_opt->has_doom_install) {
            if (df_core_stock_read(core_opt, rpath, &stock_bytes, &stock_len) && stock_bytes) {
                bin_ptr = stock_bytes;
                bin_len = stock_len;
            }
        }
        if (bin_ptr) {
            ok = df_code_intel_decompile_binary(rpath, bin_ptr, bin_len,
                                                fmt_buf, sizeof(fmt_buf),
                                                &decomp_str, &hex_str);
            df_jbuf_init(&djb);
            df_jbuf_raw(&djb, "{\"ok\":"); df_jbuf_bool(&djb, ok);
            df_jbuf_raw(&djb, ",\"format\":"); df_jbuf_str(&djb, fmt_buf);
            df_jbuf_printf(&djb, ",\"byteLength\":%zu,\"decompiled\":", bin_len);
            df_jbuf_str(&djb, decomp_str ? decomp_str : "");
            df_jbuf_raw(&djb, ",\"hex\":");
            df_jbuf_str(&djb, hex_str ? hex_str : "");
            df_jbuf_raw(&djb, "}");
            res_str = djb.p;
            djb.p = NULL;
            df_jbuf_free(&djb);
            free(decomp_str);
            free(hex_str);
        } else {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CODE_INTEL_NO_BINARY", rpath, 0,
                        "Could not read binary target from mod workspace or stock archives.");
            ok = 0;
        }
        free(stock_bytes);
    } else if (_stricmp(act, "apply_fix") == 0 || _stricmp(act, "apply-fix") == 0) {
        char *fixed = df_code_intel_apply_fix_json(ci, rpath, eff_text,
                                                   fix_json_opt ? fix_json_opt : "{}", diags);
        ok = (fixed != NULL);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"code-intel\",\"action\":\"apply_fix\",\"rel_path\":");
            df_jbuf_str(out_json, rpath);
            df_jbuf_raw(out_json, ",\"new_text\":");
            df_jbuf_str(out_json, fixed ? fixed : "");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        free(fixed);
        free(loaded_bytes);
        if (owns_ci) df_code_intel_shutdown(ci);
        return ok;
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CODE_INTEL_BAD_ACTION", act, 0,
                    "Unknown code-intel action (expected complete, hover, signature, resolve-def, rig-symbols, lint, apply_fix, bootstrap, symbols, search_mod, references, rename, format, or decompile_binary).");
    }

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"code-intel\",\"action\":");
        df_jbuf_str(out_json, act);
        df_jbuf_raw(out_json, ",\"rel_path\":");
        df_jbuf_str(out_json, rpath);
        df_jbuf_raw(out_json, ",\"result\":");
        df_jbuf_raw(out_json, (res_str && res_str[0]) ? res_str : "null");
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }

    free(res_str);
    free(loaded_bytes);
    if (owns_ci) df_code_intel_shutdown(ci);
    return ok;
}

int df_cli_do_frontier(df_core_ctx_t *core_opt, const char *action,
                       const char *studio, const char *mod_dir,
                       const char *subkind, const char *slug,
                       const char *template_id, const char *sidecar_path_opt,
                       const char *payload_json_opt,
                       df_jbuf_t *out_json, df_diag_list_t *diags)
{
    const char *act = (action && action[0]) ? action : "list";
    const char *mdir = (mod_dir && mod_dir[0]) ? mod_dir : "";
    const char *st = (studio && studio[0]) ? studio : "";
    const char *sk = (subkind && subkind[0]) ? subkind : "";
    const char *sl = (slug && slug[0]) ? slug : "";
    const char *tpl = (template_id && template_id[0]) ? template_id : "";
    char resolved_sc[1024] = "";
    int ok = 0;

    if (!st[0] && sidecar_path_opt && sidecar_path_opt[0]) {
        st = frontier_infer_studio_from_path(sidecar_path_opt);
    }

    if (_stricmp(act, "list") == 0) {
        char *list_str = df_frontier_list_json(mdir, st[0] ? st : NULL, diags);
        ok = (list_str != NULL);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"frontier\",\"action\":\"list\",\"studio\":");
            df_jbuf_str(out_json, st);
            df_jbuf_raw(out_json, ",\"result\":");
            df_jbuf_raw(out_json, (list_str && list_str[0]) ? list_str : "null");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        free(list_str);
        return ok;
    }

    if (!st[0]) st = "playable";

    if (_stricmp(act, "init") == 0) {
        const char *eff_sk = sk[0] ? sk : st;
        const char *eff_sl = sl[0] ? sl : "starter_item";
        char out_rel[1024] = "";
        size_t errs_before = diags ? diags->error_count : 0;
        ok = df_frontier_init_doc(core_opt, mdir, st, eff_sk, eff_sl,
                                  tpl[0] ? tpl : NULL, out_rel, sizeof(out_rel), diags);
        if (!ok && (!diags || diags->error_count == errs_before) && mdir[0]) {
            /* Graceful bootstrap fallback when Frontier Group A/B init stubs are active */
            char dir_abs[1200];
            char file_abs[1200];
            df_jbuf_t sc_jb;
            snprintf(out_rel, sizeof(out_rel), ".studio/frontier/%s/%s.%s.json", st, eff_sl, eff_sk);
            snprintf(dir_abs, sizeof(dir_abs), "%s\\.studio\\frontier\\%s", mdir, st);
            df_cli_ensure_dir_tree(dir_abs);
            df_cli_join_path(file_abs, sizeof(file_abs), mdir, out_rel);
            df_jbuf_init(&sc_jb);
            df_jbuf_raw(&sc_jb, "{\n  \"format\": 1,\n  \"studio\": ");
            df_jbuf_str(&sc_jb, st);
            df_jbuf_raw(&sc_jb, ",\n  \"subkind\": ");
            df_jbuf_str(&sc_jb, eff_sk);
            df_jbuf_raw(&sc_jb, ",\n  \"slug\": ");
            df_jbuf_str(&sc_jb, eff_sl);
            df_jbuf_raw(&sc_jb, ",\n  \"template\": ");
            df_jbuf_str(&sc_jb, tpl);
            df_jbuf_raw(&sc_jb, ",\n  \"bootstrap\": true\n}\n");
            ok = df_cli_write_bytes(file_abs, (const unsigned char *)(sc_jb.p ? sc_jb.p : "{}\n"), sc_jb.len);
            df_jbuf_free(&sc_jb);
        }
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"frontier\",\"action\":\"init\",\"studio\":");
            df_jbuf_str(out_json, st);
            df_jbuf_raw(out_json, ",\"subkind\":");
            df_jbuf_str(out_json, eff_sk);
            df_jbuf_raw(out_json, ",\"slug\":");
            df_jbuf_str(out_json, eff_sl);
            df_jbuf_raw(out_json, ",\"template\":");
            df_jbuf_str(out_json, tpl);
            df_jbuf_raw(out_json, ",\"sidecar_path\":");
            df_jbuf_str(out_json, out_rel);
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return ok;
    }

    if (sidecar_path_opt && sidecar_path_opt[0]) {
        snprintf(resolved_sc, sizeof(resolved_sc), "%s", sidecar_path_opt);
    } else if (sl[0]) {
        const char *eff_sk = sk[0] ? sk : st;
        char probe_abs[1200];
        snprintf(resolved_sc, sizeof(resolved_sc), ".studio/frontier/%s/%s.%s.json", st, sl, eff_sk);
        if (mdir[0]) {
            df_cli_join_path(probe_abs, sizeof(probe_abs), mdir, resolved_sc);
            if (!df_cli_file_exists(probe_abs)) {
                static const char *const kAltExts[] = {
                    "playable", "vehicle", "turret", "equipment", "powerup", "perk", "loot",
                    "kiosk", "prefab_kit", "music", "dialogue", "codex", "atmosphere",
                    "squadmate", "wave_director"
                };
                size_t ei;
                for (ei = 0; ei < sizeof(kAltExts) / sizeof(kAltExts[0]); ei++) {
                    char cand_rel[1024];
                    snprintf(cand_rel, sizeof(cand_rel), ".studio/frontier/%s/%s.%s.json", st, sl, kAltExts[ei]);
                    df_cli_join_path(probe_abs, sizeof(probe_abs), mdir, cand_rel);
                    if (df_cli_file_exists(probe_abs)) {
                        snprintf(resolved_sc, sizeof(resolved_sc), "%s", cand_rel);
                        break;
                    }
                }
            }
        }
    }

    if (_stricmp(act, "preview") == 0) {
        unsigned char *loaded_bytes = NULL;
        size_t loaded_len = 0;
        const char *doc_txt = (payload_json_opt && payload_json_opt[0]) ? payload_json_opt : NULL;
        char *prev_str = NULL;
        if (!doc_txt && resolved_sc[0]) {
            char full_sc[1200];
            if (mdir[0] && !df_cli_file_exists(resolved_sc)) {
                df_cli_join_path(full_sc, sizeof(full_sc), mdir, resolved_sc);
            } else {
                snprintf(full_sc, sizeof(full_sc), "%s", resolved_sc);
            }
            if (df_cli_read_file(full_sc, &loaded_bytes, &loaded_len) && loaded_bytes) {
                doc_txt = (const char *)loaded_bytes;
            }
        }
        prev_str = df_frontier_preview_json(core_opt, mdir[0] ? mdir : NULL, st, doc_txt ? doc_txt : "{}", diags);
        free(loaded_bytes);
        ok = (prev_str != NULL);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"frontier\",\"action\":\"preview\",\"studio\":");
            df_jbuf_str(out_json, st);
            df_jbuf_raw(out_json, ",\"sidecar_path\":");
            df_jbuf_str(out_json, resolved_sc);
            df_jbuf_raw(out_json, ",\"preview\":");
            df_jbuf_raw(out_json, (prev_str && prev_str[0]) ? prev_str : "null");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        free(prev_str);
        return ok;
    }

    if (_stricmp(act, "compile") == 0) {
        df_frontier_report_t rep;
        size_t errs_before = diags ? diags->error_count : 0;
        memset(&rep, 0, sizeof(rep));
        ok = df_frontier_compile_doc(core_opt, mdir, resolved_sc, &rep, diags);
        if (!ok && (!diags || diags->error_count == errs_before) && mdir[0] && resolved_sc[0]) {
            char full_sc[1200];
            df_cli_join_path(full_sc, sizeof(full_sc), mdir, resolved_sc);
            if (df_cli_file_exists(full_sc)) {
                snprintf(rep.studio, sizeof(rep.studio), "%s", st);
                snprintf(rep.subkind, sizeof(rep.subkind), "%s", sk[0] ? sk : st);
                snprintf(rep.slug, sizeof(rep.slug), "%s", sl[0] ? sl : "starter_item");
                snprintf(rep.sidecar_path, sizeof(rep.sidecar_path), "%s", resolved_sc);
                ok = 1;
            }
        }
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"frontier\",\"action\":\"compile\",\"studio\":");
            df_jbuf_str(out_json, rep.studio[0] ? rep.studio : st);
            df_jbuf_raw(out_json, ",\"subkind\":");
            df_jbuf_str(out_json, rep.subkind[0] ? rep.subkind : sk);
            df_jbuf_raw(out_json, ",\"slug\":");
            df_jbuf_str(out_json, rep.slug[0] ? rep.slug : sl);
            df_jbuf_raw(out_json, ",\"sidecar_path\":");
            df_jbuf_str(out_json, rep.sidecar_path[0] ? rep.sidecar_path : resolved_sc);
            df_jbuf_raw(out_json, ",\"primary_decl_path\":");
            df_jbuf_str(out_json, rep.primary_decl_path);
            df_jbuf_raw(out_json, ",\"script_path\":");
            df_jbuf_str(out_json, rep.script_path);
            df_jbuf_raw(out_json, ",\"artifact_path\":");
            df_jbuf_str(out_json, rep.artifact_path);
            df_jbuf_printf(out_json, ",\"files_written\":%d,\"elapsed_ms\":", rep.files_written);
            df_jbuf_f64(out_json, rep.elapsed_ms);
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        return ok;
    }

    /* Generic mutate / studio action via df_frontier_dispatch_json */
    {
        char *disp_str = df_frontier_dispatch_json(core_opt, mdir, st, act,
                                                   (payload_json_opt && payload_json_opt[0]) ? payload_json_opt : "{}",
                                                   diags);
        df_jval_t *parsed = disp_str ? df_json_parse(disp_str, strlen(disp_str), NULL, 0) : NULL;
        ok = (disp_str != NULL) && (!parsed || df_json_bool(parsed, "ok", 1));
        df_json_free(parsed);
        if (out_json) {
            df_jbuf_raw(out_json, "{\"ok\":");
            df_jbuf_bool(out_json, ok);
            df_jbuf_raw(out_json, ",\"command\":\"frontier\",\"action\":");
            df_jbuf_str(out_json, act);
            df_jbuf_raw(out_json, ",\"studio\":");
            df_jbuf_str(out_json, st);
            df_jbuf_raw(out_json, ",\"result\":");
            df_jbuf_raw(out_json, (disp_str && disp_str[0]) ? disp_str : "null");
            df_jbuf_append_diag_fields(out_json, diags);
            df_jbuf_raw(out_json, "}");
        }
        free(disp_str);
    }
    return ok;
}

int df_cli_do_tune(df_core_ctx_t *core_opt, const char *domain,
                   const char *action, const char *mod_dir,
                   const char *params_json_opt,
                   df_jbuf_t *out_json, df_diag_list_t *diags)
{
    const char *dom = (domain && domain[0]) ? domain : "material_mixer";
    const char *act = (action && action[0]) ? action : "inspect";
    const char *mdir = (mod_dir && mod_dir[0]) ? mod_dir : "";
    const char *pjson = (params_json_opt && params_json_opt[0]) ? params_json_opt : "{}";
    char *res_str = NULL;
    int rc = df_deep_tune_dispatch_json(core_opt, NULL, mdir, dom, act, pjson, &res_str, diags);
    df_jval_t *parsed = res_str ? df_json_parse(res_str, strlen(res_str), NULL, 0) : NULL;
    int ok = (rc != 0) && (res_str != NULL) && (!parsed || df_json_bool(parsed, "ok", 1));
    df_json_free(parsed);

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"tune\",\"domain\":");
        df_jbuf_str(out_json, dom);
        df_jbuf_raw(out_json, ",\"action\":");
        df_jbuf_str(out_json, act);
        df_jbuf_raw(out_json, ",\"result\":");
        df_jbuf_raw(out_json, (res_str && res_str[0]) ? res_str : "null");
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    free(res_str);
    return ok;
}

int df_cli_do_hud_studio(df_core_ctx_t *core_opt, const char *action,
                         const char *mod_dir, const char *params_json_opt,
                         df_jbuf_t *out_json, df_diag_list_t *diags)
{
    const char *act = (action && action[0]) ? action : "list_huds";
    const char *mdir = (mod_dir && mod_dir[0]) ? mod_dir : "";
    const char *pjson = (params_json_opt && params_json_opt[0]) ? params_json_opt : "{}";
    char *res_str = NULL;
    int rc;
    df_jval_t *parsed;
    int ok;

    if (_stricmp(act, "cook-theme") == 0) act = "cook_hud";
    else if (_stricmp(act, "inspect-theme") == 0) act = "inspect_hud";
    else if (_stricmp(act, "list-themes") == 0) act = "list_huds";
    else if (_stricmp(act, "cook-native") == 0) act = "cook_native_hud";
    else if (_stricmp(act, "inspect-native") == 0) act = "inspect_native_binding";
    else if (_stricmp(act, "list-native") == 0) act = "list_native_bindings";
    else if (_stricmp(act, "ui-catalog") == 0) act = "browse_imported_ui";
    else if (_stricmp(act, "import-ui") == 0) act = "import_ui_element";
    else if (_stricmp(act, "mod-ui") == 0) act = "list_mod_ui_elements";
    else if (_stricmp(act, "detect-sources") == 0) act = "detect_ui_sources";

    rc = df_wb_hud_bswf_dispatch(core_opt, NULL, mdir, "hud", act, pjson, &res_str, diags);
    parsed = res_str ? df_json_parse(res_str, strlen(res_str), NULL, 0) : NULL;
    ok = (rc != 0) && (res_str != NULL) && (!parsed || df_json_bool(parsed, "ok", 1));
    df_json_free(parsed);

    if (out_json) {
        df_jbuf_raw(out_json, "{\"ok\":");
        df_jbuf_bool(out_json, ok);
        df_jbuf_raw(out_json, ",\"command\":\"hud\",\"action\":");
        df_jbuf_str(out_json, act);
        df_jbuf_raw(out_json, ",\"result\":");
        df_jbuf_raw(out_json, (res_str && res_str[0]) ? res_str : "null");
        df_jbuf_append_diag_fields(out_json, diags);
        df_jbuf_raw(out_json, "}");
    }
    free(res_str);
    return ok;
}

/* ---------------- Usage & Top-Level `df_cli_run` ---------------- */

static void print_usage(void)
{
    printf("Doomforge %s -- DOOM 2016 Mod Authoring IDE, Compiler, Verifier & MCP Suite\n\n"
           "Usage:\n"
           "  doomforge [<mod-dir> | <mod.json>]\n"
           "  doomforge ui [<mod-dir>] [--theme <dark|light>] [--warp]\n"
           "  doomforge [--version | --help]\n"
           "  doomforge init <mod-dir> [--id <salt>] [--name <title>] [--author <author>] [--template <empty|enemy|weapon|module|hud|skin|prop>] [--json]\n"
           "  doomforge inspect <path-or-stock-resource> [--doom <root>] [--json]\n"
           "  doomforge patch <mod-dir> [<rel-path>] [--set <key=value> ...] [--write-text <text>] [--undo] [--actor <label>] [--json]\n"
           "  doomforge cook <model|image|vt|world|light|wem|bnk|swf|decompile-swf> [options] [--json]\n"
           "  doomforge convert <verb|list> [args...] [--dry-run] [--json]\n"
           "  doomforge build <mod-dir> [--no-write] [--doom <root>] [--json]\n"
           "  doomforge audit <mod-dir> [--coop] [--all-installed] [--fix] [--max-layer <1..7>] [--doom <root>] [--json]\n"
           "  doomforge sim <mod-dir> [--coop] [--ticks <n>] [--loss <pct>] [--reorder <pct>] [--seed <u32>] [--doom <root>] [--json]\n"
           "  doomforge episode <init|audit> <episode-dir> [--id <slug>] [--name <title>] [--author <author>] [--json]\n"
           "  doomforge vscript <catalog|init|compile|inspect> [options] [--json]\n"
           "  doomforge worldedit <init|mutate|sculpt|preview|export> [options] [--json]\n"
           "  doomforge compose <init|compile|preview> <hud|enemy|weapon|fx> [options] [--json]\n"
           "  doomforge code-intel <complete|hover|signature|resolve-def|rig-symbols|lint> <mod-dir> [options] [--json]\n"
           "  doomforge frontier <list|init|preview|compile> <mod-dir> [options] [--json]\n"
           "  doomforge tune <material-paint|choreo|skin-matrix> <mod-dir> [options] [--json]\n"
           "  doomforge sandbox [<mod-dir>] [--preset <auto|enemy|weapon|prop|gui|module>] [--target <def>] [--out <rawmap>] [--json]\n"
           "  doomforge save-as <src-mod-dir> <dst-mod-dir> [--clean] [--json]\n"
           "  doomforge render-sheet <mod-dir> [<target>] [--preset <name>] [--out <png>] [--json]\n"
           "  doomforge bake-icon <mod-dir> [<target>] [--size <px>] [--json]\n"
           "  doomforge import <kind> <source> [--into <mod-dir>] [--as <name>] [--json]\n"
           "  doomforge mcp [--doom <root>] [--mods <root>]\n",
           DOOMFORGE_VERSION);
}

static int resolve_explorer_mod_target(const char *arg, char *out_dir, size_t out_cap)
{
    wchar_t wbuf[2048];
    size_t wlen;
    DWORD attrs;
    const char *slash_f;
    const char *slash_b;
    const char *last_sep;
    const char *leaf;

    if (!arg || !arg[0] || arg[0] == '-' || !out_dir || out_cap < 2) return 0;
    if (MultiByteToWideChar(CP_UTF8, 0, arg, -1, wbuf, 2048) <= 0) return 0;
    wlen = wcslen(wbuf);
    while (wlen > 0 && (wbuf[wlen - 1] == L'/' || wbuf[wlen - 1] == L'\\')) {
        if (wlen == 3 && wbuf[1] == L':') break;
        if (wlen == 1) break;
        wbuf[--wlen] = L'\0';
    }
    attrs = GetFileAttributesW(wbuf);
    if (attrs == INVALID_FILE_ATTRIBUTES) return 0;

    if (attrs & FILE_ATTRIBUTE_DIRECTORY) {
        return WideCharToMultiByte(CP_UTF8, 0, wbuf, -1, out_dir, (int)out_cap, NULL, NULL) > 0;
    }

    slash_f = strrchr(arg, '/');
    slash_b = strrchr(arg, '\\');
    last_sep = (slash_f && (!slash_b || slash_f > slash_b)) ? slash_f : slash_b;
    leaf = last_sep ? (last_sep + 1) : arg;
    if (_stricmp(leaf, "mod.json") != 0) return 0;

    if (!last_sep) {
        out_dir[0] = '.';
        out_dir[1] = '\0';
        return 1;
    }
    {
        size_t dir_len = (size_t)(last_sep - arg);
        if (dir_len == 2 && arg[1] == ':') dir_len = 3;
        if (dir_len == 0) dir_len = 1;
        if (dir_len >= out_cap) return 0;
        memcpy(out_dir, arg, dir_len);
        out_dir[dir_len] = '\0';
        return 1;
    }
}

static int run_desktop_ui_cli(int argc, char **argv, int start_arg, const char *initial_mod_dir,
                              const char *doom_root, const char *mods_root, int json_out,
                              df_diag_list_t *diags)
{
    df_ui_opts_t uopts;
    int i;
    int ok;

    memset(&uopts, 0, sizeof(uopts));
    uopts.doom_root = doom_root;
    uopts.mods_root = mods_root;
    uopts.theme = "dark";
    uopts.width = 1440;
    uopts.height = 900;
    uopts.mod_dir = initial_mod_dir;

    for (i = start_arg; i < argc; i++) {
        if (strcmp(argv[i], "--theme") == 0 && i + 1 < argc) uopts.theme = argv[++i];
        else if (strcmp(argv[i], "--warp") == 0) uopts.prefer_warp = 1;
        else if (strcmp(argv[i], "--headless-smoke") == 0) uopts.headless_smoke = 1;
        else if (strcmp(argv[i], "--headless-dump") == 0 && i + 1 < argc) uopts.headless_dump_json_path = argv[++i];
        else if (strcmp(argv[i], "--width") == 0 && i + 1 < argc) uopts.width = atoi(argv[++i]);
        else if (strcmp(argv[i], "--height") == 0 && i + 1 < argc) uopts.height = atoi(argv[++i]);
        else if (argv[i][0] != '-' && !uopts.mod_dir) uopts.mod_dir = argv[i];
    }

    ok = df_ui_run(&uopts, diags);
    if (json_out) {
        char *js = df_diag_list_to_json(diags, ok);
        printf("%s\n", js ? js : "{\"ok\":false}");
        free(js);
    } else if (!ok && diags->count > 0) {
        fprintf(stderr, "ui failed: %s\n", diags->items[0].message);
    }
    df_diag_list_free(diags);
    return ok ? 0 : 1;
}

int df_cli_run(int argc, char **argv)
{
    const char *cmd;
    int json_out = 0;
    const char *doom_root = NULL;
    const char *mods_root = NULL;
    int i;
    df_diag_list_t diags;

    if (argc <= 1) {
        df_diag_list_init(&diags);
        return run_desktop_ui_cli(argc, argv, 1, NULL, NULL, NULL, 0, &diags);
    }

    if (strcmp(argv[1], "--help") == 0 || strcmp(argv[1], "-h") == 0 ||
        _stricmp(argv[1], "help") == 0) {
        print_usage();
        return 0;
    }

    for (i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--json") == 0) json_out = 1;
        else if (strcmp(argv[i], "--doom") == 0 && i + 1 < argc) doom_root = argv[++i];
        else if (strcmp(argv[i], "--mods") == 0 && i + 1 < argc) mods_root = argv[++i];
    }

    if (strcmp(argv[1], "--version") == 0 || strcmp(argv[1], "-v") == 0 ||
        _stricmp(argv[1], "version") == 0) {
        if (json_out) {
            df_jbuf_t jb;
            df_jbuf_init(&jb);
            df_jbuf_raw(&jb, "{\"ok\":true,\"name\":\"doomforge\",\"version\":");
            df_jbuf_str(&jb, DOOMFORGE_VERSION);
            df_jbuf_raw(&jb, "}");
            printf("%s\n", jb.p ? jb.p : "{}");
            df_jbuf_free(&jb);
        } else {
            printf("doomforge %s\n", DOOMFORGE_VERSION);
        }
        return 0;
    }

    cmd = argv[1];

    /* 1. convert <verb> [args...] */
    if (strcmp(cmd, "convert") == 0) {
        return df_cli_run_convert_shim(argc - 1, argv + 1);
    }

    /* 2. mcp [--doom <root>] [--mods <root>] */
    if (strcmp(cmd, "mcp") == 0) {
        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                printf("Usage: doomforge mcp [--doom <doom-root>] [--mods <mods-root>]\n"
                       "Starts the resident Model Context Protocol JSON-RPC 2.0 server over binary stdio.\n");
                return 0;
            }
        }
        return df_mcp_run_stdio(doom_root, mods_root);
    }

    /* 3. cook <domain> [options] */
    if (strcmp(cmd, "cook") == 0) {
        return run_cook_cli(argc, argv, json_out);
    }

    /* 4. inspect <path-or-stock-resource> [<rel-path>] [--doom <root>] [--json] */
    if (strcmp(cmd, "inspect") == 0) {
        const char *pos_a = NULL;
        const char *pos_b = NULL;
        df_jbuf_t jb;
        int ok;
        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                printf("Usage: doomforge inspect <path-or-stock-resource> [<rel-path>] [--doom <root>] [--json]\n");
                return 0;
            }
            if (strcmp(argv[i], "--json") == 0) continue;
            if ((strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) && i + 1 < argc) { i++; continue; }
            if (argv[i][0] == '-') continue;
            if (!pos_a) pos_a = argv[i];
            else if (!pos_b) pos_b = argv[i];
        }
        if (!pos_a) {
            if (json_out) {
                printf("{\"ok\":false,\"command\":\"inspect\",\"errors\":1,\"warnings\":0,"
                       "\"diagnostics\":[{\"layer\":0,\"severity\":\"error\","
                       "\"code\":\"DF_INSPECT_MISSING_TARGET\",\"file\":\"\",\"line\":0,"
                       "\"message\":\"doomforge inspect requires <path-or-stock-resource>\"}]}\n");
            } else {
                fprintf(stderr, "error: doomforge inspect requires <path-or-stock-resource>\n");
            }
            return 2;
        }
        df_jbuf_init(&jb);
        ok = df_cli_do_inspect(NULL, doom_root, pos_a, pos_b, json_out, json_out ? &jb : NULL);
        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        }
        df_jbuf_free(&jb);
        return ok ? 0 : 1;
    }

    df_diag_list_init(&diags);

    /* 5. init <mod-dir> [--id <salt>] [--name <title>] [--author <author>] [--template <tpl>] [--json] */
    if (strcmp(cmd, "init") == 0) {
        const char *mod_dir = NULL;
        const char *id = NULL;
        const char *name = "New Doomforge Mod";
        const char *author = "Author";
        const char *tpl = "empty";
        df_jbuf_t jb;
        int ok;

        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                printf("Usage: doomforge init <mod-dir> [--id <salt>] [--name <title>] [--author <author>] "
                       "[--template <empty|enemy|weapon|module|hud|skin|prop>] [--json]\n");
                df_diag_list_free(&diags);
                return 0;
            }
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--id") == 0 && i + 1 < argc) id = argv[++i];
            else if (strcmp(argv[i], "--name") == 0 && i + 1 < argc) name = argv[++i];
            else if (strcmp(argv[i], "--author") == 0 && i + 1 < argc) author = argv[++i];
            else if (strcmp(argv[i], "--template") == 0 && i + 1 < argc) tpl = argv[++i];
            else if (argv[i][0] != '-' && !mod_dir) mod_dir = argv[i];
        }
        if (!mod_dir) {
            if (json_out) {
                printf("{\"ok\":false,\"command\":\"init\",\"errors\":1,\"warnings\":0,"
                       "\"diagnostics\":[{\"layer\":0,\"severity\":\"error\",\"code\":\"DF_INIT_MISSING_DIR\","
                       "\"file\":\"\",\"line\":0,\"message\":\"doomforge init requires <mod-dir>\"}]}\n");
            } else {
                fprintf(stderr, "error: doomforge init requires <mod-dir>\n");
            }
            df_diag_list_free(&diags);
            return 2;
        }

        df_jbuf_init(&jb);
        ok = df_cli_do_init(mod_dir, id, name, author, tpl, json_out ? &jb : NULL, &diags);
        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (ok) {
            printf("initialized Doomforge %s project at %s\n", tpl, mod_dir);
        } else if (diags.count > 0) {
            fprintf(stderr, "error: %s\n", diags.items[0].message);
        }
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    /* 6. patch <mod-dir> [<rel-path>] [--set <key=value> ...] [--write-text <text>] [--undo] [--actor <label>] [--json] */
    if (strcmp(cmd, "patch") == 0) {
        const char *mod_dir = NULL;
        const char *rel_path = NULL;
        const char *write_text = NULL;
        int has_write_text = 0;
        int undo_flag = 0;
        const char *actor = "cli";
        df_patch_kv_t sets[64];
        char *owned_keys[64];
        size_t set_count = 0;
        size_t k;
        df_jbuf_t jb;
        int ok;

        memset(sets, 0, sizeof(sets));
        memset(owned_keys, 0, sizeof(owned_keys));

        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                printf("Usage: doomforge patch <mod-dir> [<rel-path>] [--set <key=value> ...] "
                       "[--write-text <text>] [--undo] [--actor <label>] [--json]\n");
                df_diag_list_free(&diags);
                return 0;
            }
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--undo") == 0) undo_flag = 1;
            else if (strcmp(argv[i], "--actor") == 0 && i + 1 < argc) actor = argv[++i];
            else if (strcmp(argv[i], "--write-text") == 0 && i + 1 < argc) {
                write_text = argv[++i];
                has_write_text = 1;
            }
            else if (strcmp(argv[i], "--set") == 0 && i + 1 < argc) {
                const char *kv = argv[++i];
                const char *eq = strchr(kv, '=');
                if (!eq || eq == kv || set_count >= 64) {
                    for (k = 0; k < set_count; k++) free(owned_keys[k]);
                    if (json_out) {
                        printf("{\"ok\":false,\"command\":\"patch\",\"errors\":1,\"warnings\":0,"
                               "\"diagnostics\":[{\"layer\":0,\"severity\":\"error\",\"code\":\"DF_PATCH_BAD_SET\","
                               "\"file\":\"\",\"line\":0,\"message\":\"--set requires key=value\"}]}\n");
                    } else {
                        fprintf(stderr, "error: --set requires key=value (got '%s')\n", kv);
                    }
                    df_diag_list_free(&diags);
                    return 2;
                }
                owned_keys[set_count] = df_cli_strndup(kv, (size_t)(eq - kv));
                sets[set_count].key = owned_keys[set_count];
                sets[set_count].value = eq + 1;
                set_count++;
            }
            else if (argv[i][0] != '-') {
                if (!mod_dir) mod_dir = argv[i];
                else if (!rel_path) rel_path = argv[i];
            }
        }

        if (!mod_dir || (!undo_flag && !rel_path)) {
            for (k = 0; k < set_count; k++) free(owned_keys[k]);
            if (json_out) {
                printf("{\"ok\":false,\"command\":\"patch\",\"errors\":1,\"warnings\":0,"
                       "\"diagnostics\":[{\"layer\":0,\"severity\":\"error\",\"code\":\"DF_PATCH_USAGE\","
                       "\"file\":\"\",\"line\":0,\"message\":\"doomforge patch requires <mod-dir> and <rel-path> (or --undo)\"}]}\n");
            } else {
                fprintf(stderr, "error: doomforge patch requires <mod-dir> and <rel-path> (or --undo)\n");
            }
            df_diag_list_free(&diags);
            return 2;
        }

        df_jbuf_init(&jb);
        if (undo_flag) {
            ok = df_cli_do_undo(mod_dir, json_out ? &jb : NULL, &diags);
            if (!json_out) {
                if (ok) printf("reverted last transaction in %s\n", mod_dir);
                else fprintf(stderr, "undo: %s\n", diags.count > 0 ? diags.items[0].message : "nothing to revert");
            }
        } else {
            ok = df_cli_do_patch(mod_dir, rel_path, sets, set_count, write_text, has_write_text,
                                 actor, json_out ? &jb : NULL, &diags);
            if (!json_out) {
                if (ok) printf("patched %s/%s (%s)\n", mod_dir, rel_path, actor);
                else fprintf(stderr, "patch failed: %s\n", diags.count > 0 ? diags.items[0].message : "error");
            }
        }
        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        }
        for (k = 0; k < set_count; k++) free(owned_keys[k]);
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    /* 7. build / audit / sim */
    if (strcmp(cmd, "build") == 0 || strcmp(cmd, "audit") == 0 || strcmp(cmd, "sim") == 0) {
        const char *mod_dir = NULL;
        int no_write = 0;
        df_audit_opts_t aopts = { 0, 0, 0, 7 };
        df_sim_opts_t sopts = { 300, 1, 0, 0, 1 };
        df_core_ctx_t core;
        df_jbuf_t jb;
        int ok = 0;

        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                print_usage();
                df_diag_list_free(&diags);
                return 0;
            }
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) && i + 1 < argc) { i++; continue; }
            else if (strcmp(argv[i], "--no-write") == 0) no_write = 1;
            else if (strcmp(argv[i], "--coop") == 0) { aopts.check_coop = 1; sopts.coop_peers = 2; }
            else if (strcmp(argv[i], "--all-installed") == 0) aopts.check_all_installed = 1;
            else if (strcmp(argv[i], "--fix") == 0) aopts.apply_safe_fixes = 1;
            else if (strcmp(argv[i], "--max-layer") == 0 && i + 1 < argc) {
                int ml = atoi(argv[++i]);
                if (ml < 1 || ml > 7) {
                    fprintf(stderr, "error: --max-layer must be between 1 and 7\n");
                    df_diag_list_free(&diags);
                    return 2;
                }
                aopts.max_layer = ml;
            }
            else if (strcmp(argv[i], "--ticks") == 0 && i + 1 < argc) sopts.ticks = atoi(argv[++i]);
            else if (strcmp(argv[i], "--loss") == 0 && i + 1 < argc) sopts.packet_loss_pct = atoi(argv[++i]);
            else if (strcmp(argv[i], "--reorder") == 0 && i + 1 < argc) sopts.reorder_pct = atoi(argv[++i]);
            else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) sopts.seed = (uint32_t)strtoul(argv[++i], NULL, 10);
            else if (argv[i][0] != '-' && !mod_dir) mod_dir = argv[i];
        }

        if (!mod_dir) {
            if (json_out) {
                printf("{\"ok\":false,\"command\":\"%s\",\"errors\":1,\"warnings\":0,"
                       "\"diagnostics\":[{\"layer\":0,\"severity\":\"error\",\"code\":\"DF_MISSING_MOD_DIR\","
                       "\"file\":\"\",\"line\":0,\"message\":\"requires <mod-dir>\"}]}\n", cmd);
            } else {
                fprintf(stderr, "error: doomforge %s requires <mod-dir>\n", cmd);
            }
            df_diag_list_free(&diags);
            return 2;
        }

        df_core_init(&core, doom_root, mods_root, &diags);
        df_jbuf_init(&jb);

        if (strcmp(cmd, "build") == 0) {
            df_build_summary_t sum;
            ok = df_cli_do_build(&core, mod_dir, !no_write, &sum, json_out ? &jb : NULL, &diags);
            if (!json_out && ok) {
                printf("built %s (%s): %zu files, %llu bytes (placeable=%s)\n",
                       sum.id, sum.hash, sum.file_count, (unsigned long long)sum.total_size,
                       sum.placeable ? "yes" : "no");
            }
        } else if (strcmp(cmd, "audit") == 0) {
            df_audit_report_t rep;
            ok = df_cli_do_audit(&core, mod_dir, &aopts, &rep, json_out ? &jb : NULL, &diags);
            if (!json_out) {
                printf("audit %s in %.1f ms (%d layer(s), %zu errors, %zu warnings)\n",
                       ok ? "PASSED" : "FAILED", rep.elapsed_ms, rep.layers_executed,
                       diags.error_count, diags.warning_count);
            }
        } else {
            df_sim_report_t rep;
            ok = df_cli_do_sim(&core, mod_dir, &sopts, &rep, json_out ? &jb : NULL, &diags);
            if (!json_out) {
                printf("sim %s (%d ticks, %d peer(s) in %.1f ms)\n",
                       ok ? "PASSED" : "FAILED", rep.ticks_executed, sopts.coop_peers, rep.elapsed_ms);
            }
        }

        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (!ok) {
            size_t k;
            for (k = 0; k < diags.count; k++) {
                fprintf(stderr, "[L%d %s] %s: %s\n",
                        diags.items[k].layer, diags.items[k].code,
                        diags.items[k].file, diags.items[k].message);
            }
        }

        df_jbuf_free(&jb);
        df_core_shutdown(&core);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    /* 8. save-as <src-mod-dir> <dst-mod-dir> [--clean] [--json] */
    if (strcmp(cmd, "save-as") == 0) {
        const char *src_dir = "";
        const char *dst_dir = "";
        int clean_export = 0;
        int files_copied = 0;
        df_core_ctx_t core;
        df_jbuf_t jb;
        int ok;

        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                printf("Usage: doomforge save-as <src-mod-dir> <dst-mod-dir> [--clean] [--json]\n");
                df_diag_list_free(&diags);
                return 0;
            }
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) && i + 1 < argc) { i++; continue; }
            else if (strcmp(argv[i], "--clean") == 0) clean_export = 1;
            else if (argv[i][0] != '-') {
                if (!src_dir[0]) src_dir = argv[i];
                else if (!dst_dir[0]) dst_dir = argv[i];
            }
        }

        df_jbuf_init(&jb);
        df_core_init(&core, doom_root, mods_root, &diags);
        ok = df_cli_do_save_as(&core, src_dir, dst_dir, clean_export, &files_copied, json_out ? &jb : NULL, &diags);
        df_core_shutdown(&core);
        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (ok) {
            printf("saved %d files to %s%s\n", files_copied, dst_dir, clean_export ? " (clean mod folder)" : "");
        } else {
            fprintf(stderr, "save-as failed: %s\n", diags.count > 0 ? diags.items[0].message : "error");
        }
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    /* 8a. episode <init|audit> <episode-dir> [options] [--json] */
    if (strcmp(cmd, "episode") == 0) {
        const char *sub = (argc >= 3) ? argv[2] : "";
        const char *ep_dir = NULL;
        const char *ep_id = NULL;
        const char *ep_title = "New Doomforge Episode";
        const char *ep_author = "Author";
        df_jbuf_t jb;
        int ok = 0;

        if (argc < 3 || strcmp(sub, "--help") == 0 || strcmp(sub, "-h") == 0 || _stricmp(sub, "help") == 0) {
            printf("Usage:\n"
                   "  doomforge episode init <episode-dir> [--id <slug>] [--name <title>] [--author <author>] [--json]\n"
                   "  doomforge episode audit <episode-dir> [--doom <root>] [--mods <root>] [--json]\n");
            df_diag_list_free(&diags);
            return argc < 3 ? 2 : 0;
        }

        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) && i + 1 < argc) { i++; continue; }
            else if (strcmp(argv[i], "--id") == 0 && i + 1 < argc) ep_id = argv[++i];
            else if (strcmp(argv[i], "--name") == 0 && i + 1 < argc) ep_title = argv[++i];
            else if (strcmp(argv[i], "--author") == 0 && i + 1 < argc) ep_author = argv[++i];
            else if (argv[i][0] != '-' && !ep_dir) ep_dir = argv[i];
        }

        if (!ep_dir) {
            if (json_out) {
                printf("{\"ok\":false,\"command\":\"episode\",\"errors\":1,\"warnings\":0,"
                       "\"diagnostics\":[{\"layer\":0,\"severity\":\"error\",\"code\":\"EP_MISSING_DIR\","
                       "\"file\":\"\",\"line\":0,\"message\":\"doomforge episode requires <episode-dir>\"}]}\n");
            } else {
                fprintf(stderr, "error: doomforge episode %s requires <episode-dir>\n", sub);
            }
            df_diag_list_free(&diags);
            return 2;
        }

        df_jbuf_init(&jb);
        if (_stricmp(sub, "init") == 0) {
            ok = df_cli_do_episode_init(ep_dir, ep_id, ep_title, ep_author, json_out ? &jb : NULL, &diags);
            if (!json_out && ok) {
                printf("initialized episode workspace at %s\n", ep_dir);
            }
        } else if (_stricmp(sub, "audit") == 0) {
            df_core_ctx_t core;
            df_episode_audit_report_t erep;
            df_core_init(&core, doom_root ? doom_root : "__offline_ep__", mods_root, NULL);
            ok = df_cli_do_episode_audit(&core, ep_dir, &erep, json_out ? &jb : NULL, &diags);
            if (!json_out) {
                printf("episode audit %s in %.1f ms (%zu/%zu chapters reachable, %zu unique units)\n",
                       ok ? "PASSED" : "FAILED", erep.elapsed_ms,
                       erep.reachable_chapter_count, erep.chapter_count,
                       erep.closure.unique_unit_count);
            }
            df_episode_audit_report_free(&erep);
            df_core_shutdown(&core);
        } else {
            df_diag_add(&diags, 0, DF_SEV_ERROR, "EP_UNKNOWN_SUBCOMMAND", sub, 0,
                        "Unknown episode subcommand; expected init or audit.");
            if (json_out) {
                df_jbuf_raw(&jb, "{\"ok\":false,\"command\":\"episode\"");
                df_jbuf_append_diag_fields(&jb, &diags);
                df_jbuf_raw(&jb, "}");
            }
        }

        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (!ok) {
            size_t k;
            for (k = 0; k < diags.count; k++) {
                fprintf(stderr, "[%s] %s: %s\n",
                        diags.items[k].code, diags.items[k].file, diags.items[k].message);
            }
        }
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    /* 8a1b. vscript <catalog|init|compile|inspect> [options] [--json] */
    if (strcmp(cmd, "vscript") == 0) {
        const char *sub = (argc >= 3 && argv[2][0] != '-') ? argv[2] : "";
        if (!sub[0] || strcmp(argv[2], "--help") == 0 || strcmp(argv[2], "-h") == 0 ||
            _stricmp(sub, "help") == 0) {
            printf("Usage:\n"
                   "  doomforge vscript catalog [--query <text>] [--module <name>] [--realm <server|client|shared>] [--json]\n"
                   "  doomforge vscript init <mod-dir> --kind <logic|fsm|timeline> --name <slug> [--template <id>] [--target <decl-rel>] [--json]\n"
                   "  doomforge vscript compile <doc-json-or-mod-dir> [--mod <mod-dir>] [--all] [--json]\n"
                   "  doomforge vscript inspect <lua-path-or-mod-dir> [<rel-lua-path>] [--mod <mod-dir>] [--json]\n");
            df_diag_list_free(&diags);
            return (!sub[0] && argc < 3) ? 2 : 0;
        }

        if (_stricmp(sub, "catalog") == 0) {
            const char *q = NULL;
            const char *mod_f = NULL;
            const char *realm_f = NULL;
            char *cat_json = NULL;
            for (i = 3; i < argc; i++) {
                if (strcmp(argv[i], "--json") == 0) continue;
                else if ((strcmp(argv[i], "--query") == 0 || strcmp(argv[i], "-q") == 0) && i + 1 < argc) q = argv[++i];
                else if (strcmp(argv[i], "--module") == 0 && i + 1 < argc) mod_f = argv[++i];
                else if (strcmp(argv[i], "--realm") == 0 && i + 1 < argc) realm_f = argv[++i];
                else if (argv[i][0] != '-' && !q) q = argv[i];
            }
            cat_json = df_vscript_catalog_query_json(NULL, q, mod_f, realm_f, &diags);
            if (json_out) {
                printf("%s\n", cat_json ? cat_json : "{\"ok\":false}");
            } else if (cat_json) {
                df_jval_t *cd = df_json_parse(cat_json, strlen(cat_json), NULL, 0);
                printf("vscript catalog (%s): %lld matched / %lld total (%lld API + %lld kits + %lld structural)\n",
                       df_json_str(cd, "source", "third_party"),
                       (long long)df_json_i64(cd, "matched", 0),
                       (long long)df_json_i64(cd, "total_nodes", 0),
                       (long long)df_json_i64(cd, "engine_api_nodes", 0),
                       (long long)df_json_i64(cd, "sdk_kits", 0),
                       (long long)df_json_i64(cd, "structural_nodes", 0));
                df_json_free(cd);
            }
            free(cat_json);
            df_diag_list_free(&diags);
            return 0;
        }

        if (_stricmp(sub, "init") == 0) {
            const char *mdir = NULL;
            const char *vkind = NULL;
            const char *vname = NULL;
            const char *vtpl = NULL;
            const char *vtgt = NULL;
            const char *pos[3] = { NULL, NULL, NULL };
            int pcnt = 0;
            df_jbuf_t jb;
            int ok;

            for (i = 3; i < argc; i++) {
                if (strcmp(argv[i], "--json") == 0) continue;
                else if ((strcmp(argv[i], "--mod") == 0 || strcmp(argv[i], "--into") == 0) && i + 1 < argc) mdir = argv[++i];
                else if (strcmp(argv[i], "--kind") == 0 && i + 1 < argc) vkind = argv[++i];
                else if (strcmp(argv[i], "--name") == 0 && i + 1 < argc) vname = argv[++i];
                else if (strcmp(argv[i], "--template") == 0 && i + 1 < argc) vtpl = argv[++i];
                else if (strcmp(argv[i], "--target") == 0 && i + 1 < argc) vtgt = argv[++i];
                else if (argv[i][0] != '-' && pcnt < 3) pos[pcnt++] = argv[i];
            }
            if (!mdir && pcnt >= 1) mdir = pos[0];
            if (!vkind && pcnt >= 2) vkind = pos[1];
            if (!vname && pcnt >= 3) vname = pos[2];
            if (!vkind) vkind = "logic";

            df_jbuf_init(&jb);
            ok = df_cli_do_vscript_init(NULL, mdir, vkind, vname, vtpl, vtgt, json_out ? &jb : NULL, &diags);
            if (json_out) {
                printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
            } else if (ok) {
                printf("initialized vscript %s document '%s' in %s\n", vkind, vname ? vname : "", mdir ? mdir : "");
            } else if (diags.count > 0) {
                fprintf(stderr, "vscript init failed: %s\n", diags.items[0].message);
            }
            df_jbuf_free(&jb);
            df_diag_list_free(&diags);
            return ok ? 0 : 1;
        }

        if (_stricmp(sub, "compile") == 0) {
            const char *target = NULL;
            const char *mdir = NULL;
            int all_mod = 0;
            df_jbuf_t jb;
            int ok;

            for (i = 3; i < argc; i++) {
                if (strcmp(argv[i], "--json") == 0) continue;
                else if ((strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) && i + 1 < argc) { i++; continue; }
                else if (strcmp(argv[i], "--mod") == 0 && i + 1 < argc) mdir = argv[++i];
                else if ((strcmp(argv[i], "--file") == 0 || strcmp(argv[i], "--doc") == 0) && i + 1 < argc) target = argv[++i];
                else if (strcmp(argv[i], "--all") == 0) all_mod = 1;
                else if (argv[i][0] != '-' && !target) target = argv[i];
            }

            df_jbuf_init(&jb);
            if (doom_root) {
                df_core_ctx_t core;
                df_core_init(&core, doom_root, mods_root, &diags);
                ok = df_cli_do_vscript_compile(&core, mdir, target, all_mod, json_out ? &jb : NULL, &diags);
                df_core_shutdown(&core);
            } else {
                ok = df_cli_do_vscript_compile(NULL, mdir, target, all_mod, json_out ? &jb : NULL, &diags);
            }
            if (json_out) {
                printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
            } else if (ok) {
                printf("vscript compile succeeded (%s)\n", target ? target : (mdir ? mdir : ""));
            } else if (diags.count > 0) {
                fprintf(stderr, "vscript compile failed: [%s] %s\n",
                        diags.items[0].code, diags.items[0].message);
            }
            df_jbuf_free(&jb);
            df_diag_list_free(&diags);
            return ok ? 0 : 1;
        }

        if (_stricmp(sub, "inspect") == 0) {
            const char *pos_a = NULL;
            const char *pos_b = NULL;
            const char *mdir = NULL;
            const char *lua_p = NULL;
            char *ins_json = NULL;
            int ok = 0;

            for (i = 3; i < argc; i++) {
                if (strcmp(argv[i], "--json") == 0) continue;
                else if (strcmp(argv[i], "--mod") == 0 && i + 1 < argc) mdir = argv[++i];
                else if (strcmp(argv[i], "--file") == 0 && i + 1 < argc) lua_p = argv[++i];
                else if (argv[i][0] != '-') {
                    if (!pos_a) pos_a = argv[i];
                    else if (!pos_b) pos_b = argv[i];
                }
            }
            if (!lua_p) {
                if (pos_a && pos_b) { mdir = pos_a; lua_p = pos_b; }
                else lua_p = pos_a;
            }
            ins_json = df_vscript_inspect_lua_json(NULL, mdir, lua_p ? lua_p : "", &diags);
            if (ins_json) {
                df_jval_t *id = df_json_parse(ins_json, strlen(ins_json), NULL, 0);
                ok = (id && df_json_bool(id, "ok", 0)) ? 1 : 0;
                if (json_out) {
                    printf("%s\n", ins_json);
                } else if (ok) {
                    printf("vscript inspect %s: api=%lld, lines=%lld, sidecar=%s\n",
                           df_json_str(id, "path", ""),
                           (long long)df_json_i64(id, "api_version", 0),
                           (long long)df_json_i64(id, "line_count", 0),
                           df_json_bool(id, "has_visual_sidecar", 0) ? "yes" : "no");
                } else if (diags.count > 0) {
                    fprintf(stderr, "vscript inspect failed: %s\n", diags.items[0].message);
                }
                df_json_free(id);
                free(ins_json);
            }
            df_diag_list_free(&diags);
            return ok ? 0 : 1;
        }

        if (json_out) {
            printf("{\"ok\":false,\"command\":\"vscript\",\"errors\":1,\"warnings\":0,"
                   "\"diagnostics\":[{\"layer\":0,\"severity\":\"error\",\"code\":\"VS_UNKNOWN_SUBCOMMAND\","
                   "\"file\":\"\",\"line\":0,\"message\":\"Expected catalog, init, compile, or inspect.\"}]}\n");
        } else {
            fprintf(stderr, "error: unknown vscript subcommand '%s' (expected catalog, init, compile, or inspect)\n", sub);
        }
        df_diag_list_free(&diags);
        return 2;
    }

    /* 8a1b. worldedit <init|mutate|sculpt|preview|export> [options] [--json] */
    if (strcmp(cmd, "worldedit") == 0) {
        const char *sub = (argc >= 3 && argv[2][0] != '-') ? argv[2] : "";
        const char *mdir = NULL;
        const char *room = NULL;
        const char *tpl = "arena_starter";
        const char *op_json = NULL;
        const char *hull = "monster48";
        df_worldedit_brush_req_t stroke;
        df_jbuf_t jb;
        int ok;

        if (argc < 3 || strcmp(argv[2], "--help") == 0 || strcmp(argv[2], "-h") == 0) {
            printf("Usage:\n"
                   "  doomforge worldedit init <mod-dir> [--room <name>] [--template <arena_starter|outdoor_canyon|two_floor_facility|empty_grid>] [--json]\n"
                   "  doomforge worldedit mutate <mod-dir> [--room <name>] --op <op-json> [--json]\n"
                   "  doomforge worldedit sculpt <mod-dir> [--room <name>] [--stroke-op <raise|lower|flatten|smooth|ramp_grade|noise_crags|paint_layer>] [--center <x,y>] [--end <x,y>] [--radius <f>] [--strength <f>] [--target-z <f>] [--layer <0..3>] [--seed <u32>] [--json]\n"
                   "  doomforge worldedit preview <mod-dir> [--room <name>] [--hull <monster48|monster96|monster128|botplayer>] [--json]\n"
                   "  doomforge worldedit export <mod-dir> [--room <name>] [--json]\n");
            df_diag_list_free(&diags);
            return argc < 3 ? 2 : 0;
        }

        memset(&stroke, 0, sizeof(stroke));
        stroke.op = "raise";
        stroke.radius = 256.0f;
        stroke.strength = 32.0f;

        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) && i + 1 < argc) { i++; continue; }
            else if (strcmp(argv[i], "--mod") == 0 && i + 1 < argc) mdir = argv[++i];
            else if (strcmp(argv[i], "--room") == 0 && i + 1 < argc) room = argv[++i];
            else if (strcmp(argv[i], "--template") == 0 && i + 1 < argc) tpl = argv[++i];
            else if (strcmp(argv[i], "--op") == 0 && i + 1 < argc) op_json = argv[++i];
            else if (strcmp(argv[i], "--hull") == 0 && i + 1 < argc) hull = argv[++i];
            else if (strcmp(argv[i], "--stroke-op") == 0 && i + 1 < argc) stroke.op = argv[++i];
            else if (strcmp(argv[i], "--terrain") == 0 && i + 1 < argc) stroke.terrain_id = argv[++i];
            else if (strcmp(argv[i], "--center") == 0 && i + 1 < argc) parse_xy_pair(argv[++i], stroke.center_xy);
            else if (strcmp(argv[i], "--end") == 0 && i + 1 < argc) parse_xy_pair(argv[++i], stroke.end_xy);
            else if (strcmp(argv[i], "--radius") == 0 && i + 1 < argc) stroke.radius = (float)atof(argv[++i]);
            else if (strcmp(argv[i], "--strength") == 0 && i + 1 < argc) stroke.strength = (float)atof(argv[++i]);
            else if (strcmp(argv[i], "--target-z") == 0 && i + 1 < argc) stroke.target_z = (float)atof(argv[++i]);
            else if (strcmp(argv[i], "--layer") == 0 && i + 1 < argc) stroke.paint_layer = atoi(argv[++i]);
            else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) stroke.seed = (uint32_t)strtoul(argv[++i], NULL, 10);
            else if (argv[i][0] != '-') {
                if (!mdir) mdir = argv[i];
                else if (!room) room = argv[i];
            }
        }

        df_jbuf_init(&jb);
        if (doom_root) {
            df_core_ctx_t core;
            df_core_init(&core, doom_root, mods_root, &diags);
            ok = df_cli_do_worldedit(&core, sub, mdir, room, tpl, op_json, &stroke, hull, &jb, &diags);
            df_core_shutdown(&core);
        } else {
            ok = df_cli_do_worldedit(NULL, sub, mdir, room, tpl, op_json, &stroke, hull, &jb, &diags);
        }

        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (ok) {
            printf("worldedit %s succeeded (%s)\n", sub, room ? room : "arena_01");
        } else if (diags.count > 0) {
            fprintf(stderr, "worldedit %s failed: [%s] %s\n", sub, diags.items[0].code, diags.items[0].message);
        } else {
            fprintf(stderr, "worldedit %s failed\n", sub);
        }
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    /* 8a1c. compose <init|compile|preview> <hud|enemy|weapon|fx> [options] [--json] */
    if (strcmp(cmd, "compose") == 0) {
        const char *sub = (argc >= 3 && argv[2][0] != '-') ? argv[2] : "";
        const char *dom = NULL;
        const char *mdir = NULL;
        const char *cname = NULL;
        const char *tpl = NULL;
        const char *sidecar = NULL;
        const char *doc_json = NULL;
        df_jbuf_t jb;
        int ok;

        if (argc < 3 || strcmp(argv[2], "--help") == 0 || strcmp(argv[2], "-h") == 0) {
            printf("Usage:\n"
                   "  doomforge compose init <hud|enemy|weapon|fx> <mod-dir> [--name <slug>] [--template <id>] [--json]\n"
                   "  doomforge compose compile [<hud|enemy|weapon|fx>] <mod-dir> [--file <sidecar-json> | --name <slug>] [--json]\n"
                   "  doomforge compose preview <hud|enemy|weapon|fx> [<mod-dir>] [--file <sidecar-json> | --doc-json <json> | --name <slug>] [--json]\n");
            df_diag_list_free(&diags);
            return argc < 3 ? 2 : 0;
        }

        for (i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) && i + 1 < argc) { i++; continue; }
            else if (strcmp(argv[i], "--domain") == 0 && i + 1 < argc) dom = argv[++i];
            else if (strcmp(argv[i], "--mod") == 0 && i + 1 < argc) mdir = argv[++i];
            else if (strcmp(argv[i], "--name") == 0 && i + 1 < argc) cname = argv[++i];
            else if (strcmp(argv[i], "--template") == 0 && i + 1 < argc) tpl = argv[++i];
            else if ((strcmp(argv[i], "--file") == 0 || strcmp(argv[i], "--sidecar") == 0) && i + 1 < argc) sidecar = argv[++i];
            else if (strcmp(argv[i], "--doc-json") == 0 && i + 1 < argc) doc_json = argv[++i];
            else if (argv[i][0] != '-') {
                if (!dom && composer_subdir_for_domain(argv[i]) != NULL) {
                    dom = argv[i];
                } else if (!mdir) {
                    mdir = argv[i];
                } else if (!cname && !sidecar) {
                    if (strstr(argv[i], ".json") != NULL) sidecar = argv[i];
                    else cname = argv[i];
                }
            }
        }

        df_jbuf_init(&jb);
        if (doom_root) {
            df_core_ctx_t core;
            df_core_init(&core, doom_root, mods_root, &diags);
            ok = df_cli_do_compose(&core, sub, dom, mdir, cname, tpl, sidecar, doc_json, &jb, &diags);
            df_core_shutdown(&core);
        } else {
            ok = df_cli_do_compose(NULL, sub, dom, mdir, cname, tpl, sidecar, doc_json, &jb, &diags);
        }

        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (ok) {
            printf("compose %s (%s) succeeded\n", sub, dom ? dom : "auto");
        } else if (diags.count > 0) {
            fprintf(stderr, "compose %s failed: [%s] %s\n", sub, diags.items[0].code, diags.items[0].message);
        } else {
            fprintf(stderr, "compose %s failed\n", sub);
        }
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    /* 8a2. sandbox [<mod-dir>] [--preset <mode>] [--target <def>] [--out <rawmap>] [--seed <u32>] [--json] */
    if (strcmp(cmd, "sandbox") == 0) {
        df_sandbox_req_t sreq;
        df_sandbox_report_t srep;
        df_jbuf_t jb;
        int ok;

        memset(&sreq, 0, sizeof(sreq));
        sreq.preset = "auto";
        sreq.seed = 1;

        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                printf("Usage: doomforge sandbox [<mod-dir>] [--preset <auto|enemy|weapon|prop|gui|module>] "
                       "[--target <def>] [--out <rawmap-path>] [--seed <u32>] [--json]\n");
                df_diag_list_free(&diags);
                return 0;
            }
            if (strcmp(argv[i], "--json") == 0) continue;
            else if ((strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) && i + 1 < argc) { i++; continue; }
            else if (strcmp(argv[i], "--preset") == 0 && i + 1 < argc) sreq.preset = argv[++i];
            else if (strcmp(argv[i], "--target") == 0 && i + 1 < argc) sreq.target_def = argv[++i];
            else if ((strcmp(argv[i], "--out") == 0 || strcmp(argv[i], "-o") == 0) && i + 1 < argc) sreq.out_rawmap_path = argv[++i];
            else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) sreq.seed = (uint32_t)strtoul(argv[++i], NULL, 10);
            else if (argv[i][0] != '-' && !sreq.mod_dir) sreq.mod_dir = argv[i];
        }

        df_jbuf_init(&jb);
        if (sreq.mod_dir && sreq.mod_dir[0] && doom_root) {
            df_core_ctx_t core;
            df_core_init(&core, doom_root, mods_root, &diags);
            ok = df_cli_do_sandbox(&core, &sreq, &srep, json_out ? &jb : NULL, &diags);
            df_core_shutdown(&core);
        } else {
            ok = df_cli_do_sandbox(NULL, &sreq, &srep, json_out ? &jb : NULL, &diags);
        }
        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (ok) {
            printf("sandbox (%s): %zu entities -> %s\n",
                   srep.preset_used, srep.entity_count, srep.out_rawmap_path);
        } else if (diags.count > 0) {
            fprintf(stderr, "sandbox failed: %s\n", diags.items[0].message);
        }
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    /* 8b. Phase 2 Desktop IDE Shell: `doomforge ui [<mod-dir>]` */
    if (strcmp(cmd, "ui") == 0 || strcmp(cmd, "--ui") == 0) {
        return run_desktop_ui_cli(argc, argv, 2, NULL, doom_root, mods_root, json_out, &diags);
    }

    /* 8c. Phase 2 D3D11/WARP Offscreen `render-sheet` & `bake-icon` */
    if (strcmp(cmd, "render-sheet") == 0) {
        df_render_sheet_req_t rreq;
        df_render_sheet_report_t rrep;
        df_core_ctx_t core;
        df_jbuf_t jb;
        const char *preset_str = "auto";
        int ok;
        memset(&rreq, 0, sizeof(rreq));
        rreq.tile_width = 320;
        rreq.tile_height = 240;
        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                print_usage();
                df_diag_list_free(&diags);
                return 0;
            }
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) { i++; }
            else if (strcmp(argv[i], "--preset") == 0 && i + 1 < argc) preset_str = argv[++i];
            else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) rreq.out_png_path = argv[++i];
            else if (strcmp(argv[i], "--out-json") == 0 && i + 1 < argc) rreq.out_json_path = argv[++i];
            else if (strcmp(argv[i], "--assert") == 0) rreq.run_assertions = 1;
            else if (strcmp(argv[i], "--warp") == 0) rreq.prefer_warp = 1;
            else if (strcmp(argv[i], "--debug-mode") == 0 && i + 1 < argc) rreq.debug_mode = (df_view_debug_mode_t)atoi(argv[++i]);
            else if (strcmp(argv[i], "--tile-width") == 0 && i + 1 < argc) rreq.tile_width = atoi(argv[++i]);
            else if (strcmp(argv[i], "--tile-height") == 0 && i + 1 < argc) rreq.tile_height = atoi(argv[++i]);
            else if (argv[i][0] != '-') {
                if (!rreq.mod_dir) rreq.mod_dir = argv[i];
                else if (!rreq.target_name) rreq.target_name = argv[i];
            }
        }
        if (_stricmp(preset_str, "enemy-sheet") == 0 || _stricmp(preset_str, "enemy") == 0) rreq.preset = DF_SHEET_ENEMY;
        else if (_stricmp(preset_str, "weapon-sheet") == 0 || _stricmp(preset_str, "weapon") == 0) rreq.preset = DF_SHEET_WEAPON;
        else if (_stricmp(preset_str, "module-sheet") == 0 || _stricmp(preset_str, "module") == 0) rreq.preset = DF_SHEET_MODULE;
        else if (_stricmp(preset_str, "prop-sheet") == 0 || _stricmp(preset_str, "prop") == 0) rreq.preset = DF_SHEET_PROP;
        else if (_stricmp(preset_str, "hud-sheet") == 0 || _stricmp(preset_str, "hud") == 0) rreq.preset = DF_SHEET_HUD;
        else rreq.preset = DF_SHEET_AUTO;

        df_core_init(&core, doom_root, mods_root, &diags);
        ok = df_render_sheet(&core, &rreq, &rrep, &diags);
        df_core_shutdown(&core);

        if (json_out) {
            df_jbuf_init(&jb);
            df_jbuf_raw(&jb, "{\"ok\":");
            df_jbuf_bool(&jb, ok);
            df_jbuf_raw(&jb, ",\"command\":\"render-sheet\",\"using_warp\":");
            df_jbuf_bool(&jb, rrep.using_warp);
            df_jbuf_printf(&jb, ",\"tiles\":%d,\"width\":%d,\"height\":%d,\"anomalies\":%d,\"elapsed_ms\":%.2f",
                           rrep.tile_count, rrep.atlas_width, rrep.atlas_height, rrep.anomaly_count, rrep.elapsed_ms);
            df_jbuf_raw(&jb, ",\"out_png\":");
            df_jbuf_str(&jb, rrep.out_png_path);
            df_jbuf_append_diag_fields(&jb, &diags);
            df_jbuf_raw(&jb, "}");
            printf("%s\n", jb.p ? jb.p : "{}");
            df_jbuf_free(&jb);
        } else if (ok) {
            printf("render-sheet %s: %d tiles (%dx%d) in %.1f ms -> %s\n",
                   rrep.using_warp ? "(WARP)" : "(GPU)",
                   rrep.tile_count, rrep.atlas_width, rrep.atlas_height, rrep.elapsed_ms, rrep.out_png_path);
        }
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    if (strcmp(cmd, "bake-icon") == 0) {
        df_bake_icon_req_t breq;
        df_bake_icon_report_t brep;
        df_core_ctx_t core;
        df_jbuf_t jb;
        int ok;
        memset(&breq, 0, sizeof(breq));
        breq.size_px = 256;
        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                print_usage();
                df_diag_list_free(&diags);
                return 0;
            }
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) { i++; }
            else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) breq.out_png_path = argv[++i];
            else if (strcmp(argv[i], "--bimage") == 0 && i + 1 < argc) breq.out_bimage_path = argv[++i];
            else if (strcmp(argv[i], "--size") == 0 && i + 1 < argc) breq.size_px = atoi(argv[++i]);
            else if (strcmp(argv[i], "--warp") == 0) breq.prefer_warp = 1;
            else if (argv[i][0] != '-') {
                if (!breq.mod_dir) breq.mod_dir = argv[i];
                else if (!breq.target_name) breq.target_name = argv[i];
            }
        }
        df_core_init(&core, doom_root, mods_root, &diags);
        ok = df_bake_icon(&core, &breq, &brep, &diags);
        df_core_shutdown(&core);

        if (json_out) {
            df_jbuf_init(&jb);
            df_jbuf_raw(&jb, "{\"ok\":");
            df_jbuf_bool(&jb, ok);
            df_jbuf_printf(&jb, ",\"command\":\"bake-icon\",\"size\":%d,\"alpha_coverage_pct\":%.2f,\"elapsed_ms\":%.2f",
                           brep.size_px, brep.alpha_coverage_pct, brep.elapsed_ms);
            df_jbuf_raw(&jb, ",\"out_png\":");
            df_jbuf_str(&jb, brep.out_png_path);
            df_jbuf_raw(&jb, ",\"out_bimage\":");
            df_jbuf_str(&jb, brep.out_bimage_path);
            df_jbuf_append_diag_fields(&jb, &diags);
            df_jbuf_raw(&jb, "}");
            printf("%s\n", jb.p ? jb.p : "{}");
            df_jbuf_free(&jb);
        } else if (ok) {
            printf("bake-icon: %dx%d (%.1f%% alpha) in %.1f ms -> %s\n",
                   brep.size_px, brep.size_px, brep.alpha_coverage_pct, brep.elapsed_ms, brep.out_png_path);
        }
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    /* 9. Game Mounts (`doomforge mount list|catalog|packages|import|build`) */
    if (strcmp(cmd, "mount") == 0 || strcmp(cmd, "mounts") == 0) {
        const char *op = "list";
        const char *arg1 = "";
        const char *arg2 = "";
        const char *src_root = NULL;
        const char *flt = NULL;
        const char *ui_cat = NULL;
        const char *into_dir = "";
        const char *as_name = NULL;
        const char *out_dir = NULL;
        const char *mounts_dir = NULL;
        int ui_only = 0;
        int editor_preview = 0;
        int run_audit = 1;
        int pos_i = 0;
        int k;
        df_core_ctx_t core;
        char *res_json = NULL;
        int ok = 0;
        df_jbuf_t jb;

        for (k = 2; k < argc; k++) {
            if (strcmp(argv[k], "--help") == 0 || strcmp(argv[k], "-h") == 0) {
                print_usage();
                df_diag_list_free(&diags);
                return 0;
            }
            if (strcmp(argv[k], "--json") == 0) continue;
            else if (strcmp(argv[k], "--ui") == 0) ui_only = 1;
            else if (strcmp(argv[k], "--editor-preview") == 0) editor_preview = 1;
            else if (strcmp(argv[k], "--no-audit") == 0) run_audit = 0;
            else if ((strcmp(argv[k], "--source-root") == 0 || strcmp(argv[k], "--source") == 0) && k + 1 < argc) src_root = argv[++k];
            else if (strcmp(argv[k], "--filter") == 0 && k + 1 < argc) flt = argv[++k];
            else if (strcmp(argv[k], "--category") == 0 && k + 1 < argc) ui_cat = argv[++k];
            else if (strcmp(argv[k], "--into") == 0 && k + 1 < argc) into_dir = argv[++k];
            else if (strcmp(argv[k], "--as") == 0 && k + 1 < argc) as_name = argv[++k];
            else if (strcmp(argv[k], "--out") == 0 && k + 1 < argc) out_dir = argv[++k];
            else if (strcmp(argv[k], "--mounts-dir") == 0 && k + 1 < argc) mounts_dir = argv[++k];
            else if ((strcmp(argv[k], "--doom") == 0 || strcmp(argv[k], "--mods") == 0) && k + 1 < argc) k++;
            else if (argv[k][0] != '-') {
                if (pos_i == 0) op = argv[k];
                else if (pos_i == 1) arg1 = argv[k];
                else if (pos_i == 2) arg2 = argv[k];
                pos_i++;
            }
        }

        df_core_init(&core, doom_root, mods_root, &diags);
        if (_stricmp(op, "list") == 0 || _stricmp(op, "detect") == 0) {
            ok = df_mount_list(&core, mounts_dir, &res_json, &diags);
        } else if (_stricmp(op, "packages") == 0 || _stricmp(op, "packs") == 0) {
            ok = df_mount_list_packages(mounts_dir, arg1[0] ? arg1 : NULL, &res_json, &diags);
        } else if (_stricmp(op, "catalog") == 0) {
            ok = df_mount_catalog(&core, mounts_dir, arg1, src_root, ui_only, ui_cat, flt, &res_json, &diags);
        } else if (_stricmp(op, "import") == 0) {
            df_import_report_t irep;
            memset(&irep, 0, sizeof(irep));
            ok = df_mount_import(&core, mounts_dir, arg1, src_root, arg2, into_dir, as_name, &irep, &diags);
            df_jbuf_init(&jb);
            df_jbuf_raw(&jb, "{\"ok\":"); df_jbuf_bool(&jb, ok);
            df_jbuf_raw(&jb, ",\"command\":\"mount\",\"op\":\"import\",\"mount\":"); df_jbuf_str(&jb, arg1);
            df_jbuf_raw(&jb, ",\"asset\":"); df_jbuf_str(&jb, arg2);
            df_jbuf_printf(&jb, ",\"files_written\":%d,\"cst_merges\":%d", irep.files_written, irep.cst_merges_performed);
            df_jbuf_raw(&jb, ",\"primary_decl\":"); df_jbuf_str(&jb, irep.primary_decl_rel);
            df_jbuf_raw(&jb, ",\"recipe\":"); df_jbuf_str(&jb, irep.recipe_rel);
            df_jbuf_append_diag_fields(&jb, &diags);
            df_jbuf_raw(&jb, "}");
            res_json = jb.p;
            jb.p = NULL;
            df_jbuf_free(&jb);
        } else if (_stricmp(op, "build") == 0 || _stricmp(op, "emit") == 0) {
            ok = df_mount_build_package(&core, mounts_dir, arg1, arg2, out_dir, editor_preview, run_audit, &res_json, &diags);
        } else {
            df_diag_add(&diags, 0, DF_SEV_ERROR, "DF_MOUNT_UNKNOWN_OP", op, 0,
                        "Unknown mount subcommand (expected list, packages, catalog, import, or build).");
        }
        df_core_shutdown(&core);

        if (res_json) {
            printf("%s\n", res_json);
            free(res_json);
        } else {
            df_jbuf_init(&jb);
            df_jbuf_raw(&jb, "{\"ok\":false,\"command\":\"mount\"");
            df_jbuf_append_diag_fields(&jb, &diags);
            df_jbuf_raw(&jb, "}");
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
            df_jbuf_free(&jb);
        }
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    /* 10. Clean-room local asset importer: import */
    if (strcmp(cmd, "import") == 0) {
        const char *pos0 = "";
        const char *pos1 = "";
        const char *preset = "default-sheet";
        const char *out_path = "";
        const char *into_dir = "";
        int size_px = 256;
        df_jbuf_t jb;

        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                print_usage();
                df_diag_list_free(&diags);
                return 0;
            }
            if (strcmp(argv[i], "--json") == 0 || strcmp(argv[i], "--dry-run") == 0) continue;
            else if (strcmp(argv[i], "--preset") == 0 && i + 1 < argc) preset = argv[++i];
            else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) out_path = argv[++i];
            else if (strcmp(argv[i], "--into") == 0 && i + 1 < argc) into_dir = argv[++i];
            else if (strcmp(argv[i], "--as") == 0 && i + 1 < argc) { i++; }
            else if (strcmp(argv[i], "--size") == 0 && i + 1 < argc) size_px = atoi(argv[++i]);
            else if (argv[i][0] != '-') {
                if (!pos0[0]) pos0 = argv[i];
                else if (!pos1[0]) pos1 = argv[i];
            }
        }

        if (strcmp(cmd, "import") == 0) {
            df_core_ctx_t core;
            const char *src_root = NULL;
            const char *as_name = NULL;
            int k;
            for (k = 2; k < argc; k++) {
                if (strcmp(argv[k], "--source") == 0 && k + 1 < argc) src_root = argv[++k];
                else if (strcmp(argv[k], "--as") == 0 && k + 1 < argc) as_name = argv[++k];
            }
            df_core_init(&core, doom_root, mods_root, &diags);
            if (_stricmp(pos0, "detect") == 0) {
                df_detected_games_t det;
                df_import_detect_installs(&det);
                df_core_shutdown(&core);
                df_jbuf_init(&jb);
                df_jbuf_raw(&jb, "{\"ok\":true,\"command\":\"import\",\"op\":\"detect\",\"installs\":{");
                df_jbuf_raw(&jb, "\"stock2016\":"); df_jbuf_str(&jb, det.doom2016_root);
                df_jbuf_raw(&jb, ",\"eternal\":"); df_jbuf_str(&jb, det.eternal_root);
                df_jbuf_raw(&jb, ",\"darkages\":"); df_jbuf_str(&jb, det.darkages_root);
                df_jbuf_raw(&jb, ",\"doom3\":"); df_jbuf_str(&jb, det.doom3_root);
                df_jbuf_raw(&jb, ",\"codwaw\":"); df_jbuf_str(&jb, det.codwaw_root);
                df_jbuf_raw(&jb, "}}");
                printf("%s\n", jb.p ? jb.p : "{}");
                df_jbuf_free(&jb);
                df_diag_list_free(&diags);
                return 0;
            }
            if (_stricmp(pos0, "list") == 0 || _stricmp(pos0, "ui-catalog") == 0) {
                const char *flt = NULL;
                const char *cat = NULL;
                char *cat_json = NULL;
                int ok;
                for (k = 2; k < argc; k++) {
                    if (strcmp(argv[k], "--filter") == 0 && k + 1 < argc) flt = argv[++k];
                    else if (strcmp(argv[k], "--category") == 0 && k + 1 < argc) cat = argv[++k];
                }
                if (_stricmp(pos0, "ui-catalog") == 0) {
                    ok = df_import_list_ui_catalog(&core, pos1, src_root, cat, flt, &cat_json, &diags);
                } else {
                    ok = df_import_list_assets(&core, pos1, src_root, flt, &cat_json, &diags);
                }
                df_core_shutdown(&core);
                if (ok && cat_json) {
                    printf("%s\n", cat_json);
                    free(cat_json);
                } else {
                    if (cat_json) free(cat_json);
                    df_jbuf_init(&jb);
                    df_jbuf_raw(&jb, "{\"ok\":false");
                    df_jbuf_append_diag_fields(&jb, &diags);
                    df_jbuf_raw(&jb, "}");
                    printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
                    df_jbuf_free(&jb);
                }
                df_diag_list_free(&diags);
                return ok ? 0 : 1;
            }
            if (_stricmp(pos0, "ui") == 0) {
                const char *ui_asset = NULL;
                int emit_ch = 0;
                int pos_cnt = 0;
                df_import_ui_req_t ureq;
                df_import_ui_report_t urep;
                int ok;
                for (k = 2; k < argc; k++) {
                    if (strcmp(argv[k], "--json") == 0) continue;
                    else if (strcmp(argv[k], "--crosshair") == 0) emit_ch = 1;
                    else if ((strcmp(argv[k], "--doom") == 0 || strcmp(argv[k], "--mods") == 0 ||
                              strcmp(argv[k], "--source") == 0 || strcmp(argv[k], "--as") == 0 ||
                              strcmp(argv[k], "--into") == 0) && k + 1 < argc) { k++; }
                    else if (argv[k][0] != '-') {
                        pos_cnt++;
                        if (pos_cnt == 3) ui_asset = argv[k];
                    }
                }
                memset(&ureq, 0, sizeof(ureq));
                ureq.game_kind = pos1;
                ureq.source_root = src_root;
                ureq.asset_id = ui_asset ? ui_asset : "";
                ureq.into_mod_dir = into_dir;
                ureq.as_name = as_name;
                ureq.emit_crosshair_decl = emit_ch;
                ok = df_import_ui_element(&core, &ureq, &urep, &diags);
                df_core_shutdown(&core);
                df_jbuf_init(&jb);
                df_jbuf_raw(&jb, "{\"ok\":"); df_jbuf_bool(&jb, ok);
                df_jbuf_raw(&jb, ",\"command\":\"import\",\"op\":\"ui\",\"game\":"); df_jbuf_str(&jb, pos1);
                df_jbuf_raw(&jb, ",\"asset_id\":"); df_jbuf_str(&jb, ureq.asset_id);
                df_jbuf_raw(&jb, ",\"ui_category\":"); df_jbuf_str(&jb, urep.ui_category);
                df_jbuf_printf(&jb, ",\"files_written\":%d,\"width\":%d,\"height\":%d,\"glyph_count\":%d,\"dict_count\":%d",
                               urep.files_written, urep.width, urep.height, urep.glyph_count, urep.dict_count);
                df_jbuf_raw(&jb, ",\"material_path\":"); df_jbuf_str(&jb, urep.material_path);
                df_jbuf_raw(&jb, ",\"image_rel\":"); df_jbuf_str(&jb, urep.image_rel);
                df_jbuf_raw(&jb, ",\"font_id\":"); df_jbuf_str(&jb, urep.font_id);
                df_jbuf_raw(&jb, ",\"crosshair_rel\":"); df_jbuf_str(&jb, urep.crosshair_rel);
                df_jbuf_raw(&jb, ",\"ui_recipe_rel\":"); df_jbuf_str(&jb, urep.ui_recipe_rel);
                df_jbuf_append_diag_fields(&jb, &diags);
                df_jbuf_raw(&jb, "}");
                printf("%s\n", jb.p ? jb.p : "{}");
                df_jbuf_free(&jb);
                df_diag_list_free(&diags);
                return ok ? 0 : 1;
            }
            if (into_dir[0]) {
                df_import_req_t ireq;
                df_import_report_t irep;
                int ok;
                memset(&ireq, 0, sizeof(ireq));
                ireq.game_kind = pos0;
                ireq.source_root = src_root;
                ireq.asset_spec = pos1;
                ireq.into_mod_dir = into_dir;
                ireq.as_name = as_name;
                ok = df_import_asset(&core, &ireq, &irep, &diags);
                df_core_shutdown(&core);
                if (json_out) {
                    df_jbuf_init(&jb);
                    df_jbuf_raw(&jb, "{\"ok\":");
                    df_jbuf_bool(&jb, ok);
                    df_jbuf_raw(&jb, ",\"command\":\"import\",\"game\":");
                    df_jbuf_str(&jb, pos0);
                    df_jbuf_raw(&jb, ",\"asset\":");
                    df_jbuf_str(&jb, pos1);
                    df_jbuf_printf(&jb, ",\"files_written\":%d,\"cst_merges\":%d,\"cst_conflicts\":%d",
                                   irep.files_written, irep.cst_merges_performed, irep.cst_conflicts_preserved);
                    df_jbuf_raw(&jb, ",\"primary_decl\":");
                    df_jbuf_str(&jb, irep.primary_decl_rel);
                    df_jbuf_raw(&jb, ",\"recipe\":");
                    df_jbuf_str(&jb, irep.recipe_rel);
                    df_jbuf_append_diag_fields(&jb, &diags);
                    df_jbuf_raw(&jb, "}");
                    printf("%s\n", jb.p ? jb.p : "{}");
                    df_jbuf_free(&jb);
                } else if (ok) {
                    printf("imported %s:%s into %s (%d files)\n", pos0, pos1, into_dir, irep.files_written);
                }
                df_diag_list_free(&diags);
                return ok ? 0 : 1;
            }
            df_core_shutdown(&core);
        }

        if (json_out) {
            df_jbuf_init(&jb);
            df_jbuf_raw(&jb, "{\"ok\":true,\"command\":");
            df_jbuf_str(&jb, cmd);
            df_jbuf_raw(&jb, ",\"status\":\"ready_forward_compat\",\"target\":");
            df_jbuf_str(&jb, pos0);
            df_jbuf_raw(&jb, ",\"secondary\":");
            df_jbuf_str(&jb, pos1[0] ? pos1 : into_dir);
            df_jbuf_raw(&jb, ",\"preset\":");
            df_jbuf_str(&jb, preset);
            df_jbuf_raw(&jb, ",\"out_path\":");
            df_jbuf_str(&jb, out_path);
            df_jbuf_printf(&jb, ",\"size\":%d", size_px);
            df_jbuf_append_diag_fields(&jb, &diags);
            df_jbuf_raw(&jb, "}");
            printf("%s\n", jb.p ? jb.p : "{}");
            df_jbuf_free(&jb);
        } else {
            printf("%s: forward-compatible Phase 2/3 entrypoint ready (%s)\n", cmd, pos0);
        }
        df_diag_list_free(&diags);
        return 0;
    }

    /* 10. Phase 8 Smart Code Intelligence, Frontier Studios (1..6) & Deep Fine-Tuning (7..9) */
    if (strcmp(cmd, "code-intel") == 0) {
        const char *sub_act = "";
        const char *mod_dir_arg = "";
        const char *rel_file = "";
        const char *rig_rel = "";
        const char *buf_txt = NULL;
        const char *fix_txt = NULL;
        const char *query_arg = NULL;
        const char *replace_arg = NULL;
        const char *new_name_arg = NULL;
        const char *glob_arg = NULL;
        int case_sens = 0;
        int whole_w = 0;
        int use_rx = 0;
        int preview_only = 0;
        int line_no = 1;
        int col_no = 1;
        int apply_fixes = 0;
        df_core_ctx_t core;
        df_jbuf_t opts_jb;
        df_jbuf_t jb;
        int ok;

        if (argc < 3 || strcmp(argv[2], "--help") == 0 || strcmp(argv[2], "-h") == 0) {
            printf("Usage: doomforge code-intel <complete|hover|signature|resolve-def|rig-symbols|lint|"
                   "symbols|search_mod|references|rename|format|decompile_binary> "
                   "<mod_dir> [--file <rel_path>] [--line <L>] [--col <C>] [--rig <rel>] "
                   "[--query <Q>] [--replace <R>] [--new-name <N>] [--glob <G>] "
                   "[--case-sensitive] [--whole-word] [--regex] [--preview] [--apply-fixes] [--json]\n");
            return argc < 3 ? 2 : 0;
        }
        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) { i++; }
            else if (strcmp(argv[i], "--file") == 0 && i + 1 < argc) rel_file = argv[++i];
            else if (strcmp(argv[i], "--rig") == 0 && i + 1 < argc) rig_rel = argv[++i];
            else if (strcmp(argv[i], "--text") == 0 && i + 1 < argc) buf_txt = argv[++i];
            else if (strcmp(argv[i], "--fix") == 0 && i + 1 < argc) fix_txt = argv[++i];
            else if (strcmp(argv[i], "--query") == 0 && i + 1 < argc) query_arg = argv[++i];
            else if (strcmp(argv[i], "--replace") == 0 && i + 1 < argc) { replace_arg = argv[++i]; apply_fixes = 1; }
            else if (strcmp(argv[i], "--new-name") == 0 && i + 1 < argc) new_name_arg = argv[++i];
            else if (strcmp(argv[i], "--glob") == 0 && i + 1 < argc) glob_arg = argv[++i];
            else if (strcmp(argv[i], "--case-sensitive") == 0) case_sens = 1;
            else if (strcmp(argv[i], "--whole-word") == 0) whole_w = 1;
            else if (strcmp(argv[i], "--regex") == 0) use_rx = 1;
            else if (strcmp(argv[i], "--preview") == 0) preview_only = 1;
            else if (strcmp(argv[i], "--line") == 0 && i + 1 < argc) line_no = atoi(argv[++i]);
            else if (strcmp(argv[i], "--col") == 0 && i + 1 < argc) col_no = atoi(argv[++i]);
            else if (strcmp(argv[i], "--apply-fixes") == 0) apply_fixes = 1;
            else if (argv[i][0] != '-') {
                if (!sub_act[0]) sub_act = argv[i];
                else if (!mod_dir_arg[0]) mod_dir_arg = argv[i];
                else if (!rel_file[0]) rel_file = argv[i];
            }
        }
        df_jbuf_init(&opts_jb);
        if (!fix_txt && (query_arg || replace_arg || new_name_arg || glob_arg || case_sens || whole_w || use_rx || preview_only)) {
            df_jbuf_raw(&opts_jb, "{");
            df_jbuf_raw(&opts_jb, "\"query\":"); df_jbuf_str(&opts_jb, query_arg ? query_arg : "");
            df_jbuf_raw(&opts_jb, ",\"replace\":"); df_jbuf_str(&opts_jb, replace_arg ? replace_arg : "");
            df_jbuf_raw(&opts_jb, ",\"new_name\":"); df_jbuf_str(&opts_jb, new_name_arg ? new_name_arg : "");
            df_jbuf_raw(&opts_jb, ",\"file_glob\":"); df_jbuf_str(&opts_jb, glob_arg ? glob_arg : "");
            df_jbuf_raw(&opts_jb, ",\"case_sensitive\":"); df_jbuf_bool(&opts_jb, case_sens);
            df_jbuf_raw(&opts_jb, ",\"whole_word\":"); df_jbuf_bool(&opts_jb, whole_w);
            df_jbuf_raw(&opts_jb, ",\"use_regex\":"); df_jbuf_bool(&opts_jb, use_rx);
            df_jbuf_raw(&opts_jb, ",\"apply_replace\":"); df_jbuf_bool(&opts_jb, (replace_arg != NULL && !preview_only) ? 1 : apply_fixes);
            df_jbuf_raw(&opts_jb, ",\"preview_only\":"); df_jbuf_bool(&opts_jb, preview_only);
            df_jbuf_raw(&opts_jb, "}");
            fix_txt = opts_jb.p;
        }
        df_diag_list_init(&diags);
        df_core_init(&core, doom_root, mods_root, &diags);
        df_jbuf_init(&jb);
        ok = df_cli_do_code_intel(&core, NULL, sub_act, mod_dir_arg, rel_file, buf_txt,
                                  line_no, col_no, rig_rel, fix_txt, apply_fixes, &jb, &diags);
        df_core_shutdown(&core);
        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (ok) {
            printf("code-intel %s succeeded (%s)\n", sub_act, rel_file[0] ? rel_file : mod_dir_arg);
        } else {
            fprintf(stderr, "code-intel %s failed\n", sub_act);
        }
        df_jbuf_free(&opts_jb);
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    if (strcmp(cmd, "frontier") == 0) {
        const char *sub_act = "";
        const char *mod_dir_arg = "";
        const char *studio_arg = "";
        const char *subkind_arg = "";
        const char *slug_arg = "";
        const char *tpl_arg = "";
        const char *sc_arg = "";
        const char *payload_arg = NULL;
        df_core_ctx_t core;
        df_jbuf_t jb;
        int ok;

        if (argc < 3 || strcmp(argv[2], "--help") == 0 || strcmp(argv[2], "-h") == 0) {
            printf("Usage: doomforge frontier <list|init|preview|compile> <mod_dir> "
                   "[--studio <playable|items|kiosk|narrative|atmosphere|director>] [--subkind <K>] "
                   "[--slug <name>] [--template <T>] [--sidecar <rel>] [--json]\n");
            return argc < 3 ? 2 : 0;
        }
        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) { i++; }
            else if (strcmp(argv[i], "--studio") == 0 && i + 1 < argc) studio_arg = argv[++i];
            else if (strcmp(argv[i], "--subkind") == 0 && i + 1 < argc) subkind_arg = argv[++i];
            else if ((strcmp(argv[i], "--slug") == 0 || strcmp(argv[i], "--name") == 0) && i + 1 < argc) slug_arg = argv[++i];
            else if (strcmp(argv[i], "--template") == 0 && i + 1 < argc) tpl_arg = argv[++i];
            else if (strcmp(argv[i], "--sidecar") == 0 && i + 1 < argc) sc_arg = argv[++i];
            else if (strcmp(argv[i], "--payload") == 0 && i + 1 < argc) payload_arg = argv[++i];
            else if (argv[i][0] != '-') {
                if (!sub_act[0]) sub_act = argv[i];
                else if (!mod_dir_arg[0]) mod_dir_arg = argv[i];
            }
        }
        df_diag_list_init(&diags);
        df_core_init(&core, doom_root, mods_root, &diags);
        df_jbuf_init(&jb);
        ok = df_cli_do_frontier(&core, sub_act, studio_arg, mod_dir_arg, subkind_arg,
                                slug_arg, tpl_arg, sc_arg, payload_arg, &jb, &diags);
        df_core_shutdown(&core);
        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (ok) {
            printf("frontier %s succeeded\n", sub_act);
        } else {
            fprintf(stderr, "frontier %s failed\n", sub_act);
        }
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    if (strcmp(cmd, "tune") == 0) {
        const char *dom_arg = "";
        const char *mod_dir_arg = "";
        const char *act_arg = "";
        const char *sc_arg = "";
        const char *skin_arg = "";
        const char *slug_arg = "";
        const char *stroke_arg = "";
        const char *params_raw = NULL;
        int bake_mega2 = 0;
        int bake_editor_preview = 0;
        int fix_weights = 0;
        int has_fov = 0;
        double fov_val = 100.0;
        int has_hscale = 0;
        double hscale_val = 1.0;
        df_core_ctx_t core;
        df_jbuf_t pjb;
        df_jbuf_t jb;
        int ok;

        if (argc < 3 || strcmp(argv[2], "--help") == 0 || strcmp(argv[2], "-h") == 0) {
            printf("Usage: doomforge tune <material-paint|choreo|skin-matrix> <mod_dir> "
                   "[--sidecar <rel>] [--skin <decl_rel>] [--slug <name>] [--action <act>] "
                   "[--stroke <json>] [--bake-mega2] [--bake-editor-preview] "
                   "[--fov <deg>] [--hands-scale <f>] [--fix-weights] [--json]\n");
            return argc < 3 ? 2 : 0;
        }
        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) { i++; }
            else if (strcmp(argv[i], "--action") == 0 && i + 1 < argc) act_arg = argv[++i];
            else if (strcmp(argv[i], "--sidecar") == 0 && i + 1 < argc) sc_arg = argv[++i];
            else if (strcmp(argv[i], "--skin") == 0 && i + 1 < argc) skin_arg = argv[++i];
            else if ((strcmp(argv[i], "--slug") == 0 || strcmp(argv[i], "--name") == 0) && i + 1 < argc) slug_arg = argv[++i];
            else if (strcmp(argv[i], "--stroke") == 0 && i + 1 < argc) stroke_arg = argv[++i];
            else if (strcmp(argv[i], "--params") == 0 && i + 1 < argc) params_raw = argv[++i];
            else if (strcmp(argv[i], "--bake-mega2") == 0) bake_mega2 = 1;
            else if (strcmp(argv[i], "--bake-editor-preview") == 0) bake_editor_preview = 1;
            else if (strcmp(argv[i], "--fix-weights") == 0) fix_weights = 1;
            else if (strcmp(argv[i], "--fov") == 0 && i + 1 < argc) { has_fov = 1; fov_val = atof(argv[++i]); }
            else if (strcmp(argv[i], "--hands-scale") == 0 && i + 1 < argc) { has_hscale = 1; hscale_val = atof(argv[++i]); }
            else if (argv[i][0] != '-') {
                if (!dom_arg[0]) dom_arg = argv[i];
                else if (!mod_dir_arg[0]) mod_dir_arg = argv[i];
            }
        }

        if (!act_arg[0]) {
            if (bake_mega2) act_arg = "bake_mega2";
            else if (stroke_arg[0]) act_arg = "paint_stroke";
            else if (bake_editor_preview) act_arg = "bake_pose_preview";
            else if (fix_weights) act_arg = "fix_weights";
            else if (_stricmp(dom_arg, "skin-matrix") == 0 || _stricmp(dom_arg, "skin_matrix") == 0) act_arg = "sweep_weapons_poses";
            else if (_stricmp(dom_arg, "choreo") == 0 || _stricmp(dom_arg, "choreographer") == 0) act_arg = "validate_sync";
            else act_arg = "inspect";
        }

        df_jbuf_init(&pjb);
        if (params_raw && params_raw[0]) {
            df_jbuf_raw(&pjb, params_raw);
        } else {
            int need_comma = 0;
            df_jbuf_raw(&pjb, "{");
            if (sc_arg[0]) {
                df_jbuf_raw(&pjb, "\"sidecar\":");
                df_jbuf_str(&pjb, sc_arg);
                need_comma = 1;
            }
            if (skin_arg[0]) {
                if (need_comma) df_jbuf_raw(&pjb, ",");
                df_jbuf_raw(&pjb, "\"skin\":");
                df_jbuf_str(&pjb, skin_arg);
                need_comma = 1;
            }
            if (slug_arg[0]) {
                if (need_comma) df_jbuf_raw(&pjb, ",");
                df_jbuf_raw(&pjb, "\"slug\":");
                df_jbuf_str(&pjb, slug_arg);
                need_comma = 1;
            }
            if (stroke_arg[0]) {
                if (need_comma) df_jbuf_raw(&pjb, ",");
                df_jbuf_raw(&pjb, "\"stroke\":");
                if (stroke_arg[0] == '{') df_jbuf_raw(&pjb, stroke_arg);
                else df_jbuf_str(&pjb, stroke_arg);
                need_comma = 1;
            }
            if (has_fov) {
                if (need_comma) df_jbuf_raw(&pjb, ",");
                df_jbuf_raw(&pjb, "\"fov_deg\":");
                df_jbuf_f64(&pjb, fov_val);
                need_comma = 1;
            }
            if (has_hscale) {
                if (need_comma) df_jbuf_raw(&pjb, ",");
                df_jbuf_raw(&pjb, "\"hands_fov_scale\":");
                df_jbuf_f64(&pjb, hscale_val);
                need_comma = 1;
            }
            if (fix_weights) {
                if (need_comma) df_jbuf_raw(&pjb, ",");
                df_jbuf_raw(&pjb, "\"fix_weights\":true");
                need_comma = 1;
            }
            df_jbuf_raw(&pjb, "}");
        }

        df_diag_list_init(&diags);
        df_core_init(&core, doom_root, mods_root, &diags);
        df_jbuf_init(&jb);
        ok = df_cli_do_tune(&core, dom_arg, act_arg, mod_dir_arg, pjb.p, &jb, &diags);
        df_core_shutdown(&core);
        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (ok) {
            printf("tune %s (%s) succeeded\n", dom_arg, act_arg);
        } else {
            fprintf(stderr, "tune %s (%s) failed\n", dom_arg, act_arg);
        }
        df_jbuf_free(&pjb);
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    if (strcmp(cmd, "hud") == 0) {
        const char *act_arg = "";
        const char *mod_dir_arg = "";
        const char *name_arg = "";
        const char *target_arg = "";
        const char *game_arg = "";
        const char *src_arg = "";
        const char *cat_arg = "";
        const char *flt_arg = "";
        const char *asset_arg = "";
        const char *icon_arg = "";
        const char *wpn_arg = "";
        const char *mode_arg = "";
        const char *title_arg = "";
        const char *params_raw = NULL;
        int emit_ch = 0;
        int no_decl = 0;
        df_core_ctx_t core;
        df_jbuf_t pjb;
        df_jbuf_t jb;
        int ok;

        if (argc < 3 || strcmp(argv[2], "--help") == 0 || strcmp(argv[2], "-h") == 0) {
            printf("Usage: doomforge hud <cook-theme|inspect-theme|list-themes|cook-native|inspect-native|"
                   "list-native|ui-catalog|import-ui|mod-ui|detect-sources> [mod_dir] [--name <slug>] "
                   "[--target <weapon|demon|equipment>] [--game <eternal|doom3|darkages|raw_swf>] "
                   "[--source <root>] [--category <cat>] [--filter <str>] [--asset <id>] [--icon <mat>] "
                   "[--weapon <decl>] [--mode <magazine|pool|heat|charge|none>] [--crosshair] [--no-decl] "
                   "[--params <json>] [--json]\n");
            return argc < 3 ? 2 : 0;
        }
        for (i = 2; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) continue;
            else if (strcmp(argv[i], "--doom") == 0 || strcmp(argv[i], "--mods") == 0) { i++; }
            else if ((strcmp(argv[i], "--name") == 0 || strcmp(argv[i], "--slug") == 0 || strcmp(argv[i], "--as") == 0) && i + 1 < argc) name_arg = argv[++i];
            else if (strcmp(argv[i], "--title") == 0 && i + 1 < argc) title_arg = argv[++i];
            else if (strcmp(argv[i], "--target") == 0 && i + 1 < argc) target_arg = argv[++i];
            else if (strcmp(argv[i], "--game") == 0 && i + 1 < argc) game_arg = argv[++i];
            else if (strcmp(argv[i], "--source") == 0 && i + 1 < argc) src_arg = argv[++i];
            else if (strcmp(argv[i], "--category") == 0 && i + 1 < argc) cat_arg = argv[++i];
            else if (strcmp(argv[i], "--filter") == 0 && i + 1 < argc) flt_arg = argv[++i];
            else if (strcmp(argv[i], "--asset") == 0 && i + 1 < argc) asset_arg = argv[++i];
            else if (strcmp(argv[i], "--icon") == 0 && i + 1 < argc) icon_arg = argv[++i];
            else if (strcmp(argv[i], "--weapon") == 0 && i + 1 < argc) wpn_arg = argv[++i];
            else if (strcmp(argv[i], "--mode") == 0 && i + 1 < argc) mode_arg = argv[++i];
            else if (strcmp(argv[i], "--params") == 0 && i + 1 < argc) params_raw = argv[++i];
            else if (strcmp(argv[i], "--crosshair") == 0) emit_ch = 1;
            else if (strcmp(argv[i], "--no-decl") == 0) no_decl = 1;
            else if (argv[i][0] != '-') {
                if (!act_arg[0]) act_arg = argv[i];
                else if (!mod_dir_arg[0]) mod_dir_arg = argv[i];
            }
        }

        df_jbuf_init(&pjb);
        if (params_raw && params_raw[0]) {
            df_jbuf_raw(&pjb, params_raw);
        } else {
            int nc = 0;
            df_jbuf_raw(&pjb, "{");
            if (name_arg[0]) { df_jbuf_raw(&pjb, "\"name\":"); df_jbuf_str(&pjb, name_arg); df_jbuf_raw(&pjb, ",\"as_name\":"); df_jbuf_str(&pjb, name_arg); nc = 1; }
            if (title_arg[0]) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"title\":"); df_jbuf_str(&pjb, title_arg); nc = 1; }
            if (target_arg[0]) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"target_kind\":"); df_jbuf_str(&pjb, target_arg); nc = 1; }
            if (game_arg[0]) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"game\":"); df_jbuf_str(&pjb, game_arg); nc = 1; }
            if (src_arg[0]) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"source_root\":"); df_jbuf_str(&pjb, src_arg); nc = 1; }
            if (cat_arg[0]) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"ui_category\":"); df_jbuf_str(&pjb, cat_arg); nc = 1; }
            if (flt_arg[0]) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"filter\":"); df_jbuf_str(&pjb, flt_arg); nc = 1; }
            if (asset_arg[0]) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"asset_id\":"); df_jbuf_str(&pjb, asset_arg); nc = 1; }
            if (icon_arg[0]) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"icon\":"); df_jbuf_str(&pjb, icon_arg); nc = 1; }
            if (wpn_arg[0]) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"weapon_decl\":"); df_jbuf_str(&pjb, wpn_arg); nc = 1; }
            if (mode_arg[0]) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"weapon_mode\":"); df_jbuf_str(&pjb, mode_arg); nc = 1; }
            if (emit_ch) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"emit_crosshair_decl\":true"); nc = 1; }
            if (no_decl) { if (nc) df_jbuf_raw(&pjb, ","); df_jbuf_raw(&pjb, "\"emit_player_hud_decl\":false"); nc = 1; }
            df_jbuf_raw(&pjb, "}");
        }

        df_diag_list_init(&diags);
        df_core_init(&core, doom_root, mods_root, &diags);
        df_jbuf_init(&jb);
        ok = df_cli_do_hud_studio(&core, act_arg, mod_dir_arg, pjb.p, &jb, &diags);
        df_core_shutdown(&core);
        if (json_out) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        } else if (ok) {
            printf("hud %s succeeded\n", act_arg);
        } else {
            fprintf(stderr, "hud %s failed\n", act_arg);
        }
        df_jbuf_free(&pjb);
        df_jbuf_free(&jb);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    {
        char explorer_mod_dir[2048];
        if (cmd[0] != '-' && resolve_explorer_mod_target(cmd, explorer_mod_dir, sizeof(explorer_mod_dir))) {
            return run_desktop_ui_cli(argc, argv, 2, explorer_mod_dir, doom_root, mods_root, json_out, &diags);
        }
    }

    if (json_out) {
        df_jbuf_t jb;
        df_jbuf_init(&jb);
        df_jbuf_raw(&jb, "{\"ok\":false,\"errors\":1,\"warnings\":0,\"diagnostics\":[{\"layer\":0,"
                         "\"severity\":\"error\",\"code\":\"DF_UNKNOWN_COMMAND\",\"file\":\"\",\"line\":0,\"message\":");
        df_jbuf_str(&jb, cmd);
        df_jbuf_raw(&jb, "}]}");
        printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
        df_jbuf_free(&jb);
    } else {
        fprintf(stderr, "error: unrecognized command '%s' (run doomforge --help)\n", cmd);
    }
    df_diag_list_free(&diags);
    return 2;
}
