/* dfep_episode.cpp -- Multi-map `type episode` campaign workspace initializer,
 * `episode.json` parser, BFS/DFS Progression Continuity & Hub-Backtracking Auditor,
 * `.rawmap` validator, and deduplicated SHA-256 unit-slice closure engine.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "df_episode.h"
#include "../cli/cli_internal.h"

extern "C" {
#include "map_carrier.h"
#include "modbundle.h"
#include "modprog.h"
#include "modsalt.h"
#include "modunit.h"
#include "sha256.h"
}

static double ep_qpc_ms(LARGE_INTEGER t0, LARGE_INTEGER freq)
{
    LARGE_INTEGER t1;
    QueryPerformanceCounter(&t1);
    if (freq.QuadPart <= 0) return 0.0;
    return (double)(t1.QuadPart - t0.QuadPart) * 1000.0 / (double)freq.QuadPart;
}

static void slugify_episode_id(const char *in, char *out, size_t cap)
{
    size_t w = 0;
    if (!out || cap == 0) return;
    const char *s = (in && in[0]) ? in : "custom-episode";
    for (; *s && w + 1 < cap; s++) {
        unsigned char c = (unsigned char)*s;
        if (isalnum(c)) {
            out[w++] = (char)tolower(c);
        } else if ((c == '-' || c == '_' || c == ' ') && w > 0 && out[w - 1] != '-') {
            out[w++] = (c == '_') ? '_' : '-';
        }
    }
    while (w > 0 && (out[w - 1] == '-' || out[w - 1] == '_')) w--;
    if (w == 0) {
        snprintf(out, cap, "%s", "custom-episode");
        return;
    }
    out[w] = '\0';
}

static int valid_episode_slug(const char *s)
{
    if (!s || !s[0]) return 0;
    for (size_t i = 0; s[i]; i++) {
        unsigned char c = (unsigned char)s[i];
        if (!(islower(c) || isdigit(c) || c == '-' || c == '_')) return 0;
    }
    return 1;
}

static void resolve_episode_paths(const char *episode_dir_or_json,
                                  char *out_dir, size_t dir_cap,
                                  char *out_json_path, size_t json_cap)
{
    size_t n = episode_dir_or_json ? strlen(episode_dir_or_json) : 0;
    if (n >= 12 && _stricmp(episode_dir_or_json + n - 12, "episode.json") == 0 &&
        (n == 12 || episode_dir_or_json[n - 13] == '\\' || episode_dir_or_json[n - 13] == '/')) {
        snprintf(out_json_path, json_cap, "%s", episode_dir_or_json);
        size_t k = (n > 12) ? (n - 13) : 0;
        while (k > 0 && (episode_dir_or_json[k - 1] == '\\' || episode_dir_or_json[k - 1] == '/')) k--;
        if (k == 0) {
            snprintf(out_dir, dir_cap, "%s", ".");
        } else {
            size_t copy_n = k < dir_cap - 1 ? k : dir_cap - 1;
            memcpy(out_dir, episode_dir_or_json, copy_n);
            out_dir[copy_n] = '\0';
        }
    } else {
        snprintf(out_dir, dir_cap, "%s", episode_dir_or_json ? episode_dir_or_json : "");
        df_cli_join_path(out_json_path, json_cap, out_dir, "episode.json");
    }
}

extern "C" void df_episode_free(df_episode_doc_t *doc)
{
    if (!doc) return;
    for (size_t i = 0; i < doc->shared_mod_count; i++) {
        free(doc->shared_mods[i]);
    }
    free(doc->shared_mods);

    for (size_t i = 0; i < doc->chapter_count; i++) {
        for (size_t s = 0; s < doc->chapters[i].spawn_count; s++) {
            free(doc->chapters[i].spawns[s]);
        }
        free(doc->chapters[i].spawns);
    }
    free(doc->chapters);
    free(doc->transitions);

    for (size_t i = 0; i < doc->progression_schema.allowed_weapon_count; i++) {
        free(doc->progression_schema.allowed_weapons[i]);
    }
    free(doc->progression_schema.allowed_weapons);
    free(doc->progression_schema.flags);

    memset(doc, 0, sizeof(*doc));
}

extern "C" int df_episode_init(const char *episode_dir, const char *episode_id,
                               const char *title, const char *author, df_diag_list_t *diags)
{
    if (!episode_dir || !episode_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_INIT_MISSING_DIR", "", 0,
                    "df_episode_init requires a target episode directory.");
        return 0;
    }

    char slug[128];
    if (episode_id && episode_id[0]) {
        slugify_episode_id(episode_id, slug, sizeof(slug));
    } else {
        char stem[128];
        df_cli_stem_from_path(episode_dir, stem, sizeof(stem));
        slugify_episode_id(stem[0] ? stem : "custom-episode", slug, sizeof(slug));
    }

    const char *eff_title = (title && title[0]) ? title : "New Doomforge Episode";
    const char *eff_author = (author && author[0]) ? author : "Author";

    if (!df_studio_ensure_layout(episode_dir, diags)) {
        return 0;
    }

    char chapters_dir[1200];
    df_cli_join_path(chapters_dir, sizeof(chapters_dir), episode_dir, "chapters");
    if (!df_cli_ensure_dir_tree(chapters_dir)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_INIT_MKDIR_FAILED", chapters_dir, 0,
                    "Could not create chapters directory.");
        return 0;
    }

    /* Write .studio/project.json */
    {
        char proj_path[1200];
        df_jbuf_t pjb;
        df_jbuf_init(&pjb);
        df_jbuf_raw(&pjb, "{\n  \"schema\": 1,\n  \"template\": \"episode\",\n  \"episode_id\": ");
        df_jbuf_str(&pjb, slug);
        df_jbuf_raw(&pjb, ",\n  \"name\": ");
        df_jbuf_str(&pjb, eff_title);
        df_jbuf_raw(&pjb, ",\n  \"author\": ");
        df_jbuf_str(&pjb, eff_author);
        df_jbuf_raw(&pjb, "\n}\n");
        df_cli_join_path(proj_path, sizeof(proj_path), episode_dir, ".studio\\project.json");
        if (!df_cli_file_exists(proj_path) && pjb.p) {
            df_cli_write_bytes(proj_path, (const unsigned char *)pjb.p, pjb.len);
        }
        df_jbuf_free(&pjb);
    }

    /* Write episode.json matching R-010 Section 4.2.1 */
    char ep_json_path[1200];
    df_cli_join_path(ep_json_path, sizeof(ep_json_path), episode_dir, "episode.json");
    if (!df_cli_file_exists(ep_json_path)) {
        df_jbuf_t jb;
        df_jbuf_init(&jb);
        df_jbuf_raw(&jb, "{\n");
        df_jbuf_raw(&jb, "  \"format\": 1,\n");
        df_jbuf_raw(&jb, "  \"episode_id\": ");
        df_jbuf_str(&jb, slug);
        df_jbuf_raw(&jb, ",\n  \"title\": ");
        df_jbuf_str(&jb, eff_title);
        df_jbuf_raw(&jb, ",\n  \"version\": \"1.0.0\",\n");
        df_jbuf_raw(&jb, "  \"entry_chapter\": \"ch01_hub\",\n");
        df_jbuf_raw(&jb, "  \"save_slots\": 3,\n");
        df_jbuf_raw(&jb, "  \"shared_mods\": [],\n");
        df_jbuf_raw(&jb, "  \"chapters\": [\n");
        df_jbuf_raw(&jb, "    {\n");
        df_jbuf_raw(&jb, "      \"id\": \"ch01_hub\",\n");
        df_jbuf_raw(&jb, "      \"title\": \"Chapter 1: Central Hub\",\n");
        df_jbuf_raw(&jb, "      \"map\": \"chapters/ch01_hub.rawmap\",\n");
        df_jbuf_raw(&jb, "      \"spawns\": [\"entry_start\", \"return_from_sector\"],\n");
        df_jbuf_raw(&jb, "      \"par_time_s\": 600\n");
        df_jbuf_raw(&jb, "    },\n");
        df_jbuf_raw(&jb, "    {\n");
        df_jbuf_raw(&jb, "      \"id\": \"ch02_sector\",\n");
        df_jbuf_raw(&jb, "      \"title\": \"Chapter 2: Research Sector\",\n");
        df_jbuf_raw(&jb, "      \"map\": \"chapters/ch02_sector.rawmap\",\n");
        df_jbuf_raw(&jb, "      \"spawns\": [\"airlock_in\"],\n");
        df_jbuf_raw(&jb, "      \"par_time_s\": 900\n");
        df_jbuf_raw(&jb, "    }\n");
        df_jbuf_raw(&jb, "  ],\n");
        df_jbuf_raw(&jb, "  \"transitions\": [\n");
        df_jbuf_raw(&jb, "    { \"from\": \"ch01_hub\", \"exit\": \"to_sector\", \"to\": \"ch02_sector\", \"spawn\": \"airlock_in\" },\n");
        df_jbuf_raw(&jb, "    { \"from\": \"ch02_sector\", \"exit\": \"return_hub\", \"to\": \"ch01_hub\", \"spawn\": \"return_from_sector\" }\n");
        df_jbuf_raw(&jb, "  ],\n");
        df_jbuf_raw(&jb, "  \"progression_schema\": {\n");
        df_jbuf_raw(&jb, "    \"carry_weapons\": true,\n");
        df_jbuf_raw(&jb, "    \"carry_ammo\": true,\n");
        df_jbuf_raw(&jb, "    \"carry_armor_and_max_stats\": true,\n");
        df_jbuf_raw(&jb, "    \"carry_perks\": true,\n");
        df_jbuf_raw(&jb, "    \"max_health_cap\": 200,\n");
        df_jbuf_raw(&jb, "    \"max_armor_cap\": 150,\n");
        df_jbuf_raw(&jb, "    \"allowed_weapons\": [\"decl:weapon/pistol\", \"decl:weapon/combat_shotgun\"],\n");
        df_jbuf_raw(&jb, "    \"flags\": {\n");
        df_jbuf_raw(&jb, "      \"sector_keycard\": \"bool\",\n");
        df_jbuf_raw(&jb, "      \"power_cells\": { \"type\": \"int\", \"min\": 0, \"max\": 4 }\n");
        df_jbuf_raw(&jb, "    }\n");
        df_jbuf_raw(&jb, "  }\n");
        df_jbuf_raw(&jb, "}\n");

        if (!jb.p || !df_cli_write_bytes(ep_json_path, (const unsigned char *)jb.p, jb.len)) {
            df_jbuf_free(&jb);
            df_diag_add(diags, 0, DF_SEV_ERROR, "EP_INIT_WRITE_FAILED", ep_json_path, 0,
                        "Failed writing episode.json.");
            return 0;
        }
        df_jbuf_free(&jb);
    }

    /* Synthesize valid starter SnapMap .rawmap files for ch01_hub and ch02_sector */
    static const char *const k_starter_maps[2] = {
        "chapters\\ch01_hub.rawmap",
        "chapters\\ch02_sector.rawmap"
    };
    for (size_t i = 0; i < 2; i++) {
        char map_full[1200];
        df_cli_join_path(map_full, sizeof(map_full), episode_dir, k_starter_maps[i]);
        if (!df_cli_file_exists(map_full)) {
            df_sandbox_req_t sreq;
            df_sandbox_report_t srep;
            memset(&sreq, 0, sizeof(sreq));
            sreq.preset = "module";
            sreq.out_rawmap_path = map_full;
            sreq.seed = (uint32_t)(i + 1);
            if (!df_sandbox_synthesize_arena(NULL, &sreq, &srep, diags)) {
                return 0;
            }
        }
    }

    return 1;
}

