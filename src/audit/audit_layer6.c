/* audit_layer6.c -- Built-in offline Layer 6 Co-op Contract static verifier.
 * Runs whenever opts->check_coop != 0 (including decl-only mods with zero Lua scripts)
 * to catch guest-crash and authority defects before launching DOOM 2016:
 *   - DF_L6_INVENTORY_WEAPON_MODEL (ERROR + safe --fix): weapon with thirdPersonMD6
 *     whose weaponEntityDef is missing or lacks renderModelInfo.model (Phase 2 Cyberdemon crash)
 *   - DF_L6_RENDER_MODEL_PARITY (ERROR): networked entityDef missing render model target
 *   - DF_L6_UNPRECACHED_DYNAMIC_SPAWN (WARNING): dynamic spawn/model ref absent from mod
 *   - DF_L6_CLIENT_CALLS_HOST_API (ERROR): unguarded host-only API inside client-reachable hook
 *   - DF_L6_HOST_CALLS_LOCAL_HUD_FX (WARNING): host-only hook calling local HUD/camera API
 *   - DF_L6_HARDCODED_PLAYER_ONE (WARNING): player.get(1) in multiplayer scripts
 *   - DF_L6_CHEATKEEP_AMMO_PARITY (ERROR): invalid clipSize/maxAmmo bounds on custom weapon
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#include "audit_internal.h"
#include "../common/snapmap_lua_catalog.gen.inc"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int l6_extract_quoted(const char *txt, const char *key, char *out, size_t out_cap)
{
    if (!txt || !key || !out || out_cap == 0) return 0;
    out[0] = '\0';
    size_t klen = strlen(key);
    const char *p = txt;
    while ((p = strstr(p, key)) != NULL) {
        int left_ok = (p == txt) || !(isalnum((unsigned char)p[-1]) || p[-1] == '_' || p[-1] == '.');
        if (!left_ok) { p += klen; continue; }
        const char *q = p + klen;
        while (*q == ' ' || *q == '\t') q++;
        if (*q == '=') {
            q++;
            while (*q == ' ' || *q == '\t') q++;
        }
        if (*q == '"') {
            q++;
            const char *end = strchr(q, '"');
            if (end) {
                size_t n = (size_t)(end - q);
                if (n >= out_cap) n = out_cap - 1;
                memcpy(out, q, n);
                out[n] = '\0';
                return 1;
            }
        }
        p += klen;
    }
    return 0;
}

static int l6_extract_int(const char *txt, const char *key, int *out_val)
{
    if (!txt || !key || !out_val) return 0;
    size_t klen = strlen(key);
    const char *p = txt;
    while ((p = strstr(p, key)) != NULL) {
        int left_ok = (p == txt) || !(isalnum((unsigned char)p[-1]) || p[-1] == '_' || p[-1] == '.');
        if (!left_ok) { p += klen; continue; }
        const char *q = p + klen;
        while (*q == ' ' || *q == '\t') q++;
        if (*q == '=') {
            q++;
            while (*q == ' ' || *q == '\t') q++;
        }
        if (*q == '-' || isdigit((unsigned char)*q)) {
            *out_val = atoi(q);
            return 1;
        }
        p += klen;
    }
    return 0;
}

static void l6_norm_key(const char *raw, char *out, size_t out_cap)
{
    if (!raw || !out || out_cap == 0) return;
    char tmp[320];
    size_t n = 0;
    for (size_t i = 0; raw[i] && n + 1 < sizeof(tmp); i++) {
        char c = raw[i];
        if (c == '\\') c = '/';
        tmp[n++] = (char)tolower((unsigned char)c);
    }
    tmp[n] = '\0';
    const char *s = tmp;
    if (strncmp(s, "generated/decls/", 16) == 0) s += 16;
    if (strncmp(s, "decls/", 6) == 0) s += 6;
    if (strncmp(s, "entitydef/", 10) == 0) s += 10;
    if (strncmp(s, "entities/", 9) == 0) s += 9;
    if (strncmp(s, "weapon/", 7) == 0) s += 7;
    size_t len = strlen(s);
    if (len > 9 && strcmp(s + len - 9, ".md6.decl") == 0) len -= 9;
    else if (len > 5 && strcmp(s + len - 5, ".decl") == 0) len -= 5;
    if (len >= out_cap) len = out_cap - 1;
    memcpy(out, s, len);
    out[len] = '\0';
}

static void l6_slug_from_path(const char *rel, char *out, size_t out_cap)
{
    const char *base = strrchr(rel, '/');
    base = base ? (base + 1) : rel;
    size_t n = 0;
    for (size_t i = 0; base[i] && n + 1 < out_cap; i++) {
        char c = (char)tolower((unsigned char)base[i]);
        if (c == '.') break;
        if (isalnum((unsigned char)c) || c == '_') out[n++] = c;
        else out[n++] = '_';
    }
    if (n == 0 && out_cap > 1) { out[0] = 'w'; out[1] = 'p'; out[2] = 'n'; n = 3; }
    out[n] = '\0';
}

#define L6_CACHE_SLOTS 512

typedef struct l6_cache_entry_s {
    int used;
    int found;
    char key[280];
    char *text;
} l6_cache_entry_t;

static l6_cache_entry_t g_l6_decl_cache[L6_CACHE_SLOTS];
static l6_cache_entry_t g_l6_model_cache[L6_CACHE_SLOTS];

static void l6_cache_clear(void)
{
    for (int i = 0; i < L6_CACHE_SLOTS; i++) {
        if (g_l6_decl_cache[i].text) { free(g_l6_decl_cache[i].text); g_l6_decl_cache[i].text = NULL; }
        g_l6_decl_cache[i].used = 0;
        g_l6_model_cache[i].used = 0;
    }
}

static int l6_read_mod_or_stock_decl(const df_audit_ctx_t *ctx, const char *folder_prefix,
                                     const char *ref, char *out_buf, size_t out_cap)
{
    if (!ref || !ref[0] || !out_buf || out_cap == 0) return 0;
    out_buf[0] = '\0';
    char key[260];
    l6_norm_key(ref, key, sizeof(key));

    /* Check per-pass cache first */
    char ckey[280];
    snprintf(ckey, sizeof(ckey), "%s:%s", folder_prefix ? folder_prefix : "", key);
    uint32_t h = df_audit_hash_ci(ckey) % L6_CACHE_SLOTS;
    if (g_l6_decl_cache[h].used && _stricmp(g_l6_decl_cache[h].key, ckey) == 0) {
        if (g_l6_decl_cache[h].found && g_l6_decl_cache[h].text) {
            strncpy_s(out_buf, out_cap, g_l6_decl_cache[h].text, _TRUNCATE);
            return 1;
        }
        return 0;
    }

    /* 1. Fast O(1) lookup in ctx->decls index (including Format-2 salted name) */
    int didx = df_audit_find_decl(ctx, NULL, key);
    if (didx < 0 && ctx->salt[0] != '\0') {
        char salted[320];
        snprintf(salted, sizeof(salted), "mods/%s/%s", ctx->salt, key);
        didx = df_audit_find_decl(ctx, NULL, salted);
    }
    int fidx = -1;
    if (didx >= 0 && didx < (int)ctx->decl_count) {
        fidx = ctx->decls[didx].file_idx;
    }
    /* 1b. Direct workspace file lookup for author-folder relative paths */
    if (fidx < 0) {
        char cands[3][360];
        size_t ncand = 0;
        if (df_audit_ends_with_ci(ref, ".decl")) {
            snprintf(cands[ncand++], sizeof(cands[0]), "%s", ref);
        } else {
            snprintf(cands[ncand++], sizeof(cands[0]), "%s.decl", ref);
        }
        snprintf(cands[ncand++], sizeof(cands[0]), "entities/%s.decl", key);
        if (folder_prefix && folder_prefix[0]) {
            snprintf(cands[ncand++], sizeof(cands[0]), "decls/%s/%s.decl", folder_prefix, key);
        }
        for (size_t ci = 0; ci < ncand; ci++) {
            int ridx = df_audit_find_file_rel(ctx, cands[ci]);
            if (ridx >= 0) { fidx = ridx; break; }
        }
    }
    if (fidx >= 0 && (size_t)fidx < ctx->file_count) {
        size_t len = 0;
        const unsigned char *bytes = df_audit_read_file((df_audit_ctx_t *)ctx, (size_t)fidx, &len);
        if (bytes && len > 0) {
            size_t cp = len < (out_cap - 1) ? len : (out_cap - 1);
            memcpy(out_buf, bytes, cp);
            out_buf[cp] = '\0';
            free(g_l6_decl_cache[h].text);
            g_l6_decl_cache[h].text = _strdup(out_buf);
            strncpy_s(g_l6_decl_cache[h].key, sizeof(g_l6_decl_cache[h].key), ckey, _TRUNCATE);
            g_l6_decl_cache[h].used = 1;
            g_l6_decl_cache[h].found = 1;
            return 1;
        }
    }

    /* 2. Check retail stock archive (note: DOOM 2016 stores weapon decls at generated/decls/weapon/weapon/...) */
    if (ctx->core && ctx->core->initialized && folder_prefix && folder_prefix[0]) {
        char cands[3][320];
        snprintf(cands[0], sizeof(cands[0]), "generated/decls/%s/%s.decl", folder_prefix, key);
        snprintf(cands[1], sizeof(cands[1]), "generated/decls/%s/%s/%s.decl", folder_prefix, folder_prefix, key);
        snprintf(cands[2], sizeof(cands[2]), "generated/decls/%s/%s.md6.decl", folder_prefix, key);
        for (int ci = 0; ci < 3; ci++) {
            unsigned char *sbuf = NULL;
            size_t slen = 0;
            if (df_core_stock_read(ctx->core, cands[ci], &sbuf, &slen) && sbuf && slen > 0) {
                size_t cp = slen < (out_cap - 1) ? slen : (out_cap - 1);
                memcpy(out_buf, sbuf, cp);
                out_buf[cp] = '\0';
                free(sbuf);
                free(g_l6_decl_cache[h].text);
                g_l6_decl_cache[h].text = _strdup(out_buf);
                strncpy_s(g_l6_decl_cache[h].key, sizeof(g_l6_decl_cache[h].key), ckey, _TRUNCATE);
                g_l6_decl_cache[h].used = 1;
                g_l6_decl_cache[h].found = 1;
                return 1;
            }
        }
    }
    free(g_l6_decl_cache[h].text);
    g_l6_decl_cache[h].text = NULL;
    strncpy_s(g_l6_decl_cache[h].key, sizeof(g_l6_decl_cache[h].key), ckey, _TRUNCATE);
    g_l6_decl_cache[h].used = 1;
    g_l6_decl_cache[h].found = 0;
    return 0;
}

