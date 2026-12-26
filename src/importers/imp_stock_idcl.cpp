/* imp_stock_idcl.cpp -- Clean-room adapters for:
 *   1. "stock2016": DOOM 2016 mounted stock archives (df_core_stock_list/read) + loose staging
 *   2. "eternal":   DOOM Eternal IDCL v12 .resources + Oodle Kraken + BIM v21 + .streamdb + UI catalog
 *   3. "darkages":  DOOM: The Dark Ages IDCL v13 .resources + packagemapspec.json + BIM v21 + living wounds
 *
 * Zero fabricated fallback textures, cube meshes, humanoid rigs, or sine-wave WAVs are emitted.
 * Missing source payloads fail honestly with structured DF_IMPORT_* diagnostics. Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "imp_idcl.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

static uint16_t rd_le16(const uint8_t *p)
{
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static bool is_full_idcl_install(const char *resolved_root)
{
    if (!resolved_root || !resolved_root[0] || !imp_dir_exists(resolved_root)) return false;
    return imp_file_exists(imp_join_path(resolved_root, "base\\gameresources.resources")) ||
           imp_file_exists(imp_join_path(resolved_root, "gameresources.resources"));
}

/* =========================================================================
 * 1. STOCK 2016 ADAPTER ("stock2016")
 * ========================================================================= */

static const char *classify_stock_asset_kind(const std::string &p)
{
    if (imp_starts_with_ci(p, "generated/decls/entitydef/") || imp_starts_with_ci(p, "entities/")) return "entity";
    if (imp_starts_with_ci(p, "generated/decls/material") || imp_starts_with_ci(p, "materials/")) return "material";
    if (imp_ends_with_ci(p, ".bmodel") || imp_ends_with_ci(p, ".bmd6model") || imp_ends_with_ci(p, ".obj") || imp_ends_with_ci(p, ".glb")) return "model";
    if (imp_ends_with_ci(p, ".bimage") || imp_ends_with_ci(p, ".png") || imp_ends_with_ci(p, ".tga")) return "image";
    if (imp_ends_with_ci(p, ".bnk") || imp_ends_with_ci(p, ".wav")) return "sound";
    return "decl";
}

int imp_list_stock2016(df_core_ctx_t *core, const char *source_root, const char *filter,
                       char **out_json, df_diag_list_t *diags)
{
    (void)diags;
    imp_strbuf_t js;
    const char *eff_root = (source_root && source_root[0]) ? source_root
                         : ((core && core->has_doom_install) ? core->doom_root : "");
    js.puts_raw("{\"ok\":true,\"game\":\"stock2016\",\"source_root\":");
    js.put_json_str(eff_root);
    js.puts_raw(",\"items\":[");
    size_t emitted = 0;

    if (source_root && source_root[0] && imp_dir_exists(source_root) &&
        !imp_file_exists(imp_join_path(source_root, "base\\gameresources.index"))) {
        std::vector<std::string> rels;
        imp_walk_files_recursive(source_root, &rels);
        for (size_t i = 0; i < rels.size(); ++i) {
            if (filter && filter[0] && !imp_ci_contains(rels[i], filter)) continue;
            if (emitted++ > 0) js.putc_raw(',');
            js.puts_raw("{\"id\":"); js.put_json_str(rels[i].c_str());
            js.puts_raw(",\"kind\":"); js.put_json_str(classify_stock_asset_kind(rels[i]));
            js.puts_raw(",\"container\":\"staging\"}");
        }
    } else {
        df_core_ctx_t temp_core;
        memset(&temp_core, 0, sizeof(temp_core));
        const df_core_ctx_t *use_core = core;
        bool own_temp = false;
        if ((!use_core || !use_core->has_doom_install) && source_root && source_root[0]) {
            if (df_core_init(&temp_core, source_root, NULL, NULL) && temp_core.has_doom_install) {
                use_core = &temp_core;
                own_temp = true;
            }
        }
        if (use_core && use_core->has_doom_install) {
            df_stock_list_t list;
            memset(&list, 0, sizeof(list));
            if (df_core_stock_list(use_core, (filter && filter[0]) ? filter : "generated/decls/entitydef/", &list)) {
                size_t cap = list.count < 512u ? list.count : 512u;
                for (size_t i = 0; i < cap; ++i) {
                    if (emitted++ > 0) js.putc_raw(',');
                    js.puts_raw("{\"id\":"); js.put_json_str(list.paths[i]);
                    js.puts_raw(",\"kind\":"); js.put_json_str(classify_stock_asset_kind(list.paths[i]));
                    js.puts_raw(",\"container\":\"gameresources\"}");
                }
                df_stock_list_free(&list);
            }
        }
        if (own_temp) df_core_shutdown(&temp_core);
    }

    js.puts_raw("]}");
    if (out_json) *out_json = js.detach_malloc();
    return 1;
}

