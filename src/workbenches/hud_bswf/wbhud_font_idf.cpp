/* wbhud_font_idf.cpp -- Native .ttf / .otf -> DOOM 2016 retail 13954591 "idf+"
 * Signed Distance-Field (SDF) Font Baker & Binary Inspector using stb_truetype.h.
 * Verified byte-for-byte against third_party/snapmap_format/src/backend/asset_stage_media.c
 * (lines 19-23 & 756-814, idFont loader VK 0x1417c42e0 / SWF text renderer VK 0x14161cf00).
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
#include "wbhud_internal.h"
#include "../../cook/image/df_image_ext.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable: 4100 4127 4244 4267 4456 4457 4505 4701 4702 4996)
#endif

#define STBTT_STATIC
#define STB_TRUETYPE_IMPLEMENTATION
#include "stb/stb_truetype.h"

#ifdef _MSC_VER
#pragma warning(pop)
#endif

namespace wbhud {

namespace {

constexpr size_t kIdfPlusHeaderBytes = 14u;
constexpr size_t kIdfOldHeaderBytes  = 12u;
constexpr size_t kIdfGlyphRecordBytes = 10u;

void wr_be16(uint8_t *p, uint16_t v)
{
    p[0] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    p[1] = static_cast<uint8_t>(v & 0xFFu);
}

void wr_s16be(uint8_t *p, int16_t v)
{
    wr_be16(p, static_cast<uint16_t>(v));
}

void wr_le16(uint8_t *p, uint16_t v)
{
    p[0] = static_cast<uint8_t>(v & 0xFFu);
    p[1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
}

void wr_le32(uint8_t *p, uint32_t v)
{
    p[0] = static_cast<uint8_t>(v & 0xFFu);
    p[1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    p[2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
    p[3] = static_cast<uint8_t>((v >> 24) & 0xFFu);
}

uint16_t rd_be16(const uint8_t *p)
{
    return static_cast<uint16_t>((static_cast<uint16_t>(p[0]) << 8) | static_cast<uint16_t>(p[1]));
}

int16_t rd_s16be(const uint8_t *p)
{
    return static_cast<int16_t>(rd_be16(p));
}

uint16_t rd_le16(const uint8_t *p)
{
    return static_cast<uint16_t>(static_cast<uint16_t>(p[0]) | (static_cast<uint16_t>(p[1]) << 8));
}

uint32_t rd_le32(const uint8_t *p)
{
    return static_cast<uint32_t>(p[0]) |
           (static_cast<uint32_t>(p[1]) << 8) |
           (static_cast<uint32_t>(p[2]) << 16) |
           (static_cast<uint32_t>(p[3]) << 24);
}

struct BakedGlyph {
    uint32_t codepoint = 0u;
    uint8_t width = 0u;
    uint8_t height = 0u;
    int8_t top = 0;
    int8_t left = 0;
    uint8_t x_skip = 0u;
    uint16_t s = 0u;
    uint16_t t = 0u;
    std::vector<uint8_t> sdf; /* width * height 8-bit SDF coverage */
};

void decode_utf8_codepoints(const std::string &s, std::vector<uint32_t> &out)
{
    size_t i = 0;
    const size_t n = s.size();
    while (i < n) {
        unsigned char c = static_cast<unsigned char>(s[i]);
        if (c < 0x80u) {
            if (c >= 32u) out.push_back(static_cast<uint32_t>(c));
            i++;
        } else if ((c & 0xE0u) == 0xC0u && i + 1 < n) {
            uint32_t cp = (static_cast<uint32_t>(c & 0x1Fu) << 6) |
                          static_cast<uint32_t>(static_cast<unsigned char>(s[i + 1]) & 0x3Fu);
            if (cp >= 0x80u) out.push_back(cp);
            i += 2;
        } else if ((c & 0xF0u) == 0xE0u && i + 2 < n) {
            uint32_t cp = (static_cast<uint32_t>(c & 0x0Fu) << 12) |
                          (static_cast<uint32_t>(static_cast<unsigned char>(s[i + 1]) & 0x3Fu) << 6) |
                          static_cast<uint32_t>(static_cast<unsigned char>(s[i + 2]) & 0x3Fu);
            if (cp >= 0x800u && !(cp >= 0xD800u && cp <= 0xDFFFu)) out.push_back(cp);
            i += 3;
        } else if ((c & 0xF8u) == 0xF0u && i + 3 < n) {
            uint32_t cp = (static_cast<uint32_t>(c & 0x07u) << 18) |
                          (static_cast<uint32_t>(static_cast<unsigned char>(s[i + 1]) & 0x3Fu) << 12) |
                          (static_cast<uint32_t>(static_cast<unsigned char>(s[i + 2]) & 0x3Fu) << 6) |
                          static_cast<uint32_t>(static_cast<unsigned char>(s[i + 3]) & 0x3Fu);
            if (cp >= 0x10000u && cp <= 0x10FFFFu) out.push_back(cp);
            i += 4;
        } else {
            i++;
        }
    }
}

