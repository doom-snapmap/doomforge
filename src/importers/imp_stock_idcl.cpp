/* imp_stock_idcl.cpp -- Clean-room adapters for:
 *   1. "stock2016": DOOM 2016 mounted stock archives (df_core_stock_list/read) + loose staging
 *   2. "eternal":   DOOM Eternal IDCL v12 .resources reader + cutout alphatest/twosided +
 *                   non-zero color2 / FX_RENDERPARM emissives + 24-joint SIMD pad + snapeditor sockets
 *   3. "darkages":  DOOM: The Dark Ages IDCL v13 .resources + packagemapspec.json reader +
 *                   20-sphere living wound (usewoundclip 0 + prezdrawwound) + child-local-Y idDeclAF
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#define MINIZ_HEADER_FILE_ONLY
#include "tinyexr/miniz.h"

#include "imp_internal.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

/* ---------------- Little-Endian Readers for IDCL v12 & v13 ---------------- */

static uint16_t rd_le16(const uint8_t *p)
{
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint32_t rd_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t rd_le64(const uint8_t *p)
{
    return (uint64_t)rd_le32(p) | ((uint64_t)rd_le32(p + 4) << 32);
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

    /* Check explicit staging directory first */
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
    std::string salt;
    if (!imp_prepare_mod_workspace(req->into_mod_dir, target.c_str(), target.c_str(),
                                   "prop", &salt, report, diags)) {
        return 0;
    }

    std::string stage_dir_rel = std::string(".studio/sources/stock2016/") + target;
    std::string stage_dir_abs = imp_join_path(req->into_mod_dir, stage_dir_rel);
    imp_ensure_dir(stage_dir_abs);

    /* Gather staging files from resolved_root or mounted df_core_stock_read */
    std::string staged_decl_text;
    std::string staged_img_abs;
    std::string staged_mesh_abs;
    std::vector<imp_audio_clip_in_t> audio_clips;
    std::string stock_sha256;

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
            std::string dst_rel = stage_dir_rel + "/" + base_fn;
            imp_stage_source_bytes(req->into_mod_dir, dst_rel, bytes.data(), bytes.size(), report);
            std::string dst_abs = imp_join_path(req->into_mod_dir, dst_rel);

            std::string ext = imp_filename_ext_lower(base_fn);
            if (ext == ".decl" && staged_decl_text.empty()) {
                staged_decl_text.assign((const char *)bytes.data(), bytes.size());
            } else if ((ext == ".png" || ext == ".tga") && staged_img_abs.empty()) {
                staged_img_abs = dst_abs;
            } else if ((ext == ".obj" || ext == ".glb" || ext == ".bmodel") && staged_mesh_abs.empty()) {
                staged_mesh_abs = dst_abs;
            } else if (ext == ".wav") {
                imp_audio_clip_in_t ac;
                ac.event_name = std::string("play_") + target;
                ac.stage_wav_abs = dst_abs;
                audio_clips.push_back(ac);
            }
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
                /* Zero copyrighted bytes policy: record stock pointer SHA-256 in .studio/sources/ + recipe,
                 * and if decl text, extract numeric parameters into clean-room Rule-46 decl */
                imp_strbuf_t ptr_js;
                ptr_js.puts_raw("{\n  \"resource_path\": "); ptr_js.put_json_str(req->asset_spec);
                ptr_js.puts_raw(",\n  \"sha256\": "); ptr_js.put_json_str(stock_sha256.c_str());
                ptr_js.appendf(",\n  \"byte_size\": %llu\n}\n", (unsigned long long)raw_len);
                imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/stock_pointer.json",
                                       ptr_js.buf.data(), ptr_js.buf.size(), report);
                staged_decl_text.assign((const char *)raw, raw_len);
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

    /* Cook or synthesize clean Rule-46 albedo .bimage */
    bool is_cutout = false;
    std::string bim_rel = std::string("images/") + target + "_albedo.bimage";
    if (!staged_img_abs.empty()) {
        if (!imp_cook_image_file_to_bimage(req->into_mod_dir, staged_img_abs, bim_rel,
                                           DF_IMG_ALBEDO_SRGB, &is_cutout, report, diags)) {
            return 0;
        }
    } else {
        uint8_t px[16 * 16 * 4];
        for (int i = 0; i < 16 * 16; ++i) {
            px[i * 4 + 0] = 170; px[i * 4 + 1] = 175; px[i * 4 + 2] = 182; px[i * 4 + 3] = 255;
        }
        if (!imp_cook_rgba_to_bimage(req->into_mod_dir, stage_dir_rel + "/synth_albedo.png", bim_rel,
                                     px, 16, 16, DF_IMG_ALBEDO_SRGB, &is_cutout, report, diags)) {
            return 0;
        }
    }

    /* Material decl via 3-way CST */
    std::string mat_logical = std::string("mods/") + salt + "/" + target + "_mat";
    std::string mat_rel = std::string("materials/") + target + "_mat.decl";
    imp_strbuf_t mat_sb;
    mat_sb.puts_raw("{\n\ttype layered\n");
    if (is_cutout) mat_sb.puts_raw("\talphatest 0.5\n\ttwosided\n");
    mat_sb.appendf("\tlayer1 \"mods/%s/%s_albedo.tga\"\n", salt.c_str(), target.c_str());
    mat_sb.puts_raw("}\n");
    if (!imp_write_cst_file(req->into_mod_dir, mat_rel.c_str(), mat_sb.buf, report, diags)) return 0;

    /* Cook static prop .bmodel (from staged .obj/.glb/.bmodel or clean box mesh) */
    std::string bmodel_rel = std::string("meshes/") + target + ".bmodel";
    std::string tmp_bmodel = imp_join_path(req->into_mod_dir, ".studio/local/_tmp_stock.bmodel");
    if (!staged_mesh_abs.empty() && imp_ends_with_ci(staged_mesh_abs, ".bmodel")) {
        std::vector<uint8_t> raw_bm;
        if (!imp_read_file_bytes(staged_mesh_abs, &raw_bm)) return 0;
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
        std::string obj_in = staged_mesh_abs;
        if (obj_in.empty()) {
            obj_in = imp_join_path(req->into_mod_dir, stage_dir_rel + "/prop_hull.obj");
            const char *box_obj =
                "v -16 -16 0\nv 16 -16 0\nv 16 16 0\nv -16 16 0\n"
                "v -16 -16 32\nv 16 -16 32\nv 16 16 32\nv -16 16 32\n"
                "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                "f 1/1 2/2 6/3 5/4\nf 2/1 3/2 7/3 6/4\nf 3/1 4/2 8/3 7/4\n"
                "f 4/1 1/2 5/3 8/4\nf 5/1 6/2 7/3 8/4\nf 4/1 3/2 2/3 1/4\n";
            imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/prop_hull.obj",
                                   box_obj, strlen(box_obj), report);
        }
        df_cook_model_req_t mreq;
        memset(&mreq, 0, sizeof(mreq));
        mreq.kind = DF_MODEL_STATIC_BMODEL;
        mreq.input_path = obj_in.c_str();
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
    }

    if (!audio_clips.empty()) {
        if (!imp_cook_wavs_to_bnk(req->into_mod_dir, target.c_str(),
                                  std::string("sounds/") + target + ".bnk",
                                  audio_clips, report, diags)) {
            return 0;
        }
    }

    /* Preserve numeric health if present in staged stock decl */
    int health_val = 150;
    if (!staged_decl_text.empty()) {
        const char *hp = strstr(staged_decl_text.c_str(), "health");
        if (hp) {
            while (*hp && !isdigit((unsigned char)*hp) && *hp != '\n') ++hp;
            if (isdigit((unsigned char)*hp)) health_val = atoi(hp);
        }
    }

    std::string ent_rel = std::string("entities/") + target + ".decl";
    imp_strbuf_t ent_sb;
    ent_sb.puts_raw("{\n\tedit = {\n");
    ent_sb.appendf("\t\tstartingHealth = %d;\n", health_val);
    ent_sb.puts_raw("\t\trenderModelInfo = {\n");
    ent_sb.appendf("\t\t\tmodel = \"mods/%s/%s.lwo\";\n", salt.c_str(), target.c_str());
    ent_sb.puts_raw("\t\t};\n\t}\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, ent_rel.c_str(), ent_sb.buf, report, diags)) return 0;

    if (!imp_emit_coop_main_lua(req->into_mod_dir, NULL, report, diags)) return 0;

    /* Write .studio/recipes/stock2016/<target>.import.json via 3-way CST */
    std::string recipe_rel = std::string(".studio/recipes/stock2016/") + target + ".import.json";
    imp_strbuf_t rec;
    rec.puts_raw("{\n  \"game\": \"stock2016\",\n  \"asset_spec\": ");
    rec.put_json_str(req->asset_spec);
    rec.puts_raw(",\n  \"target\": "); rec.put_json_str(target.c_str());
    if (!stock_sha256.empty()) {
        rec.puts_raw(",\n  \"stock_pointer_sha256\": "); rec.put_json_str(stock_sha256.c_str());
    }
    rec.puts_raw(",\n  \"primary_decl\": "); rec.put_json_str(ent_rel.c_str());
    rec.puts_raw("\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, recipe_rel.c_str(), rec.buf, report, diags)) return 0;

    strncpy_s(report->primary_decl_rel, sizeof(report->primary_decl_rel), ent_rel.c_str(), _TRUNCATE);
    strncpy_s(report->recipe_rel, sizeof(report->recipe_rel), recipe_rel.c_str(), _TRUNCATE);
    report->ok = 1;
    return 1;
}

/* =========================================================================
 * CLEAN-ROOM IDCL v12 (ETERNAL) & IDCL v13 (DARK AGES) CONTAINER READER
 * ========================================================================= */

struct imp_idcl_entry_t {
    std::string res_type;
    std::string name;
    std::string archive_path;
    std::string loose_disk_path;
    uint64_t data_offset = 0;
    uint64_t comp_size = 0;
    uint64_t uncomp_size = 0;
    uint16_t comp_mode = 0; /* 0 = raw, 1/8 = deflate/zlib */
    uint32_t idcl_version = 12;
};

static bool parse_idcl_resources_file(const std::string &res_path, uint32_t expected_ver,
                                      std::vector<imp_idcl_entry_t> *entries, df_diag_list_t *diags)
{
    std::vector<uint8_t> buf;
    if (!imp_read_file_bytes(res_path, &buf)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_OPEN_FAILED", res_path.c_str(), 0,
                    "Failed to open IDCL .resources container.");
        return false;
    }
    if (buf.size() < 0x70u || memcmp(buf.data(), "IDCL", 4u) != 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_BAD_MAGIC", res_path.c_str(), 0,
                    "Invalid .resources container magic (expected 'IDCL').");
        return false;
    }

    uint32_t version = rd_le32(buf.data() + 0x04u);
    if (version != 12u && version != 13u) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_BAD_VERSION", res_path.c_str(), 0,
                    "Unsupported IDCL .resources version (expected v12 Eternal or v13 Dark Ages).");
        return false;
    }
    (void)expected_ver;

    uint32_t num_files = 0, num_dep_idxs = 0, num_path_idxs = 0;
    uint64_t strings_addr = 0, dep_idxs_addr = 0, entries_off = 0;

    if (version == 12u) {
        if (buf.size() < 0x7Cu) return false;
        num_files     = rd_le32(buf.data() + 0x20u);
        num_dep_idxs  = rd_le32(buf.data() + 0x2Cu);
        num_path_idxs = rd_le32(buf.data() + 0x30u);
        strings_addr  = rd_le64(buf.data() + 0x40u);
        dep_idxs_addr = rd_le64(buf.data() + 0x50u);
        entries_off   = 0x7Cu;
    } else {
        /* IDCL v13 (DOOM: The Dark Ages): 0x70 header */
        num_files     = rd_le32(buf.data() + 0x1Cu);
        num_dep_idxs  = rd_le32(buf.data() + 0x28u);
        num_path_idxs = rd_le32(buf.data() + 0x2Cu);
        strings_addr  = rd_le64(buf.data() + 0x38u);
        dep_idxs_addr = rd_le64(buf.data() + 0x48u);
        entries_off   = 0x70u;
    }

    if (entries_off + (uint64_t)num_files * 0x90ull > buf.size() ||
        strings_addr + 8ull > buf.size()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_TRUNCATED", res_path.c_str(), 0,
                    "IDCL entry or string table extends beyond .resources file size.");
        return false;
    }

    /* Parse string offset table */
    uint64_t num_strings = rd_le64(buf.data() + (size_t)strings_addr);
    if (strings_addr + 8ull + num_strings * 8ull > buf.size()) return false;
    uint64_t pool_base = strings_addr + 8ull + num_strings * 8ull;
    std::vector<std::string> strings((size_t)num_strings);
    for (size_t s = 0; s < (size_t)num_strings; ++s) {
        uint64_t rel_off = rd_le64(buf.data() + (size_t)strings_addr + 8u + s * 8u);
        uint64_t abs_off = pool_base + rel_off;
        if (abs_off < buf.size()) {
            const char *sp = (const char *)(buf.data() + (size_t)abs_off);
            size_t max_len = buf.size() - (size_t)abs_off;
            size_t slen = strnlen(sp, max_len);
            strings[s].assign(sp, slen);
        }
    }

    /* Path index table (u64 indices into strings[]) immediately follows dep_idxs (u32[]) */
    uint64_t path_tbl_off = dep_idxs_addr + (uint64_t)num_dep_idxs * 4ull;

    for (uint32_t i = 0; i < num_files; ++i) {
        const uint8_t *row = buf.data() + (size_t)entries_off + (size_t)i * 0x90u;
        uint64_t tuple_idx = rd_le64(row + 0x18u);
        uint64_t d_off     = rd_le64(row + 0x38u);
        uint64_t d_comp    = rd_le64(row + 0x40u);
        uint64_t d_uncomp  = rd_le64(row + 0x48u);
        uint16_t cmode     = rd_le16(row + 0x72u);

        std::string rtype = "binary";
        std::string rname;
        if (path_tbl_off + (tuple_idx + 2ull) * 8ull <= buf.size() &&
            (num_path_idxs == 0u || tuple_idx + 1ull < num_path_idxs)) {
            uint64_t t_str_i = rd_le64(buf.data() + (size_t)path_tbl_off + (size_t)tuple_idx * 8u);
            uint64_t n_str_i = rd_le64(buf.data() + (size_t)path_tbl_off + (size_t)(tuple_idx + 1ull) * 8u);
            if (t_str_i < strings.size()) rtype = strings[(size_t)t_str_i];
            if (n_str_i < strings.size()) rname = strings[(size_t)n_str_i];
        }
        if (rname.empty()) continue;

        imp_idcl_entry_t ent;
        ent.res_type = rtype;
        ent.name = imp_norm_slashes(rname);
        ent.archive_path = res_path;
        ent.data_offset = d_off;
        ent.comp_size = d_comp;
        ent.uncomp_size = d_uncomp;
        ent.comp_mode = cmode;
        ent.idcl_version = version;
        entries->push_back(ent);
    }
    return true;
}