int imp_import_stock2016(df_core_ctx_t *core, const df_import_req_t *req,
                         const char *resolved_root, df_import_report_t *report,
                         df_diag_list_t *diags)
{
    std::string target = imp_sanitize_ident(
        (req->as_name && req->as_name[0]) ? req->as_name : req->asset_spec, "stock_prop");
    std::string stage_dir_rel = std::string(".studio/sources/stock2016/") + target;

    std::string staged_decl_text;
    std::string staged_img_abs;
    std::vector<uint8_t> stock_bimage_bytes;
    std::string staged_mesh_abs;
    std::vector<uint8_t> stock_bmodel_bytes;
    std::vector<std::pair<std::string, std::vector<uint8_t>>> loose_files;
    std::string stock_sha256;
    std::string stock_model_ref;

    bool used_loose = false;
    if (resolved_root && resolved_root[0] && imp_dir_exists(resolved_root) &&
        !imp_file_exists(imp_join_path(resolved_root, "base\\gameresources.index"))) {
        used_loose = true;
        std::vector<std::string> rels;
        imp_walk_files_recursive(resolved_root, &rels);
        std::string spec_stem = imp_sanitize_ident(req->asset_spec, "");
        for (size_t i = 0; i < rels.size(); ++i) {
            const std::string &r = rels[i];
            if (!spec_stem.empty() && strcmp(req->asset_spec, "*") != 0 &&
                !imp_ci_contains(r, req->asset_spec) && !imp_ci_contains(r, spec_stem.c_str()) &&
                rels.size() > 6u) {
                continue;
            }
            std::vector<uint8_t> bytes;
            if (!imp_read_file_bytes(imp_join_path(resolved_root, r), &bytes)) continue;
            std::string base_fn = imp_norm_slashes(r);
            size_t sl = base_fn.find_last_of('/');
            if (sl != std::string::npos) base_fn = base_fn.substr(sl + 1u);
            loose_files.emplace_back(base_fn, std::move(bytes));
        }
    }

    if (!used_loose) {
        df_core_ctx_t temp_core;
        memset(&temp_core, 0, sizeof(temp_core));
        const df_core_ctx_t *use_core = core;
        bool own_temp = false;
        if ((!use_core || !use_core->has_doom_install) && resolved_root && resolved_root[0]) {
            if (df_core_init(&temp_core, resolved_root, NULL, NULL) && temp_core.has_doom_install) {
                use_core = &temp_core;
                own_temp = true;
            }
        }
        if (use_core && use_core->has_doom_install) {
            unsigned char *raw = NULL;
            size_t raw_len = 0;
            if (df_core_stock_read(use_core, req->asset_spec, &raw, &raw_len) && raw) {
                df_stock_info_t sinfo;
                if (df_core_stock_identify(use_core, req->asset_spec, &sinfo)) {
                    stock_sha256 = sinfo.sha256;
                }
                if (imp_ends_with_ci(req->asset_spec, ".bmodel")) {
                    stock_bmodel_bytes.assign(raw, raw + raw_len);
                } else if (imp_ends_with_ci(req->asset_spec, ".bimage")) {
                    stock_bimage_bytes.assign(raw, raw + raw_len);
                } else if (imp_ends_with_ci(req->asset_spec, ".decl")) {
                    staged_decl_text.assign((const char *)raw, raw_len);
                    /* Extract stock model reference when cloning an entityDef */
                    const char *mp = strstr(staged_decl_text.c_str(), "model");
                    while (mp) {
                        const char *eq = strchr(mp + 5, '=');
                        const char *nl = strchr(mp + 5, '\n');
                        if (eq && (!nl || eq < nl)) {
                            const char *q1 = strchr(eq, '"');
                            const char *q2 = q1 ? strchr(q1 + 1, '"') : NULL;
                            if (q1 && q2 && (!nl || q2 < nl)) {
                                stock_model_ref.assign(q1 + 1, (size_t)(q2 - (q1 + 1)));
                                break;
                            }
                        }
                        mp = strstr(mp + 5, "model");
                    }
                } else {
                    free(raw);
                    if (own_temp) df_core_shutdown(&temp_core);
                    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_UNSUPPORTED_ASSET", req->asset_spec, 0,
                                "Stock DOOM 2016 import supports .decl, .bmodel, and .bimage resources.");
                    return 0;
                }
                free(raw);
            } else {
                if (own_temp) df_core_shutdown(&temp_core);
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_NOT_FOUND", req->asset_spec, 0,
                            "Requested stock DOOM 2016 resource was not found in mounted archives.");
                return 0;
            }
        } else {
            if (own_temp) df_core_shutdown(&temp_core);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_NO_INSTALL", req->asset_spec, 0,
                        "DOOM 2016 install or staging source_root is required for stock2016 import.");
            return 0;
        }
        if (own_temp) df_core_shutdown(&temp_core);
    }

    /* Pre-validate staged loose bundle BEFORE writing workspace files so missing payloads never fabricate */
    bool has_loose_img = false, has_loose_mesh = false, has_loose_decl = false;
    for (const auto &lf : loose_files) {
        std::string ext = imp_filename_ext_lower(lf.first);
        if (ext == ".png" || ext == ".tga" || ext == ".bimage") has_loose_img = true;
        else if (ext == ".obj" || ext == ".glb" || ext == ".bmodel") has_loose_mesh = true;
        else if (ext == ".decl") has_loose_decl = true;
    }

    if (used_loose && !has_loose_mesh && !has_loose_img && !has_loose_decl) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_UNSUPPORTED_ASSET", req->asset_spec, 0,
                    "Staging directory contains no decodable .bmodel/.obj/.glb geometry, .bimage/.png/.tga texture, or .decl.");
        return 0;
    }
    if (used_loose && has_loose_mesh && !has_loose_img) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_MISSING_TEXTURE", req->asset_spec, 0,
                    "Prop geometry import requires a real .png, .tga, or .bimage texture (refusing to synthesize placeholder albedo).");
        return 0;
    }
    if (used_loose && has_loose_img && !has_loose_mesh && !has_loose_decl) {
        /* Pure image import -> cook real HUD/prop texture without fabricating a 32x32x32 box mesh */
    } else if (used_loose && has_loose_decl && !has_loose_mesh && !has_loose_img) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_MISSING_GEOMETRY", req->asset_spec, 0,
                    "Loose stock prop import has a .decl without real mesh/texture files (refusing to synthesize box mesh or 16x16 albedo).");
        return 0;
    }

    std::string salt;
    if (!imp_prepare_mod_workspace(req->into_mod_dir, target.c_str(), target.c_str(),
                                   "prop", &salt, report, diags)) {
        return 0;
    }
    imp_ensure_dir(imp_join_path(req->into_mod_dir, stage_dir_rel));

    std::vector<imp_audio_clip_in_t> audio_clips;
    for (const auto &lf : loose_files) {
        std::string dst_rel = stage_dir_rel + "/" + lf.first;
        imp_stage_source_bytes(req->into_mod_dir, dst_rel, lf.second.data(), lf.second.size(), report);
        std::string dst_abs = imp_join_path(req->into_mod_dir, dst_rel);
        std::string ext = imp_filename_ext_lower(lf.first);
        if (ext == ".decl" && staged_decl_text.empty()) {
            staged_decl_text.assign((const char *)lf.second.data(), lf.second.size());
        } else if ((ext == ".png" || ext == ".tga") && staged_img_abs.empty()) {
            staged_img_abs = dst_abs;
        } else if (ext == ".bimage" && stock_bimage_bytes.empty()) {
            stock_bimage_bytes = lf.second;
        } else if ((ext == ".obj" || ext == ".glb" || ext == ".bmodel") && staged_mesh_abs.empty()) {
            staged_mesh_abs = dst_abs;
        } else if (ext == ".wav") {
            audio_clips.push_back({ std::string("play_") + target, dst_abs });
        }
    }

    if (!stock_sha256.empty()) {
        imp_strbuf_t ptr_js;
        ptr_js.puts_raw("{\n  \"resource_path\": "); ptr_js.put_json_str(req->asset_spec);
        ptr_js.puts_raw(",\n  \"sha256\": "); ptr_js.put_json_str(stock_sha256.c_str());
        ptr_js.puts_raw("\n}\n");
        imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/stock_pointer.json",
                               ptr_js.buf.data(), ptr_js.buf.size(), report);
    }

    bool has_cooked_tex = false;
    bool is_cutout = false;
    std::string bim_rel = std::string("images/") + target + "_albedo.bimage";
    if (!staged_img_abs.empty()) {
        if (!imp_cook_image_file_to_bimage(req->into_mod_dir, staged_img_abs, bim_rel,
                                           DF_IMG_ALBEDO_SRGB, &is_cutout, report, diags)) {
            return 0;
        }
        has_cooked_tex = true;
    } else if (!stock_bimage_bytes.empty()) {
        df_bimage_file_t bfile;
        memset(&bfile, 0, sizeof(bfile));
        if (!df_bimage_parse(stock_bimage_bytes.data(), stock_bimage_bytes.size(), &bfile, diags) ||
            bfile.mip_record_count == 0) {
            df_bimage_free(&bfile);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_BAD_BIMAGE", req->asset_spec, 0,
                        "Failed to parse stock DOOM 2016 BIM v7 .bimage resource.");
            return 0;
        }
        uint8_t *rgba = NULL;
        uint32_t w = 0, h = 0;
        bool dec_ok = df_bimage_decode_mip_rgba8(&bfile, 0, &rgba, &w, &h, diags) != 0 && rgba != NULL;
        df_bimage_free(&bfile);
        if (!dec_ok) return 0;
        bool cok = imp_cook_rgba_to_bimage(req->into_mod_dir, stage_dir_rel + "/" + target + "_albedo.png",
                                           bim_rel, rgba, (int)w, (int)h, DF_IMG_ALBEDO_SRGB,
                                           &is_cutout, report, diags);
        free(rgba);
        if (!cok) return 0;
        has_cooked_tex = true;
    }

    std::string mat_logical;
    std::string mat_rel = std::string("materials/") + target + "_mat.decl";
    if (has_cooked_tex) {
        mat_logical = std::string("mods/") + salt + "/" + target + "_mat";
        imp_strbuf_t mat_sb;
        mat_sb.puts_raw("{\n\ttype layered\n");
        if (is_cutout) mat_sb.puts_raw("\talphatest 0.5\n\ttwosided\n");
        mat_sb.appendf("\tlayer1 \"mods/%s/%s_albedo.tga\"\n}\n", salt.c_str(), target.c_str());
        if (!imp_write_cst_file(req->into_mod_dir, mat_rel.c_str(), mat_sb.buf, report, diags)) return 0;
    }

    bool has_cooked_model = false;
    std::string bmodel_rel = std::string("meshes/") + target + ".bmodel";
    if (!stock_bmodel_bytes.empty() || (!staged_mesh_abs.empty() && imp_ends_with_ci(staged_mesh_abs, ".bmodel"))) {
        std::vector<uint8_t> raw_bm = stock_bmodel_bytes;
        if (raw_bm.empty() && !imp_read_file_bytes(staged_mesh_abs, &raw_bm)) return 0;
        if (!mat_logical.empty()) {
            uint8_t *rebound = NULL;
            size_t rebound_len = 0;
            if (!df_bmodel_rebind_materials(raw_bm.data(), raw_bm.size(), NULL, 0,
                                            mat_logical.c_str(), &rebound, &rebound_len, diags)) {
                return 0;
            }
            bool ok = imp_write_binary_with_undo(req->into_mod_dir, bmodel_rel.c_str(),
                                                 rebound, rebound_len, report, diags);
            free(rebound);
            if (!ok) return 0;
        } else {
            if (!imp_write_binary_with_undo(req->into_mod_dir, bmodel_rel.c_str(),
                                            raw_bm.data(), raw_bm.size(), report, diags)) {
                return 0;
            }
        }
        has_cooked_model = true;
    } else if (!staged_mesh_abs.empty()) {
        std::string tmp_bmodel = imp_join_path(req->into_mod_dir, ".studio/local/_tmp_stock.bmodel");
        df_cook_model_req_t mreq;
        memset(&mreq, 0, sizeof(mreq));
        mreq.kind = DF_MODEL_STATIC_BMODEL;
        mreq.input_path = staged_mesh_abs.c_str();
        mreq.output_path = tmp_bmodel.c_str();
        mreq.material_path = mat_logical.c_str();
        mreq.scale = 1.0f;
        if (!df_cook_model(&mreq, diags)) return 0;
        std::vector<uint8_t> cooked_bm;
        imp_read_file_bytes(tmp_bmodel, &cooked_bm);
        DeleteFileA(tmp_bmodel.c_str());
        if (!imp_write_binary_with_undo(req->into_mod_dir, bmodel_rel.c_str(),
                                        cooked_bm.data(), cooked_bm.size(), report, diags)) {
            return 0;
        }
        has_cooked_model = true;
    }

    if (!audio_clips.empty()) {
        if (!imp_cook_wavs_to_bnk(req->into_mod_dir, target.c_str(),
                                  std::string("sounds/") + target + ".bnk",
                                  audio_clips, report, diags)) {
            return 0;
        }
    }

    std::string primary_decl = mat_rel;
    if (has_cooked_model || !staged_decl_text.empty()) {
        int health_val = 150;
        if (!staged_decl_text.empty()) {
            const char *hp = strstr(staged_decl_text.c_str(), "health");
            if (hp) {
                while (*hp && !isdigit((unsigned char)*hp) && *hp != '\n') ++hp;
                if (isdigit((unsigned char)*hp)) health_val = atoi(hp);
            }
        }
        std::string model_val = has_cooked_model
                              ? (std::string("mods/") + salt + "/" + target + ".lwo")
                              : stock_model_ref;
        if (model_val.empty()) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_UNSUPPORTED_ASSET", req->asset_spec, 0,
                        "Stock declaration has no model reference or geometry payload.");
            return 0;
        }

        std::string ent_rel = std::string("entities/") + target + ".decl";
        imp_strbuf_t ent_sb;
        ent_sb.puts_raw("{\n\tedit = {\n");
        ent_sb.appendf("\t\tstartingHealth = %d;\n", health_val);
        ent_sb.puts_raw("\t\trenderModelInfo = {\n");
        ent_sb.appendf("\t\t\tmodel = \"%s\";\n", model_val.c_str());
        ent_sb.puts_raw("\t\t};\n\t}\n}\n");
        if (!imp_write_cst_file(req->into_mod_dir, ent_rel.c_str(), ent_sb.buf, report, diags)) return 0;
        primary_decl = ent_rel;
    }

    if (!imp_emit_coop_main_lua(req->into_mod_dir, NULL, report, diags)) return 0;

    std::string recipe_rel = std::string(".studio/recipes/stock2016/") + target + ".import.json";
    imp_strbuf_t rec;
    rec.puts_raw("{\n  \"game\": \"stock2016\",\n  \"asset_spec\": ");
    rec.put_json_str(req->asset_spec);
    rec.puts_raw(",\n  \"target\": "); rec.put_json_str(target.c_str());
    if (!stock_sha256.empty()) {
        rec.puts_raw(",\n  \"stock_pointer_sha256\": "); rec.put_json_str(stock_sha256.c_str());
    }
    rec.puts_raw(",\n  \"primary_decl\": "); rec.put_json_str(primary_decl.c_str());
    rec.puts_raw("\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, recipe_rel.c_str(), rec.buf, report, diags)) return 0;

    strncpy_s(report->primary_decl_rel, sizeof(report->primary_decl_rel), primary_decl.c_str(), _TRUNCATE);
    strncpy_s(report->recipe_rel, sizeof(report->recipe_rel), recipe_rel.c_str(), _TRUNCATE);
    report->ok = 1;
    return 1;
}