void collect_requested_codepoints(const JVal &params, std::vector<uint32_t> &out_cps)
{
    out_cps.clear();
    const JVal *ranges = params.get("ranges");
    if (ranges && ranges->is_arr() && !ranges->arr.empty()) {
        for (const auto &r : ranges->arr) {
            int64_t lo = 32, hi = 126;
            if (r.is_arr() && r.arr.size() >= 2u) {
                lo = r.arr[0].is_num() ? static_cast<int64_t>(r.arr[0].num) : 32;
                hi = r.arr[1].is_num() ? static_cast<int64_t>(r.arr[1].num) : 126;
            } else if (r.is_obj()) {
                lo = r.int_or("start", 32);
                hi = r.int_or("end", 126);
            }
            lo = std::clamp<int64_t>(lo, 1, 0x10FFFF);
            hi = std::clamp<int64_t>(hi, lo, std::min<int64_t>(0x10FFFF, lo + 4096));
            for (int64_t cp = lo; cp <= hi; ++cp) {
                if (cp < 0xD800 || cp > 0xDFFF) out_cps.push_back(static_cast<uint32_t>(cp));
            }
        }
    } else {
        int64_t lo = std::clamp<int64_t>(params.int_or("range_start", 32), 1, 0x10FFFF);
        int64_t hi = std::clamp<int64_t>(params.int_or("range_end", 126), lo, std::min<int64_t>(0x10FFFF, lo + 4096));
        for (int64_t cp = lo; cp <= hi; ++cp) {
            if (cp < 0xD800 || cp > 0xDFFF) out_cps.push_back(static_cast<uint32_t>(cp));
        }
    }

    const JVal *extra_arr = params.get("extra_codepoints");
    if (extra_arr && extra_arr->is_arr()) {
        for (const auto &ev : extra_arr->arr) {
            if (ev.is_num()) {
                int64_t cp = static_cast<int64_t>(ev.num);
                if (cp >= 1 && cp <= 0x10FFFF && !(cp >= 0xD800 && cp <= 0xDFFF)) {
                    out_cps.push_back(static_cast<uint32_t>(cp));
                }
            } else if (ev.is_str() && !ev.str.empty()) {
                decode_utf8_codepoints(ev.str, out_cps);
            }
        }
    }

    std::string extra_chars = params.str_or("extra_chars", "");
    if (!extra_chars.empty()) {
        decode_utf8_codepoints(extra_chars, out_cps);
    }

    if (out_cps.empty()) {
        for (uint32_t cp = 32u; cp <= 126u; ++cp) out_cps.push_back(cp);
    }

    std::sort(out_cps.begin(), out_cps.end());
    out_cps.erase(std::unique(out_cps.begin(), out_cps.end()), out_cps.end());
    if (out_cps.size() > 16384u) out_cps.resize(16384u);
}

bool try_shelf_pack_glyphs(std::vector<BakedGlyph> &glyphs, uint32_t atlas_w, uint32_t atlas_h, uint32_t gutter)
{
    /* Pack taller glyphs first onto horizontal shelves while preserving codepoint sort order! */
    std::vector<size_t> order;
    order.reserve(glyphs.size());
    for (size_t i = 0; i < glyphs.size(); ++i) {
        if (glyphs[i].width > 0u && glyphs[i].height > 0u) {
            order.push_back(i);
        } else {
            glyphs[i].s = 0u;
            glyphs[i].t = 0u;
        }
    }
    std::stable_sort(order.begin(), order.end(), [&](size_t a, size_t b) {
        if (glyphs[a].height != glyphs[b].height) return glyphs[a].height > glyphs[b].height;
        return glyphs[a].width > glyphs[b].width;
    });

    uint32_t cur_x = gutter;
    uint32_t cur_y = gutter;
    uint32_t row_h = 0u;

    for (size_t idx : order) {
        BakedGlyph &g = glyphs[idx];
        uint32_t gw = g.width;
        uint32_t gh = g.height;
        if (gw + gutter * 2u > atlas_w || gh + gutter * 2u > atlas_h) {
            return false;
        }
        if (cur_x + gw + gutter > atlas_w) {
            cur_y += row_h + gutter;
            cur_x = gutter;
            row_h = 0u;
        }
        if (cur_y + gh + gutter > atlas_h) {
            return false;
        }
        g.s = static_cast<uint16_t>(cur_x);
        g.t = static_cast<uint16_t>(cur_y);
        cur_x += gw + gutter;
        if (gh > row_h) row_h = gh;
    }
    return true;
}

