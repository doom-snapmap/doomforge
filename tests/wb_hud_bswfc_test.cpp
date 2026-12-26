/* wb_hud_bswfc_test.cpp -- End-to-end verification suite for Phase 4 Lane 3 (`p4-wb-hud-bswfc`):
 *  1. Native .ttf/.otf -> DOOM 2016 retail 13954591 "idf+" Distance-Field Font Baker
 *     (bake_idf_font + inspect_idf_font: 14-byte header, 95 printable ASCII glyph metrics,
 *     'A' width > 0, ' ' xSkip > 0, sorted u32le codepoints, SDF .tga + BIM v7 .bimage)
 *  2. WYSIWYG 16:9 / 16:10 / 21:9 Praetor 3D Visor-Tilt HUD & Reticle Pipeline
 *     (evaluate_hud_layout & cook_hud across 16:9, 16:10, 21:9; 9-anchor viewport containment;
 *     convex 4-corner hud.quad keystone projection; 5-mode telemetry scrubbing; clipping/overlap
 *     hazard oracle; 3-way CST '//' comment preservation; df_coedit_undo; 7-layer df_audit_mod;
 *     2-peer df_sim_mod; df_render_sheet(DF_SHEET_HUD, --assert) on BOTH GPU & WARP!)
 *  3. bswfc (BSW v23 / 0x42535717) Diegetic 3D idGuiEntity Terminal & Arcade GUI Pipeline
 *     (cook_gui_terminal -> df_inspect_bswf_file + df_inspect_swf_bimage_file FMT_DXT5 128-aligned +
 *     decompile_bswf / df_decompile_swf byte-identical round-trip + 3-way CST + df_audit_mod +
 *     2-peer df_sim_mod 0 errors!)
 *  4. WebView2 Frontend wb_hud_bswf.js contract & pure 7-bit ASCII check.
 * Owned by Phase 4 Lane 3 (p4-wb-hud-bswfc). Pure 7-bit ASCII.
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
#include "workbenches/hud_bswf/wbhud_internal.h"
#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "cook/df_cook.h"
#include "cook/image/df_image_ext.h"
#include "cook/swf/df_swf_ext.h"
#include "audit/df_audit.h"
#include "sim/df_sim.h"
#include "render/df_render.h"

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

void remove_tree_recursive(const std::string &dir)
{
    if (dir.empty()) return;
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

void dump_diags(const char *tag, const df_diag_list_t *list)
{
    if (!list) return;
    for (size_t i = 0; i < list->count; ++i) {
        std::fprintf(stderr, "  [%s L%d sev=%d] %s (%s:%d): %s\n",
                     tag,
                     list->items[i].layer,
                     static_cast<int>(list->items[i].severity),
                     list->items[i].code ? list->items[i].code : "?",
                     list->items[i].file ? list->items[i].file : "",
                     list->items[i].line,
                     list->items[i].message ? list->items[i].message : "");
    }
}

bool call_wb_parsed(df_core_ctx_t *core, df_coedit_bus_t *bus, const std::string &mod_dir,
                    const char *wb_id, const char *action, const std::string &params_json,
                    wbhud::JVal &out_val)
{
    df_diag_list_t diags{};
    df_diag_list_init(&diags);
    char *raw = nullptr;
    int rc = df_wb_dispatch(core, bus, mod_dir.c_str(), wb_id, action, params_json.c_str(), &raw, &diags);
    if (!rc) {
        dump_diags(action, &diags);
    }
    bool parsed = false;
    if (rc == 1 && raw) {
        parsed = wbhud::json_parse(raw, out_val);
    }
    std::free(raw);
    df_diag_list_free(&diags);
    return rc == 1 && parsed;
}

std::string json_escape(const std::string &s)
{
    std::string r;
    for (char c : s) {
        if (c == '\\') r += "\\\\";
        else if (c == '"') r += "\\\"";
        else r.push_back(c);
    }
    return r;
}

/* Synthesize a minimal valid TrueType (.ttf) sfnt binary with rectangular glyph contours
 * for ASCII 32..126 ONLY as an emergency fallback if a headless container lacks C:\Windows\Fonts. */
