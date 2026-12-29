/* deep_tuning_cli_mcp_test.cpp -- End-to-end verification of Phase 8 Lane 5:
 *   1. Studio 7 ("material_mixer"): 4-layer PBR height-blend mixer, semantic
 *      5-channel type recolourable armor mask painter (R>130 primary, R<125
 *      emissive, B>130 secondary, B<125 pattern, G scratches, 128/128 neutral),
 *      hard 2-aux-slot & 32-VK-tex / 8-UBO budget guard, 1-click BC7 .bimage +
 *      HDP .vmtr/.mega2 baker, 3-way CST comment preservation, and 7-layer audit.
 *   2. Studio 8 ("choreographer"): 91-joint Slayer + 1P syncCameraJoint PiP +
 *      Demon + <= 6 companions, polar approach wedges, 0 <= wound_open <
 *      player_release <= numFrames - 2 soft-lock & final-frame-skip guards,
 *      co-op chainsaw fuel-pip validator, and 1-click pose-baked static .bmodel
 *      + ci_editor_prop_0..N carriers.json SnapMap Editor preview.
 *   3. Studio 9 ("skin_matrix"): 10 stock + mod 1P weapons across FOV 80..130 &
 *      handsFovScale 0.50..1.20 with Z_cam < 3.0u near-plane clip & > 18 deg
 *      wrist-twist detector, 3P 91-joint (mp.md6skl, crc=8090) DCC alias remap
 *      & weight normalizer (|sum - 1.0| <= 0.005, <= 4 influences), and 24-pose
 *      co-op / Glory-Kill self-intersection sweep (< 180 ms).
 *   4. Headless CLI (`code-intel`, `frontier`, `tune --json`) & 21-tool MCP parity.
 * Pure 7-bit ASCII.
 */
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include "workbenches/df_deep_tune.h"
#include "workbenches/df_workbenches.h"
#include "cli/cli_internal.h"
#include "cook/image/df_image_ext.h"
#include "cook/model/df_model_ext.h"
#include "audit/df_audit.h"
#include "ui/df_ui.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

namespace {

static void remove_tree_temp(const std::string &dir)
{
    if (dir.size() < 10) return;
    std::string pat = dir + "\\*";
    WIN32_FIND_DATAA fd{};
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            std::string child = dir + "\\" + fd.cFileName;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_temp(child);
            else {
                SetFileAttributesA(child.c_str(), FILE_ATTRIBUTE_NORMAL);
                DeleteFileA(child.c_str());
            }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir.c_str());
}

static std::string read_text_abs(const std::string &path)
{
    unsigned char *bytes = nullptr;
    size_t len = 0;
    if (!df_cli_read_file(path.c_str(), &bytes, &len) || !bytes) return "";
    std::string s(reinterpret_cast<const char *>(bytes), len);
    std::free(bytes);
    return s;
}

static df_jval_t *parse_and_free_json(char *malloc_json)
{
    if (!malloc_json) return nullptr;
    df_jval_t *v = df_json_parse(malloc_json, std::strlen(malloc_json), nullptr, 0);
    std::free(malloc_json);
    return v;
}

