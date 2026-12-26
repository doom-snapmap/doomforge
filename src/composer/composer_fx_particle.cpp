/* composer_fx_particle.cpp -- Doomforge Phase 7 Visual Particle, Ribbon & 3D Vector-Field FX Composer.
 *
 * Implements:
 *   - FX templates (.studio/fx/<name>.fx.json):
 *       1. vortex_portal_fga   (3D vortex .fga vector field + swirling portal particles & ribbons)
 *       2. plasma_muzzle_burst (3D radial_blast .fga vector field + cyan plasma sparks, flash & scorch decal)
 *       3. hellfire_updraft    (3D updraft .fga vector field + buoyant ember plume & HDR orange color2 curve)
 *       4. gore_blood_mist     (3D divergence-free curl_noise .fga vector field + arterial mist & splatter decal)
 *   - Real-time 3D preview (df_composer_preview_json):
 *       Deterministic 3D particle cloud snapshot advected through the active 3D vector field,
 *       3D ribbon trail polylines, 3D .fga vector-field velocity arrow grid, and non-zero HDR color2 curve.
 *   - Rule-46 compilation (df_composer_compile_doc):
 *       effects/<name>.decl (multi-stage FX_PARTICLE, FX_RIBBON, FX_LIGHT, FX_DECAL with duration > 0,
 *       FX_SOUND, and FX_RENDERPARM with non-zero HDR color2 curves, 3-way CST merged!),
 *       particles/<name>.decl (vectorFieldGPU + bounds + colorAttributes, 3-way CST merged!),
 *       plain-ASCII F-805 3D vector fields (.studio/fx/<name>.fga & .studio/sources/vectorfields/<name>.fga),
 *       and co-op safe scripts/<name>_fx.lua (api = 1).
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

#include "df_composer.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

namespace df_comp {

/* Shared DOM & transactional CST helpers defined in composer_hud.cpp */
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
std::string to_lower_ascii(const std::string &s);
std::string sanitize_slug(const std::string &raw, const char *fallback);
std::string escape_decl_str(const std::string &s);
std::string join_win_path(const std::string &base, const std::string &rel);
bool ensure_mod_workspace(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags);
bool write_text_transactional(const char *mod_dir, const std::string &rel_path,
                              const std::string &text, const char *actor_label,
                              df_diag_list_t *diags);
bool write_cooked_decl_merged(const char *mod_dir, const std::string &rel_path,
                              const std::string &decl_text, const char *actor_label,
                              int *out_conflicts, df_diag_list_t *diags);
void parse_double_arr(const JVal *arr, double *dst, size_t n, const double *defaults);
JVal make_double_arr(const double *src, size_t n);

namespace {

double fx_now_ms()
{
    LARGE_INTEGER f, t;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t);
    return (f.QuadPart > 0) ? (static_cast<double>(t.QuadPart) * 1000.0 / static_cast<double>(f.QuadPart)) : 0.0;
}

std::string normalize_field_mode(const std::string &raw)
{
    std::string m = to_lower_ascii(raw);
    if (m == "updraft" || m == "updraft_column" || m == "plume") return "updraft";
    if (m == "radial_blast" || m == "radial_burst" || m == "burst") return "radial_blast";
    if (m == "curl_noise" || m == "curl_turbulence" || m == "curl") return "curl_noise";
    return "vortex";
}

void eval_curl_psi(double nx, double ny, double nz, double freq, double out_psi[3])
{
    const double kPi = 3.14159265358979323846;
    double fx = nx * freq * kPi;
    double fy = ny * freq * kPi;
    double fz = nz * freq * kPi;
    out_psi[0] = std::sin(fy + 0.7 * std::cos(fz)) + 0.5 * std::cos(fz * 1.7 - fx);
    out_psi[1] = std::sin(fz + 0.7 * std::cos(fx)) + 0.5 * std::cos(fx * 1.7 - fy);
    out_psi[2] = std::sin(fx + 0.7 * std::cos(fy)) + 0.5 * std::cos(fy * 1.7 - fz);
}

void sample_vector_field(const std::string &mode,
                         double px, double py, double pz,
                         const double bmin[3], const double bmax[3],
                         double intensity, double freq,
                         double out_vel[3])
{
    double cx = 0.5 * (bmin[0] + bmax[0]);
    double cy = 0.5 * (bmin[1] + bmax[1]);
    double cz = 0.5 * (bmin[2] + bmax[2]);
    double ex = std::max(1.0, 0.5 * (bmax[0] - bmin[0]));
    double ey = std::max(1.0, 0.5 * (bmax[1] - bmin[1]));
    double ez = std::max(1.0, 0.5 * (bmax[2] - bmin[2]));

    double nx = (px - cx) / ex;
    double ny = (py - cy) / ey;
    double nz = (pz - cz) / ez;

    if (mode == "vortex") {
        double r2 = nx * nx + ny * ny;
        double r = std::sqrt(r2);
        double inv = 1.0 / std::max(r, 0.16);
        double core = r / (r + 0.20);
        double tx = -ny * inv * core;
        double ty =  nx * inv * core;
        double pull_x = -0.24 * nx;
        double pull_y = -0.24 * ny;
        double lift_z = 0.38 * std::exp(-r2 * 1.15);
        out_vel[0] = (tx + pull_x) * intensity;
        out_vel[1] = (ty + pull_y) * intensity;
        out_vel[2] = lift_z * intensity;
    } else if (mode == "updraft") {
        double r2 = nx * nx + ny * ny;
        double plume = std::exp(-r2 * 1.85);
        double radial = 0.28 * nz * plume;
        out_vel[0] = (nx * radial - 0.10 * ny * plume) * intensity;
        out_vel[1] = (ny * radial + 0.10 * nx * plume) * intensity;
        out_vel[2] = (0.28 + 0.88 * plume) * intensity;
    } else if (mode == "radial_blast") {
        double r = std::sqrt(nx * nx + ny * ny + nz * nz);
        if (r < 1e-4) {
            out_vel[0] = intensity;
            out_vel[1] = 0.0;
            out_vel[2] = 0.25 * intensity;
        } else {
            double falloff = 1.0 / (1.0 + 0.45 * r * r);
            out_vel[0] = (nx / r) * falloff * intensity;
            out_vel[1] = (ny / r) * falloff * intensity;
            out_vel[2] = (nz / r) * falloff * intensity;
        }
    } else {
        /* curl_noise (divergence-free finite-difference curl) */
        const double eps = 1e-3;
        double xp[3], xm[3], yp[3], ym[3], zp[3], zm[3];
        eval_curl_psi(nx + eps, ny, nz, freq, xp);
        eval_curl_psi(nx - eps, ny, nz, freq, xm);
        eval_curl_psi(nx, ny + eps, nz, freq, yp);
        eval_curl_psi(nx, ny - eps, nz, freq, ym);
        eval_curl_psi(nx, ny, nz + eps, freq, zp);
        eval_curl_psi(nx, ny, nz - eps, freq, zm);

        double curl_x = ((yp[2] - ym[2]) - (zp[1] - zm[1])) / (2.0 * eps);
        double curl_y = ((zp[0] - zm[0]) - (xp[2] - xm[2])) / (2.0 * eps);
        double curl_z = ((xp[1] - xm[1]) - (yp[0] - ym[0])) / (2.0 * eps);
        out_vel[0] = curl_x * 0.22 * intensity;
        out_vel[1] = curl_y * 0.22 * intensity;
        out_vel[2] = curl_z * 0.22 * intensity;
    }
}