static int l6_entitydef_has_render_model(const df_audit_ctx_t *ctx, const char *ent_ref)
{
    if (!ent_ref || !ent_ref[0]) return 0;
    char cur_ref[260];
    strncpy_s(cur_ref, sizeof(cur_ref), ent_ref, _TRUNCATE);

    char *buf = (char *)malloc(65536);
    if (!buf) return 0;

    int has_model = 0;
    for (int hop = 0; hop < 8; hop++) {
        if (!l6_read_mod_or_stock_decl(ctx, "entitydef", cur_ref, buf, 65536)) break;
        char model[260];
        if (l6_extract_quoted(buf, "renderModelInfo.model", model, sizeof(model)) && model[0]) {
            has_model = 1;
            break;
        }
        /* Also check nested `renderModelInfo { model = "..."; }` */
        const char *rmi = strstr(buf, "renderModelInfo");
        if (rmi) {
            const char *br = strchr(rmi, '{');
            if (br && (br - rmi) < 32) {
                char nm[260];
                if (l6_extract_quoted(br, "model", nm, sizeof(nm)) && nm[0]) {
                    has_model = 1;
                    break;
                }
            }
        }
        char inh[260];
        if (!l6_extract_quoted(buf, "inherit", inh, sizeof(inh)) || !inh[0]) break;
        if (_stricmp(inh, cur_ref) == 0) break;
        strncpy_s(cur_ref, sizeof(cur_ref), inh, _TRUNCATE);
    }

    free(buf);
    return has_model;
}