/* =========================================================================
 * SHARED IDCL LISTING & DECODING HELPERS (ETERNAL v12 & DARK AGES v13)
 * ========================================================================= */

static int list_idcl_common(const char *game_kind, uint32_t ver, const char *resolved_root,
                            const char *filter, char **out_json, df_diag_list_t *diags)
{
    imp_idcl_scope_t scope = is_full_idcl_install(resolved_root) ? IMP_IDCL_SCOPE_SHARED : IMP_IDCL_SCOPE_ALL;
    imp_idcl_mount_t mount;
    if (!imp_idcl_mount(resolved_root, ver, scope, &mount, diags)) return 0;

    imp_strbuf_t js;
    js.puts_raw("{\"ok\":true,\"game\":"); js.put_json_str(game_kind);
    js.puts_raw(",\"source_root\":"); js.put_json_str(resolved_root ? resolved_root : "");
    js.puts_raw(",\"items\":[");
    size_t emitted = 0;
    for (size_t i = 0; i < mount.entries.size() && emitted < 1024u; ++i) {
        const imp_idcl_entry_t &e = mount.entries[i];
        const char *ui_cat = imp_classify_idcl_ui_category(e.res_type, e.name);
        if (filter && filter[0] &&
            !imp_ci_contains(e.name, filter) &&
            !imp_ci_contains(e.res_type, filter) &&
            !(ui_cat[0] && imp_ci_contains(ui_cat, filter))) {
            continue;
        }
        if (emitted++ > 0) js.putc_raw(',');
        js.puts_raw("{\"id\":"); js.put_json_str(e.name.c_str());
        js.puts_raw(",\"kind\":"); js.put_json_str(e.res_type.c_str());
        if (ui_cat[0]) {
            js.puts_raw(",\"ui_category\":"); js.put_json_str(ui_cat);
        }
        js.appendf(",\"size\":%llu,\"comp_mode\":%u}",
                   (unsigned long long)e.uncomp_size, (unsigned)e.comp_mode);
    }
    js.puts_raw("]}");
    if (out_json) *out_json = js.detach_malloc();
    return 1;
}