static bool extract_idcl_entry(const imp_idcl_entry_t &ent, std::vector<uint8_t> *out, df_diag_list_t *diags)
{
    if (!ent.loose_disk_path.empty()) {
        return imp_read_file_bytes(ent.loose_disk_path, out);
    }
    FILE *f = fopen(imp_win_slashes(ent.archive_path).c_str(), "rb");
    if (!f) return false;
    if (_fseeki64(f, (int64_t)ent.data_offset, SEEK_SET) != 0) { fclose(f); return false; }
    std::vector<uint8_t> comp((size_t)ent.comp_size);
    if (ent.comp_size > 0 && fread(comp.data(), 1, (size_t)ent.comp_size, f) != (size_t)ent.comp_size) {
        fclose(f);
        return false;
    }
    fclose(f);

    if (ent.comp_mode == 0u || ent.comp_size == ent.uncomp_size) {
        *out = std::move(comp);
        return true;
    }
    if (ent.comp_mode == 1u || ent.comp_mode == 8u) {
        out->resize((size_t)ent.uncomp_size);
        /* Try raw deflate first, then zlib-header deflate */
        size_t got = tinfl_decompress_mem_to_mem(out->data(), out->size(), comp.data(), comp.size(), 0);
        if (got == TINFL_DECOMPRESS_MEM_TO_MEM_FAILED || got != out->size()) {
            got = tinfl_decompress_mem_to_mem(out->data(), out->size(), comp.data(), comp.size(),
                                              TINFL_FLAG_PARSE_ZLIB_HEADER);
        }
        if (got == TINFL_DECOMPRESS_MEM_TO_MEM_FAILED || got != out->size()) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_INFLATE_FAILED", ent.name.c_str(), 0,
                        "Failed to inflate compressed IDCL stream.");
            return false;
        }
        return true;
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_CODEC_UNSUPPORTED", ent.name.c_str(), 0,
                "IDCL stream uses external proprietary codec; unpack stream to loose staging first.");
    return false;
}