bool build_fx_template_doc(const std::string &slug, const std::string &tpl_in, JVal &out, df_diag_list_t *diags)
{
    std::string tpl = to_lower_ascii(tpl_in.empty() ? "vortex_portal_fga" : tpl_in);
    if (tpl != "vortex_portal_fga" && tpl != "plasma_muzzle_burst" &&
        tpl != "hellfire_updraft" && tpl != "gore_blood_mist") {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_FX_UNKNOWN_TEMPLATE", slug.c_str(), 0,
                    "Unknown FX template (expected vortex_portal_fga, plasma_muzzle_burst, hellfire_updraft, or gore_blood_mist).");
        return false;
    }

    out = JVal::make_obj();
    out.set("schema", JVal::make_cstr("doomforge.composer.fx/1"));
    out.set("domain", JVal::make_cstr("fx"));
    out.set("name", JVal::make_str(slug));
    out.set("template", JVal::make_str(tpl));

    double res_grid[3] = { 8.0, 8.0, 6.0 };
    double bmin[3] = { -128.0, -128.0, -32.0 };
    double bmax[3] = {  128.0,  128.0, 192.0 };

    std::string fmode = "vortex";
    double intensity = 145.0;
    double freq = 1.35;
    int pcount = 64;
    double plife = 1.5;
    double pspeed = 76.0;
    double pgrav = 0.0;
    double psize0 = 8.0, psize1 = 2.5;
    double base_col[4] = { 1.0, 0.42, 0.14, 1.0 };
    double hdr_peak[4] = { 7.5, 2.4, 0.8, 1.0 };
    double hdr_mid[4]  = { 3.2, 1.0, 0.3, 1.0 };
    std::string prt_mat = "textures/particles/ember_01";
    std::string decal_mat = "textures/decals/scorch/scorch_01";
    std::string ribbon_decl = "ribbons/plasma_trail";
    std::string sfx_event = "play_explosion_medium";
    double decal_dur = 12.0;
    double ribbon_width = 6.5;

    if (tpl == "vortex_portal_fga") {
        out.set("title", JVal::make_cstr("Argent Rift Vortex Portal"));
        out.set("description", JVal::make_cstr("Swirling 3D .fga vortex portal with ribbon arcs and HDR argent color2 pulse."));
        fmode = "vortex";
        intensity = 160.0;
        pcount = 72;
        plife = 1.8;
        pspeed = 68.0;
        pgrav = -12.0;
        base_col[0] = 1.00; base_col[1] = 0.36; base_col[2] = 0.12; base_col[3] = 0.95;
        hdr_peak[0] = 8.20; hdr_peak[1] = 2.50; hdr_peak[2] = 0.75; hdr_peak[3] = 1.00;
        hdr_mid[0]  = 3.40; hdr_mid[1]  = 0.95; hdr_mid[2]  = 0.25; hdr_mid[3]  = 1.00;
        ribbon_width = 8.0;
    } else if (tpl == "plasma_muzzle_burst") {
        out.set("title", JVal::make_cstr("Hyper-Plasma Muzzle & Impact Burst"));
        out.set("description", JVal::make_cstr("High-velocity radial .fga plasma discharge with arc ribbons and scorch decal."));
        fmode = "radial_blast";
        intensity = 210.0;
        pcount = 56;
        plife = 0.85;
        pspeed = 140.0;
        pgrav = 24.0;
        psize0 = 6.5; psize1 = 1.2;
        bmin[2] = -96.0; bmax[2] = 128.0;
        base_col[0] = 0.22; base_col[1] = 0.84; base_col[2] = 1.00; base_col[3] = 0.96;
        hdr_peak[0] = 1.40; hdr_peak[1] = 5.80; hdr_peak[2] = 9.20; hdr_peak[3] = 1.00;
        hdr_mid[0]  = 0.55; hdr_mid[1]  = 2.30; hdr_mid[2]  = 4.10; hdr_mid[3]  = 1.00;
        ribbon_width = 4.5;
    } else if (tpl == "hellfire_updraft") {
        out.set("title", JVal::make_cstr("Hellfire Thermal Updraft Plume"));
        out.set("description", JVal::make_cstr("Buoyant 3D .fga updraft column entraining embers, heat ribbons, and char decal."));
        fmode = "updraft";
        intensity = 150.0;
        pcount = 80;
        plife = 2.1;
        pspeed = 54.0;
        pgrav = -35.0;
        psize0 = 10.0; psize1 = 3.5;
        bmin[2] = 0.0; bmax[2] = 256.0;
        base_col[0] = 1.00; base_col[1] = 0.48; base_col[2] = 0.08; base_col[3] = 0.92;
        hdr_peak[0] = 9.00; hdr_peak[1] = 3.10; hdr_peak[2] = 0.40; hdr_peak[3] = 1.00;
        hdr_mid[0]  = 3.80; hdr_mid[1]  = 1.15; hdr_mid[2]  = 0.15; hdr_mid[3]  = 1.00;
        decal_dur = 15.0;
    } else {
        /* gore_blood_mist */
        out.set("title", JVal::make_cstr("Visceral Gore Mist & Arterial Streamers"));
        out.set("description", JVal::make_cstr("Divergence-free 3D curl_noise .fga mist cloud with arterial ribbons and blood decal."));
        fmode = "curl_noise";
        intensity = 125.0;
        freq = 1.75;
        pcount = 68;
        plife = 1.35;
        pspeed = 92.0;
        pgrav = 180.0;
        psize0 = 9.0; psize1 = 14.0;
        bmin[2] = -64.0; bmax[2] = 128.0;
        base_col[0] = 0.72; base_col[1] = 0.06; base_col[2] = 0.06; base_col[3] = 0.94;
        hdr_peak[0] = 3.20; hdr_peak[1] = 0.35; hdr_peak[2] = 0.35; hdr_peak[3] = 1.00;
        hdr_mid[0]  = 1.40; hdr_mid[1]  = 0.15; hdr_mid[2]  = 0.15; hdr_mid[3]  = 1.00;
        decal_dur = 18.0;
        ribbon_width = 5.0;
    }

    JVal vf = JVal::make_obj();
    vf.set("mode", JVal::make_str(fmode));
    vf.set("resolution", make_double_arr(res_grid, 3));
    vf.set("bounds_min", make_double_arr(bmin, 3));
    vf.set("bounds_max", make_double_arr(bmax, 3));
    vf.set("intensity", JVal::make_num(intensity));
    vf.set("frequency", JVal::make_num(freq));
    vf.set("tightness", JVal::make_num(0.68));
    out.set("vector_field", std::move(vf));

    JVal ps = JVal::make_obj();
    ps.set("material", JVal::make_str(prt_mat));
    ps.set("count", JVal::make_int(pcount));
    ps.set("lifetime_s", JVal::make_num(plife));
    ps.set("speed", JVal::make_num(pspeed));
    ps.set("gravity", JVal::make_num(pgrav));
    ps.set("drag", JVal::make_num(0.65));
    ps.set("size_start", JVal::make_num(psize0));
    ps.set("size_end", JVal::make_num(psize1));
    ps.set("color", make_double_arr(base_col, 4));
    out.set("particle_system", std::move(ps));

    JVal stages = JVal::make_arr();
    {
        JVal s = JVal::make_obj();
        s.set("name", JVal::make_cstr("primary_particles"));
        s.set("type", JVal::make_cstr("FX_PARTICLE"));
        s.set("particle", JVal::make_str(slug));
        s.set("duration", JVal::make_num(plife));
        stages.push(std::move(s));
    }
    {
        JVal s = JVal::make_obj();
        s.set("name", JVal::make_cstr("trail_ribbons"));
        s.set("type", JVal::make_cstr("FX_RIBBON"));
        s.set("ribbon", JVal::make_str(ribbon_decl));
        s.set("width", JVal::make_num(ribbon_width));
        s.set("duration", JVal::make_num(std::max(0.6, plife * 0.75)));
        s.set("color", make_double_arr(base_col, 4));
        stages.push(std::move(s));
    }
    {
        JVal s = JVal::make_obj();
        s.set("name", JVal::make_cstr("dynamic_flash_light"));
        s.set("type", JVal::make_cstr("FX_LIGHT"));
        s.set("intensity", JVal::make_num(4.8));
        double lrad[3] = { 240.0, 240.0, 240.0 };
        s.set("radius", make_double_arr(lrad, 3));
        s.set("duration", JVal::make_num(0.65));
        s.set("color", make_double_arr(base_col, 4));
        stages.push(std::move(s));
    }
    {
        JVal s = JVal::make_obj();
        s.set("name", JVal::make_cstr("surface_impact_decal"));
        s.set("type", JVal::make_cstr("FX_DECAL"));
        s.set("material", JVal::make_str(decal_mat));
        s.set("size", JVal::make_num(64.0));
        s.set("duration", JVal::make_num(decal_dur));
        stages.push(std::move(s));
    }
    {
        JVal s = JVal::make_obj();
        s.set("name", JVal::make_cstr("stage_audio_cue"));
        s.set("type", JVal::make_cstr("FX_SOUND"));
        s.set("sound", JVal::make_str(sfx_event));
        stages.push(std::move(s));
    }
    {
        JVal s = JVal::make_obj();
        s.set("name", JVal::make_cstr("hdr_emissive_color2"));
        s.set("type", JVal::make_cstr("FX_RENDERPARM"));
        s.set("parm", JVal::make_cstr("color2"));
        JVal kfs = JVal::make_arr();
        {
            JVal k0 = JVal::make_obj();
            k0.set("time", JVal::make_num(0.0));
            k0.set("duration", JVal::make_num(0.20));
            k0.set("fade_in", JVal::make_num(0.04));
            k0.set("color2", make_double_arr(hdr_peak, 4));
            kfs.push(std::move(k0));
        }
        {
            JVal k1 = JVal::make_obj();
            k1.set("time", JVal::make_num(0.20));
            k1.set("duration", JVal::make_num(0.45));
            k1.set("fade_out", JVal::make_num(0.25));
            k1.set("color2", make_double_arr(hdr_mid, 4));
            kfs.push(std::move(k1));
        }
        s.set("keyframes", std::move(kfs));
        stages.push(std::move(s));
    }
    out.set("stages", std::move(stages));
    return true;
}

