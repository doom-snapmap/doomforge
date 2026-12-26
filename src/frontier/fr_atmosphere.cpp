/* fr_atmosphere.cpp -- Doomforge Phase 8 Frontier Studio 5 ("atmosphere"):
 *   - Spatial Atmosphere Themes (sentinel_citadel_dusk, doom3_pitch_black_horror,
 *     hell_ash_cathedral, toxic_acid_foundry)
 *   - A/B Split-Screen Tone-Map, Exposure, Fog & Color-Grade Preview
 *   - Weather Particle Emitter Cloud (hell_ash, acid_rain, argent_embers,
 *     snow_squall, cosmic_wisps) & Spatial AABB Zones Priority Blender
 *   - Synthesized soundEnv Schroeder/FDN Impulse-Response Curve & RT60 Decay Envelope
 *     (tight_corridor, metal_hangar, hell_cavern, cathedral, outdoor_canyon)
 *   - Automatic Linear-RGBA8 (srgb = 0) DeGamma-exact Sky .bimage Baker & type sky Material.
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

#include "df_frontier.h"
#include "../cook/df_cook.h"
#include "../cook/image/df_image_ext.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

namespace df_fr_b {

/* Shared Group B DOM & transactional CST helpers defined in fr_kiosk_prefab.cpp */
enum JKind {
    JK_NULL = 0,
    JK_BOOL = 1,
    JK_NUM  = 2,
    JK_STR  = 3,
    JK_ARR  = 4,
    JK_OBJ  = 5
};

struct JVal {
    JKind kind = JK_NULL;
    bool b = false;
    double num = 0.0;
    std::string str;
    std::vector<JVal> arr;
    std::vector<std::pair<std::string, JVal>> obj;

    static JVal make_null();
    static JVal make_bool(bool v);
    static JVal make_num(double v);
    static JVal make_int(int64_t v);
    static JVal make_str(const std::string &v);
    static JVal make_cstr(const char *v);
    static JVal make_arr();
    static JVal make_obj();

    bool is_obj() const { return kind == JK_OBJ; }
    bool is_arr() const { return kind == JK_ARR; }
    bool is_str() const { return kind == JK_STR; }
    bool is_num() const { return kind == JK_NUM; }
    bool is_bool() const { return kind == JK_BOOL; }

    const JVal *get(const char *key) const;
    JVal *get_mut(const char *key);
    bool has(const char *key) const { return get(key) != nullptr; }
    std::string str_or(const char *key, const char *def_v = "") const;
    double num_or(const char *key, double def_v = 0.0) const;
    int64_t int_or(const char *key, int64_t def_v = 0) const;
    bool bool_or(const char *key, bool def_v = false) const;
    void set(const std::string &key, JVal val);
    void push(JVal val);
};

bool json_parse(const char *src, JVal &out);
std::string json_stringify(const JVal &v, bool pretty);
char *dup_cstr(const std::string &s);
double now_ms();
std::string to_lower_ascii(const std::string &s);
std::string sanitize_slug(const std::string &raw, const char *fallback);
std::string escape_decl_str(const std::string &s);
std::string norm_rel_fwd(const std::string &rel);
std::string join_win_path(const std::string &base, const std::string &rel);
void ensure_parent_dirs_abs(const std::string &abs_file);
bool file_exists_abs(const std::string &abs_path);
bool read_bytes_abs(const std::string &abs_path, std::vector<uint8_t> &out);
bool write_bytes_abs(const std::string &abs_path, const void *data, size_t len);
void parse_double_arr(const JVal *arr, double *dst, size_t n, const double *defaults);
JVal make_double_arr(const double *src, size_t n);
bool ensure_mod_workspace(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags);
bool write_bytes_tx(const char *mod_dir, const std::string &rel_path,
                    const void *data, size_t len, const char *actor_label,
                    df_diag_list_t *diags);
bool write_text_tx(const char *mod_dir, const std::string &rel_path,
                   const std::string &text, const char *actor_label,
                   df_diag_list_t *diags);
bool write_cooked_decl_merged(const char *mod_dir, const std::string &rel_path,
                              const std::string &decl_text, const char *actor_label,
                              int *out_conflicts, df_diag_list_t *diags);
bool write_lua_with_sourcemap(const char *mod_dir, const std::string &sidecar_rel,
                              const std::string &lua_rel, const std::string &lua_text,
                              const char *actor_label, int &io_files_written,
                              df_diag_list_t *diags);

