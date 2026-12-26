/* dfep_sandbox.cpp -- 1-Click Ephemeral Sandbox Arena Synthesizer.
 * Generates a self-contained deterministic DOOM 2016 SnapMap `.rawmap` JSON
 * (`ind_totally_blank_room_4x` test chamber or custom Blueprint room module) in
 * `%TEMP%\doomforge-sandbox\` (or caller's explicit output path) configured for
 * `enemy`, `weapon`, `prop`, `gui`, or `module` testing, embedding the active
 * mod's format-3 Rule-46 dependency carrier via libsnapmap_core `sh_carrier_put`.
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
#include "modsalt.h"
#include "sha256.h"
}

#define SANDBOX_BLANK_ROOM "maps/modules/ind_dlc/ind_totally_blank_room_4x.decl"
#define SANDBOX_ROOM_OFF_X 1152.0f
#define SANDBOX_ROOM_OFF_Y (-2944.0f)
#define SANDBOX_ROOM_OFF_Z 0.0f

typedef struct sb_mod_probe_s {
    int has_mod;
    char salt[64];
    char name[256];
    char hash[65];
    uint64_t total_size;
    char detected_preset[32];
    char enemy_def[256];
    char weapon_def[256];
    char prop_def[256];
    char gui_def[256];
    char module_decl[256];
} sb_mod_probe_t;

static void scan_decl_folder_first_stem(const char *dir_path, char *out_stem, size_t cap)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    out_stem[0] = '\0';
    if (!df_cli_dir_exists(dir_path)) return;
    snprintf(pattern, sizeof(pattern), "%s\\*.decl", dir_path);
    h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) {
                df_cli_stem_from_path(fd.cFileName, out_stem, cap);
                break;
            }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
}

static void inspect_decl_sdk_type(const char *decl_path, char *out_type, size_t cap)
{
    unsigned char *bytes = NULL;
    size_t len = 0;
    out_type[0] = '\0';
    if (!df_cli_read_file(decl_path, &bytes, &len) || !bytes) return;

    const char *p = (const char *)bytes;
    while (*p) {
        while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n' || *p == '{') p++;
        if (strncmp(p, "type", 4) == 0 && (p[4] == ' ' || p[4] == '\t')) {
            p += 4;
            while (*p == ' ' || *p == '\t') p++;
            size_t w = 0;
            while (*p && !isspace((unsigned char)*p) && *p != ';' && *p != '}' && w + 1 < cap) {
                out_type[w++] = *p++;
            }
            out_type[w] = '\0';
            break;
        }
        const char *nl = strchr(p, '\n');
        if (!nl) break;
        p = nl + 1;
    }
    free(bytes);
}

static void scan_readonly_mod_tree(const char *dir_path, const char *rel_prefix,
                                   sh_sha256 *sha, uint64_t *total_bytes)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    HANDLE h;

    snprintf(pattern, sizeof(pattern), "%s\\*", dir_path);
    h = FindFirstFileA(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE) return;

    do {
        if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
        if (_stricmp(fd.cFileName, ".studio") == 0 ||
            _stricmp(fd.cFileName, ".build") == 0 ||
            _stricmp(fd.cFileName, ".git") == 0 ||
            _stricmp(fd.cFileName, ".gitignore") == 0) {
            continue;
        }
        char full[1200];
        char rel[1024];
        df_cli_join_path(full, sizeof(full), dir_path, fd.cFileName);
        if (rel_prefix && rel_prefix[0]) {
            snprintf(rel, sizeof(rel), "%s/%s", rel_prefix, fd.cFileName);
        } else {
            snprintf(rel, sizeof(rel), "%s", fd.cFileName);
        }

        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            scan_readonly_mod_tree(full, rel, sha, total_bytes);
        } else {
            uint64_t fsz = ((uint64_t)fd.nFileSizeHigh << 32) | (uint64_t)fd.nFileSizeLow;
            *total_bytes += fsz;
            sh_sha256_update(sha, rel, strlen(rel));
            sh_sha256_update(sha, "\0", 1);
            unsigned char *fbytes = NULL;
            size_t flen = 0;
            if (df_cli_read_file(full, &fbytes, &flen) && fbytes) {
                if (flen > 0) sh_sha256_update(sha, fbytes, flen);
                free(fbytes);
            }
            sh_sha256_update(sha, "\n", 1);
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

/* Strictly read-only mod probe: never creates .build/, editor/, or any files inside mod_dir. */
static int probe_mod_for_sandbox(df_core_ctx_t *core_opt, const char *mod_dir,
                                 sb_mod_probe_t *out, df_diag_list_t *diags)
{
    (void)core_opt;
    memset(out, 0, sizeof(*out));
    snprintf(out->detected_preset, sizeof(out->detected_preset), "%s", "enemy");
    if (!mod_dir || !mod_dir[0]) return 1;

    if (!df_cli_dir_exists(mod_dir)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SANDBOX_MISSING_MOD_DIR", mod_dir, 0,
                    "Sandbox target mod_dir does not exist.");
        return 0;
    }

    char mod_json_path[1200];
    unsigned char *mbytes = NULL;
    size_t mlen = 0;
    df_cli_join_path(mod_json_path, sizeof(mod_json_path), mod_dir, "mod.json");
    if (!df_cli_read_file(mod_json_path, &mbytes, &mlen) || !mbytes) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SANDBOX_MISSING_MOD_JSON", mod_json_path, 0,
                    "Sandbox target mod_dir is missing mod.json.");
        return 0;
    }

    char jerr[128] = "";
    df_jval_t *mdoc = df_json_parse((const char *)mbytes, mlen, jerr, sizeof(jerr));
    free(mbytes);
    if (!mdoc || mdoc->type != DF_JSON_OBJECT) {
        df_json_free(mdoc);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SANDBOX_BAD_MOD_JSON", mod_json_path, 1,
                    jerr[0] ? jerr : "Malformed mod.json.");
        return 0;
    }

    const df_jval_t *sp = df_json_get(mdoc, "snapmap-plus");
    const char *salt = df_json_str(sp, "salt", "");
    const char *recorded_build = df_json_str(sp, "build", "");
    const char *nm = df_json_str(mdoc, "name", "");

    if (!salt[0] || !sh_salt_valid(salt, strlen(salt))) {
        df_json_free(mdoc);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SANDBOX_INVALID_SALT", mod_json_path, 1,
                    "mod.json snapmap-plus.salt must be a valid 8-character lowercase alphanumeric salt.");
        return 0;
    }

    out->has_mod = 1;
    snprintf(out->salt, sizeof(out->salt), "%s", salt);
    snprintf(out->name, sizeof(out->name), "%s", nm[0] ? nm : salt);
    if (strlen(recorded_build) == 64) {
        snprintf(out->hash, sizeof(out->hash), "%s", recorded_build);
    }
    df_json_free(mdoc);

    /* Compute read-only tree byte size and deterministic SHA-256 without writing any files */
    sh_sha256 sha;
    sh_sha256_init(&sha);
    sh_sha256_update(&sha, "doomforge-sandbox-tree/1\n", 25);
    uint64_t total_sz = 0;
    scan_readonly_mod_tree(mod_dir, "", &sha, &total_sz);
    out->total_size = total_sz;
    if (strlen(out->hash) != 64) {
        /* Check .build/manifest.json if already built on disk, else use deterministic tree hash */
        char man_path[1200];
        unsigned char *bbytes = NULL;
        size_t blen = 0;
        df_cli_join_path(man_path, sizeof(man_path), mod_dir, ".build\\manifest.json");
        if (df_cli_read_file(man_path, &bbytes, &blen) && bbytes) {
            df_jval_t *bdoc = df_json_parse((const char *)bbytes, blen, NULL, 0);
            const char *bh = df_json_str(bdoc, "build", df_json_str(bdoc, "hash", ""));
            if (strlen(bh) == 64) {
                snprintf(out->hash, sizeof(out->hash), "%s", bh);
            }
            df_json_free(bdoc);
            free(bbytes);
        }
        if (strlen(out->hash) != 64) {
            sh_sha256_hex(&sha, out->hash, 64);
        }
    }

    /* Inspect entities/*.decl and map-modules/*.decl to discover placeable targets */
    char ent_dir[1200];
    df_cli_join_path(ent_dir, sizeof(ent_dir), mod_dir, "entities");
    if (df_cli_dir_exists(ent_dir)) {
        char pattern[1250];
        WIN32_FIND_DATAA fd;
        HANDLE h;
        snprintf(pattern, sizeof(pattern), "%s\\*.decl", ent_dir);
        h = FindFirstFileA(pattern, &fd);
        if (h != INVALID_HANDLE_VALUE) {
            do {
                if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
                char dpath[1250], stem[128], sdk_type[64];
                df_cli_join_path(dpath, sizeof(dpath), ent_dir, fd.cFileName);
                df_cli_stem_from_path(fd.cFileName, stem, sizeof(stem));
                inspect_decl_sdk_type(dpath, sdk_type, sizeof(sdk_type));

                if (_stricmp(sdk_type, "enemy") == 0 && !out->enemy_def[0]) {
                    snprintf(out->enemy_def, sizeof(out->enemy_def),
                             "mods/%s/snapmaps/placeablesnapaiencounter/%s", out->salt, stem);
                    snprintf(out->detected_preset, sizeof(out->detected_preset), "%s", "enemy");
                } else if (_stricmp(sdk_type, "weapon") == 0 && !out->weapon_def[0]) {
                    snprintf(out->weapon_def, sizeof(out->weapon_def),
                             "mods/%s/weapon/%s", out->salt, stem);
                    if (!out->enemy_def[0]) {
                        snprintf(out->detected_preset, sizeof(out->detected_preset), "%s", "weapon");
                    }
                } else if (_stricmp(sdk_type, "prop") == 0 && !out->prop_def[0]) {
                    snprintf(out->prop_def, sizeof(out->prop_def),
                             "mods/%s/%s", out->salt, stem);
                    if (!out->enemy_def[0] && !out->weapon_def[0]) {
                        snprintf(out->detected_preset, sizeof(out->detected_preset), "%s", "prop");
                    }
                }
            } while (FindNextFileA(h, &fd));
            FindClose(h);
        }
    }

    char mod_rooms_dir[1200];
    char room_stem[128];
    df_cli_join_path(mod_rooms_dir, sizeof(mod_rooms_dir), mod_dir, "map-modules");
    scan_decl_folder_first_stem(mod_rooms_dir, room_stem, sizeof(room_stem));
    if (room_stem[0]) {
        snprintf(out->module_decl, sizeof(out->module_decl),
                 "maps/modules/%s/%s.decl", out->salt, room_stem);
        if (!out->enemy_def[0] && !out->weapon_def[0] && !out->prop_def[0]) {
            snprintf(out->detected_preset, sizeof(out->detected_preset), "%s", "module");
        }
    }

    char hud_dir[1200];
    char hud_stem[128];
    df_cli_join_path(hud_dir, sizeof(hud_dir), mod_dir, "player\\huds");
    scan_decl_folder_first_stem(hud_dir, hud_stem, sizeof(hud_stem));
    if (hud_stem[0]) {
        snprintf(out->gui_def, sizeof(out->gui_def), "mods/%s/gui/%s", out->salt, hud_stem);
        if (!out->enemy_def[0] && !out->weapon_def[0] && !out->prop_def[0] && !out->module_decl[0]) {
            snprintf(out->detected_preset, sizeof(out->detected_preset), "%s", "gui");
        }
    }

    return 1;
}