JVal evaluate_fx_preview_dom(const JVal &doc)
{
    const double kPi = 3.14159265358979323846;
    std::string slug = sanitize_slug(doc.str_or("name", "custom_fx"), "custom_fx");

    const JVal *vf = doc.get("vector_field");
    std::string fmode = normalize_field_mode(vf ? vf->str_or("mode", "vortex") : "vortex");
    double res_def[3] = { 8.0, 8.0, 6.0 };
    double bmin_def[3] = { -128.0, -128.0, -32.0 };
    double bmax_def[3] = {  128.0,  128.0, 192.0 };
    double res_d[3], bmin[3], bmax[3];
    parse_double_arr(vf ? vf->get("resolution") : nullptr, res_d, 3, res_def);
    parse_double_arr(vf ? vf->get("bounds_min") : nullptr, bmin, 3, bmin_def);
    parse_double_arr(vf ? vf->get("bounds_max") : nullptr, bmax, 3, bmax_def);
    for (int a = 0; a < 3; ++a) {
        if (!(bmax[a] > bmin[a])) bmax[a] = bmin[a] + 128.0;
    }
    double intensity = vf ? vf->num_or("intensity", 145.0) : 145.0;
    double freq = vf ? vf->num_or("frequency", 1.35) : 1.35;

    /* 1. Sample 3D vector-field velocity arrow grid (capped at 6x6x4 = 144 preview arrows for < 5ms speed) */
    int gx = std::clamp(static_cast<int>(std::llround(res_d[0])), 2, 6);
    int gy = std::clamp(static_cast<int>(std::llround(res_d[1])), 2, 6);
    int gz = std::clamp(static_cast<int>(std::llround(res_d[2])), 2, 4);

    JVal vectors = JVal::make_arr();
    double max_mag = 0.0;
    for (int iz = 0; iz < gz; ++iz) {
        double pz = bmin[2] + ((iz + 0.5) / static_cast<double>(gz)) * (bmax[2] - bmin[2]);
        for (int iy = 0; iy < gy; ++iy) {
            double py = bmin[1] + ((iy + 0.5) / static_cast<double>(gy)) * (bmax[1] - bmin[1]);
            for (int ix = 0; ix < gx; ++ix) {
                double px = bmin[0] + ((ix + 0.5) / static_cast<double>(gx)) * (bmax[0] - bmin[0]);
                double vel[3];
                sample_vector_field(fmode, px, py, pz, bmin, bmax, intensity, freq, vel);
                double mag = std::sqrt(vel[0] * vel[0] + vel[1] * vel[1] + vel[2] * vel[2]);
                if (mag > max_mag) max_mag = mag;
                double dir[3] = { 0.0, 0.0, 1.0 };
                if (mag > 1e-6) {
                    dir[0] = vel[0] / mag;
                    dir[1] = vel[1] / mag;
                    dir[2] = vel[2] / mag;
                }
                double pos[3] = { px, py, pz };
                JVal vo = JVal::make_obj();
                vo.set("pos", make_double_arr(pos, 3));
                vo.set("vel", make_double_arr(vel, 3));
                vo.set("dir", make_double_arr(dir, 3));
                vo.set("mag", JVal::make_num(mag));
                vectors.push(std::move(vo));
            }
        }
    }

    /* 2. Deterministic 3D particle cloud snapshot integrated through the vector field */
    const JVal *ps = doc.get("particle_system");
    int pcount = std::clamp(static_cast<int>(ps ? ps->int_or("count", 64) : 64), 8, 128);
    double plife = std::max(0.2, ps ? ps->num_or("lifetime_s", 1.5) : 1.5);
    double pspeed = ps ? ps->num_or("speed", 72.0) : 72.0;
    double pgrav = ps ? ps->num_or("gravity", 0.0) : 0.0;
    double psize0 = std::max(0.5, ps ? ps->num_or("size_start", 8.0) : 8.0);
    double psize1 = std::max(0.2, ps ? ps->num_or("size_end", 2.5) : 2.5);
    double col_def[4] = { 1.0, 0.42, 0.14, 0.95 };
    double base_col[4];
    parse_double_arr(ps ? ps->get("color") : nullptr, base_col, 4, col_def);

    JVal particles = JVal::make_arr();
    for (int i = 0; i < pcount; ++i) {
        /* Golden-angle spherical Fibonacci seed direction + staggered normalized age */
        double age_norm = (static_cast<double>(i) + 0.5) / static_cast<double>(pcount);
        double phi = kPi * (3.0 - std::sqrt(5.0)) * static_cast<double>(i);
        double z_u = 1.0 - (2.0 * static_cast<double>(i) + 1.0) / static_cast<double>(pcount);
        double r_xy = std::sqrt(std::max(0.0, 1.0 - z_u * z_u));

        double pos[3] = {
            std::cos(phi) * r_xy * 12.0,
            std::sin(phi) * r_xy * 12.0,
            8.0 + std::fabs(z_u) * 10.0
        };
        double vel[3] = {
            std::cos(phi) * r_xy * pspeed,
            std::sin(phi) * r_xy * pspeed,
            (0.35 + 0.65 * std::fabs(z_u)) * pspeed
        };

        const int sim_steps = 10;
        double dt = (age_norm * plife) / static_cast<double>(sim_steps);
        for (int st = 0; st < sim_steps; ++st) {
            double fvel[3];
            sample_vector_field(fmode, pos[0], pos[1], pos[2], bmin, bmax, intensity, freq, fvel);
            vel[0] = vel[0] * 0.82 + fvel[0] * 0.38;
            vel[1] = vel[1] * 0.82 + fvel[1] * 0.38;
            vel[2] = vel[2] * 0.82 + fvel[2] * 0.38 - pgrav * dt;
            pos[0] += vel[0] * dt;
            pos[1] += vel[1] * dt;
            pos[2] += vel[2] * dt;
        }

        double sz = psize0 * (1.0 - age_norm) + psize1 * age_norm;
        double alpha = base_col[3] * ((age_norm < 0.15) ? (age_norm / 0.15) : (1.0 - (age_norm - 0.15) / 0.85));
        double rgba[4] = { base_col[0], base_col[1], base_col[2], std::clamp(alpha, 0.05, 1.0) };

        JVal po = JVal::make_obj();
        po.set("id", JVal::make_int(i));
        po.set("pos", make_double_arr(pos, 3));
        po.set("vel", make_double_arr(vel, 3));
        po.set("size", JVal::make_num(sz));
        po.set("age_norm", JVal::make_num(age_norm));
        po.set("rgba", make_double_arr(rgba, 4));
        particles.push(std::move(po));
    }

    /* 3. Deterministic 3D Ribbon Trail Vertices (4 emitter streamers integrated along field streamlines) */
    JVal ribbons = JVal::make_arr();
    for (int ri = 0; ri < 4; ++ri) {
        double ang = (2.0 * kPi * static_cast<double>(ri)) / 4.0;
        double pos[3] = { std::cos(ang) * 20.0, std::sin(ang) * 20.0, 12.0 };
        double vel[3] = { std::cos(ang) * pspeed * 0.6, std::sin(ang) * pspeed * 0.6, pspeed * 0.5 };
        JVal pts = JVal::make_arr();
        pts.push(make_double_arr(pos, 3));
        double dt = (plife * 0.75) / 16.0;
        for (int s = 0; s < 16; ++s) {
            double fvel[3];
            sample_vector_field(fmode, pos[0], pos[1], pos[2], bmin, bmax, intensity, freq, fvel);
            vel[0] = vel[0] * 0.75 + fvel[0] * 0.45;
            vel[1] = vel[1] * 0.75 + fvel[1] * 0.45;
            vel[2] = vel[2] * 0.75 + fvel[2] * 0.45 - pgrav * dt;
            pos[0] += vel[0] * dt;
            pos[1] += vel[1] * dt;
            pos[2] += vel[2] * dt;
            pts.push(make_double_arr(pos, 3));
        }
        JVal rb = JVal::make_obj();
        rb.set("id", JVal::make_str("ribbon_" + std::to_string(ri)));
        rb.set("width", JVal::make_num(6.0));
        rb.set("rgba", make_double_arr(base_col, 4));
        rb.set("points", std::move(pts));
        ribbons.push(std::move(rb));
    }

    /* 4. HDR color2 curve preview */
    JVal hdr_curve = JVal::make_arr();
    double peak_hdr = 0.0;
    const JVal *stages = doc.get("stages");
    if (stages && stages->is_arr()) {
        for (const auto &st : stages->arr) {
            if (to_lower_ascii(st.str_or("type", "")) == "fx_renderparm") {
                const JVal *kfs = st.get("keyframes");
                if (kfs && kfs->is_arr()) {
                    for (const auto &kf : kfs->arr) {
                        double c2_def[4] = { 4.0, 1.8, 0.5, 1.0 };
                        double c2[4];
                        parse_double_arr(kf.get("color2"), c2, 4, c2_def);
                        peak_hdr = std::max({ peak_hdr, c2[0], c2[1], c2[2] });
                        JVal ko = JVal::make_obj();
                        ko.set("t_s", JVal::make_num(kf.num_or("time", 0.0)));
                        ko.set("duration_s", JVal::make_num(kf.num_or("duration", 0.25)));
                        ko.set("color2", make_double_arr(c2, 4));
                        hdr_curve.push(std::move(ko));
                    }
                }
            }
        }
    }

    JVal res = JVal::make_obj();
    res.set("ok", JVal::make_bool(true));
    res.set("domain", JVal::make_cstr("fx"));
    res.set("name", JVal::make_str(slug));
    res.set("field_mode", JVal::make_str(fmode));
    res.set("max_field_magnitude", JVal::make_num(max_mag));
    res.set("peak_hdr_color2", JVal::make_num(peak_hdr));
    res.set("particles", std::move(particles));
    res.set("ribbons", std::move(ribbons));
    res.set("vectors", std::move(vectors));
    res.set("hdr_color2_curve", std::move(hdr_curve));
    return res;
}