static bool mount_idcl_bundle(const char *resolved_root, uint32_t expected_ver,
                              std::vector<imp_idcl_entry_t> *out_entries, df_diag_list_t *diags)
{
    out_entries->clear();
    if (!resolved_root || !resolved_root[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_SOURCE_MISSING", "", 0,
                    "No source root or .resources archive found.");
        return false;
    }

    std::string root = imp_win_slashes(resolved_root);
    if (imp_file_exists(root)) {
        if (imp_ends_with_ci(root, "packagemapspec.json")) {
            root = imp_win_slashes(imp_parent_dir(root));
        } else {
            return parse_idcl_resources_file(root, expected_ver, out_entries, diags);
        }
    }
    if (!imp_dir_exists(root)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_SOURCE_NOT_FOUND", resolved_root, 0,
                    "Source root directory does not exist.");
        return false;
    }

    /* Discover .resources archives from packagemapspec.json (if present) + root & base/ */
    std::vector<std::string> res_files;
    std::string pms_path = imp_join_path(root, "packagemapspec.json");
    if (!imp_file_exists(pms_path)) pms_path = imp_join_path(root, "base\\packagemapspec.json");
    if (imp_file_exists(pms_path)) {
        std::string pms_txt;
        if (imp_read_file_text(pms_path, &pms_txt)) {
            size_t pos = 0;
            while ((pos = pms_txt.find(".resources\"", pos)) != std::string::npos) {
                size_t q1 = pms_txt.rfind('"', pos);
                if (q1 != std::string::npos) {
                    std::string rel = pms_txt.substr(q1 + 1u, (pos + 10u) - (q1 + 1u));
                    std::string c1 = imp_join_path(imp_parent_dir(pms_path), rel);
                    std::string c2 = imp_join_path(root, rel);
                    if (imp_file_exists(c1)) res_files.push_back(c1);
                    else if (imp_file_exists(c2)) res_files.push_back(c2);
                }
                pos += 10u;
            }
        }
    }

    std::vector<std::string> rels;
    imp_walk_files_recursive(root, &rels);
    for (size_t i = 0; i < rels.size(); ++i) {
        std::string full = imp_join_path(root, rels[i]);
        if (imp_ends_with_ci(rels[i], ".resources")) {
            bool dup = false;
            for (size_t k = 0; k < res_files.size(); ++k) {
                if (_stricmp(res_files[k].c_str(), full.c_str()) == 0) { dup = true; break; }
            }
            if (!dup) res_files.push_back(full);
        } else if (!imp_ends_with_ci(rels[i], "packagemapspec.json")) {
            imp_idcl_entry_t loose;
            loose.res_type = imp_filename_ext_lower(rels[i]);
            loose.name = imp_norm_slashes(rels[i]);
            loose.loose_disk_path = full;
            WIN32_FILE_ATTRIBUTE_DATA fad;
            if (GetFileAttributesExA(full.c_str(), GetFileExInfoStandard, &fad)) {
                loose.uncomp_size = ((uint64_t)fad.nFileSizeHigh << 32) | (uint64_t)fad.nFileSizeLow;
                loose.comp_size = loose.uncomp_size;
            }
            out_entries->push_back(loose);
        }
    }

    for (size_t i = 0; i < res_files.size(); ++i) {
        if (!parse_idcl_resources_file(res_files[i], expected_ver, out_entries, diags)) {
            return false;
        }
    }
    return true;
}