extern "C" int df_episode_load(const char *episode_dir_or_json, df_episode_doc_t *out_doc, df_diag_list_t *diags)
{
    char ep_dir[1200];
    char json_path[1200];
    unsigned char *bytes = NULL;
    size_t len = 0;
    char jerr[128] = "";

    if (!out_doc) return 0;
    memset(out_doc, 0, sizeof(*out_doc));

    if (!episode_dir_or_json || !episode_dir_or_json[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_LOAD_MISSING_PATH", "", 0,
                    "Episode directory or episode.json path is required.");
        return 0;
    }

    resolve_episode_paths(episode_dir_or_json, ep_dir, sizeof(ep_dir), json_path, sizeof(json_path));
    if (!df_cli_read_file(json_path, &bytes, &len)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_MISSING_EPISODE_JSON", json_path, 0,
                    "Could not read episode.json.");
        return 0;
    }

    df_jval_t *root = df_json_parse((const char *)bytes, len, jerr, sizeof(jerr));
    free(bytes);
    if (!root || root->type != DF_JSON_OBJECT) {
        df_json_free(root);
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_BAD_JSON", json_path, 1,
                    jerr[0] ? jerr : "episode.json root must be a JSON object.");
        return 0;
    }

    out_doc->format = (int)df_json_i64(root, "format", 1);
    snprintf(out_doc->episode_id, sizeof(out_doc->episode_id), "%s", df_json_str(root, "episode_id", ""));
    snprintf(out_doc->title, sizeof(out_doc->title), "%s", df_json_str(root, "title", ""));
    snprintf(out_doc->version, sizeof(out_doc->version), "%s", df_json_str(root, "version", "1.0.0"));
    snprintf(out_doc->entry_chapter, sizeof(out_doc->entry_chapter), "%s", df_json_str(root, "entry_chapter", ""));
    out_doc->save_slots = (int)df_json_i64(root, "save_slots", 3);

    if (out_doc->format != 1) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_UNSUPPORTED_FORMAT", json_path, 1,
                    "episode.json format must be 1.");
    }

    /* shared_mods[] */
    const df_jval_t *smods = df_json_get(root, "shared_mods");
    if (smods && smods->type == DF_JSON_ARRAY && smods->count > 0) {
        out_doc->shared_mods = (char **)calloc(smods->count, sizeof(char *));
        if (out_doc->shared_mods) {
            for (size_t i = 0; i < smods->count; i++) {
                const df_jval_t *it = smods->items[i];
                if (it && it->type == DF_JSON_STRING && it->sval && it->sval[0]) {
                    out_doc->shared_mods[out_doc->shared_mod_count++] = df_cli_strdup(it->sval);
                }
            }
        }
    }

    /* chapters[] */
    const df_jval_t *ch_arr = df_json_get(root, "chapters");
    if (ch_arr && ch_arr->type == DF_JSON_ARRAY && ch_arr->count > 0) {
        out_doc->chapters = (df_episode_chapter_t *)calloc(ch_arr->count, sizeof(df_episode_chapter_t));
        if (out_doc->chapters) {
            for (size_t i = 0; i < ch_arr->count; i++) {
                const df_jval_t *cobj = ch_arr->items[i];
                if (!cobj || cobj->type != DF_JSON_OBJECT) continue;
                df_episode_chapter_t *dst = &out_doc->chapters[out_doc->chapter_count++];
                snprintf(dst->id, sizeof(dst->id), "%s", df_json_str(cobj, "id", ""));
                snprintf(dst->title, sizeof(dst->title), "%s", df_json_str(cobj, "title", dst->id));
                snprintf(dst->map_rel, sizeof(dst->map_rel), "%s", df_json_str(cobj, "map", ""));
                dst->par_time_s = (int)df_json_i64(cobj, "par_time_s", 0);

                const df_jval_t *sp_arr = df_json_get(cobj, "spawns");
                if (sp_arr && sp_arr->type == DF_JSON_ARRAY && sp_arr->count > 0) {
                    dst->spawns = (char **)calloc(sp_arr->count, sizeof(char *));
                    if (dst->spawns) {
                        for (size_t s = 0; s < sp_arr->count; s++) {
                            const df_jval_t *sp = sp_arr->items[s];
                            if (sp && sp->type == DF_JSON_STRING && sp->sval && sp->sval[0]) {
                                dst->spawns[dst->spawn_count++] = df_cli_strdup(sp->sval);
                            }
                        }
                    }
                }
            }
        }
    }

    /* transitions[] */
    const df_jval_t *tr_arr = df_json_get(root, "transitions");
    if (tr_arr && tr_arr->type == DF_JSON_ARRAY && tr_arr->count > 0) {
        out_doc->transitions = (df_episode_transition_t *)calloc(tr_arr->count, sizeof(df_episode_transition_t));
        if (out_doc->transitions) {
            for (size_t i = 0; i < tr_arr->count; i++) {
                const df_jval_t *tobj = tr_arr->items[i];
                if (!tobj || tobj->type != DF_JSON_OBJECT) continue;
                df_episode_transition_t *dst = &out_doc->transitions[out_doc->transition_count++];
                snprintf(dst->from_chapter, sizeof(dst->from_chapter), "%s", df_json_str(tobj, "from", ""));
                snprintf(dst->exit_id, sizeof(dst->exit_id), "%s", df_json_str(tobj, "exit", ""));
                snprintf(dst->to_chapter, sizeof(dst->to_chapter), "%s", df_json_str(tobj, "to", ""));
                snprintf(dst->spawn_tag, sizeof(dst->spawn_tag), "%s", df_json_str(tobj, "spawn", ""));
            }
        }
    }

    /* progression_schema */
    const df_jval_t *ps = df_json_get(root, "progression_schema");
    if (ps && ps->type == DF_JSON_OBJECT) {
        df_episode_schema_t *sc = &out_doc->progression_schema;
        sc->present = 1;
        sc->carry_weapons = df_json_bool(ps, "carry_weapons", 1);
        sc->carry_ammo = df_json_bool(ps, "carry_ammo", 1);
        sc->carry_armor_and_max_stats = df_json_bool(ps, "carry_armor_and_max_stats", 1);
        sc->carry_perks = df_json_bool(ps, "carry_perks", 1);
        sc->max_health_cap = (int)df_json_i64(ps, "max_health_cap", 200);
        sc->max_armor_cap = (int)df_json_i64(ps, "max_armor_cap", 150);

        const df_jval_t *aw = df_json_get(ps, "allowed_weapons");
        if (aw && aw->type == DF_JSON_ARRAY && aw->count > 0) {
            sc->allowed_weapons = (char **)calloc(aw->count, sizeof(char *));
            if (sc->allowed_weapons) {
                for (size_t i = 0; i < aw->count; i++) {
                    const df_jval_t *w = aw->items[i];
                    if (w && w->type == DF_JSON_STRING && w->sval) {
                        sc->allowed_weapons[sc->allowed_weapon_count++] = df_cli_strdup(w->sval);
                    }
                }
            }
        }

        const df_jval_t *fl = df_json_get(ps, "flags");
        if (fl && fl->type == DF_JSON_OBJECT && fl->count > 0) {
            sc->flags = (df_episode_flag_spec_t *)calloc(fl->count, sizeof(df_episode_flag_spec_t));
            if (sc->flags) {
                for (size_t i = 0; i < fl->count; i++) {
                    df_episode_flag_spec_t *f = &sc->flags[sc->flag_count++];
                    snprintf(f->name, sizeof(f->name), "%s", fl->pairs[i].key ? fl->pairs[i].key : "");
                    const df_jval_t *fv = fl->pairs[i].val;
                    if (fv && fv->type == DF_JSON_STRING) {
                        snprintf(f->kind, sizeof(f->kind), "%s", fv->sval ? fv->sval : "");
                        f->min_val = 0;
                        f->max_val = 1;
                    } else if (fv && fv->type == DF_JSON_OBJECT) {
                        snprintf(f->kind, sizeof(f->kind), "%s", df_json_str(fv, "type", ""));
                        f->min_val = (int)df_json_i64(fv, "min", 0);
                        f->max_val = (int)df_json_i64(fv, "max", 0);
                    } else {
                        snprintf(f->kind, sizeof(f->kind), "%s", "invalid");
                    }
                }
            }
        }
    }

    df_json_free(root);
    return out_doc->format == 1 ? 1 : 0;
}