std::string build_fga_ascii_text(const JVal &doc)
{
    const JVal *vf = doc.get("vector_field");
    std::string fmode = normalize_field_mode(vf ? vf->str_or("mode", "vortex") : "vortex");
    double res_def[3] = { 8.0, 8.0, 6.0 };
    double bmin_def[3] = { -128.0, -128.0, -32.0 };
    double bmax_def[3] = {  128.0,  128.0, 192.0 };
    double res_d[3], bmin[3], bmax[3];
    parse_double_arr(vf ? vf->get("resolution") : nullptr, res_d, 3, res_def);
    parse_double_arr(vf ? vf->get("bounds_min") : nullptr, bmin, 3, bmin_def);
    parse_double_arr(vf ? vf->get("bounds_max") : nullptr, bmax, 3, bmax_def);
    for (int a = 0; a < 3; ++a) {
        if (!(bmax[a] > bmin[a])) bmax[a] = bmin[a] + 128.0;
    }
    int rx = std::clamp(static_cast<int>(std::llround(res_d[0])), 2, 64);
    int ry = std::clamp(static_cast<int>(std::llround(res_d[1])), 2, 64);
    int rz = std::clamp(static_cast<int>(std::llround(res_d[2])), 2, 64);
    double intensity = vf ? vf->num_or("intensity", 145.0) : 145.0;
    double freq = vf ? vf->num_or("frequency", 1.35) : 1.35;

    std::string csv;
    csv.reserve(128u + static_cast<size_t>(rx * ry * rz) * 36u);
    char hdr[256];
    std::snprintf(hdr, sizeof(hdr),
                  "%d,%d,%d,\n%.6f,%.6f,%.6f,\n%.6f,%.6f,%.6f,\n",
                  rx, ry, rz,
                  bmin[0], bmin[1], bmin[2],
                  bmax[0], bmax[1], bmax[2]);
    csv += hdr;

    for (int iz = 0; iz < rz; ++iz) {
        double pz = bmin[2] + ((iz + 0.5) / static_cast<double>(rz)) * (bmax[2] - bmin[2]);
        for (int iy = 0; iy < ry; ++iy) {
            double py = bmin[1] + ((iy + 0.5) / static_cast<double>(ry)) * (bmax[1] - bmin[1]);
            for (int ix = 0; ix < rx; ++ix) {
                double px = bmin[0] + ((ix + 0.5) / static_cast<double>(rx)) * (bmax[0] - bmin[0]);
                double vel[3];
                sample_vector_field(fmode, px, py, pz, bmin, bmax, intensity, freq, vel);
                char row[128];
                std::snprintf(row, sizeof(row), "%.6f,%.6f,%.6f,\n", vel[0], vel[1], vel[2]);
                csv += row;
            }
        }
    }
    return csv;
}

