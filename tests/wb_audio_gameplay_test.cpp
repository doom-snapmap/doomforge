/* wb_audio_gameplay_test.cpp -- End-to-end verification suite for Phase 3 Lane 4:
 *   1. Synthetic .wav silence trim + peak/RMS loudness normalize + v113 .wem/.bnk recipe
 *      cook passing df_audit_mod Layer 3 topological HIRC validation
 *   2. Dynamic Combat Music State Machine .bnk + Lua driver passing df_sim_mod (coop_peers=2)
 *   3. Zero-Cloud Phoneme Lip-Sync Facial .bmd6anim VO Baker on multi-syllable synthetic
 *      .wav + transcript "rip and tear until it is done" (jaw opens on speech bursts,
 *      closes on silent windows, and passes df_audit_mod)
 *   4. Stock Decl Minimal CST Diff Generator emitting only changed keys and preserving
 *      hand-authored // comments & tweaks across 3-way CST re-cooks
 *   5. Self-contained .dfkit.json Prefab-Mod Kit export from Mod A (with Base64 binary .bnk)
 *      and import into Mod B with automatic salt rebinding passing df_audit_mod + df_sim_mod
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "workbenches/df_workbenches.h"
#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "cook/df_cook.h"
#include "cook/audio/df_audio_ext.h"
#include "cook/model/df_model_ext.h"
#include "audit/df_audit.h"
#include "sim/df_sim.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static constexpr double kPi = 3.14159265358979323846;

static void remove_tree_win(const std::string &dir)
{
    std::string pat = dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            std::string child = dir + "\\" + fd.cFileName;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_win(child);
            else DeleteFileA(child.c_str());
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir.c_str());
}

static void ensure_dirs_for(const std::string &full)
{
    for (size_t i = 0; i < full.size(); ++i) {
        if (full[i] == '\\' || full[i] == '/') {
            if (i <= 2 && full.size() >= 2 && full[1] == ':') continue;
            std::string sub = full.substr(0, i);
            if (!sub.empty()) CreateDirectoryA(sub.c_str(), nullptr);
        }
    }
}

static bool write_bytes(const std::string &path, const void *data, size_t len)
{
    ensure_dirs_for(path);
    FILE *fp = std::fopen(path.c_str(), "wb");
    if (!fp) return false;
    size_t n = (len > 0) ? std::fwrite(data, 1, len, fp) : 0;
    std::fclose(fp);
    return n == len;
}

static bool read_bytes(const std::string &path, std::vector<uint8_t> &out)
{
    out.clear();
    FILE *fp = std::fopen(path.c_str(), "rb");
    if (!fp) return false;
    std::fseek(fp, 0, SEEK_END);
    long sz = std::ftell(fp);
    if (sz < 0) { std::fclose(fp); return false; }
    std::fseek(fp, 0, SEEK_SET);
    out.resize((size_t)sz);
    if (sz > 0 && std::fread(out.data(), 1, (size_t)sz, fp) != (size_t)sz) {
        std::fclose(fp);
        return false;
    }
    std::fclose(fp);
    return true;
}

static std::string read_text(const std::string &path)
{
    std::vector<uint8_t> b;
    if (!read_bytes(path, b)) return "";
    return std::string((const char *)b.data(), b.size());
}

static void write_wav_mono16(const std::string &path, uint32_t sr, const std::vector<int16_t> &pcm)
{
    uint32_t data_sz = (uint32_t)(pcm.size() * 2u);
    uint32_t riff_sz = 36u + data_sz;
    std::vector<uint8_t> w;
    w.reserve(44u + data_sz);
    auto u16 = [&](uint16_t v) { w.push_back((uint8_t)v); w.push_back((uint8_t)(v >> 8)); };
    auto u32 = [&](uint32_t v) {
        w.push_back((uint8_t)v); w.push_back((uint8_t)(v >> 8));
        w.push_back((uint8_t)(v >> 16)); w.push_back((uint8_t)(v >> 24));
    };
    w.insert(w.end(), { 'R', 'I', 'F', 'F' }); u32(riff_sz);
    w.insert(w.end(), { 'W', 'A', 'V', 'E' });
    w.insert(w.end(), { 'f', 'm', 't', ' ' }); u32(16u);
    u16(1u); u16(1u); u32(sr); u32(sr * 2u); u16(2u); u16(16u);
    w.insert(w.end(), { 'd', 'a', 't', 'a' }); u32(data_sz);
    for (int16_t s : pcm) u16((uint16_t)s);
    write_bytes(path, w.data(), w.size());
}

static std::string json_esc(const std::string &s)
{
    std::string out;
    for (char c : s) {
        if (c == '\\') out += "\\\\";
        else if (c == '"') out += "\\\"";
        else if (c == '\n') out += "\\n";
        else if (c == '\t') out += "\\t";
        else out.push_back(c);
    }
    return out;
}

static void print_diags_on_fail(const df_diag_list_t &diags, const char *label)
{
    if (diags.error_count == 0 && diags.warning_count == 0) return;
    std::fprintf(stderr, "--- Diagnostics for %s (errors=%zu, warnings=%zu) ---\n",
                 label, diags.error_count, diags.warning_count);
    for (size_t i = 0; i < diags.count; ++i) {
        const df_diag_t &d = diags.items[i];
        std::fprintf(stderr, "  [L%d sev=%d %s] %s:%d -- %s\n",
                     d.layer, (int)d.severity,
                     d.code ? d.code : "",
                     d.file ? d.file : "",
                     d.line,
                     d.message ? d.message : "");
    }
}

static void init_mod_with_salt(const std::string &mod_dir, const char *salt8, const char *title)
{
    remove_tree_win(mod_dir);
    char mod_json[512];
    std::snprintf(mod_json, sizeof(mod_json),
                  "{\n"
                  "  \"name\": \"%s\",\n"
                  "  \"author\": \"DoomforgeTest\",\n"
                  "  \"snapmap-plus\": {\n"
                  "    \"format\": 2,\n"
                  "    \"salt\": \"%s\"\n"
                  "  }\n"
                  "}\n",
                  title, salt8);
    write_bytes(mod_dir + "\\mod.json", mod_json, std::strlen(mod_json));
    df_diag_list_t d;
    df_diag_list_init(&d);
    df_studio_ensure_layout(mod_dir.c_str(), &d);
    df_diag_list_free(&d);
}

static float quat_angle_delta_deg(const float q0[4], const float q1[4])
{
    float dot = q0[0] * q1[0] + q0[1] * q1[1] + q0[2] * q1[2] + q0[3] * q1[3];
    dot = std::fabs(dot);
    if (dot > 1.0f) dot = 1.0f;
    return (float)(2.0 * std::acos((double)dot) * (180.0 / kPi));
}

/* -------------------------------------------------------------------------
 * Test 1: Silence Trim + Peak/RMS Loudness Normalize + Soundbank HIRC Audit
 * ------------------------------------------------------------------------- */