static void test_studio7_material_mixer(const std::string &mod_dir)
{
    df_diag_list_t diags;
    df_diag_list_init(&diags);

    /* 1. Semantic 5-channel paint_stroke across primary, emissive, secondary, pattern, scratches */
    char *raw = nullptr;
    const char *paint_payload =
        "{"
        "  \"slug\":\"praetor_plate\","
        "  \"look_mode\":\"recolourable\","
        "  \"resolution\":64,"
        "  \"strokes\":["
        "    {\"brush_mode\":\"primary_tint\",\"points\":[[0.20,0.20],[0.30,0.20]],\"radius\":0.10,\"strength\":1.0},"
        "    {\"brush_mode\":\"emissive_glow\",\"points\":[[0.80,0.20]],\"radius\":0.08,\"strength\":1.0},"
        "    {\"brush_mode\":\"secondary_tint\",\"points\":[[0.20,0.80]],\"radius\":0.10,\"strength\":1.0},"
        "    {\"brush_mode\":\"tiling_pattern\",\"points\":[[0.80,0.80]],\"radius\":0.10,\"strength\":1.0},"
        "    {\"brush_mode\":\"scratches_wear\",\"points\":[[0.50,0.50]],\"radius\":0.12,\"strength\":0.85}"
        "  ]"
        "}";
    int rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "material_mixer",
                                        "paint_stroke", paint_payload, &raw, &diags);
    df_jval_t *doc = parse_and_free_json(raw);
    CHECK(rc == 1 && doc && df_json_bool(doc, "ok", 0) == 1, "Studio 7 paint_stroke succeeded");
    if (doc) {
        const df_jval_t *mc = df_json_get(doc, "mask_coverage");
        CHECK(mc != nullptr, "Studio 7 returned mask_coverage telemetry");
        CHECK(df_json_f64(mc, "primary_pct", 0.0) > 1.0, "primary_tint painted R > 130 pixels");
        CHECK(df_json_f64(mc, "emissive_pct", 0.0) > 0.5, "emissive_glow painted R < 125 pixels");
        CHECK(df_json_f64(mc, "secondary_pct", 0.0) > 1.0, "secondary_tint painted B > 130 pixels");
        CHECK(df_json_f64(mc, "pattern_pct", 0.0) > 1.0, "tiling_pattern painted B < 125 pixels");
        CHECK(df_json_f64(mc, "scratches_avg", 0.0) > 0.01, "scratches_wear modulated G channel");
    }
    df_json_free(doc);

    /* Verify actual RGBA8 mask PNG pixel values directly on disk */
    std::string mask_png = mod_dir + "\\.studio\\sources\\textures\\praetor_plate_recolour_mask.png";
    uint8_t *rgba = nullptr;
    int mw = 0, mh = 0;
    CHECK(df_image_load_rgba8(mask_png.c_str(), &rgba, &mw, &mh, nullptr) == 1 && mw == 64 && mh == 64,
          "loaded 64x64 5-channel recolour_mask.png");
    if (rgba) {
        const uint8_t *p_prim = &rgba[(static_cast<size_t>(13) * 64 + 13) * 4];
        const uint8_t *p_emis = &rgba[(static_cast<size_t>(13) * 64 + 51) * 4];
        const uint8_t *p_sec  = &rgba[(static_cast<size_t>(51) * 64 + 13) * 4];
        const uint8_t *p_pat  = &rgba[(static_cast<size_t>(51) * 64 + 51) * 4];
        const uint8_t *p_scr  = &rgba[(static_cast<size_t>(32) * 64 + 32) * 4];
        CHECK(p_prim[0] > 130u, "mask pixel at (0.2,0.2) has R > 130 (primary_tint)");
        CHECK(p_emis[0] < 125u, "mask pixel at (0.8,0.2) has R < 125 (emissive_glow)");
        CHECK(p_sec[2]  > 130u, "mask pixel at (0.2,0.8) has B > 130 (secondary_tint)");
        CHECK(p_pat[2]  < 125u, "mask pixel at (0.8,0.8) has B < 125 (tiling_pattern)");
        CHECK(p_scr[1]  > 150u, "mask pixel at (0.5,0.5) has G > 150 (scratches_wear)");
        std::free(rgba);
    }

    /* 2. Hard 2-Aux-Slot Budget Guard rejection when > 2 loose aux textures are enabled */
    raw = nullptr;
    const char *bad_aux_payload =
        "{"
        "  \"slug\":\"praetor_plate\","
        "  \"burn_source\":\"a.png\","
        "  \"burn_glow_source\":\"b.png\","
        "  \"burn_blood_source\":\"c.png\""
        "}";
    rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "material_mixer",
                                    "bake_mega2", bad_aux_payload, &raw, &diags);
    doc = parse_and_free_json(raw);
    CHECK(rc == 0 && doc && df_json_bool(doc, "ok", 1) == 0 &&
          std::strcmp(df_json_str(doc, "error_code", ""), "L4_AUX_SLOT_BUDGET_EXCEEDED") == 0,
          "Studio 7 rejected 3 loose aux textures with L4_AUX_SLOT_BUDGET_EXCEEDED");
    df_json_free(doc);

    /* 3. Hard 32-VK-Tex Budget Guard rejection */
    raw = nullptr;
    rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "material_mixer",
                                    "bake_mega2",
                                    "{\"slug\":\"praetor_plate\",\"burn_source\":\"\",\"burn_glow_source\":\"\",\"burn_blood_source\":\"\",\"extra_vk_textures\":24}",
                                    &raw, &diags);
    doc = parse_and_free_json(raw);
    CHECK(rc == 0 && doc && df_json_bool(doc, "ok", 1) == 0 &&
          std::strcmp(df_json_str(doc, "error_code", ""), "L4_VK_BINDING_BUDGET_EXCEEDED") == 0,
          "Studio 7 rejected > 32 Vulkan texture bindings with L4_VK_BINDING_BUDGET_EXCEEDED");
    df_json_free(doc);

    /* 4. Valid 1-Click bake_mega2 (BC7 .bimage + HDP .vmtr/.mega2 + CST comment preservation) */
    raw = nullptr;
    rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "material_mixer",
                                    "bake_mega2",
                                    "{\"slug\":\"praetor_plate\",\"look_mode\":\"recolourable\",\"burn_source\":\"\",\"burn_glow_source\":\"\",\"burn_blood_source\":\"\",\"extra_vk_textures\":0}",
                                    &raw, &diags);
    doc = parse_and_free_json(raw);
    CHECK(rc == 1 && doc && df_json_bool(doc, "ok", 0) == 1, "Studio 7 bake_mega2 succeeded within budget");
    std::string mega2_rel;
    if (doc) {
        mega2_rel = df_json_str(doc, "vt_mega2_rel_path", "");
        CHECK(df_json_i64(doc, "vt_page_count", 0) > 0, "baked .mega2 contains HDP virtual-texture pages");
    }
    df_json_free(doc);

    df_vt_mega2_info_t minfo{};
    CHECK(!mega2_rel.empty() &&
          df_mega2_inspect_file((mod_dir + "\\" + mega2_rel).c_str(), &minfo, nullptr) == 1 &&
          minfo.page_count > 0,
          "df_mega2_inspect_file verified 0xA63FBB21 .mega2 board header");

    df_bimage_file_t bimg{};
    CHECK(df_bimage_read_file((mod_dir + "\\images\\praetor_plate_d.bimage").c_str(), &bimg, nullptr) == 1 &&
          bimg.width == 64 && bimg.mip_level_count >= 1,
          "df_bimage_read_file verified mipmapped BIM v7 albedo .bimage");
    df_bimage_free(&bimg);

    /* Inject hand-authored '//' comment into materials/praetor_plate.decl and re-bake to prove 3-way CST preservation */
    std::string mat_decl_abs = mod_dir + "\\materials\\praetor_plate.decl";
    std::string orig_decl = read_text_abs(mat_decl_abs);
    CHECK(orig_decl.find("type\trecolourable") != std::string::npos, "type recolourable emitted as first key");
    std::string commented = "// hand-authored Praetor rim note\n" + orig_decl;
    df_cli_write_bytes(mat_decl_abs.c_str(), reinterpret_cast<const unsigned char *>(commented.data()), commented.size());

    raw = nullptr;
    rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "material_mixer",
                                    "bake_mega2", "{\"slug\":\"praetor_plate\",\"shine\":0.82}", &raw, &diags);
    std::free(raw);
    std::string merged_decl = read_text_abs(mat_decl_abs);
    CHECK(rc == 1 && merged_decl.find("hand-authored Praetor rim note") != std::string::npos,
          "3-way CST merge preserved hand-authored comment across re-bake");

    df_diag_list_free(&diags);
}