namespace {

static constexpr double kPi = 3.14159265358979323846;

/* Exact IEC 61966-2-1 sRGB -> Linear DeGamma transfer function */
double srgb_to_linear_exact(double s)
{
    s = std::clamp(s, 0.0, 1.0);
    if (s <= 0.04045) return s / 12.92;
    return std::pow((s + 0.055) / 1.055, 2.4);
}

struct ReverbPresetDefaults {
    const char *name;
    double rt60_sec;
    double pre_delay_ms;
    double hf_damping;
    double wet_mix_db;
    double early_ref_db;
    const char *wwise_bus;
};

static const ReverbPresetDefaults kReverbPresets[5] = {
    { "tight_corridor", 0.55,  6.0, 0.62, -9.0,  -3.5, "env_small_corridor" },
    { "metal_hangar",   2.35, 22.0, 0.24, -5.0,  -2.0, "env_large_hangar"   },
    { "hell_cavern",    3.40, 34.0, 0.48, -4.2,  -4.0, "env_hell_cavern"    },
    { "cathedral",      4.25, 42.0, 0.35, -3.5,  -2.5, "env_cathedral"      },
    { "outdoor_canyon", 1.85, 58.0, 0.70, -7.5,  -6.0, "env_exterior_rock"  }
};

const ReverbPresetDefaults &lookup_reverb_preset(const std::string &raw)
{
    std::string low = to_lower_ascii(raw);
    for (int i = 0; i < 5; ++i) {
        if (low == kReverbPresets[i].name) return kReverbPresets[i];
    }
    return kReverbPresets[3]; /* cathedral default */
}

struct WeatherPresetDefaults {
    const char *name;
    double fall_vz;
    double swirl;
    double size_start;
    double size_end;
    double lifetime_s;
    double color[4];
};

static const WeatherPresetDefaults kWeatherPresets[5] = {
    { "hell_ash",      -38.0, 26.0,  5.5, 2.0, 3.6, { 0.88, 0.42, 0.22, 0.75 } },
    { "acid_rain",    -420.0,  6.0,  3.2, 1.8, 1.1, { 0.45, 0.96, 0.32, 0.82 } },
    { "argent_embers",  54.0, 34.0,  4.8, 1.2, 2.8, { 1.00, 0.34, 0.12, 0.92 } },
    { "snow_squall",   -85.0, 42.0,  6.0, 3.5, 3.2, { 0.90, 0.95, 1.00, 0.80 } },
    { "cosmic_wisps",   12.0, 48.0,  8.5, 2.4, 4.2, { 0.36, 0.62, 1.00, 0.70 } }
};

const WeatherPresetDefaults &lookup_weather_preset(const std::string &raw)
{
    std::string low = to_lower_ascii(raw);
    for (int i = 0; i < 5; ++i) {
        if (low == kWeatherPresets[i].name) return kWeatherPresets[i];
    }
    return kWeatherPresets[2]; /* argent_embers default */
}

void build_atmosphere_template_doc(const std::string &slug, const std::string &tpl_in, JVal &doc)
{
    std::string tpl = to_lower_ascii(tpl_in);
    if (tpl != "doom3_pitch_black_horror" &&
        tpl != "hell_ash_cathedral" &&
        tpl != "toxic_acid_foundry") {
        tpl = "sentinel_citadel_dusk";
    }

    doc = JVal::make_obj();
    doc.set("schemaVersion", JVal::make_int(1));
    doc.set("studio", JVal::make_cstr("atmosphere"));
    doc.set("subkind", JVal::make_cstr("atmosphere"));
    doc.set("themeId", JVal::make_str(slug));
    doc.set("template", JVal::make_str(tpl));

    JVal grade = JVal::make_obj();
    JVal fog   = JVal::make_obj();
    JVal sky   = JVal::make_obj();
    JVal weath = JVal::make_obj();
    JVal senv  = JVal::make_obj();

    if (tpl == "doom3_pitch_black_horror") {
        doc.set("title", JVal::make_cstr("DOOM 3 Pitch-Black Mars Horror"));
        grade.set("exposureEv", JVal::make_num(-1.65));
        grade.set("bloomIntensity", JVal::make_num(0.35));
        grade.set("bloomThreshold", JVal::make_num(1.25));
        double lift[3]  = { -0.04, -0.04, -0.03 };
        double gamma[3] = {  0.86,  0.88,  0.92 };
        double gain[3]  = {  0.88,  0.92,  1.02 };
        grade.set("liftRgb", make_double_arr(lift, 3));
        grade.set("gammaRgb", make_double_arr(gamma, 3));
        grade.set("gainRgb", make_double_arr(gain, 3));
        grade.set("saturation", JVal::make_num(0.72));
        grade.set("contrast", JVal::make_num(1.28));
        grade.set("vignette", JVal::make_num(0.55));

        fog.set("enabled", JVal::make_bool(true));
        double fcol[3] = { 0.03, 0.04, 0.06 };
        fog.set("colorLinear", make_double_arr(fcol, 3));
        fog.set("density", JVal::make_num(0.0042));
        fog.set("startDist", JVal::make_num(64.0));
        fog.set("endDist", JVal::make_num(1150.0));
        fog.set("heightFalloff", JVal::make_num(0.015));

        sky.set("enabled", JVal::make_bool(false));
        sky.set("sourceHdrOrPng", JVal::make_cstr(""));
        sky.set("linearRgba8DeGamma", JVal::make_bool(true));
        sky.set("rotationDeg", JVal::make_num(0.0));
        double stint[3] = { 0.4, 0.5, 0.7 };
        sky.set("tintRgb", make_double_arr(stint, 3));

        weath.set("preset", JVal::make_cstr("cosmic_wisps"));
        weath.set("ratePerSec", JVal::make_num(28.0));
        double wind[3] = { 8.0, -4.0, 2.0 };
        weath.set("windVec", make_double_arr(wind, 3));
        weath.set("spawnRadiusUnits", JVal::make_num(480.0));

        const auto &rp = lookup_reverb_preset("tight_corridor");
        senv.set("preset", JVal::make_cstr(rp.name));
        senv.set("rt60Sec", JVal::make_num(rp.rt60_sec));
        senv.set("preDelayMs", JVal::make_num(rp.pre_delay_ms));
        senv.set("hfDamping", JVal::make_num(rp.hf_damping));
        senv.set("wetMixDb", JVal::make_num(rp.wet_mix_db));
        senv.set("earlyReflectionsDb", JVal::make_num(rp.early_ref_db));
    } else if (tpl == "hell_ash_cathedral") {
        doc.set("title", JVal::make_cstr("Kadingir Hell Ash Cathedral"));
        grade.set("exposureEv", JVal::make_num(0.15));
        grade.set("bloomIntensity", JVal::make_num(0.85));
        grade.set("bloomThreshold", JVal::make_num(0.88));
        double lift[3]  = { 0.03, 0.00, -0.02 };
        double gamma[3] = { 1.04, 0.96,  0.90 };
        double gain[3]  = { 1.18, 0.94,  0.76 };
        grade.set("liftRgb", make_double_arr(lift, 3));
        grade.set("gammaRgb", make_double_arr(gamma, 3));
        grade.set("gainRgb", make_double_arr(gain, 3));
        grade.set("saturation", JVal::make_num(1.12));
        grade.set("contrast", JVal::make_num(1.14));
        grade.set("vignette", JVal::make_num(0.32));

        fog.set("enabled", JVal::make_bool(true));
        double fcol[3] = { 0.42, 0.16, 0.07 };
        fog.set("colorLinear", make_double_arr(fcol, 3));
        fog.set("density", JVal::make_num(0.0024));
        fog.set("startDist", JVal::make_num(140.0));
        fog.set("endDist", JVal::make_num(2600.0));
        fog.set("heightFalloff", JVal::make_num(0.008));

        sky.set("enabled", JVal::make_bool(true));
        sky.set("sourceHdrOrPng", JVal::make_str(".studio/sources/sky/" + slug + "_sky_src.png"));
        sky.set("linearRgba8DeGamma", JVal::make_bool(true));
        sky.set("rotationDeg", JVal::make_num(35.0));
        double stint[3] = { 1.15, 0.72, 0.48 };
        sky.set("tintRgb", make_double_arr(stint, 3));

        weath.set("preset", JVal::make_cstr("hell_ash"));
        weath.set("ratePerSec", JVal::make_num(95.0));
        double wind[3] = { 34.0, 18.0, -14.0 };
        weath.set("windVec", make_double_arr(wind, 3));
        weath.set("spawnRadiusUnits", JVal::make_num(760.0));

        const auto &rp = lookup_reverb_preset("hell_cavern");
        senv.set("preset", JVal::make_cstr(rp.name));
        senv.set("rt60Sec", JVal::make_num(rp.rt60_sec));
        senv.set("preDelayMs", JVal::make_num(rp.pre_delay_ms));
        senv.set("hfDamping", JVal::make_num(rp.hf_damping));
        senv.set("wetMixDb", JVal::make_num(rp.wet_mix_db));
        senv.set("earlyReflectionsDb", JVal::make_num(rp.early_ref_db));
    } else if (tpl == "toxic_acid_foundry") {
        doc.set("title", JVal::make_cstr("UAC Toxic Acid Foundry"));
        grade.set("exposureEv", JVal::make_num(-0.20));
        grade.set("bloomIntensity", JVal::make_num(0.74));
        grade.set("bloomThreshold", JVal::make_num(0.92));
        double lift[3]  = { -0.01, 0.03, -0.01 };
        double gamma[3] = {  0.94, 1.06,  0.95 };
        double gain[3]  = {  0.86, 1.16,  0.84 };
        grade.set("liftRgb", make_double_arr(lift, 3));
        grade.set("gammaRgb", make_double_arr(gamma, 3));
        grade.set("gainRgb", make_double_arr(gain, 3));
        grade.set("saturation", JVal::make_num(1.06));
        grade.set("contrast", JVal::make_num(1.10));
        grade.set("vignette", JVal::make_num(0.28));

        fog.set("enabled", JVal::make_bool(true));
        double fcol[3] = { 0.12, 0.38, 0.14 };
        fog.set("colorLinear", make_double_arr(fcol, 3));
        fog.set("density", JVal::make_num(0.0031));
        fog.set("startDist", JVal::make_num(96.0));
        fog.set("endDist", JVal::make_num(1950.0));
        fog.set("heightFalloff", JVal::make_num(0.012));

        sky.set("enabled", JVal::make_bool(false));
        sky.set("sourceHdrOrPng", JVal::make_cstr(""));
        sky.set("linearRgba8DeGamma", JVal::make_bool(true));
        sky.set("rotationDeg", JVal::make_num(0.0));
        double stint[3] = { 0.75, 1.10, 0.75 };
        sky.set("tintRgb", make_double_arr(stint, 3));

        weath.set("preset", JVal::make_cstr("acid_rain"));
        weath.set("ratePerSec", JVal::make_num(140.0));
        double wind[3] = { 12.0, -8.0, -320.0 };
        weath.set("windVec", make_double_arr(wind, 3));
        weath.set("spawnRadiusUnits", JVal::make_num(640.0));

        const auto &rp = lookup_reverb_preset("metal_hangar");
        senv.set("preset", JVal::make_cstr(rp.name));
        senv.set("rt60Sec", JVal::make_num(rp.rt60_sec));
        senv.set("preDelayMs", JVal::make_num(rp.pre_delay_ms));
        senv.set("hfDamping", JVal::make_num(rp.hf_damping));
        senv.set("wetMixDb", JVal::make_num(rp.wet_mix_db));
        senv.set("earlyReflectionsDb", JVal::make_num(rp.early_ref_db));
    } else {
        /* sentinel_citadel_dusk */
        doc.set("title", JVal::make_cstr("Argent D'Nur Sentinel Citadel Dusk"));
        grade.set("exposureEv", JVal::make_num(0.25));
        grade.set("bloomIntensity", JVal::make_num(0.68));
        grade.set("bloomThreshold", JVal::make_num(0.95));
        double lift[3]  = { 0.01, 0.00, 0.02 };
        double gamma[3] = { 1.02, 0.99, 1.03 };
        double gain[3]  = { 1.10, 0.98, 1.06 };
        grade.set("liftRgb", make_double_arr(lift, 3));
        grade.set("gammaRgb", make_double_arr(gamma, 3));
        grade.set("gainRgb", make_double_arr(gain, 3));
        grade.set("saturation", JVal::make_num(1.05));
        grade.set("contrast", JVal::make_num(1.08));
        grade.set("vignette", JVal::make_num(0.22));

        fog.set("enabled", JVal::make_bool(true));
        double fcol[3] = { 0.28, 0.20, 0.34 };
        fog.set("colorLinear", make_double_arr(fcol, 3));
        fog.set("density", JVal::make_num(0.0016));
        fog.set("startDist", JVal::make_num(220.0));
        fog.set("endDist", JVal::make_num(3600.0));
        fog.set("heightFalloff", JVal::make_num(0.006));

        sky.set("enabled", JVal::make_bool(true));
        sky.set("sourceHdrOrPng", JVal::make_str(".studio/sources/sky/" + slug + "_sky_src.png"));
        sky.set("linearRgba8DeGamma", JVal::make_bool(true));
        sky.set("rotationDeg", JVal::make_num(18.0));
        double stint[3] = { 1.06, 0.94, 1.08 };
        sky.set("tintRgb", make_double_arr(stint, 3));

        weath.set("preset", JVal::make_cstr("argent_embers"));
        weath.set("ratePerSec", JVal::make_num(72.0));
        double wind[3] = { 22.0, 14.0, 36.0 };
        weath.set("windVec", make_double_arr(wind, 3));
        weath.set("spawnRadiusUnits", JVal::make_num(720.0));

        const auto &rp = lookup_reverb_preset("cathedral");
        senv.set("preset", JVal::make_cstr(rp.name));
        senv.set("rt60Sec", JVal::make_num(rp.rt60_sec));
        senv.set("preDelayMs", JVal::make_num(rp.pre_delay_ms));
        senv.set("hfDamping", JVal::make_num(rp.hf_damping));
        senv.set("wetMixDb", JVal::make_num(rp.wet_mix_db));
        senv.set("earlyReflectionsDb", JVal::make_num(rp.early_ref_db));
    }

    doc.set("toneMapAndGrade", std::move(grade));
    doc.set("fog", std::move(fog));
    doc.set("sky", std::move(sky));
    doc.set("weather", std::move(weath));
    doc.set("soundEnv", std::move(senv));

    JVal zones = JVal::make_arr();
    {
        JVal z0 = JVal::make_obj();
        z0.set("id", JVal::make_cstr("arena_global"));
        z0.set("priority", JVal::make_int(1));
        double zmin[3] = { -2048.0, -2048.0, -512.0 };
        double zmax[3] = {  2048.0,  2048.0, 1024.0 };
        z0.set("min", make_double_arr(zmin, 3));
        z0.set("max", make_double_arr(zmax, 3));
        z0.set("blendDistUnits", JVal::make_num(192.0));
        zones.push(std::move(z0));
    }
    {
        JVal z1 = JVal::make_obj();
        z1.set("id", JVal::make_cstr("sanctum_core"));
        z1.set("priority", JVal::make_int(10));
        double zmin[3] = { -512.0, -512.0, -64.0 };
        double zmax[3] = {  512.0,  512.0, 512.0 };
        z1.set("min", make_double_arr(zmin, 3));
        z1.set("max", make_double_arr(zmax, 3));
        z1.set("blendDistUnits", JVal::make_num(128.0));
        zones.push(std::move(z1));
    }
    doc.set("zones", std::move(zones));
}

/* Synthesize Schroeder / 4-Delay Householder FDN Impulse Response & RT60 Energy Decay Curve */
JVal synthesize_schroeder_fdn_ir(const JVal *senv)
{
    std::string preset_nm = senv ? senv->str_or("preset", "cathedral") : "cathedral";
    const auto &rp = lookup_reverb_preset(preset_nm);

    double target_rt60 = std::clamp(senv ? senv->num_or("rt60Sec", rp.rt60_sec) : rp.rt60_sec, 0.12, 12.0);
    double pre_delay_ms = std::clamp(senv ? senv->num_or("preDelayMs", rp.pre_delay_ms) : rp.pre_delay_ms, 0.0, 250.0);
    double hf_damp = std::clamp(senv ? senv->num_or("hfDamping", rp.hf_damping) : rp.hf_damping, 0.02, 0.95);
    double wet_db  = std::clamp(senv ? senv->num_or("wetMixDb", rp.wet_mix_db) : rp.wet_mix_db, -48.0, 6.0);
    double early_db = std::clamp(senv ? senv->num_or("earlyReflectionsDb", rp.early_ref_db) : rp.early_ref_db, -36.0, 6.0);

    /* Run 4-channel Householder FDN + 2 Schroeder allpass filters at 2000 Hz envelope rate */
    const double fs = 2000.0;
    const double sim_dur = std::min(14.0, std::max(1.2, target_rt60 * 1.25 + pre_delay_ms / 1000.0));
    const size_t n_samp = std::max<size_t>(256u, static_cast<size_t>(std::llround(sim_dur * fs)));

    /* Co-prime delay lengths in samples (~29ms, 37ms, 43ms, 53ms) */
    const size_t dlen[4] = { 59u, 73u, 89u, 107u };
    std::vector<double> dbuf[4];
    size_t dpos[4] = { 0, 0, 0, 0 };
    double lp_state[4] = { 0.0, 0.0, 0.0, 0.0 };
    double g_comb[4];
    for (int c = 0; c < 4; ++c) {
        dbuf[c].assign(dlen[c], 0.0);
        double tau_s = static_cast<double>(dlen[c]) / fs;
        /* Schroeder loop gain for -60 dB decay at target_rt60, compensated for one-pole HF damping */
        g_comb[c] = std::pow(10.0, (-3.0 * tau_s) / target_rt60);
    }

    /* Two Schroeder allpass diffusers */
    const size_t aplen[2] = { 17u, 23u };
    std::vector<double> apbuf[2] = { std::vector<double>(aplen[0], 0.0), std::vector<double>(aplen[1], 0.0) };
    size_t appos[2] = { 0, 0 };
    const double ap_g = 0.62;

    const size_t pre_samp = static_cast<size_t>(std::llround((pre_delay_ms / 1000.0) * fs));
    const double early_gain = std::pow(10.0, early_db / 20.0);
    const double wet_gain   = std::pow(10.0, wet_db / 20.0);
    const double damp_lp    = 0.18 * hf_damp;

    std::vector<double> ir(n_samp, 0.0);
    for (size_t i = 0; i < n_samp; ++i) {
        double x = (i == pre_samp) ? 1.0 : 0.0;
        /* Early reflection taps within first 45 ms after pre-delay */
        double early = 0.0;
        if (i >= pre_samp) {
            size_t dt = i - pre_samp;
            if (dt == 7u)  early += 0.65 * early_gain;
            if (dt == 19u) early -= 0.48 * early_gain;
            if (dt == 33u) early += 0.36 * early_gain;
            if (dt == 51u) early += 0.27 * early_gain;
        }

        double y_read[4];
        for (int c = 0; c < 4; ++c) {
            y_read[c] = dbuf[c][dpos[c]];
            lp_state[c] = (1.0 - damp_lp) * y_read[c] + damp_lp * lp_state[c];
        }
        /* 4x4 Householder feedback matrix: H = I - (2/4) * 1*1^T */
        double sum4 = 0.5 * (lp_state[0] + lp_state[1] + lp_state[2] + lp_state[3]);
        for (int c = 0; c < 4; ++c) {
            double fb = lp_state[c] - sum4;
            dbuf[c][dpos[c]] = x + g_comb[c] * fb;
            dpos[c] = (dpos[c] + 1u) % dlen[c];
        }

        double late = 0.25 * (y_read[0] - y_read[1] + y_read[2] - y_read[3]);
        for (int a = 0; a < 2; ++a) {
            double buf_out = apbuf[a][appos[a]];
            double vn = late + ap_g * buf_out;
            apbuf[a][appos[a]] = vn;
            late = buf_out - ap_g * vn;
            appos[a] = (appos[a] + 1u) % aplen[a];
        }
        ir[i] = (early + late * wet_gain);
    }

    /* Backward Schroeder Energy Integration: E(t) = sum_{k=t}^{N-1} h[k]^2 */
    std::vector<double> edc(n_samp, 0.0);
    double acc = 0.0;
    double e_early80 = 0.0;
    double e_late80  = 0.0;
    const size_t idx_80ms = pre_samp + static_cast<size_t>(0.080 * fs);
    for (size_t i = n_samp; i > 0; --i) {
        size_t k = i - 1u;
        double e2 = ir[k] * ir[k];
        acc += e2;
        edc[k] = acc;
        if (k >= pre_samp && k <= idx_80ms) e_early80 += e2;
        else if (k > idx_80ms) e_late80 += e2;
    }
    double e0 = std::max(1e-12, edc[pre_samp < n_samp ? pre_samp : 0u]);

    /* Measure T20-extrapolated RT60 (-5 dB to -25 dB slope * 3) and EDT (0 dB to -10 dB * 6) */
    double t_m5 = -1.0, t_m10 = -1.0, t_m25 = -1.0;
    for (size_t i = pre_samp; i < n_samp; ++i) {
        double db = 10.0 * std::log10(std::max(1e-12, edc[i] / e0));
        double t_sec = static_cast<double>(i - pre_samp) / fs;
        if (t_m5 < 0.0 && db <= -5.0)   t_m5 = t_sec;
        if (t_m10 < 0.0 && db <= -10.0) t_m10 = t_sec;
        if (t_m25 < 0.0 && db <= -25.0) { t_m25 = t_sec; break; }
    }
    double measured_rt60 = (t_m5 >= 0.0 && t_m25 > t_m5) ? ((t_m25 - t_m5) * 3.0) : target_rt60;
    double edt_sec       = (t_m10 > 0.0) ? (t_m10 * 6.0) : target_rt60;
    double c80_db        = 10.0 * std::log10(std::max(1e-9, e_early80) / std::max(1e-9, e_late80));

    /* Downsample IR amplitude envelope & Schroeder EDC dB curve to 64 preview bins */
    const int kBins = 64;
    JVal ir_bins  = JVal::make_arr();
    JVal edc_bins = JVal::make_arr();
    for (int b = 0; b < kBins; ++b) {
        size_t s0 = (static_cast<size_t>(b) * n_samp) / static_cast<size_t>(kBins);
        size_t s1 = std::max(s0 + 1u, (static_cast<size_t>(b + 1) * n_samp) / static_cast<size_t>(kBins));
        s1 = std::min(s1, n_samp);
        double peak = 0.0;
        for (size_t k = s0; k < s1; ++k) peak = std::max(peak, std::fabs(ir[k]));
        double db = 10.0 * std::log10(std::max(1e-9, edc[s0] / e0));
        ir_bins.push(JVal::make_num(peak));
        edc_bins.push(JVal::make_num(std::max(-80.0, db)));
    }

    JVal out = JVal::make_obj();
    out.set("preset", JVal::make_str(rp.name));
    out.set("wwise_aux_bus", JVal::make_cstr(rp.wwise_bus));
    out.set("target_rt60_sec", JVal::make_num(target_rt60));
    out.set("measured_rt60_sec", JVal::make_num(measured_rt60));
    out.set("edt_sec", JVal::make_num(edt_sec));
    out.set("c80_clarity_db", JVal::make_num(c80_db));
    out.set("pre_delay_ms", JVal::make_num(pre_delay_ms));
    out.set("hf_damping", JVal::make_num(hf_damp));
    out.set("wet_mix_db", JVal::make_num(wet_db));
    out.set("early_reflections_db", JVal::make_num(early_db));
    out.set("ir_envelope_64", std::move(ir_bins));
    out.set("rt60_decay_db_64", std::move(edc_bins));
    return out;
}

double aces_filmic(double x)
{
    x = std::max(0.0, x);
    const double a = 2.51, b = 0.03, c = 2.43, d = 0.59, e = 0.14;
    return std::clamp((x * (a * x + b)) / (x * (c * x + d) + e), 0.0, 1.0);
}

JVal evaluate_atmosphere_preview_dom(const JVal &doc, df_diag_list_t *diags)
{
    JVal out = JVal::make_obj();
    out.set("ok", JVal::make_bool(true));
    out.set("studio", JVal::make_cstr("atmosphere"));
    out.set("subkind", JVal::make_cstr("atmosphere"));

    std::string slug = sanitize_slug(doc.str_or("themeId", doc.str_or("slug", "atmosphere").c_str()), "atmosphere");
    out.set("slug", JVal::make_str(slug));

    /* 1. A/B Split-Screen Tone-Map, Exposure, Fog & Color-Grade Preview */
    const JVal *grade = doc.get("toneMapAndGrade");
    const JVal *fog   = doc.get("fog");
    double exp_ev = grade ? grade->num_or("exposureEv", 0.0) : 0.0;
    double bloom  = std::max(0.0, grade ? grade->num_or("bloomIntensity", 0.65) : 0.65);
    double sat    = std::clamp(grade ? grade->num_or("saturation", 1.0) : 1.0, 0.0, 3.0);
    double cont   = std::clamp(grade ? grade->num_or("contrast", 1.0) : 1.0, 0.1, 3.0);
    double vig    = std::clamp(grade ? grade->num_or("vignette", 0.2) : 0.2, 0.0, 1.0);
    double d_zero[3] = { 0.0, 0.0, 0.0 };
    double d_one[3]  = { 1.0, 1.0, 1.0 };
    double lift[3], gamma[3], gain[3];
    parse_double_arr(grade ? grade->get("liftRgb") : nullptr, lift, 3, d_zero);
    parse_double_arr(grade ? grade->get("gammaRgb") : nullptr, gamma, 3, d_one);
    parse_double_arr(grade ? grade->get("gainRgb") : nullptr, gain, 3, d_one);

    double fcol_def[3] = { 0.25, 0.22, 0.28 };
    double fcol[3];
    parse_double_arr(fog ? fog->get("colorLinear") : nullptr, fcol, 3, fcol_def);
    bool fog_on   = fog ? fog->bool_or("enabled", true) : true;
    double fdens  = fog_on ? std::max(0.0, fog ? fog->num_or("density", 0.002) : 0.002) : 0.0;
    double fstart = std::max(0.0, fog ? fog->num_or("startDist", 160.0) : 160.0);
    double fend   = std::max(fstart + 16.0, fog ? fog->num_or("endDist", 2800.0) : 2800.0);

    JVal curve_a = JVal::make_arr();
    JVal curve_b = JVal::make_arr();
    double exp_mul = std::pow(2.0, exp_ev);
    double mean_gain = (gain[0] + gain[1] + gain[2]) / 3.0;
    double mean_lift = (lift[0] + lift[1] + lift[2]) / 3.0;
    double mean_gamma = std::max(0.2, (gamma[0] + gamma[1] + gamma[2]) / 3.0);
    for (int i = 0; i <= 8; ++i) {
        double hdr_in = static_cast<double>(i) * 0.5; /* 0.0 .. 4.0 linear stops */
        curve_a.push(JVal::make_num(aces_filmic(hdr_in)));
        double graded = std::max(0.0, (hdr_in * exp_mul * mean_gain) + mean_lift);
        graded = std::pow(graded, 1.0 / mean_gamma);
        graded = ((graded - 0.5) * cont) + 0.5;
        curve_b.push(JVal::make_num(aces_filmic(std::max(0.0, graded))));
    }

    JVal ab = JVal::make_obj();
    ab.set("split_ratio", JVal::make_num(0.5));
    JVal side_a = JVal::make_obj();
    side_a.set("exposure_ev", JVal::make_num(0.0));
    side_a.set("bloom_intensity", JVal::make_num(0.5));
    side_a.set("saturation", JVal::make_num(1.0));
    side_a.set("fog_density", JVal::make_num(0.0));
    side_a.set("tonemap_curve", std::move(curve_a));
    ab.set("panel_a_stock", std::move(side_a));

    JVal side_b = JVal::make_obj();
    side_b.set("exposure_ev", JVal::make_num(exp_ev));
    side_b.set("bloom_intensity", JVal::make_num(bloom));
    side_b.set("saturation", JVal::make_num(sat));
    side_b.set("contrast", JVal::make_num(cont));
    side_b.set("vignette", JVal::make_num(vig));
    side_b.set("lift_rgb", make_double_arr(lift, 3));
    side_b.set("gamma_rgb", make_double_arr(gamma, 3));
    side_b.set("gain_rgb", make_double_arr(gain, 3));
    side_b.set("fog_enabled", JVal::make_bool(fog_on));
    side_b.set("fog_color_linear", make_double_arr(fcol, 3));
    side_b.set("fog_density", JVal::make_num(fdens));
    side_b.set("fog_start_dist", JVal::make_num(fstart));
    side_b.set("fog_end_dist", JVal::make_num(fend));
    side_b.set("tonemap_curve", std::move(curve_b));
    ab.set("panel_b_authored", std::move(side_b));
    out.set("ab_split_grade", std::move(ab));

    /* 2. Weather Particle Emitter 3D Preview Cloud */
    const JVal *weath = doc.get("weather");
    std::string wpreset_nm = weath ? weath->str_or("preset", "argent_embers") : "argent_embers";
    const auto &wp = lookup_weather_preset(wpreset_nm);
    double rate = std::clamp(weath ? weath->num_or("ratePerSec", 72.0) : 72.0, 1.0, 1000.0);
    double rad  = std::clamp(weath ? weath->num_or("spawnRadiusUnits", 640.0) : 640.0, 32.0, 4096.0);
    double wdef[3] = { 16.0, 8.0, wp.fall_vz };
    double wind[3];
    parse_double_arr(weath ? weath->get("windVec") : nullptr, wind, 3, wdef);

    JVal cloud = JVal::make_arr();
    const int kCloudPts = 32;
    for (int i = 0; i < kCloudPts; ++i) {
        uint32_t h1 = static_cast<uint32_t>(i * 747796405u + 2891336453u);
        uint32_t h2 = static_cast<uint32_t>(i * 1597334677u + 3812015801u);
        uint32_t h3 = static_cast<uint32_t>(i * 2246822519u + 3266489917u);
        double ux = (static_cast<double>(h1 & 0xFFFFu) / 32767.5) - 1.0;
        double uy = (static_cast<double>(h2 & 0xFFFFu) / 32767.5) - 1.0;
        double age = static_cast<double>(h3 & 0xFFFFu) / 65535.0;
        double t_age = age * wp.lifetime_s;
        double px = ux * rad + wind[0] * t_age * 0.35 + std::sin(age * 2.0 * kPi + i) * wp.swirl;
        double py = uy * rad + wind[1] * t_age * 0.35 + std::cos(age * 2.0 * kPi + i) * wp.swirl;
        double pz = 240.0 + (wp.fall_vz + wind[2] * 0.25) * t_age;
        while (pz < 0.0) pz += 480.0;
        while (pz > 480.0) pz -= 480.0;

        JVal pt = JVal::make_obj();
        double pos[3] = { px, py, pz };
        pt.set("pos", make_double_arr(pos, 3));
        pt.set("size", JVal::make_num(wp.size_start + (wp.size_end - wp.size_start) * age));
        pt.set("alpha", JVal::make_num(wp.color[3] * std::sin(age * kPi)));
        cloud.push(std::move(pt));
    }
    JVal jweath = JVal::make_obj();
    jweath.set("preset", JVal::make_cstr(wp.name));
    jweath.set("rate_per_sec", JVal::make_num(rate));
    jweath.set("spawn_radius_units", JVal::make_num(rad));
    jweath.set("wind_vec", make_double_arr(wind, 3));
    jweath.set("color_rgba", make_double_arr(wp.color, 4));
    jweath.set("preview_cloud", std::move(cloud));
    out.set("weather_cloud", std::move(jweath));

    /* 3. Spatial AABB Zones Priority Blender */
    struct ZoneRec {
        std::string id;
        int64_t priority;
        double bmin[3];
        double bmax[3];
        double blend_dist;
        bool valid;
    };
    std::vector<ZoneRec> zrecs;
    const JVal *zones = doc.get("zones");
    if (zones && zones->is_arr()) {
        for (size_t zi = 0; zi < zones->arr.size(); ++zi) {
            const JVal &z = zones->arr[zi];
            ZoneRec zr;
            zr.id = z.str_or("id", ("zone_" + std::to_string(zi)).c_str());
            zr.priority = z.int_or("priority", static_cast<int64_t>(zi + 1u));
            double mndef[3] = { -512.0, -512.0, -128.0 };
            double mxdef[3] = {  512.0,  512.0,  512.0 };
            parse_double_arr(z.get("min"), zr.bmin, 3, mndef);
            parse_double_arr(z.get("max"), zr.bmax, 3, mxdef);
            zr.blend_dist = std::max(1.0, z.num_or("blendDistUnits", 128.0));
            zr.valid = (zr.bmax[0] > zr.bmin[0] && zr.bmax[1] > zr.bmin[1] && zr.bmax[2] > zr.bmin[2]);
            if (!zr.valid) {
                df_diag_add(diags, 2, DF_SEV_WARNING, "DF_FRONTIER_ZONE_DEGENERATE", zr.id.c_str(), 0,
                            "Atmosphere AABB zone has min >= max along one or more axes.");
            }
            zrecs.push_back(zr);
        }
    }
    std::sort(zrecs.begin(), zrecs.end(), [](const ZoneRec &a, const ZoneRec &b) {
        return a.priority > b.priority;
    });

    auto eval_zone_weight_at = [](const ZoneRec &zr, const double p[3]) -> double {
        if (!zr.valid) return 0.0;
        double dx = std::max({ zr.bmin[0] - p[0], 0.0, p[0] - zr.bmax[0] });
        double dy = std::max({ zr.bmin[1] - p[1], 0.0, p[1] - zr.bmax[1] });
        double dz = std::max({ zr.bmin[2] - p[2], 0.0, p[2] - zr.bmax[2] });
        double dist_out = std::sqrt(dx * dx + dy * dy + dz * dz);
        if (dist_out <= 0.0) return 1.0;
        if (dist_out >= zr.blend_dist) return 0.0;
        double u = 1.0 - (dist_out / zr.blend_dist);
        return u * u * (3.0 - 2.0 * u);
    };

    double origin_pt[3] = { 0.0, 0.0, 64.0 };
    std::string winning_zone = "none";
    JVal jzones = JVal::make_arr();
    double rem_weight = 1.0;
    for (const auto &zr : zrecs) {
        double raw_w = eval_zone_weight_at(zr, origin_pt);
        double eff_w = raw_w * rem_weight;
        rem_weight *= (1.0 - raw_w);
        if (winning_zone == "none" && eff_w > 0.01) winning_zone = zr.id;

        JVal jz = JVal::make_obj();
        jz.set("id", JVal::make_str(zr.id));
        jz.set("priority", JVal::make_int(zr.priority));
        jz.set("min", make_double_arr(zr.bmin, 3));
        jz.set("max", make_double_arr(zr.bmax, 3));
        jz.set("blend_dist_units", JVal::make_num(zr.blend_dist));
        jz.set("valid", JVal::make_bool(zr.valid));
        jz.set("origin_blend_weight", JVal::make_num(eff_w));
        jzones.push(std::move(jz));
    }

    JVal zblend = JVal::make_obj();
    zblend.set("zone_count", JVal::make_int(static_cast<int64_t>(zrecs.size())));
    zblend.set("active_zone_at_origin", JVal::make_str(winning_zone));
    zblend.set("sorted_zones", std::move(jzones));
    out.set("zone_priority_blender", std::move(zblend));

    /* 4. Synthesized soundEnv Schroeder/FDN Impulse-Response Curve & RT60 Decay Envelope */
    out.set("sound_env_ir", synthesize_schroeder_fdn_ir(doc.get("soundEnv")));

    /* 5. Sky DeGamma status */
    const JVal *sky = doc.get("sky");
    bool sky_on = sky ? sky->bool_or("enabled", false) : false;
    bool degamma = sky ? sky->bool_or("linearRgba8DeGamma", true) : true;
    if (sky_on && !degamma) {
        df_diag_add(diags, 3, DF_SEV_WARNING, "L3_SKY_SRGB_DOUBLE_GAMMA", slug.c_str(), 0,
                    "Sky baker has linearRgba8DeGamma=false; snapskyboxportal expects linear RGBA8 (srgb=0) and will double-darken sRGB texels.");
    }
    JVal jsky = JVal::make_obj();
    jsky.set("enabled", JVal::make_bool(sky_on));
    jsky.set("linear_rgba8_degamma", JVal::make_bool(degamma));
    jsky.set("target_bim_format", JVal::make_cstr("DF_BIM_FMT_RGBA8"));
    jsky.set("target_srgb_flag", JVal::make_int(0));
    out.set("sky_bake_plan", std::move(jsky));

    return out;
}

/* Generate or load sky pixels, apply exact sRGB->Linear DeGamma, and cook RGBA8 (srgb=0) .bimage */
bool bake_linear_degamma_sky_bimage(const char *mod_dir, const std::string &slug,
                                    const JVal *sky, int &io_files_written,
                                    std::string &out_sky_bim_rel, df_diag_list_t *diags)
{
    bool degamma = sky ? sky->bool_or("linearRgba8DeGamma", true) : true;
    if (!degamma) {
        df_diag_add(diags, 3, DF_SEV_WARNING, "L3_SKY_SRGB_DOUBLE_GAMMA", slug.c_str(), 0,
                    "Sky source cooked without DeGamma linearization.");
    }
    double rot_deg = sky ? sky->num_or("rotationDeg", 0.0) : 0.0;
    double tdef[3] = { 1.0, 1.0, 1.0 };
    double tint[3];
    parse_double_arr(sky ? sky->get("tintRgb") : nullptr, tint, 3, tdef);

    std::string src_rel = norm_rel_fwd(sky ? sky->str_or("sourceHdrOrPng", "") : "");
    if (src_rel.empty()) src_rel = ".studio/sources/sky/" + slug + "_sky_src.png";
    std::string src_abs = join_win_path(mod_dir, src_rel);

    int w = 64;
    int h = 32;
    std::vector<double> lin_rgba; /* [w * h * 4] in [0..1] linear */

    bool loaded = false;
    if (file_exists_abs(src_abs)) {
        std::string low_src = to_lower_ascii(src_rel);
        if (low_src.size() >= 4u &&
            (low_src.compare(low_src.size() - 4u, 4u, ".hdr") == 0 ||
             low_src.compare(low_src.size() - 4u, 4u, ".exr") == 0)) {
            float *hdr_px = nullptr;
            int hw = 0, hh = 0;
            if (df_image_load_hdr_rgba(src_abs.c_str(), &hdr_px, &hw, &hh, diags) && hdr_px && hw > 0 && hh > 0) {
                w = hw; h = hh;
                lin_rgba.resize(static_cast<size_t>(w) * static_cast<size_t>(h) * 4u);
                for (size_t i = 0; i < static_cast<size_t>(w) * static_cast<size_t>(h); ++i) {
                    /* HDR is already linear radiance; gentle Reinhard compress into [0..1] linear */
                    for (int c = 0; c < 3; ++c) {
                        double v = std::max(0.0, static_cast<double>(hdr_px[i * 4u + c]));
                        lin_rgba[i * 4u + c] = v / (1.0 + v);
                    }
                    lin_rgba[i * 4u + 3u] = 1.0;
                }
                std::free(hdr_px);
                loaded = true;
            }
        } else {
            uint8_t *ldr_px = nullptr;
            int lw = 0, lh = 0;
            if (df_image_load_rgba8(src_abs.c_str(), &ldr_px, &lw, &lh, diags) && ldr_px && lw > 0 && lh > 0) {
                w = lw; h = lh;
                lin_rgba.resize(static_cast<size_t>(w) * static_cast<size_t>(h) * 4u);
                for (size_t i = 0; i < static_cast<size_t>(w) * static_cast<size_t>(h); ++i) {
                    for (int c = 0; c < 3; ++c) {
                        double sv = static_cast<double>(ldr_px[i * 4u + c]) / 255.0;
                        lin_rgba[i * 4u + c] = degamma ? srgb_to_linear_exact(sv) : sv;
                    }
                    lin_rgba[i * 4u + 3u] = static_cast<double>(ldr_px[i * 4u + 3u]) / 255.0;
                }
                std::free(ldr_px);
                loaded = true;
            }
        }
    }

    if (!loaded) {
        /* Synthesize deterministic sRGB dusk/hell sky gradient PNG on disk, then DeGamma! */
        w = 64;
        h = 32;
        std::vector<uint8_t> srgb_px(static_cast<size_t>(w * h * 4), 255u);
        lin_rgba.resize(static_cast<size_t>(w * h * 4), 1.0);
        for (int y = 0; y < h; ++y) {
            double v = static_cast<double>(y) / static_cast<double>(std::max(1, h - 1));
            for (int x = 0; x < w; ++x) {
                double u = static_cast<double>(x) / static_cast<double>(std::max(1, w - 1));
                double sun = std::exp(-((u - 0.35) * (u - 0.35) + (v - 0.55) * (v - 0.55)) * 18.0);
                double sr = std::clamp(0.18 + 0.58 * v + 0.24 * sun, 0.0, 1.0);
                double sg = std::clamp(0.10 + 0.36 * v + 0.20 * sun, 0.0, 1.0);
                double sb = std::clamp(0.24 + 0.30 * (1.0 - v) + 0.14 * sun, 0.0, 1.0);
                size_t idx = (static_cast<size_t>(y) * static_cast<size_t>(w) + static_cast<size_t>(x)) * 4u;
                srgb_px[idx + 0u] = static_cast<uint8_t>(std::llround(sr * 255.0));
                srgb_px[idx + 1u] = static_cast<uint8_t>(std::llround(sg * 255.0));
                srgb_px[idx + 2u] = static_cast<uint8_t>(std::llround(sb * 255.0));
                srgb_px[idx + 3u] = 255u;

                lin_rgba[idx + 0u] = degamma ? srgb_to_linear_exact(sr) : sr;
                lin_rgba[idx + 1u] = degamma ? srgb_to_linear_exact(sg) : sg;
                lin_rgba[idx + 2u] = degamma ? srgb_to_linear_exact(sb) : sb;
                lin_rgba[idx + 3u] = 1.0;
            }
        }
        ensure_parent_dirs_abs(src_abs);
        df_image_write_png(src_abs.c_str(), w, h, srgb_px.data());
        std::vector<uint8_t> png_b;
        if (read_bytes_abs(src_abs, png_b)) {
            DeleteFileA(src_abs.c_str());
            if (!write_bytes_tx(mod_dir, src_rel, png_b.data(), png_b.size(), "frontier.atmosphere.sky_src", diags)) {
                return false;
            }
            ++io_files_written;
        }
    }

    /* Apply azimuthal rotationDeg shift & linear tintRgb, quantizing to Linear RGBA8 */
    int x_shift = 0;
    if (w > 0 && std::fabs(rot_deg) > 1e-4) {
        double norm_rot = std::fmod(rot_deg, 360.0);
        if (norm_rot < 0.0) norm_rot += 360.0;
        x_shift = static_cast<int>(std::llround((norm_rot / 360.0) * static_cast<double>(w))) % w;
    }

    std::vector<uint8_t> linear_rgba8(static_cast<size_t>(w * h * 4), 255u);
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            int sx = (x + x_shift) % w;
            size_t s_idx = (static_cast<size_t>(y) * static_cast<size_t>(w) + static_cast<size_t>(sx)) * 4u;
            size_t d_idx = (static_cast<size_t>(y) * static_cast<size_t>(w) + static_cast<size_t>(x)) * 4u;
            for (int c = 0; c < 3; ++c) {
                double lv = std::clamp(lin_rgba[s_idx + static_cast<size_t>(c)] * tint[c], 0.0, 1.0);
                linear_rgba8[d_idx + static_cast<size_t>(c)] = static_cast<uint8_t>(std::llround(lv * 255.0));
            }
            linear_rgba8[d_idx + 3u] = static_cast<uint8_t>(std::llround(std::clamp(lin_rgba[s_idx + 3u], 0.0, 1.0) * 255.0));
        }
    }

    std::string lin_png_rel = ".studio/sources/sky/" + slug + "_sky_linear.png";
    std::string lin_png_abs = join_win_path(mod_dir, lin_png_rel);
    ensure_parent_dirs_abs(lin_png_abs);
    if (!df_image_write_png(lin_png_abs.c_str(), w, h, linear_rgba8.data())) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_FRONTIER_SKY_PNG_FAILED", lin_png_rel.c_str(), 0,
                    "Failed writing intermediate linear-RGBA8 sky PNG.");
        return false;
    }
    {
        std::vector<uint8_t> lp_b;
        if (read_bytes_abs(lin_png_abs, lp_b)) {
            DeleteFileA(lin_png_abs.c_str());
            if (!write_bytes_tx(mod_dir, lin_png_rel, lp_b.data(), lp_b.size(), "frontier.atmosphere.sky_lin", diags)) {
                return false;
            }
            ++io_files_written;
        }
    }

    /* Cook Linear RGBA8 (DF_BIM_FMT_RGBA8 = 3, is_srgb = 0 -> fmt_block[8] == 0!) via df_cook_image_ex */
    out_sky_bim_rel = "images/" + slug + "_sky.bimage";
    std::string bim_abs = join_win_path(mod_dir, out_sky_bim_rel);
    ensure_parent_dirs_abs(bim_abs);

    std::vector<uint8_t> prior_bim;
    bool had_bim = file_exists_abs(bim_abs) && read_bytes_abs(bim_abs, prior_bim);

    df_cook_image_ext_req_t ireq{};
    ireq.base.usage = DF_IMG_SPECULAR_LINEAR; /* Linear color space -> srgb = 0! */
    ireq.base.input_path = lin_png_abs.c_str();
    ireq.base.output_path = bim_abs.c_str();
    ireq.base.generate_mips = 1;
    ireq.base.preserve_alpha_coverage = 0;
    ireq.format_override = DF_BIM_FMT_RGBA8;  /* Uncompressed Linear RGBA8 per R-012 Section 3.5! */
    ireq.flip_normal_green = 0;

    if (!df_cook_image_ex(&ireq, diags)) return false;

    std::vector<uint8_t> cooked_bim;
    if (!read_bytes_abs(bim_abs, cooked_bim)) return false;
    if (had_bim) write_bytes_abs(bim_abs, prior_bim.data(), prior_bim.size());
    else DeleteFileA(bim_abs.c_str());

    if (!write_bytes_tx(mod_dir, out_sky_bim_rel, cooked_bim.data(), cooked_bim.size(),
                        "frontier.atmosphere.sky_bimage", diags)) {
        return false;
    }
    ++io_files_written;
    return true;
}