static void append_snap_entity(df_jbuf_t *jb, int *first_ent, int uid,
                               const char *class_name, const char *inherit_def,
                               const char *display_name,
                               float x, float y, float z,
                               int face_south, const char *extra_edit_kv)
{
    if (!*first_ent) df_jbuf_raw(jb, ",\n");
    *first_ent = 0;

    df_jbuf_raw(jb,
        "  {\n"
        "   \"customIcon\": {\n"
        "    \"targetType\": \"idDeclSnapCustomIcon\",\n"
        "    \"value\": null,\n"
        "    \"~type\": \"|pointer\"\n"
        "   },\n"
        "   \"displayName\": ");
    df_jbuf_str(jb, display_name ? display_name : "");
    df_jbuf_raw(jb,
        ",\n"
        "   \"entityDef\": {\n"
        "    \"className\": ");
    df_jbuf_str(jb, class_name);
    df_jbuf_raw(jb, ",\n    \"inherit\": ");
    df_jbuf_str(jb, inherit_def);
    df_jbuf_raw(jb,
        ",\n"
        "    \"name\": \"\",\n"
        "    \"state\": {\n"
        "     \"edit\": {\n");
    if (extra_edit_kv && extra_edit_kv[0]) {
        df_jbuf_raw(jb, extra_edit_kv);
        df_jbuf_raw(jb, ",\n");
    }
    if (face_south) {
        df_jbuf_raw(jb,
            "      \"spawnOrientation\": {\n"
            "       \"mat\": {\n"
            "        \"mat[0]\": { \"x\": 0, \"y\": -1 },\n"
            "        \"mat[1]\": { \"x\": 1, \"y\": 0 }\n"
            "       }\n"
            "      },\n");
    }
    df_jbuf_printf(jb,
        "      \"spawnPosition\": {\n"
        "       \"x\": %.2f,\n"
        "       \"y\": %.2f,\n"
        "       \"z\": %.2f\n"
        "      }\n"
        "     }\n"
        "    },\n"
        "    \"targetType\": \"idDeclEntityDef\",\n"
        "    \"~type\": \"idDeclEntityDef\",\n"
        "    \"~version\": 26\n"
        "   },\n"
        "   \"isMegaModel\": false,\n"
        "   \"layerMask\": 1,\n"
        "   \"pinned\": true,\n"
        "   \"restrictionMask\": 0,\n"
        "   \"uniqueId\": %d,\n"
        "   \"~type\": \"idSnapEntity\"\n"
        "  }",
        (double)x, (double)y, (double)z, uid);
}

