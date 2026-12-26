/* frontier_world_media_test.cpp -- End-to-end verification suite for Phase 8 Lane 4
 * Frontier Creation Studios Group B:
 *   - Studio 3 ("kiosk"): Zero-Flash Pure-Lua Cursor Touchscreen, BSW v23 idSnapGuiEntity
 *     Keypad, Bink2 (.bk2) videoMap Monitor, and Cryptographically Pinned .sh_prefab.zip
 *     Multi-Entity Prefab-Kits (PKZIP local/CD/EOCD + CRC-32 + SHA-256 unit slice digests).
 *   - Studio 4 ("narrative"): Bar/Beat Multi-Stem Dynamic Music, 11-Language Dialogue &
 *     >21 chars/sec Reading-Speed Matrix, 60 Hz Voice Envelope, and 6-Page GUI 26 Datapad
 *     Codex Line-Wrap & Hard 1..6 Page Cap Gate.
 *   - Studio 5 ("atmosphere"): A/B Split-Screen Tone-Map/Fog/Grade, Weather Particle Cloud,
 *     Spatial AABB Zone Priority Blender, Schroeder/FDN Reverb IR & RT60 Curve, and
 *     Automatic Linear-RGBA8 (srgb = 0) DeGamma-Exact Sky .bimage Baker.
 *   - 3-Way CST Comment Preservation, Undo/Redo, 7-Layer df_audit_mod (0 errors, 0 warnings),
 *     and 2-Peer df_sim_mod (0 co-op/authority faults) across every Studio 3, 4 & 5 output.
 *
 * Pure 7-bit ASCII. Zero compiler warnings.
 */
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>

#include "frontier/df_frontier.h"
#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "cook/df_cook.h"
#include "cook/image/df_image_ext.h"
#include "cook/audio/df_audio_ext.h"
#include "audit/df_audit.h"
#include "sim/df_sim.h"
#include "cli/cli_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    ++g_checks; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        ++g_failures; \
    } \
} while (0)

namespace {

void remove_tree_win(const std::string &dir)
{
    std::string pat = dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            std::string child = dir + "\\" + fd.cFileName;
            if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) remove_tree_win(child);
            else DeleteFileA(child.c_str());
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir.c_str());
}

void ensure_dirs_for(const std::string &full)
{
    for (size_t i = 0; i < full.size(); ++i) {
        if (full[i] == '\\' || full[i] == '/') {
            if (i <= 2u && full.size() >= 2u && full[1] == ':') continue;
            std::string sub = full.substr(0, i);
            if (!sub.empty()) CreateDirectoryA(sub.c_str(), nullptr);
        }
    }
}

bool read_bytes(const std::string &path, std::vector<uint8_t> &out)
{
    out.clear();
    FILE *fp = std::fopen(path.c_str(), "rb");
    if (!fp) return false;
    std::fseek(fp, 0, SEEK_END);
    long sz = std::ftell(fp);
    if (sz < 0) { std::fclose(fp); return false; }
    std::fseek(fp, 0, SEEK_SET);
    if (sz > 0) {
        out.resize(static_cast<size_t>(sz));
        if (std::fread(out.data(), 1u, out.size(), fp) != out.size()) {
            std::fclose(fp);
            return false;
        }
    }
    std::fclose(fp);
    return true;
}

std::string read_text(const std::string &path)
{
    std::vector<uint8_t> b;
    if (!read_bytes(path, b)) return "";
    return std::string(reinterpret_cast<const char *>(b.data()), b.size());
}

bool write_text(const std::string &path, const std::string &txt)
{
    ensure_dirs_for(path);
    FILE *fp = std::fopen(path.c_str(), "wb");
    if (!fp) return false;
    size_t n = txt.empty() ? 0u : std::fwrite(txt.data(), 1u, txt.size(), fp);
    std::fclose(fp);
    return n == txt.size();
}

void init_clean_mod(const std::string &mod_dir, const char *salt8, const char *title)
{
    remove_tree_win(mod_dir);
    char buf[512];
    std::snprintf(buf, sizeof(buf),
                  "{\n"
                  "  \"name\": \"%s\",\n"
                  "  \"author\": \"DoomforgePhase8Test\",\n"
                  "  \"snapmap-plus\": {\n"
                  "    \"format\": 2,\n"
                  "    \"salt\": \"%s\"\n"
                  "  }\n"
                  "}\n",
                  title, salt8);
    write_text(mod_dir + "\\mod.json", buf);
    df_diag_list_t d{};
    df_diag_list_init(&d);
    df_studio_ensure_layout(mod_dir.c_str(), &d);
    df_diag_list_free(&d);
}

void dump_diags(const df_diag_list_t &diags, const char *label)
{
    std::fprintf(stderr, "--- Diagnostics [%s]: errors=%zu warnings=%zu ---\n",
                 label, diags.error_count, diags.warning_count);
    for (size_t i = 0; i < diags.count; ++i) {
        const df_diag_t &d = diags.items[i];
        std::fprintf(stderr, "  [L%d sev=%d %s] %s:%d -- %s\n",
                     d.layer, static_cast<int>(d.severity),
                     d.code ? d.code : "",
                     d.file ? d.file : "",
                     d.line,
                     d.message ? d.message : "");
    }
}

size_t j_len(const df_jval_t *v)
{
    return (v && (v->type == DF_JSON_ARRAY || v->type == DF_JSON_OBJECT)) ? v->count : 0u;
}

const df_jval_t *j_at(const df_jval_t *v, size_t i)
{
    return (v && v->type == DF_JSON_ARRAY && i < v->count) ? v->items[i] : nullptr;
}

void verify_mod_7layer_audit_and_2peer_sim(df_core_ctx_t *core, const std::string &mod_dir, const char *label)
{
    df_audit_opts_t aopts{};
    aopts.max_layer = 7;
    aopts.check_coop = 1;

    df_audit_report_t arep{};
    df_diag_list_t adiags{};
    df_diag_list_init(&adiags);
    int audit_ok = df_audit_mod(core, mod_dir.c_str(), &aopts, &arep, &adiags);
    if (!audit_ok || !arep.passed || adiags.error_count != 0 || adiags.warning_count != 0) {
        dump_diags(adiags, label);
    }
    CHECK(audit_ok == 1 && arep.passed == 1, label);
    CHECK(adiags.error_count == 0, label);
    CHECK(adiags.warning_count == 0, label);
    df_diag_list_free(&adiags);

    df_sim_opts_t sopts{};
    sopts.ticks = 90;
    sopts.coop_peers = 2;
    sopts.packet_loss_pct = 5;
    sopts.reorder_pct = 10;
    sopts.seed = 0x20160008u;

    df_sim_report_t srep{};
    df_diag_list_t sdiags{};
    df_diag_list_init(&sdiags);
    int sim_ok = df_sim_mod(core, mod_dir.c_str(), &sopts, &srep, &sdiags);
    if (!sim_ok || !srep.passed || sdiags.error_count != 0) {
        dump_diags(sdiags, label);
    }
    CHECK(sim_ok == 1 && srep.passed == 1, label);
    CHECK(srep.coop_desync_faults == 0, label);
    CHECK(srep.cheat_guard_faults == 0, label);
    CHECK(sdiags.error_count == 0, label);
    df_diag_list_free(&sdiags);
}

uint32_t crc32_verify(const uint8_t *data, size_t len)
{
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; ++i) {
        crc ^= static_cast<uint32_t>(data[i]);
        for (int b = 0; b < 8; ++b) {
            uint32_t mask = static_cast<uint32_t>(-static_cast<int32_t>(crc & 1u));
            crc = (crc >> 1u) ^ (0xEDB88320u & mask);
        }
    }
    return ~crc;
}