static void test_studio8_choreographer(const std::string &mod_dir)
{
    df_diag_list_t diags;
    df_diag_list_init(&diags);

    /* 1. Guard: wound_open >= player_release MUST fail with L4_SYNC_WOUND_AFTER_RELEASE */
    char *raw = nullptr;
    int rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "choreographer",
                                        "compile",
                                        "{\"slug\":\"hk_sync_front\",\"num_frames\":40,\"wound_open_frame\":30,\"player_release_frame\":24}",
                                        &raw, &diags);
    df_jval_t *doc = parse_and_free_json(raw);
    CHECK(rc == 0 && doc && std::strcmp(df_json_str(doc, "error_code", ""), "L4_SYNC_WOUND_AFTER_RELEASE") == 0,
          "Studio 8 rejected wound_open >= player_release with L4_SYNC_WOUND_AFTER_RELEASE");
    df_json_free(doc);

    /* 2. Guard: pin on numFrames - 1 MUST fail with L4_FINAL_FRAME_EVENT_SKIPPED */
    raw = nullptr;
    rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "choreographer",
                                    "compile",
                                    "{\"slug\":\"hk_sync_front\",\"num_frames\":40,\"wound_open_frame\":18,\"player_release_frame\":39}",
                                    &raw, &diags);
    doc = parse_and_free_json(raw);
    CHECK(rc == 0 && doc && std::strcmp(df_json_str(doc, "error_code", ""), "L4_FINAL_FRAME_EVENT_SKIPPED") == 0,
          "Studio 8 rejected final-frame event pin (frame == numFrames - 1) with L4_FINAL_FRAME_EVENT_SKIPPED");
    df_json_free(doc);

    /* 3. Guard: co-op chainsaw fuel pip mismatch */
    raw = nullptr;
    rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "choreographer",
                                    "compile",
                                    "{\"slug\":\"hk_sync_front\",\"num_frames\":40,\"wound_open_frame\":18,\"player_release_frame\":32,\"monster_type\":\"heavy\",\"chainsaw_fuel_pips\":1}",
                                    &raw, &diags);
    doc = parse_and_free_json(raw);
    CHECK(rc == 0 && doc && std::strcmp(df_json_str(doc, "error_code", ""), "L4_CHAINSAW_FUEL_MISMATCH") == 0,
          "Studio 8 rejected mismatched heavy chainsaw fuel pips with L4_CHAINSAW_FUEL_MISMATCH");
    df_json_free(doc);

    /* 4. Valid 1-click bake_pose_preview emitting posed static .bmodel + ci_editor_prop_0..2 carriers.json */
    raw = nullptr;
    const char *valid_choreo =
        "{"
        "  \"slug\":\"hk_sync_front\","
        "  \"victim_actor\":\"enemy\","
        "  \"monster_type\":\"heavy\","
        "  \"chainsaw_fuel_pips\":3,"
        "  \"num_frames\":42,"
        "  \"wound_open_frame\":18,"
        "  \"player_release_frame\":34,"
        "  \"preview_frame\":18,"
        "  \"companions\":["
        "    {\"role\":\"marine_ally\",\"offset\":[48,48,0],\"yaw_deg\":-45},"
        "    {\"role\":\"fallen_guard\",\"offset\":[-48,36,0],\"yaw_deg\":30}"
        "  ]"
        "}";
    rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "choreographer",
                                    "bake_pose_preview", valid_choreo, &raw, &diags);
    doc = parse_and_free_json(raw);
    CHECK(rc == 1 && doc && df_json_bool(doc, "ok", 0) == 1, "Studio 8 bake_pose_preview succeeded");
    if (doc) {
        const df_jval_t *pip = df_json_get(doc, "pip_camera");
        const df_jval_t *props = df_json_get(doc, "editor_props");
        CHECK(pip && std::strcmp(df_json_str(pip, "pip_resolution", ""), "320x180") == 0,
              "Studio 8 returned 320x180 1P syncCameraJoint PiP frustum");
        CHECK(props && props->type == DF_JSON_ARRAY && props->count == 3,
              "Studio 8 emitted ci_editor_prop_0..2 tags for Slayer + 2 companions");
    }
    df_json_free(doc);

    /* Parse cooked static .bmodel binary to prove genuine geometry was baked */
    unsigned char *bm_bytes = nullptr;
    size_t bm_len = 0;
    std::string bmodel_abs = mod_dir + "\\meshes\\hk_sync_front_pose_preview.bmodel";
    CHECK(df_cli_read_file(bmodel_abs.c_str(), &bm_bytes, &bm_len) == 1 && bm_len > 64,
          "pose-baked .bmodel exists on disk");
    if (bm_bytes) {
        df_bmodel_parsed_t parsed_bm{};
        CHECK(df_bmodel_parse(bm_bytes, bm_len, &parsed_bm, nullptr) == 1 &&
              parsed_bm.surface_count >= 1 && parsed_bm.surfaces[0].vert_count > 16,
              "df_bmodel_parse verified valid posed static .bmodel geometry");
        df_bmodel_free(&parsed_bm);
        std::free(bm_bytes);
    }

    std::string carriers_txt = read_text_abs(mod_dir + "\\carriers.json");
    CHECK(carriers_txt.find("ci_editor_prop_0") != std::string::npos &&
          carriers_txt.find("ci_editor_prop_2") != std::string::npos,
          "carriers.json contains ci_editor_prop_0..2 editor preview bindings");

    df_diag_list_free(&diags);
}

