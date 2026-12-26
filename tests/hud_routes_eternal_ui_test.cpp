/* hud_routes_eternal_ui_test.cpp -- End-to-end verification suite for Doomforge's
 * Three Player-HUD Authoring Routes, Layer 2 Player-HUD Gating Audit Rules,
 * Headless CLI / MCP Parity, and Real DOOM Eternal UI Extraction (IDCL v12 +
 * runtime Oodle Kraken loader + .streamdb + BIM v21 BCn + cswf v8/v9 + idFont SDF).
 *
 * Real Eternal extraction tests skip cleanly when a local DOOM Eternal install
 * or oo2core_*_win64.dll is absent; all synthetic clean-room fixture tests run
 * unconditionally with zero copyrighted bytes. Pure 7-bit ASCII.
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

#define MINIZ_HEADER_FILE_ONLY
#include "tinyexr/miniz.h"

#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "importers/df_importers.h"
#include "importers/imp_idcl.h"
#include "workbenches/df_workbenches.h"
#include "workbenches/hud_bswf/wbhud_internal.h"
#include "cook/image/df_image_ext.h"
#include "cook/swf/df_swf_ext.h"
#include "audit/df_audit.h"
#include "sim/df_sim.h"

#include <algorithm>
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
            std::fprintf(stderr, "[FAIL] %s:%d: %s\n", __FILE__, __LINE__, (msg));         \
        }                                                                                  \
    } while (0)

void ensure_dir_tree(const std::string &dir_path)
{
    std::string p = dir_path;
    for (char &c : p) if (c == '/') c = '\\';
    for (size_t i = 1; i < p.size(); ++i) {
        if (p[i] == '\\') {
            if (i == 2 && p[1] == ':') continue;
            CreateDirectoryA(p.substr(0, i).c_str(), nullptr);
        }
    }
    CreateDirectoryA(p.c_str(), nullptr);
}

void ensure_parent(const std::string &file_path)
{
    std::string p = file_path;
    for (char &c : p) if (c == '/') c = '\\';
    size_t sl = p.find_last_of('\\');
    if (sl != std::string::npos) ensure_dir_tree(p.substr(0, sl));
}

bool write_bytes_file(const std::string &path, const void *data, size_t len)
{
    ensure_parent(path);
    FILE *f = std::fopen(path.c_str(), "wb");
    if (!f) return false;
    size_t put = len > 0 ? std::fwrite(data, 1, len, f) : 0;
    std::fclose(f);
    return put == len;
}

bool write_text_file(const std::string &path, const std::string &txt)
{
    return write_bytes_file(path, txt.data(), txt.size());
}

std::string read_text_file(const std::string &path)
{
    FILE *f = std::fopen(path.c_str(), "rb");
    if (!f) return "";
    std::fseek(f, 0, SEEK_END);
    long sz = std::ftell(f);
    std::fseek(f, 0, SEEK_SET);
    if (sz <= 0) { std::fclose(f); return ""; }
    std::string out(static_cast<size_t>(sz), '\0');
    size_t got = std::fread(&out[0], 1, static_cast<size_t>(sz), f);
    std::fclose(f);
    out.resize(got);
    return out;
}

bool file_exists_nonempty(const std::string &path)
{
    WIN32_FILE_ATTRIBUTE_DATA fad{};
    if (!GetFileAttributesExA(path.c_str(), GetFileExInfoStandard, &fad)) return false;
    if ((fad.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) return false;
    return fad.nFileSizeHigh > 0 || fad.nFileSizeLow > 0;
}

void remove_tree_recursive(const std::string &dir)
{
    if (dir.size() < 8) return;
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

void put_u16_le(std::vector<uint8_t> &b, uint16_t v)
{
    b.push_back(static_cast<uint8_t>(v & 0xFFu));
    b.push_back(static_cast<uint8_t>((v >> 8) & 0xFFu));
}

void put_u16_be(std::vector<uint8_t> &b, uint16_t v)
{
    b.push_back(static_cast<uint8_t>((v >> 8) & 0xFFu));
    b.push_back(static_cast<uint8_t>(v & 0xFFu));
}

void put_u32_le(std::vector<uint8_t> &b, uint32_t v)
{
    b.push_back(static_cast<uint8_t>(v & 0xFFu));
    b.push_back(static_cast<uint8_t>((v >> 8) & 0xFFu));
    b.push_back(static_cast<uint8_t>((v >> 16) & 0xFFu));
    b.push_back(static_cast<uint8_t>((v >> 24) & 0xFFu));
}

void put_u32_be(std::vector<uint8_t> &b, uint32_t v)
{
    b.push_back(static_cast<uint8_t>((v >> 24) & 0xFFu));
    b.push_back(static_cast<uint8_t>((v >> 16) & 0xFFu));
    b.push_back(static_cast<uint8_t>((v >> 8) & 0xFFu));
    b.push_back(static_cast<uint8_t>(v & 0xFFu));
}

void put_u64_le(std::vector<uint8_t> &b, uint64_t v)
{
    put_u32_le(b, static_cast<uint32_t>(v & 0xFFFFFFFFull));
    put_u32_le(b, static_cast<uint32_t>(v >> 32));
}

void put_f32_be(std::vector<uint8_t> &b, float fv)
{
    uint32_t u = 0;
    std::memcpy(&u, &fv, sizeof(u));
    put_u32_be(b, u);
}

void put_idstr_le(std::vector<uint8_t> &b, const std::string &s)
{
    put_u32_le(b, static_cast<uint32_t>(s.size()));
    b.insert(b.end(), s.begin(), s.end());
}

void wr_u16_at(std::vector<uint8_t> &b, size_t off, uint16_t v)
{
    b[off + 0] = static_cast<uint8_t>(v & 0xFFu);
    b[off + 1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
}

void wr_u32_at(std::vector<uint8_t> &b, size_t off, uint32_t v)
{
    b[off + 0] = static_cast<uint8_t>(v & 0xFFu);
    b[off + 1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    b[off + 2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
    b[off + 3] = static_cast<uint8_t>((v >> 24) & 0xFFu);
}

void wr_u64_at(std::vector<uint8_t> &b, size_t off, uint64_t v)
{
    wr_u32_at(b, off, static_cast<uint32_t>(v & 0xFFFFFFFFull));
    wr_u32_at(b, off + 4, static_cast<uint32_t>(v >> 32));
}

bool diag_has_code(const df_diag_list_t *list, const char *code)
{
    if (!list || !code) return false;
    for (size_t i = 0; i < list->count; ++i) {
        if (list->items[i].code && std::strcmp(list->items[i].code, code) == 0) return true;
    }
    return false;
}

void dump_diags(const char *tag, const df_diag_list_t *list)
{
    if (!list) return;
    for (size_t i = 0; i < list->count; ++i) {
        std::fprintf(stderr, "  [%s L%d sev=%d] %s (%s:%d): %s\n",
                     tag, list->items[i].layer, static_cast<int>(list->items[i].severity),
                     list->items[i].code ? list->items[i].code : "?",
                     list->items[i].file ? list->items[i].file : "",
                     list->items[i].line,
                     list->items[i].message ? list->items[i].message : "");
    }
}

bool call_wb_json(df_core_ctx_t *core, df_coedit_bus_t *bus, const std::string &mod_dir,
                  const char *wb_id, const char *action, const std::string &params_json,
                  wbhud::JVal &out_val, df_diag_list_t *out_diags = nullptr)
{
    df_diag_list_t local_diags{};
    df_diag_list_t *dp = out_diags ? out_diags : &local_diags;
    if (!out_diags) df_diag_list_init(dp);
    char *raw = nullptr;
    int rc = df_wb_dispatch(core, bus, mod_dir.c_str(), wb_id, action, params_json.c_str(), &raw, dp);
    if (!rc) dump_diags(action, dp);
    bool ok = (rc == 1 && raw && wbhud::json_parse(raw, out_val));
    std::free(raw);
    if (!out_diags) df_diag_list_free(dp);
    return ok;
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

void write_mod_json(const std::string &mod_dir, const char *name, const char *salt)
{
    std::string mj =
        "{\n"
        "  \"name\": \"" + std::string(name) + "\",\n"
        "  \"author\": \"DoomforgeTest\",\n"
        "  \"version\": \"1.0.0\",\n"
        "  \"snapmap-plus\": {\n"
        "    \"format\": 2,\n"
        "    \"salt\": \"" + std::string(salt) + "\"\n"
        "  }\n"
        "}\n";
    write_text_file(mod_dir + "\\mod.json", mj);
}

/* ---------------- Clean-Room Synthetic IDCL v12 + .streamdb + BIM v21 + cswf + idFont ---------------- */