static void test_audio_dsp_and_soundbank_hirc(df_core_ctx_t *core, const std::string &root)
{
    std::string mod_dir = root + "\\mod_audio_hirc";
    init_mod_with_salt(mod_dir, "audhrc01", "Audio HIRC Test");

    /* Generate synthetic WAV: 150ms lead silence + 400ms quiet -18 dBFS tone + 150ms tail silence */
    const uint32_t sr = 48000;
    const size_t lead = 7200;
    const size_t body = 19200;
    const size_t tail = 7200;
    std::vector<int16_t> samples(lead + body + tail, 0);
    for (size_t i = 0; i < body; ++i) {
        double t = (double)i / (double)sr;
        samples[lead + i] = (int16_t)std::llround(std::sin(2.0 * kPi * 440.0 * t) * 4120.0);
    }
    std::string src_wav1 = root + "\\raw_quiet_1.wav";
    write_wav_mono16(src_wav1, sr, samples);

    std::vector<int16_t> samples2(lead + body + tail, 0);
    for (size_t i = 0; i < body; ++i) {
        double t = (double)i / (double)sr;
        samples2[lead + i] = (int16_t)std::llround(std::sin(2.0 * kPi * 660.0 * t) * 3200.0);
    }
    std::string src_wav2 = root + "\\raw_quiet_2.wav";
    write_wav_mono16(src_wav2, sr, samples2);

    /* 1a. Peak normalize + silence trim */
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        char *res_json = nullptr;
        std::string p = "{\"input_path\":\"" + json_esc(src_wav1) +
                        "\",\"stem\":\"laser_shot\",\"silence_threshold_db\":-42.0,"
                        "\"loudness_mode\":\"peak\",\"target_db\":-1.0}";
        int rc = df_wb_audio_gameplay_dispatch(core, nullptr, mod_dir.c_str(),
                                               "audio", "normalize_clip", p.c_str(),
                                               &res_json, &diags);
        print_diags_on_fail(diags, "normalize_clip(peak)");
        CHECK(rc == 1 && res_json != nullptr, "normalize_clip(peak) succeeded");
        if (res_json) {
            std::string js(res_json);
            CHECK(js.find("\"trimmed_lead_frames\":71") != std::string::npos ||
                  js.find("\"trimmed_lead_frames\":72") != std::string::npos,
                  "leading 150ms silence trimmed accurately");
            CHECK(js.find("\"trimmed_tail_frames\":71") != std::string::npos ||
                  js.find("\"trimmed_tail_frames\":72") != std::string::npos,
                  "trailing 150ms silence trimmed accurately");
            df_audio_pcm_t dec{};
            std::string staged_wav = mod_dir + "\\.studio\\sources\\audio\\laser_shot.wav";
            CHECK(df_audio_decode_file(staged_wav.c_str(), &dec, &diags) == 1, "staged 48kHz WAV decodes cleanly");
            CHECK(dec.sample_rate == 48000u && dec.frame_count < 20500u && dec.frame_count >= 19000u,
                  "staged WAV has trimmed frame count at 48 kHz");
            int max_abs = 0;
            for (size_t i = 0; i < dec.frame_count * dec.channels; ++i) {
                int a = std::abs((int)dec.samples[i]);
                if (a > max_abs) max_abs = a;
            }
            double peak_db = 20.0 * std::log10((double)max_abs / 32768.0);
            CHECK(std::fabs(peak_db - (-1.0)) < 0.25, "normalized peak loudness within 0.25 dB of -1.0 dBFS");
            df_audio_pcm_free(&dec);
            std::free(res_json);
        }
        df_diag_list_free(&diags);
    }

    /* 1b. RMS normalize */
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        char *res_json = nullptr;
        std::string p = "{\"input_path\":\"" + json_esc(src_wav1) +
                        "\",\"stem\":\"laser_rms\",\"silence_threshold_db\":-42.0,"
                        "\"loudness_mode\":\"rms\",\"target_db\":-14.0}";
        int rc = df_wb_audio_gameplay_dispatch(core, nullptr, mod_dir.c_str(),
                                               "audio", "normalize_clip", p.c_str(),
                                               &res_json, &diags);
        CHECK(rc == 1 && res_json != nullptr, "normalize_clip(rms) succeeded");
        if (res_json) std::free(res_json);
        df_diag_list_free(&diags);
    }

    /* 1c. Cook Soundbank Recipe (Random + Sequence multi-variation pools + 3D attenuation) */
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        char *res_json = nullptr;
        std::string p =
            "{"
            "\"bank_name\":\"wpn_plasma\","
            "\"events\":["
              "{"
                "\"stem\":\"plasma_fire\","
                "\"container_mode\":\"random\","
                "\"volume_db\":-1.5,"
                "\"attenuation_max_dist\":42.0,"
                "\"variations\":[\"" + json_esc(src_wav1) + "\",\"" + json_esc(src_wav2) + "\"]"
              "},"
              "{"
                "\"stem\":\"plasma_reload\","
                "\"container_mode\":\"sequence\","
                "\"volume_db\":0.0,"
                "\"attenuation_max_dist\":28.0,"
                "\"variations\":[\"" + json_esc(src_wav2) + "\"]"
              "}"
            "]"
            "}";
        int rc = df_wb_audio_gameplay_dispatch(core, nullptr, mod_dir.c_str(),
                                               "audio", "cook_soundbank_recipe", p.c_str(),
                                               &res_json, &diags);
        print_diags_on_fail(diags, "cook_soundbank_recipe");
        CHECK(rc == 1 && res_json != nullptr, "cook_soundbank_recipe succeeded");
        if (res_json) std::free(res_json);

        df_bnk_info_t binfo{};
        std::string bnk_win = mod_dir + "\\sounds\\wpn_plasma.bnk";
        CHECK(df_inspect_soundbank_file(bnk_win.c_str(), &binfo, &diags) == 1,
              "df_inspect_soundbank_file verified topological v113 HIRC .bnk");
        CHECK(binfo.bkhd_version == 113u && binfo.count_event == 2u && binfo.didx_count == 3u,
              "soundbank embeds 3 WEM variations across 2 HIRC events");
        CHECK(!read_text(mod_dir + "\\.studio\\recipes\\audio\\wpn_plasma.bnk.json").empty(),
              "persisted .studio/recipes/audio/wpn_plasma.bnk.json");
        CHECK(!read_text(mod_dir + "\\sounds\\plasma_fire.decl").empty(),
              "emitted sounds/plasma_fire.decl metadata decl");

        size_t undo_cnt = 0;
        CHECK(df_undo_count(mod_dir.c_str(), &undo_cnt) == 1 && undo_cnt >= 4u,
              "transactional undo journal recorded audio cook writes");
        df_diag_list_free(&diags);
    }

    /* 1d. Full 7-layer df_audit_mod verification (including Layer 1 Rule-46 & Layer 3 HIRC) */
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_audit_opts_t aopts{};
        aopts.max_layer = 7;
        df_audit_report_t rep{};
        int ok = df_audit_mod(core, mod_dir.c_str(), &aopts, &rep, &diags);
        print_diags_on_fail(diags, "df_audit_mod(mod_audio_hirc)");
        CHECK(ok == 1 && rep.passed == 1 && diags.error_count == 0 && diags.warning_count == 0,
              "mod_audio_hirc passes all 7 layers of df_audit_mod with 0 errors and 0 warnings");
        df_diag_list_free(&diags);
    }
}