static int l6_render_model_exists(const df_audit_ctx_t *ctx, const char *model_ref)
{
    if (!model_ref || !model_ref[0]) return 1;
    char key[260];
    l6_norm_key(model_ref, key, sizeof(key));
    uint32_t h = df_audit_hash_ci(key) % L6_CACHE_SLOTS;
    if (g_l6_model_cache[h].used && _stricmp(g_l6_model_cache[h].key, key) == 0) {
        return g_l6_model_cache[h].found;
    }
    int found = 0;
    if (df_audit_find_decl(ctx, NULL, key) >= 0 || df_audit_find_file_rel(ctx, model_ref) >= 0) {
        found = 1;
    } else if (ctx->core && ctx->core->initialized && ctx->core->has_doom_install) {
        const char *fmts[4] = {
            "generated/decls/md6def/%s.md6.decl",
            "generated/basemodel/md6/%s.bmd6model",
            "cooked/model/models/%s.bmodel",
            "%s"
        };
        for (int fi = 0; fi < 4; fi++) {
            char cand[320];
            snprintf(cand, sizeof(cand), fmts[fi], fi == 3 ? model_ref : key);
            unsigned char *sbuf = NULL;
            size_t slen = 0;
            if (df_core_stock_read(ctx->core, cand, &sbuf, &slen) && sbuf) {
                free(sbuf);
                found = 1;
                break;
            }
        }
    } else {
        found = 1;
    }
    strncpy_s(g_l6_model_cache[h].key, sizeof(g_l6_model_cache[h].key), key, _TRUNCATE);
    g_l6_model_cache[h].used = 1;
    g_l6_model_cache[h].found = found;
    return found;
}