struct SynthIdclEntry {
    std::string type_str;
    std::string name_str;
    std::vector<uint8_t> payload;
    uint16_t comp_mode = 0; /* 0 = raw, 1 = deflate, 2 = oodle kraken */
    uint32_t version = 0;
    uint64_t stream_hash = 0;
};

bool write_synth_idcl_v12(const std::string &out_path, const std::vector<SynthIdclEntry> &items)
{
    const size_t hdr_sz = 0x7Cu;
    const size_t entries_off = hdr_sz;
    const size_t entries_sz = items.size() * 0x90u;

    std::vector<std::string> strs;
    std::vector<uint64_t> path_tuples;
    for (size_t i = 0; i < items.size(); ++i) {
        uint64_t ti = static_cast<uint64_t>(strs.size());
        strs.push_back(items[i].type_str);
        uint64_t ni = static_cast<uint64_t>(strs.size());
        strs.push_back(items[i].name_str);
        path_tuples.push_back(ti);
        path_tuples.push_back(ni);
    }

    std::vector<uint8_t> str_blk;
    put_u64_le(str_blk, static_cast<uint64_t>(strs.size()));
    std::vector<uint8_t> pool;
    for (size_t i = 0; i < strs.size(); ++i) {
        put_u64_le(str_blk, static_cast<uint64_t>(pool.size()));
        pool.insert(pool.end(), strs[i].begin(), strs[i].end());
        pool.push_back(0u);
    }
    str_blk.insert(str_blk.end(), pool.begin(), pool.end());
    while ((str_blk.size() & 7u) != 0u) str_blk.push_back(0u);

    std::vector<uint8_t> path_blk;
    for (uint64_t pt : path_tuples) put_u64_le(path_blk, pt);

    size_t strings_addr = entries_off + entries_sz;
    size_t deps_addr = strings_addr + str_blk.size();
    size_t dep_index_addr = deps_addr;
    size_t path_tuples_addr = dep_index_addr;
    size_t data_base = path_tuples_addr + path_blk.size();
    while ((data_base & 15u) != 0u) data_base++;

    std::vector<uint8_t> out(data_base, 0u);
    std::memcpy(out.data(), "IDCL", 4u);
    wr_u32_at(out, 0x04u, 12u);
    wr_u32_at(out, 0x20u, static_cast<uint32_t>(items.size()));
    wr_u32_at(out, 0x24u, 0u);
    wr_u32_at(out, 0x28u, 0u);
    wr_u32_at(out, 0x2Cu, static_cast<uint32_t>(path_tuples.size()));
    wr_u64_at(out, 0x38u, static_cast<uint64_t>(str_blk.size()));
    wr_u64_at(out, 0x40u, static_cast<uint64_t>(strings_addr));
    wr_u64_at(out, 0x48u, static_cast<uint64_t>(strings_addr + str_blk.size()));
    wr_u64_at(out, 0x50u, static_cast<uint64_t>(entries_off));
    wr_u64_at(out, 0x58u, static_cast<uint64_t>(deps_addr));
    wr_u64_at(out, 0x60u, static_cast<uint64_t>(dep_index_addr));
    wr_u64_at(out, 0x68u, static_cast<uint64_t>(data_base));

    std::memcpy(out.data() + strings_addr, str_blk.data(), str_blk.size());
    std::memcpy(out.data() + path_tuples_addr, path_blk.data(), path_blk.size());

    for (size_t i = 0; i < items.size(); ++i) {
        const uint16_t mode = (items[i].comp_mode == 2u) ? 2u : 0u;
        const std::vector<uint8_t> &payload = items[i].payload;
        uint64_t doff = static_cast<uint64_t>(out.size());
        out.insert(out.end(), payload.begin(), payload.end());
        while ((out.size() & 7u) != 0u) out.push_back(0u);

        size_t row = entries_off + i * 0x90u;
        wr_u64_at(out, row + 0x20u, static_cast<uint64_t>(i * 2u));
        wr_u64_at(out, row + 0x38u, doff);
        wr_u64_at(out, row + 0x40u, static_cast<uint64_t>(payload.size()));
        wr_u64_at(out, row + 0x48u, static_cast<uint64_t>(mode == 2u ? payload.size() * 2u : payload.size()));
        wr_u64_at(out, row + 0x58u, 1000ull + static_cast<uint64_t>(i));
        wr_u64_at(out, row + 0x60u, items[i].stream_hash);
        wr_u32_at(out, row + 0x68u, items[i].version);
        wr_u16_at(out, row + 0x70u, mode);
    }

    return write_bytes_file(out_path, out.data(), out.size());
}

struct SynthStreamEntry {
    uint64_t file_id = 0;
    std::vector<uint8_t> bytes;
};

bool write_synth_streamdb(const std::string &out_path, const std::vector<SynthStreamEntry> &entries)
{
    std::vector<uint8_t> b(0x20u + entries.size() * 16u, 0);
    while (b.size() & 15u) b.push_back(0);
    uint32_t data_off = static_cast<uint32_t>(b.size());
    wr_u64_at(b, 0x00, 0x61C7F32E29C2A550ull);
    wr_u32_at(b, 0x08, data_off);
    wr_u32_at(b, 0x18, static_cast<uint32_t>(entries.size()));
    for (size_t i = 0; i < entries.size(); ++i) {
        while (b.size() & 15u) b.push_back(0);
        uint32_t off16 = static_cast<uint32_t>(b.size() / 16u);
        uint32_t len = static_cast<uint32_t>(entries[i].bytes.size());
        b.insert(b.end(), entries[i].bytes.begin(), entries[i].bytes.end());
        size_t rec = 0x20u + i * 16u;
        wr_u64_at(b, rec + 0, entries[i].file_id);
        wr_u32_at(b, rec + 8, off16);
        wr_u32_at(b, rec + 12, len);
    }
    return write_bytes_file(out_path, b.data(), b.size());
}

std::vector<uint8_t> make_bim_v21(uint32_t w, uint32_t h, uint32_t fmt,
                                  const std::vector<uint8_t> &mip0_pixels,
                                  bool mip0_in_streamdb = false,
                                  const std::vector<uint8_t> *mip1_resident = nullptr)
{
    uint32_t mips = mip1_resident ? 2u : 1u;
    std::vector<uint8_t> b(63, 0);
    b[0] = 'B'; b[1] = 'I'; b[2] = 'M'; b[3] = 21;
    wr_u32_at(b, 4, 0u);
    wr_u32_at(b, 8, 0u);
    wr_u32_at(b, 12, w);
    wr_u32_at(b, 16, h);
    wr_u32_at(b, 20, 1u);
    wr_u32_at(b, 24, mips);
    wr_u32_at(b, 41, fmt);
    wr_u32_at(b, 45, 7u);
    b[55] = mip0_in_streamdb ? 1u : 0u;
    b[59] = mip0_in_streamdb ? 1u : 0u;

    auto append_mip_rec = [&](uint32_t lvl, uint32_t mw, uint32_t mh, uint32_t byte_sz) {
        put_u64_le(b, static_cast<uint64_t>(lvl));
        put_u32_le(b, mw);
        put_u32_le(b, mh);
        put_u32_le(b, 1u);
        put_u32_le(b, byte_sz);
        put_u32_le(b, 0u); /* compressed = 0 (stored raw) */
        put_u32_le(b, byte_sz);
        put_u32_le(b, 0u); /* cum_streamdb */
    };

    append_mip_rec(0u, w, h, static_cast<uint32_t>(mip0_pixels.size()));
    if (mip1_resident) {
        append_mip_rec(1u, std::max(1u, w >> 1), std::max(1u, h >> 1),
                       static_cast<uint32_t>(mip1_resident->size()));
    }
    if (!mip0_in_streamdb) {
        b.insert(b.end(), mip0_pixels.begin(), mip0_pixels.end());
    }
    if (mip1_resident) {
        b.insert(b.end(), mip1_resident->begin(), mip1_resident->end());
    }
    return b;
}

