/* wb_material_fx_test.cpp -- End-to-end verification for Material/Shader/VT & FX/Vector-Field Workbenches.
 * Owned by p3-wb-material-fx. Pure 7-bit ASCII.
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

#include "workbenches/df_workbenches.h"
#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "cook/df_cook.h"
#include "cook/image/df_image_ext.h"
#include "audit/df_audit.h"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace {

int g_checks = 0;
int g_failures = 0;

#define CHECK(cond, msg)                                                                   \
    do {                                                                                   \
        ++g_checks;                                                                        \
        if (!(cond)) {                                                                     \
            ++g_failures;                                                                  \
            std::fprintf(stderr, "[FAIL] line %d: %s\n", __LINE__, (msg));                 \
        }                                                                                  \
    } while (0)

std::string read_text(const std::string &path)
{
    FILE *f = std::fopen(path.c_str(), "rb");
    if (!f) return "";
    std::fseek(f, 0, SEEK_END);
    long sz = std::ftell(f);
    if (sz < 0) { std::fclose(f); return ""; }
    std::fseek(f, 0, SEEK_SET);
    std::string out(static_cast<size_t>(sz), '\0');
    if (sz > 0) std::fread(&out[0], 1, static_cast<size_t>(sz), f);
    std::fclose(f);
    return out;
}

bool read_bytes(const std::string &path, std::vector<uint8_t> &out)
{
    out.clear();
    FILE *f = std::fopen(path.c_str(), "rb");
    if (!f) return false;
    std::fseek(f, 0, SEEK_END);
    long sz = std::ftell(f);
    if (sz < 0) { std::fclose(f); return false; }
    std::fseek(f, 0, SEEK_SET);
    out.resize(static_cast<size_t>(sz));
    if (sz > 0 && std::fread(out.data(), 1, static_cast<size_t>(sz), f) != static_cast<size_t>(sz)) {
        std::fclose(f);
        return false;
    }
    std::fclose(f);
    return true;
}

/* Write uncompressed 32-bit BGRA top-left origin TGA so .tga cooking is tested alongside .png. */
bool write_tga_rgba8(const std::string &path, const uint8_t *rgba, uint32_t w, uint32_t h)
{
    FILE *f = std::fopen(path.c_str(), "wb");
    if (!f) return false;
    uint8_t hdr[18] = {};
    hdr[2] = 2; /* uncompressed true-color */
    hdr[12] = static_cast<uint8_t>(w & 0xFFu);
    hdr[13] = static_cast<uint8_t>((w >> 8) & 0xFFu);
    hdr[14] = static_cast<uint8_t>(h & 0xFFu);
    hdr[15] = static_cast<uint8_t>((h >> 8) & 0xFFu);
    hdr[16] = 32;   /* 32 bpp */
    hdr[17] = 0x28; /* top-left origin + 8 alpha bits */
    if (std::fwrite(hdr, 1, sizeof(hdr), f) != sizeof(hdr)) {
        std::fclose(f);
        return false;
    }
    std::vector<uint8_t> bgra(static_cast<size_t>(w) * h * 4u);
    for (size_t i = 0; i < static_cast<size_t>(w) * h; ++i) {
        bgra[i * 4u + 0u] = rgba[i * 4u + 2u];
        bgra[i * 4u + 1u] = rgba[i * 4u + 1u];
        bgra[i * 4u + 2u] = rgba[i * 4u + 0u];
        bgra[i * 4u + 3u] = rgba[i * 4u + 3u];
    }
    bool ok = (std::fwrite(bgra.data(), 1, bgra.size(), f) == bgra.size());
    std::fclose(f);
    return ok;
}

std::string json_escape_path(const std::string &p)
{
    std::string r;
    for (char c : p) {
        if (c == '\\') r += "\\\\";
        else if (c == '"') r += "\\\"";
        else r.push_back(c);
    }
    return r;
}

void remove_tree_recursive(const std::string &dir)
{
    std::string pat = dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            std::string sub = dir + "\\" + fd.cFileName;
            if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
                remove_tree_recursive(sub);
            } else {
                SetFileAttributesA(sub.c_str(), FILE_ATTRIBUTE_NORMAL);
                DeleteFileA(sub.c_str());
            }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir.c_str());
}

bool decode_bimage_mip0(const std::string &bimage_path, std::vector<uint8_t> &out_rgba,
                        uint32_t &out_w, uint32_t &out_h)
{
    std::vector<uint8_t> raw;
    if (!read_bytes(bimage_path, raw)) return false;
    df_diag_list_t diags{};
    df_diag_list_init(&diags);
    df_bimage_file_t bf{};
    if (!df_bimage_parse(raw.data(), raw.size(), &bf, &diags)) {
        df_diag_list_free(&diags);
        return false;
    }
    uint8_t *decoded = nullptr;
    uint32_t mw = 0, mh = 0;
    int ok = df_bimage_decode_mip_rgba8(&bf, 0, &decoded, &mw, &mh, &diags);
    if (ok && decoded && mw > 0 && mh > 0) {
        out_w = mw;
        out_h = mh;
        out_rgba.assign(decoded, decoded + static_cast<size_t>(mw) * mh * 4u);
    }
    std::free(decoded);
    df_bimage_free(&bf);
    df_diag_list_free(&diags);
    return ok != 0;
}