static bool decode_idcl_image_or_file_to_bimage(imp_idcl_mount_t &mount, const imp_idcl_entry_t &e,
                                                const std::vector<uint8_t> &raw,
                                                const char *mod_dir, const std::string &stage_abs,
                                                const std::string &stage_png_rel,
                                                const std::string &out_bim_rel,
                                                bool *out_cutout, df_import_report_t *report,
                                                df_diag_list_t *diags)
{
    std::string ext = imp_filename_ext_lower(e.name);
    if (raw.size() >= 4u && memcmp(raw.data(), "BIM", 3u) == 0 && (raw[3] == 21u || raw[3] == 22u)) {
        std::vector<uint8_t> rgba;
        int w = 0, h = 0;
        if (!imp_bim_decode_rgba(mount, e, &rgba, &w, &h, NULL, diags)) return false;
        return imp_cook_rgba_to_bimage(mod_dir, stage_png_rel, out_bim_rel,
                                       rgba.data(), w, h, DF_IMG_ALBEDO_SRGB,
                                       out_cutout, report, diags);
    }
    if (ext == ".png" || ext == ".tga" ||
        (raw.size() >= 8u && memcmp(raw.data(), "\x89PNG\r\n\x1a\n", 8u) == 0)) {
        return imp_cook_image_file_to_bimage(mod_dir, stage_abs, out_bim_rel,
                                             DF_IMG_ALBEDO_SRGB, out_cutout, report, diags);
    }
    if (raw.size() >= 8u && memcmp(raw.data(), "RGBA", 4u) == 0) {
        int w = (int)rd_le16(raw.data() + 4u);
        int h = (int)rd_le16(raw.data() + 6u);
        if (w > 0 && h > 0 && raw.size() >= 8u + (size_t)w * (size_t)h * 4u) {
            return imp_cook_rgba_to_bimage(mod_dir, stage_png_rel, out_bim_rel,
                                           raw.data() + 8u, w, h, DF_IMG_ALBEDO_SRGB,
                                           out_cutout, report, diags);
        }
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_BIM_INVALID", e.name.c_str(), 0,
                "Image resource is neither a valid BIM v21 stream nor a PNG/TGA texture.");
    return false;
}

/* =========================================================================
 * 2. DOOM ETERNAL ADAPTER ("eternal")
 * ========================================================================= */

int imp_list_eternal(const char *resolved_root, const char *filter,
                     char **out_json, df_diag_list_t *diags)
{
    return list_idcl_common("eternal", 12u, resolved_root, filter, out_json, diags);
}