std::vector<uint8_t> make_eternal_idfont_stream(const std::string &dat_path)
{
    const char chars[] = " 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    const uint16_t ng = static_cast<uint16_t>(sizeof(chars) - 1);
    std::vector<uint8_t> b;
    put_u16_be(b, 32u); /* pointSize */
    put_u16_be(b, 26u); /* ascender */
    put_u16_be(b, static_cast<uint16_t>(-6)); /* descender */
    put_u16_be(b, 2u);  /* edgeExpand */
    put_u16_be(b, ng);  /* numGlyphs */
    for (uint16_t i = 0; i < ng; ++i) {
        uint16_t gx = static_cast<uint16_t>((i % 8u) * 8u);
        uint16_t gy = static_cast<uint16_t>((i / 8u) * 8u);
        b.push_back(6u);  /* gw */
        b.push_back(7u);  /* gh */
        b.push_back(6u);  /* top */
        b.push_back(0u);  /* left */
        b.push_back(7u);  /* xSkip */
        b.push_back(0u);  /* pad */
        put_u16_le(b, gx);
        put_u16_le(b, gy);
    }
    for (uint16_t i = 0; i < ng; ++i) {
        put_u32_le(b, static_cast<uint32_t>(static_cast<unsigned char>(chars[i])));
    }
    put_idstr_le(b, dat_path);
    return b;
}

std::vector<uint8_t> make_eternal_cswf_stream(uint32_t rver, bool has_pack_image)
{
    std::vector<uint8_t> b;
    b.push_back(0u); /* flags */
    put_f32_be(b, 1920.0f);
    put_f32_be(b, 1080.0f);
    put_u16_be(b, static_cast<uint16_t>(60u * 256u));
    put_f32_be(b, 10.0f);
    b.push_back(has_pack_image ? 1u : 0u);
    put_u32_be(b, has_pack_image ? 64u : 0u);
    put_u32_be(b, has_pack_image ? 64u : 0u);
    b.push_back(0u); /* b[24] surfaceFlags -> 25-byte cswf header */

    /* main_sprite */
    put_u16_be(b, 1u); /* frame_count */
    put_u32_be(b, 1u); /* off_count */
    put_u32_be(b, 0u); /* frame 0 offset */
    put_u32_be(b, 1u); /* nlabels */
    put_u32_be(b, 0u);
    put_idstr_le(b, "hud_idle");
    put_u32_be(b, 1u); /* ncmds */
    put_u32_be(b, 26u); /* TagPlaceObject2 */
    put_u32_be(b, 6u);
    b.insert(b.end(), { 0x06, 0x00, 0x01, 0x00, 0x01, 0x00 });
    put_u32_be(b, 0u); /* ninit */
    put_idstr_le(b, "");
    if (rver >= 9u) {
        b.insert(b.end(), 17u, 0u); /* scale9Grid */
    }

    /* Dictionary: [0]=NULL, [1]=SHAPE (1 green/orange triangle), [2]=EDITTEXT */
    put_u32_be(b, 3u);
    put_u32_be(b, 0u); /* kind 0 = NULL */

    /* kind 2 = SHAPE (startBounds 16B + endBounds 16B + nfills 4B = 36B) */
    put_u32_be(b, 2u);
    put_f32_be(b, -32.0f); put_f32_be(b, -32.0f);
    put_f32_be(b, 32.0f);  put_f32_be(b, 32.0f);
    put_f32_be(b, -32.0f); put_f32_be(b, -32.0f);
    put_f32_be(b, 32.0f);  put_f32_be(b, 32.0f);
    put_u32_be(b, 1u); /* nfills = 1 */
    {
        std::vector<uint8_t> style(59u, 0u);
        style[0] = 0u; /* solid fill */
        style[2] = 64u; style[3] = 240u; style[4] = 172u; style[5] = 245u; /* RGBA */
        style[58] = 0u; /* ngrad = 0 */
        b.insert(b.end(), style.begin(), style.end());
        b.insert(b.end(), 6u, 0u); /* 0*10 + 6 bytes (bitmap_id = 0) */
        put_u32_be(b, 3u); /* nv1 = 3 */
        put_f32_be(b, 0.0f);   put_f32_be(b, -28.0f);
        put_f32_be(b, 28.0f);  put_f32_be(b, 24.0f);
        put_f32_be(b, -28.0f); put_f32_be(b, 24.0f);
        put_u32_be(b, 0u); /* nv2 = 0 */
        put_u32_be(b, 3u); /* ni = 3 */
        put_u16_be(b, 0u); put_u16_be(b, 1u); put_u16_be(b, 2u);
    }
    put_u32_be(b, 0u); /* nlines = 0 */

    /* kind 7 = EDITTEXT */
    put_u32_be(b, 7u);
    {
        std::vector<uint8_t> et;
        put_f32_be(et, 0.0f); put_f32_be(et, 0.0f);
        put_f32_be(et, 220.0f); put_f32_be(et, 48.0f);
        et.resize(42u, 0u);
        et[22] = 0u; et[23] = 28u; /* font_height = 28 */
        et[24] = 255u; et[25] = 255u; et[26] = 255u; et[27] = 255u;
        b.insert(b.end(), et.begin(), et.end());
        put_idstr_le(b, "ammo_count");
        put_idstr_le(b, "24");
    }
    return b;
}

std::vector<uint8_t> make_minimal_raw_fws_swf()
{
    /* Minimal uncompressed FWS v9 SWF with ShowFrame (tag 1) + End (tag 0) */
    std::vector<uint8_t> body;
    /* RECT 0..1280x720 twips: 5-bit Nbits=16 -> 5 + 64 = 69 bits -> 9 bytes */
    body.insert(body.end(), 9u, 0u);
    put_u16_le(body, static_cast<uint16_t>(60u << 8)); /* frame rate */
    put_u16_le(body, 1u); /* frame count */
    put_u16_le(body, static_cast<uint16_t>(1u << 6)); /* ShowFrame tag=1, len=0 */
    put_u16_le(body, 0u); /* End tag=0 */

    std::vector<uint8_t> swf = { 'F', 'W', 'S', 9u };
    put_u32_le(swf, static_cast<uint32_t>(8u + body.size()));
    swf.insert(swf.end(), body.begin(), body.end());
    return swf;
}

std::vector<uint8_t> make_rgba_checker(uint32_t w, uint32_t h, uint8_t r0, uint8_t g0, uint8_t b0)
{
    std::vector<uint8_t> px(static_cast<size_t>(w) * static_cast<size_t>(h) * 4u, 0u);
    for (uint32_t y = 0; y < h; ++y) {
        for (uint32_t x = 0; x < w; ++x) {
            size_t o = (static_cast<size_t>(y) * w + x) * 4u;
            bool on = (((x / 4u) + (y / 4u)) & 1u) == 0u;
            px[o + 0] = on ? r0 : static_cast<uint8_t>(r0 / 3u);
            px[o + 1] = on ? g0 : static_cast<uint8_t>(g0 / 3u);
            px[o + 2] = on ? b0 : static_cast<uint8_t>(b0 / 3u);
            px[o + 3] = on ? 255u : 180u;
        }
    }
    return px;
}

std::string locate_doomforge_exe()
{
    static const char *const kCands[] = {
        "..\\build\\doomforge.exe",
        "build\\doomforge.exe",
        "..\\..\\build\\doomforge.exe"
    };
    for (const char *c : kCands) {
        if (file_exists_nonempty(c)) return c;
    }
    return "";
}

bool run_cli_capture(const std::string &cmd_line, std::string &out_stdout, DWORD &out_exit)
{
    out_stdout.clear();
    out_exit = 999;

    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;
    HANDLE rd = nullptr, wr = nullptr;
    if (!CreatePipe(&rd, &wr, &sa, 0)) return false;
    SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0);

    STARTUPINFOA si{};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdOutput = wr;
    si.hStdError = wr;
    si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);

    PROCESS_INFORMATION pi{};
    std::vector<char> mut_cmd(cmd_line.begin(), cmd_line.end());
    mut_cmd.push_back('\0');
    BOOL ok = CreateProcessA(nullptr, mut_cmd.data(), nullptr, nullptr, TRUE,
                             CREATE_NO_WINDOW, nullptr, nullptr, &si, &pi);
    CloseHandle(wr);
    if (!ok) {
        CloseHandle(rd);
        return false;
    }

    char buf[4096];
    DWORD got = 0;
    while (ReadFile(rd, buf, sizeof(buf), &got, nullptr) && got > 0) {
        out_stdout.append(buf, got);
    }
    CloseHandle(rd);
    WaitForSingleObject(pi.hProcess, 30000);
    GetExitCodeProcess(pi.hProcess, &out_exit);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return true;
}