static int resolve_shared_mod_dir(const df_core_ctx_t *core, const char *episode_dir,
                                  const char *spec, char *out_dir, size_t cap)
{
    if (!spec || !spec[0] || !out_dir || cap == 0) return 0;
    out_dir[0] = '\0';

    /* Strip optional @version / @local suffix */
    char base[512];
    const char *at = strchr(spec, '@');
    size_t blen = at ? (size_t)(at - spec) : strlen(spec);
    if (blen == 0 || blen >= sizeof(base)) return 0;
    memcpy(base, spec, blen);
    base[blen] = '\0';

    char probe[1200];
    /* 1. Direct or episode-relative folder containing mod.json */
    if (strchr(base, ':') || base[0] == '\\' || base[0] == '/') {
        df_cli_join_path(probe, sizeof(probe), base, "mod.json");
        if (df_cli_file_exists(probe)) {
            snprintf(out_dir, cap, "%s", base);
            return 1;
        }
    }
    if (episode_dir && episode_dir[0]) {
        char cand[1200];
        df_cli_join_path(cand, sizeof(cand), episode_dir, base);
        df_cli_join_path(probe, sizeof(probe), cand, "mod.json");
        if (df_cli_file_exists(probe)) {
            snprintf(out_dir, cap, "%s", cand);
            return 1;
        }
        char mods_sub[1200];
        df_cli_join_path(mods_sub, sizeof(mods_sub), episode_dir, "mods");
        df_cli_join_path(cand, sizeof(cand), mods_sub, base);
        df_cli_join_path(probe, sizeof(probe), cand, "mod.json");
        if (df_cli_file_exists(probe)) {
            snprintf(out_dir, cap, "%s", cand);
            return 1;
        }
    }
    if (core && core->mods_root[0]) {
        char cand[1200];
        df_cli_join_path(cand, sizeof(cand), core->mods_root, base);
        df_cli_join_path(probe, sizeof(probe), cand, "mod.json");
        if (df_cli_file_exists(probe)) {
            snprintf(out_dir, cap, "%s", cand);
            return 1;
        }
    }
    return 0;
}