std::string call_wb(df_core_ctx_t *core, df_coedit_bus_t *bus, const std::string &mod_dir,
                    const char *wb_id, const char *action, const std::string &params_json,
                    int *out_rc = nullptr)
{
    df_diag_list_t diags{};
    df_diag_list_init(&diags);
    char *res_json = nullptr;
    int rc = df_wb_material_fx_dispatch(core, bus, mod_dir.c_str(), wb_id, action,
                                        params_json.c_str(), &res_json, &diags);
    if (out_rc) *out_rc = rc;
    if (!rc) {
        for (size_t i = 0; i < diags.count; ++i) {
            std::fprintf(stderr, "  diag[%zu] %s: %s\n", i,
                         diags.items[i].code ? diags.items[i].code : "",
                         diags.items[i].message ? diags.items[i].message : "");
        }
    }
    std::string out = res_json ? std::string(res_json) : "";
    std::free(res_json);
    df_diag_list_free(&diags);
    return out;
}

} /* namespace */

int main()
{
    char tmp_base[MAX_PATH] = {};
    GetTempPathA(MAX_PATH, tmp_base);
    char root_buf[MAX_PATH] = {};
    std::snprintf(root_buf, sizeof(root_buf), "%sdf_wbmf_test_%lu_%llu",
                  tmp_base, static_cast<unsigned long>(GetCurrentProcessId()),
                  static_cast<unsigned long long>(GetTickCount64()));
    std::string test_root(root_buf);
    std::string src_dir = test_root + "\\sources";
    std::string mod_dir = test_root + "\\mod_proj";
    CreateDirectoryA(test_root.c_str(), nullptr);
    CreateDirectoryA(src_dir.c_str(), nullptr);

    df_diag_list_t init_diags{};
    df_diag_list_init(&init_diags);
    int init_ok = df_studio_init_project(mod_dir.c_str(), "matfx_mod", "MatFxVerificationMod",
                                         "DoomforgeTest", "blank", &init_diags);
    CHECK(init_ok == 1, "df_studio_init_project initialized mod_proj cleanly");

    df_core_ctx_t core_storage{};
    CHECK(df_core_init(&core_storage, "", test_root.c_str(), &init_diags) == 1, "df_core_init succeeded");
    df_core_ctx_t *core = &core_storage;
    df_coedit_bus_t *bus = df_coedit_server_start(mod_dir.c_str(), nullptr, nullptr, &init_diags);
    CHECK(bus != nullptr, "Started live coedit bus server on mod_proj");
    df_diag_list_free(&init_diags);

    /* Read generated Rule-46 mod salt from list_materials */
    std::string salt = "mod00001";
    {
        std::string lm = call_wb(core, bus, mod_dir, "material", "list_materials", "{}");
        size_t sp = lm.find("\"salt\":\"");
        if (sp != std::string::npos) {
            sp += 8;
            size_t ep = lm.find('"', sp);
            if (ep != std::string::npos) salt = lm.substr(sp, ep - sp);
        }
    }

    /* ---------------------------------------------------------------------
     * Synthesize source .png and .tga PBR, DirectX Normal, Cutout, Cookie
     * --------------------------------------------------------------------- */
    const uint32_t W = 32, H = 32;
    std::vector<uint8_t> pbr_albedo(W * H * 4u);
    std::vector<uint8_t> pbr_mr(W * H * 4u);
    std::vector<uint8_t> dx_normal(W * H * 4u);
    std::vector<uint8_t> cutout_card(W * H * 4u);
    std::vector<uint8_t> light_cookie(W * H * 4u);

    for (uint32_t y = 0; y < H; ++y) {
        for (uint32_t x = 0; x < W; ++x) {
            size_t i = (static_cast<size_t>(y) * W + x) * 4u;
            /* Bright warm gold sRGB base */
            pbr_albedo[i + 0u] = 230;
            pbr_albedo[i + 1u] = 180;
            pbr_albedo[i + 2u] = 90;
            pbr_albedo[i + 3u] = 255;

            /* Left half: dielectric (B=0) & rough (G=200). Right half: pure metal (B=255) & smooth (G=28). */
            bool is_metal = (x >= W / 2u);
            pbr_mr[i + 0u] = 255; /* AO */
            pbr_mr[i + 1u] = is_metal ? 28 : 200;  /* G = Roughness */
            pbr_mr[i + 2u] = is_metal ? 255 : 0;   /* B = Metallic */
            pbr_mr[i + 3u] = 255;

            /* DirectX normal map with strong -Y slope (G = 36 -> Y-flip turns G into ~219) */
            dx_normal[i + 0u] = 128;
            dx_normal[i + 1u] = 36;
            dx_normal[i + 2u] = 240;
            dx_normal[i + 3u] = 255;

            /* Marauder axe-blade style cutout alpha card: 0-alpha outer border, 255-alpha inner diamond/box */
            bool inside_blade = (x >= 8u && x < 24u && y >= 6u && y < 26u);
            cutout_card[i + 0u] = inside_blade ? 245 : 0;
            cutout_card[i + 1u] = inside_blade ? 60 : 0;
            cutout_card[i + 2u] = inside_blade ? 30 : 0;
            cutout_card[i + 3u] = inside_blade ? 255 : 0;

            /* Radial spotlight cookie */
            float dx = (static_cast<float>(x) - 15.5f) / 16.0f;
            float dy = (static_cast<float>(y) - 15.5f) / 16.0f;
            float fall = std::max(0.0f, 1.0f - (dx * dx + dy * dy));
            uint8_t cb = static_cast<uint8_t>(std::lround(fall * 255.0f));
            light_cookie[i + 0u] = cb;
            light_cookie[i + 1u] = cb;
            light_cookie[i + 2u] = cb;
            light_cookie[i + 3u] = 255;
        }
    }

    std::string albedo_png = src_dir + "\\pbr_albedo.png";
    std::string mr_tga = src_dir + "\\pbr_mr.tga";
    std::string normal_png = src_dir + "\\dx_normal.png";
    std::string cutout_png = src_dir + "\\marauder_axe_card.png";
    std::string cookie_png = src_dir + "\\light_cookie.png";

    CHECK(df_image_write_png(albedo_png.c_str(), static_cast<int>(W), static_cast<int>(H), pbr_albedo.data()) == 1, "Wrote pbr_albedo.png");
    CHECK(write_tga_rgba8(mr_tga, pbr_mr.data(), W, H), "Wrote pbr_mr.tga");
    CHECK(df_image_write_png(normal_png.c_str(), static_cast<int>(W), static_cast<int>(H), dx_normal.data()) == 1, "Wrote dx_normal.png");
    CHECK(df_image_write_png(cutout_png.c_str(), static_cast<int>(W), static_cast<int>(H), cutout_card.data()) == 1, "Wrote marauder_axe_card.png");
    CHECK(df_image_write_png(cookie_png.c_str(), static_cast<int>(W), static_cast<int>(H), light_cookie.data()) == 1, "Wrote light_cookie.png");

    /* ---------------------------------------------------------------------
     * 1. Metallic-Roughness PBR -> .bimage + DirectX Normal Y-Flip + Cookie
     * --------------------------------------------------------------------- */
    {
        int rc = 0;
        std::string req =
            "{"
            "\"name\":\"hero_armor\","
            "\"shader_family\":\"layered\","
            "\"albedo_source\":\"" + json_escape_path(albedo_png) + "\","
            "\"metallic_roughness_source\":\"" + json_escape_path(mr_tga) + "\","
            "\"normal_source\":\"" + json_escape_path(normal_png) + "\","
            "\"lightatlas_source\":\"" + json_escape_path(cookie_png) + "\","
            "\"flip_normal_y\":true,"
            "\"wounds\":true"
            "}";
        std::string resp = call_wb(core, bus, mod_dir, "material", "cook_material", req, &rc);
        CHECK(rc == 1 && resp.find("\"ok\":true") != std::string::npos, "Cooked hero_armor layered PBR material");

        /* Decode cooked _d, _s, _g, _n .bimage mips to verify PBR split, roughness->smoothness, and normal Y-flip! */
        std::vector<uint8_t> dec_d, dec_s, dec_g, dec_n;
        uint32_t dw = 0, dh = 0;
        CHECK(decode_bimage_mip0(mod_dir + "\\images\\hero_armor_d.bimage", dec_d, dw, dh) && dw == W,
              "Decoded hero_armor_d.bimage");
        CHECK(decode_bimage_mip0(mod_dir + "\\images\\hero_armor_s.bimage", dec_s, dw, dh) && dw == W,
              "Decoded hero_armor_s.bimage");
        CHECK(decode_bimage_mip0(mod_dir + "\\images\\hero_armor_g.bimage", dec_g, dw, dh) && dw == W,
              "Decoded hero_armor_g.bimage");
        CHECK(decode_bimage_mip0(mod_dir + "\\images\\hero_armor_n.bimage", dec_n, dw, dh) && dw == W,
              "Decoded hero_armor_n.bimage");

        /* Sample dielectric pixel (x=4, y=16) vs metallic pixel (x=28, y=16) */
        size_t idx_diel = (16u * W + 4u) * 4u;
        size_t idx_met = (16u * W + 28u) * 4u;
        CHECK(dec_d[idx_diel] > 180 && dec_d[idx_met] < 35,
              "Metallic-roughness split dampened metal diffuse albedo while keeping dielectric albedo");
        CHECK(dec_s[idx_met] > 150 && dec_s[idx_diel] < 40,
              "Metallic-roughness split routed gold F0 reflectance to metal specular and 0.04 F0 to dielectric");
        CHECK(dec_g[idx_met] > 200 && dec_g[idx_diel] < 80,
              "DF_IMG_ROUGHNESS_TO_SMOOTHNESS inverted roughness into DOOM 2016 smoothness");
        /* bcn_decode_bc5 outputs BC5 channel 0 (normal X) in RGB and channel 1 (normal Y) in A. */
        CHECK(dec_n[idx_diel + 3u] > 185,
              "flip_normal_y inverted DirectX normal Y channel (BC5 chan1) from 36 to >185");

        /* Also cook unflipped normal + multi-layer layered blend material and compare BC5 chan1 */
        int nrc = 0;
        std::string multi_req =
            "{"
            "\"name\":\"multi_layer_rock\","
            "\"shader_family\":\"layered\","
            "\"albedo_source\":\"" + json_escape_path(albedo_png) + "\","
            "\"normal_source\":\"" + json_escape_path(normal_png) + "\","
            "\"flip_normal_y\":false,"
            "\"layermask_source\":\"" + json_escape_path(cookie_png) + "\","
            "\"layers\":["
            "  {\"albedo_source\":\"" + json_escape_path(albedo_png) + "\","
            "   \"normal_source\":\"" + json_escape_path(normal_png) + "\","
            "   \"roughness_source\":\"" + json_escape_path(cookie_png) + "\"}"
            "]"
            "}";
        std::string mresp = call_wb(core, bus, mod_dir, "material", "cook_material", multi_req, &nrc);
        CHECK(nrc == 1 && mresp.find("\"ok\":true") != std::string::npos,
              "Cooked 4-layer blend material multi_layer_rock with layermask + layer1 PBR maps");
        std::vector<uint8_t> dec_n_unflipped;
        CHECK(decode_bimage_mip0(mod_dir + "\\images\\multi_layer_rock_n.bimage", dec_n_unflipped, dw, dh) &&
              dec_n_unflipped[idx_diel + 3u] < 80,
              "Unflipped normal map retained original -Y slope (<80) vs flipped (>185)");

        /* Verify save_material_recipe + 1-step df_coedit_undo */
        int src_rc = 0;
        call_wb(core, bus, mod_dir, "material", "save_material_recipe",
                "{\"name\":\"temp_saved_mat\",\"shader_family\":\"outside\"}", &src_rc);
        CHECK(src_rc == 1 && !read_text(mod_dir + "\\.studio\\recipes\\materials\\temp_saved_mat.mat.json").empty(),
              "save_material_recipe persisted .studio/recipes/materials/temp_saved_mat.mat.json");
        {
            df_diag_list_t sdiags{};
            df_diag_list_init(&sdiags);
            char rev[512] = {};
            CHECK(df_coedit_undo(bus, mod_dir.c_str(), rev, sizeof(rev), &sdiags) == 1 &&
                  std::strcmp(rev, ".studio/recipes/materials/temp_saved_mat.mat.json") == 0 &&
                  read_text(mod_dir + "\\.studio\\recipes\\materials\\temp_saved_mat.mat.json").empty(),
                  "df_coedit_undo removed newly saved .mat.json recipe in 1 step");
            df_diag_list_free(&sdiags);
        }

        std::string decl_txt = read_text(mod_dir + "\\materials\\hero_armor.decl");
        std::string expected_cookie = "lightprojectmap\t\"mods/" + salt + "/hero_armor_light.tga\"";
        CHECK(decl_txt.find("type\tlayered") != std::string::npos &&
              decl_txt.find(expected_cookie) != std::string::npos,
              "hero_armor.decl emitted type layered + lightprojectmap cookie binding");
    }

    /* ---------------------------------------------------------------------
     * 2. All Remaining 9 Shader (.rp) Families + Zero-color2 Enforcement
     * --------------------------------------------------------------------- */
    {
        /* Test basicemissive with zero color2 [0,0,0,1] -> must enforce non-zero color2! */
        int rc = 0;
        std::string resp_em = call_wb(core, bus, mod_dir, "material", "cook_material",
                                      "{\"name\":\"emissive_core\",\"shader_family\":\"basicemissive\","
                                      "\"color2\":[0,0,0,1]}", &rc);
        CHECK(rc == 1 && resp_em.find("\"color2_enforced\":true") != std::string::npos,
              "basicemissive clamped zero color2 RGB to non-zero HDR color2");
        std::string em_decl = read_text(mod_dir + "\\materials\\emissive_core.decl");
        CHECK(em_decl.find("stageprogram\t\"basicemissive\"") != std::string::npos &&
              em_decl.find("color2\t{ 1.000000, 1.000000, 1.000000, 1.000000 }") != std::string::npos,
              "emissive_core.decl contains non-zero color2");

        static const char *const other_families[] = {
            "skinvmtr", "outside", "particle", "hair", "ribbon", "modelframes", "softsurface", "refraction"
        };
        for (const char *fam : other_families) {
            int frc = 0;
            std::string mname = std::string("fam_") + fam;
            std::string j = "{\"name\":\"" + mname + "\",\"shader_family\":\"" + fam +
                            "\",\"color2\":[2.0,1.2,0.6,1.0]}";
            std::string fresp = call_wb(core, bus, mod_dir, "material", "cook_material", j, &frc);
            CHECK(frc == 1 && fresp.find("\"ok\":true") != std::string::npos,
                  (std::string("Cooked shader family ") + fam).c_str());
        }
    }

    /* ---------------------------------------------------------------------
     * 3. Automatic Cutout Alpha-Card Detection -> alphatest + twosided
     * --------------------------------------------------------------------- */
    {
        int rc = 0;
        std::string req =
            "{"
            "\"name\":\"marauder_axe\","
            "\"shader_family\":\"skinvmtr\","
            "\"albedo_source\":\"" + json_escape_path(cutout_png) + "\""
            "}";
        std::string resp = call_wb(core, bus, mod_dir, "material", "cook_material", req, &rc);
        CHECK(rc == 1 &&
              resp.find("\"cutout_detected\":true") != std::string::npos &&
              resp.find("\"auto_alphatest_applied\":true") != std::string::npos &&
              resp.find("\"alphatest\":true") != std::string::npos &&
              resp.find("\"twosided\":true") != std::string::npos,
              "Cutout alpha card automatically enabled alphatest + twosided");
        std::string axe_decl = read_text(mod_dir + "\\materials\\marauder_axe.decl");
        CHECK(axe_decl.find("alphatest\t0.500000") != std::string::npos &&
              axe_decl.find("twosided") != std::string::npos,
              "marauder_axe.decl emitted alphatest + twosided");
    }

    /* ---------------------------------------------------------------------
     * 4. 1-Click .vmtr + .mega2 HDP Virtual-Texture Family Bake & Bink2 videoMap
     * --------------------------------------------------------------------- */
    {
        int rc = 0;
        std::string vt_req =
            "{"
            "\"name\":\"hell_cliff_vt\","
            "\"shader_family\":\"outside\","
            "\"albedo_source\":\"" + json_escape_path(albedo_png) + "\","
            "\"normal_source\":\"" + json_escape_path(normal_png) + "\","
            "\"metallic_roughness_source\":\"" + json_escape_path(mr_tga) + "\","
            "\"bake_vt\":true"
            "}";
        std::string vt_resp = call_wb(core, bus, mod_dir, "material", "cook_material", vt_req, &rc);
        CHECK(rc == 1 && vt_resp.find("\"vt_baked\":true") != std::string::npos,
              "1-click .vmtr + .mega2 VT family bake succeeded");

        std::string mega_abs = mod_dir + "\\virtual-textures\\hell_cliff_vt_sq1.mega2";
        std::string vmtr_abs = mod_dir + "\\.studio\\sources\\vt\\hell_cliff_vt.vmtr";
        df_vt_mega2_info_t minfo{};
        df_diag_list_t vdiags{};
        df_diag_list_init(&vdiags);
        CHECK(df_mega2_inspect_file(mega_abs.c_str(), &minfo, &vdiags) == 1 &&
              minfo.square == 1u && minfo.page_count > 0 && minfo.cell_count == DF_MEGA2_CELLS,
              "df_mega2_inspect_file verified cooked hell_cliff_vt_sq1.mega2");

        /* Find the coarsest populated level cell (level 11 -> 0,0) and decode its 3 HDP planes! */
        uint8_t *pg = nullptr;
        size_t pg_len = 0;
        CHECK(df_mega2_read_cell_page(mega_abs.c_str(), 11u, 0u, 0u, &pg, &pg_len, &vdiags) == 1 && pg != nullptr,
              "df_mega2_read_cell_page read HDP root page from cooked .mega2");
        if (pg) {
            std::vector<uint8_t> p0(128 * 128 * 4), p1(128 * 128 * 4), p2(128 * 128 * 4);
            CHECK(df_vt_page_decode_planes(pg, pg_len, p0.data(), p1.data(), p2.data(), &vdiags) == 1,
                  "df_vt_page_decode_planes decoded HDP planes 0..2 from cooked .mega2");
            std::free(pg);
        }
        df_diag_list_free(&vdiags);

        CHECK(!read_text(vmtr_abs).empty(), "Companion .vmtr sidecar written under .studio/sources/vt/");
        std::string vt_decl = read_text(mod_dir + "\\materials\\hell_cliff_vt.decl");
        std::string expected_lp = "landpagefile\t\"mods/" + salt + "/hell_cliff_vt\"";
        CHECK(vt_decl.find(expected_lp) != std::string::npos &&
              vt_decl.find("usevirtualmapping\t1.000000") != std::string::npos,
              "hell_cliff_vt.decl bound landpagefile and usevirtualmapping");

        /* Bink2 videoMap stage emission + inspect_material round-trip */
        int vrc = 0;
        std::string vid_resp = call_wb(core, bus, mod_dir, "material", "cook_material",
            "{\"name\":\"uac_screen\",\"shader_family\":\"basicemissive\","
            "\"color2\":[2.0,2.0,2.0,1.0],"
            "\"videomap\":\"video/uac/alert_feed.bk2\",\"video_loop_mode\":\"loop\","
            "\"vectorfield_fga\":\".studio/sources/vectorfields/argent_vortex.fga\"}", &vrc);
        CHECK(vrc == 1 && vid_resp.find("\"has_videomap\":true") != std::string::npos,
              "Cooked uac_screen material with Bink2 videoMap stage");
        std::string vid_decl = read_text(mod_dir + "\\materials\\uac_screen.decl");
        CHECK(vid_decl.find("videoMap\tloop \"video/uac/alert_feed.bk2\"") != std::string::npos,
              "uac_screen.decl emitted Bink2 videoMap loop stage block");

        int irc = 0;
        std::string insp = call_wb(core, bus, mod_dir, "material", "inspect_material",
                                   "{\"name\":\"uac_screen\"}", &irc);
        CHECK(irc == 1 &&
              insp.find("\"videomap\":\"video/uac/alert_feed.bk2\"") != std::string::npos &&
              insp.find("\"video_loop_mode\":\"loop\"") != std::string::npos,
              "inspect_material round-tripped Bink2 videoMap and loop mode");

        int lrc = 0;
        std::string list_resp = call_wb(core, bus, mod_dir, "material", "list_materials", "{}", &lrc);
        CHECK(lrc == 1 && list_resp.find("\"hero_armor\"") != std::string::npos &&
              list_resp.find("\"hell_cliff_vt\"") != std::string::npos,
              "list_materials enumerated cooked materials and recipes");
    }

    /* ---------------------------------------------------------------------
     * 5. F-805 3D Vector-Field (.fga) ASCII CSV Generation & Parsing
     * --------------------------------------------------------------------- */
    {
        static const char *const presets[] = {
            "vortex", "curl_turbulence", "radial_burst", "updraft_column", "directional_wind"
        };
        for (const char *pr : presets) {
            int rc = 0;
            std::string fname = std::string("vf_") + pr;
            std::string req =
                "{"
                "\"name\":\"" + fname + "\","
                "\"preset\":\"" + pr + "\","
                "\"resolution\":[8,6,4],"
                "\"bounds_min\":[-128,-128,-64],"
                "\"bounds_max\":[128,128,192],"
                "\"intensity\":150.0,"
                "\"frequency\":1.5"
                "}";
            std::string resp = call_wb(core, bus, mod_dir, "fx", "cook_vectorfield_fga", req, &rc);
            CHECK(rc == 1 && resp.find("\"vector_count\":192") != std::string::npos,
                  (std::string("Generated F-805 .fga vector field for preset ") + pr).c_str());

            std::string fga_txt = read_text(mod_dir + "\\.studio\\sources\\vectorfields\\" + fname + ".fga");
            CHECK(fga_txt.find("8,6,4,\n-128.000000,-128.000000,-64.000000,\n128.000000,128.000000,192.000000,\n") == 0,
                  (std::string("Verified exact F-805 3-line trailing-comma CSV header for ") + pr).c_str());

            int irc = 0;
            std::string iresp = call_wb(core, bus, mod_dir, "fx", "inspect_vectorfield_fga",
                                        "{\"name\":\"" + fname + "\"}", &irc);
            CHECK(irc == 1 && iresp.find("\"vector_count\":192") != std::string::npos &&
                  iresp.find("\"max_magnitude\":0") == std::string::npos,
                  (std::string("inspect_vectorfield_fga parsed non-zero vectors for ") + pr).c_str());
        }
    }

    /* ---------------------------------------------------------------------
     * 6. Multi-Stage FX & Particle Composer + FX_RENDERPARM color2 Curve
     * --------------------------------------------------------------------- */
    {
        int rc = 0;
        std::string fx_req =
            "{"
            "\"name\":\"argent_discharge\","
            "\"emit_particle_decl\":true,"
            "\"vectorfield_fga\":\".studio/sources/vectorfields/vf_vortex.fga\","
            "\"particle_system\":{"
            "  \"particle_name\":\"argent_discharge\","
            "  \"material\":\"fam_particle\","
            "  \"count\":48,"
            "  \"lifetime\":1.4,"
            "  \"speed\":85.0,"
            "  \"gravity\":20.0,"
            "  \"vectorfield_fga\":\".studio/sources/vectorfields/vf_vortex.fga\""
            "},"
            "\"stages\":["
            "  {\"type\":\"FX_PARTICLE\",\"particle\":\"argent_discharge\",\"duration\":1.5},"
            "  {\"type\":\"FX_RENDERPARM\",\"parm\":\"color2\",\"force_when_stopped\":true,"
            "   \"keyframes\":["
            "     {\"time\":0.0,\"duration\":0.15,\"fade_in\":0.03,\"color2\":[8.5,3.2,0.6,1.0]},"
            "     {\"time\":0.15,\"duration\":0.30,\"fade_out\":0.15,\"color2\":[3.0,1.1,0.2,1.0]},"
            "     {\"time\":0.45,\"duration\":0.20,\"color2\":[0.4,0.1,0.05,1.0]}"
            "   ]},"
            "  {\"type\":\"FX_LIGHT\",\"intensity\":6.0,\"radius\":[320,320,320],\"duration\":0.6},"
            "  {\"type\":\"FX_SOUND\",\"sound\":\"play_explosion_medium\"},"
            "  {\"type\":\"FX_MODEL\",\"model\":\"models/fx/shockwave_ring.lwo\",\"material\":\"emissive_core\",\"duration\":0.4},"
            "  {\"type\":\"FX_RIBBON\",\"ribbon\":\"ribbons/plasma_trail\",\"duration\":0.8},"
            "  {\"type\":\"FX_DECAL\",\"material\":\"textures/decals/scorch/scorch_01\",\"size\":72.0,\"duration\":12.0},"
            "  {\"type\":\"FX_FLARE\",\"flare\":\"flares/argent_glow\",\"duration\":0.5},"
            "  {\"type\":\"FX_HURT_TRIGGER\",\"trigger_def\":\"trigger/hurt/default\",\"damage_decl\":\"damage/hazard/fire\",\"duration\":0.5}"
            "]"
            "}";
        std::string fx_resp = call_wb(core, bus, mod_dir, "fx", "cook_fx", fx_req, &rc);
        CHECK(rc == 1 &&
              fx_resp.find("\"event_count\":11") != std::string::npos &&
              fx_resp.find("\"has_color2_driver\":true") != std::string::npos &&
              fx_resp.find("\"has_particle_decl\":true") != std::string::npos,
              "Cooked multi-stage argent_discharge FX (all 9 stage types + 3-keyframe color2 curve + particle decl)");

        std::string fx_decl = read_text(mod_dir + "\\effects\\argent_discharge.decl");
        CHECK(fx_decl.find("num = 11;") != std::string::npos &&
              fx_decl.find("\"FX_RENDERPARM\"") != std::string::npos &&
              fx_decl.find("declRenderParm = \"color2\";") != std::string::npos &&
              fx_decl.find("\"FX_HURT_TRIGGER\"") != std::string::npos,
              "effects/argent_discharge.decl emitted all 11 expanded events with matching num = 11");

        std::string prt_decl = read_text(mod_dir + "\\particles\\argent_discharge.decl");
        std::string expected_prt_mat = "material = \"mods/" + salt + "/fam_particle\";";
        CHECK(prt_decl.find("vectorFieldGPU = {") != std::string::npos &&
              prt_decl.find(expected_prt_mat) != std::string::npos,
              "particles/argent_discharge.decl bound mod particle material and vectorFieldGPU block");

        int irc = 0;
        std::string insp = call_wb(core, bus, mod_dir, "fx", "inspect_fx",
                                   "{\"name\":\"argent_discharge\"}", &irc);
        CHECK(irc == 1 && insp.find("\"stage_count\":11") != std::string::npos &&
              insp.find("\"has_color2_driver\":true") != std::string::npos,
              "inspect_fx reported 11 stages and active color2 driver");

        int lrc = 0;
        std::string lresp = call_wb(core, bus, mod_dir, "fx", "list_fx", "{}", &lrc);
        CHECK(lrc == 1 && lresp.find("\"argent_discharge\"") != std::string::npos &&
              lresp.find("\"vf_vortex\"") != std::string::npos,
              "list_fx enumerated effects, particles, and .fga vector fields");

        /* Test FX_RENDERPARM zero-color2 curve clamping + save_fx_recipe undo */
        int zrc = 0;
        std::string zresp = call_wb(core, bus, mod_dir, "fx", "cook_fx",
            "{\"name\":\"zero_c2_guard\",\"stages\":["
            "  {\"type\":\"FX_RENDERPARM\",\"parm\":\"color2\","
            "   \"keyframes\":[{\"time\":0.0,\"duration\":0.2,\"color2\":[0,0,0,1]}]}"
            "]}", &zrc);
        CHECK(zrc == 1 && zresp.find("\"color2_enforced\":true") != std::string::npos,
              "cook_fx enforced non-zero peak color2 on all-zero FX_RENDERPARM curve");

        int sfx_rc = 0;
        call_wb(core, bus, mod_dir, "fx", "save_fx_recipe",
                "{\"name\":\"temp_saved_fx\",\"stages\":[{\"type\":\"FX_SOUND\",\"sound\":\"play_explosion_medium\"}]}",
                &sfx_rc);
        CHECK(sfx_rc == 1 && !read_text(mod_dir + "\\.studio\\recipes\\fx\\temp_saved_fx.fx.json").empty(),
              "save_fx_recipe persisted .studio/recipes/fx/temp_saved_fx.fx.json");
        {
            df_diag_list_t sdiags{};
            df_diag_list_init(&sdiags);
            char rev[512] = {};
            CHECK(df_coedit_undo(bus, mod_dir.c_str(), rev, sizeof(rev), &sdiags) == 1 &&
                  std::strcmp(rev, ".studio/recipes/fx/temp_saved_fx.fx.json") == 0,
                  "df_coedit_undo reverted newly saved .fx.json recipe");
            df_diag_list_free(&sdiags);
        }
    }

    /* ---------------------------------------------------------------------
     * 7. 3-Way CST Hand-Edit & // Comment Preservation + df_coedit_undo/redo
     * --------------------------------------------------------------------- */
    {
        /* Hand-edit materials/emissive_core.decl adding a // comment and custom key */
        std::string cur_mat = read_text(mod_dir + "\\materials\\emissive_core.decl");
        size_t open_brace = cur_mat.find('{');
        CHECK(open_brace != std::string::npos, "Located opening brace in emissive_core.decl");
        std::string hand_edited =
            cur_mat.substr(0, open_brace + 1) +
            "\n// Hand-authored rim note: preserve across workbench re-cooks!\n"
            "stagesortadjust\t5" +
            cur_mat.substr(open_brace + 1);

        df_diag_list_t udiags{};
        df_diag_list_init(&udiags);
        CHECK(df_coedit_write_transactional(bus, mod_dir.c_str(), "materials/emissive_core.decl",
                                            reinterpret_cast<const unsigned char *>(hand_edited.data()),
                                            hand_edited.size(), "human.editor", &udiags) == 1,
              "Recorded hand edit on materials/emissive_core.decl");

        /* Re-cook emissive_core with new HDR color2 [6.0, 2.5, 0.5, 1.0] */
        int rc = 0;
        std::string recook = call_wb(core, bus, mod_dir, "material", "cook_material",
            "{\"name\":\"emissive_core\",\"shader_family\":\"basicemissive\","
            "\"color2\":[6.0,2.5,0.5,1.0]}", &rc);
        CHECK(rc == 1 && recook.find("\"cst_conflicts\":0") != std::string::npos,
              "Re-cooked emissive_core with 0 CST conflicts");

        std::string merged_mat = read_text(mod_dir + "\\materials\\emissive_core.decl");
        CHECK(merged_mat.find("Hand-authored rim note: preserve across workbench re-cooks!") != std::string::npos &&
              merged_mat.find("stagesortadjust\t5") != std::string::npos &&
              merged_mat.find("color2\t{ 6.000000, 2.500000, 0.500000, 1.000000 }") != std::string::npos,
              "3-way CST merge preserved // comment and hand-authored key while updating color2");

        /* 1-keystroke df_coedit_undo reverts materials/emissive_core.decl to hand_edited */
        char reverted_rel[512] = {};
        CHECK(df_coedit_undo(bus, mod_dir.c_str(), reverted_rel, sizeof(reverted_rel), &udiags) == 1 &&
              std::strcmp(reverted_rel, "materials/emissive_core.decl") == 0,
              "df_coedit_undo reverted materials/emissive_core.decl in 1 step");
        std::string after_undo = read_text(mod_dir + "\\materials\\emissive_core.decl");
        CHECK(after_undo == hand_edited,
              "df_coedit_undo restored exact pre-recook hand-edited material text");

        /* df_coedit_redo restores the re-cooked merged decl */
        char redone_rel[512] = {};
        CHECK(df_coedit_redo(bus, mod_dir.c_str(), redone_rel, sizeof(redone_rel), &udiags) == 1 &&
              std::strcmp(redone_rel, "materials/emissive_core.decl") == 0,
              "df_coedit_redo re-applied re-cooked material decl");
        CHECK(read_text(mod_dir + "\\materials\\emissive_core.decl") == merged_mat,
              "df_coedit_redo restored exact merged material text");

        /* Also test 3-way CST comment preservation + undo on effects/argent_discharge.decl */
        std::string cur_fx = read_text(mod_dir + "\\effects\\argent_discharge.decl");
        size_t fx_brace = cur_fx.find('{');
        std::string hand_fx =
            cur_fx.substr(0, fx_brace + 1) +
            "\n\t// Hand-authored FX note: keep timeline marker!" +
            cur_fx.substr(fx_brace + 1);
        CHECK(df_coedit_write_transactional(bus, mod_dir.c_str(), "effects/argent_discharge.decl",
                                            reinterpret_cast<const unsigned char *>(hand_fx.data()),
                                            hand_fx.size(), "human.editor", &udiags) == 1,
              "Recorded hand edit on effects/argent_discharge.decl");

        int fx_rc = 0;
        call_wb(core, bus, mod_dir, "fx", "cook_fx", "{\"name\":\"argent_discharge\"}", &fx_rc);
        CHECK(fx_rc == 1, "Re-cooked argent_discharge from saved FX recipe");
        std::string merged_fx = read_text(mod_dir + "\\effects\\argent_discharge.decl");
        CHECK(merged_fx.find("Hand-authored FX note: keep timeline marker!") != std::string::npos,
              "3-way CST merge preserved // comment in effects/argent_discharge.decl");

        char fx_undo_rel[512] = {};
        CHECK(df_coedit_undo(bus, mod_dir.c_str(), fx_undo_rel, sizeof(fx_undo_rel), &udiags) == 1 &&
              std::strcmp(fx_undo_rel, "effects/argent_discharge.decl") == 0,
              "df_coedit_undo reverted effects/argent_discharge.decl");
        CHECK(df_coedit_redo(bus, mod_dir.c_str(), fx_undo_rel, sizeof(fx_undo_rel), &udiags) == 1,
              "df_coedit_redo restored effects/argent_discharge.decl");
        df_diag_list_free(&udiags);
    }

    /* ---------------------------------------------------------------------
     * 8. Full 7-Layer df_audit_mod Gate (0 Errors!)
     * --------------------------------------------------------------------- */
    {
        df_audit_opts_t opts{};
        opts.check_coop = 1;
        opts.check_all_installed = 0;
        opts.apply_safe_fixes = 0;
        opts.max_layer = 7;
        df_audit_report_t report{};
        df_diag_list_t adiags{};
        df_diag_list_init(&adiags);
        int aok = df_audit_mod(core, mod_dir.c_str(), &opts, &report, &adiags);
        if (adiags.error_count > 0 || !aok) {
            for (size_t i = 0; i < adiags.count; ++i) {
                if (adiags.items[i].severity == DF_SEV_ERROR) {
                    std::fprintf(stderr, "  [AUDIT ERR L%d] %s (%s:%d): %s\n",
                                 adiags.items[i].layer,
                                 adiags.items[i].code ? adiags.items[i].code : "",
                                 adiags.items[i].file ? adiags.items[i].file : "",
                                 adiags.items[i].line,
                                 adiags.items[i].message ? adiags.items[i].message : "");
                }
            }
        }
        CHECK(aok == 1 && report.passed == 1 && adiags.error_count == 0,
              "df_audit_mod passed across all 7 layers with 0 errors on cooked materials, VT, and FX");
        df_diag_list_free(&adiags);
    }

    df_coedit_server_stop(bus);
    df_core_shutdown(core);
    remove_tree_recursive(test_root);

    std::printf("[wb_material_fx_test] %d checks executed, %d failed\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