static void l6_check_single_weapon_ref(df_audit_ctx_t *ctx, const char *report_file,
                                       const char *wref, char *wbuf, char *ibuf)
{
    if (!wref || !wref[0]) return;
    if (!l6_read_mod_or_stock_decl(ctx, "weapon", wref, wbuf, 65536)) return;

    char tp_md6[260] = {0};
    char wpn_ent[260] = {0};
    l6_extract_quoted(wbuf, "thirdPersonMD6", tp_md6, sizeof(tp_md6));
    l6_extract_quoted(wbuf, "weaponEntityDef", wpn_ent, sizeof(wpn_ent));

    char inh[260] = {0};
    l6_extract_quoted(wbuf, "inherit", inh, sizeof(inh));
    for (int hop = 0; hop < 6 && inh[0] && (!tp_md6[0] || !wpn_ent[0]); hop++) {
        if (!l6_read_mod_or_stock_decl(ctx, "weapon", inh, ibuf, 65536)) break;
        if (!tp_md6[0]) l6_extract_quoted(ibuf, "thirdPersonMD6", tp_md6, sizeof(tp_md6));
        if (!wpn_ent[0]) l6_extract_quoted(ibuf, "weaponEntityDef", wpn_ent, sizeof(wpn_ent));
        char next_inh[260] = {0};
        l6_extract_quoted(ibuf, "inherit", next_inh, sizeof(next_inh));
        if (_stricmp(next_inh, inh) == 0) break;
        strncpy_s(inh, sizeof(inh), next_inh, _TRUNCATE);
    }

    if (!tp_md6[0]) return;
    int model_ok = wpn_ent[0] ? l6_entitydef_has_render_model(ctx, wpn_ent) : 0;
    if (!wpn_ent[0] || !model_ok) {
        char slug[128];
        l6_slug_from_path(wref, slug, sizeof(slug));
        char fix_ent_ref[200];
        snprintf(fix_ent_ref, sizeof(fix_ent_ref), "entities/weapons/%s_weaponent", slug);

        char msg[512];
        snprintf(msg, sizeof(msg),
                 "Co-op guest crash hazard: actor '%s' equips weapon '%s' with thirdPersonMD6='%s' "
                 "but weaponEntityDef='%s' %s. Wrap the weapon with a model-bearing entityDef inheriting weapons/weaponent.",
                 report_file, wref, tp_md6,
                 wpn_ent[0] ? wpn_ent : "<missing>",
                 wpn_ent[0] ? "has no renderModelInfo.model" : "is unset");
        df_diag_add(ctx->diags, 6, DF_SEV_ERROR, "DF_L6_INVENTORY_WEAPON_MODEL", report_file, 1, msg);
    }
}