/* -------------------------------------------------------------------------
 * Test 2: Dynamic Combat Music State Machine (.bnk + 2-Peer Co-op Lua Sim)
 * ------------------------------------------------------------------------- */
static void test_combat_music_state_machine(df_core_ctx_t *core, const std::string &root)
{
    std::string mod_dir = root + "\\mod_combat_music";
    init_mod_with_salt(mod_dir, "musmod02", "Combat Music Test");

    df_diag_list_t diags;
    df_diag_list_init(&diags);
    char *res_json = nullptr;
    int rc = df_wb_audio_gameplay_dispatch(
        core, nullptr, mod_dir.c_str(),
        "audio", "cook_combat_music",
        "{\"name\":\"foundry\",\"stem_duration_s\":0.4}",
        &res_json, &diags);
    print_diags_on_fail(diags, "cook_combat_music");
    CHECK(rc == 1 && res_json != nullptr, "cook_combat_music succeeded");
    if (res_json) std::free(res_json);

    df_bnk_info_t binfo{};
    CHECK(df_inspect_soundbank_file((mod_dir + "\\sounds\\foundry_music.bnk").c_str(), &binfo, &diags) == 1,
          "combat music v113 .bnk passes df_inspect_soundbank_file");
    /* 4 play events + 4 stop events + 1 global stop_all event = 9 HIRC events */
    CHECK(binfo.didx_count == 4u && binfo.count_event == 9u,
          "foundry_music.bnk carries 4 looping stems and 9 Play/Stop HIRC events");
    CHECK(!read_text(mod_dir + "\\scripts\\lib\\foundry_music.lua").empty(),
          "emitted scripts/lib/foundry_music.lua");
    df_diag_list_free(&diags);

    /* Verify 7-layer audit (check_coop = 1) */
    {
        df_diag_list_t ad;
        df_diag_list_init(&ad);
        df_audit_opts_t aopts{};
        aopts.check_coop = 1;
        aopts.max_layer = 7;
        df_audit_report_t arep{};
        int ok = df_audit_mod(core, mod_dir.c_str(), &aopts, &arep, &ad);
        print_diags_on_fail(ad, "df_audit_mod(mod_combat_music)");
        CHECK(ok == 1 && arep.passed == 1 && ad.error_count == 0,
              "combat music mod passes df_audit_mod (check_coop=1) with 0 errors");
        df_diag_list_free(&ad);
    }

    /* Verify 2-peer Host + Client Co-op simulation under packet loss & reorder chaos */
    {
        df_diag_list_t sd;
        df_diag_list_init(&sd);
        df_sim_opts_t sopts{};
        sopts.ticks = 200;
        sopts.coop_peers = 2;
        sopts.packet_loss_pct = 5;
        sopts.reorder_pct = 10;
        sopts.seed = 4242u;
        df_sim_report_t srep{};
        int ok = df_sim_mod(core, mod_dir.c_str(), &sopts, &srep, &sd);
        print_diags_on_fail(sd, "df_sim_mod(mod_combat_music)");
        CHECK(ok == 1 && srep.passed == 1, "combat music Lua passes 2-peer df_sim_mod");
        CHECK(srep.scripts_loaded >= 1 && srep.coop_desync_faults == 0 && srep.cheat_guard_faults == 0 && sd.error_count == 0,
              "combat music Lua has 0 co-op authority desyncs and 0 runtime errors");
        df_diag_list_free(&sd);
    }
}