std::string stem_from_font_path(const std::string &path)
{
    size_t sl = path.find_last_of("\\/");
    std::string base = (sl == std::string::npos) ? path : path.substr(sl + 1u);
    size_t dot = base.find_last_of('.');
    if (dot != std::string::npos) base.resize(dot);
    return sanitize_font_stem(base, "custom_font");
}

} /* namespace */

int action_list_idf_fonts(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)params;
    (void)diags;
    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("list_idf_fonts"));

    JVal arr = JVal::make_arr();
    if (mod_dir && mod_dir[0]) {
        std::vector<std::string> font_dirs;
        list_subdirs_rel(mod_dir, "fonts", font_dirs);
        for (const auto &fdir : font_dirs) {
            std::string sub = "fonts/" + fdir;
            std::vector<std::string> dats;
            list_dir_files_rel(mod_dir, sub.c_str(), ".dat", dats);
            if (dats.empty()) list_dir_files_rel(mod_dir, sub.c_str(), ".idf", dats);
            for (const auto &dp : dats) {
                JVal row = JVal::make_obj();
                row.set("name", JVal::make_str(fdir));
                row.set("idf_path", JVal::make_str(dp));
                std::string stem = dp.substr(0, dp.find_last_of('.'));
                row.set("tga_path", JVal::make_str(stem + "_df.tga"));
                row.set("bimage_path", JVal::make_str(stem + "_df.bimage"));
                row.set("has_tga", JVal::make_bool(file_exists_rel(mod_dir, stem + "_df.tga")));
                row.set("has_bimage", JVal::make_bool(file_exists_rel(mod_dir, stem + "_df.bimage")));
                arr.push(std::move(row));
            }
        }
    }
    out_res.set("count", JVal::make_int(static_cast<int64_t>(arr.arr.size())));
    out_res.set("fonts", std::move(arr));
    return 1;
}