static void l6_check_actor_inherited_weapons(df_audit_ctx_t *ctx, char *wbuf, char *ibuf)
{
    char *abuf = (char *)malloc(65536);
    char *ebuf = (char *)malloc(65536);
    if (!abuf || !ebuf) { free(abuf); free(ebuf); return; }

    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rp = ctx->files[i].rel_path;
        if (!df_audit_ends_with_ci(rp, ".decl")) continue;
        if (!df_audit_starts_with_ci(rp, "entities/") && !df_audit_starts_with_ci(rp, "decls/entitydef/")) continue;
        if (df_audit_starts_with_ci(rp, "entities/weapons/")) continue;

        size_t len = 0;
        const unsigned char *bytes = df_audit_read_file(ctx, i, &len);
        if (!bytes || len == 0) continue;
        size_t cp = len < 65535 ? len : 65535;
        memcpy(abuf, bytes, cp);
        abuf[cp] = '\0';

        /* Only inspect AI/actor entityDefs */
        int is_actor = (strstr(rp, "/ai/") != NULL || strstr(rp, "demon") != NULL ||
                        strstr(abuf, "startingInventory") != NULL || strstr(abuf, "masterWeaponList") != NULL ||
                        strstr(abuf, "actorEditable") != NULL || strstr(abuf, "aiConstants") != NULL);
        if (!is_actor) continue;

        /* Check DF_L6_RENDER_MODEL_PARITY on explicit renderModelInfo.model */
        char explicit_model[260] = {0};
        if (l6_extract_quoted(abuf, "renderModelInfo.model", explicit_model, sizeof(explicit_model)) && explicit_model[0]) {
            if (!l6_render_model_exists(ctx, explicit_model)) {
                char msg[512];
                snprintf(msg, sizeof(msg),
                         "Networked actor '%s' references renderModelInfo.model='%s' which cannot be resolved on clients.",
                         rp, explicit_model);
                df_diag_add(ctx->diags, 6, DF_SEV_ERROR, "DF_L6_RENDER_MODEL_PARITY", rp, 1, msg);
            }
        }

        /* Collect actor's own startingInventory/masterWeaponList keys first (overrides!) */
        char seen_keys[32][64];
        char seen_wpns[32][260];
        int seen_n = 0;

        char cur_buf_is_root = 1;
        const char *scan = abuf;
        char cur_inh[260] = {0};
        l6_extract_quoted(abuf, "inherit", cur_inh, sizeof(cur_inh));

        for (int hop = 0; hop < 7; hop++) {
            /* Scan `inventoryDecl = "..."` */
            const char *p = scan;
            while ((p = strstr(p, "inventoryDecl")) != NULL) {
                /* Identify enclosing `item[N]` key if present so child overrides mask stock parent entries */
                char ikey[64] = {0};
                const char *back = p;
                int back_lim = 0;
                while (back > scan && back_lim < 120) {
                    if (strncmp(back, "item[", 5) == 0) {
                        const char *cl = strchr(back, ']');
                        if (cl && (size_t)(cl - back + 1) < sizeof(ikey)) {
                            size_t kl = (size_t)(cl - back + 1);
                            memcpy(ikey, back, kl);
                            ikey[kl] = '\0';
                        }
                        break;
                    }
                    back--;
                    back_lim++;
                }
                const char *q = p + 13;
                while (*q == ' ' || *q == '\t' || *q == '=') q++;
                if (*q == '"') {
                    q++;
                    const char *e = strchr(q, '"');
                    if (e) {
                        char wref[260];
                        size_t wl = (size_t)(e - q);
                        if (wl >= sizeof(wref)) wl = sizeof(wref) - 1;
                        memcpy(wref, q, wl);
                        wref[wl] = '\0';
                        if (df_audit_starts_with_ci(wref, "weapon/") || df_audit_starts_with_ci(wref, "decls/weapon/")) {
                            int masked = 0;
                            if (ikey[0]) {
                                for (int si = 0; si < seen_n; si++) {
                                    if (strcmp(seen_keys[si], ikey) == 0) { masked = 1; break; }
                                }
                            } else {
                                for (int si = 0; si < seen_n; si++) {
                                    if (_stricmp(seen_wpns[si], wref) == 0) { masked = 1; break; }
                                }
                            }
                            if (!masked && seen_n < 32) {
                                strncpy_s(seen_keys[seen_n], sizeof(seen_keys[0]), ikey, _TRUNCATE);
                                strncpy_s(seen_wpns[seen_n], sizeof(seen_wpns[0]), wref, _TRUNCATE);
                                seen_n++;
                            }
                        }
                    }
                }
                p += 13;
            }

            /* Advance up entityDef inheritance into stock gameresources */
            (void)cur_buf_is_root;
            if (!cur_inh[0]) break;
            char next_ref[260];
            strncpy_s(next_ref, sizeof(next_ref), cur_inh, _TRUNCATE);
            if (!l6_read_mod_or_stock_decl(ctx, "entitydef", next_ref, ebuf, 65536)) break;
            scan = ebuf;
            cur_buf_is_root = 0;
            cur_inh[0] = '\0';
            l6_extract_quoted(ebuf, "inherit", cur_inh, sizeof(cur_inh));
            if (_stricmp(cur_inh, next_ref) == 0) break;
        }

        for (int si = 0; si < seen_n; si++) {
            l6_check_single_weapon_ref(ctx, rp, seen_wpns[si], wbuf, ibuf);
        }
    }

    free(abuf);
    free(ebuf);
}