std::string build_environment_decl_text(const std::string &slug, const JVal &doc)
{
    const JVal *grade = doc.get("toneMapAndGrade");
    const JVal *fog   = doc.get("fog");
    const JVal *senv  = doc.get("soundEnv");

    double exp_ev = grade ? grade->num_or("exposureEv", 0.0) : 0.0;
    double exp_min = std::clamp(0.85 + exp_ev * 0.25, 0.05, 8.0);
    double exp_max = std::max(exp_min + 0.15, std::clamp(1.65 + exp_ev * 0.45, 0.20, 12.0));
    double bloom = std::clamp(grade ? grade->num_or("bloomIntensity", 0.65) : 0.65, 0.0, 4.0);
    double sat   = std::clamp(grade ? grade->num_or("saturation", 1.0) : 1.0, 0.0, 3.0);
    double vig   = std::clamp(grade ? grade->num_or("vignette", 0.22) : 0.22, 0.0, 1.0);
    double d_one[3]  = { 1.0, 1.0, 1.0 };
    double d_zero[3] = { 0.0, 0.0, 0.0 };
    double gain[3], lift[3];
    parse_double_arr(grade ? grade->get("gainRgb") : nullptr, gain, 3, d_one);
    parse_double_arr(grade ? grade->get("liftRgb") : nullptr, lift, 3, d_zero);
    double brightness = std::clamp(1.0 + (lift[0] + lift[1] + lift[2]) / 3.0, 0.1, 3.0);

    bool fog_on   = fog ? fog->bool_or("enabled", true) : true;
    double fdef[3] = { 0.25, 0.20, 0.30 };
    double fcol[3];
    parse_double_arr(fog ? fog->get("colorLinear") : nullptr, fcol, 3, fdef);
    double fdens  = fog_on ? std::clamp(fog ? fog->num_or("density", 0.002) : 0.002, 0.0, 1.0) : 0.0;
    double fstart = std::max(0.0, fog ? fog->num_or("startDist", 160.0) : 160.0);
    double fend   = std::max(fstart + 16.0, fog ? fog->num_or("endDist", 2800.0) : 2800.0);

    std::string rev_preset = senv ? senv->str_or("preset", "cathedral") : "cathedral";

    /* Uses exact Snapmap+ Graphics SDK modenv.c `type environment` field grammar! */
    char buf[2048];
    std::snprintf(buf, sizeof(buf),
        "// Doomforge Studio 5 Atmosphere Environment ('%s', reverb='%s')\n"
        "{\n"
        "\ttype environment\n"
        "\tblend 1.5000\n"
        "\tfog { %.4f, %.4f, %.4f }\n"
        "\tfogdensity %.6f\n"
        "\tfogstart %.2f\n"
        "\tfogend %.2f\n"
        "\tbloom %.4f\n"
        "\texposure { %.4f, %.4f }\n"
        "\tsaturation %.4f\n"
        "\ttint { %.4f, %.4f, %.4f }\n"
        "\tbrightness %.4f\n"
        "\tvignette %.4f\n"
        "\tvignettecolour { 0.0200, 0.0200, 0.0300 }\n"
        "\tgrain 0.0300\n"
        "\tfringe 0.0150\n"
        "}\n",
        slug.c_str(), escape_decl_str(rev_preset).c_str(),
        std::clamp(fcol[0], 0.0, 1.0), std::clamp(fcol[1], 0.0, 1.0), std::clamp(fcol[2], 0.0, 1.0),
        fdens, fstart, fend,
        bloom, exp_min, exp_max, sat,
        std::clamp(gain[0], 0.05, 4.0), std::clamp(gain[1], 0.05, 4.0), std::clamp(gain[2], 0.05, 4.0),
        brightness, vig);
    return std::string(buf);
}