bool run_mcp_session(const std::string &exe_path, const std::string &stdin_lines, std::string &out_stdout)
{
    out_stdout.clear();
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;

    HANDLE in_rd = nullptr, in_wr = nullptr;
    HANDLE out_rd = nullptr, out_wr = nullptr;
    if (!CreatePipe(&in_rd, &in_wr, &sa, 0)) return false;
    if (!CreatePipe(&out_rd, &out_wr, &sa, 0)) { CloseHandle(in_rd); CloseHandle(in_wr); return false; }
    SetHandleInformation(in_wr, HANDLE_FLAG_INHERIT, 0);
    SetHandleInformation(out_rd, HANDLE_FLAG_INHERIT, 0);

    STARTUPINFOA si{};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = in_rd;
    si.hStdOutput = out_wr;
    si.hStdError = GetStdHandle(STD_ERROR_HANDLE);

    std::string cmd = "\"" + exe_path + "\" mcp";
    std::vector<char> mut(cmd.begin(), cmd.end());
    mut.push_back('\0');
    PROCESS_INFORMATION pi{};
    BOOL ok = CreateProcessA(nullptr, mut.data(), nullptr, nullptr, TRUE,
                             CREATE_NO_WINDOW, nullptr, nullptr, &si, &pi);
    CloseHandle(in_rd);
    CloseHandle(out_wr);
    if (!ok) {
        CloseHandle(in_wr);
        CloseHandle(out_rd);
        return false;
    }

    DWORD wrote = 0;
    WriteFile(in_wr, stdin_lines.data(), static_cast<DWORD>(stdin_lines.size()), &wrote, nullptr);
    CloseHandle(in_wr);

    char buf[4096];
    DWORD got = 0;
    while (ReadFile(out_rd, buf, sizeof(buf), &got, nullptr) && got > 0) {
        out_stdout.append(buf, got);
    }
    CloseHandle(out_rd);
    WaitForSingleObject(pi.hProcess, 30000);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return true;
}

} /* namespace */