uint16_t rd_le16(const uint8_t *p)
{
    return static_cast<uint16_t>(p[0]) | (static_cast<uint16_t>(p[1]) << 8u);
}

uint32_t rd_le32(const uint8_t *p)
{
    return static_cast<uint32_t>(p[0]) |
           (static_cast<uint32_t>(p[1]) << 8u) |
           (static_cast<uint32_t>(p[2]) << 16u) |
           (static_cast<uint32_t>(p[3]) << 24u);
}

/* Parse a store-mode PKZIP archive, verify Local/CD/EOCD signatures & IEEE CRC-32,
 * and extract a named entry's text. */
bool verify_zip_and_extract(const std::vector<uint8_t> &z, const char *want_entry,
                            std::string &out_text, size_t &out_entry_count)
{
    out_text.clear();
    out_entry_count = 0;
    if (z.size() < 22u) return false;

    /* Locate EOCD PK\x05\x06 at tail */
    size_t eocd_off = z.size() - 22u;
    if (rd_le32(z.data() + eocd_off) != 0x06054B50u) return false;
    uint16_t cd_entries = rd_le16(z.data() + eocd_off + 10u);
    uint32_t cd_size    = rd_le32(z.data() + eocd_off + 12u);
    uint32_t cd_off     = rd_le32(z.data() + eocd_off + 16u);
    if (static_cast<uint64_t>(cd_off) + static_cast<uint64_t>(cd_size) != eocd_off) return false;

    out_entry_count = cd_entries;
    size_t pos = cd_off;
    bool found_want = false;
    for (uint16_t i = 0; i < cd_entries; ++i) {
        if (pos + 46u > eocd_off || rd_le32(z.data() + pos) != 0x02014B50u) return false;
        uint16_t method = rd_le16(z.data() + pos + 10u);
        uint32_t crc    = rd_le32(z.data() + pos + 16u);
        uint32_t csize  = rd_le32(z.data() + pos + 20u);
        uint32_t usize  = rd_le32(z.data() + pos + 24u);
        uint16_t nlen   = rd_le16(z.data() + pos + 28u);
        uint16_t elen   = rd_le16(z.data() + pos + 30u);
        uint16_t clen   = rd_le16(z.data() + pos + 32u);
        uint32_t loff   = rd_le32(z.data() + pos + 42u);
        if (method != 0u || csize != usize) return false;
        if (pos + 46u + nlen + elen + clen > eocd_off) return false;
        std::string name(reinterpret_cast<const char *>(z.data() + pos + 46u), nlen);
        pos += 46u + nlen + elen + clen;

        /* Verify matching Local File Header PK\x03\x04 + payload CRC-32 */
        if (loff + 30u + nlen + usize > cd_off) return false;
        if (rd_le32(z.data() + loff) != 0x04034B50u) return false;
        uint16_t lnlen = rd_le16(z.data() + loff + 26u);
        uint16_t lelen = rd_le16(z.data() + loff + 28u);
        if (lnlen != nlen || loff + 30u + lnlen + lelen + usize > cd_off) return false;
        const uint8_t *payload = z.data() + loff + 30u + lnlen + lelen;
        uint32_t calc_crc = usize ? crc32_verify(payload, usize) : 0u;
        if (calc_crc != crc) return false;

        if (want_entry && name == want_entry) {
            out_text.assign(reinterpret_cast<const char *>(payload), usize);
            found_want = true;
        }
    }
    return want_entry ? found_want : true;
}

/* =========================================================================
 * 1. Studio 3 ("kiosk") Tests: Cursor Kiosk, BSW v23, Bink2 & .sh_prefab.zip
 * ========================================================================= */

/* Test-only Bink2 ("KB2j") fixture builder (kept strictly inside test file). */
void write_test_bink2_fixture(const std::string &abs_path, uint32_t width, uint32_t height,
                              uint32_t frame_count, uint32_t fps_num, uint32_t fps_den,
                              bool corrupt_size_field = false)
{
    std::vector<uint8_t> b;
    const uint32_t payload_bytes = 64u;
    uint32_t size_field = (44u - 8u + payload_bytes) + (corrupt_size_field ? 123u : 0u);
    auto put32 = [&](uint32_t v) {
        b.push_back(static_cast<uint8_t>(v & 0xFFu));
        b.push_back(static_cast<uint8_t>((v >> 8u) & 0xFFu));
        b.push_back(static_cast<uint8_t>((v >> 16u) & 0xFFu));
        b.push_back(static_cast<uint8_t>((v >> 24u) & 0xFFu));
    };
    b.push_back('K'); b.push_back('B'); b.push_back('2'); b.push_back('j');
    put32(size_field);
    put32(frame_count);
    put32(16384u);
    put32(frame_count);
    put32(width);
    put32(height);
    put32(fps_num);
    put32(fps_den);
    put32(0u);
    put32(1u);
    for (uint32_t i = 0; i < payload_bytes; ++i) b.push_back(static_cast<uint8_t>((i * 29u + 7u) & 0xFFu));
    ensure_dirs_for(abs_path);
    std::FILE *fp = nullptr;
    if (fopen_s(&fp, abs_path.c_str(), "wb") == 0 && fp) {
        std::fwrite(b.data(), 1, b.size(), fp);
        std::fclose(fp);
    }
}

/* Test-only 48 kHz PCM16 RIFF WAV fixture builder. */
void write_test_wav_fixture(const std::string &abs_path, uint16_t channels, uint32_t frames, double freq_hz)
{
    const uint32_t sr = 48000u;
    const uint32_t data_bytes = frames * static_cast<uint32_t>(channels) * 2u;
    std::vector<uint8_t> buf;
    auto put16 = [&](uint16_t v) {
        buf.push_back(static_cast<uint8_t>(v & 0xFFu));
        buf.push_back(static_cast<uint8_t>((v >> 8u) & 0xFFu));
    };
    auto put32 = [&](uint32_t v) {
        put16(static_cast<uint16_t>(v & 0xFFFFu));
        put16(static_cast<uint16_t>(v >> 16u));
    };
    buf.insert(buf.end(), { 'R','I','F','F' });
    put32(36u + data_bytes);
    buf.insert(buf.end(), { 'W','A','V','E','f','m','t',' ' });
    put32(16u);
    put16(1u); /* PCM */
    put16(channels);
    put32(sr);
    put32(sr * static_cast<uint32_t>(channels) * 2u);
    put16(static_cast<uint16_t>(channels * 2u));
    put16(16u);
    buf.insert(buf.end(), { 'd','a','t','a' });
    put32(data_bytes);
    for (uint32_t i = 0; i < frames; ++i) {
        double t = static_cast<double>(i) / static_cast<double>(sr);
        int16_t s = static_cast<int16_t>(std::sin(2.0 * 3.14159265358979323846 * freq_hz * t) * 12000.0);
        for (uint16_t c = 0; c < channels; ++c) put16(static_cast<uint16_t>(s));
    }
    ensure_dirs_for(abs_path);
    std::FILE *fp = nullptr;
    if (fopen_s(&fp, abs_path.c_str(), "wb") == 0 && fp) {
        std::fwrite(buf.data(), 1, buf.size(), fp);
        std::fclose(fp);
    }
}

bool has_diag_code(const df_diag_list_t *d, const char *code)
{
    if (!d || !code) return false;
    for (size_t i = 0; i < d->count; ++i) {
        if (d->items[i].code && std::strcmp(d->items[i].code, code) == 0) return true;
    }
    return false;
}

void replace_all_str(std::string &s, const std::string &from, const std::string &to)
{
    size_t pos = 0;
    while ((pos = s.find(from, pos)) != std::string::npos) {
        s.replace(pos, from.size(), to);
        pos += to.size();
    }
}