int imp_import_eternal(const df_import_req_t *req, const char *resolved_root,
                       df_import_report_t *report, df_diag_list_t *diags)
{
    bool full_inst = is_full_idcl_install(resolved_root);
    imp_idcl_mount_t mount;
    if (!imp_idcl_mount(resolved_root, 12u, full_inst ? IMP_IDCL_SCOPE_SHARED : IMP_IDCL_SCOPE_ALL, &mount, diags)) {
        return 0;
    }

    std::string target = imp_sanitize_ident(
        (req->as_name && req->as_name[0]) ? req->as_name : req->asset_spec, "eternal_actor");
    std::string spec_stem = imp_sanitize_ident(req->asset_spec, "");

    auto collect_matches = [&](const imp_idcl_mount_t &m, std::vector<const imp_idcl_entry_t *> &out) {
        out.clear();
        for (size_t i = 0; i < m.entries.size(); ++i) {
            if (_stricmp(m.entries[i].name.c_str(), req->asset_spec) == 0) {
                out.clear();
                out.push_back(&m.entries[i]);
                return;
            }
            if (strcmp(req->asset_spec, "*") == 0 ||
                imp_ci_contains(m.entries[i].name, req->asset_spec) ||
                (!spec_stem.empty() && imp_ci_contains(m.entries[i].name, spec_stem.c_str()))) {
                out.push_back(&m.entries[i]);
            }
        }
    };

    std::vector<const imp_idcl_entry_t *> matched;
    collect_matches(mount, matched);
    if (matched.empty() && full_inst) {
        if (!imp_idcl_mount(resolved_root, 12u, IMP_IDCL_SCOPE_ALL, &mount, diags)) return 0;
        collect_matches(mount, matched);
    }
    if (matched.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ASSET_NOT_FOUND", req->asset_spec, 0,
                    "No matching asset entries found in Eternal .resources / staging bundle.");
        return 0;
    }

    /* Delegate UI / HUD assets (cswf, font, UI icon/atlas, reticle, GUI material2) to the real UI importer */
    if (matched.size() == 1u) {
        const char *ui_cat = imp_classify_idcl_ui_category(matched[0]->res_type, matched[0]->name);
        if (ui_cat[0]) {
            df_import_ui_req_t ureq;
            memset(&ureq, 0, sizeof(ureq));
            ureq.game_kind = "eternal";
            ureq.source_root = resolved_root;
            ureq.asset_id = matched[0]->name.c_str();
            ureq.into_mod_dir = req->into_mod_dir;
            ureq.as_name = req->as_name;
            ureq.emit_crosshair_decl = (strcmp(ui_cat, "reticle") == 0) ? 1 : 0;
            df_import_ui_report_t urep;
            memset(&urep, 0, sizeof(urep));
            return imp_import_ui_element_impl(NULL, &ureq, resolved_root, &urep, report, diags);
        }
    }

    /* Pre-read matched entries so missing geometry/texture fails BEFORE writing workspace scaffolds */
    struct ReadEntry {
        const imp_idcl_entry_t *ent;
        std::vector<uint8_t> raw;
    };
    std::vector<ReadEntry> payloads;
    payloads.reserve(matched.size());
    bool has_image = false, has_skinned_glb = false, has_static_obj = false;
    for (size_t i = 0; i < matched.size(); ++i) {
        ReadEntry re;
        re.ent = matched[i];
        if (!imp_idcl_read(mount, *re.ent, &re.raw, diags)) return 0;
        std::string ext = imp_filename_ext_lower(re.ent->name);
        if (ext == ".png" || ext == ".tga" || imp_ci_contains(re.ent->res_type, "image") ||
            (re.raw.size() >= 4u && memcmp(re.raw.data(), "BIM", 3u) == 0)) {
            has_image = true;
        } else if (ext == ".glb" || ext == ".gltf" || ext == ".fbx" ||
                   (re.raw.size() >= 4u && memcmp(re.raw.data(), "glTF", 4u) == 0)) {
            has_skinned_glb = true;
        } else if (ext == ".obj") {
            has_static_obj = true;
        }
        payloads.push_back(std::move(re));
    }

    if (!has_image) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_MISSING_TEXTURE", req->asset_spec, 0,
                    "Eternal bundle contains no decodable BIM v21 or PNG/TGA texture (refusing to synthesize placeholder texture).");
        return 0;
    }
    if (!has_skinned_glb && !has_static_obj) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_MODEL_REQUIRES_GEOMETRY", req->asset_spec, 0,
                    "Eternal actor/prop import requires real .glb/.gltf/.fbx skeletal rig or .obj mesh (refusing to fabricate default humanoid rig).");
        return 0;
    }

    std::string salt;
    if (!imp_prepare_mod_workspace(req->into_mod_dir, target.c_str(), target.c_str(),
                                   has_skinned_glb ? "enemy" : "prop", &salt, report, diags)) {
        return 0;
    }

    std::string stage_dir_rel = std::string(".studio/sources/eternal/") + target;
    struct staged_tex_t {
        std::string stem;
        std::string bim_rel;
        bool is_cutout;
    };
    std::vector<staged_tex_t> cooked_tex;
    std::vector<imp_audio_clip_in_t> audio_clips;
    std::string staged_skinned_glb_abs;
    std::string staged_static_mesh_abs;
    bool saw_emissive_decl = false;
    int health_val = 450;

    for (size_t i = 0; i < payloads.size(); ++i) {
        const imp_idcl_entry_t &e = *payloads[i].ent;
        const std::vector<uint8_t> &raw = payloads[i].raw;

        std::string base_fn = imp_norm_slashes(e.name);
        size_t dpos = base_fn.find('$');
        if (dpos != std::string::npos) base_fn.erase(dpos);
        size_t sl = base_fn.find_last_of('/');
        if (sl != std::string::npos) base_fn = base_fn.substr(sl + 1u);
        if (base_fn.find('.') == std::string::npos) {
            if (raw.size() >= 4u && memcmp(raw.data(), "glTF", 4u) == 0) base_fn += ".glb";
            else base_fn += ".dat";
        }

        std::string stage_rel = stage_dir_rel + "/" + base_fn;
        imp_stage_source_bytes(req->into_mod_dir, stage_rel, raw.data(), raw.size(), report);
        std::string stage_abs = imp_join_path(req->into_mod_dir, stage_rel);
        std::string ext = imp_filename_ext_lower(base_fn);

        if (ext == ".png" || ext == ".tga" || imp_ci_contains(e.res_type, "image") ||
            (raw.size() >= 4u && memcmp(raw.data(), "BIM", 3u) == 0)) {
            std::string tstem = imp_sanitize_ident(imp_filename_stem(base_fn).c_str(), "tex");
            std::string bim_rel = std::string("images/") + target + "_" + tstem + ".bimage";
            bool cutout = false;
            if (!decode_idcl_image_or_file_to_bimage(mount, e, raw, req->into_mod_dir, stage_abs,
                                                     stage_dir_rel + "/" + tstem + "_decoded.png",
                                                     bim_rel, &cutout, report, diags)) {
                return 0;
            }
            cooked_tex.push_back({ tstem, bim_rel, cutout });
        } else if ((ext == ".glb" || ext == ".gltf" || ext == ".fbx") && staged_skinned_glb_abs.empty()) {
            staged_skinned_glb_abs = stage_abs;
        } else if (ext == ".obj" && staged_static_mesh_abs.empty()) {
            staged_static_mesh_abs = stage_abs;
        } else if (ext == ".wav" || (raw.size() > 44u && memcmp(raw.data(), "RIFF", 4u) == 0)) {
            std::string wav_rel = stage_dir_rel + "/" + imp_sanitize_ident(imp_filename_stem(base_fn).c_str(), "sfx") + ".wav";
            imp_stage_source_bytes(req->into_mod_dir, wav_rel, raw.data(), raw.size(), report);
            imp_audio_clip_in_t ac;
            ac.event_name = std::string("play_") + target + "_" + imp_sanitize_ident(imp_filename_stem(base_fn).c_str(), "sfx");
            ac.stage_wav_abs = imp_join_path(req->into_mod_dir, wav_rel);
            audio_clips.push_back(ac);
        } else {
            std::string txt((const char *)raw.data(), raw.size());
            if (imp_ci_contains(txt, "basicemissive") || imp_ci_contains(txt, "emissive")) {
                saw_emissive_decl = true;
            }
            int parsed_hp = 0;
            if (imp_json_extract_int(txt, "health", &parsed_hp) && parsed_hp > 0) health_val = parsed_hp;
        }
    }

    if (cooked_tex.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_MISSING_TEXTURE", req->asset_spec, 0,
                    "No valid texture could be decoded from Eternal bundle.");
        return 0;
    }

    std::string primary_mat_logical;
    for (size_t i = 0; i < cooked_tex.size(); ++i) {
        std::string mname = target + "_" + cooked_tex[i].stem + "_mat";
        std::string mrel  = std::string("materials/") + mname + ".decl";
        if (i == 0u) primary_mat_logical = std::string("mods/") + salt + "/" + mname;

        imp_strbuf_t msb;
        msb.puts_raw("{\n\ttype layered\n");
        if (cooked_tex[i].is_cutout) {
            msb.puts_raw("\talphatest 0.5\n\ttwosided\n");
        }
        msb.appendf("\tlayer1 \"mods/%s/%s_%s.tga\"\n}\n",
                    salt.c_str(), target.c_str(), cooked_tex[i].stem.c_str());
        if (!imp_write_cst_file(req->into_mod_dir, mrel.c_str(), msb.buf, report, diags)) return 0;
    }

    if (saw_emissive_decl) {
        std::string em_rel = std::string("materials/") + target + "_emissive.decl";
        imp_strbuf_t esb;
        esb.puts_raw("{\n\tstageprogram\t\"basicemissive\"\n");
        esb.puts_raw("\tcolor2\t{ 1.0, 0.45, 0.12, 1.0 }\n");
        esb.puts_raw("\trgbemissiveuv\t{ 1.0, 1.0, 0.0, 0.0 }\n}\n");
        if (!imp_write_cst_file(req->into_mod_dir, em_rel.c_str(), esb.buf, report, diags)) return 0;

        std::string fx_rel = std::string("effects/") + target + "_emissive_fx.decl";
        const char *fx_txt =
            "{\n\tedit = {\n\t\teditEvents = {\n\t\t\tnum = 1;\n\t\t\titem[0] = {\n"
            "\t\t\t\ttype = \"FX_RENDERPARM\";\n\t\t\t\trenderParm = \"color2\";\n"
            "\t\t\t};\n\t\t};\n\t}\n}\n";
        if (!imp_write_cst_file(req->into_mod_dir, fx_rel.c_str(), fx_txt, report, diags)) return 0;
    }

    if (!staged_static_mesh_abs.empty()) {
        std::string tmp_bm = imp_join_path(req->into_mod_dir, ".studio/local/_tmp_et_prop.bmodel");
        df_cook_model_req_t pmreq;
        memset(&pmreq, 0, sizeof(pmreq));
        pmreq.kind = DF_MODEL_STATIC_BMODEL;
        pmreq.input_path = staged_static_mesh_abs.c_str();
        pmreq.output_path = tmp_bm.c_str();
        pmreq.material_path = primary_mat_logical.c_str();
        pmreq.scale = 1.0f;
        if (!df_cook_model(&pmreq, diags)) return 0;
        std::vector<uint8_t> bm;
        if (imp_read_file_bytes(tmp_bm, &bm)) {
            std::string bm_rel = staged_skinned_glb_abs.empty()
                               ? (std::string("meshes/") + target + ".bmodel")
                               : (std::string("meshes/") + target + "_prop.bmodel");
            if (!imp_write_binary_with_undo(req->into_mod_dir, bm_rel.c_str(), bm.data(), bm.size(), report, diags)) {
                DeleteFileA(tmp_bm.c_str());
                return 0;
            }
        }
        DeleteFileA(tmp_bm.c_str());
    }

    if (!staged_skinned_glb_abs.empty()) {
        std::vector<imp_rig_socket_t> sockets = {
            { "muzzle", "hand_r" },
            { "axe_fx", "hand_r" },
            { "chest_fx", "spine_02" },
            { "head_focus", "head" }
        };
        if (!imp_cook_glb_file_to_md6(req->into_mod_dir, target.c_str(), salt, staged_skinned_glb_abs,
                                      primary_mat_logical.c_str(), sockets, report, diags)) {
            return 0;
        }
    }

    if (!audio_clips.empty()) {
        if (!imp_cook_wavs_to_bnk(req->into_mod_dir, (target + "_sfx").c_str(),
                                  std::string("sounds/") + target + "_sfx.bnk",
                                  audio_clips, report, diags)) {
            return 0;
        }
    }

    std::string ent_rel = std::string("entities/") + target + ".decl";
    imp_strbuf_t ent_sb;
    ent_sb.puts_raw("{\n\tedit = {\n");
    ent_sb.appendf("\t\tstartingHealth = %d;\n", health_val);
    ent_sb.puts_raw("\t\trenderModelInfo = {\n");
    ent_sb.appendf("\t\t\tmodel = \"mods/%s/%s.%s\";\n", salt.c_str(), target.c_str(),
                   staged_skinned_glb_abs.empty() ? "lwo" : "md6");
    ent_sb.puts_raw("\t\t};\n\t}\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, ent_rel.c_str(), ent_sb.buf, report, diags)) return 0;

    const char *helper_lua =
        "local M = {}\n"
        "function M.on_map_start()\n"
        "    if net.is_host() then net.set_var(\"eternal_ai_state\", \"patrol\") end\n"
        "end\n"
        "function M.on_tick(dt)\n"
        "end\n"
        "return M\n";
    if (!imp_write_binary_with_undo(req->into_mod_dir, "scripts/lib/eternal_behavior.lua",
                                    helper_lua, strlen(helper_lua), report, diags)) {
        return 0;
    }
    if (!imp_emit_coop_main_lua(req->into_mod_dir, "eternal_behavior", report, diags)) return 0;

    std::string recipe_rel = std::string(".studio/recipes/eternal/") + target + ".import.json";
    imp_strbuf_t rec;
    rec.puts_raw("{\n  \"game\": \"eternal\",\n  \"asset_spec\": "); rec.put_json_str(req->asset_spec);
    rec.puts_raw(",\n  \"target\": "); rec.put_json_str(target.c_str());
    rec.puts_raw(",\n  \"primary_decl\": "); rec.put_json_str(ent_rel.c_str());
    rec.puts_raw("\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, recipe_rel.c_str(), rec.buf, report, diags)) return 0;

    strncpy_s(report->primary_decl_rel, sizeof(report->primary_decl_rel), ent_rel.c_str(), _TRUNCATE);
    strncpy_s(report->recipe_rel, sizeof(report->recipe_rel), recipe_rel.c_str(), _TRUNCATE);
    report->ok = 1;
    return 1;
}

/* =========================================================================
 * 3. DOOM: THE DARK AGES ADAPTER ("darkages")
 * ========================================================================= */

int imp_list_darkages(const char *resolved_root, const char *filter,
                      char **out_json, df_diag_list_t *diags)
{
    return list_idcl_common("darkages", 13u, resolved_root, filter, out_json, diags);
}

int imp_import_darkages(const df_import_req_t *req, const char *resolved_root,
                        df_import_report_t *report, df_diag_list_t *diags)
{
    bool full_inst = is_full_idcl_install(resolved_root);
    imp_idcl_mount_t mount;
    if (!imp_idcl_mount(resolved_root, 13u, full_inst ? IMP_IDCL_SCOPE_SHARED : IMP_IDCL_SCOPE_ALL, &mount, diags)) {
        return 0;
    }

    std::string target = imp_sanitize_ident(
        (req->as_name && req->as_name[0]) ? req->as_name : req->asset_spec, "darkages_demon");
    std::string spec_stem = imp_sanitize_ident(req->asset_spec, "");

    auto collect_matches = [&](const imp_idcl_mount_t &m, std::vector<const imp_idcl_entry_t *> &out) {
        out.clear();
        for (size_t i = 0; i < m.entries.size(); ++i) {
            if (_stricmp(m.entries[i].name.c_str(), req->asset_spec) == 0) {
                out.clear();
                out.push_back(&m.entries[i]);
                return;
            }
            if (strcmp(req->asset_spec, "*") == 0 ||
                imp_ci_contains(m.entries[i].name, req->asset_spec) ||
                (!spec_stem.empty() && imp_ci_contains(m.entries[i].name, spec_stem.c_str()))) {
                out.push_back(&m.entries[i]);
            }
        }
    };

    std::vector<const imp_idcl_entry_t *> matched;
    collect_matches(mount, matched);
    if (matched.empty() && full_inst) {
        if (!imp_idcl_mount(resolved_root, 13u, IMP_IDCL_SCOPE_ALL, &mount, diags)) return 0;
        collect_matches(mount, matched);
    }
    if (matched.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ASSET_NOT_FOUND", req->asset_spec, 0,
                    "No matching asset entries found in Dark Ages package bundle.");
        return 0;
    }

    if (matched.size() == 1u) {
        const char *ui_cat = imp_classify_idcl_ui_category(matched[0]->res_type, matched[0]->name);
        if (ui_cat[0]) {
            df_import_ui_req_t ureq;
            memset(&ureq, 0, sizeof(ureq));
            ureq.game_kind = "darkages";
            ureq.source_root = resolved_root;
            ureq.asset_id = matched[0]->name.c_str();
            ureq.into_mod_dir = req->into_mod_dir;
            ureq.as_name = req->as_name;
            ureq.emit_crosshair_decl = (strcmp(ui_cat, "reticle") == 0) ? 1 : 0;
            df_import_ui_report_t urep;
            memset(&urep, 0, sizeof(urep));
            return imp_import_ui_element_impl(NULL, &ureq, resolved_root, &urep, report, diags);
        }
    }

    struct ReadEntry {
        const imp_idcl_entry_t *ent;
        std::vector<uint8_t> raw;
    };
    std::vector<ReadEntry> payloads;
    payloads.reserve(matched.size());
    bool has_image = false, has_skinned_glb = false, has_static_obj = false;
    for (size_t i = 0; i < matched.size(); ++i) {
        ReadEntry re;
        re.ent = matched[i];
        if (!imp_idcl_read(mount, *re.ent, &re.raw, diags)) return 0;
        std::string ext = imp_filename_ext_lower(re.ent->name);
        if (ext == ".png" || ext == ".tga" || imp_ci_contains(re.ent->res_type, "image") ||
            (re.raw.size() >= 4u && memcmp(re.raw.data(), "BIM", 3u) == 0)) {
            has_image = true;
        } else if (ext == ".glb" || ext == ".gltf" || ext == ".fbx" ||
                   (re.raw.size() >= 4u && memcmp(re.raw.data(), "glTF", 4u) == 0)) {
            has_skinned_glb = true;
        } else if (ext == ".obj") {
            has_static_obj = true;
        }
        payloads.push_back(std::move(re));
    }

    if (!has_image) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_MISSING_TEXTURE", req->asset_spec, 0,
                    "Dark Ages bundle contains no decodable BIM v21 or PNG/TGA texture (refusing to synthesize placeholder skin).");
        return 0;
    }
    if (!has_skinned_glb && !has_static_obj) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_MODEL_REQUIRES_GEOMETRY", req->asset_spec, 0,
                    "Dark Ages import requires a real .glb/.gltf/.fbx skeletal rig or .obj mesh (refusing to fabricate default humanoid rig).");
        return 0;
    }

    std::string salt;
    if (!imp_prepare_mod_workspace(req->into_mod_dir, target.c_str(), target.c_str(),
                                   has_skinned_glb ? "enemy" : "prop", &salt, report, diags)) {
        return 0;
    }

    std::string stage_dir_rel = std::string(".studio/sources/darkages/") + target;
    std::vector<imp_audio_clip_in_t> audio_clips;
    std::string staged_skinned_glb_abs;
    std::string staged_static_mesh_abs;
    bool got_tex = false;
    bool is_cutout = false;
    int health_val = 650;
    int wound_spheres = 12;

    for (size_t i = 0; i < payloads.size(); ++i) {
        const imp_idcl_entry_t &e = *payloads[i].ent;
        const std::vector<uint8_t> &raw = payloads[i].raw;

        std::string base_fn = imp_norm_slashes(e.name);
        size_t dpos = base_fn.find('$');
        if (dpos != std::string::npos) base_fn.erase(dpos);
        size_t sl = base_fn.find_last_of('/');
        if (sl != std::string::npos) base_fn = base_fn.substr(sl + 1u);
        if (base_fn.find('.') == std::string::npos) {
            if (raw.size() >= 4u && memcmp(raw.data(), "glTF", 4u) == 0) base_fn += ".glb";
            else base_fn += ".dat";
        }

        std::string stage_rel = stage_dir_rel + "/" + base_fn;
        imp_stage_source_bytes(req->into_mod_dir, stage_rel, raw.data(), raw.size(), report);
        std::string stage_abs = imp_join_path(req->into_mod_dir, stage_rel);
        std::string ext = imp_filename_ext_lower(base_fn);

        if (!got_tex && (ext == ".png" || ext == ".tga" || imp_ci_contains(e.res_type, "image") ||
                         (raw.size() >= 4u && memcmp(raw.data(), "BIM", 3u) == 0))) {
            if (!decode_idcl_image_or_file_to_bimage(mount, e, raw, req->into_mod_dir, stage_abs,
                                                     stage_dir_rel + "/skin_decoded.png",
                                                     std::string("images/") + target + "_skin.bimage",
                                                     &is_cutout, report, diags)) {
                return 0;
            }
            got_tex = true;
        } else if ((ext == ".glb" || ext == ".gltf" || ext == ".fbx") && staged_skinned_glb_abs.empty()) {
            staged_skinned_glb_abs = stage_abs;
        } else if (ext == ".obj" && staged_static_mesh_abs.empty()) {
            staged_static_mesh_abs = stage_abs;
        } else if (ext == ".wav" || (raw.size() > 44u && memcmp(raw.data(), "RIFF", 4u) == 0)) {
            std::string wav_rel = stage_dir_rel + "/" + imp_sanitize_ident(imp_filename_stem(base_fn).c_str(), "sfx") + ".wav";
            imp_stage_source_bytes(req->into_mod_dir, wav_rel, raw.data(), raw.size(), report);
            audio_clips.push_back({ std::string("play_") + target + "_attack", imp_join_path(req->into_mod_dir, wav_rel) });
        } else {
            std::string txt((const char *)raw.data(), raw.size());
            int hp = 0, ws = 0;
            if (imp_json_extract_int(txt, "health", &hp) && hp > 0) health_val = hp;
            if (imp_json_extract_int(txt, "wound_spheres", &ws) && ws > 0 && ws <= 16) wound_spheres = ws;
        }
    }

    if (!got_tex) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_MISSING_TEXTURE", req->asset_spec, 0,
                    "No valid skin texture could be decoded from Dark Ages bundle.");
        return 0;
    }

    std::string skin_mat_logical = std::string("mods/") + salt + "/" + target + "_skin_mat";
    std::string skin_mat_rel = std::string("materials/") + target + "_skin_mat.decl";
    imp_strbuf_t smsb;
    smsb.puts_raw("{\n\ttype layered\n\twounds yes\n");
    if (is_cutout) smsb.puts_raw("\talphatest 0.5\n\ttwosided\n");
    smsb.appendf("\tlayer1 \"mods/%s/%s_skin.tga\"\n}\n", salt.c_str(), target.c_str());
    if (!imp_write_cst_file(req->into_mod_dir, skin_mat_rel.c_str(), smsb.buf, report, diags)) return 0;

    std::string wcap_rel = std::string("materials/") + target + "_wound_cap.decl";
    imp_strbuf_t wcap;
    wcap.puts_raw("{\n\tusewoundclip 0\n\tprezdrawwound\n");
    for (int s = 0; s < 20; ++s) {
        char letter = (char)('A' + s);
        wcap.appendf("\twound3Pos%c\t{ 0.0, 0.0, %.1f, 8.0 }\n", letter, 4.0f + (float)s * 3.0f);
    }
    wcap.puts_raw("}\n");
    if (!imp_write_cst_file(req->into_mod_dir, wcap_rel.c_str(), wcap.buf, report, diags)) return 0;

    std::string gw_rel = std::string("decls/gorewounds/") + target + "_wound.decl";
    imp_strbuf_t gw;
    gw.puts_raw("{\n\tedit = {\n\t\tclippingSpheres = {\n");
    gw.appendf("\t\t\tnum = %d;\n", wound_spheres);
    for (int s = 0; s < wound_spheres; ++s) {
        gw.appendf("\t\t\titem[%d] = {\n\t\t\t\tradius = %.2f;\n\t\t\t};\n", s, 10.0f + (float)(s % 5) * 2.0f);
    }
    gw.puts_raw("\t\t};\n\t}\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, gw_rel.c_str(), gw.buf, report, diags)) return 0;

    if (!staged_static_mesh_abs.empty()) {
        std::string tmp_bm = imp_join_path(req->into_mod_dir, ".studio/local/_tmp_da_prop.bmodel");
        df_cook_model_req_t pmreq;
        memset(&pmreq, 0, sizeof(pmreq));
        pmreq.kind = DF_MODEL_STATIC_BMODEL;
        pmreq.input_path = staged_static_mesh_abs.c_str();
        pmreq.output_path = tmp_bm.c_str();
        pmreq.material_path = skin_mat_logical.c_str();
        pmreq.scale = 1.0f;
        if (!df_cook_model(&pmreq, diags)) return 0;
        std::vector<uint8_t> bm;
        if (imp_read_file_bytes(tmp_bm, &bm)) {
            std::string bm_rel = staged_skinned_glb_abs.empty()
                               ? (std::string("meshes/") + target + ".bmodel")
                               : (std::string("meshes/") + target + "_prop.bmodel");
            if (!imp_write_binary_with_undo(req->into_mod_dir, bm_rel.c_str(), bm.data(), bm.size(), report, diags)) {
                DeleteFileA(tmp_bm.c_str());
                return 0;
            }
        }
        DeleteFileA(tmp_bm.c_str());
    }

    if (!staged_skinned_glb_abs.empty()) {
        std::vector<imp_rig_socket_t> sockets = {
            { "muzzle", "hand_r" },
            { "axe_fx", "hand_r" },
            { "chest_fx", "spine_02" },
            { "head_focus", "head" }
        };
        if (!imp_cook_glb_file_to_md6(req->into_mod_dir, target.c_str(), salt, staged_skinned_glb_abs,
                                      skin_mat_logical.c_str(), sockets, report, diags)) {
            return 0;
        }
        std::string skl_rel = std::string("meshes/") + target + ".bmd6skl";
        std::string af_rel  = std::string("decls/articulatedfigure/") + target + "_af.decl";
        if (!imp_emit_af_decl_from_cooked_skl(req->into_mod_dir, target.c_str(), salt,
                                              skl_rel, af_rel, report, diags)) {
            return 0;
        }
    }

    if (!audio_clips.empty()) {
        if (!imp_cook_wavs_to_bnk(req->into_mod_dir, (target + "_sfx").c_str(),
                                  std::string("sounds/") + target + "_sfx.bnk",
                                  audio_clips, report, diags)) {
            return 0;
        }
    }

    std::string ent_rel = std::string("entities/") + target + ".decl";
    imp_strbuf_t ent_sb;
    ent_sb.puts_raw("{\n\tedit = {\n");
    ent_sb.appendf("\t\tstartingHealth = %d;\n", health_val);
    ent_sb.puts_raw("\t\trenderModelInfo = {\n");
    ent_sb.appendf("\t\t\tmodel = \"mods/%s/%s.%s\";\n", salt.c_str(), target.c_str(),
                   staged_skinned_glb_abs.empty() ? "lwo" : "md6");
    ent_sb.puts_raw("\t\t};\n\t}\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, ent_rel.c_str(), ent_sb.buf, report, diags)) return 0;

    const char *helper_lua =
        "local M = {}\n"
        "function M.on_map_start()\n"
        "    if net.is_host() then net.set_var(\"darkages_shield_ready\", true) end\n"
        "end\n"
        "function M.on_tick(dt)\n"
        "end\n"
        "return M\n";
    if (!imp_write_binary_with_undo(req->into_mod_dir, "scripts/lib/darkages_behavior.lua",
                                    helper_lua, strlen(helper_lua), report, diags)) {
        return 0;
    }
    if (!imp_emit_coop_main_lua(req->into_mod_dir, "darkages_behavior", report, diags)) return 0;

    std::string recipe_rel = std::string(".studio/recipes/darkages/") + target + ".import.json";
    imp_strbuf_t rec;
    rec.puts_raw("{\n  \"game\": \"darkages\",\n  \"asset_spec\": "); rec.put_json_str(req->asset_spec);
    rec.puts_raw(",\n  \"target\": "); rec.put_json_str(target.c_str());
    rec.puts_raw(",\n  \"primary_decl\": "); rec.put_json_str(ent_rel.c_str());
    rec.puts_raw("\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, recipe_rel.c_str(), rec.buf, report, diags)) return 0;

    strncpy_s(report->primary_decl_rel, sizeof(report->primary_decl_rel), ent_rel.c_str(), _TRUNCATE);
    strncpy_s(report->recipe_rel, sizeof(report->recipe_rel), recipe_rel.c_str(), _TRUNCATE);
    report->ok = 1;
    return 1;
}