int action_bake_idf_font(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                         const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)core;
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_FONT_NO_MOD_DIR", "", 0,
                    "bake_idf_font requires a valid mod_dir.");
        return 0;
    }

    std::string ttf_in = params.str_or("ttf_path",
                         params.str_or("font_path",
                         params.str_or("input_path", "")));
    if (ttf_in.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_FONT_MISSING_PATH", "", 0,
                    "bake_idf_font requires 'ttf_path' (or 'font_path') pointing to a .ttf or .otf file.");
        return 0;
    }

    std::string abs_ttf = is_abs_win_path(ttf_in) ? ttf_in : join_win_path(mod_dir, ttf_in);
    std::vector<uint8_t> font_bytes;
    if (!read_file_bytes_abs(abs_ttf, font_bytes) || font_bytes.size() < 32u) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_FONT_READ_FAILED", abs_ttf.c_str(), 0,
                    "Could not read .ttf / .otf font file from disk.");
        return 0;
    }

    int font_index = static_cast<int>(std::clamp<int64_t>(params.int_or("font_index", 0), 0, 64));
    int font_offset = stbtt_GetFontOffsetForIndex(font_bytes.data(), font_index);
    if (font_offset < 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_FONT_BAD_TTC_INDEX", abs_ttf.c_str(), 0,
                    "Invalid TrueType/OpenType header or TTC face index.");
        return 0;
    }

    stbtt_fontinfo finfo{};
    if (!stbtt_InitFont(&finfo, font_bytes.data(), font_offset)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_FONT_INIT_FAILED", abs_ttf.c_str(), 0,
                    "stbtt_InitFont failed to parse TrueType/OpenType font tables.");
        return 0;
    }

    std::string raw_name = params.str_or("name", params.str_or("font_name", ""));
    std::string font_stem = raw_name.empty() ? stem_from_font_path(ttf_in) : sanitize_font_stem(raw_name, "custom_font");

    int point_size = static_cast<int>(std::clamp<int64_t>(params.int_or("point_size", 48), 8, 160));
    int sdf_padding = static_cast<int>(std::clamp<int64_t>(params.int_or("padding", params.int_or("sdf_padding", 4)), 1, 16));
    int onedge_i = static_cast<int>(std::clamp<int64_t>(params.int_or("onedge_value", 128), 32, 224));
    unsigned char onedge_val = static_cast<unsigned char>(onedge_i);
    float pixel_dist_scale = static_cast<float>(params.num_or("pixel_dist_scale",
        static_cast<double>(onedge_val) / static_cast<double>(sdf_padding)));
    if (!(pixel_dist_scale > 0.5f && pixel_dist_scale <= 255.0f)) {
        pixel_dist_scale = static_cast<float>(onedge_val) / static_cast<float>(sdf_padding);
    }

    float scale = stbtt_ScaleForPixelHeight(&finfo, static_cast<float>(point_size));
    if (!(scale > 0.0f && std::isfinite(scale))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_FONT_BAD_SCALE", abs_ttf.c_str(), 0,
                    "Font has zero vertical unitsPerEm height.");
        return 0;
    }

    int ascent_raw = 0, descent_raw = 0, line_gap_raw = 0;
    stbtt_GetFontVMetrics(&finfo, &ascent_raw, &descent_raw, &line_gap_raw);
    (void)line_gap_raw;
    int16_t ascender = static_cast<int16_t>(std::clamp<long>(
        std::lround(static_cast<double>(ascent_raw) * static_cast<double>(scale)), -32768L, 32767L));
    int16_t descender = static_cast<int16_t>(std::clamp<long>(
        std::lround(static_cast<double>(descent_raw) * static_cast<double>(scale)), -32768L, 32767L));

    std::vector<uint32_t> codepoints;
    collect_requested_codepoints(params, codepoints);

    std::vector<BakedGlyph> glyphs;
    glyphs.reserve(codepoints.size());

    for (uint32_t cp : codepoints) {
        BakedGlyph bg{};
        bg.codepoint = cp;

        int adv_raw = 0, lsb_raw = 0;
        stbtt_GetCodepointHMetrics(&finfo, static_cast<int>(cp), &adv_raw, &lsb_raw);
        long xskip_l = std::lround(static_cast<double>(adv_raw) * static_cast<double>(scale));
        if (xskip_l <= 0 && cp == 32u) {
            xskip_l = std::max<long>(1L, point_size / 3L);
        }
        bg.x_skip = static_cast<uint8_t>(std::clamp<long>(xskip_l, 0L, 255L));

        int gw = 0, gh = 0, gxoff = 0, gyoff = 0;
        unsigned char *sdf_bmp = stbtt_GetCodepointSDF(
            &finfo, scale, static_cast<int>(cp), sdf_padding, onedge_val, pixel_dist_scale,
            &gw, &gh, &gxoff, &gyoff);

        if (sdf_bmp && gw > 0 && gh > 0) {
            int cw = std::min(gw, 255);
            int ch = std::min(gh, 255);
            bg.width = static_cast<uint8_t>(cw);
            bg.height = static_cast<uint8_t>(ch);
            /* DOOM 2016 SWF text renderer places glyph at (pen + left, baseline - top),
             * whereas stb_truetype returns yoff downward from baseline (negative above baseline).
             * Therefore top = -gyoff and left = gxoff! */
            bg.top  = static_cast<int8_t>(std::clamp<int>(-gyoff, -128, 127));
            bg.left = static_cast<int8_t>(std::clamp<int>(gxoff, -128, 127));
            bg.sdf.resize(static_cast<size_t>(cw) * static_cast<size_t>(ch));
            for (int y = 0; y < ch; ++y) {
                std::memcpy(bg.sdf.data() + static_cast<size_t>(y) * static_cast<size_t>(cw),
                            sdf_bmp + static_cast<size_t>(y) * static_cast<size_t>(gw),
                            static_cast<size_t>(cw));
            }
        } else {
            bg.width = 0u;
            bg.height = 0u;
            bg.top = 0;
            bg.left = static_cast<int8_t>(std::clamp<long>(
                std::lround(static_cast<double>(lsb_raw) * static_cast<double>(scale)), -128L, 127L));
        }
        if (sdf_bmp) stbtt_FreeSDF(sdf_bmp, nullptr);
        glyphs.push_back(std::move(bg));
    }

    /* Power-of-two shelf packing with 2-pixel SDF gutter */
    static const uint32_t kPotDims[][2] = {
        {  64u,   64u }, { 128u,   64u }, { 128u,  128u },
        { 256u,  128u }, { 256u,  256u }, { 512u,  256u },
        { 512u,  512u }, { 1024u, 512u }, { 1024u, 1024u },
        { 2048u, 1024u }, { 2048u, 2048u }
    };

    uint32_t atlas_w = 0u, atlas_h = 0u;
    for (const auto &dim : kPotDims) {
        if (try_shelf_pack_glyphs(glyphs, dim[0], dim[1], 2u)) {
            atlas_w = dim[0];
            atlas_h = dim[1];
            break;
        }
    }
    if (atlas_w == 0u || atlas_h == 0u) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_FONT_ATLAS_OVERFLOW", abs_ttf.c_str(), 0,
                    "Font glyphs exceeded maximum 2048x2048 DOOM 2016 distance-field atlas budget.");
        return 0;
    }

    /* Build straight RGBA8 SDF atlas: (v, v, v, v) so both RGB grayscale previewers
     * and DOOM 2016's alpha-channel SDF guiBlend / asset_stage_media reader match! */
    std::vector<uint8_t> atlas_rgba(static_cast<size_t>(atlas_w) * static_cast<size_t>(atlas_h) * 4u, 0u);
    for (const auto &g : glyphs) {
        if (g.width == 0u || g.height == 0u) continue;
        for (uint32_t y = 0u; y < g.height; ++y) {
            uint8_t *dst_row = atlas_rgba.data() +
                (static_cast<size_t>(g.t + y) * static_cast<size_t>(atlas_w) + static_cast<size_t>(g.s)) * 4u;
            const uint8_t *src_row = g.sdf.data() + static_cast<size_t>(y) * static_cast<size_t>(g.width);
            for (uint32_t x = 0u; x < g.width; ++x) {
                uint8_t v = src_row[x];
                dst_row[x * 4u + 0u] = v;
                dst_row[x * 4u + 1u] = v;
                dst_row[x * 4u + 2u] = v;
                dst_row[x * 4u + 3u] = v;
            }
        }
    }

    /* Serialize exact DOOM 2016 13954591 "idf+" binary:
     *  - 14-byte header: "idf+" (4B), s16be pointSize, s16be ascender, s16be descender,
     *    u16be alignment_word (0), u16be glyphCount
     *  - glyphCount * 10B glyph records: u8 width, u8 height, s8 top, s8 left, u8 xSkip, u8 pad(0), u16le s, u16le t
     *  - glyphCount * 4B sorted character codes: u32le codepoint */
    const uint16_t glyph_count = static_cast<uint16_t>(glyphs.size());
    const size_t idf_total_bytes = kIdfPlusHeaderBytes +
        static_cast<size_t>(glyph_count) * kIdfGlyphRecordBytes +
        static_cast<size_t>(glyph_count) * 4u;

    std::vector<uint8_t> idf_bytes(idf_total_bytes, 0u);
    idf_bytes[0] = 'i';
    idf_bytes[1] = 'd';
    idf_bytes[2] = 'f';
    idf_bytes[3] = '+';
    wr_s16be(idf_bytes.data() + 4u,  static_cast<int16_t>(point_size));
    wr_s16be(idf_bytes.data() + 6u,  ascender);
    wr_s16be(idf_bytes.data() + 8u,  descender);
    wr_be16(idf_bytes.data()  + 10u, 0u); /* alignment_word == 0 */
    wr_be16(idf_bytes.data()  + 12u, glyph_count);

    uint8_t *gl_base = idf_bytes.data() + kIdfPlusHeaderBytes;
    uint8_t *cp_base = gl_base + static_cast<size_t>(glyph_count) * kIdfGlyphRecordBytes;
    for (size_t i = 0; i < glyphs.size(); ++i) {
        const BakedGlyph &g = glyphs[i];
        uint8_t *gr = gl_base + i * kIdfGlyphRecordBytes;
        gr[0] = g.width;
        gr[1] = g.height;
        gr[2] = static_cast<uint8_t>(g.top);
        gr[3] = static_cast<uint8_t>(g.left);
        gr[4] = g.x_skip;
        gr[5] = 0u; /* pad == 0 */
        wr_le16(gr + 6u, g.s);
        wr_le16(gr + 8u, g.t);
        wr_le32(cp_base + i * 4u, g.codepoint);
    }

    std::vector<uint8_t> tga_bytes;
    if (!encode_tga_rgba8_bytes(atlas_rgba.data(), atlas_w, atlas_h, tga_bytes)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_FONT_TGA_FAILED", "", 0,
                    "Failed to encode power-of-two SDF .tga atlas.");
        return 0;
    }

    ensure_mod_and_studio(mod_dir, diags);

    char rel_dat[256], rel_idf[256], rel_tga[256], rel_bim[256];
    std::snprintf(rel_dat, sizeof(rel_dat), "fonts/%s/%d.dat", font_stem.c_str(), point_size);
    std::snprintf(rel_idf, sizeof(rel_idf), "fonts/%s/%d.idf", font_stem.c_str(), point_size);
    std::snprintf(rel_tga, sizeof(rel_tga), "fonts/%s/%d_df.tga", font_stem.c_str(), point_size);
    std::snprintf(rel_bim, sizeof(rel_bim), "fonts/%s/%d_df.bimage", font_stem.c_str(), point_size);

    if (!write_bytes_transactional(bus, mod_dir, rel_tga, tga_bytes.data(), tga_bytes.size(),
                                   "wb_hud:bake_idf_tga", diags)) {
        return 0;
    }

    /* Cook distance-field .tga -> BIM v7 FMT_DXT5 .bimage via df_cook_image, then commit transactionally */
    std::string abs_tga = join_win_path(mod_dir, rel_tga);
    std::string abs_bim = join_win_path(mod_dir, rel_bim);
    std::vector<uint8_t> prior_bim;
    bool had_prior_bim = read_file_bytes_abs(abs_bim, prior_bim);

    df_cook_image_req_t ireq{};
    ireq.usage = DF_IMG_UI_DXT5;
    ireq.input_path = abs_tga.c_str();
    ireq.output_path = abs_bim.c_str();
    ireq.generate_mips = 0;
    ireq.preserve_alpha_coverage = 0;
    if (!df_cook_image(&ireq, diags)) {
        return 0;
    }

    std::vector<uint8_t> cooked_bim_bytes;
    if (!read_file_bytes_abs(abs_bim, cooked_bim_bytes) || cooked_bim_bytes.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_FONT_BIMAGE_READ_FAILED", rel_bim, 0,
                    "Failed to read cooked SDF .bimage output.");
        return 0;
    }
    if (had_prior_bim) write_raw_bytes_abs(abs_bim, prior_bim.data(), prior_bim.size());
    else DeleteFileA(abs_bim.c_str());

    if (!write_bytes_transactional(bus, mod_dir, rel_bim, cooked_bim_bytes.data(), cooked_bim_bytes.size(),
                                   "wb_hud:bake_idf_bimage", diags)) {
        return 0;
    }

    if (!write_bytes_transactional(bus, mod_dir, rel_idf, idf_bytes.data(), idf_bytes.size(),
                                   "wb_hud:bake_idf_alias", diags)) {
        return 0;
    }
    if (!write_bytes_transactional(bus, mod_dir, rel_dat, idf_bytes.data(), idf_bytes.size(),
                                   "wb_hud:bake_idf_dat", diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("bake_idf_font"));
    out_res.set("name", JVal::make_str(font_stem));
    out_res.set("magic", JVal::make_cstr("idf+"));
    out_res.set("header_bytes", JVal::make_int(static_cast<int64_t>(kIdfPlusHeaderBytes)));
    out_res.set("binary_bytes", JVal::make_int(static_cast<int64_t>(idf_bytes.size())));
    out_res.set("point_size", JVal::make_int(point_size));
    out_res.set("ascender", JVal::make_int(ascender));
    out_res.set("descender", JVal::make_int(descender));
    out_res.set("alignment_word", JVal::make_int(0));
    out_res.set("glyph_count", JVal::make_int(glyph_count));
    out_res.set("atlas_width", JVal::make_int(atlas_w));
    out_res.set("atlas_height", JVal::make_int(atlas_h));
    out_res.set("sdf_padding", JVal::make_int(sdf_padding));
    out_res.set("dat_path", JVal::make_str(rel_dat));
    out_res.set("idf_path", JVal::make_str(rel_idf));
    out_res.set("tga_path", JVal::make_str(rel_tga));
    out_res.set("bimage_path", JVal::make_str(rel_bim));
    return 1;
}