/* -------------------------------------------------------------------------
 * Test 3: Zero-Cloud Phoneme Lip-Sync Facial .bmd6anim VO Baker
 * ------------------------------------------------------------------------- */
static void test_phoneme_lipsync_vo_baker(df_core_ctx_t *core, const std::string &root)
{
    std::string mod_dir = root + "\\mod_lipsync_vo";
    init_mod_with_salt(mod_dir, "lipmod03", "LipSync VO Test");

    /* Synthesize 2.40 s @ 48 kHz multi-syllable WAV alternating:
     *   [0.00..0.25] silent pause
     *   [0.25..0.55] open vowel low-frequency harmonic burst
     *   [0.55..0.70] high-ZCR fricative noise burst
     *   [0.70..1.05] silent pause
     *   [1.05..1.45] open vowel harmonic burst
     *   [1.45..1.75] silent pause
     *   [1.75..2.08] vowel + fricative burst
     *   [2.08..2.40] silent pause
     */
    const uint32_t sr = 48000;
    const size_t total_f = (size_t)(2.40 * (double)sr);
    std::vector<int16_t> vo_pcm(total_f, 0);

    auto add_vowel = [&](double t0, double t1, double f0) {
        size_t i0 = (size_t)(t0 * sr);
        size_t i1 = std::min(total_f, (size_t)(t1 * sr));
        for (size_t i = i0; i < i1; ++i) {
            double u = (double)(i - i0) / (double)std::max<size_t>(1, i1 - i0);
            double env = std::sin(kPi * u);
            double t = (double)i / (double)sr;
            double s = 0.58 * std::sin(2.0 * kPi * f0 * t)
                     + 0.28 * std::sin(2.0 * kPi * (f0 * 2.0) * t)
                     + 0.14 * std::sin(2.0 * kPi * 740.0 * t);
            vo_pcm[i] = (int16_t)std::clamp((int)std::llround(s * env * 25000.0), -32767, 32767);
        }
    };
    auto add_fricative = [&](double t0, double t1) {
        size_t i0 = (size_t)(t0 * sr);
        size_t i1 = std::min(total_f, (size_t)(t1 * sr));
        uint32_t rng = 0x12345678u;
        double prev = 0.0;
        for (size_t i = i0; i < i1; ++i) {
            double u = (double)(i - i0) / (double)std::max<size_t>(1, i1 - i0);
            double env = std::sin(kPi * u);
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            double w = ((double)(rng & 0xFFFFu) / 32768.0) - 1.0;
            double hp = w - 0.88 * prev;
            prev = w;
            vo_pcm[i] = (int16_t)std::clamp((int)std::llround(hp * env * 9000.0), -32767, 32767);
        }
    };

    add_vowel(0.25, 0.55, 140.0);
    add_fricative(0.55, 0.70);
    add_vowel(1.05, 1.45, 155.0);
    add_vowel(1.75, 1.98, 135.0);
    add_fricative(1.98, 2.08);

    std::string vo_wav = root + "\\slayer_vo.wav";
    write_wav_mono16(vo_wav, sr, vo_pcm);

    df_diag_list_t diags;
    df_diag_list_init(&diags);
    char *res_json = nullptr;
    std::string p = "{\"name\":\"slayer_oath\",\"input_path\":\"" + json_esc(vo_wav) +
                    "\",\"transcript\":\"rip and tear until it is done\"}";
    int rc = df_wb_audio_gameplay_dispatch(core, nullptr, mod_dir.c_str(),
                                           "audio", "bake_lipsync_vo", p.c_str(),
                                           &res_json, &diags);
    print_diags_on_fail(diags, "bake_lipsync_vo");
    CHECK(rc == 1 && res_json != nullptr, "bake_lipsync_vo succeeded");
    if (res_json) std::free(res_json);

    /* Inspect cooked 8-joint facial .bmd6skl */
    std::vector<uint8_t> skl_bytes;
    CHECK(read_bytes(mod_dir + "\\meshes\\slayer_oath_face.bmd6skl", skl_bytes),
          "cooked meshes/slayer_oath_face.bmd6skl exists");
    df_md6skl_parsed_t skl{};
    CHECK(df_md6skl_parse(skl_bytes.data(), skl_bytes.size(), &skl, &diags) == 1,
          "df_md6skl_parse accepted auto-generated facial .bmd6skl");
    CHECK(skl.num_joints == 8u, "auto facial skeleton has 8 joints (outside R-004 8 < nj < 24 hazard)");
    int jaw_idx = -1;
    for (uint16_t j = 0; j < skl.num_joints; ++j) {
        if (_stricmp(skl.joints[j].name, "jaw") == 0) jaw_idx = (int)j;
    }
    CHECK(jaw_idx >= 0, "facial .bmd6skl contains named 'jaw' joint");

    /* Inspect & decode cooked R1 .bmd6anim across silent vs speech frames */
    std::vector<uint8_t> anim_bytes;
    CHECK(read_bytes(mod_dir + "\\animations\\slayer_oath.bmd6anim", anim_bytes),
          "cooked animations/slayer_oath.bmd6anim exists");
    df_md6anim_info_t ainfo{};
    CHECK(df_md6anim_inspect(anim_bytes.data(), anim_bytes.size(), &ainfo, &diags) == 1,
          "df_md6anim_inspect accepted cooked lip-sync .bmd6anim");
    CHECK(ainfo.frame_rate == 30u && ainfo.num_frames >= 70u,
          "lip-sync .bmd6anim cooked at 30 fps covering full 2.4s clip");

    if (jaw_idx >= 0 && ainfo.num_frames >= 70u) {
        auto decode_jaw_q = [&](uint32_t frame, float out_q[4]) {
            float quats[16][4] = {{0}};
            float trans[16][3] = {{0}};
            uint8_t hr[16] = {0}, ht[16] = {0};
            bool ok = df_md6anim_decode_frame(anim_bytes.data(), anim_bytes.size(),
                                              frame, 16u, quats, trans, hr, ht, &diags) != 0;
            if (ok) std::memcpy(out_q, quats[jaw_idx], 16);
            return ok;
        };

        float q_rest[4] = { 0, 0, 0, 1 };
        CHECK(decode_jaw_q(0u, q_rest), "decoded rest frame 0");

        /* Silent pause windows: t=0.07s (f=2), t=0.87s (f=26), t=1.60s (f=48), t=2.30s (f=69) */
        float q_sil1[4], q_sil2[4], q_sil3[4], q_sil4[4];
        CHECK(decode_jaw_q(2u, q_sil1) && decode_jaw_q(26u, q_sil2) &&
              decode_jaw_q(48u, q_sil3) && decode_jaw_q(69u, q_sil4),
              "decoded silent pause frames");
        CHECK(quat_angle_delta_deg(q_rest, q_sil1) < 0.5f &&
              quat_angle_delta_deg(q_rest, q_sil2) < 0.5f &&
              quat_angle_delta_deg(q_rest, q_sil3) < 0.5f &&
              quat_angle_delta_deg(q_rest, q_sil4) < 0.5f,
              "jaw closes cleanly to < 0.5 deg rest pose during all silent pause windows");

        /* Speech vowel bursts: t=0.40s (f=12), t=1.23s (f=37), t=1.87s (f=56) */
        float q_vow1[4], q_vow2[4], q_vow3[4], q_fric[4];
        CHECK(decode_jaw_q(12u, q_vow1) && decode_jaw_q(37u, q_vow2) &&
              decode_jaw_q(56u, q_vow3) && decode_jaw_q(19u, q_fric),
              "decoded vowel and fricative speech frames");
        float ang_v1 = quat_angle_delta_deg(q_rest, q_vow1);
        float ang_v2 = quat_angle_delta_deg(q_rest, q_vow2);
        float ang_v3 = quat_angle_delta_deg(q_rest, q_vow3);
        float ang_fr = quat_angle_delta_deg(q_rest, q_fric);
        CHECK(ang_v1 > 6.0f && ang_v2 > 6.0f && ang_v3 > 6.0f,
              "jaw opens significantly (> 6 deg) during all voiced vowel speech bursts");
        CHECK(ang_v1 > ang_fr,
              "open vowel burst drives wider jaw rotation than high-ZCR fricative sibilant burst");
    }

    df_md6skl_free(&skl);
    CHECK(!read_text(mod_dir + "\\.studio\\recipes\\audio\\slayer_oath.lipsync.json").empty(),
          "persisted .studio/recipes/audio/slayer_oath.lipsync.json");

    /* Also verify baking against an explicit caller-supplied target .bmd6skl */
    {
        char *res2 = nullptr;
        std::string p2 = "{\"name\":\"slayer_followup\",\"input_path\":\"" + json_esc(vo_wav) +
                         "\",\"skeleton_path\":\"meshes/slayer_oath_face.bmd6skl\","
                         "\"transcript\":\"until it is done\"}";
        int rc2 = df_wb_audio_gameplay_dispatch(core, nullptr, mod_dir.c_str(),
                                                "audio", "bake_lipsync_vo", p2.c_str(),
                                                &res2, &diags);
        print_diags_on_fail(diags, "bake_lipsync_vo(explicit_skel)");
        CHECK(rc2 == 1 && res2 != nullptr, "bake_lipsync_vo with explicit skeleton_path succeeded");
        if (res2) std::free(res2);
        std::vector<uint8_t> ab2;
        CHECK(read_bytes(mod_dir + "\\animations\\slayer_followup.bmd6anim", ab2) && ab2.size() > 64u,
              "cooked animations/slayer_followup.bmd6anim against supplied skeleton");
    }
    df_diag_list_free(&diags);

    /* Verify full 7-layer df_audit_mod passes cleanly */
    {
        df_diag_list_t ad;
        df_diag_list_init(&ad);
        df_audit_opts_t aopts{};
        aopts.max_layer = 7;
        df_audit_report_t arep{};
        int ok = df_audit_mod(core, mod_dir.c_str(), &aopts, &arep, &ad);
        print_diags_on_fail(ad, "df_audit_mod(mod_lipsync_vo)");
        CHECK(ok == 1 && arep.passed == 1 && ad.error_count == 0,
              "lip-sync VO mod (.bmd6skl + .bmd6anim + .bnk + .decl) passes df_audit_mod with 0 errors");
        df_diag_list_free(&ad);
    }
}