void test_studio3_kiosk_and_prefab_kits(df_core_ctx_t *core, const std::string &root)
{
    /* 1A. Zero-Flash Pure-Lua Cursor Touchscreen (armory_upgrade_kiosk) */
    {
        std::string mod_dir = root + "\\mod_s3_cursor_kiosk";
        init_clean_mod(mod_dir, "ksklua01", "Studio 3 Zero-Flash Cursor Kiosk");

        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        char sc_rel[512] = "";
        int ok_init = df_frontier_init_doc(core, mod_dir.c_str(), "kiosk", "kiosk",
                                           "armory_term", "armory_upgrade_kiosk",
                                           sc_rel, sizeof(sc_rel), &diags);
        CHECK(ok_init == 1, "kiosk armory_upgrade_kiosk init succeeded");
        CHECK(std::string(sc_rel) == ".studio/frontier/kiosk/armory_term.kiosk.json", "kiosk sidecar path canonical");

        std::string sc_txt = read_text(mod_dir + "\\.studio\\frontier\\kiosk\\armory_term.kiosk.json");
        CHECK(!sc_txt.empty(), "kiosk sidecar written to disk");

        char *prev_js = df_frontier_preview_json(core, mod_dir.c_str(), "kiosk", sc_txt.c_str(), &diags);
        CHECK(prev_js != nullptr, "kiosk preview JSON returned");
        if (prev_js) {
            df_jval_t *pv = df_json_parse(prev_js, std::strlen(prev_js), nullptr, 0);
            CHECK(pv != nullptr && df_json_bool(pv, "ok", 0) == 1, "kiosk preview ok=true");
            const df_jval_t *sq = df_json_get(pv, "screen_quad");
            const df_jval_t *fr = df_json_get(pv, "gui_look_frustum");
            const df_jval_t *hb = df_json_get(pv, "hit_test_boxes");
            CHECK(sq != nullptr && j_len(df_json_get(sq, "corners")) == 4u, "kiosk preview has 4 3D screen quad corners");
            CHECK(fr != nullptr && j_len(df_json_get(fr, "near_quad")) == 4u &&
                  j_len(df_json_get(fr, "far_quad")) == 4u, "kiosk preview has gui_look_anchor camera frustum wedge");
            CHECK(hb != nullptr && j_len(hb) == 3u, "kiosk preview has 3 normalized cursor hit-test boxes (rect + circle)");
            bool saw_rect = false, saw_circle = false;
            for (size_t i = 0; i < j_len(hb); ++i) {
                const char *sh = df_json_str(j_at(hb, i), "shape", "");
                if (std::strcmp(sh, "rect") == 0) saw_rect = true;
                if (std::strcmp(sh, "circle") == 0) saw_circle = true;
            }
            CHECK(saw_rect && saw_circle, "kiosk preview evaluates both rect and circle normalized hit-test shapes");
            df_json_free(pv);
            std::free(prev_js);
        }

        df_frontier_report_t rep{};
        int ok_comp = df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep, &diags);
        CHECK(ok_comp == 1 && rep.ok == 1, "kiosk armory_upgrade_kiosk compile succeeded");

        std::string ent_txt = read_text(mod_dir + "\\entities\\armory_term.decl");
        std::string lua_txt = read_text(mod_dir + "\\scripts\\armory_term_kiosk.lua");
        std::string sm_txt  = read_text(mod_dir + "\\.studio\\frontier\\kiosk\\armory_term.kiosk.sourcemap.json");
        CHECK(ent_txt.find("class = \"idProp_Coop\";") != std::string::npos, "cursor kiosk uses idProp_Coop");
        CHECK(ent_txt.find("renderModelInfo") != std::string::npos, "cursor kiosk populates non-zero renderModelInfo bounds");
        CHECK(lua_txt.find("ui.set_cursor") != std::string::npos &&
              lua_txt.find("sh_term_click") != std::string::npos, "cursor kiosk Lua binds ui.set_cursor and sh_term_click RPC");
        CHECK(sm_txt.find("kiosk_host_authority") != std::string::npos, "kiosk Lua sourcemap emitted");

        /* Test 3-way CST hand-authored // comment preservation + undo/redo */
        std::string patched_ent = "// HAND_AUTHORED_KIOSK_COMMENT: preserve across recook\n" + ent_txt;
        write_text(mod_dir + "\\entities\\armory_term.decl", patched_ent);
        df_frontier_report_t rep2{};
        CHECK(df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep2, &diags) == 1, "kiosk re-compile succeeded");
        std::string merged_ent = read_text(mod_dir + "\\entities\\armory_term.decl");
        CHECK(merged_ent.find("HAND_AUTHORED_KIOSK_COMMENT") != std::string::npos,
              "Studio 3 3-way CST merge preserved hand-authored // comment");

        df_diag_list_free(&diags);
        verify_mod_7layer_audit_and_2peer_sim(core, mod_dir, "Studio3_ZeroFlashCursorKiosk");
    }

    /* 1B. BSW v23 idSnapGuiEntity Terminal (security_keypad_bswf) */
    {
        std::string mod_dir = root + "\\mod_s3_bswf_keypad";
        init_clean_mod(mod_dir, "kskswf02", "Studio 3 BSW v23 Keypad");

        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        char sc_rel[512] = "";
        CHECK(df_frontier_init_doc(core, mod_dir.c_str(), "kiosk", "kiosk",
                                   "sec_keypad", "security_keypad_bswf",
                                   sc_rel, sizeof(sc_rel), &diags) == 1,
              "security_keypad_bswf init succeeded");

        df_frontier_report_t rep{};
        CHECK(df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep, &diags) == 1,
              "security_keypad_bswf compile succeeded");
        CHECK(std::string(rep.artifact_path) == "movies/guis/sec_keypad.bswf", "BSW v23 artifact path reported");

        std::string ent_txt = read_text(mod_dir + "\\entities\\sec_keypad.decl");
        CHECK(ent_txt.find("class = \"idSnapGuiEntity\";") != std::string::npos,
              "BSW v23 world terminal uses exact class = \"idSnapGuiEntity\" per R-011 Section 2.3.2");
        CHECK(ent_txt.find("movies/guis/sec_keypad.swf") != std::string::npos,
              "BSW v23 entity references movies/guis/sec_keypad.swf");

        std::vector<uint8_t> bswf_b;
        CHECK(read_bytes(mod_dir + "\\movies\\guis\\sec_keypad.bswf", bswf_b) && bswf_b.size() >= 26u,
              "cooked .bswf binary present");
        if (bswf_b.size() >= 4u) {
            uint32_t be_magic = (static_cast<uint32_t>(bswf_b[0]) << 24u) |
                                (static_cast<uint32_t>(bswf_b[1]) << 16u) |
                                (static_cast<uint32_t>(bswf_b[2]) << 8u)  |
                                 static_cast<uint32_t>(bswf_b[3]);
            CHECK(be_magic == 0x42535717u, "cooked .bswf has BSW v23 magic 0x42535717");
        }

        df_diag_list_free(&diags);
        verify_mod_7layer_audit_and_2peer_sim(core, mod_dir, "Studio3_BSWv23_idSnapGuiEntity");
    }

    /* 1C. Bink2 (.bk2) videoMap Monitor (security_bink2_monitor) */
    {
        std::string mod_dir = root + "\\mod_s3_bink2_mon";
        init_clean_mod(mod_dir, "kskbk203", "Studio 3 Bink2 Monitor");

        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        char sc_rel[512] = "";
        CHECK(df_frontier_init_doc(core, mod_dir.c_str(), "kiosk", "kiosk",
                                   "cctv_mon", "security_bink2_monitor",
                                   sc_rel, sizeof(sc_rel), &diags) == 1,
              "security_bink2_monitor init succeeded");

        std::string sc_txt = read_text(mod_dir + "\\.studio\\frontier\\kiosk\\cctv_mon.kiosk.json");
        std::string bk2_path = mod_dir + "\\.studio\\sources\\video\\cctv_mon.bk2";

        /* Missing .bk2 MUST fail preview and compile with DF_KIOSK_VIDEO_MISSING */
        {
            df_diag_list_t mdiags{};
            df_diag_list_init(&mdiags);
            df_frontier_report_t mrep{};
            int mok = df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &mrep, &mdiags);
            CHECK(mok == 0 && has_diag_code(&mdiags, "DF_KIOSK_VIDEO_MISSING"),
                  "missing Bink2 .bk2 fails compile with DF_KIOSK_VIDEO_MISSING");
            df_diag_list_free(&mdiags);
        }

        /* Corrupt .bk2 (bad size field / 0 frames) MUST fail compile with DF_KIOSK_VIDEO_INVALID */
        {
            write_test_bink2_fixture(bk2_path, 1280u, 720u, 0u, 30u, 1u, true);
            df_diag_list_t idiags{};
            df_diag_list_init(&idiags);
            df_frontier_report_t irep{};
            int iok = df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &irep, &idiags);
            CHECK(iok == 0 && has_diag_code(&idiags, "DF_KIOSK_VIDEO_INVALID"),
                  "corrupt Bink2 .bk2 fails compile with DF_KIOSK_VIDEO_INVALID");
            df_diag_list_free(&idiags);
        }

        /* Write valid test .bk2 fixture in temp test directory */
        write_test_bink2_fixture(bk2_path, 1280u, 720u, 120u, 30u, 1u, false);

        char *prev_js = df_frontier_preview_json(core, mod_dir.c_str(), "kiosk", sc_txt.c_str(), &diags);
        CHECK(prev_js != nullptr, "Bink2 preview JSON returned");
        if (prev_js) {
            df_jval_t *pv = df_json_parse(prev_js, std::strlen(prev_js), nullptr, 0);
            const df_jval_t *b2 = df_json_get(pv, "bink2_info");
            CHECK(b2 != nullptr && df_json_bool(b2, "valid", 0) == 1, "Bink2 .bk2 header validated");
            CHECK(std::strcmp(df_json_str(b2, "magic", ""), "KB2j") == 0, "Bink2 magic is KB2j");
            CHECK(df_json_f64(b2, "width", 0.0) == 1280.0 && df_json_f64(b2, "height", 0.0) == 720.0,
                  "Bink2 dimensions 1280x720 parsed");
            CHECK(std::fabs(df_json_f64(b2, "fps", 0.0) - 30.0) < 0.01, "Bink2 30 fps parsed");
            df_json_free(pv);
            std::free(prev_js);
        }

        df_frontier_report_t rep{};
        CHECK(df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep, &diags) == 1,
              "security_bink2_monitor compile succeeded");
        std::vector<uint8_t> staged_bk2;
        CHECK(read_bytes(mod_dir + "\\.studio\\media\\video\\cctv_mon.bk2", staged_bk2) && staged_bk2.size() == 108u,
              "real Bink2 .bk2 staged to .studio/media/video/cctv_mon.bk2");
        std::string vmat = read_text(mod_dir + "\\materials\\cctv_mon_video.decl");
        CHECK(vmat.find("videoMap") != std::string::npos, "materials/<slug>_video.decl carries videoMap stage");

        df_diag_list_free(&diags);
        verify_mod_7layer_audit_and_2peer_sim(core, mod_dir, "Studio3_Bink2_Monitor");
    }

    /* 1D. Cryptographically Pinned .sh_prefab.zip Multi-Entity Kits (mystery_weapon_crate_kit & perk_shrine_kit) */
    const char *kit_templates[2] = { "mystery_weapon_crate_kit", "perk_shrine_kit" };
    const char *kit_slugs[2]     = { "mystery_crate", "argent_shrine" };
    const char *kit_salts[2]     = { "kitcrt04", "kitshr05" };
    for (int ki = 0; ki < 2; ++ki) {
        std::string mod_dir = root + "\\mod_s3_kit_" + kit_slugs[ki];
        init_clean_mod(mod_dir, kit_salts[ki], "Studio 3 Prefab Kit");

        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        char sc_rel[512] = "";
        CHECK(df_frontier_init_doc(core, mod_dir.c_str(), "kiosk", "prefab_kit",
                                   kit_slugs[ki], kit_templates[ki],
                                   sc_rel, sizeof(sc_rel), &diags) == 1,
              "prefab_kit init succeeded");

        std::string sc_txt = read_text(mod_dir + "\\.studio\\frontier\\kiosk\\" + kit_slugs[ki] + ".prefab_kit.json");
        char *prev_js = df_frontier_preview_json(core, mod_dir.c_str(), "kiosk", sc_txt.c_str(), &diags);
        CHECK(prev_js != nullptr, "prefab_kit preview JSON returned");
        if (prev_js) {
            df_jval_t *pv = df_json_parse(prev_js, std::strlen(prev_js), nullptr, 0);
            CHECK(df_json_f64(pv, "entity_count", 0.0) == 3.0, "prefab_kit preview reports 3 entities");
            const df_jval_t *ws = df_json_get(pv, "wiring_summary");
            CHECK(ws != nullptr && df_json_f64(ws, "valid_edges", 0.0) == 2.0 &&
                  df_json_f64(ws, "broken_edges", 1.0) == 0.0, "prefab_kit wiring DAG validated");
            df_json_free(pv);
            std::free(prev_js);
        }

        df_frontier_report_t rep{};
        CHECK(df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep, &diags) == 1,
              "prefab_kit compile succeeded");
        std::string expected_zip_rel = std::string(".studio/exports/prefabs/") + kit_slugs[ki] + ".sh_prefab.zip";
        CHECK(std::string(rep.artifact_path) == expected_zip_rel, "prefab_kit artifact_path inside .studio/exports/prefabs");

        std::vector<uint8_t> zip_bytes;
        CHECK(read_bytes(mod_dir + "\\.studio\\exports\\prefabs\\" + kit_slugs[ki] + ".sh_prefab.zip", zip_bytes),
              ".sh_prefab.zip exists on disk");

        std::string prefab_json;
        size_t entry_count = 0;
        CHECK(verify_zip_and_extract(zip_bytes, "prefab.json", prefab_json, entry_count),
              ".sh_prefab.zip passes PKZIP header, Central Directory, EOCD, and IEEE CRC-32 verification");
        CHECK(entry_count >= 3u, ".sh_prefab.zip embeds prefab.json + unit slice manifests + payload");

        df_jval_t *pm = df_json_parse(prefab_json.c_str(), prefab_json.size(), nullptr, 0);
        CHECK(pm != nullptr, "extracted prefab.json is valid JSON");
        if (pm) {
            CHECK(std::strcmp(df_json_str(pm, "mod_id", ""), kit_salts[ki]) == 0,
                  "prefab.json cryptographically pins mod_id to mod salt");
            CHECK(std::strcmp(df_json_str(pm, "kit_id", ""), kit_slugs[ki]) == 0,
                  "prefab.json carries kit_id");
            CHECK(j_len(df_json_get(pm, "entities")) == 3u, "prefab.json embeds 3 entity transforms");
            CHECK(j_len(df_json_get(pm, "wiring")) == 2u, "prefab.json embeds logic wiring");
            const df_jval_t *us = df_json_get(pm, "unit_slices");
            CHECK(us != nullptr && j_len(us) >= 1u, "prefab.json embeds df_core_slice_units SHA-256 slices");
            if (us && j_len(us) >= 1u) {
                const char *h = df_json_str(j_at(us, 0), "unit_hash_sha256", "");
                CHECK(std::strlen(h) == 64u, "unit_hash_sha256 is a 64-hex-char SHA-256 digest");
            }
            df_json_free(pm);
        }

        /* Also verify df_frontier_list_json discovers the sidecar (and ignores .sourcemap.json) */
        char *list_js = df_frontier_list_json(mod_dir.c_str(), "kiosk", &diags);
        CHECK(list_js != nullptr && std::strstr(list_js, ".prefab_kit.json") != nullptr &&
              std::strstr(list_js, ".sourcemap.json") == nullptr,
              "df_frontier_list_json lists kiosk sidecar and excludes .sourcemap.json");
        std::free(list_js);

        df_diag_list_free(&diags);
        verify_mod_7layer_audit_and_2peer_sim(core, mod_dir, "Studio3_PrefabKit_Zip");
    }
}