std::string build_weather_particle_decl_text(const std::string &slug, const JVal &doc)
{
    const JVal *weath = doc.get("weather");
    std::string wpreset_nm = weath ? weath->str_or("preset", "argent_embers") : "argent_embers";
    const auto &wp = lookup_weather_preset(wpreset_nm);
    int total_p = std::clamp(static_cast<int>(std::llround(weath ? weath->num_or("ratePerSec", 72.0) : 72.0)), 8, 1024);
    double reach = std::clamp(weath ? weath->num_or("spawnRadiusUnits", 640.0) : 640.0, 128.0, 4096.0);
    double wdef[3] = { 16.0, 8.0, wp.fall_vz };
    double wind[3];
    parse_double_arr(weath ? weath->get("windVec") : nullptr, wind, 3, wdef);

    std::string mat_path = "materials/" + slug + "_weather_mat";
    char buf[3072];
    std::snprintf(buf, sizeof(buf),
        "// Doomforge Studio 5 Weather Particle System ('%s', preset='%s')\n"
        "{\n"
        "\tedit = {\n"
        "\t\tstages = {\n"
        "\t\t\tnum = 1;\n"
        "\t\t\titem[0] = {\n"
        "\t\t\t\tbounds = {\n"
        "\t\t\t\t\tb = {\n"
        "\t\t\t\t\t\tb[0] = { x = %.2f; y = %.2f; z = %.2f; }\n"
        "\t\t\t\t\t\tb[1] = { x = %.2f; y = %.2f; z = %.2f; }\n"
        "\t\t\t\t\t}\n"
        "\t\t\t\t}\n"
        "\t\t\t\tstageName = \"%s\";\n"
        "\t\t\t\tsystemProperties = {\n"
        "\t\t\t\t\tmaterial = \"%s\";\n"
        "\t\t\t\t\ttotalParticles = %d;\n"
        "\t\t\t\t\tcycles = 0;\n"
        "\t\t\t\t\tparticleLife = { val0 = %.4f; val1 = %.4f; }\n"
        "\t\t\t\t\tspawnBunching = 1;\n"
        "\t\t\t\t}\n"
        "\t\t\t\tdirection = { type = \"PDIR_OUTWARD\"; }\n"
        "\t\t\t\tspeed = {\n"
        "\t\t\t\t\tspeed = {\n"
        "\t\t\t\t\t\tspeed[0] = { val0 = %.2f; val1 = %.2f; }\n"
        "\t\t\t\t\t\tspeed[1] = { val0 = %.2f; val1 = %.2f; }\n"
        "\t\t\t\t\t\tspeed[2] = { val0 = %.2f; val1 = %.2f; }\n"
        "\t\t\t\t\t}\n"
        "\t\t\t\t}\n"
        "\t\t\t\tcolorAttributes = {\n"
        "\t\t\t\t\tbaseColor = {\n"
        "\t\t\t\t\t\tbaseColor[0] = { val0 = %.4f; val1 = %.4f; calcType = \"PARTICLE_CALC_GENERIC\"; }\n"
        "\t\t\t\t\t\tbaseColor[1] = { val0 = %.4f; val1 = %.4f; calcType = \"PARTICLE_CALC_GENERIC\"; }\n"
        "\t\t\t\t\t\tbaseColor[2] = { val0 = %.4f; val1 = %.4f; calcType = \"PARTICLE_CALC_GENERIC\"; }\n"
        "\t\t\t\t\t\tbaseColor[3] = { val0 = %.4f; val1 = %.4f; calcType = \"PARTICLE_CALC_GENERIC\"; }\n"
        "\t\t\t\t\t}\n"
        "\t\t\t\t\tfadeInFraction = 0.1500;\n"
        "\t\t\t\t\tfadeOutFraction = 0.2500;\n"
        "\t\t\t\t}\n"
        "\t\t\t\tsize = {\n"
        "\t\t\t\t\tsize = {\n"
        "\t\t\t\t\t\tsize[0] = { val0 = %.4f; val1 = %.4f; calcType = \"PARTICLE_CALC_PARAMETRIC_EVAL\"; }\n"
        "\t\t\t\t\t}\n"
        "\t\t\t\t}\n"
        "\t\t\t\taccelerationGPU = {\n"
        "\t\t\t\t\tacceleration = { x = %.2f; y = %.2f; z = %.2f; }\n"
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t\tbounds = {\n"
        "\t\t\tb = {\n"
        "\t\t\t\tb[0] = { x = %.2f; y = %.2f; z = %.2f; }\n"
        "\t\t\t\tb[1] = { x = %.2f; y = %.2f; z = %.2f; }\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t\tmaxSystemDuration = 0.00;\n"
        "\t}\n"
        "}\n",
        slug.c_str(), wp.name,
        -reach, -reach, -reach, reach, reach, reach,
        wp.name, mat_path.c_str(), total_p, wp.lifetime_s, wp.lifetime_s,
        wp.swirl, wp.swirl, wp.swirl, wp.swirl, wp.swirl, wp.swirl,
        wp.color[0], wp.color[0], wp.color[1], wp.color[1],
        wp.color[2], wp.color[2], wp.color[3], wp.color[3],
        wp.size_start, wp.size_end,
        wind[0], wind[1], wp.fall_vz,
        -reach, -reach, -reach, reach, reach, reach);
    return std::string(buf);
}

std::string build_atmosphere_lua_script(const std::string &slug, const JVal &doc)
{
    const JVal *senv = doc.get("soundEnv");
    std::string rev_nm = senv ? senv->str_or("preset", "cathedral") : "cathedral";
    const auto &rp = lookup_reverb_preset(rev_nm);
    double wet_db = senv ? senv->num_or("wetMixDb", rp.wet_mix_db) : rp.wet_mix_db;
    double aux_send = std::clamp(std::pow(10.0, wet_db / 20.0), 0.05, 1.0);

    std::string lua;
    lua.reserve(3600u);
    lua += "api = 1\n";
    lua += "-- Doomforge Phase 8 Studio 5 Spatial Atmosphere & Reverb Controller ('" + slug + "')\n";
    lua += "-- Applies priority-sorted AABB render.environment_area volumes and baseline-restoring\n";
    lua += "-- audio.set_area_environment acoustic reverb buses across all peers.\n\n";
    lua += "-- @df:node atmosphere_header\n";
    lua += "local THEME_ID = \"" + escape_decl_str(slug) + "\"\n";
    lua += "local ENV_DECL = \"environments/" + escape_decl_str(slug) + "\"\n";
    lua += "local REVERB_BUS = \"" + std::string(rp.wwise_bus) + "\"\n";
    char abuf[128];
    std::snprintf(abuf, sizeof(abuf), "local REVERB_AUX = %.4f\n\n", aux_send);
    lua += abuf;

    lua += "-- @df:node atmosphere_zones\n";
    lua += "local ZONES = {\n";
    const JVal *zones = doc.get("zones");
    if (zones && zones->is_arr() && !zones->arr.empty()) {
        for (const auto &z : zones->arr) {
            double mndef[3] = { -512.0, -512.0, -128.0 };
            double mxdef[3] = {  512.0,  512.0,  512.0 };
            double mn[3], mx[3];
            parse_double_arr(z.get("min"), mn, 3, mndef);
            parse_double_arr(z.get("max"), mx, 3, mxdef);
            char zrow[384];
            std::snprintf(zrow, sizeof(zrow),
                          "    { id = \"%s\", priority = %lld, min = { %.1f, %.1f, %.1f }, max = { %.1f, %.1f, %.1f }, blend = %.1f },\n",
                          escape_decl_str(z.str_or("id", "zone")).c_str(),
                          static_cast<long long>(z.int_or("priority", 1)),
                          mn[0], mn[1], mn[2], mx[0], mx[1], mx[2],
                          std::max(1.0, z.num_or("blendDistUnits", 128.0)));
            lua += zrow;
        }
    } else {
        lua += "    { id = \"default_zone\", priority = 1, min = { -2048.0, -2048.0, -512.0 }, max = { 2048.0, 2048.0, 1024.0 }, blend = 128.0 },\n";
    }
    lua += "}\n\n";

    lua +=
        "table.sort(ZONES, function(a, b) return a.priority < b.priority end)\n\n"
        "local g_saved_sound_areas = {}\n\n"
        "-- @df:node atmosphere_apply\n"
        "local function apply_atmosphere_volumes()\n"
        "    for i = 1, #ZONES do\n"
        "        local z = ZONES[i]\n"
        "        local c0 = Vec3(z.min[1], z.min[2], z.min[3])\n"
        "        local c1 = Vec3(z.max[1], z.max[2], z.max[3])\n"
        "        if render and type(render.environment_area) == \"function\" then\n"
        "            render.environment_area(ENV_DECL, c0, c1)\n"
        "        end\n"
        "        local center = Vec3((z.min[1] + z.max[1]) * 0.5, (z.min[2] + z.max[2]) * 0.5, (z.min[3] + z.max[3]) * 0.5)\n"
        "        if audio and type(audio.set_area_environment) == \"function\" then\n"
        "            g_saved_sound_areas[#g_saved_sound_areas + 1] = center\n"
        "            audio.set_area_environment(center, REVERB_BUS, { transition = 1.25, aux = REVERB_AUX, dry = 1.0 })\n"
        "        end\n"
        "    end\n"
        "end\n\n"
        "-- @df:node atmosphere_restore\n"
        "local function restore_baseline_reverb()\n"
        "    if not (audio and type(audio.set_area_environment) == \"function\") then return end\n"
        "    for i = 1, #g_saved_sound_areas do\n"
        "        audio.set_area_environment(g_saved_sound_areas[i], \"default\", { transition = 0.25, aux = 0.0, dry = 1.0 })\n"
        "    end\n"
        "    g_saved_sound_areas = {}\n"
        "end\n\n"
        "on.map_start(function()\n"
        "    apply_atmosphere_volumes()\n"
        "end)\n\n"
        "on.map_end(function()\n"
        "    restore_baseline_reverb()\n"
        "end)\n\n"
        "return {\n"
        "    theme_id = THEME_ID,\n"
        "    environment_decl = ENV_DECL,\n"
        "    reverb_bus = REVERB_BUS,\n"
        "    apply = apply_atmosphere_volumes,\n"
        "    restore = restore_baseline_reverb,\n"
        "}\n";
    return lua;
}

} /* namespace */