static void l6_check_weapon_model_parity(df_audit_ctx_t *ctx)
{
    char *wbuf = (char *)malloc(65536);
    char *ibuf = (char *)malloc(65536);
    if (!wbuf || !ibuf) { free(wbuf); free(ibuf); return; }

    /* 1. Direct weapon decls in the mod (with safe auto-fix) */
    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rp = ctx->files[i].rel_path;
        if (!df_audit_ends_with_ci(rp, ".decl")) continue;
        int is_weapon = df_audit_starts_with_ci(rp, "weapons/") ||
                        df_audit_starts_with_ci(rp, "decls/weapon/");
        if (!is_weapon) continue;
        if (df_audit_starts_with_ci(rp, "entities/")) continue;

        size_t len = 0;
        const unsigned char *bytes = df_audit_read_file(ctx, i, &len);
        if (!bytes || len == 0) continue;
        size_t cp = len < 65535 ? len : 65535;
        memcpy(wbuf, bytes, cp);
        wbuf[cp] = '\0';

        char tp_md6[260] = {0};
        char wpn_ent[260] = {0};
        char ammo_decl[260] = {0};
        int clip_size = 0, has_clip = 0;
        int max_ammo = 0, has_max = 0;

        l6_extract_quoted(wbuf, "thirdPersonMD6", tp_md6, sizeof(tp_md6));
        l6_extract_quoted(wbuf, "weaponEntityDef", wpn_ent, sizeof(wpn_ent));
        l6_extract_quoted(wbuf, "ammoName", ammo_decl, sizeof(ammo_decl));
        has_clip = l6_extract_int(wbuf, "clipSize", &clip_size);
        has_max = l6_extract_int(wbuf, "maxAmmo", &max_ammo);

        char inh[260] = {0};
        l6_extract_quoted(wbuf, "inherit", inh, sizeof(inh));
        for (int hop = 0; hop < 6 && inh[0] && (!tp_md6[0] || !wpn_ent[0]); hop++) {
            if (!l6_read_mod_or_stock_decl(ctx, "weapon", inh, ibuf, 65536)) break;
            if (!tp_md6[0]) l6_extract_quoted(ibuf, "thirdPersonMD6", tp_md6, sizeof(tp_md6));
            if (!wpn_ent[0]) l6_extract_quoted(ibuf, "weaponEntityDef", wpn_ent, sizeof(wpn_ent));
            char next_inh[260] = {0};
            l6_extract_quoted(ibuf, "inherit", next_inh, sizeof(next_inh));
            if (_stricmp(next_inh, inh) == 0) break;
            strncpy_s(inh, sizeof(inh), next_inh, _TRUNCATE);
        }

        if (ammo_decl[0] && ((has_clip && clip_size < 0) || (has_max && max_ammo < 0))) {
            df_diag_add(ctx->diags, 6, DF_SEV_ERROR, "DF_L6_CHEATKEEP_AMMO_PARITY", rp, 1,
                        "Weapon defines negative clipSize or maxAmmo with custom ammo decl, violating co-op cheatkeep bounds.");
        }

        if (!tp_md6[0]) continue;

        int model_ok = wpn_ent[0] ? l6_entitydef_has_render_model(ctx, wpn_ent) : 0;
        if (!wpn_ent[0] || !model_ok) {
            char slug[128];
            l6_slug_from_path(rp, slug, sizeof(slug));
            char fix_ent_ref[200];
            snprintf(fix_ent_ref, sizeof(fix_ent_ref), "entities/weapons/%s_weaponent", slug);

            char msg[512];
            snprintf(msg, sizeof(msg),
                     "Co-op guest crash hazard: weapon '%s' has thirdPersonMD6='%s' but weaponEntityDef='%s' %s. "
                     "Synthesize a model-bearing entityDef inheriting weapons/weaponent.",
                     rp, tp_md6,
                     wpn_ent[0] ? wpn_ent : "<missing>",
                     wpn_ent[0] ? "has no renderModelInfo.model" : "is unset");

            df_diag_add_fix(ctx->diags, 6, DF_SEV_ERROR, "DF_L6_INVENTORY_WEAPON_MODEL", rp, 1, msg,
                            "synthesize_weapon_entity_def", rp, tp_md6, fix_ent_ref,
                            "Synthesize model-bearing weaponEntityDef and wire it into weapon decl");
        }
    }

    /* 2. Actor-inherited stock startingInventory weapons (the exact beta 25 Cyberdemon guest crash!) */
    l6_check_actor_inherited_weapons(ctx, wbuf, ibuf);

    free(wbuf);
    free(ibuf);
}