int action_inspect_idf_font(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    std::string idf_in = params.str_or("idf_path",
                         params.str_or("dat_path",
                         params.str_or("path", "")));
    if (idf_in.empty()) {
        std::string nm = sanitize_font_stem(params.str_or("name", params.str_or("font_name", "custom_font")), "custom_font");
        int ps = static_cast<int>(std::clamp<int64_t>(params.int_or("point_size", 48), 8, 256));
        char cand_dat[256], cand_idf[256];
        std::snprintf(cand_dat, sizeof(cand_dat), "fonts/%s/%d.dat", nm.c_str(), ps);
        std::snprintf(cand_idf, sizeof(cand_idf), "fonts/%s/%d.idf", nm.c_str(), ps);
        if (file_exists_rel(mod_dir, cand_dat)) idf_in = cand_dat;
        else idf_in = cand_idf;
    }

    std::vector<uint8_t> bytes;
    if (!read_file_bytes_rel(mod_dir, idf_in, bytes)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_IDF_READ_FAILED", idf_in.c_str(), 0,
                    "Could not read idf+ font binary file.");
        return 0;
    }

    if (bytes.size() < kIdfOldHeaderBytes || std::memcmp(bytes.data(), "idf", 3) != 0 ||
        (bytes[3] != '+' && bytes[3] != '*')) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBHUD_IDF_BAD_MAGIC", idf_in.c_str(), 0,
                    "Font binary does not start with DOOM 2016 'idf+' (or legacy 'idf*') magic.");
        return 0;
    }

    const bool is_plus = (bytes[3] == '+');
    const size_t head_len = is_plus ? kIdfPlusHeaderBytes : kIdfOldHeaderBytes;
    if (bytes.size() < head_len) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBHUD_IDF_TRUNCATED_HEADER", idf_in.c_str(), 0,
                    "idf+ header is truncated (< 14 bytes).");
        return 0;
    }

    const int16_t point_size = rd_s16be(bytes.data() + 4u);
    const int16_t ascender   = rd_s16be(bytes.data() + 6u);
    const int16_t descender  = rd_s16be(bytes.data() + 8u);
    const uint16_t align_word = is_plus ? rd_be16(bytes.data() + 10u) : 0u;
    const uint16_t glyph_count = rd_be16(bytes.data() + (is_plus ? 12u : 10u));

    const size_t expected_size = head_len + static_cast<size_t>(glyph_count) * (kIdfGlyphRecordBytes + 4u);
    if (bytes.size() != expected_size) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBHUD_IDF_SIZE_MISMATCH", idf_in.c_str(), 0,
                    "idf+ binary size does not equal header + glyphCount * 14.");
        return 0;
    }

    /* Check companion _df.tga or _df.bimage atlas dimensions if available alongside the binary */
    std::string abs_idf = is_abs_win_path(idf_in) ? idf_in : (mod_dir ? join_win_path(mod_dir, idf_in) : idf_in);
    std::string stem_abs = abs_idf;
    size_t dot = stem_abs.find_last_of('.');
    if (dot != std::string::npos) stem_abs.resize(dot);

    uint32_t atlas_w = 0u, atlas_h = 0u;
    bool has_tga = false;
    bool has_bimage = false;
    std::vector<uint8_t> tga_raw;
    if (read_file_bytes_abs(stem_abs + "_df.tga", tga_raw)) {
        has_tga = inspect_tga_dimensions(tga_raw.data(), tga_raw.size(), atlas_w, atlas_h);
    }
    std::vector<uint8_t> bim_raw;
    if (read_file_bytes_abs(stem_abs + "_df.bimage", bim_raw)) {
        df_bimage_file_t bf{};
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        if (df_bimage_parse(bim_raw.data(), bim_raw.size(), &bf, &ign)) {
            has_bimage = true;
            if (atlas_w == 0u || atlas_h == 0u) {
                atlas_w = bf.width;
                atlas_h = bf.height;
            }
            df_bimage_free(&bf);
        }
        df_diag_list_free(&ign);
    }

    const uint8_t *gl_base = bytes.data() + head_len;
    const uint8_t *cp_base = gl_base + static_cast<size_t>(glyph_count) * kIdfGlyphRecordBytes;

    bool sorted_ok = true;
    bool uv_bounds_ok = true;
    uint32_t prev_cp = 0u;
    JVal glyphs_arr = JVal::make_arr();

    for (uint16_t i = 0u; i < glyph_count; ++i) {
        const uint8_t *gr = gl_base + static_cast<size_t>(i) * kIdfGlyphRecordBytes;
        uint32_t cp = rd_le32(cp_base + static_cast<size_t>(i) * 4u);
        if (i > 0u && cp <= prev_cp) {
            sorted_ok = false;
        }
        prev_cp = cp;

        uint8_t gw = gr[0];
        uint8_t gh = gr[1];
        int8_t gtop = static_cast<int8_t>(gr[2]);
        int8_t gleft = static_cast<int8_t>(gr[3]);
        uint8_t gxskip = gr[4];
        uint8_t gpad = gr[5];
        uint16_t gs = rd_le16(gr + 6u);
        uint16_t gt = rd_le16(gr + 8u);

        if (atlas_w > 0u && atlas_h > 0u && (gw > 0u || gh > 0u)) {
            if (static_cast<uint32_t>(gs) + static_cast<uint32_t>(gw) > atlas_w ||
                static_cast<uint32_t>(gt) + static_cast<uint32_t>(gh) > atlas_h) {
                uv_bounds_ok = false;
            }
        }

        JVal gj = JVal::make_obj();
        gj.set("codepoint", JVal::make_int(static_cast<int64_t>(cp)));
        if (cp >= 32u && cp <= 126u) {
            char ch_str[2] = { static_cast<char>(cp), '\0' };
            gj.set("char", JVal::make_cstr(ch_str));
        }
        gj.set("width", JVal::make_int(gw));
        gj.set("height", JVal::make_int(gh));
        gj.set("top", JVal::make_int(gtop));
        gj.set("left", JVal::make_int(gleft));
        gj.set("x_skip", JVal::make_int(gxskip));
        gj.set("pad", JVal::make_int(gpad));
        gj.set("s", JVal::make_int(gs));
        gj.set("t", JVal::make_int(gt));
        if (atlas_w > 0u && atlas_h > 0u) {
            gj.set("u0", JVal::make_num(static_cast<double>(gs) / static_cast<double>(atlas_w)));
            gj.set("v0", JVal::make_num(static_cast<double>(gt) / static_cast<double>(atlas_h)));
            gj.set("u1", JVal::make_num(static_cast<double>(gs + gw) / static_cast<double>(atlas_w)));
            gj.set("v1", JVal::make_num(static_cast<double>(gt + gh) / static_cast<double>(atlas_h)));
        }
        glyphs_arr.push(std::move(gj));
    }

    if (!sorted_ok) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBHUD_IDF_UNSORTED_CODEPOINTS", idf_in.c_str(), 0,
                    "idf+ u32le codepoint table is not strictly sorted ascending (breaks idFont binary search).");
        return 0;
    }
    if (!uv_bounds_ok) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBHUD_IDF_ATLAS_UV_OUT_OF_BOUNDS", idf_in.c_str(), 0,
                    "One or more idf+ glyph rectangles (s+width, t+height) exceed companion SDF atlas bounds.");
        return 0;
    }

    std::string magic_str(reinterpret_cast<const char *>(bytes.data()), 4u);
    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("inspect_idf_font"));
    out_res.set("path", JVal::make_str(normalize_rel_path(idf_in)));
    out_res.set("magic", JVal::make_str(magic_str));
    out_res.set("is_idf_plus", JVal::make_bool(is_plus));
    out_res.set("header_bytes", JVal::make_int(static_cast<int64_t>(head_len)));
    out_res.set("binary_bytes", JVal::make_int(static_cast<int64_t>(bytes.size())));
    out_res.set("point_size", JVal::make_int(point_size));
    out_res.set("ascender", JVal::make_int(ascender));
    out_res.set("descender", JVal::make_int(descender));
    out_res.set("alignment_word", JVal::make_int(align_word));
    out_res.set("glyph_count", JVal::make_int(glyph_count));
    out_res.set("sorted_ok", JVal::make_bool(sorted_ok));
    out_res.set("uv_bounds_ok", JVal::make_bool(uv_bounds_ok));
    out_res.set("has_tga", JVal::make_bool(has_tga));
    out_res.set("has_bimage", JVal::make_bool(has_bimage));
    out_res.set("atlas_width", JVal::make_int(atlas_w));
    out_res.set("atlas_height", JVal::make_int(atlas_h));
    out_res.set("glyphs", std::move(glyphs_arr));
    return 1;
}

} /* namespace wbhud */