std::string build_particle_decl_text(const JVal &doc, const std::string &fga_rel)
{
    const JVal *ps = doc.get("particle_system");
    const JVal *vf = doc.get("vector_field");
    std::string mtr = escape_decl_str(ps ? ps->str_or("material", "textures/particles/ember_01") : "textures/particles/ember_01");
    int count = std::clamp(static_cast<int>(ps ? ps->int_or("count", 64) : 64), 1, 2048);
    double life = std::max(0.1, ps ? ps->num_or("lifetime_s", 1.5) : 1.5);
    double speed = ps ? ps->num_or("speed", 72.0) : 72.0;
    double grav = ps ? ps->num_or("gravity", 0.0) : 0.0;
    double size0 = std::max(0.2, ps ? ps->num_or("size_start", 8.0) : 8.0);
    double size1 = std::max(0.1, ps ? ps->num_or("size_end", 2.5) : 2.5);
    double tightness = std::max(0.05, vf ? vf->num_or("tightness", 0.68) : 0.68);
    double col_def[4] = { 1.0, 0.45, 0.15, 1.0 };
    double col[4];
    parse_double_arr(ps ? ps->get("color") : nullptr, col, 4, col_def);

    double reach = std::fabs(speed) * life + std::fabs(grav) * life * life + std::max(size0, size1) + 96.0;
    double max_dur_ms = life * 2000.0;

    char buf[4096];
    std::snprintf(buf, sizeof(buf),
        "{\n"
        "\t// doomforge_vectorfield_fga: %s\n"
        "\tedit = {\n"
        "\t\tstages = {\n"
        "\t\t\tnum = 1;\n"
        "\t\t\titem[0] = {\n"
        "\t\t\t\tbounds = {\n"
        "\t\t\t\t\tb = {\n"
        "\t\t\t\t\t\tb[0] = { x = %.4f; y = %.4f; z = %.4f; }\n"
        "\t\t\t\t\t\tb[1] = { x = %.4f; y = %.4f; z = %.4f; }\n"
        "\t\t\t\t\t}\n"
        "\t\t\t\t}\n"
        "\t\t\t\tstageName = \"particles\";\n"
        "\t\t\t\tsystemProperties = {\n"
        "\t\t\t\t\tmaterial = \"%s\";\n"
        "\t\t\t\t\ttotalParticles = %d;\n"
        "\t\t\t\t\tcycles = 1;\n"
        "\t\t\t\t\tparticleLife = { val0 = %.4f; val1 = %.4f; }\n"
        "\t\t\t\t\tspawnBunching = 1;\n"
        "\t\t\t\t}\n"
        "\t\t\t\tdirection = { type = \"PDIR_OUTWARD\"; }\n"
        "\t\t\t\tspeed = {\n"
        "\t\t\t\t\tspeed = {\n"
        "\t\t\t\t\t\tspeed[0] = { val0 = %.4f; val1 = %.4f; }\n"
        "\t\t\t\t\t\tspeed[1] = { val0 = %.4f; val1 = %.4f; }\n"
        "\t\t\t\t\t\tspeed[2] = { val0 = %.4f; val1 = %.4f; }\n"
        "\t\t\t\t\t}\n"
        "\t\t\t\t}\n"
        "\t\t\t\tcolorAttributes = {\n"
        "\t\t\t\t\tbaseColor = {\n"
        "\t\t\t\t\t\tbaseColor[0] = { val0 = %.4f; val1 = %.4f; calcType = \"PARTICLE_CALC_GENERIC\"; }\n"
        "\t\t\t\t\t\tbaseColor[1] = { val0 = %.4f; val1 = %.4f; calcType = \"PARTICLE_CALC_GENERIC\"; }\n"
        "\t\t\t\t\t\tbaseColor[2] = { val0 = %.4f; val1 = %.4f; calcType = \"PARTICLE_CALC_GENERIC\"; }\n"
        "\t\t\t\t\t\tbaseColor[3] = { val0 = %.4f; val1 = %.4f; calcType = \"PARTICLE_CALC_GENERIC\"; }\n"
        "\t\t\t\t\t}\n"
        "\t\t\t\t\tfadeInFraction = 0.1000;\n"
        "\t\t\t\t\tfadeOutFraction = 0.2500;\n"
        "\t\t\t\t}\n"
        "\t\t\t\tsize = {\n"
        "\t\t\t\t\tsize = {\n"
        "\t\t\t\t\t\tsize[0] = { val0 = %.4f; val1 = %.4f; calcType = \"PARTICLE_CALC_PARAMETRIC_EVAL\"; }\n"
        "\t\t\t\t\t}\n"
        "\t\t\t\t}\n"
        "\t\t\t\tvectorFieldGPU = {\n"
        "\t\t\t\t\trepeat = true;\n"
        "\t\t\t\t\ttightness = %.4f;\n"
        "\t\t\t\t}\n"
        "\t\t\t\taccelerationGPU = {\n"
        "\t\t\t\t\tacceleration = { x = 0.0000; y = 0.0000; z = %.4f; }\n"
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t\tbounds = {\n"
        "\t\t\tb = {\n"
        "\t\t\t\tb[0] = { x = %.4f; y = %.4f; z = %.4f; }\n"
        "\t\t\t\tb[1] = { x = %.4f; y = %.4f; z = %.4f; }\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t\tmaxSystemDuration = %.2f;\n"
        "\t}\n"
        "}\n",
        fga_rel.c_str(),
        -reach, -reach, -reach, reach, reach, reach,
        mtr.c_str(), count, life, life,
        speed, speed, speed, speed, speed, speed,
        col[0], col[0], col[1], col[1], col[2], col[2], col[3], col[3],
        size0, size1, tightness, -grav,
        -reach, -reach, -reach, reach, reach, reach,
        max_dur_ms);
    return std::string(buf);
}

std::string build_effects_decl_text(const std::string &slug, const std::string &salt,
                                    const JVal &doc, const std::string &fga_rel)
{
    std::vector<std::string> items;
    bool has_color2 = false;

    auto emit_cond_blocks = [](std::ostringstream &s) {
        s << "\t\t\t\tstartCondition = {\n\t\t\t\t\tnum = 1;\n\t\t\t\t\titem[0] = \"FX_NONE\";\n\t\t\t\t}\n"
          << "\t\t\t\tstopCondition = {\n\t\t\t\t\tnum = 1;\n\t\t\t\t\titem[0] = \"FX_NONE\";\n\t\t\t\t}\n";
    };

    const JVal *stages = doc.get("stages");
    if (stages && stages->is_arr()) {
        for (size_t si = 0; si < stages->arr.size(); ++si) {
            const JVal &st = stages->arr[si];
            std::string stype = to_lower_ascii(st.str_or("type", ""));
            std::string sname = escape_decl_str(st.str_or("name", ("stage_" + std::to_string(si)).c_str()));

            if (stype == "fx_particle") {
                std::ostringstream b;
                b << "\t\t\t\tname = \"" << sname << "\";\n"
                  << "\t\t\t\ttype = \"FX_PARTICLE\";\n"
                  << "\t\t\t\tduration = " << std::max(0.1, st.num_or("duration", 1.5)) << ";\n";
                emit_cond_blocks(b);
                b << "\t\t\t\tparticleParms = {\n"
                  << "\t\t\t\t\tdeclPrt = \"mods/" << salt << "/" << slug << "\";\n"
                  << "\t\t\t\t}\n";
                items.push_back(b.str());
            } else if (stype == "fx_ribbon") {
                std::string rib = escape_decl_str(st.str_or("ribbon", "ribbons/plasma_trail"));
                std::ostringstream b;
                b << "\t\t\t\tname = \"" << sname << "\";\n"
                  << "\t\t\t\ttype = \"FX_RIBBON\";\n"
                  << "\t\t\t\tduration = " << std::max(0.1, st.num_or("duration", 0.9)) << ";\n";
                emit_cond_blocks(b);
                b << "\t\t\t\tribbonParms = {\n"
                  << "\t\t\t\t\tdeclRibbon = \"" << rib << "\";\n"
                  << "\t\t\t\t}\n";
                items.push_back(b.str());
            } else if (stype == "fx_light") {
                double cdef[4] = { 1.0, 0.5, 0.2, 1.0 };
                double rdef[3] = { 240.0, 240.0, 240.0 };
                double col[4], rad[3];
                parse_double_arr(st.get("color"), col, 4, cdef);
                parse_double_arr(st.get("radius"), rad, 3, rdef);
                char lbuf[1024];
                std::snprintf(lbuf, sizeof(lbuf),
                    "\t\t\t\tname = \"%s\";\n"
                    "\t\t\t\ttype = \"FX_LIGHT\";\n"
                    "\t\t\t\tduration = %.4f;\n"
                    "\t\t\t\tcolor = { x = %.6f; y = %.6f; z = %.6f; w = %.6f; }\n"
                    "\t\t\t\tstartCondition = { num = 1; item[0] = \"FX_NONE\"; }\n"
                    "\t\t\t\tstopCondition = { num = 1; item[0] = \"FX_NONE\"; }\n"
                    "\t\t\t\tlightParms = {\n"
                    "\t\t\t\t\tintensity = %.4f;\n"
                    "\t\t\t\t\tradius = { x = %.4f; y = %.4f; z = %.4f; }\n"
                    "\t\t\t\t}\n",
                    sname.c_str(), std::max(0.1, st.num_or("duration", 0.65)),
                    col[0], col[1], col[2], col[3],
                    std::max(0.1, st.num_or("intensity", 4.5)),
                    std::max(16.0, rad[0]), std::max(16.0, rad[1]), std::max(16.0, rad[2]));
                items.push_back(lbuf);
            } else if (stype == "fx_decal") {
                std::string dmat = escape_decl_str(st.str_or("material", "textures/decals/scorch/scorch_01"));
                double dsz = std::max(4.0, st.num_or("size", 64.0));
                double ddur = std::max(1.0, st.num_or("duration", 12.0)); /* strictly > 0 for L2_FX_DECAL_ZERO_DURATION */
                char dbuf[1024];
                std::snprintf(dbuf, sizeof(dbuf),
                    "\t\t\t\tname = \"%s\";\n"
                    "\t\t\t\ttype = \"FX_DECAL\";\n"
                    "\t\t\t\tduration = %.4f;\n"
                    "\t\t\t\tsize = %.4f;\n"
                    "\t\t\t\tstartCondition = { num = 1; item[0] = \"FX_NONE\"; }\n"
                    "\t\t\t\tstopCondition = { num = 1; item[0] = \"FX_NONE\"; }\n"
                    "\t\t\t\tdecalParms = {\n"
                    "\t\t\t\t\tmaterial = \"%s\";\n"
                    "\t\t\t\t\tdepth = 24.0000;\n"
                    "\t\t\t\t}\n",
                    sname.c_str(), ddur, dsz, dmat.c_str());
                items.push_back(dbuf);
            } else if (stype == "fx_sound") {
                std::string snd = escape_decl_str(st.str_or("sound", "play_explosion_medium"));
                char sbuf[768];
                std::snprintf(sbuf, sizeof(sbuf),
                    "\t\t\t\tname = \"%s\";\n"
                    "\t\t\t\ttype = \"FX_SOUND\";\n"
                    "\t\t\t\tstartCondition = { num = 1; item[0] = \"FX_NONE\"; }\n"
                    "\t\t\t\tstopCondition = { num = 1; item[0] = \"FX_NONE\"; }\n"
                    "\t\t\t\tsoundParms = {\n"
                    "\t\t\t\t\tsound = \"%s\";\n"
                    "\t\t\t\t}\n",
                    sname.c_str(), snd.c_str());
                items.push_back(sbuf);
            } else if (stype == "fx_renderparm") {
                std::string parm = escape_decl_str(st.str_or("parm", "color2"));
                const JVal *kfs = st.get("keyframes");
                if (kfs && kfs->is_arr() && !kfs->arr.empty()) {
                    for (size_t ki = 0; ki < kfs->arr.size(); ++ki) {
                        const JVal &kf = kfs->arr[ki];
                        double c2_def[4] = { 6.0, 2.2, 0.7, 1.0 };
                        double c2[4];
                        parse_double_arr(kf.get("color2"), c2, 4, c2_def);
                        if (std::max({ c2[0], c2[1], c2[2] }) <= 0.01) {
                            c2[0] = 4.0; c2[1] = 1.5; c2[2] = 0.5;
                        }
                        has_color2 = true;
                        char rbuf[1024];
                        std::snprintf(rbuf, sizeof(rbuf),
                            "\t\t\t\tname = \"%s_kf%zu\";\n"
                            "\t\t\t\ttype = \"FX_RENDERPARM\";\n"
                            "\t\t\t\tduration = %.4f;\n"
                            "\t\t\t\tdelay = { x = %.4f; y = %.4f; }\n"
                            "\t\t\t\tfadeInTime = %.4f;\n"
                            "\t\t\t\tfadeOutTime = %.4f;\n"
                            "\t\t\t\tcolor = { x = %.6f; y = %.6f; z = %.6f; w = %.6f; }\n"
                            "\t\t\t\tstartCondition = { num = 1; item[0] = \"FX_NONE\"; }\n"
                            "\t\t\t\tstopCondition = { num = 1; item[0] = \"FX_NONE\"; }\n"
                            "\t\t\t\trenderParmParms = {\n"
                            "\t\t\t\t\tdeclRenderParm = \"%s\";\n"
                            "\t\t\t\t}\n",
                            sname.c_str(), ki,
                            std::max(0.05, kf.num_or("duration", 0.25)),
                            std::max(0.0, kf.num_or("time", 0.0)),
                            std::max(0.0, kf.num_or("time", 0.0)),
                            std::max(0.0, kf.num_or("fade_in", 0.04)),
                            std::max(0.0, kf.num_or("fade_out", 0.12)),
                            c2[0], c2[1], c2[2], c2[3],
                            parm.c_str());
                        items.push_back(rbuf);
                    }
                }
            }
        }
    }

    if (!has_color2) {
        items.push_back(
            "\t\t\t\tname = \"hdr_color2_fallback\";\n"
            "\t\t\t\ttype = \"FX_RENDERPARM\";\n"
            "\t\t\t\tduration = 0.4000;\n"
            "\t\t\t\tcolor = { x = 5.000000; y = 2.000000; z = 0.600000; w = 1.000000; }\n"
            "\t\t\t\tstartCondition = { num = 1; item[0] = \"FX_NONE\"; }\n"
            "\t\t\t\tstopCondition = { num = 1; item[0] = \"FX_NONE\"; }\n"
            "\t\t\t\trenderParmParms = {\n"
            "\t\t\t\t\tdeclRenderParm = \"color2\";\n"
            "\t\t\t\t}\n");
    }

    std::ostringstream out;
    out << "{\n"
        << "\t// doomforge_vectorfield_fga: " << fga_rel << "\n"
        << "\tedit = {\n"
        << "\t\teditEvents = {\n"
        << "\t\t\tnum = " << items.size() << ";\n";
    for (size_t i = 0; i < items.size(); ++i) {
        out << "\t\t\titem[" << i << "] = {\n"
            << items[i]
            << "\t\t\t}\n";
    }
    out << "\t\t}\n"
        << "\t}\n"
        << "}\n";
    return out.str();
}

std::string build_fx_lua_script(const std::string &slug, const std::string &salt)
{
    char buf[1024];
    std::snprintf(buf, sizeof(buf),
        "api = 1\n"
        "-- Compiled by Doomforge Phase 7 FX, Particle, Ribbon & 3D Vector-Field Composer\n"
        "local FX_DECL = \"mods/%s/%s\"\n\n"
        "on.map_start(function()\n"
        "    if net and type(net.is_host) == \"function\" and net.is_host() then\n"
        "        net.set_var(\"fx_%s_ready\", true)\n"
        "    end\n"
        "end)\n\n"
        "return {\n"
        "    fx_decl = FX_DECL,\n"
        "}\n",
        salt.c_str(), slug.c_str(), slug.c_str());
    return std::string(buf);
}

} /* namespace */