static int ep_offline_stock_cb(void *ctx, const char *request)
{
    (void)ctx;
    (void)request;
    return 1;
}

static int ep_offline_unit_game_cb(void *context, const char *request,
                                   char sha256[SH_MB_HASH_HEX + 1], char *source, size_t cap)
{
    (void)context;
    if (sh_modprog_owns(request)) {
        unsigned char *bytes = NULL;
        size_t len = 0;
        if (sh_modprog_read(request, &bytes, &len) == 0 && bytes) {
            sh_sha256 h;
            sh_sha256_init(&h);
            if (len > 0) sh_sha256_update(&h, bytes, len);
            sh_sha256_hex(&h, sha256, 64);
            HeapFree(GetProcessHeap(), 0, bytes);
            snprintf(source, cap, "%s", SH_MODPROG_CONTAINER);
            return 1;
        }
    }
    /* Offline headless fallback when DOOM 2016 archives are not mounted */
    sh_sha256 h;
    sh_sha256_init(&h);
    const char *req_s = request ? request : "";
    sh_sha256_update(&h, "stock:", 6);
    sh_sha256_update(&h, req_s, strlen(req_s));
    sh_sha256_hex(&h, sha256, 64);
    snprintf(source, cap, "%s", "snap_gameresources");
    return 1;
}