int atmosphere_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
                        const std::string &slug, const char *template_id,
                        char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt;
    (void)subkind;
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    std::string tpl = (template_id && template_id[0]) ? template_id : "sentinel_citadel_dusk";
    JVal doc;
    build_atmosphere_template_doc(slug, tpl, doc);

    std::string rel = ".studio/frontier/atmosphere/" + slug + ".atmosphere.json";
    if (!write_text_tx(mod_dir, rel, json_stringify(doc, true), "frontier.atmosphere.init", diags)) {
        return 0;
    }
    if (out_sidecar_rel && out_cap > 0) {
        strncpy_s(out_sidecar_rel, out_cap, rel.c_str(), _TRUNCATE);
    }
    return 1;
}

char *atmosphere_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                              const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt;
    (void)mod_dir_opt;
    JVal doc;
    if (!doc_json_text || !doc_json_text[0] || !json_parse(doc_json_text, doc) || !doc.is_obj()) {
        build_atmosphere_template_doc("preview_atmosphere", "sentinel_citadel_dusk", doc);
    }
    JVal prev = evaluate_atmosphere_preview_dom(doc, diags);
    return dup_cstr(json_stringify(prev, false));
}

int atmosphere_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir,
                           const std::string &sidecar_rel, const std::string &doc_txt,
                           df_frontier_report_t *out_rep, df_diag_list_t *diags)
{
    (void)core_opt;
    const double t0 = now_ms();
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!json_parse(doc_txt.c_str(), doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_ATMOSPHERE_PARSE_FAILED", sidecar_rel.c_str(), 0,
                    "Could not parse Studio 5 atmosphere JSON sidecar.");
        return 0;
    }

    std::string slug = sanitize_slug(doc.str_or("themeId", doc.str_or("slug", "atmosphere").c_str()), "atmosphere");
    if (!doc.has("toneMapAndGrade") || !doc.has("soundEnv")) {
        JVal seeded;
        build_atmosphere_template_doc(slug, doc.str_or("template", "sentinel_citadel_dusk"), seeded);
        for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
        doc = std::move(seeded);
    }

    int files_written = 0;
    std::string artifact_rel;

    /* 1. Optional Automatic Linear-RGBA8 (srgb = 0) DeGamma-exact Sky .bimage & materials/<slug>_sky.decl */
    const JVal *sky = doc.get("sky");
    bool sky_on = sky && (sky->bool_or("enabled", false) || !sky->str_or("sourceHdrOrPng", "").empty());
    if (sky_on) {
        std::string sky_bim_rel;
        if (!bake_linear_degamma_sky_bimage(mod_dir, slug, sky, files_written, sky_bim_rel, diags)) {
            return 0;
        }
        artifact_rel = sky_bim_rel;

        std::string sky_mat_rel = "materials/" + slug + "_sky.decl";
        std::string sky_mat_txt =
            "// Doomforge Studio 5 Linear-RGBA8 DeGamma Skybox Material ('" + slug + "')\n"
            "{\n"
            "\ttype sky\n"
            "\timage \"images/" + slug + "_sky\"\n"
            "}\n";
        if (!write_cooked_decl_merged(mod_dir, sky_mat_rel, sky_mat_txt,
                                      "frontier.atmosphere.sky_mat", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 2. soundEnv Authoring Sidecar Declaration (.studio/decls/soundenv/<slug>.decl, 3-way CST merged) */
    const JVal *senv = doc.get("soundEnv");
    const auto &rp = lookup_reverb_preset(senv ? senv->str_or("preset", "cathedral") : "cathedral");
    char senv_buf[768];
    std::snprintf(senv_buf, sizeof(senv_buf),
        "// Doomforge Studio 5 Acoustic Reverb & Schroeder/FDN Sound Environment ('%s')\n"
        "{\n"
        "\tedit = {\n"
        "\t\tpreset = \"%s\";\n"
        "\t\twwiseAuxBus = \"%s\";\n"
        "\t\trt60Sec = %.4f;\n"
        "\t\tpreDelayMs = %.2f;\n"
        "\t\thfDamping = %.4f;\n"
        "\t\twetMixDb = %.2f;\n"
        "\t\tearlyReflectionsDb = %.2f;\n"
        "\t}\n"
        "}\n",
        slug.c_str(), rp.name, rp.wwise_bus,
        senv ? senv->num_or("rt60Sec", rp.rt60_sec) : rp.rt60_sec,
        senv ? senv->num_or("preDelayMs", rp.pre_delay_ms) : rp.pre_delay_ms,
        senv ? senv->num_or("hfDamping", rp.hf_damping) : rp.hf_damping,
        senv ? senv->num_or("wetMixDb", rp.wet_mix_db) : rp.wet_mix_db,
        senv ? senv->num_or("earlyReflectionsDb", rp.early_ref_db) : rp.early_ref_db);
    std::string senv_rel = ".studio/decls/soundenv/" + slug + ".decl";
    if (!write_cooked_decl_merged(mod_dir, senv_rel, senv_buf, "frontier.atmosphere.soundenv", nullptr, diags)) {
        return 0;
    }
    ++files_written;

    /* 3. Hermetic Weather Particle Material + particles/<slug>_weather.decl (3-way CST merged) */
    std::string wmat_rel = "materials/" + slug + "_weather_mat.decl";
    std::string wmat_txt =
        "// Doomforge Studio 5 Hermetic Weather Sprite Material ('" + slug + "')\n"
        "{\n"
        "\ttype particle\n"
        "\tglow 1.25\n"
        "}\n";
    if (!write_cooked_decl_merged(mod_dir, wmat_rel, wmat_txt, "frontier.atmosphere.weather_mat", nullptr, diags)) {
        return 0;
    }
    ++files_written;

    std::string wpart_rel = "particles/" + slug + "_weather.decl";
    std::string wpart_txt = build_weather_particle_decl_text(slug, doc);
    if (!write_cooked_decl_merged(mod_dir, wpart_rel, wpart_txt, "frontier.atmosphere.weather_part", nullptr, diags)) {
        return 0;
    }
    ++files_written;
    if (artifact_rel.empty()) artifact_rel = wpart_rel;

    /* 4. Co-op safe Lua Spatial Atmosphere & Reverb Controller + .sourcemap.json */
    std::string lua_rel = "scripts/" + slug + "_atmosphere.lua";
    std::string lua_txt = build_atmosphere_lua_script(slug, doc);
    if (!write_lua_with_sourcemap(mod_dir, sidecar_rel, lua_rel, lua_txt,
                                  "frontier.atmosphere.lua", files_written, diags)) {
        return 0;
    }

    /* 5. Primary Rule-46 Environment Declaration: environments/<slug>.decl (3-way CST merged LAST for Ctrl+Z!) */
    std::string env_rel = "environments/" + slug + ".decl";
    std::string env_txt = build_environment_decl_text(slug, doc);
    if (!write_cooked_decl_merged(mod_dir, env_rel, env_txt, "frontier.atmosphere.env", nullptr, diags)) {
        return 0;
    }
    ++files_written;

    if (out_rep) {
        std::memset(out_rep, 0, sizeof(*out_rep));
        out_rep->ok = 1;
        strncpy_s(out_rep->studio, sizeof(out_rep->studio), "atmosphere", _TRUNCATE);
        strncpy_s(out_rep->subkind, sizeof(out_rep->subkind), "atmosphere", _TRUNCATE);
        strncpy_s(out_rep->slug, sizeof(out_rep->slug), slug.c_str(), _TRUNCATE);
        strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->primary_decl_path, sizeof(out_rep->primary_decl_path), env_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->script_path, sizeof(out_rep->script_path), lua_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->artifact_path, sizeof(out_rep->artifact_path), artifact_rel.c_str(), _TRUNCATE);
        out_rep->files_written = files_written;
        out_rep->elapsed_ms = now_ms() - t0;
    }
    return 1;
}

} /* namespace df_fr_b */