int fx_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &slug,
                const char *template_id, char *out_sidecar_path, size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt;
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!build_fx_template_doc(slug, template_id ? template_id : "vortex_portal_fga", doc, diags)) {
        return 0;
    }

    std::string rel = ".studio/fx/" + slug + ".fx.json";
    if (!write_text_transactional(mod_dir, rel, json_stringify(doc, true), "composer.fx.init", diags)) {
        return 0;
    }
    std::string abs = join_win_path(mod_dir, rel);
    if (out_sidecar_path && out_cap > 0) {
        strncpy_s(out_sidecar_path, out_cap, abs.c_str(), _TRUNCATE);
    }
    return 1;
}

char *fx_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                      const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt;
    (void)mod_dir_opt;
    JVal doc;
    if (!doc_json_text || !doc_json_text[0]) {
        build_fx_template_doc("vortex_portal", "vortex_portal_fga", doc, diags);
    } else if (!json_parse(doc_json_text, doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_FX_BAD_JSON", "", 0,
                    "Invalid JSON passed to FX df_composer_preview_json.");
        return nullptr;
    }
    if (!doc.has("stages") && !doc.has("vector_field")) {
        std::string slug = sanitize_slug(doc.str_or("name", "vortex_portal"), "vortex_portal");
        JVal seeded;
        if (build_fx_template_doc(slug, doc.str_or("template", "vortex_portal_fga"), seeded, diags)) {
            for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
            doc = std::move(seeded);
        }
    }

    JVal prev = evaluate_fx_preview_dom(doc);
    return dup_cstr(json_stringify(prev, false));
}