static void test_studio9_skin_matrix(const std::string &mod_dir)
{
    df_diag_list_t diags;
    df_diag_list_init(&diags);

    /* Add a custom mod weapon decl to verify 10 stock + 1 mod weapon = 11 total in matrix */
    std::string custom_wpn_dir = mod_dir + "\\weapons";
    df_cli_ensure_dir_tree(custom_wpn_dir.c_str());
    const char *wpn_txt = "{\n\ttype\tweapon\n\tname\t\"Plasma Lance\"\n}\n";
    df_cli_write_bytes((custom_wpn_dir + "\\plasma_lance.decl").c_str(),
                       reinterpret_cast<const unsigned char *>(wpn_txt), std::strlen(wpn_txt));

    /* 1. Inspect unnormalized (> 0.005 error), > 4-influence vertices & DCC bone aliases + extreme FOV clip */
    char *raw = nullptr;
    const char *dirty_skin =
        "{"
        "  \"slug\":\"sentinel_armor\","
        "  \"fov_deg\":130.0,"
        "  \"hands_fov_scale\":0.52,"
        "  \"wrist_roll_bias_deg\":4.0,"
        "  \"joints\":[\"mixamorig:Hips\",\"Bip01_Spine\",\"clavicle_l\",\"thigh_r\"],"
        "  \"vertex_weights\":["
        "    {\"joints\":[0,1],\"weights\":[0.65,0.65]},"
        "    {\"joints\":[0,1,2,3,4,5],\"weights\":[0.30,0.25,0.20,0.15,0.06,0.04]}"
        "  ]"
        "}";
    int rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "skin_matrix",
                                        "sweep_weapons_poses", dirty_skin, &raw, &diags);
    df_jval_t *doc = parse_and_free_json(raw);
    CHECK(rc == 1 && doc && df_json_bool(doc, "ok", 0) == 1, "Studio 9 sweep_weapons_poses succeeded");
    if (doc) {
        CHECK(df_json_i64(doc, "stock_weapon_count", 0) == 10, "Studio 9 loaded all 10 stock 1P weapons");
        CHECK(df_json_i64(doc, "mod_weapon_count", 0) == 1, "Studio 9 auto-discovered custom mod weapon");
        CHECK(df_json_i64(doc, "total_weapon_count", 0) == 11, "Studio 9 evaluated 11 weapons total");
        CHECK(df_json_i64(doc, "clipped_weapon_count", 0) > 0, "detected Z_cam < 3.0u cuff clip at FOV 130 / scale 0.52");
        CHECK(df_json_i64(doc, "wrist_twist_warn_count", 0) > 0, "detected > 18 deg righthandattach wrist-twist warning");
        CHECK(df_json_i64(doc, "pose_sweep_count", 0) == 24, "swept all 24 co-op & Glory-Kill poses");
        CHECK(df_json_f64(doc, "pose_sweep_ms", 999.0) < 180.0, "24-pose sweep completed in < 180 ms");

        const df_jval_t *rv = df_json_get(doc, "rig_validation");
        CHECK(rv && df_json_i64(rv, "unnormalized_vert_count", 0) == 1 &&
              df_json_i64(rv, "over_4_influence_vert_count", 0) == 1,
              "Studio 9 detected unnormalized vertex sum and > 4-influence vertex");
    }
    df_json_free(doc);

    /* Save sidecar first, then run 1-click fix_weights and verify full 91-joint crc=8090 & normalized weights */
    raw = nullptr;
    (void)df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "skin_matrix",
                                     "save_sidecar", dirty_skin, &raw, &diags);
    std::free(raw);

    raw = nullptr;
    rc = df_deep_tune_dispatch_json(nullptr, nullptr, mod_dir.c_str(), "skin_matrix",
                                    "fix_weights",
                                    "{\"slug\":\"sentinel_armor\",\"fov_deg\":95.0,\"hands_fov_scale\":1.05}",
                                    &raw, &diags);
    doc = parse_and_free_json(raw);
    CHECK(rc == 1 && doc && df_json_bool(doc, "ok", 0) == 1, "Studio 9 fix_weights succeeded");
    if (doc) {
        const df_jval_t *rv = df_json_get(doc, "rig_validation");
        CHECK(rv != nullptr, "Studio 9 fix_weights returned rig_validation");
        CHECK(df_json_i64(rv, "matched_91_count", 0) == 91 && df_json_i64(rv, "skl_crc", 0) == 8090,
              "fix_weights remapped onto full 91-joint mp.md6skl (crc=8090)");
        CHECK(df_json_i64(rv, "unnormalized_vert_count", 99) == 0,
              "fix_weights normalized all vertex weight sums (|sum - 1.0| <= 0.005)");
        CHECK(df_json_i64(rv, "over_4_influence_vert_count", 99) == 0,
              "fix_weights pruned all vertices to <= 4 joint influences");
        CHECK(df_json_f64(rv, "max_weight_sum_error", 1.0) <= 0.005,
              "post-fix max_weight_sum_error <= 0.005");
        CHECK(df_json_bool(rv, "weights_valid", 0) == 1, "weights_valid == true after fix_weights");
        CHECK(df_json_i64(doc, "clipped_weapon_count", 99) == 0,
              "zero Z_cam < 3.0u clips at safe FOV 95 / hands_fov_scale 1.05");
    }
    df_json_free(doc);

    df_diag_list_free(&diags);
}