extern "C" int df_sandbox_synthesize_arena(df_core_ctx_t *core_opt, const df_sandbox_req_t *req,
                                           df_sandbox_report_t *out_report, df_diag_list_t *diags)
{
    df_sandbox_report_t rep;
    sb_mod_probe_t probe;
    const char *req_preset = (req && req->preset && req->preset[0]) ? req->preset : "auto";

    memset(&rep, 0, sizeof(rep));
    if (!probe_mod_for_sandbox(core_opt, req ? req->mod_dir : NULL, &probe, diags)) {
        if (out_report) *out_report = rep;
        return 0;
    }

    const char *eff_preset = req_preset;
    if (_stricmp(req_preset, "auto") == 0) {
        eff_preset = probe.detected_preset;
    } else if (_stricmp(req_preset, "enemy") != 0 &&
               _stricmp(req_preset, "weapon") != 0 &&
               _stricmp(req_preset, "prop") != 0 &&
               _stricmp(req_preset, "gui") != 0 &&
               _stricmp(req_preset, "module") != 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SANDBOX_BAD_PRESET", req_preset, 0,
                    "Unknown sandbox preset; expected auto, enemy, weapon, prop, gui, or module.");
        if (out_report) *out_report = rep;
        return 0;
    }

    snprintf(rep.preset_used, sizeof(rep.preset_used), "%s", eff_preset);
    snprintf(rep.mod_id, sizeof(rep.mod_id), "%s", probe.salt);
    snprintf(rep.mod_name, sizeof(rep.mod_name), "%s", probe.name);
    snprintf(rep.mod_hash, sizeof(rep.mod_hash), "%s", probe.hash);

    /* Resolve output path strictly under %TEMP%\doomforge-sandbox\ unless caller supplied out_rawmap_path */
    if (req && req->out_rawmap_path && req->out_rawmap_path[0]) {
        snprintf(rep.out_rawmap_path, sizeof(rep.out_rawmap_path), "%s", req->out_rawmap_path);
    } else {
        char tmp_dir[MAX_PATH];
        GetTempPathA(sizeof(tmp_dir), tmp_dir);
        uint32_t seed = (req && req->seed > 0) ? req->seed : 1u;
        const char *tag = probe.salt[0] ? probe.salt : "vanilla";
        snprintf(rep.out_rawmap_path, sizeof(rep.out_rawmap_path),
                 "%sdoomforge-sandbox\\%s_%s_s%u.rawmap",
                 tmp_dir, tag, rep.preset_used, seed);
    }

    if (!df_cli_ensure_parent_dir(rep.out_rawmap_path)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SANDBOX_MKDIR_FAILED", rep.out_rawmap_path, 0,
                    "Could not create sandbox arena output directory.");
        if (out_report) *out_report = rep;
        return 0;
    }

    /* Select module declaration & placed target declaration */
    snprintf(rep.module_decl, sizeof(rep.module_decl), "%s", SANDBOX_BLANK_ROOM);
    if (_stricmp(eff_preset, "module") == 0) {
        if (req && req->target_def && req->target_def[0]) {
            snprintf(rep.module_decl, sizeof(rep.module_decl), "%s", req->target_def);
        } else if (probe.module_decl[0]) {
            snprintf(rep.module_decl, sizeof(rep.module_decl), "%s", probe.module_decl);
        }
        snprintf(rep.primary_target_def, sizeof(rep.primary_target_def), "%s", rep.module_decl);
    }

    int uids[16];
    size_t uid_count = 0;
    int first_ent = 1;
    df_jbuf_t ents_jb;
    df_jbuf_init(&ents_jb);

    /* Base portal caps (56, 57) and player combo start (61) */
    append_snap_entity(&ents_jb, &first_ent, 56, "idSnapMapCapEntity",
                       "snapmaps/visblockers/industrial/cap_05", "",
                       0.0f, 3840.0f, 0.0f, 0,
                       "      \"interaction\": { \"initalState\": \"interactables/doors/snap_door/Normal/Closed\" },\n"
                       "      \"props\": { \"capDecl\": \"doors/industrial_cap_05\", \"doorDecl\": \"doors/industrial_door_vertical\" }");
    uids[uid_count++] = 56;

    append_snap_entity(&ents_jb, &first_ent, 57, "idSnapMapCapEntity",
                       "snapmaps/visblockers/industrial/cap_10", "",
                       0.0f, -1280.0f, 0.0f, 1,
                       "      \"interaction\": { \"initalState\": \"interactables/doors/snap_door/Normal/Closed\" },\n"
                       "      \"props\": { \"capDecl\": \"doors/industrial_cap_10\", \"doorDecl\": \"doors/industrial_door_vertical\" }");
    uids[uid_count++] = 57;

    append_snap_entity(&ents_jb, &first_ent, 61, "idSnapMapGameEntity_ComboStart",
                       "player/coop/player_start", "sandbox_player_start",
                       0.0f, 128.0f, 0.0f, 0, NULL);
    uids[uid_count++] = 61;

    rep.player_world_pos[0] = 0.0f + SANDBOX_ROOM_OFF_X;
    rep.player_world_pos[1] = 128.0f + SANDBOX_ROOM_OFF_Y;
    rep.player_world_pos[2] = 0.0f + SANDBOX_ROOM_OFF_Z;

    const char *explicit_target = (req && req->target_def && req->target_def[0]) ? req->target_def : NULL;

    if (_stricmp(eff_preset, "enemy") == 0) {
        const char *edef = explicit_target ? explicit_target
                         : (probe.enemy_def[0] ? probe.enemy_def
                         : "snapmaps/placeablesnapaiencounter/imp");
        snprintf(rep.primary_target_def, sizeof(rep.primary_target_def), "%s", edef);

        /* Center combat arena encounter + elevated observer spawn anchor */
        append_snap_entity(&ents_jb, &first_ent, 70, "idPlaceableSnapAIEncounter",
                           edef, "sandbox_arena_enemy",
                           0.0f, 1408.0f, 0.0f, 1, NULL);
        uids[uid_count++] = 70;

        append_snap_entity(&ents_jb, &first_ent, 71, "idSnapMapRelayEntity",
                           "snapmaps/logic/relay", "sandbox_observer_spawn",
                           0.0f, -256.0f, 192.0f, 0, NULL);
        uids[uid_count++] = 71;
        rep.station_count = 2;
    } else if (_stricmp(eff_preset, "weapon") == 0) {
        const char *wdef = explicit_target ? explicit_target
                         : (probe.weapon_def[0] ? probe.weapon_def
                         : "snapmaps/pickups/coop_pickup_spawner_combat_shotgun");
        snprintf(rep.primary_target_def, sizeof(rep.primary_target_def), "%s", wdef);

        /* Weapon loadout pickup beside player start */
        append_snap_entity(&ents_jb, &first_ent, 70, "idSnapMapGameEntity_Spawner",
                           wdef, "sandbox_weapon_loadout",
                           96.0f, 192.0f, 0.0f, 0, NULL);
        uids[uid_count++] = 70;

        /* Station A: Ballistic & DPS target mannequin */
        append_snap_entity(&ents_jb, &first_ent, 71, "idPlaceableSnapAIEncounter",
                           "snapmaps/placeablesnapaiencounter/possessed_scientist",
                           "sandbox_station_ballistic",
                           -512.0f, 1408.0f, 0.0f, 1, NULL);
        uids[uid_count++] = 71;

        /* Station B: 0x18 shoot-through railing penetration fixture + target */
        append_snap_entity(&ents_jb, &first_ent, 72, "idSnapMapPropEntity",
                           "snapmaps/props/industrial/railing_01",
                           "sandbox_station_railing_0x18",
                           0.0f, 1024.0f, 0.0f, 0, NULL);
        uids[uid_count++] = 72;

        append_snap_entity(&ents_jb, &first_ent, 73, "idPlaceableSnapAIEncounter",
                           "snapmaps/placeablesnapaiencounter/imp",
                           "sandbox_station_railing_target",
                           0.0f, 1408.0f, 0.0f, 1, NULL);
        uids[uid_count++] = 73;

        /* Station C: CombatSetPain stagger / Glory-Kill puppet pedestal */
        append_snap_entity(&ents_jb, &first_ent, 74, "idPlaceableSnapAIEncounter",
                           "snapmaps/placeablesnapaiencounter/hell_knight",
                           "sandbox_station_puppet",
                           512.0f, 1408.0f, 0.0f, 1, NULL);
        uids[uid_count++] = 74;
        rep.station_count = 3;
    } else if (_stricmp(eff_preset, "prop") == 0 || _stricmp(eff_preset, "gui") == 0) {
        int is_gui = (_stricmp(eff_preset, "gui") == 0);
        const char *pdef = explicit_target ? explicit_target
                         : (is_gui && probe.gui_def[0] ? probe.gui_def
                         : (probe.prop_def[0] ? probe.prop_def
                         : "snapmaps/props/industrial/crate_small_01"));
        snprintf(rep.primary_target_def, sizeof(rep.primary_target_def), "%s", pdef);

        append_snap_entity(&ents_jb, &first_ent, 70,
                           is_gui ? "idGuiEntity" : "idSnapMapPropEntity",
                           pdef, is_gui ? "sandbox_gui_terminal" : "sandbox_prop_stage",
                           0.0f, 512.0f, 0.0f, 1, NULL);
        uids[uid_count++] = 70;
        rep.station_count = 1;
    } else {
        /* module mode: chamber itself is the primary test target */
        rep.station_count = 1;
    }

    rep.entity_count = uid_count;

    /* Assemble complete SnapMap .rawmap JSON body */
    df_jbuf_t map_jb;
    df_jbuf_init(&map_jb);
    df_jbuf_raw(&map_jb,
        "{\n"
        " \"customFilterAllocCount\": 0,\n"
        " \"doorsAndCaps\": {\n"
        "  \"portalDoors\": [ 56, 57 ],\n"
        "  \"portalFrames\": [ -1, -1 ],\n"
        "  \"~type\": \"idSnapDoorsAndCaps\"\n"
        " },\n"
        " \"entities\": [\n");
    if (ents_jb.p) df_jbuf_raw_n(&map_jb, ents_jb.p, ents_jb.len);
    df_jbuf_free(&ents_jb);
    df_jbuf_raw(&map_jb, "\n ],\n \"instanceEntities\": {\n");
    df_jbuf_printf(&map_jb, "  \"keyValues\": [ 0, %zu, %zu ],\n  \"values\": [ ",
                   uid_count, uid_count);
    for (size_t i = 0; i < uid_count; i++) {
        if (i > 0) df_jbuf_raw(&map_jb, ", ");
        df_jbuf_printf(&map_jb, "%d", uids[i]);
    }
    df_jbuf_raw(&map_jb,
        " ],\n"
        "  \"~type\": \"idIndexMultimap\"\n"
        " },\n"
        " \"instances\": [\n"
        "  {\n"
        "   \"difficultyOffset\": 0,\n"
        "   \"environmentName\": \"snapmap/base\",\n"
        "   \"layerMask\": 1,\n"
        "   \"moduleName\": ");
    df_jbuf_str(&map_jb, rep.module_decl);
    df_jbuf_printf(&map_jb,
        ",\n"
        "   \"orientation\": 0,\n"
        "   \"origin\": {\n"
        "    \"x\": %.1f,\n"
        "    \"y\": %.1f,\n"
        "    \"z\": %.1f,\n"
        "    \"~type\": \"idVec3\"\n"
        "   },\n"
        "   \"restrictionMask\": 0,\n"
        "   \"~type\": \"idSnapInstance\"\n"
        "  }\n"
        " ],\n"
        " \"references\": {\n"
        "  \"entityEntRefs\": { \"keyValues\": [ 0, 0 ], \"values\": [], \"~type\": \"idIndexMultimap\" },\n"
        "  \"entitySnapRefs\": { \"keyValues\": [ 0, 0 ], \"values\": [], \"~type\": \"idIndexMultimap\" },\n"
        "  \"~type\": \"idSnapReferences\"\n"
        " }\n"
        "}",
        (double)SANDBOX_ROOM_OFF_X, (double)SANDBOX_ROOM_OFF_Y, (double)SANDBOX_ROOM_OFF_Z);

    const char *final_bytes = map_jb.p;
    size_t final_len = map_jb.len;
    char *carrier_buf = NULL;
    size_t carrier_len = 0;

    /* Embed format-3 Rule-46 mod dependency carrier via libsnapmap_core sh_carrier_put */
    if (probe.has_mod && probe.salt[0]) {
        df_jbuf_t mods_jb;
        df_jbuf_init(&mods_jb);
        df_jbuf_raw(&mods_jb, "[{\"mod\":");
        df_jbuf_str(&mods_jb, probe.salt);
        df_jbuf_raw(&mods_jb, ",\"name\":");
        df_jbuf_str(&mods_jb, probe.name);
        df_jbuf_printf(&mods_jb, ",\"size\":%llu,\"local\":true",
                       (unsigned long long)probe.total_size);
        if (strlen(probe.hash) == 64) {
            df_jbuf_raw(&mods_jb, ",\"build\":");
            df_jbuf_str(&mods_jb, probe.hash);
        }
        df_jbuf_raw(&mods_jb, ",\"roots\":[\"map\"");
        if (strncmp(rep.primary_target_def, "mods/", 5) == 0 ||
            strncmp(rep.primary_target_def, "maps/modules/", 13) == 0) {
            if (strcmp(rep.primary_target_def, SANDBOX_BLANK_ROOM) != 0) {
                df_jbuf_raw(&mods_jb, ",");
                df_jbuf_str(&mods_jb, rep.primary_target_def);
            }
        }
        df_jbuf_raw(&mods_jb, "]}]");

        char cerr[128] = "";
        if (mods_jb.p) {
            carrier_buf = sh_carrier_put(map_jb.p, map_jb.len, "mods",
                                         mods_jb.p, mods_jb.len, &carrier_len,
                                         cerr, sizeof(cerr));
        }
        df_jbuf_free(&mods_jb);

        if (!carrier_buf) {
            df_jbuf_free(&map_jb);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SANDBOX_CARRIER_FAILED",
                        rep.out_rawmap_path, 0,
                        cerr[0] ? cerr : "Failed embedding format-3 Rule-46 carrier into sandbox .rawmap.");
            if (out_report) *out_report = rep;
            return 0;
        }
        final_bytes = carrier_buf;
        final_len = carrier_len;
    }

    /* Self-check carrier integrity via sh_carrier_view_read before writing disk */
    sh_carrier_view cview;
    memset(&cview, 0, sizeof(cview));
    if (!sh_carrier_view_read(final_bytes, final_len, &cview) ||
        cview.state == SH_CARRIER_MALFORMED) {
        if (carrier_buf) HeapFree(GetProcessHeap(), 0, carrier_buf);
        df_jbuf_free(&map_jb);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SANDBOX_CARRIER_VERIFY_FAILED",
                    rep.out_rawmap_path, 0, "Synthesized sandbox .rawmap failed carrier verification.");
        if (out_report) *out_report = rep;
        return 0;
    }

    int wrote = df_cli_write_bytes(rep.out_rawmap_path, (const unsigned char *)final_bytes, final_len);
    if (carrier_buf) HeapFree(GetProcessHeap(), 0, carrier_buf);
    df_jbuf_free(&map_jb);

    if (!wrote) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SANDBOX_WRITE_FAILED",
                    rep.out_rawmap_path, 0, "Could not write synthesized sandbox .rawmap to disk.");
        if (out_report) *out_report = rep;
        return 0;
    }

    rep.ok = 1;
    if (out_report) *out_report = rep;
    return 1;
}