/* -------------------------------------------------------------------------
 * Test 4: Stock Decl Minimal CST Diff & Comment Preservation on Re-Cook
 * ------------------------------------------------------------------------- */
static void test_stock_decl_minimal_diff_and_cst_merge(df_core_ctx_t *core, const std::string &root)
{
    std::string mod_dir = root + "\\mod_decl_diff";
    init_mod_with_salt(mod_dir, "dclmod04", "Decl Diff Test");

    const char *base_decl =
        "{\n"
        "\tedit = {\n"
        "\t\thealth = 150;\n"
        "\t\tmass = 120;\n"
        "\t\twalkSpeed = 240;\n"
        "\t\tfov = 110;\n"
        "\t\tisSolid = true;\n"
        "\t\tallowFriendlyFireDamage = false;\n"
        "\t}\n"
        "}\n";

    const char *edited_v1 =
        "{\n"
        "\tedit = {\n"
        "\t\thealth = 325;\n"
        "\t\tmass = 120;\n"
        "\t\twalkSpeed = 310;\n"
        "\t\tfov = 110;\n"
        "\t\tisSolid = true;\n"
        "\t\tallowFriendlyFireDamage = false;\n"
        "\t}\n"
        "}\n";

    df_diag_list_t diags;
    df_diag_list_init(&diags);

    /* Save minimal override v1 */
    {
        char *res_json = nullptr;
        std::string p =
            "{"
            "\"stock_decl_name\":\"snapmaps/props/new/barrel01\","
            "\"target_rel_path\":\"entities/elite_imp.decl\","
            "\"base_decl_text\":\"" + json_esc(base_decl) + "\","
            "\"edited_decl_text\":\"" + json_esc(edited_v1) + "\""
            "}";
        int rc = df_wb_audio_gameplay_dispatch(core, nullptr, mod_dir.c_str(),
                                               "gameplay", "save_decl_override", p.c_str(),
                                               &res_json, &diags);
        print_diags_on_fail(diags, "save_decl_override(v1)");
        CHECK(rc == 1 && res_json != nullptr, "save_decl_override(v1) succeeded");
        if (res_json) std::free(res_json);
    }

    std::string decl_path = mod_dir + "\\entities\\elite_imp.decl";
    std::string disk_v1 = read_text(decl_path);
    CHECK(disk_v1.find("inherit = \"snapmaps/props/new/barrel01\"") != std::string::npos,
          "minimal override includes inherit parent");
    CHECK(disk_v1.find("health = 325") != std::string::npos &&
          disk_v1.find("walkSpeed = 310") != std::string::npos,
          "minimal override emits modified health and walkSpeed keys");
    CHECK(disk_v1.find("mass") == std::string::npos &&
          disk_v1.find("fov") == std::string::npos &&
          disk_v1.find("isSolid") == std::string::npos &&
          disk_v1.find("allowFriendlyFireDamage") == std::string::npos,
          "minimal override omits all 4 unmodified stock keys");

    /* Author hand-edits the saved .decl on disk: adds // balance comment and custom key */
    std::string hand_edited =
        "// Designer balance note: elite tier wave 5\n" + disk_v1;
    size_t walk_pos = hand_edited.find("walkSpeed = 310;");
    CHECK(walk_pos != std::string::npos, "located walkSpeed in v1 decl");
    if (walk_pos != std::string::npos) {
        hand_edited.insert(walk_pos, "// Keep sprint snappy\n\t\tpainThreshold = 45;\n\t\t");
    }
    write_bytes(decl_path, hand_edited.data(), hand_edited.size());

    /* Re-cook v2 from workbench updating health -> 450 */
    const char *edited_v2 =
        "{\n"
        "\tedit = {\n"
        "\t\thealth = 450;\n"
        "\t\tmass = 120;\n"
        "\t\twalkSpeed = 310;\n"
        "\t\tfov = 110;\n"
        "\t\tisSolid = true;\n"
        "\t\tallowFriendlyFireDamage = false;\n"
        "\t}\n"
        "}\n";
    {
        char *res_json = nullptr;
        std::string p =
            "{"
            "\"stock_decl_name\":\"snapmaps/props/new/barrel01\","
            "\"target_rel_path\":\"entities/elite_imp.decl\","
            "\"base_decl_text\":\"" + json_esc(base_decl) + "\","
            "\"edited_decl_text\":\"" + json_esc(edited_v2) + "\""
            "}";
        int rc = df_wb_audio_gameplay_dispatch(core, nullptr, mod_dir.c_str(),
                                               "gameplay", "save_decl_override", p.c_str(),
                                               &res_json, &diags);
        print_diags_on_fail(diags, "save_decl_override(v2)");
        CHECK(rc == 1 && res_json != nullptr, "save_decl_override(v2) 3-way CST merge succeeded");
        if (res_json) std::free(res_json);
    }

    std::string disk_v2 = read_text(decl_path);
    CHECK(disk_v2.find("health = 450") != std::string::npos,
          "re-cook updated health to 450");
    CHECK(disk_v2.find("// Designer balance note: elite tier wave 5") != std::string::npos &&
          disk_v2.find("// Keep sprint snappy") != std::string::npos,
          "3-way CST re-cook preserved both hand-authored // comments");
    CHECK(disk_v2.find("painThreshold = 45") != std::string::npos,
          "3-way CST re-cook preserved hand-authored painThreshold tweak");

    df_audit_opts_t aopts{};
    aopts.max_layer = 7;
    df_audit_report_t arep{};
    int ok = df_audit_mod(core, mod_dir.c_str(), &aopts, &arep, &diags);
    print_diags_on_fail(diags, "df_audit_mod(mod_decl_diff)");
    CHECK(ok == 1 && arep.passed == 1 && diags.error_count == 0,
          "merged minimal override .decl passes df_audit_mod with 0 errors");
    df_diag_list_free(&diags);
}