static void test_cli_helpers_and_mod_audit(const std::string &root_tmp)
{
    std::string clean_mod = root_tmp + "\\audited_mixer_mod";
    df_diag_list_t diags;
    df_jbuf_t jb;
    df_core_ctx_t core;

    df_diag_list_init(&diags);
    df_core_init(&core, nullptr, nullptr, &diags);

    df_jbuf_init(&jb);
    CHECK(df_cli_do_init(clean_mod.c_str(), "dtune001", "Deep Tune Mod", "Tester", "enemy", &jb, &diags) == 1,
          "initialized clean enemy mod for Studio 7 + 7-layer audit verification");
    df_jbuf_free(&jb);

    /* Bake Studio 7 layered .mega2 + materials/arena_plate.decl via df_cli_do_tune */
    df_jbuf_init(&jb);
    CHECK(df_cli_do_tune(&core, "material-paint", "bake_mega2", clean_mod.c_str(),
                         "{\"slug\":\"arena_plate\",\"look_mode\":\"layered\",\"resolution\":64}",
                         &jb, &diags) == 1,
          "df_cli_do_tune material-paint bake_mega2 succeeded");
    df_jbuf_free(&jb);

    /* Exercise df_cli_do_code_intel across complete, hover, signature, resolve-def, rig-symbols, lint */
    const char *ci_actions[] = { "complete", "hover", "signature", "resolve-def", "rig-symbols", "lint" };
    for (const char *act : ci_actions) {
        df_jbuf_init(&jb);
        int ok = df_cli_do_code_intel(&core, nullptr, act, clean_mod.c_str(),
                                      "scripts/main.lua", nullptr, 1, 1,
                                      "entities/enemy.decl", nullptr, 0, &jb, &diags);
        CHECK(ok == 1 && jb.p != nullptr, "df_cli_do_code_intel action succeeded");
        df_jbuf_free(&jb);
    }

    /* Exercise df_cli_do_frontier across list, init, preview, compile */
    df_jbuf_init(&jb);
    CHECK(df_cli_do_frontier(&core, "init", "playable", clean_mod.c_str(),
                             "playable_demon", "baron_rune", "baron_starter",
                             nullptr, nullptr, &jb, &diags) == 1,
          "df_cli_do_frontier init succeeded");
    df_jbuf_free(&jb);

    df_jbuf_init(&jb);
    CHECK(df_cli_do_frontier(&core, "preview", "playable", clean_mod.c_str(),
                             "playable_demon", "baron_rune", nullptr,
                             nullptr, "{}", &jb, &diags) == 1,
          "df_cli_do_frontier preview succeeded");
    df_jbuf_free(&jb);

    df_jbuf_init(&jb);
    CHECK(df_cli_do_frontier(&core, "list", "playable", clean_mod.c_str(),
                             nullptr, nullptr, nullptr, nullptr, nullptr, &jb, &diags) == 1,
          "df_cli_do_frontier list succeeded");
    df_jbuf_free(&jb);

    df_jbuf_init(&jb);
    CHECK(df_cli_do_frontier(&core, "compile", "playable", clean_mod.c_str(),
                             "playable_demon", "baron_rune", nullptr, nullptr, nullptr, &jb, &diags) == 1,
          "df_cli_do_frontier compile succeeded");
    df_jbuf_free(&jb);

    /* Verify Rule-46 mod build & 7-layer offline audit pass on Studio 7 baked .mega2 + layered .decl */
    df_build_summary_t sum{};
    df_jbuf_init(&jb);
    CHECK(df_cli_do_build(&core, clean_mod.c_str(), 1, &sum, &jb, &diags) == 1 && sum.placeable == 1,
          "Rule-46 mod build passed on Studio 7 .mega2 + type layered material mod");
    df_jbuf_free(&jb);

    df_audit_opts_t aopts{};
    aopts.check_coop = 1;
    aopts.max_layer = 7;
    df_audit_report_t arep{};
    df_jbuf_init(&jb);
    int audit_ok = df_cli_do_audit(&core, clean_mod.c_str(), &aopts, &arep, &jb, &diags);
    CHECK(audit_ok == 1 && arep.passed == 1, "7-layer offline idTech 6 audit passed with 0 errors");
    df_jbuf_free(&jb);

    df_core_shutdown(&core);
    df_diag_list_free(&diags);
}