bool emit_minimal_fallback_ttf(const std::string &abs_path)
{
    auto wr16 = [](std::vector<uint8_t> &b, uint16_t v) {
        b.push_back(static_cast<uint8_t>(v >> 8));
        b.push_back(static_cast<uint8_t>(v & 0xFFu));
    };
    auto wrs16 = [&](std::vector<uint8_t> &b, int16_t v) { wr16(b, static_cast<uint16_t>(v)); };
    auto wr32 = [](std::vector<uint8_t> &b, uint32_t v) {
        b.push_back(static_cast<uint8_t>(v >> 24));
        b.push_back(static_cast<uint8_t>((v >> 16) & 0xFFu));
        b.push_back(static_cast<uint8_t>((v >> 8) & 0xFFu));
        b.push_back(static_cast<uint8_t>(v & 0xFFu));
    };

    /* Glyph 0 (.notdef = empty), Glyph 1 (' ' = empty, advance 500), Glyph 2 (printable box, advance 600) */
    std::vector<uint8_t> glyf;
    /* Glyph 0: 0 bytes; Glyph 1: 0 bytes; Glyph 2: 1-contour clockwise rectangle (80,0)->(80,700)->(520,700)->(520,0) */
    size_t g2_off = 0;
    wrs16(glyf, 1);   /* numberOfContours = 1 */
    wrs16(glyf, 80);  /* xMin */
    wrs16(glyf, 0);   /* yMin */
    wrs16(glyf, 520); /* xMax */
    wrs16(glyf, 700); /* yMax */
    wr16(glyf, 3);    /* endPtsOfContours[0] = 3 (4 points) */
    wr16(glyf, 0);    /* instructionLength = 0 */
    /* 4 on-curve flags (bit 0 = 1) */
    for (int i = 0; i < 4; ++i) glyf.push_back(0x01u);
    /* X deltas: +80, +440, +0, -440 (16-bit signed since flag bit 1/4 = 0) */
    wrs16(glyf, 80); wrs16(glyf, 440); wrs16(glyf, 0); wrs16(glyf, -440);
    /* Y deltas: +0, +700, +0, -700 */
    wrs16(glyf, 0); wrs16(glyf, 700); wrs16(glyf, 0); wrs16(glyf, -700);
    if (glyf.size() & 1u) glyf.push_back(0u);
    size_t g2_end = glyf.size();

    std::vector<uint8_t> loca;
    wr32(loca, 0u);
    wr32(loca, 0u);
    wr32(loca, static_cast<uint32_t>(g2_off));
    wr32(loca, static_cast<uint32_t>(g2_end));

    std::vector<uint8_t> head(54, 0u);
    head[1] = 1; /* version 1.0 */
    head[12] = 0x5F; head[13] = 0x0F; head[14] = 0x3C; head[15] = 0xF5; /* magic 0x5F0F3CF5 */
    head[17] = 0x0B;
    head[18] = 0x03; head[19] = 0xE8; /* unitsPerEm = 1000 */
    head[38] = 0x02; head[39] = 0x08; /* xMax = 520 */
    head[40] = 0x02; head[41] = 0xBC; /* yMax = 700 */
    head[51] = 1; /* indexToLocFormat = 1 (long offsets) */

    std::vector<uint8_t> hhea(36, 0u);
    hhea[1] = 1;
    hhea[4] = 0x03; hhea[5] = 0x20;   /* ascent = 800 */
    hhea[6] = 0xFF; hhea[7] = 0x38;   /* descent = -200 */
    hhea[10] = 0x02; hhea[11] = 0x58; /* advanceWidthMax = 600 */
    hhea[35] = 3;                     /* numberOfHMetrics = 3 */

    std::vector<uint8_t> maxp(32, 0u);
    maxp[1] = 1;
    maxp[5] = 3; /* numGlyphs = 3 */
    maxp[7] = 8; /* maxPoints */
    maxp[9] = 2; /* maxContours */

    std::vector<uint8_t> hmtx;
    wr16(hmtx, 500); wrs16(hmtx, 0);
    wr16(hmtx, 500); wrs16(hmtx, 0);
    wr16(hmtx, 600); wrs16(hmtx, 80);

    /* Format 4 cmap: segment 0 [32..32] -> glyph 1, segment 1 [33..126] -> glyph 2 via glyphIdArray */
    std::vector<uint8_t> cmap;
    wr16(cmap, 0); wr16(cmap, 1); /* version 0, 1 table */
    wr16(cmap, 3); wr16(cmap, 1); wr32(cmap, 12u); /* Platform 3 (Windows), Encoding 1 (Unicode BMP) */
    size_t sub_start = cmap.size();
    wr16(cmap, 4); /* format 4 */
    wr16(cmap, 0); /* length placeholder */
    wr16(cmap, 0); /* language */
    wr16(cmap, 6); /* segCountX2 = 3 * 2 */
    wr16(cmap, 4); wr16(cmap, 1); wr16(cmap, 2);
    /* endCode: 32, 126, 0xFFFF */
    wr16(cmap, 32); wr16(cmap, 126); wr16(cmap, 0xFFFFu);
    wr16(cmap, 0); /* reservedPad */
    /* startCode: 32, 33, 0xFFFF */
    wr16(cmap, 32); wr16(cmap, 33); wr16(cmap, 0xFFFFu);
    /* idDelta: -31 (32-31=1), 0 (uses idRangeOffset), 1 */
    wrs16(cmap, -31); wrs16(cmap, 0); wrs16(cmap, 1);
    /* idRangeOffset: 0, 4 (points right after idRangeOffset[2] into glyphIdArray), 0 */
    wr16(cmap, 0); wr16(cmap, 4); wr16(cmap, 0);
    for (int cp = 33; cp <= 126; ++cp) wr16(cmap, 2); /* all printable chars map to glyph 2 */
    uint16_t sub_len = static_cast<uint16_t>(cmap.size() - sub_start);
    cmap[sub_start + 2] = static_cast<uint8_t>(sub_len >> 8);
    cmap[sub_start + 3] = static_cast<uint8_t>(sub_len & 0xFFu);

    struct Tbl { const char *tag; const std::vector<uint8_t> *data; };
    const Tbl tbls[7] = {
        { "cmap", &cmap }, { "glyf", &glyf }, { "head", &head },
        { "hhea", &hhea }, { "hmtx", &hmtx }, { "loca", &loca }, { "maxp", &maxp }
    };

    std::vector<uint8_t> out;
    wr32(out, 0x00010000u);
    wr16(out, 7); wr16(out, 64); wr16(out, 2); wr16(out, 48);
    uint32_t cur_off = 12u + 7u * 16u;
    for (const auto &t : tbls) {
        out.insert(out.end(), t.tag, t.tag + 4);
        wr32(out, 0u);
        wr32(out, cur_off);
        wr32(out, static_cast<uint32_t>(t.data->size()));
        cur_off += static_cast<uint32_t>((t.data->size() + 3u) & ~3u);
    }
    for (const auto &t : tbls) {
        out.insert(out.end(), t.data->begin(), t.data->end());
        while ((out.size() & 3u) != 0u) out.push_back(0u);
    }
    return wbhud::write_raw_bytes_abs(abs_path, out.data(), out.size());
}

std::string resolve_test_ttf_path(const std::string &scratch_dir)
{
    static const char *const kWinFonts[] = {
        "C:\\Windows\\Fonts\\arial.ttf",
        "C:\\Windows\\Fonts\\consola.ttf",
        "C:\\Windows\\Fonts\\segoeui.ttf",
        "C:\\Windows\\Fonts\\tahoma.ttf"
    };
    for (const char *p : kWinFonts) {
        if (wbhud::file_exists_abs(p)) return std::string(p);
    }
    std::string fb = scratch_dir + "\\fallback_ascii.ttf";
    emit_minimal_fallback_ttf(fb);
    return fb;
}

} /* namespace */