static int slice_mod_units_with_offline_fallback(df_core_ctx_t *core, const char *mod_dir,
                                                 df_unit_slice_list_t *out_slices,
                                                 df_diag_list_t *diags)
{
    df_diag_list_t try_diags;
    df_diag_list_init(&try_diags);
    if (df_core_slice_units(core, mod_dir, NULL, 0, NULL, out_slices, &try_diags)) {
        df_diag_list_free(&try_diags);
        return 1;
    }

    /* If real DOOM 2016 archives ARE mounted, propagate the genuine slice error */
    if (core && core->has_doom_install) {
        if (diags) {
            for (size_t i = 0; i < try_diags.count; i++) {
                const df_diag_t *d = &try_diags.items[i];
                df_diag_add(diags, d->layer, d->severity, d->code, d->file, d->line, d->message);
            }
        }
        df_diag_list_free(&try_diags);
        return 0;
    }
    df_diag_list_free(&try_diags);

    /* Headless/offline fallback: run sh_mb_build + sh_unit_of_many with synthetic stock hashes */
    memset(out_slices, 0, sizeof(*out_slices));
    sh_mb_bundle b;
    sh_mb_resolver resolver;
    resolver.stock = ep_offline_stock_cb;
    resolver.stock_context = NULL;

    if (!sh_mb_build(mod_dir, NULL, &resolver, &b)) {
        const char *first = sh_mb_first_cause(&b);
        if (first && strstr(first, "has not been scanned yet")) {
            char fresh_salt[SH_SALT_LEN + 1] = {0};
            sh_mb_free(&b);
            if (!sh_salt_generate(fresh_salt) || !sh_mb_build(mod_dir, fresh_salt, &resolver, &b)) {
                df_diag_add(diags, 1, DF_SEV_ERROR, "L1_RULE46_BUILD_FAILED", mod_dir, 0, sh_mb_first_cause(&b));
                sh_mb_free(&b);
                return 0;
            }
        } else {
            df_diag_add(diags, 1, DF_SEV_ERROR, "L1_RULE46_BUILD_FAILED", mod_dir, 0, first);
            sh_mb_free(&b);
            return 0;
        }
    }

    static const char *const obj_types[] = { "snapModule", "snapEditorEntityDef", "entityDef" };
    const char **auto_roots = (const char **)calloc(b.file_count + 3, sizeof(const char *));
    if (!auto_roots) {
        sh_mb_free(&b);
        return 0;
    }
    size_t use_count = 0;
    for (size_t t = 0; t < 3; t++) {
        for (size_t i = 0; i < b.file_count; i++) {
            const sh_mb_file *f = &b.files[i];
            if (f->absent || f->cls != SH_MB_CLASS_ADD || !f->pname || !f->ptype) continue;
            if (_stricmp(f->ptype, obj_types[t]) != 0) continue;
            auto_roots[use_count++] = f->pname;
        }
    }
    auto_roots[use_count++] = SH_UNIT_ROOT_SUPPORT;
    auto_roots[use_count++] = SH_UNIT_ROOT_MAP;

    sh_unit *units = (sh_unit *)calloc(use_count ? use_count : 1, sizeof(sh_unit));
    if (!units) {
        free((void *)auto_roots);
        sh_mb_free(&b);
        return 0;
    }

    sh_unit_env env;
    memset(&env, 0, sizeof(env));
    env.game = ep_offline_unit_game_cb;
    env.game_context = NULL;

    char *why = NULL;
    if (!sh_unit_of_many(&b, mod_dir, auto_roots, use_count, &env, units, &why)) {
        df_diag_add(diags, 1, DF_SEV_ERROR, "DF_SLICE_FAILED", mod_dir, 0,
                    why ? why : "Failed to slice mod units.");
        free(why);
        free(units);
        free((void *)auto_roots);
        sh_mb_free(&b);
        return 0;
    }
    free(why);

    out_slices->items = (df_unit_slice_t *)calloc(use_count ? use_count : 1, sizeof(df_unit_slice_t));
    if (out_slices->items) {
        for (size_t i = 0; i < use_count; i++) {
            if (units[i].empty && i + 1 < use_count) continue;
            if (units[i].empty && out_slices->count > 0) continue;
            df_unit_slice_t *dst = &out_slices->items[out_slices->count++];
            dst->kind = units[i].kind;
            dst->empty = units[i].empty;
            dst->absent_root = units[i].absent_root;
            snprintf(dst->root, sizeof(dst->root), "%s", units[i].root ? units[i].root : auto_roots[i]);
            snprintf(dst->hash, sizeof(dst->hash), "%s", units[i].hash);
            dst->file_count = units[i].files;
            dst->pointer_count = units[i].pointers;
            dst->byte_size = (uint64_t)units[i].bytes;
            dst->manifest_json = df_cli_strdup(units[i].manifest ? units[i].manifest : "");
        }
    }

    for (size_t i = 0; i < use_count; i++) sh_unit_free(&units[i]);
    free(units);
    free((void *)auto_roots);
    sh_mb_free(&b);
    return out_slices->items != NULL ? 1 : 0;
}

extern "C" void df_episode_closure_free(df_episode_closure_t *closure)
{
    if (!closure) return;
    free(closure->unique_unit_hashes);
    for (size_t i = 0; i < closure->unique_unit_count; i++) {
        free(closure->unique_unit_roots[i]);
    }
    free(closure->unique_unit_roots);
    memset(closure, 0, sizeof(*closure));
}