int main(int argc, char **argv)
{
    const char *explicit_doom = nullptr;
    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--doom") == 0 && i + 1 < argc) explicit_doom = argv[++i];
    }

    char tmp_dir[MAX_PATH] = { 0 };
    GetTempPathA(MAX_PATH, tmp_dir);
    std::string work_root = std::string(tmp_dir) + "df_hud_routes_test_" +
                            std::to_string(GetCurrentProcessId()) + "_" + std::to_string(GetTickCount());
    remove_tree_recursive(work_root);
    ensure_dir_tree(work_root);

    df_core_ctx_t core{};
    df_diag_list_t init_diags{};
    df_diag_list_init(&init_diags);
    CHECK(df_core_init(&core, explicit_doom, nullptr, &init_diags) == 1, "Initialized df_core_ctx_t");
    df_diag_list_free(&init_diags);

    /* =========================================================================
     * TEST 1: Missing Oodle Kraken Codec DLL Honest Diagnostic (Zero Fabrication)
     * ========================================================================= */
    {
        std::string no_oodle_dir = work_root + "\\no_oodle_eternal";
        std::string mod_fail = work_root + "\\mod_no_oodle";
        write_mod_json(mod_fail, "No Oodle Diagnostic Mod", "noodl001");

        SynthIdclEntry kraken_ent;
        kraken_ent.type_str = "image";
        kraken_ent.name_str = "textures/swf_images/hud/kraken_only_icon.tga";
        kraken_ent.payload = { 0x8C, 0x06, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05 };
        kraken_ent.comp_mode = 2; /* Oodle Kraken */
        CHECK(write_synth_idcl_v12(no_oodle_dir + "\\base\\gameresources.resources", { kraken_ent }),
              "Test 1: wrote synthetic Kraken-compressed IDCL v12 archive");

        std::string bogus_dll = work_root + "\\does_not_exist\\oo2core_99_win64.dll";
        SetEnvironmentVariableA("DOOMFORGE_OODLE_LIBRARY", bogus_dll.c_str());
        SetEnvironmentVariableA("OODLE_LIBRARY", bogus_dll.c_str());
        imp_oodle_reset_for_tests();

        df_import_ui_req_t req{};
        req.game_kind = "eternal";
        req.source_root = no_oodle_dir.c_str();
        req.asset_id = "textures/swf_images/hud/kraken_only_icon.tga";
        req.into_mod_dir = mod_fail.c_str();
        req.as_name = "kraken_icon";
        df_import_ui_report_t rep{};
        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        int rc = df_import_ui_element(&core, &req, &rep, &diags);
        CHECK(rc == 0, "Test 1: Kraken stream without Oodle DLL fails honestly (zero fabrication)");
        CHECK(diag_has_code(&diags, "DF_IMPORT_OODLE_UNAVAILABLE"),
              "Test 1: emitted DF_IMPORT_OODLE_UNAVAILABLE diagnostic");
        CHECK(!file_exists_nonempty(mod_fail + "\\images\\hud\\kraken_icon.bimage"),
              "Test 1: zero fabricated placeholder .bimage written on codec failure");
        df_diag_list_free(&diags);

        SetEnvironmentVariableA("DOOMFORGE_OODLE_LIBRARY", nullptr);
        SetEnvironmentVariableA("OODLE_LIBRARY", nullptr);
        imp_oodle_reset_for_tests();
    }

    /* =========================================================================
     * TEST 2: Clean-Room Synthetic IDCL v12 + .streamdb + DOOM 3 + Raw SWF UI Extraction
     * ========================================================================= */
    std::string synth_eternal_dir = work_root + "\\synth_eternal";
    std::string mod_routes = work_root + "\\mod_routes";
    write_mod_json(mod_routes, "Three HUD Routes Mod", "hudrt001");

    {
        /* 1. Streamed BIM v21 icon whose 32x32 mip0 lives in .streamdb while 16x16 mip1 is resident */
        uint64_t icon_stream_hash = 0x0112233445566778ull;
        std::vector<uint8_t> icon_mip0 = make_rgba_checker(32, 32, 48, 224, 168);
        std::vector<uint8_t> icon_mip1 = make_rgba_checker(16, 16, 48, 224, 168);
        std::vector<uint8_t> icon_bim = make_bim_v21(32, 32, 3u /* RGBA8 */, icon_mip0, true, &icon_mip1);

        /* 2. Resident BIM v21 reticle */
        std::vector<uint8_t> ret_mip0 = make_rgba_checker(32, 32, 255, 96, 48);
        std::vector<uint8_t> ret_bim = make_bim_v21(32, 32, 3u /* RGBA8 */, ret_mip0, false, nullptr);

        /* 3. Eternal idFont + Alpha8 SDF atlas (64x64) */
        std::vector<uint8_t> font_alpha(64u * 64u, 24u);
        for (uint32_t gy = 0; gy < 64u; ++gy) {
            for (uint32_t gx = 0; gx < 64u; ++gx) {
                if ((gx % 8u) >= 1u && (gx % 8u) <= 5u && (gy % 8u) >= 1u && (gy % 8u) <= 6u) {
                    font_alpha[gy * 64u + gx] = 215u; /* inside SDF glyph contour > 128 */
                }
            }
        }
        std::vector<uint8_t> font_atlas_bim = make_bim_v21(64, 64, 5u /* ALPHA8 */, font_alpha, false, nullptr);
        std::vector<uint8_t> idfont_bytes = make_eternal_idfont_stream("generated/font/fonts/synth_hud/32_df.dat");

        /* 4. Eternal cswf v8 with packed atlas + cswf v9 pure-vector shape */
        std::vector<uint8_t> cswf_v8 = make_eternal_cswf_stream(8u, true);
        std::vector<uint8_t> cswf_v8_atlas = make_bim_v21(64, 64, 3u /* RGBA8 */, make_rgba_checker(64, 64, 96, 180, 255));
        std::vector<uint8_t> cswf_v9_vec = make_eternal_cswf_stream(9u, false);

        /* 5. Eternal material2 decl referencing the streamed icon */
        std::string mat2_txt =
            "{\n"
            "    inherit = \"template/guiblend\";\n"
            "    parms = {\n"
            "        transmap = {\n"
            "            filePath = \"textures/swf_images/hud/synth_ability_icon.tga\";\n"
            "        }\n"
            "    }\n"
            "}\n";

        std::vector<SynthIdclEntry> idcl_items = {
            { "image",     "textures/swf_images/hud/synth_ability_icon.tga$streamed", icon_bim, 0u, 21u, icon_stream_hash },
            { "image",     "textures/guis/reticles/synth_marauder_reticle.tga",       ret_bim,  0u, 21u, 0ull },
            { "font",      "fonts/synth_hud.font",                                    idfont_bytes, 0u, 1u, 0ull },
            { "image",     "generated/font/fonts/synth_hud/32_df.tga",                font_atlas_bim, 0u, 21u, 0ull },
            { "cswf",      "swf/hud/synth_dash.swf",                                  cswf_v8, 0u, 8u, 0ull },
            { "image",     "generated/swf/hud/synth_dash.bimage",                     cswf_v8_atlas, 0u, 21u, 0ull },
            { "cswf",      "swf/hud/synth_vector_reticle.swf",                        cswf_v9_vec, 0u, 9u, 0ull },
            { "material2", "materials/hud/synth_mat2.decl",                           std::vector<uint8_t>(mat2_txt.begin(), mat2_txt.end()), 0u, 1u, 0ull }
        };
        CHECK(write_synth_idcl_v12(synth_eternal_dir + "\\base\\gameresources.resources", idcl_items),
              "Test 2: wrote synthetic IDCL v12 UI archive");

        SynthStreamEntry sdb_mip0;
        sdb_mip0.file_id = (icon_stream_hash << 4) | 2ull; /* mip_count == 2 -> low nibble 2 */
        sdb_mip0.bytes = icon_mip0;
        CHECK(write_synth_streamdb(synth_eternal_dir + "\\base\\gameresources.streamdb", { sdb_mip0 }),
              "Test 2: wrote synthetic .streamdb for mip0 high-res UI icon");

        /* Catalog scan */
        char *cat_json = nullptr;
        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        int ok = df_import_list_ui_catalog(&core, "eternal", synth_eternal_dir.c_str(), nullptr, nullptr,
                                           &cat_json, &diags);
        wbhud::JVal cat_val;
        bool parsed_cat = (ok == 1 && cat_json && wbhud::json_parse(cat_json, cat_val));
        const wbhud::JVal *cat_items = parsed_cat ? cat_val.get("items") : nullptr;
        CHECK(parsed_cat && cat_items && cat_items->is_arr() && cat_items->arr.size() >= 6u,
              "Test 2: df_import_list_ui_catalog discovered all synthetic Eternal UI assets");
        std::free(cat_json);
        df_diag_list_free(&diags);

        auto run_ui_import = [&](const char *res_path, const char *slug, int emit_xhair) -> df_import_ui_report_t {
            df_import_ui_req_t req{};
            req.game_kind = "eternal";
            req.source_root = synth_eternal_dir.c_str();
            req.asset_id = res_path;
            req.into_mod_dir = mod_routes.c_str();
            req.as_name = slug;
            req.emit_crosshair_decl = emit_xhair;
            df_import_ui_report_t rep{};
            df_diag_list_t d{};
            df_diag_list_init(&d);
            int r = df_import_ui_element(&core, &req, &rep, &d);
            if (!r) dump_diags(slug, &d);
            CHECK(r == 1, res_path);
            df_diag_list_free(&d);
            return rep;
        };

        /* Import streamed icon (verifies .streamdb mip0 32x32 resolution rather than 16x16 resident mip1!) */
        auto r_icon = run_ui_import("textures/swf_images/hud/synth_ability_icon.tga$streamed", "synth_icon", 0);
        CHECK(r_icon.width == 32 && r_icon.height == 32,
              "Test 2: streamed BIM v21 icon decoded full 32x32 mip0 from .streamdb");
        CHECK(file_exists_nonempty(mod_routes + "\\images\\hud\\synth_icon.bimage") &&
              file_exists_nonempty(mod_routes + "\\materials\\hud\\synth_icon.decl"),
              "Test 2: cooked Rule-46 images/hud/synth_icon.bimage + materials/hud/synth_icon.decl");

        /* Import reticle (+ player/crosshairs/*.decl) */
        auto r_ret = run_ui_import("textures/guis/reticles/synth_marauder_reticle.tga", "synth_ret", 1);
        CHECK(std::strcmp(r_ret.ui_category, "reticle") == 0, "Test 2: categorized reticle asset");
        CHECK(file_exists_nonempty(mod_routes + "\\player\\crosshairs\\synth_ret.decl"),
              "Test 2: emitted player/crosshairs/synth_ret.decl");

        /* Import idFont -> fonts/synth_hud.json + fonts/synth_hud.png */
        auto r_font = run_ui_import("fonts/synth_hud.font", "synth_hud", 0);
        CHECK(r_font.glyph_count >= 60, "Test 2: imported Eternal idFont glyph table");
        std::string fjson = read_text_file(mod_routes + "\\fonts\\synth_hud.json");
        CHECK(fjson.find("\"texture\": \"fonts/synth_hud.png\"") != std::string::npos &&
              file_exists_nonempty(mod_routes + "\\fonts\\synth_hud.png"),
              "Test 2: emitted modfont.c-compatible fonts/synth_hud.json + fonts/synth_hud.png");

        /* Import cswf v8 (packed atlas) and cswf v9 (pure vector shape rasterizer) */
        auto r_swf8 = run_ui_import("swf/hud/synth_dash.swf", "synth_dash", 0);
        CHECK(file_exists_nonempty(mod_routes + "\\.studio\\huds\\synth_dash.ui.json") &&
              r_swf8.material_path[0] != '\0',
              "Test 2: imported Eternal cswf v8 layout + packed atlas material");

        auto r_swf9 = run_ui_import("swf/hud/synth_vector_reticle.swf", "synth_vec", 0);
        CHECK(file_exists_nonempty(mod_routes + "\\.studio\\huds\\synth_vec.ui.json") &&
              r_swf9.material_path[0] != '\0',
              "Test 2: imported Eternal cswf v9 layout + rasterized vector shape material");

        /* Import material2 decl */
        auto r_mat2 = run_ui_import("materials/hud/synth_mat2.decl", "synth_mat2", 0);
        (void)r_mat2;
        CHECK(file_exists_nonempty(mod_routes + "\\materials\\hud\\synth_mat2.decl"),
              "Test 2: imported Eternal GUI material2 decl and resolved texture");

        /* Also test Raw FWS SWF UI import */
        std::string raw_swf_path = work_root + "\\raw_ui_widget.swf";
        auto fws = make_minimal_raw_fws_swf();
        CHECK(write_bytes_file(raw_swf_path, fws.data(), fws.size()), "Test 2: wrote minimal raw FWS SWF");
        {
            df_import_ui_req_t sreq{};
            sreq.game_kind = "raw_swf";
            sreq.source_root = raw_swf_path.c_str();
            sreq.asset_id = "raw_ui_widget.swf";
            sreq.into_mod_dir = mod_routes.c_str();
            sreq.as_name = "raw_fws_hud";
            df_import_ui_report_t srep{};
            df_diag_list_t sd{};
            df_diag_list_init(&sd);
            CHECK(df_import_ui_element(&core, &sreq, &srep, &sd) == 1 &&
                  file_exists_nonempty(mod_routes + "\\.studio\\huds\\raw_fws_hud.ui.json"),
                  "Test 2: imported raw SWF into .studio/huds/raw_fws_hud.ui.json");
            df_diag_list_free(&sd);
        }
    }

    /* =========================================================================
     * TEST 3: All Three HUD Authoring Routes End-to-End + 7-Layer Audit + 2-Peer Sim
     * ========================================================================= */
    {
        /* Route 1: Custom Primitives Theme binding Route 3 imported font, icon & reticle */
        std::string r1_params =
            "{"
            "  \"recipe\": {"
            "    \"name\": \"eternal_visor\","
            "    \"title\": \"Eternal Tactical Visor\","
            "    \"font_name\": \"synth_hud\","
            "    \"reticle_style\": \"praetor_chevron\","
            "    \"reticle_material\": \"materials/hud/synth_ret\","
            "    \"emit_player_hud_decl\": true,"
            "    \"visor_tilt_enabled\": true,"
            "    \"widgets\": ["
            "      { \"id\": \"hp_bar\", \"kind\": \"bar\", \"label\": \"Vitals\", \"anchor\": \"bottom_left\", \"binding\": \"health_armor\", \"offset_x\": 64, \"offset_y\": -48, \"w\": 320, \"h\": 56 },"
            "      { \"id\": \"ab_icon\", \"kind\": \"image\", \"label\": \"Ability\", \"anchor\": \"bottom_right\", \"binding\": \"equipment_charge\", \"material\": \"materials/hud/synth_icon\", \"offset_x\": -360, \"offset_y\": -48, \"w\": 72, \"h\": 72 },"
            "      { \"id\": \"ammo_txt\", \"kind\": \"text\", \"label\": \"Ammo\", \"anchor\": \"bottom_right\", \"binding\": \"ammo_fuel\", \"font\": \"synth_hud\", \"offset_x\": -64, \"offset_y\": -48, \"w\": 240, \"h\": 56 }"
            "    ]"
            "  }"
            "}";
        wbhud::JVal r1_res;
        CHECK(call_wb_json(&core, nullptr, mod_routes, "hud", "cook_hud", r1_params, r1_res),
              "Test 3a: Route 1 cook_hud succeeded with imported Route 3 font, reticle, and icon");
        CHECK(file_exists_nonempty(mod_routes + "\\player\\huds\\eternal_visor.decl"),
              "Test 3a: Route 1 emitted player/huds/eternal_visor.decl for Player HUD node");

        std::string r1_lua = read_text_file(mod_routes + "\\scripts\\hud_eternal_visor.lua");
        CHECK(r1_lua.find("hud.register_theme(\"eternal_visor\"") != std::string::npos &&
              r1_lua.find("hud.set_widget") == std::string::npos &&
              r1_lua.find("hud.box") == std::string::npos,
              "Test 3a: Route 1 generated Lua uses real hud.register_theme SDK (zero hud.set_widget/hud.box)");

        /* Route 2: DOOM 2016 Default HUD Native Bindings (Weapon, Playable Demon, Equipment) */
        std::string mod_native = work_root + "\\mod_native_only";
        write_mod_json(mod_native, "Default HUD Native Bindings Mod", "natvd001");
        /* Copy imported icon into mod_native via Route 3 workbench RPC! */
        {
            wbhud::JVal imp_res;
            std::string imp_p = "{\"game\":\"eternal\",\"source_path\":\"" + json_escape(synth_eternal_dir) +
                                "\",\"resource_path\":\"textures/swf_images/hud/synth_ability_icon.tga$streamed\","
                                "\"out_slug\":\"native_slot_icon\",\"emit_crosshair_decl\":false}";
            CHECK(call_wb_json(&core, nullptr, mod_native, "hud", "import_ui_element", imp_p, imp_res),
                  "Test 3b: Route 3 import_ui_element workbench RPC populated icon for Route 2");
        }

        const char *kNativeRecipes[3] = {
            "{\"recipe\":{\"name\":\"ssg_default\",\"title\":\"Lucifer SSG\",\"target_kind\":\"weapon\","
            "\"channel\":\"this_channel_is_way_too_long_for_14_chars\",\"weapon_decl\":\"entities/weapons/ssg\","
            "\"readout_mode\":\"magazine\",\"icon_material\":\"materials/hud/native_slot_icon\",\"clip_size\":2,\"max_reserve\":24}}",

            "{\"recipe\":{\"name\":\"marauder_default\",\"title\":\"Playable Marauder\",\"target_kind\":\"demon\","
            "\"demon_id\":\"marauder\",\"icon_material\":\"materials/hud/native_slot_icon\",\"max_health\":600,\"rune_duration_s\":45}}",

            "{\"recipe\":{\"name\":\"belch_default\",\"title\":\"Flame Belch\",\"target_kind\":\"equipment\","
            "\"equipment_id\":\"flame_belch\",\"slot\":\"shoulder\",\"icon_material\":\"materials/hud/native_slot_icon\",\"max_charges\":2,\"bind_hint\":\"R\"}}"
        };
        for (int ni = 0; ni < 3; ++ni) {
            wbhud::JVal nres;
            CHECK(call_wb_json(&core, nullptr, mod_native, "hud", "cook_native_hud", kNativeRecipes[ni], nres),
                  "Test 3b: Route 2 cook_native_hud succeeded");
            CHECK(nres.bool_or("requires_player_hud_node", true) == false,
                  "Test 3b: Route 2 reports requires_player_hud_node == false");
        }
        CHECK(!file_exists_nonempty(mod_native + "\\player\\huds\\ssg_default.decl"),
              "Test 3b: Route 2 emits zero player/huds/*.decl (drives stock Default HUD)");

        std::string wpn_lua = read_text_file(mod_native + "\\scripts\\hud_native_ssg_default.lua");
        std::string dmn_lua = read_text_file(mod_native + "\\scripts\\hud_native_marauder_default.lua");
        std::string eqp_lua = read_text_file(mod_native + "\\scripts\\hud_native_belch_default.lua");
        CHECK(wpn_lua.find("hud.publish_weapon") != std::string::npos &&
              dmn_lua.find("hud.publish_demon") != std::string::npos &&
              eqp_lua.find("hud.publish_equipment") != std::string::npos,
              "Test 3b: Route 2 scripts emit hud.publish_weapon, hud.publish_demon, and hud.publish_equipment");

        /* Add a host-authoritative player_spawn script setting net_vars read by the 3 Default-HUD state callbacks */
        write_text_file(mod_native + "\\scripts\\main.lua",
            "api = 1\n"
            "on.player_spawn(function(p)\n"
            "    if net.is_host() and p and p.set_net_var then\n"
            "        p:set_net_var(\"sh_playable\", \"marauder\")\n"
            "        p:set_net_var(\"eq_flame_belch_chg\", 2)\n"
            "    end\n"
            "end)\n");

        /* 7-layer audit & 2-peer simulation on Route 1 + Route 3 mod (includes modfont.c font build!) */
        {
            df_audit_opts_t aopts{};
            aopts.check_coop = 1;
            aopts.max_layer = 7;
            df_audit_report_t arep{};
            df_diag_list_t adiags{};
            df_diag_list_init(&adiags);
            int aok = df_audit_mod(&core, mod_routes.c_str(), &aopts, &arep, &adiags);
            if (!aok) dump_diags("Route1+3_Audit", &adiags);
            CHECK(aok == 1 && adiags.error_count == 0 && adiags.warning_count == 0,
                  "Test 3c: Route 1 + Route 3 mod (with imported idFont, reticle, icon) passed 7-layer audit with 0 errors and 0 warnings");
            df_diag_list_free(&adiags);
        }

        /* 7-layer audit & 2-peer simulation on Route 2 Default-HUD mod */
        {
            df_audit_opts_t aopts{};
            aopts.check_coop = 1;
            aopts.max_layer = 7;
            df_audit_report_t arep{};
            df_diag_list_t adiags{};
            df_diag_list_init(&adiags);
            int aok = df_audit_mod(&core, mod_native.c_str(), &aopts, &arep, &adiags);
            if (!aok) dump_diags("Route2_Audit", &adiags);
            CHECK(aok == 1 && adiags.error_count == 0 && adiags.warning_count == 0,
                  "Test 3d: Route 2 Default-HUD mod (weapon + demon + equipment) passed 7-layer audit & 2-peer sim with 0 errors");
            df_diag_list_free(&adiags);
        }

        /* Route 1 missing Player HUD decl warning check */
        {
            std::string mod_nodecl = work_root + "\\mod_theme_no_decl";
            write_mod_json(mod_nodecl, "Theme Missing Decl Mod", "nodcl001");
            wbhud::JVal res_nd;
            df_diag_list_t wdiags{};
            df_diag_list_init(&wdiags);
            CHECK(call_wb_json(&core, nullptr, mod_nodecl, "hud", "cook_hud",
                               "{\"recipe\":{\"name\":\"orphan_theme\",\"emit_player_hud_decl\":false}}",
                               res_nd, &wdiags),
                  "Test 3e: cook_hud with emit_player_hud_decl=false succeeded with warning");
            CHECK(diag_has_code(&wdiags, "WBHUD_THEME_MISSING_PLAYER_HUD_DECL"),
                  "Test 3e: cook_hud emitted WBHUD_THEME_MISSING_PLAYER_HUD_DECL warning");
            df_diag_list_free(&wdiags);

            df_audit_opts_t aopts{ 0, 0, 0, 2 };
            df_audit_report_t arep{};
            df_diag_list_t adiags{};
            df_diag_list_init(&adiags);
            df_audit_mod(&core, mod_nodecl.c_str(), &aopts, &arep, &adiags);
            CHECK(diag_has_code(&adiags, "L2_HUD_THEME_MISSING_DECL"),
                  "Test 3e: Layer 2 audit emitted L2_HUD_THEME_MISSING_DECL warning when player/huds/*.decl is missing");
            df_diag_list_free(&adiags);
        }
    }

    /* =========================================================================
     * TEST 4: Layer 2 Audit Rule Flagging Ungated Player-HUD Painting & Bad APIs
     * ========================================================================= */
    {
        auto audit_single_lua = [&](const char *tag, const char *lua_src, df_diag_list_t *out_d) -> int {
            std::string mdir = work_root + "\\" + tag;
            write_mod_json(mdir, tag, "audhd001");
            write_text_file(mdir + "\\scripts\\main.lua", lua_src);
            df_audit_opts_t aopts{ 0, 0, 0, 2 };
            df_audit_report_t arep{};
            df_diag_list_init(out_d);
            return df_audit_mod(&core, mdir.c_str(), &aopts, &arep, out_d);
        };

        /* 4a. Ungated on.hud_paint drawing 2D HUD primitives on Default HUD */
        {
            df_diag_list_t d{};
            int ok = audit_single_lua("mod_ungated_paint",
                "api = 1\n"
                "on.hud_paint(\"always_on_bad\", function(h)\n"
                "    h.rect(32, 32, 240, 40, 255, 64, 32, 220)\n"
                "end)\n", &d);
            CHECK(ok == 0 && diag_has_code(&d, "L2_HUD_PAINT_UNGATED"),
                  "Test 4a: Layer 2 audit flagged ungated on.hud_paint 2D primitive painting (L2_HUD_PAINT_UNGATED)");
            df_diag_list_free(&d);
        }

        /* 4b. Ungated stock HUD suppression in on.tick */
        {
            df_diag_list_t d{};
            int ok = audit_single_lua("mod_ungated_hide",
                "api = 1\n"
                "on.tick(function()\n"
                "    ui.hide_widget(\"health\", true)\n"
                "end)\n", &d);
            CHECK(ok == 0 && diag_has_code(&d, "L2_HUD_PAINT_UNGATED"),
                  "Test 4b: Layer 2 audit flagged ungated ui.hide_widget outside a Player HUD theme");
            df_diag_list_free(&d);
        }

        /* 4c. Nonexistent legacy hud.set_widget / hud.box APIs */
        {
            df_diag_list_t d{};
            int ok = audit_single_lua("mod_bad_hud_api",
                "api = 1\n"
                "on.player_spawn(function()\n"
                "    hud.set_widget(\"hp\", { visible = true })\n"
                "end)\n", &d);
            CHECK(ok == 0 && diag_has_code(&d, "L2_HUD_NONEXISTENT_API"),
                  "Test 4c: Layer 2 audit flagged nonexistent hud.set_widget call (L2_HUD_NONEXISTENT_API)");
            df_diag_list_free(&d);
        }

        /* 4d. Properly gated on.hud_paint checking ui.player_hud() passes cleanly */
        {
            df_diag_list_t d{};
            int ok = audit_single_lua("mod_gated_paint_ok",
                "api = 1\n"
                "on.hud_paint(\"gated_custom\", function(h)\n"
                "    local cfg = ui.player_hud()\n"
                "    if not cfg or cfg.theme == \"default\" or cfg.theme == \"hidden\" then return end\n"
                "    h.rect(32, 32, 240, 40, 64, 220, 160, 220)\n"
                "end)\n", &d);
            CHECK(ok == 1 && d.error_count == 0,
                  "Test 4d: on.hud_paint gated on ui.player_hud() passes Layer 2 audit cleanly");
            df_diag_list_free(&d);
        }
    }

    /* =========================================================================
     * TEST 5: Headless CLI --json & MCP Server Tool Parity
     * ========================================================================= */
    {
        std::string exe = locate_doomforge_exe();
        CHECK(!exe.empty(), "Test 5: located build/doomforge.exe");
        if (!exe.empty()) {
            std::string mod_cli = work_root + "\\mod_cli_mcp";
            write_mod_json(mod_cli, "CLI and MCP HUD Mod", "climcp01");

            std::string out_txt;
            DWORD ec = 0;

            /* 5a. doomforge import ui-catalog eternal --source <dir> --json */
            CHECK(run_cli_capture("\"" + exe + "\" import ui-catalog eternal --source \"" +
                                  synth_eternal_dir + "\" --json", out_txt, ec) &&
                  ec == 0 && out_txt.find("\"ok\":true") != std::string::npos &&
                  out_txt.find("synth_marauder_reticle.tga") != std::string::npos,
                  "Test 5a: headless CLI `doomforge import ui-catalog --json` listed UI catalog");

            /* 5b. doomforge import ui eternal <asset> --source <dir> --into <mod> --as cli_ret --crosshair --json */
            CHECK(run_cli_capture("\"" + exe + "\" import ui eternal textures/guis/reticles/synth_marauder_reticle.tga --source \"" +
                                  synth_eternal_dir + "\" --into \"" + mod_cli + "\" --as cli_ret --crosshair --json",
                                  out_txt, ec) &&
                  ec == 0 && out_txt.find("\"ok\":true") != std::string::npos &&
                  file_exists_nonempty(mod_cli + "\\materials\\hud\\cli_ret.decl"),
                  "Test 5b: headless CLI `doomforge import ui --json` extracted reticle into mod");

            /* 5c. doomforge hud cook-native <mod> --name cli_wpn --target weapon --mode heat --icon materials/hud/cli_ret --json */
            CHECK(run_cli_capture("\"" + exe + "\" hud cook-native \"" + mod_cli +
                                  "\" --name cli_wpn --target weapon --mode heat --icon materials/hud/cli_ret --json",
                                  out_txt, ec) &&
                  ec == 0 && out_txt.find("\"ok\":true") != std::string::npos &&
                  file_exists_nonempty(mod_cli + "\\scripts\\hud_native_cli_wpn.lua"),
                  "Test 5c: headless CLI `doomforge hud cook-native --json` emitted Route 2 binding");

            /* 5d. MCP tools doomforge_hud_studio + doomforge_import_asset */
            std::string mcp_in =
                "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":{}}\n"
                "{\"jsonrpc\":\"2.0\",\"id\":2,\"method\":\"tools/call\",\"params\":{\"name\":\"doomforge_import_asset\",\"arguments\":{"
                "\"op\":\"ui_catalog\",\"game_kind\":\"eternal\",\"source_root\":\"" + json_escape(synth_eternal_dir) + "\"}}}\n"
                "{\"jsonrpc\":\"2.0\",\"id\":3,\"method\":\"tools/call\",\"params\":{\"name\":\"doomforge_hud_studio\",\"arguments\":{"
                "\"mod_dir\":\"" + json_escape(mod_cli) + "\",\"action\":\"list_native_bindings\"}}}\n";
            std::string mcp_out;
            CHECK(run_mcp_session(exe, mcp_in, mcp_out) &&
                  mcp_out.find("\"isError\":false") != std::string::npos &&
                  mcp_out.find("synth_ability_icon") != std::string::npos &&
                  mcp_out.find("cli_wpn") != std::string::npos,
                  "Test 5d: MCP tools doomforge_import_asset and doomforge_hud_studio round-tripped cleanly");
        }
    }

    /* =========================================================================
     * TEST 6: Real DOOM Eternal Installation Extraction (Skips Cleanly When Absent)
     * ========================================================================= */
    {
        df_detected_games_t det{};
        df_import_detect_installs(&det);
        std::string eternal_root = det.eternal_root;

        imp_oodle_info_t oodle_info{};
        bool has_real_eternal = !eternal_root.empty() &&
                                file_exists_nonempty(eternal_root + "\\base\\gameresources.resources") &&
                                imp_oodle_acquire(eternal_root, &oodle_info, nullptr);

        if (!has_real_eternal) {
            std::printf("[SKIP] Real DOOM Eternal install or Oodle DLL not present; skipping live-archive extraction checks.\n");
        } else {
            std::printf("[REAL ETERNAL] Testing live extraction from %s (Oodle: %s)\n",
                        eternal_root.c_str(), oodle_info.path.c_str());

            /* 6a. Browse real Eternal UI catalog across categories */
            auto query_cat_first = [&](const char *cat, const char *q, std::string &out_first, int64_t &out_total) -> bool {
                out_first.clear();
                out_total = 0;
                char *cat_json = nullptr;
                df_diag_list_t cd{};
                df_diag_list_init(&cd);
                int ok = df_import_list_ui_catalog(&core, "eternal", eternal_root.c_str(), cat,
                                                   (q && q[0]) ? q : nullptr, &cat_json, &cd);
                wbhud::JVal cv;
                if (ok == 1 && cat_json && wbhud::json_parse(cat_json, cv)) {
                    out_total = cv.int_or("total_matches", 0);
                    const wbhud::JVal *arr = cv.get("items");
                    if (arr && arr->is_arr() && !arr->arr.empty()) {
                        out_first = arr->arr[0].str_or("id", "");
                        for (const auto &it : arr->arr) {
                            int64_t sz = it.int_or("size", 0);
                            if (sz > 64 && sz < 2 * 1024 * 1024) {
                                out_first = it.str_or("id", "");
                                break;
                            }
                        }
                    }
                }
                std::free(cat_json);
                df_diag_list_free(&cd);
                return !out_first.empty();
            };

            std::string real_ret, real_icon, real_font, real_swf;
            int64_t n_ret = 0, n_icon = 0, n_font = 0, n_swf = 0;
            CHECK(query_cat_first("reticle", "ret", real_ret, n_ret) && n_ret >= 10,
                  "Test 6a: discovered >= 10 real DOOM Eternal reticles");
            CHECK(query_cat_first("icon", "hud", real_icon, n_icon) && n_icon >= 50,
                  "Test 6a: discovered >= 50 real DOOM Eternal HUD icons");
            CHECK(query_cat_first("font", "", real_font, n_font) && n_font >= 5,
                  "Test 6a: discovered >= 5 real DOOM Eternal idFont resources");
            CHECK(query_cat_first("swf", "hud", real_swf, n_swf) && n_swf >= 40,
                  "Test 6a: discovered >= 40 real DOOM Eternal cswf HUD movies");

            std::string mod_real = work_root + "\\mod_real_eternal_ephemeral";
            write_mod_json(mod_real, "Ephemeral Real Eternal UI Test", "realet01");

            auto import_real = [&](const std::string &res_path, const char *slug, int emit_xhair) -> df_import_ui_report_t {
                df_import_ui_req_t req{};
                req.game_kind = "eternal";
                req.source_root = eternal_root.c_str();
                req.asset_id = res_path.c_str();
                req.into_mod_dir = mod_real.c_str();
                req.as_name = slug;
                req.emit_crosshair_decl = emit_xhair;
                df_import_ui_report_t rep{};
                df_diag_list_t d{};
                df_diag_list_init(&d);
                int ok = df_import_ui_element(&core, &req, &rep, &d);
                if (!ok) dump_diags(res_path.c_str(), &d);
                CHECK(ok == 1, ("Real Eternal UI extraction: " + res_path).c_str());
                df_diag_list_free(&d);
                return rep;
            };

            auto rep_ret  = import_real(real_ret,  "et_reticle", 1);
            auto rep_icon = import_real(real_icon, "et_icon",    0);
            auto rep_font = import_real(real_font, "et_font",    0);
            auto rep_swf  = import_real(real_swf,  "et_swf",     0);
            (void)rep_swf;

            CHECK(rep_ret.width >= 4 && rep_ret.height >= 4 &&
                  file_exists_nonempty(mod_real + "\\images\\hud\\et_reticle.bimage") &&
                  file_exists_nonempty(mod_real + "\\player\\crosshairs\\et_reticle.decl"),
                  "Test 6b: extracted real Eternal BCn/.streamdb reticle to DOOM 2016 .bimage + crosshair decl");
            CHECK(rep_icon.width >= 4 && rep_icon.height >= 4 &&
                  file_exists_nonempty(mod_real + "\\images\\hud\\et_icon.bimage") &&
                  file_exists_nonempty(mod_real + "\\materials\\hud\\et_icon.decl"),
                  "Test 6c: extracted real Eternal BCn/.streamdb HUD icon to DOOM 2016 .bimage + guiblend decl");
            CHECK(rep_font.glyph_count > 10 &&
                  file_exists_nonempty(mod_real + "\\fonts\\et_font.json") &&
                  file_exists_nonempty(mod_real + "\\fonts\\et_font.png"),
                  "Test 6d: extracted real Eternal SDF idFont to Snapmap+ fonts/et_font.json + .png");
            CHECK(file_exists_nonempty(mod_real + "\\.studio\\huds\\et_swf.ui.json"),
                  "Test 6e: extracted real Kraken-compressed Eternal cswf HUD movie to .ui.json");

            /* Wire real extracted Eternal assets into Route 1 and Route 2 and pass 7-layer audit + 2-peer sim! */
            wbhud::JVal r1_real, r2_real;
            CHECK(call_wb_json(&core, nullptr, mod_real, "hud", "cook_hud",
                "{\"recipe\":{\"name\":\"real_et_theme\",\"title\":\"Eternal Theme\",\"font_name\":\"et_font\","
                "\"reticle_material\":\"materials/hud/et_reticle\",\"emit_player_hud_decl\":true,"
                "\"widgets\":[{\"id\":\"ic\",\"kind\":\"image\",\"label\":\"Icon\",\"anchor\":\"bottom_right\","
                "\"binding\":\"equipment_charge\",\"material\":\"materials/hud/et_icon\",\"offset_x\":-64,\"offset_y\":-48,\"w\":84,\"h\":84}]}}",
                r1_real),
                "Test 6f: cooked Route 1 theme referencing real extracted Eternal font, reticle, and icon");

            CHECK(call_wb_json(&core, nullptr, mod_real, "hud", "cook_native_hud",
                "{\"recipe\":{\"name\":\"real_et_wpn\",\"title\":\"Eternal Weapon\",\"target_kind\":\"weapon\","
                "\"readout_mode\":\"magazine\",\"icon_material\":\"materials/hud/et_icon\",\"clip_size\":8,\"max_reserve\":64}}",
                r2_real),
                "Test 6f: cooked Route 2 Default-HUD binding referencing real extracted Eternal icon");

            df_audit_opts_t aopts{};
            aopts.check_coop = 1;
            aopts.max_layer = 7;
            df_audit_report_t arep{};
            df_diag_list_t adiags{};
            df_diag_list_init(&adiags);
            int aok = df_audit_mod(&core, mod_real.c_str(), &aopts, &arep, &adiags);
            if (!aok) dump_diags("RealEternal_7LayerAudit", &adiags);
            CHECK(aok == 1 && adiags.error_count == 0,
                  "Test 6g: mod built from real extracted DOOM Eternal UI assets passed all 7 audit layers & 2-peer sim");
            df_diag_list_free(&adiags);

            /* Immediately wipe ephemeral extracted bytes so zero copyrighted bytes remain on disk */
            remove_tree_recursive(mod_real);
        }
    }

    df_core_shutdown(&core);
    remove_tree_recursive(work_root);

    std::printf("hud_routes_eternal_ui_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