/* -------------------------------------------------------------------------
 * Test 5: Companion Scene + .dfkit.json Export (Mod A) -> Import (Mod B)
 * ------------------------------------------------------------------------- */
static void test_companion_and_prefab_kit_roundtrip(df_core_ctx_t *core, const std::string &root)
{
    std::string mod_a = root + "\\mod_kit_src_a";
    std::string mod_b = root + "\\mod_kit_dst_b";
    std::string kit_file = root + "\\breach_companion.dfkit.json";

    init_mod_with_salt(mod_a, "kitmoda1", "Kit Source Mod A");
    init_mod_with_salt(mod_b, "kitmodb2", "Kit Target Mod B");

    df_diag_list_t diags;
    df_diag_list_init(&diags);

    /* Populate Mod A: Friendly AI Companion + Co-op Scene Choreography + Wwise .bnk + salted decl ref */
    {
        char *res1 = nullptr;
        int rc1 = df_wb_audio_gameplay_dispatch(
            core, nullptr, mod_a.c_str(),
            "audio", "cook_soundbank_recipe",
            "{\"bank_name\":\"kit_chime\",\"allow_synth\":true,"
            "\"events\":[{\"stem\":\"mystery_chime\",\"volume_db\":-2.0,\"attenuation_max_dist\":40.0}]}",
            &res1, &diags);
        CHECK(rc1 == 1 && res1 != nullptr, "Mod A soundbank cooked");
        if (res1) std::free(res1);

        char *res2 = nullptr;
        int rc2 = df_wb_audio_gameplay_dispatch(
            core, nullptr, mod_a.c_str(),
            "gameplay", "cook_companion_scene",
            "{\"name\":\"breach_ops\",\"companion_name\":\"vega_sentry\",\"health\":900,"
            "\"beats\":["
              "{\"actor\":\"vega_sentry\",\"anim\":\"idle\",\"vo_event\":\"play_mystery_chime\","
               "\"subtitle\":\"Sentry online.\",\"duration_s\":0.35},"
              "{\"actor\":\"vega_sentry\",\"anim\":\"ready\",\"vo_event\":\"\","
               "\"subtitle\":\"Advancing on host authority.\",\"duration_s\":0.35}"
            "]}",
            &res2, &diags);
        print_diags_on_fail(diags, "cook_companion_scene(Mod A)");
        CHECK(rc2 == 1 && res2 != nullptr, "Mod A companion scene cooked");
        if (res2) std::free(res2);

        /* Add a prefab spawner decl referencing mods/kitmoda1/vega_sentry + recipe with salted ref */
        const char *spawner_decl =
            "// Prefab companion beacon\n"
            "{\n"
            "\tinherit = \"mods/kitmoda1/vega_sentry\";\n"
            "\tedit = {\n"
            "\t\thealth = 900;\n"
            "\t}\n"
            "}\n";
        write_bytes(mod_a + "\\entities\\vega_beacon.decl", spawner_decl, std::strlen(spawner_decl));
        const char *kit_meta_rec =
            "{\n  \"engine_asset\": \"mods/kitmoda1/sentry_core\"\n}\n";
        write_bytes(mod_a + "\\.studio\\recipes\\gameplay\\kit_meta.json", kit_meta_rec, std::strlen(kit_meta_rec));
    }

    /* Export self-contained .dfkit.json from Mod A */
    {
        char *res_exp = nullptr;
        std::string p = "{\"kit_name\":\"breach_companion_kit\","
                        "\"out_kit_path\":\"" + json_esc(kit_file) + "\","
                        "\"parameters\":{\"health\":900}}";
        int rc = df_wb_audio_gameplay_dispatch(core, nullptr, mod_a.c_str(),
                                               "gameplay", "export_prefab_kit", p.c_str(),
                                               &res_exp, &diags);
        print_diags_on_fail(diags, "export_prefab_kit(Mod A)");
        CHECK(rc == 1 && res_exp != nullptr, "export_prefab_kit from Mod A succeeded");
        if (res_exp) std::free(res_exp);

        std::string kit_txt = read_text(kit_file);
        CHECK(!kit_txt.empty() && kit_txt.find("\"data_b64\"") != std::string::npos,
              "exported .dfkit.json embeds Base64 binary soundbank payload");
    }

    /* Import .dfkit.json into Mod B (salt 'kitmodb2') with parameter override health = 1350 */
    {
        char *res_imp = nullptr;
        std::string p = "{\"kit_path\":\"" + json_esc(kit_file) + "\","
                        "\"param_overrides\":{\"health\":1350}}";
        int rc = df_wb_audio_gameplay_dispatch(core, nullptr, mod_b.c_str(),
                                               "gameplay", "import_prefab_kit", p.c_str(),
                                               &res_imp, &diags);
        print_diags_on_fail(diags, "import_prefab_kit(Mod B)");
        CHECK(rc == 1 && res_imp != nullptr, "import_prefab_kit into Mod B succeeded");
        if (res_imp) std::free(res_imp);

        std::string beacon_b = read_text(mod_b + "\\entities\\vega_beacon.decl");
        CHECK(beacon_b.find("entities/vega_sentry") != std::string::npos &&
              beacon_b.find("kitmoda1") == std::string::npos,
              "import_prefab_kit rebound mods/kitmoda1/vega_sentry cleanly to Rule-46 entities/vega_sentry");
        CHECK(beacon_b.find("health = 1350") != std::string::npos,
              "import_prefab_kit applied CST parameter override health = 1350");

        std::string meta_b = read_text(mod_b + "\\.studio\\recipes\\gameplay\\kit_meta.json");
        CHECK(meta_b.find("mods/kitmodb2/sentry_core") != std::string::npos &&
              meta_b.find("kitmoda1") == std::string::npos,
              "import_prefab_kit rebound mods/kitmoda1/* to mods/kitmodb2/* in sidecar recipes");

        df_bnk_info_t binfo{};
        CHECK(df_inspect_soundbank_file((mod_b + "\\sounds\\kit_chime.bnk").c_str(), &binfo, &diags) == 1,
              "imported Base64 .bnk in Mod B passes df_inspect_soundbank_file");

        /* Hand-add a Mod B comment to vega_beacon.decl, re-import kit with health=1500, and verify 3-way CST merge + Ctrl+Z undo */
        std::string beacon_path = mod_b + "\\entities\\vega_beacon.decl";
        std::string commented_b = "// Mod B custom tuning comment\n" + beacon_b;
        write_bytes(beacon_path, commented_b.data(), commented_b.size());

        char *res_reimp = nullptr;
        std::string p_re = "{\"kit_path\":\"" + json_esc(kit_file) + "\","
                           "\"param_overrides\":{\"health\":1500}}";
        int rc_re = df_wb_audio_gameplay_dispatch(core, nullptr, mod_b.c_str(),
                                                  "gameplay", "import_prefab_kit", p_re.c_str(),
                                                  &res_reimp, &diags);
        CHECK(rc_re == 1 && res_reimp != nullptr, "re-import of .dfkit.json into Mod B succeeded");
        if (res_reimp) std::free(res_reimp);

        std::string merged_b = read_text(beacon_path);
        CHECK(merged_b.find("// Mod B custom tuning comment") != std::string::npos &&
              merged_b.find("health = 1500") != std::string::npos,
              "re-import preserved Mod B // comment via 3-way CST merge while updating health=1500");

        char undone_rel[256] = {0};
        CHECK(df_coedit_undo(nullptr, mod_b.c_str(), undone_rel, sizeof(undone_rel), &diags) == 1 &&
              undone_rel[0] != '\0',
              "df_coedit_undo reverted last transactional kit write cleanly");
        char redone_rel[256] = {0};
        CHECK(df_coedit_redo(nullptr, mod_b.c_str(), redone_rel, sizeof(redone_rel), &diags) == 1,
              "df_coedit_redo restored transactional kit write cleanly");
    }
    df_diag_list_free(&diags);

    /* Audit Mod B across all 7 layers (including foreign salt & co-op checks) */
    {
        df_diag_list_t ad;
        df_diag_list_init(&ad);
        df_audit_opts_t aopts{};
        aopts.check_coop = 1;
        aopts.max_layer = 7;
        df_audit_report_t arep{};
        int ok = df_audit_mod(core, mod_b.c_str(), &aopts, &arep, &ad);
        print_diags_on_fail(ad, "df_audit_mod(Mod B)");
        CHECK(ok == 1 && arep.passed == 1 && ad.error_count == 0 && ad.warning_count == 0,
              "Mod B passes 7-layer df_audit_mod (check_coop=1) with 0 errors and 0 warnings");
        df_diag_list_free(&ad);
    }

    /* Run 2-peer Host + Client Co-op simulation on Mod B */
    {
        df_diag_list_t sd;
        df_diag_list_init(&sd);
        df_sim_opts_t sopts{};
        sopts.ticks = 200;
        sopts.coop_peers = 2;
        sopts.packet_loss_pct = 5;
        sopts.reorder_pct = 5;
        sopts.seed = 777u;
        df_sim_report_t srep{};
        int ok = df_sim_mod(core, mod_b.c_str(), &sopts, &srep, &sd);
        print_diags_on_fail(sd, "df_sim_mod(Mod B)");
        CHECK(ok == 1 && srep.passed == 1, "Mod B passes 2-peer df_sim_mod");
        CHECK(srep.scripts_loaded >= 1 && srep.coop_messages_sent >= 1 &&
              srep.coop_desync_faults == 0 && srep.cheat_guard_faults == 0 && sd.error_count == 0,
              "Mod B companion & scene choreography executes across Host + Client with 0 errors");
        df_diag_list_free(&sd);
    }
}