int fx_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &sidecar_abs,
                   const std::string &sidecar_rel, const std::string &doc_txt,
                   df_composer_report_t *out_rep, df_diag_list_t *diags)
{
    (void)core_opt;
    (void)sidecar_abs;
    const double t0 = fx_now_ms();

    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!json_parse(doc_txt.c_str(), doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_FX_PARSE_FAILED", sidecar_rel.c_str(), 0,
                    "Could not parse .fx.json sidecar document.");
        return 0;
    }

    std::string slug = sanitize_slug(doc.str_or("name", "vortex_portal"), "vortex_portal");
    if (!doc.has("stages") && !doc.has("vector_field")) {
        JVal seeded;
        if (build_fx_template_doc(slug, doc.str_or("template", "vortex_portal_fga"), seeded, diags)) {
            for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
            doc = std::move(seeded);
        }
    }

    int files_written = 0;

    /* 1. Plain-ASCII F-805 3D Fluid Grid .fga vector field (inside .studio/ so top-level Rule-46 folders stay clean) */
    std::string fga_txt = build_fga_ascii_text(doc);
    std::string fga_rel = ".studio/sources/vectorfields/" + slug + ".fga";
    std::string fga_studio_rel = ".studio/fx/" + slug + ".fga";
    if (!write_text_transactional(mod_dir, fga_rel, fga_txt, "composer.fx.fga", diags)) {
        return 0;
    }
    if (!write_text_transactional(mod_dir, fga_studio_rel, fga_txt, "composer.fx.fga_copy", diags)) {
        return 0;
    }
    files_written += 2;

    /* 2. Companion particle system declaration: particles/<name>.decl (3-way CST merged) */
    std::string prt_rel = "particles/" + slug + ".decl";
    std::string prt_txt = build_particle_decl_text(doc, fga_rel);
    if (!write_cooked_decl_merged(mod_dir, prt_rel, prt_txt, "composer.fx.particle_decl", nullptr, diags)) {
        return 0;
    }
    ++files_written;

    /* 3. Co-op safe FX registration script: scripts/<name>_fx.lua (api = 1) */
    std::string lua_rel = "scripts/" + slug + "_fx.lua";
    std::string lua_txt = build_fx_lua_script(slug, salt);
    if (!write_text_transactional(mod_dir, lua_rel, lua_txt, "composer.fx.lua", diags)) {
        return 0;
    }
    ++files_written;

    /* 4. Primary multi-stage FX declaration: effects/<name>.decl (3-way CST merged LAST for Ctrl+Z!) */
    std::string fx_rel = "effects/" + slug + ".decl";
    std::string fx_txt = build_effects_decl_text(slug, salt, doc, fga_rel);
    if (!write_cooked_decl_merged(mod_dir, fx_rel, fx_txt, "composer.fx.effects_decl", nullptr, diags)) {
        return 0;
    }
    ++files_written;

    if (out_rep) {
        std::memset(out_rep, 0, sizeof(*out_rep));
        out_rep->ok = 1;
        strncpy_s(out_rep->domain, sizeof(out_rep->domain), "fx", _TRUNCATE);
        strncpy_s(out_rep->name, sizeof(out_rep->name), slug.c_str(), _TRUNCATE);
        strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->primary_out_path, sizeof(out_rep->primary_out_path), fx_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->script_out_path, sizeof(out_rep->script_out_path), lua_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->extra_out_path, sizeof(out_rep->extra_out_path), fga_rel.c_str(), _TRUNCATE);
        out_rep->files_written = files_written;
        out_rep->elapsed_ms = fx_now_ms() - t0;
    }
    return 1;
}

} /* namespace df_comp */