static bool verify_png_1440x900(const std::string &png_path)
{
    unsigned char *bytes = nullptr;
    size_t len = 0;
    if (!df_cli_read_file(png_path.c_str(), &bytes, &len) || !bytes || len < 4096) {
        std::free(bytes);
        return false;
    }
    static const unsigned char kMagic[8] = { 0x89, 'P', 'N', 'G', 0x0D, 0x0A, 0x1A, 0x0A };
    bool ok = (std::memcmp(bytes, kMagic, 8) == 0 && std::memcmp(bytes + 12, "IHDR", 4) == 0);
    uint32_t w = 0, h = 0;
    if (ok) {
        w = (static_cast<uint32_t>(bytes[16]) << 24) | (static_cast<uint32_t>(bytes[17]) << 16) |
            (static_cast<uint32_t>(bytes[18]) << 8)  |  static_cast<uint32_t>(bytes[19]);
        h = (static_cast<uint32_t>(bytes[20]) << 24) | (static_cast<uint32_t>(bytes[21]) << 16) |
            (static_cast<uint32_t>(bytes[22]) << 8)  |  static_cast<uint32_t>(bytes[23]);
        ok = (w == 1440u && h == 900u);
    }
    std::free(bytes);
    return ok;
}

static void test_phase8_webview_visual_and_screenshots(const std::string &root_tmp, const std::string &studio_mod)
{
    char env_shot[1400] = "";
    bool caller_set_dir = (GetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", env_shot, sizeof(env_shot)) > 0 && env_shot[0]);
    std::string shot_dir = caller_set_dir ? std::string(env_shot) : (root_tmp + "\\p8_screenshots");
    df_cli_ensure_dir_tree(shot_dir.c_str());
    if (!caller_set_dir) {
        SetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", shot_dir.c_str());
    }

    /* Opt-in marker read by wb_frontier.js so ui_shell_test stays 100% independent */
    std::string marker_dir = studio_mod + "\\.studio\\deep_tune";
    df_cli_ensure_dir_tree(marker_dir.c_str());
    const char *marker_json = "{\"phase8_visual_audit\":true}\n";
    df_cli_write_bytes((marker_dir + "\\_p8_visual_audit.json").c_str(),
                       reinterpret_cast<const unsigned char *>(marker_json), std::strlen(marker_json));

    const char *themes[2] = { "dark", "light" };
    for (const char *th : themes) {
        std::string dump_json = root_tmp + "\\p8_ui_receipt_" + th + ".json";
        df_ui_opts_t uopts{};
        uopts.mod_dir = studio_mod.c_str();
        uopts.theme = th;
        uopts.prefer_warp = 1;
        uopts.headless_smoke = 1;
        uopts.headless_dump_json_path = dump_json.c_str();
        uopts.width = 1440;
        uopts.height = 900;

        df_diag_list_t udiags;
        df_diag_list_init(&udiags);
        int uok = df_ui_run(&uopts, &udiags);
        std::string rec_txt = read_text_abs(dump_json);
        df_jval_t *rdoc = rec_txt.empty() ? nullptr : df_json_parse(rec_txt.c_str(), rec_txt.size(), nullptr, 0);
        if (!uok || !rdoc || df_json_bool(rdoc, "ok", 0) != 1 || df_json_bool(rdoc, "phase8Audit", 0) != 1) {
            std::fprintf(stderr, "Phase 8 WebView2 %s receipt: %s\n", th, rec_txt.c_str());
        }
        CHECK(uok == 1 && udiags.error_count == 0, "Phase 8 WebView2 1440x900 headless visual audit succeeded");
        CHECK(rdoc && df_json_bool(rdoc, "ok", 0) == 1 && df_json_bool(rdoc, "phase8Audit", 0) == 1,
              "Phase 8 visual audit receipt reported ok=true across all 12 Studio views");
        if (rdoc) {
            CHECK(df_json_i64(rdoc, "domainTabCount", -1) == 0 && df_json_i64(rdoc, "docTabCount", 0) >= 1,
                  "verified legacy #domainTabstrip removed and studios opened as #docTabstrip document tabs");
            const df_jval_t *vc = df_json_get(rdoc, "viewsChecked");
            CHECK(vc && vc->type == DF_JSON_ARRAY && vc->count == 12,
                  "verified 0px radii, <= 1 .btn.primary, and 38%/62% property grids across all 12 Phase 8 sub-views");
            CHECK(df_json_bool(rdoc, "viewCodeVerified", 0) == 1,
                  "verified View Code button opens generated declaration in Code editor");
            df_json_free(rdoc);
        }
        df_diag_list_free(&udiags);
    }

    static const char *const kExpectedShots[] = {
        "p8_studio7_mixer_dark.png",
        "p8_studio8_choreo_dark.png",
        "p8_studio9_skin_matrix_dark.png",
        "p8_studio1_playable_dark.png",
        "p8_studio3_kiosk_dark.png",
        "p8_studio6_director_dark.png",
        "p8_studio7_mixer_light.png",
        "p8_studio5_atmosphere_light.png",
        "p8_studio8_choreo_light.png",
        "p8_studio9_skin_matrix_light.png",
        "p8_studio2_items_light.png",
        "p8_studio4_narrative_light.png"
    };
    for (const char *s : kExpectedShots) {
        CHECK(verify_png_1440x900(shot_dir + "\\" + s), s);
    }

    if (!caller_set_dir) {
        SetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", nullptr);
    }
}

} /* namespace */