int main()
{
    char tmp_base[MAX_PATH] = {};
    GetTempPathA(MAX_PATH, tmp_base);
    char root_buf[MAX_PATH] = {};
    std::snprintf(root_buf, sizeof(root_buf), "%sdf_wbhud_test_%lu_%llu",
                  tmp_base, static_cast<unsigned long>(GetCurrentProcessId()),
                  static_cast<unsigned long long>(GetTickCount64()));
    std::string test_root(root_buf);
    std::string scratch_dir = test_root + "\\scratch";
    std::string hud_mod_dir = test_root + "\\hud_mod";
    std::string gui_mod_dir = test_root + "\\gui_mod";
    remove_tree_recursive(test_root);
    CreateDirectoryA(test_root.c_str(), nullptr);
    CreateDirectoryA(scratch_dir.c_str(), nullptr);

    df_core_ctx_t core{};
    df_diag_list_t init_diags{};
    df_diag_list_init(&init_diags);
    CHECK(df_core_init(&core, nullptr, nullptr, &init_diags) == 1, "df_core_init succeeded");
    df_diag_list_free(&init_diags);

    /* =========================================================================
     * TEST 1: stb_truetype DOOM 2016 "idf+" Distance-Field Font Baker & Inspector
     * ========================================================================= */
    {
        std::string ttf_path = resolve_test_ttf_path(scratch_dir);
        CHECK(wbhud::file_exists_abs(ttf_path), "Test 1: resolved valid TrueType font file on disk");

        std::string bake_req =
            "{\"ttf_path\":\"" + json_escape(ttf_path) + "\","
            "\"name\":\"uac_visor_sans\","
            "\"point_size\":48,"
            "\"padding\":4,"
            "\"range_start\":32,"
            "\"range_end\":126}";

        wbhud::JVal bake_res;
        CHECK(call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "bake_idf_font", bake_req, bake_res),
              "Test 1: bake_idf_font succeeded");
        CHECK(bake_res.str_or("magic") == "idf+" && bake_res.int_or("header_bytes") == 14 &&
              bake_res.int_or("glyph_count") == 95 && bake_res.int_or("point_size") == 48,
              "Test 1: bake_idf_font returned exact 14-byte idf+ metadata for 95 ASCII glyphs");

        int64_t aw = bake_res.int_or("atlas_width");
        int64_t ah = bake_res.int_or("atlas_height");
        CHECK(aw >= 64 && (aw & (aw - 1)) == 0 && ah >= 64 && (ah & (ah - 1)) == 0,
              "Test 1: SDF distance-field atlas dimensions are exact powers of two");

        /* Verify raw 14-byte DOOM 2016 13954591 "idf+" binary header directly on disk */
        std::vector<uint8_t> raw_dat;
        CHECK(wbhud::read_file_bytes_rel(hud_mod_dir.c_str(), "fonts/uac_visor_sans/48.dat", raw_dat),
              "Test 1: fonts/uac_visor_sans/48.dat written to disk");
        CHECK(raw_dat.size() == 14u + 95u * 14u,
              "Test 1: idf+ binary byte length == 14 + 95 * (10 + 4) == 1344 bytes");
        CHECK(raw_dat.size() >= 14u &&
              raw_dat[0] == 'i' && raw_dat[1] == 'd' && raw_dat[2] == 'f' && raw_dat[3] == '+' &&
              raw_dat[4] == 0x00u && raw_dat[5] == 48u &&
              raw_dat[10] == 0x00u && raw_dat[11] == 0x00u &&
              raw_dat[12] == 0x00u && raw_dat[13] == 95u,
              "Test 1: 14-byte big-endian idf+ header matches retail 13954591 VK 0x1417c42e0 layout");

        /* Verify cooked SDF .tga and BIM v7 FMT_DXT5 .bimage */
        std::vector<uint8_t> raw_tga, raw_bim;
        uint32_t tga_w = 0, tga_h = 0;
        CHECK(wbhud::read_file_bytes_rel(hud_mod_dir.c_str(), "fonts/uac_visor_sans/48_df.tga", raw_tga) &&
              wbhud::inspect_tga_dimensions(raw_tga.data(), raw_tga.size(), tga_w, tga_h) &&
              tga_w == static_cast<uint32_t>(aw) && tga_h == static_cast<uint32_t>(ah),
              "Test 1: fonts/uac_visor_sans/48_df.tga has valid TGA header and PoT dimensions");

        CHECK(wbhud::read_file_bytes_rel(hud_mod_dir.c_str(), "fonts/uac_visor_sans/48_df.bimage", raw_bim),
              "Test 1: fonts/uac_visor_sans/48_df.bimage written to disk");
        {
            df_bimage_file_t bf{};
            df_diag_list_t bdiags{};
            df_diag_list_init(&bdiags);
            CHECK(df_bimage_parse(raw_bim.data(), raw_bim.size(), &bf, &bdiags) == 1 &&
                  bf.width == static_cast<uint32_t>(aw) && bf.height == static_cast<uint32_t>(ah) &&
                  bf.fmt_block[0] == DF_BIM_FMT_DXT5,
                  "Test 1: cooked SDF .bimage is valid BIM v7 FMT_DXT5 (11)");
            df_bimage_free(&bf);
            df_diag_list_free(&bdiags);
        }

        /* Run inspect_idf_font and check 'A' (65) and ' ' (32) glyph metrics & sorted u32le table */
        wbhud::JVal insp_res;
        CHECK(call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "inspect_idf_font",
                             "{\"idf_path\":\"fonts/uac_visor_sans/48.dat\"}", insp_res),
              "Test 1: inspect_idf_font parsed and validated 48.dat cleanly");
        CHECK(insp_res.bool_or("is_idf_plus") && insp_res.bool_or("sorted_ok") &&
              insp_res.bool_or("uv_bounds_ok") && insp_res.bool_or("has_tga") && insp_res.bool_or("has_bimage"),
              "Test 1: inspect_idf_font verified sorted u32le codepoints, atlas UVs, .tga, and .bimage");

        const wbhud::JVal *glyphs = insp_res.get("glyphs");
        CHECK(glyphs && glyphs->is_arr() && glyphs->arr.size() == 95u,
              "Test 1: inspect_idf_font returned all 95 printable ASCII glyph records");
        if (glyphs && glyphs->is_arr() && glyphs->arr.size() == 95u) {
            const wbhud::JVal &g_space = glyphs->arr[0];  /* codepoint 32 = ' ' */
            const wbhud::JVal &g_A     = glyphs->arr[33]; /* codepoint 65 = 'A' */
            CHECK(g_space.int_or("codepoint") == 32 && g_space.int_or("x_skip") > 0,
                  "Test 1: ASCII space ' ' (32) has positive xSkip advance");
            CHECK(g_A.int_or("codepoint") == 65 && g_A.int_or("width") > 0 &&
                  g_A.int_or("height") > 0 && g_A.int_or("x_skip") > 0 && g_A.int_or("top") > 0,
                  "Test 1: ASCII 'A' (65) has width > 0, height > 0, top > 0, and xSkip > 0");

            bool strictly_sorted = true;
            for (size_t i = 1; i < glyphs->arr.size(); ++i) {
                if (glyphs->arr[i].int_or("codepoint") <= glyphs->arr[i - 1].int_or("codepoint")) {
                    strictly_sorted = false;
                    break;
                }
            }
            CHECK(strictly_sorted, "Test 1: all 95 u32le character codes are strictly sorted ascending");
        }

        /* Also test extra Unicode codepoints + list_idf_fonts */
        {
            wbhud::JVal ext_res, list_f;
            std::string ext_req =
                "{\"ttf_path\":\"" + json_escape(ttf_path) + "\","
                "\"name\":\"uac_visor_ext\","
                "\"point_size\":32,"
                "\"extra_codepoints\":[160,176,215]}";
            CHECK(call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "bake_idf_font", ext_req, ext_res) &&
                  ext_res.int_or("glyph_count") == 98,
                  "Test 1: bake_idf_font supports configurable extra Unicode codepoints (95 + 3 == 98 sorted glyphs)");
            CHECK(call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "list_idf_fonts", "{}", list_f) &&
                  list_f.int_or("count") >= 2,
                  "Test 1: list_idf_fonts enumerates baked idf+ font families");
        }

        /* Negative check: corrupt codepoint sort order in a scratch copy and verify inspect_idf_font rejects it */
        std::vector<uint8_t> bad_idf = raw_dat;
        size_t cp_off = 14u + 95u * 10u;
        /* Swap codepoints[0] (32) and codepoints[1] (33) so codepoints are unsorted */
        for (size_t b = 0; b < 4u; ++b) std::swap(bad_idf[cp_off + b], bad_idf[cp_off + 4u + b]);
        std::string bad_idf_path = scratch_dir + "\\unsorted_corrupt.dat";
        wbhud::write_raw_bytes_abs(bad_idf_path, bad_idf.data(), bad_idf.size());
        df_diag_list_t neg_diags{};
        df_diag_list_init(&neg_diags);
        char *neg_raw = nullptr;
        int neg_rc = df_wb_dispatch(&core, nullptr, hud_mod_dir.c_str(), "hud", "inspect_idf_font",
                                    ("{\"idf_path\":\"" + json_escape(bad_idf_path) + "\"}").c_str(),
                                    &neg_raw, &neg_diags);
        std::free(neg_raw);
        CHECK(neg_rc == 0 && neg_diags.error_count > 0,
              "Test 1: inspect_idf_font deterministically rejects unsorted u32le codepoint table");
        df_diag_list_free(&neg_diags);
    }

    /* =========================================================================
     * TEST 2: WYSIWYG 16:9 / 16:10 / 21:9 Visor HUD, 9-Anchor Safe Zones,
     *         Praetor 4-Corner Tilt, 5-Mode Telemetry, 3-Way CST, Undo, Audit,
     *         2-Peer Co-op Sim, and GPU + WARP DF_SHEET_HUD --assert!
     * ========================================================================= */
    {
        /* Evaluate default 9-anchor Praetor Visor HUD across 16:9, 16:10, and 21:9 */
        wbhud::JVal eval_res;
        CHECK(call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "evaluate_hud_layout",
                             "{\"name\":\"slayer_visor\",\"visor_yaw_deg\":12.0,\"visor_curvature\":0.06}", eval_res),
              "Test 2: evaluate_hud_layout succeeded across 16:9, 16:10, and 21:9");
        CHECK(eval_res.bool_or("all_in_bounds") && eval_res.bool_or("all_convex") &&
              !eval_res.bool_or("has_overlaps") && eval_res.int_or("clipping_hazard_count") == 0,
              "Test 2: all 9-anchor widgets stay 100% inside viewport bounds with convex quads and 0 overlaps");

        const wbhud::JVal *aspects = eval_res.get("aspects");
        static const char *const kAspectKeys[3] = { "16:9", "16:10", "21:9" };
        static const int kExpW[3] = { 1920, 1920, 2560 };
        static const int kExpH[3] = { 1080, 1200, 1080 };
        for (int ai = 0; ai < 3; ++ai) {
            const wbhud::JVal *asp = aspects ? aspects->get(kAspectKeys[ai]) : nullptr;
            CHECK(asp && asp->int_or("width") == kExpW[ai] && asp->int_or("height") == kExpH[ai] &&
                  asp->bool_or("all_in_bounds") && asp->bool_or("all_convex") && asp->int_or("hazard_count") == 0,
                  "Test 2: aspect viewport dimensions, containment, and quad convexity verified");

            const wbhud::JVal *ws = asp ? asp->get("widgets") : nullptr;
            CHECK(ws && ws->is_arr() && ws->arr.size() == 9u,
                  "Test 2: all 9 safe-zone anchors evaluated in aspect layout");

            if (ai == 2 && ws && ws->is_arr() && ws->arr.size() == 9u) {
                /* Verify 21:9 ultrawide containment & genuine Praetor 3D keystone tilt on bottom_left vitals */
                const wbhud::JVal &vitals = ws->arr[6];
                const wbhud::JVal *qpx = vitals.get("quad_px");
                CHECK(qpx && qpx->is_arr() && qpx->arr.size() == 4u, "Test 2: 21:9 widget has 4-corner quad_px");
                if (qpx && qpx->is_arr() && qpx->arr.size() == 4u) {
                    double y0 = qpx->arr[0].arr[1].num;
                    double y1 = qpx->arr[1].arr[1].num;
                    CHECK(std::fabs(y1 - y0) > 0.25,
                          "Test 2: Praetor 3D visor-tilt produces genuine perspective keystone warp on peripheral hud.quad");
                    bool uw_inside = true;
                    for (int c = 0; c < 4; ++c) {
                        double x = qpx->arr[c].arr[0].num;
                        double y = qpx->arr[c].arr[1].num;
                        if (x < 0.0 || x > 2560.0 || y < 0.0 || y > 1080.0) uw_inside = false;
                    }
                    CHECK(uw_inside, "Test 2: 21:9 ultrawide 4-corner hud.quad stays 100% inside 2560x1080 viewport");
                }
            }
        }

        /* Exercise all 5 Telemetry State Scrubbing modes */
        static const char *const kModes[5] = {
            "combat_nominal", "low_health_critical", "glory_kill_ready",
            "chainsaw_low_fuel", "coop_teammate_downed"
        };
        for (int mi = 0; mi < 5; ++mi) {
            wbhud::JVal mres;
            std::string mreq = std::string("{\"name\":\"slayer_visor\",\"telemetry_mode\":\"") + kModes[mi] + "\"}";
            CHECK(call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "evaluate_hud_layout", mreq, mres) &&
                  mres.str_or("telemetry_mode") == kModes[mi],
                  "Test 2: telemetry scrubber evaluated state cleanly");
        }

        /* Verify clipping & overlap hazard detection when widgets intentionally overflow or collide */
        wbhud::JVal haz_res;
        const char *haz_req =
            "{\"name\":\"hazard_probe\",\"widgets\":["
            "{\"id\":\"offscreen_panel\",\"anchor\":\"top_right\",\"offset_x\":600,\"offset_y\":0,\"w\":300,\"h\":80,\"layer\":0},"
            "{\"id\":\"overlap_a\",\"anchor\":\"center\",\"offset_x\":0,\"offset_y\":0,\"w\":200,\"h\":100,\"layer\":0},"
            "{\"id\":\"overlap_b\",\"anchor\":\"center\",\"offset_x\":20,\"offset_y\":10,\"w\":200,\"h\":100,\"layer\":0}"
            "]}";
        CHECK(call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "evaluate_hud_layout", haz_req, haz_res) &&
              !haz_res.bool_or("all_in_bounds") && haz_res.bool_or("has_overlaps") &&
              haz_res.int_or("clipping_hazard_count") >= 6,
              "Test 2: evaluate_hud_layout flags off-screen clipping and widget overlaps across all 3 aspect ratios");

        /* Cook HUD via cook_hud, then test 3-way CST '//' comment preservation & Ctrl+Z df_coedit_undo! */
        wbhud::JVal cook1;
        CHECK(call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "cook_hud",
                             "{\"name\":\"slayer_visor\",\"title\":\"Praetor Tactical MK-I\",\"reticle_style\":\"tactical_cross\"}",
                             cook1),
              "Test 2: initial cook_hud succeeded");
        CHECK(wbhud::file_exists_rel(hud_mod_dir.c_str(), ".studio/recipes/huds/slayer_visor.hud.json") &&
              wbhud::file_exists_rel(hud_mod_dir.c_str(), "player/huds/slayer_visor.decl") &&
              wbhud::file_exists_rel(hud_mod_dir.c_str(), "scripts/hud_slayer_visor.lua") &&
              wbhud::file_exists_rel(hud_mod_dir.c_str(), "movies/slayer_visor_hud.bswf") &&
              wbhud::file_exists_rel(hud_mod_dir.c_str(), "movies/slayer_visor_hud.bimage"),
              "Test 2: cook_hud emitted recipe, player/huds decl, api=1 Lua script, and BSW v23 .bswf + .bimage");

        /* Inject hand-authored '//' comment + custom description into player/huds/slayer_visor.decl */
        const std::string hand_edited_hud =
            "// Hand-authored Praetor visor calibration comment preserved across re-cooks\n"
            "{\n"
            "\ttype hud\n"
            "\tname \"Praetor Tactical MK-I\"\n"
            "\t// Author custom lore blurb\n"
            "\tdescription \"Hand-tuned argent visor telemetry layout.\"\n"
            "\tscript \"scripts/hud_slayer_visor.lua\"\n"
            "}\n";
        CHECK(wbhud::write_raw_bytes_abs(wbhud::join_win_path(hud_mod_dir, "player/huds/slayer_visor.decl"),
                                         hand_edited_hud.data(), hand_edited_hud.size()),
              "Test 2: wrote hand-edited player/huds/slayer_visor.decl with '//' comments");

        /* Re-cook updating title -> MK-II */
        wbhud::JVal cook2;
        CHECK(call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "cook_hud",
                             "{\"name\":\"slayer_visor\",\"title\":\"Praetor Tactical MK-II\",\"reticle_style\":\"gauss_diamond\"}",
                             cook2),
              "Test 2: re-cook of slayer_visor succeeded");

        std::string merged_hud_decl;
        CHECK(wbhud::read_file_text_rel(hud_mod_dir.c_str(), "player/huds/slayer_visor.decl", merged_hud_decl),
              "Test 2: read merged player/huds/slayer_visor.decl");
        CHECK(merged_hud_decl.find("Praetor Tactical MK-II") != std::string::npos,
              "Test 2: 3-way CST re-cook updated HUD title to MK-II");
        CHECK(merged_hud_decl.find("// Hand-authored Praetor visor calibration comment preserved across re-cooks") != std::string::npos &&
              merged_hud_decl.find("// Author custom lore blurb") != std::string::npos &&
              merged_hud_decl.find("Hand-tuned argent visor telemetry layout.") != std::string::npos,
              "Test 2: 3-way CST re-cook preserved hand-authored '//' comments and hand-tuned description verbatim");

        /* Test transactional Ctrl+Z undo (player/huds/slayer_visor.decl was committed last!) */
        {
            char undone_rel[260] = {};
            df_diag_list_t udiags{};
            df_diag_list_init(&udiags);
            CHECK(df_coedit_undo(nullptr, hud_mod_dir.c_str(), undone_rel, sizeof(undone_rel), &udiags) == 1,
                  "Test 2: df_coedit_undo reverted last HUD cook write");
            std::string after_undo;
            wbhud::read_file_text_rel(hud_mod_dir.c_str(), "player/huds/slayer_visor.decl", after_undo);
            CHECK(after_undo == hand_edited_hud,
                  "Test 2: df_coedit_undo restored exact pre-recook hand-edited player/huds/slayer_visor.decl");
            CHECK(df_coedit_redo(nullptr, hud_mod_dir.c_str(), undone_rel, sizeof(undone_rel), &udiags) == 1,
                  "Test 2: df_coedit_redo restored merged MK-II player/huds/slayer_visor.decl");
            df_diag_list_free(&udiags);
        }

        /* Verify 7-layer df_audit_mod (check_coop = 1, max_layer = 7) passes with 0 errors! */
        {
            df_audit_opts_t aopts{ 1, 0, 0, 7 };
            df_audit_report_t arep{};
            df_diag_list_t adiags{};
            df_diag_list_init(&adiags);
            int aok = df_audit_mod(&core, hud_mod_dir.c_str(), &aopts, &arep, &adiags);
            if (!aok) dump_diags("Test2_AuditHud", &adiags);
            CHECK(aok == 1 && arep.passed == 1 && adiags.error_count == 0 && arep.build.placeable == 1,
                  "Test 2: cooked HUD mod passes all 7 layers of df_audit_mod with 0 errors and placeable=1");
            df_diag_list_free(&adiags);
        }

        /* Verify 2-peer Co-op df_sim_mod passes with 0 errors! */
        {
            df_sim_opts_t sopts{ 120, 2, 5, 5, 0x20164855u };
            df_sim_report_t srep{};
            df_diag_list_t sdiags{};
            df_diag_list_init(&sdiags);
            int sok = df_sim_mod(&core, hud_mod_dir.c_str(), &sopts, &srep, &sdiags);
            if (!sok) dump_diags("Test2_SimHud", &sdiags);
            CHECK(sok == 1 && srep.passed == 1 && srep.scripts_loaded >= 1 &&
                  srep.coop_desync_faults == 0 && srep.cheat_guard_faults == 0 && sdiags.error_count == 0,
                  "Test 2: cooked HUD Lua script passes 2-peer Co-op chaos simulation with 0 errors");
            df_diag_list_free(&sdiags);
        }

        /* Verify df_render_sheet(DF_SHEET_HUD, --assert) passes on BOTH hardware GPU and WARP! */
        for (int warp = 0; warp <= 1; ++warp) {
            std::string png_out = scratch_dir + (warp ? "\\hud_sheet_warp.png" : "\\hud_sheet_gpu.png");
            std::string json_out = scratch_dir + (warp ? "\\hud_sheet_warp.json" : "\\hud_sheet_gpu.json");
            df_render_sheet_req_t rreq{};
            rreq.mod_dir = hud_mod_dir.c_str();
            rreq.preset = DF_SHEET_HUD;
            rreq.debug_mode = DF_VIEW_LIT_PBR;
            rreq.out_png_path = png_out.c_str();
            rreq.out_json_path = json_out.c_str();
            rreq.run_assertions = 1;
            rreq.prefer_warp = warp;
            rreq.tile_width = 320;
            rreq.tile_height = 240;

            df_render_sheet_report_t rrep{};
            df_diag_list_t rdiags{};
            df_diag_list_init(&rdiags);
            int rok = df_render_sheet(&core, &rreq, &rrep, &rdiags);
            if (!rok) dump_diags(warp ? "Test2_RenderHud_WARP" : "Test2_RenderHud_GPU", &rdiags);
            CHECK(rok == 1 && rrep.passed == 1 && rrep.anomaly_count == 0 &&
                  rrep.tile_count == 2 && rrep.atlas_width == 640 && rrep.atlas_height == 240 &&
                  rrep.non_bg_coverage_pct > 0.5 && wbhud::file_exists_abs(png_out),
                  warp ? "Test 2: df_render_sheet(DF_SHEET_HUD, --assert) passed on WARP software rasterizer"
                       : "Test 2: df_render_sheet(DF_SHEET_HUD, --assert) passed on Default D3D11 GPU");
            df_diag_list_free(&rdiags);
        }
    }

    /* =========================================================================
     * TEST 3: bswfc (BSW v23 / 0x42535717) Diegetic 3D idGuiEntity Terminal &
     *         Arcade GUI Pipeline + Decompile Round-Trip + Audit + 2-Peer Sim!
     * ========================================================================= */
    {
        wbhud::JVal gui_res;
        CHECK(call_wb_parsed(&core, nullptr, gui_mod_dir, "bswf", "cook_gui_terminal",
                             "{\"name\":\"lazarus_keypad\",\"title\":\"Lazarus Airlock Keypad\",\"terminal_kind\":\"keypad\"}",
                             gui_res),
              "Test 3: cook_gui_terminal succeeded via workbench_id == 'bswf'");

        std::string bswf_abs = wbhud::join_win_path(gui_mod_dir, "movies/lazarus_keypad.bswf");
        std::string bim_abs  = wbhud::join_win_path(gui_mod_dir, "movies/lazarus_keypad.bimage");

        /* Inspect cooked BSW v23 binary directly via df_inspect_bswf_file */
        {
            df_bswf_info_t binfo{};
            df_diag_list_t bdiags{};
            df_diag_list_init(&bdiags);
            CHECK(df_inspect_bswf_file(bswf_abs.c_str(), &binfo, &bdiags) == 1,
                  "Test 3: df_inspect_bswf_file validated movies/lazarus_keypad.bswf");
            CHECK(binfo.magic == DF_BSW_MAGIC_V23 &&
                  binfo.count_sprites >= 2u &&
                  binfo.count_edittexts >= 3u &&
                  binfo.count_shapes >= 4u &&
                  binfo.count_images >= 1u &&
                  binfo.count_fonts >= 1u &&
                  binfo.main_command_count >= 5u &&
                  binfo.main_init_action_count >= 1u,
                  "Test 3: BSW v23 (0x42535717) contains sprites, dynamic EditTexts, images, fonts, and DoAction AS2 tags");
            df_diag_list_free(&bdiags);
        }

        /* Inspect companion FMT_DXT5 128-aligned .bimage via df_inspect_swf_bimage_file */
        {
            df_swf_bimage_info_t sbi{};
            uint8_t px0[4] = {};
            df_diag_list_t idiags{};
            df_diag_list_init(&idiags);
            CHECK(df_inspect_swf_bimage_file(bim_abs.c_str(), &sbi, px0, &idiags) == 1,
                  "Test 3: df_inspect_swf_bimage_file validated movies/lazarus_keypad.bimage");
            CHECK(sbi.magic == DF_BIM_MAGIC_V7 &&
                  sbi.format == DF_BIM_FMT_DXT5 &&
                  sbi.width >= 128u && (sbi.width % 128u) == 0u &&
                  sbi.height >= 4u && (sbi.height % 4u) == 0u,
                  "Test 3: companion SWF .bimage is BIM v7 FMT_DXT5 (11) and 128-pixel aligned");
            df_diag_list_free(&idiags);
        }

        /* Decompile round-trip via decompile_bswf + df_cook_swf byte-identical re-cook check */
        {
            wbhud::JVal dec_res;
            CHECK(call_wb_parsed(&core, nullptr, gui_mod_dir, "bswf", "decompile_bswf",
                                 "{\"name\":\"lazarus_keypad\"}", dec_res),
                  "Test 3: decompile_bswf succeeded");
            std::string dec_ui_abs = wbhud::join_win_path(gui_mod_dir, dec_res.str_or("out_ui_json_path"));
            std::string dec_txt;
            bool rd_dec = wbhud::read_file_text_abs(dec_ui_abs, dec_txt);
            const wbhud::JVal *ui_dom = dec_res.get("ui_json");
            bool found_doaction_tag12 = false;
            if (ui_dom && ui_dom->is_obj()) {
                const wbhud::JVal *ms = ui_dom->get("main_sprite");
                const wbhud::JVal *cmds = ms ? ms->get("commands") : nullptr;
                if (cmds && cmds->is_arr()) {
                    for (const auto &c : cmds->arr) {
                        if (c.int_or("tag") == 12) { found_doaction_tag12 = true; break; }
                    }
                }
            }
            CHECK(rd_dec &&
                  dec_txt.find("\"g_keypad_pin\"") != std::string::npos &&
                  dec_txt.find("\"ShowGui_AcceptCallback\"") != std::string::npos &&
                  found_doaction_tag12,
                  "Test 3: decompiled .ui.json preserves EditText variable bindings and Tag 12 DoAction AS2 callbacks");

            std::string recook_bswf = scratch_dir + "\\lazarus_recook.bswf";
            std::string recook_bim  = scratch_dir + "\\lazarus_recook.bimage";
            df_diag_list_t cdiags{};
            df_diag_list_init(&cdiags);
            df_cook_swf_req_t sreq{ dec_ui_abs.c_str(), recook_bswf.c_str(), recook_bim.c_str() };
            CHECK(df_cook_swf(&sreq, &cdiags) == 1, "Test 3: re-cooked decompiled .ui.json via df_cook_swf");
            df_diag_list_free(&cdiags);

            std::vector<uint8_t> orig_bytes, recook_bytes;
            CHECK(wbhud::read_file_bytes_abs(bswf_abs, orig_bytes) &&
                  wbhud::read_file_bytes_abs(recook_bswf, recook_bytes) &&
                  orig_bytes == recook_bytes,
                  "Test 3: BSW v23 .bswf -> df_decompile_swf -> df_cook_swf round-trip is 100% byte-identical");
        }

        /* Verify 3-way CST '//' comment preservation on entities/lazarus_keypad_terminal.decl */
        {
            std::string ent_rel = "entities/lazarus_keypad_terminal.decl";
            std::string ent_txt;
            CHECK(wbhud::read_file_text_rel(gui_mod_dir.c_str(), ent_rel, ent_txt),
                  "Test 3: read entities/lazarus_keypad_terminal.decl");
            std::string edited_ent = "// Hand-authored Lazarus terminal durability tweak\n" + ent_txt;
            size_t hp_pos = edited_ent.find("health 250");
            if (hp_pos != std::string::npos) edited_ent.replace(hp_pos, 10, "health 600");
            wbhud::write_raw_bytes_abs(wbhud::join_win_path(gui_mod_dir, ent_rel), edited_ent.data(), edited_ent.size());

            wbhud::JVal recook_gui;
            CHECK(call_wb_parsed(&core, nullptr, gui_mod_dir, "bswf", "cook_gui_terminal",
                                 "{\"name\":\"lazarus_keypad\",\"title\":\"Lazarus Airlock MK-2\",\"terminal_kind\":\"keypad\"}",
                                 recook_gui),
                  "Test 3: re-cooked lazarus_keypad terminal");
            std::string merged_ent;
            wbhud::read_file_text_rel(gui_mod_dir.c_str(), ent_rel, merged_ent);
            CHECK(merged_ent.find("Lazarus Airlock MK-2") != std::string::npos &&
                  merged_ent.find("health 600") != std::string::npos &&
                  merged_ent.find("// Hand-authored Lazarus terminal durability tweak") != std::string::npos,
                  "Test 3: 3-way CST re-cook preserved '//' comment and hand-tuned health on terminal entity decl");
        }

        /* Exercise list/save/inspect RPC endpoints for both HUD and 3D GUI */
        {
            wbhud::JVal lh, ih, sh, lg, ig, sg;
            CHECK(call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "save_hud_recipe",
                                 "{\"name\":\"slayer_visor\",\"reticle_style\":\"shotgun_circle\"}", sh) &&
                  call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "list_huds", "{}", lh) &&
                  lh.int_or("count") >= 1 &&
                  call_wb_parsed(&core, nullptr, hud_mod_dir, "hud", "inspect_hud", "{\"name\":\"slayer_visor\"}", ih) &&
                  ih.bool_or("has_recipe") && ih.bool_or("has_decl"),
                  "Test 3b: save_hud_recipe, list_huds, and inspect_hud RPC actions verified");

            CHECK(call_wb_parsed(&core, nullptr, gui_mod_dir, "bswf", "save_gui_recipe",
                                 "{\"name\":\"arcade_cabinet\",\"terminal_kind\":\"arcade_minigame\"}", sg) &&
                  call_wb_parsed(&core, nullptr, gui_mod_dir, "bswf", "list_guis", "{}", lg) &&
                  lg.int_or("count") >= 2 &&
                  call_wb_parsed(&core, nullptr, gui_mod_dir, "bswf", "inspect_gui", "{\"name\":\"lazarus_keypad\"}", ig) &&
                  ig.bool_or("has_recipe") && ig.bool_or("has_bswf") && ig.bool_or("has_entity_decl"),
                  "Test 3b: save_gui_recipe, list_guis, and inspect_gui RPC actions verified");
        }

        /* Verify 7-layer df_audit_mod + 2-peer Co-op df_sim_mod pass with 0 errors! */
        {
            df_audit_opts_t aopts{ 1, 0, 0, 7 };
            df_audit_report_t arep{};
            df_diag_list_t adiags{};
            df_diag_list_init(&adiags);
            int aok = df_audit_mod(&core, gui_mod_dir.c_str(), &aopts, &arep, &adiags);
            if (!aok) dump_diags("Test3_AuditGui", &adiags);
            CHECK(aok == 1 && arep.passed == 1 && adiags.error_count == 0 && arep.build.placeable == 1,
                  "Test 3: cooked 3D BSW v23 terminal mod passes all 7 layers of df_audit_mod with 0 errors");
            df_diag_list_free(&adiags);
        }
        {
            df_sim_opts_t sopts{ 120, 2, 5, 5, 0x42535717u };
            df_sim_report_t srep{};
            df_diag_list_t sdiags{};
            df_diag_list_init(&sdiags);
            int sok = df_sim_mod(&core, gui_mod_dir.c_str(), &sopts, &srep, &sdiags);
            if (!sok) dump_diags("Test3_SimGui", &sdiags);
            CHECK(sok == 1 && srep.passed == 1 && srep.scripts_loaded >= 1 &&
                  srep.coop_desync_faults == 0 && srep.cheat_guard_faults == 0 && sdiags.error_count == 0,
                  "Test 3: host-authoritative 3D terminal Lua script passes 2-peer Co-op simulation with 0 errors");
            df_diag_list_free(&sdiags);
        }
    }

    /* =========================================================================
     * TEST 4: WebView2 Frontend wb_hud_bswf.js Contract & Pure 7-Bit ASCII Gate
     * ========================================================================= */
    {
        std::string js_txt;
        bool found_js = wbhud::read_file_text_abs("..\\src\\ui\\web\\wb\\wb_hud_bswf.js", js_txt) ||
                        wbhud::read_file_text_abs("src\\ui\\web\\wb\\wb_hud_bswf.js", js_txt);
        CHECK(found_js && !js_txt.empty(), "Test 4: located src/ui/web/wb/wb_hud_bswf.js");
        if (found_js) {
            bool pure_ascii = true;
            for (unsigned char c : js_txt) {
                if (!(c == 0x09u || c == 0x0Au || c == 0x0Du || (c >= 0x20u && c <= 0x7Eu))) {
                    pure_ascii = false;
                    break;
                }
            }
            CHECK(pure_ascii, "Test 4: wb_hud_bswf.js is strictly pure 7-bit ASCII");
            CHECK(js_txt.find("DfWorkbenches.hud") != std::string::npos &&
                  js_txt.find("DfWorkbenches.bswf") != std::string::npos &&
                  js_txt.find("bake_idf_font") != std::string::npos &&
                  js_txt.find("evaluate_hud_layout") != std::string::npos &&
                  js_txt.find("cook_hud") != std::string::npos &&
                  js_txt.find("cook_gui_terminal") != std::string::npos &&
                  js_txt.find("decompile_bswf") != std::string::npos,
                  "Test 4: wb_hud_bswf.js mounts both hud & bswf workbenches and wires all C++ RPC actions");
        }
    }

    df_core_shutdown(&core);
    remove_tree_recursive(test_root);

    std::printf("wb_hud_bswfc_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