extern "C" int df_episode_slice_closure(df_core_ctx_t *core_opt, const char *episode_dir,
                                        const df_episode_doc_t *doc, df_episode_closure_t *out_closure,
                                        df_diag_list_t *diags)
{
    if (!out_closure) return 0;
    memset(out_closure, 0, sizeof(*out_closure));
    if (!doc) return 0;
    if (doc->shared_mod_count == 0) return 1;

    df_core_ctx_t local_core;
    df_core_ctx_t *core = core_opt;
    int owns_core = 0;
    if (!core || !core->initialized) {
        memset(&local_core, 0, sizeof(local_core));
        df_core_init(&local_core, "__offline_episode__", NULL, NULL);
        core = &local_core;
        owns_core = 1;
    }

    size_t chapter_mult = doc->chapter_count > 0 ? doc->chapter_count : 1;
    size_t cap = 32;
    out_closure->unique_unit_hashes = (char (*)[65])calloc(cap, sizeof(char[65]));
    out_closure->unique_unit_roots = (char **)calloc(cap, sizeof(char *));
    if (!out_closure->unique_unit_hashes || !out_closure->unique_unit_roots) {
        if (owns_core) df_core_shutdown(&local_core);
        df_episode_closure_free(out_closure);
        return 0;
    }

    int ok = 1;
    for (size_t m = 0; m < doc->shared_mod_count; m++) {
        const char *spec = doc->shared_mods[m];
        char mod_dir[1200];
        if (!resolve_shared_mod_dir(core, episode_dir, spec, mod_dir, sizeof(mod_dir))) {
            /* Unresolved external Workshop spec is warned unless it looks like an explicit broken path */
            if (spec && (strchr(spec, '\\') || strchr(spec, '/'))) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "EP_SHARED_MOD_NOT_FOUND", spec, 0,
                            "Referenced local shared_mods directory does not exist or lacks mod.json.");
                ok = 0;
            } else {
                df_diag_add(diags, 0, DF_SEV_WARNING, "EP_SHARED_MOD_UNMOUNTED", spec ? spec : "", 0,
                            "Shared mod dependency is not mounted locally; unit closure skipped for remote package.");
            }
            continue;
        }

        df_unit_slice_list_t slices;
        memset(&slices, 0, sizeof(slices));
        if (!slice_mod_units_with_offline_fallback(core, mod_dir, &slices, diags)) {
            ok = 0;
            continue;
        }
        out_closure->resolved_mod_count++;

        for (size_t u = 0; u < slices.count; u++) {
            const df_unit_slice_t *sl = &slices.items[u];
            if (sl->empty || !sl->hash[0]) continue;

            /* Every chapter in the episode shares shared_mods; without SHA-256 unit dedup,
             * bundling per chapter would duplicate these unit bytes chapter_mult times. */
            out_closure->total_unit_references += chapter_mult;
            out_closure->total_bytes_unshared += sl->byte_size * (uint64_t)chapter_mult;

            int already = 0;
            for (size_t k = 0; k < out_closure->unique_unit_count; k++) {
                if (_stricmp(out_closure->unique_unit_hashes[k], sl->hash) == 0) {
                    already = 1;
                    break;
                }
            }
            if (!already) {
                if (out_closure->unique_unit_count == cap) {
                    size_t ncap = cap * 2;
                    char (*nh)[65] = (char (*)[65])realloc(out_closure->unique_unit_hashes, ncap * sizeof(char[65]));
                    char **nr = (char **)realloc(out_closure->unique_unit_roots, ncap * sizeof(char *));
                    if (!nh || !nr) {
                        if (nh) out_closure->unique_unit_hashes = nh;
                        if (nr) out_closure->unique_unit_roots = nr;
                        df_unit_slice_list_free(&slices);
                        if (owns_core) df_core_shutdown(&local_core);
                        return 0;
                    }
                    out_closure->unique_unit_hashes = nh;
                    out_closure->unique_unit_roots = nr;
                    cap = ncap;
                }
                size_t idx = out_closure->unique_unit_count++;
                snprintf(out_closure->unique_unit_hashes[idx], 65, "%s", sl->hash);
                char label[512];
                snprintf(label, sizeof(label), "%s:%s", spec, sl->root);
                out_closure->unique_unit_roots[idx] = df_cli_strdup(label);
                out_closure->deduplicated_bytes += sl->byte_size;
            }
        }
        df_unit_slice_list_free(&slices);
    }

    if (out_closure->total_bytes_unshared >= out_closure->deduplicated_bytes) {
        out_closure->bytes_saved = out_closure->total_bytes_unshared - out_closure->deduplicated_bytes;
    }

    if (owns_core) df_core_shutdown(&local_core);
    return ok;
}

static int find_chapter_idx(const df_episode_doc_t *doc, const char *id)
{
    if (!doc || !id || !id[0]) return -1;
    for (size_t i = 0; i < doc->chapter_count; i++) {
        if (strcmp(doc->chapters[i].id, id) == 0) return (int)i;
    }
    return -1;
}

static int chapter_has_spawn(const df_episode_chapter_t *ch, const char *spawn_tag)
{
    if (!ch || !spawn_tag || !spawn_tag[0]) return 0;
    for (size_t i = 0; i < ch->spawn_count; i++) {
        if (ch->spawns[i] && strcmp(ch->spawns[i], spawn_tag) == 0) return 1;
    }
    return 0;
}

static void dfs_detect_cycle(const df_episode_doc_t *doc, size_t u, int *color, int *out_cycle)
{
    color[u] = 1; /* gray (on recursion stack) */
    for (size_t t = 0; t < doc->transition_count; t++) {
        const df_episode_transition_t *tr = &doc->transitions[t];
        if (strcmp(tr->from_chapter, doc->chapters[u].id) != 0) continue;
        int v = find_chapter_idx(doc, tr->to_chapter);
        if (v < 0) continue;
        if (color[v] == 1) {
            *out_cycle = 1;
        } else if (color[v] == 0) {
            dfs_detect_cycle(doc, (size_t)v, color, out_cycle);
        }
    }
    color[u] = 2; /* black */
}

static int audit_rawmap_file(const char *rawmap_path, const char *rel_label, df_diag_list_t *diags)
{
    unsigned char *bytes = NULL;
    size_t len = 0;
    char jerr[128] = "";

    if (!df_cli_read_file(rawmap_path, &bytes, &len)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_RAWMAP_READ_FAILED", rel_label, 0,
                    "Failed reading chapter .rawmap file.");
        return 0;
    }

    df_jval_t *doc = df_json_parse((const char *)bytes, len, jerr, sizeof(jerr));
    if (!doc || doc->type != DF_JSON_OBJECT) {
        df_json_free(doc);
        free(bytes);
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_INVALID_RAWMAP_JSON", rel_label, 1,
                    jerr[0] ? jerr : "Chapter .rawmap is not a valid JSON object.");
        return 0;
    }

    const df_jval_t *inst = df_json_get(doc, "instances");
    const df_jval_t *ents = df_json_get(doc, "entities");
    const df_jval_t *ie = df_json_get(doc, "instanceEntities");
    int ok = 1;
    if (!inst || inst->type != DF_JSON_ARRAY || inst->count == 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_RAWMAP_NO_INSTANCES", rel_label, 1,
                    "Chapter .rawmap must contain a non-empty instances[] module array.");
        ok = 0;
    }
    if (!ents || ents->type != DF_JSON_ARRAY || !ie || ie->type != DF_JSON_OBJECT) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_RAWMAP_MISSING_ENTITIES", rel_label, 1,
                    "Chapter .rawmap is missing entities[] or instanceEntities.");
        ok = 0;
    }

    sh_carrier_view cview;
    memset(&cview, 0, sizeof(cview));
    if (!sh_carrier_view_read((const char *)bytes, len, &cview) ||
        cview.state == SH_CARRIER_MALFORMED) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "EP_RAWMAP_MALFORMED_CARRIER", rel_label, 1,
                    cview.why[0] ? cview.why : "Malformed snapmap-plus format-3 carrier in chapter .rawmap.");
        ok = 0;
    }

    df_json_free(doc);
    free(bytes);
    return ok;
}