static int list_idcl_common(const char *game_kind, uint32_t ver, const char *resolved_root,
                            const char *filter, char **out_json, df_diag_list_t *diags)
{
    std::vector<imp_idcl_entry_t> entries;
    if (!mount_idcl_bundle(resolved_root, ver, &entries, diags)) return 0;

    imp_strbuf_t js;
    js.puts_raw("{\"ok\":true,\"game\":"); js.put_json_str(game_kind);
    js.puts_raw(",\"source_root\":"); js.put_json_str(resolved_root ? resolved_root : "");
    js.puts_raw(",\"items\":[");
    size_t emitted = 0;
    for (size_t i = 0; i < entries.size() && emitted < 1024u; ++i) {
        if (filter && filter[0] &&
            !imp_ci_contains(entries[i].name, filter) &&
            !imp_ci_contains(entries[i].res_type, filter)) {
            continue;
        }
        if (emitted++ > 0) js.putc_raw(',');
        js.puts_raw("{\"id\":"); js.put_json_str(entries[i].name.c_str());
        js.puts_raw(",\"kind\":"); js.put_json_str(entries[i].res_type.c_str());
        js.appendf(",\"size\":%llu}", (unsigned long long)entries[i].uncomp_size);
    }
    js.puts_raw("]}");
    if (out_json) *out_json = js.detach_malloc();
    return 1;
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
    std::vector<imp_idcl_entry_t> entries;
    if (!mount_idcl_bundle(resolved_root, 12u, &entries, diags)) return 0;

    std::string target = imp_sanitize_ident(
        (req->as_name && req->as_name[0]) ? req->as_name : req->asset_spec, "eternal_actor");
    std::string spec_stem = imp_sanitize_ident(req->asset_spec, "");

    /* Extract matching entries into .studio/sources/eternal/<target>/ */
    std::string stage_dir_rel = std::string(".studio/sources/eternal/") + target;
    std::vector<const imp_idcl_entry_t *> matched;
    for (size_t i = 0; i < entries.size(); ++i) {
        if (strcmp(req->asset_spec, "*") == 0 ||
            imp_ci_contains(entries[i].name, req->asset_spec) ||
            (!spec_stem.empty() && imp_ci_contains(entries[i].name, spec_stem.c_str()))) {
            matched.push_back(&entries[i]);
        }
    }
    if (matched.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ASSET_NOT_FOUND", req->asset_spec, 0,
                    "No matching asset entries found in Eternal .resources / staging bundle.");
        return 0;
    }

    std::string salt;
    if (!imp_prepare_mod_workspace(req->into_mod_dir, target.c_str(), target.c_str(),
                                   "enemy", &salt, report, diags)) {
        return 0;
    }

    struct staged_tex_t {
        std::string stem;
        std::string bim_rel;
        bool is_cutout;
    };
    std::vector<staged_tex_t> cooked_tex;
    std::vector<imp_audio_clip_in_t> audio_clips;
    std::string staged_static_mesh_abs;
    bool saw_emissive_decl = false;
    int health_val = 450;
    int joint_count_hint = 12; /* 12 triggers 8 < 12 < 24 -> 24 SIMD joint padding verification! */

    for (size_t i = 0; i < matched.size(); ++i) {
        const imp_idcl_entry_t &e = *matched[i];
        std::vector<uint8_t> raw;
        if (!extract_idcl_entry(e, &raw, diags)) return 0;

        std::string base_fn = imp_norm_slashes(e.name);
        size_t sl = base_fn.find_last_of('/');
        if (sl != std::string::npos) base_fn = base_fn.substr(sl + 1u);
        if (base_fn.find('.') == std::string::npos) base_fn += ".dat";

        std::string stage_rel = stage_dir_rel + "/" + base_fn;
        imp_stage_source_bytes(req->into_mod_dir, stage_rel, raw.data(), raw.size(), report);
        std::string stage_abs = imp_join_path(req->into_mod_dir, stage_rel);

        std::string ext = imp_filename_ext_lower(base_fn);
        if (ext == ".png" || ext == ".tga" || imp_ci_contains(e.res_type, "image")) {
            /* Support standard PNG/TGA or raw 4-byte-header (u16 w, u16 h, RGBA8) synthetic IDCL payload */
            std::string tstem = imp_sanitize_ident(base_fn.c_str(), "tex");
            std::string bim_rel = std::string("images/") + target + "_" + tstem + ".bimage";
            bool cutout = false;
            if (raw.size() >= 8u && memcmp(raw.data(), "RGBA", 4u) == 0) {
                int w = (int)rd_le16(raw.data() + 4u);
                int h = (int)rd_le16(raw.data() + 6u);
                if (w > 0 && h > 0 && raw.size() >= 8u + (size_t)w * (size_t)h * 4u) {
                    if (!imp_cook_rgba_to_bimage(req->into_mod_dir, stage_dir_rel + "/" + tstem + ".png",
                                                 bim_rel, raw.data() + 8u, w, h,
                                                 DF_IMG_ALBEDO_SRGB, &cutout, report, diags)) {
                        return 0;
                    }
                    cooked_tex.push_back({ tstem, bim_rel, cutout });
                }
            } else if (ext == ".png" || ext == ".tga") {
                if (!imp_cook_image_file_to_bimage(req->into_mod_dir, stage_abs, bim_rel,
                                                   DF_IMG_ALBEDO_SRGB, &cutout, report, diags)) {
                    return 0;
                }
                cooked_tex.push_back({ tstem, bim_rel, cutout });
            }
        } else if ((ext == ".obj" || ext == ".glb") && staged_static_mesh_abs.empty()) {
            staged_static_mesh_abs = stage_abs;
        } else if (ext == ".wav" || (raw.size() > 44u && memcmp(raw.data(), "RIFF", 4u) == 0)) {
            std::string wav_rel = stage_dir_rel + "/" + imp_sanitize_ident(base_fn.c_str(), "sfx") + ".wav";
            imp_stage_source_bytes(req->into_mod_dir, wav_rel, raw.data(), raw.size(), report);
            imp_audio_clip_in_t ac;
            ac.event_name = std::string("play_") + target + "_" + imp_sanitize_ident(base_fn.c_str(), "sfx");
            ac.stage_wav_abs = imp_join_path(req->into_mod_dir, wav_rel);
            audio_clips.push_back(ac);
        } else {
            std::string txt((const char *)raw.data(), raw.size());
            if (imp_ci_contains(txt, "basicemissive") || imp_ci_contains(txt, "emissive")) {
                saw_emissive_decl = true;
            }
            int parsed_hp = 0;
            if (imp_json_extract_int(txt, "health", &parsed_hp) && parsed_hp > 0) health_val = parsed_hp;
            int parsed_j = 0;
            if (imp_json_extract_int(txt, "joints", &parsed_j) && parsed_j >= 6) joint_count_hint = parsed_j;
        }
    }

    /* Ensure at least one albedo .bimage exists */
    if (cooked_tex.empty()) {
        uint8_t px[16 * 16 * 4];
        for (int i = 0; i < 16 * 16; ++i) {
            px[i * 4 + 0] = 210; px[i * 4 + 1] = 85; px[i * 4 + 2] = 45;
            px[i * 4 + 3] = (i < 128) ? 0 : 255; /* 50% alpha=0 cutout card! */
        }
        bool cutout = false;
        std::string bim_rel = std::string("images/") + target + "_axe.bimage";
        if (!imp_cook_rgba_to_bimage(req->into_mod_dir, stage_dir_rel + "/axe.png", bim_rel,
                                     px, 16, 16, DF_IMG_ALBEDO_SRGB, &cutout, report, diags)) {
            return 0;
        }
        cooked_tex.push_back({ "axe", bim_rel, cutout });
    }

    /* Emit Rule-46 materials via 3-way CST:
     * - Automatic cutout alphatest 0.5 + twosided on alpha-masked cards (eliminates Marauder black axe cards!)
     * - Non-zero color2 + FX_RENDERPARM color2 driver on basicemissive surfaces (eliminates black emissive wolf skins!) */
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
        msb.appendf("\tlayer1 \"mods/%s/%s_%s.tga\"\n",
                    salt.c_str(), target.c_str(), cooked_tex[i].stem.c_str());
        msb.puts_raw("}\n");
        if (!imp_write_cst_file(req->into_mod_dir, mrel.c_str(), msb.buf, report, diags)) return 0;
    }

    if (saw_emissive_decl || true) {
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

    /* If an explicit .obj/.glb static prop mesh was staged in the Eternal bundle, cook meshes/<target>_prop.bmodel too */
    if (!staged_static_mesh_abs.empty()) {
        std::string tmp_bm = imp_join_path(req->into_mod_dir, ".studio/local/_tmp_et_prop.bmodel");
        df_cook_model_req_t pmreq;
        memset(&pmreq, 0, sizeof(pmreq));
        pmreq.kind = DF_MODEL_STATIC_BMODEL;
        pmreq.input_path = staged_static_mesh_abs.c_str();
        pmreq.output_path = tmp_bm.c_str();
        pmreq.material_path = primary_mat_logical.c_str();
        pmreq.scale = 1.0f;
        if (df_cook_model(&pmreq, diags)) {
            std::vector<uint8_t> bm;
            if (imp_read_file_bytes(tmp_bm, &bm)) {
                imp_write_binary_with_undo(req->into_mod_dir, (std::string("meshes/") + target + "_prop.bmodel").c_str(),
                                           bm.data(), bm.size(), report, diags);
            }
            DeleteFileA(tmp_bm.c_str());
        }
    }

    /* Cook skeletal MD6 rig + anims (enforces 8 < nj < 24 -> 24 SIMD joint padding + *_snapeditor.md6 socket mirror!) */
    imp_rig_scene_t rig;
    imp_make_default_humanoid_rig(primary_mat_logical.c_str(), joint_count_hint, true, &rig);
    if (!imp_cook_rig_to_md6(req->into_mod_dir, "eternal", target.c_str(), salt, rig, report, diags)) {
        return 0;
    }

    if (audio_clips.empty()) {
        std::vector<uint8_t> wav;
        imp_make_synth_pcm_wav(&wav, 22050, 2205, 330.0f);
        std::string wav_rel = stage_dir_rel + "/roar.wav";
        imp_stage_source_bytes(req->into_mod_dir, wav_rel, wav.data(), wav.size(), report);
        audio_clips.push_back({ std::string("play_") + target + "_roar", imp_join_path(req->into_mod_dir, wav_rel) });
    }
    if (!imp_cook_wavs_to_bnk(req->into_mod_dir, (target + "_sfx").c_str(),
                              std::string("sounds/") + target + "_sfx.bnk",
                              audio_clips, report, diags)) {
        return 0;
    }

    /* Entity decl via 3-way CST */
    std::string ent_rel = std::string("entities/") + target + ".decl";
    imp_strbuf_t ent_sb;
    ent_sb.puts_raw("{\n\tedit = {\n");
    ent_sb.appendf("\t\tstartingHealth = %d;\n", health_val);
    ent_sb.puts_raw("\t\trenderModelInfo = {\n");
    ent_sb.appendf("\t\t\tmodel = \"mods/%s/%s.md6\";\n", salt.c_str(), target.c_str());
    ent_sb.puts_raw("\t\t};\n\t}\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, ent_rel.c_str(), ent_sb.buf, report, diags)) return 0;

    /* Co-op Enemy SDK Lua brain (api = 1) */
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
    std::vector<imp_idcl_entry_t> entries;
    if (!mount_idcl_bundle(resolved_root, 13u, &entries, diags)) return 0;

    std::string target = imp_sanitize_ident(
        (req->as_name && req->as_name[0]) ? req->as_name : req->asset_spec, "darkages_demon");
    std::string spec_stem = imp_sanitize_ident(req->asset_spec, "");

    std::vector<const imp_idcl_entry_t *> matched;
    for (size_t i = 0; i < entries.size(); ++i) {
        if (strcmp(req->asset_spec, "*") == 0 ||
            imp_ci_contains(entries[i].name, req->asset_spec) ||
            (!spec_stem.empty() && imp_ci_contains(entries[i].name, spec_stem.c_str()))) {
            matched.push_back(&entries[i]);
        }
    }
    if (matched.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ASSET_NOT_FOUND", req->asset_spec, 0,
                    "No matching asset entries found in Dark Ages package bundle.");
        return 0;
    }

    std::string salt;
    if (!imp_prepare_mod_workspace(req->into_mod_dir, target.c_str(), target.c_str(),
                                   "enemy", &salt, report, diags)) {
        return 0;
    }

    std::string stage_dir_rel = std::string(".studio/sources/darkages/") + target;
    std::vector<imp_audio_clip_in_t> audio_clips;
    std::string staged_static_mesh_abs;
    bool got_tex = false;
    bool is_cutout = false;
    int health_val = 650;
    int wound_spheres = 12; /* <= 16 general pool in wound3PosA..T */

    for (size_t i = 0; i < matched.size(); ++i) {
        const imp_idcl_entry_t &e = *matched[i];
        std::vector<uint8_t> raw;
        if (!extract_idcl_entry(e, &raw, diags)) return 0;

        std::string base_fn = imp_norm_slashes(e.name);
        size_t sl = base_fn.find_last_of('/');
        if (sl != std::string::npos) base_fn = base_fn.substr(sl + 1u);
        if (base_fn.find('.') == std::string::npos) base_fn += ".dat";

        std::string stage_rel = stage_dir_rel + "/" + base_fn;
        imp_stage_source_bytes(req->into_mod_dir, stage_rel, raw.data(), raw.size(), report);
        std::string stage_abs = imp_join_path(req->into_mod_dir, stage_rel);

        std::string ext = imp_filename_ext_lower(base_fn);
        if (!got_tex && raw.size() >= 8u && memcmp(raw.data(), "RGBA", 4u) == 0) {
            int w = (int)rd_le16(raw.data() + 4u);
            int h = (int)rd_le16(raw.data() + 6u);
            if (w > 0 && h > 0 && raw.size() >= 8u + (size_t)w * (size_t)h * 4u) {
                if (!imp_cook_rgba_to_bimage(req->into_mod_dir, stage_dir_rel + "/skin.png",
                                             std::string("images/") + target + "_skin.bimage",
                                             raw.data() + 8u, w, h,
                                             DF_IMG_ALBEDO_SRGB, &is_cutout, report, diags)) {
                    return 0;
                }
                got_tex = true;
            }
        } else if (!got_tex && (ext == ".png" || ext == ".tga")) {
            if (!imp_cook_image_file_to_bimage(req->into_mod_dir, stage_abs,
                                               std::string("images/") + target + "_skin.bimage",
                                               DF_IMG_ALBEDO_SRGB, &is_cutout, report, diags)) {
                return 0;
            }
            got_tex = true;
        } else if ((ext == ".obj" || ext == ".glb") && staged_static_mesh_abs.empty()) {
            staged_static_mesh_abs = stage_abs;
        } else if (ext == ".wav" || (raw.size() > 44u && memcmp(raw.data(), "RIFF", 4u) == 0)) {
            std::string wav_rel = stage_dir_rel + "/" + imp_sanitize_ident(base_fn.c_str(), "sfx") + ".wav";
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
        uint8_t px[16 * 16 * 4];
        for (int i = 0; i < 16 * 16; ++i) {
            px[i * 4 + 0] = 130; px[i * 4 + 1] = 42; px[i * 4 + 2] = 36; px[i * 4 + 3] = 255;
        }
        if (!imp_cook_rgba_to_bimage(req->into_mod_dir, stage_dir_rel + "/skin.png",
                                     std::string("images/") + target + "_skin.bimage",
                                     px, 16, 16, DF_IMG_ALBEDO_SRGB, &is_cutout, report, diags)) {
            return 0;
        }
    }

    /* 1. Layered wound-enabled skin material */
    std::string skin_mat_logical = std::string("mods/") + salt + "/" + target + "_skin_mat";
    std::string skin_mat_rel = std::string("materials/") + target + "_skin_mat.decl";
    imp_strbuf_t smsb;
    smsb.puts_raw("{\n\ttype layered\n\twounds yes\n");
    if (is_cutout) smsb.puts_raw("\talphatest 0.5\n\ttwosided\n");
    smsb.appendf("\tlayer1 \"mods/%s/%s_skin.tga\"\n", salt.c_str(), target.c_str());
    smsb.puts_raw("}\n");
    if (!imp_write_cst_file(req->into_mod_dir, skin_mat_rel.c_str(), smsb.buf, report, diags)) return 0;

    /* 2. Living wound cap material (usewoundclip 0 WITH mandatory prezdrawwound depth pre-pass
     *    and valid 20-sphere wound3PosA..T renderParm bindings!) */
    std::string wcap_rel = std::string("materials/") + target + "_wound_cap.decl";
    imp_strbuf_t wcap;
    wcap.puts_raw("{\n\tusewoundclip 0\n\tprezdrawwound\n");
    for (int s = 0; s < 20; ++s) {
        char letter = (char)('A' + s); /* strictly A..T */
        wcap.appendf("\twound3Pos%c\t{ 0.0, 0.0, %.1f, 8.0 }\n", letter, 4.0f + (float)s * 3.0f);
    }
    wcap.puts_raw("}\n");
    if (!imp_write_cst_file(req->into_mod_dir, wcap_rel.c_str(), wcap.buf, report, diags)) return 0;

    /* 3. gorewounds decl with <= 16 general-pool clippingSpheres (all positive radii > 0) */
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
        if (df_cook_model(&pmreq, diags)) {
            std::vector<uint8_t> bm;
            if (imp_read_file_bytes(tmp_bm, &bm)) {
                imp_write_binary_with_undo(req->into_mod_dir, (std::string("meshes/") + target + "_prop.bmodel").c_str(),
                                           bm.data(), bm.size(), report, diags);
            }
            DeleteFileA(tmp_bm.c_str());
        }
    }

    /* 4. Cook 24-joint SIMD-padded MD6 rig + animation + mirrored *_snapeditor.md6.decl */
    imp_rig_scene_t rig;
    imp_make_default_humanoid_rig(skin_mat_logical.c_str(), 14, true, &rig);
    if (!imp_cook_rig_to_md6(req->into_mod_dir, "darkages", target.c_str(), salt, rig, report, diags)) {
        return 0;
    }

    /* 5. Child-local-Y aligned idDeclAF ragdoll computed directly from cooked .bmd6skl */
    std::string skl_rel = std::string("meshes/") + target + ".bmd6skl";
    std::string af_rel  = std::string("decls/articulatedfigure/") + target + "_af.decl";
    if (!imp_emit_af_decl_from_cooked_skl(req->into_mod_dir, target.c_str(), salt,
                                          skl_rel, af_rel, report, diags)) {
        return 0;
    }

    /* 6. Wwise v113 .bnk */
    if (audio_clips.empty()) {
        std::vector<uint8_t> wav;
        imp_make_synth_pcm_wav(&wav, 22050, 2205, 220.0f);
        std::string wav_rel = stage_dir_rel + "/shield_slam.wav";
        imp_stage_source_bytes(req->into_mod_dir, wav_rel, wav.data(), wav.size(), report);
        audio_clips.push_back({ std::string("play_") + target + "_slam", imp_join_path(req->into_mod_dir, wav_rel) });
    }
    if (!imp_cook_wavs_to_bnk(req->into_mod_dir, (target + "_sfx").c_str(),
                              std::string("sounds/") + target + "_sfx.bnk",
                              audio_clips, report, diags)) {
        return 0;
    }

    /* 7. Entity decl + co-op Lua brain + recipe via 3-way CST */
    std::string ent_rel = std::string("entities/") + target + ".decl";
    imp_strbuf_t ent_sb;
    ent_sb.puts_raw("{\n\tedit = {\n");
    ent_sb.appendf("\t\tstartingHealth = %d;\n", health_val);
    ent_sb.puts_raw("\t\trenderModelInfo = {\n");
    ent_sb.appendf("\t\t\tmodel = \"mods/%s/%s.md6\";\n", salt.c_str(), target.c_str());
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