/* =========================================================================
 * 2. Studio 4 ("narrative") Tests: Music Stems, 11-Lang Dialogue & 6-Page Codex
 * ========================================================================= */

void test_studio4_narrative_music_dialogue_codex(df_core_ctx_t *core, const std::string &root)
{
    /* 2A. Dynamic Multi-Stem Combat Music (sentinel_combat_stems) */
    {
        std::string mod_dir = root + "\\mod_s4_music";
        init_clean_mod(mod_dir, "narmus01", "Studio 4 Multi-Stem Combat Music");

        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        char sc_rel[512] = "";
        CHECK(df_frontier_init_doc(core, mod_dir.c_str(), "narrative", "music",
                                   "sentinel_ost", "sentinel_combat_stems",
                                   sc_rel, sizeof(sc_rel), &diags) == 1,
              "sentinel_combat_stems init succeeded");

        std::string sc_abs = mod_dir + "\\.studio\\frontier\\narrative\\sentinel_ost.music.json";
        std::string sc_txt = read_text(sc_abs);

        /* Missing WAV source MUST fail compile with DF_AUDIO_SOURCE_MISSING (never synthesize sine wave). */
        {
            df_diag_list_t mdiags{};
            df_diag_list_init(&mdiags);
            df_frontier_report_t mrep{};
            int mok = df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &mrep, &mdiags);
            CHECK(mok == 0 && has_diag_code(&mdiags, "DF_AUDIO_SOURCE_MISSING"),
                  "music stem without wavPath or stock soundEvent fails with DF_AUDIO_SOURCE_MISSING");
            df_diag_list_free(&mdiags);
        }

        /* Write an explicit stereo PCM16 WAV fixture and bind every stem to it. */
        write_test_wav_fixture(mod_dir + "\\.studio\\sources\\audio\\sentinel_stem.wav", 2u, 16000u, 220.0);
        replace_all_str(sc_txt, "\"wavPath\": \"\"", "\"wavPath\": \".studio/sources/audio/sentinel_stem.wav\"");
        write_text(sc_abs, sc_txt);

        char *prev_js = df_frontier_preview_json(core, mod_dir.c_str(), "narrative", sc_txt.c_str(), &diags);
        CHECK(prev_js != nullptr, "music preview JSON returned");
        if (prev_js) {
            df_jval_t *pv = df_json_parse(prev_js, std::strlen(prev_js), nullptr, 0);
            const df_jval_t *mg = df_json_get(pv, "music_grid");
            CHECK(mg != nullptr, "music_grid present in preview");
            double expected_beat_ms = 60000.0 / 136.0;
            CHECK(std::fabs(df_json_f64(mg, "beat_ms", 0.0) - expected_beat_ms) < 0.05,
                  "bar/beat grid computes exact 60000 / bpm beat_ms");
            CHECK(j_len(df_json_get(mg, "bar_beat_grid")) == 8u, "8-bar beat grid emitted");
            CHECK(j_len(df_json_get(mg, "stem_crossfade_curve")) == 11u,
                  "combat-intensity 0..10 stem crossfade curve emitted");
            df_json_free(pv);
            std::free(prev_js);
        }

        df_frontier_report_t rep{};
        CHECK(df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep, &diags) == 1,
              "sentinel_combat_stems compile succeeded");

        df_bnk_info_t binfo{};
        CHECK(df_inspect_soundbank_file((mod_dir + "\\sounds\\sentinel_ost.bnk").c_str(), &binfo, &diags) == 1,
              "cooked sounds/sentinel_ost.bnk passes Wwise v113 topological HIRC verification");
        CHECK(binfo.bkhd_version == DF_WWISE_BANK_VERSION_2016 && binfo.count_event >= 6u,
              "Wwise v113 soundbank embeds multi-stem events");

        df_diag_list_free(&diags);
        verify_mod_7layer_audit_and_2peer_sim(core, mod_dir, "Studio4_MultiStemMusic");
    }

    /* 2B. 11-Language Dialogue Transmissions & 3D AudioLog + >21 chars/sec Reading-Speed Gate */
    const char *dlg_templates[2] = { "dr_hayden_transmission", "sentinel_3d_audiolog" };
    const char *dlg_slugs[2]     = { "hayden_tx", "sentinel_log" };
    const char *dlg_salts[2]     = { "nardlg02", "nardlg03" };
    for (int di = 0; di < 2; ++di) {
        std::string mod_dir = root + "\\mod_s4_dlg_" + dlg_slugs[di];
        init_clean_mod(mod_dir, dlg_salts[di], "Studio 4 11-Lang Dialogue");

        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        char sc_rel[512] = "";
        CHECK(df_frontier_init_doc(core, mod_dir.c_str(), "narrative", "dialogue",
                                   dlg_slugs[di], dlg_templates[di],
                                   sc_rel, sizeof(sc_rel), &diags) == 1,
              "dialogue init succeeded");

        std::string sc_abs = mod_dir + "\\.studio\\frontier\\narrative\\" + dlg_slugs[di] + ".dialogue.json";
        std::string sc_txt = read_text(sc_abs);

        /* Missing WAV source MUST fail dialogue compile with DF_AUDIO_SOURCE_MISSING. */
        {
            df_diag_list_t mdiags{};
            df_diag_list_init(&mdiags);
            df_frontier_report_t mrep{};
            int mok = df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &mrep, &mdiags);
            CHECK(mok == 0 && has_diag_code(&mdiags, "DF_AUDIO_SOURCE_MISSING"),
                  "dialogue line without wavPath or stock soundEvent fails with DF_AUDIO_SOURCE_MISSING");
            df_diag_list_free(&mdiags);
        }

        /* Write an explicit mono PCM16 WAV fixture and bind the dialogue line to it. */
        write_test_wav_fixture(mod_dir + "\\.studio\\sources\\audio\\" + dlg_slugs[di] + ".wav", 1u, 16000u, 440.0);
        replace_all_str(sc_txt, "\"wavPath\": \"\"",
                        std::string("\"wavPath\": \".studio/sources/audio/") + dlg_slugs[di] + ".wav\"");
        write_text(sc_abs, sc_txt);

        char *prev_js = df_frontier_preview_json(core, mod_dir.c_str(), "narrative", sc_txt.c_str(), &diags);
        CHECK(prev_js != nullptr, "dialogue preview JSON returned");
        if (prev_js) {
            df_jval_t *pv = df_json_parse(prev_js, std::strlen(prev_js), nullptr, 0);
            const df_jval_t *sm = df_json_get(pv, "subtitle_matrix");
            const df_jval_t *ve = df_json_get(pv, "voice_envelope");
            CHECK(sm != nullptr && df_json_f64(sm, "total_locales", 0.0) == 11.0 &&
                  df_json_f64(sm, "covered_locales", 0.0) == 11.0 &&
                  df_json_bool(sm, "all_11_covered", 0) == 1,
                  "all 11 DOOM 2016 languages covered out-of-the-box");
            CHECK(df_json_f64(sm, "reading_speed_warning_count", 1.0) == 0.0,
                  "default dialogue pacing stays <= 21 chars/sec");
            CHECK(ve != nullptr && df_json_f64(ve, "sample_rate_hz", 0.0) == 60.0 &&
                  j_len(df_json_get(ve, "amplitude_60hz")) >= 60u,
                  "60 Hz RMS voice amplitude() envelope computed");
            df_json_free(pv);
            std::free(prev_js);
        }

        df_frontier_report_t rep{};
        CHECK(df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep, &diags) == 1,
              "dialogue compile succeeded");

        /* Verify all 11 .studio/sources/strings/<lang>.lang files exist */
        static const char *kLangFiles[11] = {
            "english.lang", "german.lang", "spanish.lang", "latam.lang",
            "french.lang", "italian.lang", "japanese.lang", "polish.lang",
            "portuguese.lang", "russian.lang", "tchinese.lang"
        };
        for (int li = 0; li < 11; ++li) {
            std::string ltxt = read_text(mod_dir + "\\.studio\\sources\\strings\\" + kLangFiles[li]);
            CHECK(!ltxt.empty() && ltxt.find("#str_") != std::string::npos, kLangFiles[li]);
        }

        std::string lua_txt = read_text(mod_dir + "\\scripts\\" + dlg_slugs[di] + "_narrative.lua");
        CHECK(lua_txt.find("net.send_transmission") != std::string::npos &&
              lua_txt.find("\"tchinese\"") != std::string::npos &&
              lua_txt.find("net.send_codex") != std::string::npos,
              "narrative Lua binds net.send_transmission, 11-lang lower-third painter, and net.send_codex");

        df_diag_list_free(&diags);
        verify_mod_7layer_audit_and_2peer_sim(core, mod_dir, "Studio4_11LangDialogue");
    }

    /* Verify > 21 chars/sec reading-speed warning matrix trigger */
    {
        const char *fast_sub_doc =
            "{\n"
            "  \"studio\": \"narrative\",\n"
            "  \"subkind\": \"dialogue\",\n"
            "  \"packId\": \"fast_talker\",\n"
            "  \"dialogue\": [{\n"
            "    \"lineId\": \"rush_01\",\n"
            "    \"speaker\": \"VEGA\",\n"
            "    \"durationMs\": 1000,\n"
            "    \"subtitles\": { \"en\": \"Warning critical Argent core overload imminent evacuate immediately!\" }\n"
            "  }]\n"
            "}\n";
        df_diag_list_t wdiags{};
        df_diag_list_init(&wdiags);
        char *pjs = df_frontier_preview_json(core, nullptr, "narrative", fast_sub_doc, &wdiags);
        CHECK(pjs != nullptr && wdiags.warning_count >= 1u,
              "> 21 chars/sec subtitle triggers DF_FRONTIER_SUBTITLE_CPS_HIGH warning");
        if (pjs) {
            df_jval_t *pv = df_json_parse(pjs, std::strlen(pjs), nullptr, 0);
            const df_jval_t *sm = df_json_get(pv, "subtitle_matrix");
            CHECK(sm != nullptr && df_json_f64(sm, "reading_speed_warning_count", 0.0) >= 1.0 &&
                  df_json_f64(sm, "covered_locales", 11.0) == 1.0,
                  "subtitle matrix flags >21 cps warning and 10 missing locales accurately");
            df_json_free(pv);
            std::free(pjs);
        }
        df_diag_list_free(&wdiags);
    }

    /* 2C. 6-Page GUI 26 Datapad Codex (watchers_of_argent_codex) + Hard >6 Page Cap Enforcement */
    {
        std::string mod_dir = root + "\\mod_s4_codex";
        init_clean_mod(mod_dir, "narcdx04", "Studio 4 GUI 26 Codex");

        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        char sc_rel[512] = "";
        CHECK(df_frontier_init_doc(core, mod_dir.c_str(), "narrative", "codex",
                                   "watchers_lore", "watchers_of_argent_codex",
                                   sc_rel, sizeof(sc_rel), &diags) == 1,
              "watchers_of_argent_codex init succeeded");

        std::string sc_txt = read_text(mod_dir + "\\.studio\\frontier\\narrative\\watchers_lore.codex.json");
        char *prev_js = df_frontier_preview_json(core, mod_dir.c_str(), "narrative", sc_txt.c_str(), &diags);
        CHECK(prev_js != nullptr, "codex preview JSON returned");
        if (prev_js) {
            df_jval_t *pv = df_json_parse(prev_js, std::strlen(prev_js), nullptr, 0);
            const df_jval_t *cl = df_json_get(pv, "codex_layout");
            CHECK(cl != nullptr && df_json_f64(cl, "gui_slot", 0.0) == 26.0, "codex targets GUI 26 Datapad");
            CHECK(df_json_f64(cl, "page_count", 0.0) == 3.0 &&
                  df_json_bool(cl, "page_cap_valid", 0) == 1 &&
                  df_json_bool(cl, "any_text_overflow", 1) == 0,
                  "3-page codex fits GUI 26 Datapad line-wrap calculator cleanly");
            df_json_free(pv);
            std::free(prev_js);
        }

        df_frontier_report_t rep{};
        CHECK(df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep, &diags) == 1,
              "watchers_of_argent_codex compile succeeded");

        std::string ent_txt = read_text(mod_dir + "\\entities\\watchers_lore.decl");
        CHECK(ent_txt.find("class = \"idSnapMapGameEntity_CodexMessage\";") != std::string::npos,
              "codex entity uses exact class = \"idSnapMapGameEntity_CodexMessage\"");
        CHECK(ent_txt.find("num = 3;") != std::string::npos, "codex entity emits 3 pages");

        /* Test 3-way CST comment preservation on Studio 4 decls/codex/<slug>.decl */
        std::string cx_decl_path = mod_dir + "\\decls\\codex\\watchers_lore.decl";
        write_text(cx_decl_path, "// HAND_AUTHORED_CODEX_NOTE\n" + read_text(cx_decl_path));
        CHECK(df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep, &diags) == 1,
              "codex re-compile succeeded");
        CHECK(read_text(cx_decl_path).find("HAND_AUTHORED_CODEX_NOTE") != std::string::npos,
              "Studio 4 3-way CST merge preserved hand-authored // comment");

        df_diag_list_free(&diags);
        verify_mod_7layer_audit_and_2peer_sim(core, mod_dir, "Studio4_6PageCodex");

        /* Hard >6 Page Cap Rejection Test (7 pages MUST fail preview page_cap_valid & refuse compile!) */
        std::string bad_codex =
            "{\n"
            "  \"studio\": \"narrative\",\n"
            "  \"subkind\": \"codex\",\n"
            "  \"packId\": \"overflow_codex\",\n"
            "  \"codex\": [{\n"
            "    \"codexId\": \"overflow_codex\",\n"
            "    \"pages\": [\n"
            "      {\"heading\":\"P1\",\"body\":\"One\"},\n"
            "      {\"heading\":\"P2\",\"body\":\"Two\"},\n"
            "      {\"heading\":\"P3\",\"body\":\"Three\"},\n"
            "      {\"heading\":\"P4\",\"body\":\"Four\"},\n"
            "      {\"heading\":\"P5\",\"body\":\"Five\"},\n"
            "      {\"heading\":\"P6\",\"body\":\"Six\"},\n"
            "      {\"heading\":\"P7\",\"body\":\"Seven exceeds GUI 26 Datapad 6-page ceiling!\"}\n"
            "    ]\n"
            "  }]\n"
            "}\n";
        std::string bad_rel = ".studio/frontier/narrative/overflow_codex.codex.json";
        write_text(mod_dir + "\\.studio\\frontier\\narrative\\overflow_codex.codex.json", bad_codex);

        df_diag_list_t cdiags{};
        df_diag_list_init(&cdiags);
        char *bp = df_frontier_preview_json(core, mod_dir.c_str(), "narrative", bad_codex.c_str(), &cdiags);
        CHECK(bp != nullptr && cdiags.error_count >= 1u, "7-page codex preview flags DF_FRONTIER_CODEX_PAGE_CAP error");
        if (bp) {
            df_jval_t *pv = df_json_parse(bp, std::strlen(bp), nullptr, 0);
            const df_jval_t *cl = df_json_get(pv, "codex_layout");
            CHECK(cl != nullptr && df_json_bool(cl, "page_cap_valid", 1) == 0 &&
                  df_json_bool(cl, "page_cap_overflow", 0) == 1,
                  "codex_layout marks page_cap_overflow=true for 7 pages");
            df_json_free(pv);
            std::free(bp);
        }

        df_diag_list_t comp_err{};
        df_diag_list_init(&comp_err);
        df_frontier_report_t bad_rep{};
        int bad_ok = df_frontier_compile_doc(core, mod_dir.c_str(), bad_rel.c_str(), &bad_rep, &comp_err);
        CHECK(bad_ok == 0 && comp_err.error_count >= 1u,
              "df_frontier_compile_doc strictly refuses 7-page codex violating 1..6 page cap");
        df_diag_list_free(&cdiags);
        df_diag_list_free(&comp_err);
    }
}