extern "C" void df_episode_audit_report_free(df_episode_audit_report_t *report)
{
    if (!report) return;
    df_episode_closure_free(&report->closure);
    memset(report, 0, sizeof(*report));
}

extern "C" int df_episode_audit(df_core_ctx_t *core_opt, const char *episode_dir,
                                df_episode_audit_report_t *out_report, df_diag_list_t *diags)
{
    LARGE_INTEGER freq, t0;
    df_episode_audit_report_t rep;
    df_episode_doc_t doc;
    char clean_dir[1200];
    char json_path[1200];
    size_t err_before = diags ? diags->error_count : 0;

    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t0);

    memset(&rep, 0, sizeof(rep));
    memset(&doc, 0, sizeof(doc));

    resolve_episode_paths(episode_dir, clean_dir, sizeof(clean_dir), json_path, sizeof(json_path));

    df_diag_list_t local_diags;
    df_diag_list_init(&local_diags);
    df_diag_list_t *eff_diags = diags ? diags : &local_diags;
    if (!diags) err_before = 0;

    if (!df_episode_load(episode_dir, &doc, eff_diags)) {
        df_episode_free(&doc);
        rep.passed = 0;
        rep.elapsed_ms = ep_qpc_ms(t0, freq);
        if (out_report) *out_report = rep;
        df_diag_list_free(&local_diags);
        return 0;
    }

    snprintf(rep.episode_id, sizeof(rep.episode_id), "%s", doc.episode_id);
    snprintf(rep.entry_chapter, sizeof(rep.entry_chapter), "%s", doc.entry_chapter);
    rep.save_slots = doc.save_slots;
    rep.chapter_count = doc.chapter_count;
    rep.transition_count = doc.transition_count;

    /* 1. Validate episode_id and save_slots (1..3) */
    if (!valid_episode_slug(doc.episode_id)) {
        df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_INVALID_EPISODE_ID", "episode.json", 1,
                    "episode_id must be a non-empty lowercase alphanumeric/hyphen/underscore slug.");
    }
    if (doc.save_slots < 1 || doc.save_slots > 3) {
        df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_INVALID_SAVE_SLOTS", "episode.json", 1,
                    "save_slots must be between 1 and 3.");
    }
    if (doc.chapter_count == 0) {
        df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_NO_CHAPTERS", "episode.json", 1,
                    "episode.json must define at least one chapter.");
    }

    /* 2. Validate chapters, duplicate IDs, duplicate spawn tags, and referenced .rawmap files */
    for (size_t i = 0; i < doc.chapter_count; i++) {
        const df_episode_chapter_t *ch = &doc.chapters[i];
        if (!ch->id[0]) {
            df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_EMPTY_CHAPTER_ID", "episode.json", 1,
                        "Chapter is missing a non-empty id.");
            continue;
        }
        for (size_t j = 0; j < i; j++) {
            if (strcmp(doc.chapters[j].id, ch->id) == 0) {
                df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_DUPLICATE_CHAPTER_ID", ch->id, 1,
                            "Duplicate chapter id in chapters[].");
                break;
            }
        }
        if (ch->spawn_count == 0) {
            df_diag_add(eff_diags, 0, DF_SEV_WARNING, "EP_CHAPTER_NO_SPAWNS", ch->id, 1,
                        "Chapter declares zero named spawn anchor tags.");
        }
        for (size_t s = 0; s < ch->spawn_count; s++) {
            for (size_t p = 0; p < s; p++) {
                if (strcmp(ch->spawns[p], ch->spawns[s]) == 0) {
                    df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_DUPLICATE_SPAWN_TAG", ch->id, 1,
                                "Chapter declares duplicate spawn anchor tag.");
                    break;
                }
            }
        }
        if (!ch->map_rel[0]) {
            df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_CHAPTER_MISSING_MAP_PATH", ch->id, 1,
                        "Chapter must specify a relative .rawmap path in 'map'.");
        } else {
            char map_full[1200];
            df_cli_join_path(map_full, sizeof(map_full), clean_dir, ch->map_rel);
            if (df_cli_file_exists(map_full)) {
                if (audit_rawmap_file(map_full, ch->map_rel, eff_diags)) {
                    rep.rawmaps_verified++;
                }
            } else {
                df_diag_add(eff_diags, 0, DF_SEV_WARNING, "EP_MISSING_RAWMAP_FILE", ch->map_rel, 1,
                            "Referenced chapter .rawmap file is not yet present on disk.");
            }
        }
    }

    /* 3. Validate entry_chapter & Transitions (from, to, exit, spawn anchor existence) */
    int entry_idx = find_chapter_idx(&doc, doc.entry_chapter);
    if (entry_idx < 0) {
        df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_MISSING_ENTRY_CHAPTER", "episode.json", 1,
                    "entry_chapter does not match any chapter id in chapters[].");
    } else if (doc.chapters[entry_idx].spawn_count == 0) {
        df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_ENTRY_NO_SPAWN", doc.entry_chapter, 1,
                    "entry_chapter must define at least one entry spawn anchor tag.");
    }

    for (size_t t = 0; t < doc.transition_count; t++) {
        const df_episode_transition_t *tr = &doc.transitions[t];
        int from_idx = find_chapter_idx(&doc, tr->from_chapter);
        int to_idx = find_chapter_idx(&doc, tr->to_chapter);
        int broken = 0;

        if (from_idx < 0) {
            char msg[256];
            snprintf(msg, sizeof(msg), "Transition 'from' targets missing chapter id '%s'.", tr->from_chapter);
            df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_TRANSITION_UNKNOWN_FROM", "episode.json", 1, msg);
            broken = 1;
        }
        if (to_idx < 0) {
            char msg[256];
            snprintf(msg, sizeof(msg), "Transition 'to' targets missing chapter id '%s'.", tr->to_chapter);
            df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_TRANSITION_UNKNOWN_TO", "episode.json", 1, msg);
            broken = 1;
        }
        if (!tr->exit_id[0]) {
            df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_TRANSITION_EMPTY_EXIT", "episode.json", 1,
                        "Transition is missing a non-empty 'exit' trigger name.");
            broken = 1;
        } else {
            for (size_t prev = 0; prev < t; prev++) {
                if (strcmp(doc.transitions[prev].from_chapter, tr->from_chapter) == 0 &&
                    strcmp(doc.transitions[prev].exit_id, tr->exit_id) == 0) {
                    df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_DUPLICATE_TRANSITION_EXIT", tr->from_chapter, 1,
                                "Duplicate outgoing transition 'exit' id on the same chapter.");
                    broken = 1;
                    break;
                }
            }
        }
        if (to_idx >= 0) {
            if (!tr->spawn_tag[0] || !chapter_has_spawn(&doc.chapters[to_idx], tr->spawn_tag)) {
                char msg[320];
                snprintf(msg, sizeof(msg),
                         "Transition '%s' -> '%s' targets missing spawn anchor tag '%s' on destination chapter.",
                         tr->from_chapter, tr->to_chapter, tr->spawn_tag);
                df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_TRANSITION_MISSING_SPAWN_ANCHOR",
                            doc.chapters[to_idx].id, 1, msg);
                broken = 1;
            }
        }
        if (broken) rep.broken_transition_count++;
    }

    /* 4. BFS Reachability from entry_chapter & DFS Hub-and-Spoke Cycle Detection */
    if (doc.chapter_count > 0 && entry_idx >= 0) {
        int *visited = (int *)calloc(doc.chapter_count, sizeof(int));
        size_t *queue = (size_t *)calloc(doc.chapter_count, sizeof(size_t));
        int *dfs_color = (int *)calloc(doc.chapter_count, sizeof(int));

        if (visited && queue && dfs_color) {
            size_t qh = 0, qt = 0;
            visited[entry_idx] = 1;
            queue[qt++] = (size_t)entry_idx;

            while (qh < qt) {
                size_t u = queue[qh++];
                for (size_t t = 0; t < doc.transition_count; t++) {
                    const df_episode_transition_t *tr = &doc.transitions[t];
                    if (strcmp(tr->from_chapter, doc.chapters[u].id) != 0) continue;
                    int v = find_chapter_idx(&doc, tr->to_chapter);
                    if (v >= 0 && !visited[v]) {
                        visited[v] = 1;
                        queue[qt++] = (size_t)v;
                    }
                }
            }

            for (size_t i = 0; i < doc.chapter_count; i++) {
                if (visited[i]) {
                    rep.reachable_chapter_count++;
                } else {
                    rep.unreachable_chapter_count++;
                    char msg[256];
                    snprintf(msg, sizeof(msg),
                             "Orphan chapter '%s' is unreachable from entry_chapter '%s'.",
                             doc.chapters[i].id, doc.entry_chapter);
                    df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_UNREACHABLE_ORPHAN_CHAPTER",
                                doc.chapters[i].id, 1, msg);
                }
            }

            int has_cycle = 0;
            dfs_detect_cycle(&doc, (size_t)entry_idx, dfs_color, &has_cycle);
            rep.has_hub_backtracking = has_cycle;
        }
        free(visited);
        free(queue);
        free(dfs_color);
    }

    /* 5. Validate progression_schema caps, weapon whitelist, and typed flags */
    if (doc.progression_schema.present) {
        const df_episode_schema_t *sc = &doc.progression_schema;
        if (sc->max_health_cap <= 0 || sc->max_health_cap > 10000) {
            df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_SCHEMA_BAD_STAT_CAP", "episode.json", 1,
                        "progression_schema.max_health_cap must be in range 1..10000.");
        }
        if (sc->max_armor_cap < 0 || sc->max_armor_cap > 10000) {
            df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_SCHEMA_BAD_STAT_CAP", "episode.json", 1,
                        "progression_schema.max_armor_cap must be in range 0..10000.");
        }
        for (size_t w = 0; w < sc->allowed_weapon_count; w++) {
            const char *wp = sc->allowed_weapons[w];
            if (!wp || !wp[0] || (strncmp(wp, "decl:", 5) != 0 && strncmp(wp, "mod:", 4) != 0)) {
                df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_SCHEMA_BAD_WEAPON", "episode.json", 1,
                            "allowed_weapons entries must use 'decl:<path>' or 'mod:<mod>:<weapon>' syntax.");
            }
        }
        for (size_t f = 0; f < sc->flag_count; f++) {
            const df_episode_flag_spec_t *fl = &sc->flags[f];
            if (!fl->name[0]) {
                df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_SCHEMA_EMPTY_FLAG_NAME", "episode.json", 1,
                            "progression_schema.flags contains an empty flag key.");
                continue;
            }
            if (strcmp(fl->kind, "bool") == 0) {
                /* valid bool flag */
            } else if (strcmp(fl->kind, "int") == 0) {
                if (fl->min_val > fl->max_val) {
                    df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_SCHEMA_BAD_FLAG_RANGE", fl->name, 1,
                                "Integer progression flag min exceeds max.");
                }
            } else {
                df_diag_add(eff_diags, 0, DF_SEV_ERROR, "EP_SCHEMA_BAD_FLAG_TYPE", fl->name, 1,
                            "Progression flag type must be 'bool' or 'int'.");
            }
        }
    }

    /* 6. Deduplicated SHA-256 unit-slice closure across shared_mods */
    df_episode_slice_closure(core_opt, clean_dir, &doc, &rep.closure, eff_diags);

    rep.passed = (eff_diags->error_count == err_before) ? 1 : 0;
    rep.elapsed_ms = ep_qpc_ms(t0, freq);

    df_episode_free(&doc);
    df_diag_list_free(&local_diags);
    if (out_report) *out_report = rep;
    else df_episode_audit_report_free(&rep);
    return rep.passed;
}