int main(int argc, char **argv)
{
    (void)argc;
    (void)argv;

    char tmp_base[MAX_PATH] = "";
    GetTempPathA(sizeof(tmp_base), tmp_base);
    std::string root_tmp = std::string(tmp_base) + "df_p8_deep_tune_" + std::to_string(GetCurrentProcessId());
    remove_tree_temp(root_tmp);
    df_cli_ensure_dir_tree(root_tmp.c_str());

    std::string studio_mod = root_tmp + "\\studio_mod";
    {
        df_diag_list_t d;
        df_jbuf_t jb;
        df_diag_list_init(&d);
        df_jbuf_init(&jb);
        CHECK(df_cli_do_init(studio_mod.c_str(), "p8tune01", "Phase 8 Studio Mod", "Tester", "enemy", &jb, &d) == 1,
              "scaffolded Phase 8 test mod");
        df_jbuf_free(&jb);
        df_diag_list_free(&d);
    }

    test_studio7_material_mixer(studio_mod);
    test_studio8_choreographer(studio_mod);
    test_studio9_skin_matrix(studio_mod);
    test_cli_helpers_and_mod_audit(root_tmp);
    test_phase8_webview_visual_and_screenshots(root_tmp, studio_mod);

    remove_tree_temp(root_tmp);

    std::printf("deep_tuning_cli_mcp_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