int main(int argc, char **argv)
{
    const char *doom_arg = nullptr;
    for (int i = 1; i + 1 < argc; ++i) {
        if (std::strcmp(argv[i], "--doom") == 0) doom_arg = argv[i + 1];
    }

    char tmp_base[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp_base);
    char root_buf[MAX_PATH + 64];
    std::snprintf(root_buf, sizeof(root_buf), "%sdf_wb_aud_gp_test_%lu",
                  tmp_base, (unsigned long)GetCurrentProcessId());
    std::string root(root_buf);
    remove_tree_win(root);
    CreateDirectoryA(root.c_str(), nullptr);

    df_diag_list_t init_diags;
    df_diag_list_init(&init_diags);
    df_core_ctx_t core{};
    std::string mods_root = root + "\\mods_root";
    CreateDirectoryA(mods_root.c_str(), nullptr);
    df_core_init(&core, doom_arg, mods_root.c_str(), &init_diags);
    df_diag_list_free(&init_diags);

    test_audio_dsp_and_soundbank_hirc(&core, root);
    test_combat_music_state_machine(&core, root);
    test_phoneme_lipsync_vo_baker(&core, root);
    test_stock_decl_minimal_diff_and_cst_merge(&core, root);
    test_companion_and_prefab_kit_roundtrip(&core, root);

    df_core_shutdown(&core);
    remove_tree_win(root);

    std::printf("[wb_audio_gameplay_test] %d checks, %d failures\n", g_checks, g_failures);
    return (g_failures == 0) ? 0 : 1;
}