static int l6_is_host_only_api(const char *ns, const char *fn)
{
    if (!ns || !fn) return 0;
    for (size_t i = 0; i < (size_t)DF_GEN_API_ROW_COUNT; i++) {
        const df_gen_api_row_t *r = &DF_GEN_API_ROWS[i];
        if (!r->name || strcmp(r->form, "hook") == 0) continue;
        if (_stricmp(r->module, ns) == 0 && _stricmp(r->name, fn) == 0) {
            if (r->realm && strcmp(r->realm, "server") == 0 && r->client_callable == 0) {
                return 1;
            }
            return 0;
        }
    }
    return 0;
}

static void l6_check_lua_coop_contract(df_audit_ctx_t *ctx)
{
    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rp = ctx->files[i].rel_path;
        if (!df_audit_ends_with_ci(rp, ".lua")) continue;
        size_t len = 0;
        const unsigned char *bytes = df_audit_read_file(ctx, i, &len);
        if (!bytes || len == 0) continue;

        const char *txt = (const char *)bytes;
        int line = 1;
        int in_client_hook = 0;
        int in_host_hook = 0;
        int depth = 0;
        int has_host_guard = 0;

        size_t pos = 0;
        while (pos < len) {
            size_t nl = pos;
            while (nl < len && txt[nl] != '\n') nl++;
            size_t lLen = nl - pos;
            char lbuf[512];
            size_t cp = lLen < sizeof(lbuf) - 1 ? lLen : sizeof(lbuf) - 1;
            memcpy(lbuf, txt + pos, cp);
            lbuf[cp] = '\0';

            const char *tr = lbuf;
            while (*tr == ' ' || *tr == '\t') tr++;
            if (tr[0] == '-' && tr[1] == '-') {
                pos = nl + 1;
                line++;
                continue;
            }

            if (strstr(tr, "on.client_tick") || strstr(tr, "on.hud_draw") || strstr(tr, "on.hud_init") ||
                strstr(tr, "on.client_render")) {
                in_client_hook = 1; in_host_hook = 0; depth = 1; has_host_guard = 0;
            } else if (strstr(tr, "on.map_start") || strstr(tr, "on.ai_spawn") || strstr(tr, "on.ai_killed")) {
                in_host_hook = 1; in_client_hook = 0; depth = 1; has_host_guard = 1;
            } else if (in_client_hook || in_host_hook) {
                if (strstr(tr, "net.is_host") || strstr(tr, "not net.is_client")) has_host_guard = 1;
                if (strncmp(tr, "end", 3) == 0 && (tr[3] == '\0' || !isalnum((unsigned char)tr[3]))) {
                    depth--;
                    if (depth <= 0) { in_client_hook = 0; in_host_hook = 0; has_host_guard = 0; }
                }
            }

            /* DF_L6_UNPRECACHED_DYNAMIC_SPAWN */
            const char *sp_fn = strstr(tr, "entity.spawn(\"");
            if (!sp_fn) sp_fn = strstr(tr, "ai.spawn(\"");
            if (sp_fn) {
                const char *q1 = strchr(sp_fn, '"');
                const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                if (q1 && q2 && q2 > q1 + 1) {
                    char sref[260];
                    size_t sl = (size_t)(q2 - q1 - 1);
                    if (sl >= sizeof(sref)) sl = sizeof(sref) - 1;
                    memcpy(sref, q1 + 1, sl);
                    sref[sl] = '\0';
                    if (df_audit_starts_with_ci(sref, "entities/")) {
                        char cand[280];
                        snprintf(cand, sizeof(cand), "%s%s", sref, df_audit_ends_with_ci(sref, ".decl") ? "" : ".decl");
                        if (df_audit_find_file_rel(ctx, cand) < 0 && df_audit_find_file_rel(ctx, sref) < 0) {
                            char msg[384];
                            snprintf(msg, sizeof(msg),
                                     "Dynamic spawn '%s' is not present in this mod folder; verify precache closure on co-op clients.",
                                     sref);
                            df_diag_add(ctx->diags, 6, DF_SEV_WARNING, "DF_L6_UNPRECACHED_DYNAMIC_SPAWN", rp, line, msg);
                        }
                    }
                }
            }

            /* DF_L6_HARDCODED_PLAYER_ONE */
            if (strstr(tr, "player.get(1)") || strstr(tr, "players()[1]")) {
                df_diag_add(ctx->diags, 6, DF_SEV_WARNING, "DF_L6_HARDCODED_PLAYER_ONE", rp, line,
                            "Hardcoded player slot 1 may ignore co-op guests (P2-P4). Iterate active players instead.");
            }

            /* DF_L6_CLIENT_CALLS_HOST_API */
            if (in_client_hook && !has_host_guard) {
                const char *call_p = strchr(tr, '.');
                if (call_p && call_p > tr) {
                    char ns[48] = {0}, fn[64] = {0};
                    const char *ns_s = call_p - 1;
                    while (ns_s > tr && (isalnum((unsigned char)ns_s[-1]) || ns_s[-1] == '_')) ns_s--;
                    size_t nsn = (size_t)(call_p - ns_s);
                    if (nsn > 0 && nsn < sizeof(ns)) {
                        memcpy(ns, ns_s, nsn);
                        const char *fn_s = call_p + 1;
                        size_t fnn = 0;
                        while (isalnum((unsigned char)fn_s[fnn]) || fn_s[fnn] == '_') {
                            if (fnn + 1 < sizeof(fn)) fn[fnn] = fn_s[fnn];
                            fnn++;
                        }
                        if (fnn > 0 && l6_is_host_only_api(ns, fn)) {
                            char msg[256];
                            snprintf(msg, sizeof(msg),
                                     "Client-reachable hook calls host-only API '%s.%s' without net.is_host() guard.",
                                     ns, fn);
                            df_diag_add(ctx->diags, 6, DF_SEV_ERROR, "DF_L6_CLIENT_CALLS_HOST_API", rp, line, msg);
                        }
                    }
                }
            }

            /* DF_L6_HOST_CALLS_LOCAL_HUD_FX */
            if (in_host_hook && (strstr(tr, "hud.show_message(") || strstr(tr, "hud.set_meter("))) {
                df_diag_add(ctx->diags, 6, DF_SEV_WARNING, "DF_L6_HOST_CALLS_LOCAL_HUD_FX", rp, line,
                            "Host lifecycle hook calls client-local HUD API directly; guests will not see it without replication.");
            }

            pos = nl + 1;
            line++;
        }
    }
}

void df_audit_run_layer6_static(df_audit_ctx_t *ctx)
{
    if (!ctx) return;
    l6_cache_clear();
    l6_check_weapon_model_parity(ctx);
    l6_check_lua_coop_contract(ctx);
    l6_cache_clear();
}