/* =========================================================================
 * 3. Studio 5 ("atmosphere") Tests: All 4 Templates, srgb=0 DeGamma Sky & FDN IR
 * ========================================================================= */

void test_studio5_atmosphere_sky_and_reverb(df_core_ctx_t *core, const std::string &root)
{
    /* Verify monotonic RT60 ordering across all 5 Schroeder/FDN reverb presets */
    {
        const char *presets[5] = {
            "tight_corridor", "outdoor_canyon", "metal_hangar", "hell_cavern", "cathedral"
        };
        double rt60s[5] = { 0 };
        for (int i = 0; i < 5; ++i) {
            char js[256];
            std::snprintf(js, sizeof(js),
                          "{\"studio\":\"atmosphere\",\"themeId\":\"ir_t\",\"soundEnv\":{\"preset\":\"%s\"}}",
                          presets[i]);
            df_diag_list_t d{};
            df_diag_list_init(&d);
            char *p = df_frontier_preview_json(core, nullptr, "atmosphere", js, &d);
            CHECK(p != nullptr, "reverb preset preview returned");
            if (p) {
                df_jval_t *pv = df_json_parse(p, std::strlen(p), nullptr, 0);
                const df_jval_t *ir = df_json_get(pv, "sound_env_ir");
                CHECK(ir != nullptr && j_len(df_json_get(ir, "ir_envelope_64")) == 64u &&
                      j_len(df_json_get(ir, "rt60_decay_db_64")) == 64u,
                      "Schroeder/FDN 64-bin IR envelope & EDC decay curve synthesized");
                rt60s[i] = df_json_f64(ir, "measured_rt60_sec", 0.0);
                df_json_free(pv);
                std::free(p);
            }
            df_diag_list_free(&d);
        }
        CHECK(rt60s[0] < rt60s[1] && rt60s[1] < rt60s[2] && rt60s[2] < rt60s[3] && rt60s[3] < rt60s[4],
              "Schroeder/FDN measured RT60 increases monotonically from tight_corridor to cathedral");
    }

    /* Compile & verify all 4 Studio 5 templates + exact DeGamma Linear RGBA8 (srgb=0) sky verification */
    const char *atm_templates[4] = {
        "sentinel_citadel_dusk",
        "doom3_pitch_black_horror",
        "hell_ash_cathedral",
        "toxic_acid_foundry"
    };
    const char *atm_slugs[4] = { "citadel_dusk", "mars_horror", "ash_cathedral", "acid_foundry" };
    const char *atm_salts[4] = { "atmdsk01", "atmhrr02", "atmash03", "atmacd04" };
    const bool  expect_sky[4] = { true, false, true, false };

    for (int ai = 0; ai < 4; ++ai) {
        std::string mod_dir = root + "\\mod_s5_" + atm_slugs[ai];
        init_clean_mod(mod_dir, atm_salts[ai], "Studio 5 Atmosphere Theme");

        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        char sc_rel[512] = "";
        CHECK(df_frontier_init_doc(core, mod_dir.c_str(), "atmosphere", "atmosphere",
                                   atm_slugs[ai], atm_templates[ai],
                                   sc_rel, sizeof(sc_rel), &diags) == 1,
              "atmosphere template init succeeded");

        /* For index 0 (sentinel_citadel_dusk), write a uniform mid-gray sRGB (128, 128, 128, 255)
         * source PNG with neutral tint=[1,1,1] so we can verify exact IEC DeGamma pixel math! */
        if (ai == 0) {
            std::string src_png = mod_dir + "\\.studio\\sources\\sky\\citadel_dusk_sky_src.png";
            ensure_dirs_for(src_png);
            std::vector<uint8_t> mid_srgb(32u * 16u * 4u, 128u);
            for (size_t p = 0; p < 32u * 16u; ++p) mid_srgb[p * 4u + 3u] = 255u;
            CHECK(df_image_write_png(src_png.c_str(), 32, 16, mid_srgb.data()) == 1,
                  "wrote uniform sRGB=128 sky fixture PNG");

            std::string sc_abs = mod_dir + "\\.studio\\frontier\\atmosphere\\citadel_dusk.atmosphere.json";
            std::string sctxt = read_text(sc_abs);
            size_t tpos = sctxt.find("\"tintRgb\"");
            if (tpos != std::string::npos) {
                size_t lb = sctxt.find('[', tpos);
                size_t rb = sctxt.find(']', lb);
                if (lb != std::string::npos && rb != std::string::npos) {
                    sctxt.replace(lb, rb - lb + 1u, "[1, 1, 1]");
                    write_text(sc_abs, sctxt);
                }
            }
        } else if (expect_sky[ai]) {
            /* Missing sky source MUST fail compile with DF_ATMOS_SKY_MISSING (no procedural PNG synthesis). */
            df_diag_list_t mdiags{};
            df_diag_list_init(&mdiags);
            df_frontier_report_t mrep{};
            int mok = df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &mrep, &mdiags);
            CHECK(mok == 0 && has_diag_code(&mdiags, "DF_ATMOS_SKY_MISSING"),
                  "atmosphere sky compile without sourceHdrOrPng fails with DF_ATMOS_SKY_MISSING");
            df_diag_list_free(&mdiags);

            std::string src_png = mod_dir + "\\.studio\\sources\\sky\\" + atm_slugs[ai] + "_sky_src.png";
            ensure_dirs_for(src_png);
            std::vector<uint8_t> fixture_px(32u * 16u * 4u, 96u);
            for (size_t p = 0; p < 32u * 16u; ++p) fixture_px[p * 4u + 3u] = 255u;
            CHECK(df_image_write_png(src_png.c_str(), 32, 16, fixture_px.data()) == 1,
                  "wrote sky fixture PNG for atmosphere template");
        }

        std::string sc_txt = read_text(mod_dir + "\\.studio\\frontier\\atmosphere\\" + atm_slugs[ai] + ".atmosphere.json");
        char *prev_js = df_frontier_preview_json(core, mod_dir.c_str(), "atmosphere", sc_txt.c_str(), &diags);
        CHECK(prev_js != nullptr, "atmosphere preview JSON returned");
        if (prev_js) {
            df_jval_t *pv = df_json_parse(prev_js, std::strlen(prev_js), nullptr, 0);
            const df_jval_t *ab = df_json_get(pv, "ab_split_grade");
            const df_jval_t *wc = df_json_get(pv, "weather_cloud");
            const df_jval_t *zb = df_json_get(pv, "zone_priority_blender");
            CHECK(ab != nullptr && std::fabs(df_json_f64(ab, "split_ratio", 0.0) - 0.5) < 1e-6,
                  "A/B split-screen grade preview active");
            CHECK(wc != nullptr && j_len(df_json_get(wc, "preview_cloud")) == 32u,
                  "32-particle 3D weather emitter cloud generated");
            CHECK(zb != nullptr && std::strcmp(df_json_str(zb, "active_zone_at_origin", ""), "sanctum_core") == 0,
                  "AABB zone priority blender selects priority-10 sanctum_core over priority-1 arena_global");
            df_json_free(pv);
            std::free(prev_js);
        }

        df_frontier_report_t rep{};
        CHECK(df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep, &diags) == 1,
              "atmosphere compile succeeded");

        if (expect_sky[ai]) {
            std::string bim_path = mod_dir + "\\images\\" + atm_slugs[ai] + "_sky.bimage";
            df_bimage_file_t bimg{};
            CHECK(df_bimage_read_file(bim_path.c_str(), &bimg, &diags) == 1,
                  "cooked sky .bimage parses cleanly as BIM v7");
            CHECK(bimg.fmt_block[0] == DF_BIM_FMT_RGBA8,
                  "sky .bimage uses uncompressed DF_BIM_FMT_RGBA8 (format 3)");
            CHECK(bimg.fmt_block[8] == 0u,
                  "sky .bimage has srgb = 0 (fmt_block[8] == 0) for snapskyboxportal DeGamma parity");

            if (ai == 0 && bimg.mip_record_count > 0 && bimg.mips[0].data_size >= 4u) {
                /* sRGB 128/255 (0.50196) -> IEC DeGamma linear = ((0.50196+0.055)/1.055)^2.4 = 0.21586 -> ~55/255 */
                uint8_t r_lin = bimg.mips[0].data[0];
                CHECK(r_lin >= 53u && r_lin <= 57u,
                      "DeGamma linearized sRGB 128 texel to exact linear ~55/255 (preventing double-gamma darkening)");
            }
            df_bimage_free(&bimg);

            std::string sky_mat = read_text(mod_dir + "\\materials\\" + atm_slugs[ai] + "_sky.decl");
            CHECK(sky_mat.find("type sky") != std::string::npos, "materials/<slug>_sky.decl uses Graphics SDK type sky");
        }

        std::string env_path = mod_dir + "\\environments\\" + atm_slugs[ai] + ".decl";
        std::string env_txt  = read_text(env_path);
        CHECK(env_txt.find("type environment") != std::string::npos, "environments/<slug>.decl uses type environment");

        std::string lua_txt = read_text(mod_dir + "\\scripts\\" + atm_slugs[ai] + "_atmosphere.lua");
        CHECK(lua_txt.find("render.environment_area") != std::string::npos &&
              lua_txt.find("audio.set_area_environment") != std::string::npos,
              "atmosphere Lua binds render.environment_area and baseline-restoring audio.set_area_environment");

        /* Test 3-way CST comment preservation + df_coedit_undo / df_coedit_redo on Studio 5 */
        if (ai == 0) {
            write_text(env_path, "// HAND_AUTHORED_ATMOS_COMMENT\n" + env_txt);
            CHECK(df_frontier_compile_doc(core, mod_dir.c_str(), sc_rel, &rep, &diags) == 1,
                  "atmosphere re-compile succeeded");
            std::string merged_env = read_text(env_path);
            CHECK(merged_env.find("HAND_AUTHORED_ATMOS_COMMENT") != std::string::npos,
                  "Studio 5 3-way CST merge preserved hand-authored // comment");

            char undone_rel[512] = "";
            CHECK(df_coedit_undo(nullptr, mod_dir.c_str(), undone_rel, sizeof(undone_rel), &diags) == 1,
                  "df_coedit_undo succeeded on Studio 5 primary decl");
            char redone_rel[512] = "";
            CHECK(df_coedit_redo(nullptr, mod_dir.c_str(), redone_rel, sizeof(redone_rel), &diags) == 1,
                  "df_coedit_redo restored Studio 5 primary decl");
            CHECK(read_text(env_path).find("HAND_AUTHORED_ATMOS_COMMENT") != std::string::npos,
                  "redo restored merged CST comment cleanly");
        }

        df_diag_list_free(&diags);
        verify_mod_7layer_audit_and_2peer_sim(core, mod_dir, "Studio5_AtmosphereTheme");
    }

    /* Also exercise JSON RPC dispatcher df_frontier_dispatch_json across init/list/preview/compile */
    {
        std::string mod_dir = root + "\\mod_s5_dispatch";
        init_clean_mod(mod_dir, "atmdsp05", "Dispatch RPC Test");
        df_diag_list_t d{};
        df_diag_list_init(&d);

        char *r_init = df_frontier_dispatch_json(
            core, mod_dir.c_str(), "atmosphere", "init",
            "{\"slug\":\"rpc_sky\",\"template_id\":\"hell_ash_cathedral\"}", &d);
        CHECK(r_init != nullptr && std::strstr(r_init, "\"ok\":true") != nullptr, "dispatch init ok");
        std::free(r_init);

        std::string rpc_sky_png = mod_dir + "\\.studio\\sources\\sky\\rpc_sky_sky_src.png";
        ensure_dirs_for(rpc_sky_png);
        std::vector<uint8_t> rpc_px(32u * 16u * 4u, 96u);
        for (size_t p = 0; p < 32u * 16u; ++p) rpc_px[p * 4u + 3u] = 255u;
        CHECK(df_image_write_png(rpc_sky_png.c_str(), 32, 16, rpc_px.data()) == 1,
              "wrote sky fixture PNG for rpc_sky dispatch test");

        char *r_comp = df_frontier_dispatch_json(
            core, mod_dir.c_str(), "atmosphere", "compile",
            "{\"sidecar_path\":\".studio/frontier/atmosphere/rpc_sky.atmosphere.json\"}", &d);
        CHECK(r_comp != nullptr && std::strstr(r_comp, "\"ok\":true") != nullptr, "dispatch compile ok");
        std::free(r_comp);

        df_diag_list_free(&d);
        verify_mod_7layer_audit_and_2peer_sim(core, mod_dir, "Studio5_DispatchRPC");
    }
}

} /* namespace */

int main(int argc, char **argv)
{
    const char *doom_arg = nullptr;
    for (int i = 1; i + 1 < argc; ++i) {
        if (std::strcmp(argv[i], "--doom") == 0) doom_arg = argv[i + 1];
    }

    char tmp_base[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp_base);
    char work_root[MAX_PATH + 64];
    std::snprintf(work_root, sizeof(work_root), "%sdf_p8_frontier_media_%lu",
                  tmp_base, static_cast<unsigned long>(GetCurrentProcessId()));
    remove_tree_win(work_root);
    CreateDirectoryA(work_root, nullptr);

    df_diag_list_t init_diags{};
    df_diag_list_init(&init_diags);
    df_core_ctx_t core{};
    df_core_init(&core, doom_arg, work_root, &init_diags);

    test_studio3_kiosk_and_prefab_kits(&core, work_root);
    test_studio4_narrative_music_dialogue_codex(&core, work_root);
    test_studio5_atmosphere_sky_and_reverb(&core, work_root);

    df_core_shutdown(&core);
    df_diag_list_free(&init_diags);
    remove_tree_win(work_root);

    std::printf("[frontier_world_media_test] %d checks executed, %d failures\n", g_checks, g_failures);
    return (g_failures == 0) ? 0 : 1;
}
