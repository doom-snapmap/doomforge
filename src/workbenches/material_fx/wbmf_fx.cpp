/* wbmf_fx.cpp -- FX, Particle, Ribbon, 3D Vector-Field (.fga F-805) & Timeline Workbench.
 * Owned by p3-wb-material-fx. Pure 7-bit ASCII.
 */
#include "wbmf_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <map>
#include <sstream>

namespace wbmf {

namespace {

static const char *const kFxStageTypes[] = {
    "FX_PARTICLE",
    "FX_LIGHT",
    "FX_SOUND",
    "FX_MODEL",
    "FX_RIBBON",
    "FX_RENDERPARM",
    "FX_DECAL",
    "FX_FLARE",
    "FX_HURT_TRIGGER"
};

static const char *const kFgaPresets[] = {
    "vortex",
    "curl_turbulence",
    "radial_burst",
    "updraft_column",
    "directional_wind"
};

std::string normalize_fx_stage_type(const std::string &raw)
{
    std::string t = to_lower_ascii(trim_ascii(raw));
    if (t == "fx_particle" || t == "particle" || t == "particles") return "FX_PARTICLE";
    if (t == "fx_light" || t == "light") return "FX_LIGHT";
    if (t == "fx_sound" || t == "sound") return "FX_SOUND";
    if (t == "fx_model" || t == "model") return "FX_MODEL";
    if (t == "fx_ribbon" || t == "ribbon" || t == "trail") return "FX_RIBBON";
    if (t == "fx_renderparm" || t == "renderparm" || t == "render_parm" || t == "color2" || t == "glow")
        return "FX_RENDERPARM";
    if (t == "fx_decal" || t == "decal") return "FX_DECAL";
    if (t == "fx_flare" || t == "flare") return "FX_FLARE";
    if (t == "fx_hurt_trigger" || t == "hurt_trigger" || t == "hurttrigger") return "FX_HURT_TRIGGER";
    return "";
}

std::string normalize_fga_preset(const std::string &raw)
{
    std::string p = to_lower_ascii(trim_ascii(raw));
    if (p.empty() || p == "vortex" || p == "swirl") return "vortex";
    if (p == "curl_turbulence" || p == "curl" || p == "turbulence") return "curl_turbulence";
    if (p == "radial_burst" || p == "burst" || p == "explosion") return "radial_burst";
    if (p == "updraft_column" || p == "updraft" || p == "plume") return "updraft_column";
    if (p == "directional_wind" || p == "wind") return "directional_wind";
    return "";
}

void parse_vec_n(const JsonVal *v, double *out, int n, const double *defs)
{
    for (int i = 0; i < n; ++i) out[i] = defs ? defs[i] : 0.0;
    if (!v) return;
    if (v->kind == J_ARR) {
        for (int i = 0; i < n && static_cast<size_t>(i) < v->arr.size(); ++i) {
            if (v->arr[static_cast<size_t>(i)].kind == J_NUM && std::isfinite(v->arr[static_cast<size_t>(i)].nval)) {
                out[i] = v->arr[static_cast<size_t>(i)].nval;
            }
        }
    } else if (v->kind == J_OBJ) {
        static const char *const k1[4] = { "x", "y", "z", "w" };
        static const char *const k2[4] = { "r", "g", "b", "a" };
        for (int i = 0; i < n && i < 4; ++i) {
            if (v->has(k1[i])) out[i] = v->num(k1[i], out[i]);
            else if (v->has(k2[i])) out[i] = v->num(k2[i], out[i]);
        }
    } else if (v->kind == J_NUM && std::isfinite(v->nval)) {
        for (int i = 0; i < n; ++i) out[i] = v->nval;
    }
}

JsonVal vec_to_json_arr(const double *v, int n)
{
    JsonVal a = JsonVal::make_arr();
    for (int i = 0; i < n; ++i) a.push(JsonVal::make_num(v[i]));
    return a;
}

/* -------------------------------------------------------------------------
 * F-805 3D Fluid Grid ASCII CSV (.fga) Generator & Validator
 * Header:
 *   res_x,res_y,res_z,
 *   min_x,min_y,min_z,
 *   max_x,max_y,max_z,
 * Body:
 *   res_x * res_y * res_z lines of vx,vy,vz, (Z outer, Y middle, X inner)
 * ------------------------------------------------------------------------- */

struct FgaParsedInfo {
    int res[3] = { 0, 0, 0 };
    double bmin[3] = { 0.0, 0.0, 0.0 };
    double bmax[3] = { 0.0, 0.0, 0.0 };
    size_t vector_count = 0;
    double min_mag = 0.0;
    double max_mag = 0.0;
    double avg_mag = 0.0;
    double sample_first[3] = { 0.0, 0.0, 0.0 };
    double sample_center[3] = { 0.0, 0.0, 0.0 };
};

bool parse_csv_3floats_line(const std::string &line, double out[3])
{
    const char *p = line.c_str();
    for (int k = 0; k < 3; ++k) {
        while (*p && (std::isspace(static_cast<unsigned char>(*p)) || *p == ',')) ++p;
        if (!*p) return false;
        char *ep = nullptr;
        double v = std::strtod(p, &ep);
        if (!ep || ep == p || !std::isfinite(v)) return false;
        out[k] = v;
        p = ep;
        while (*p && std::isspace(static_cast<unsigned char>(*p))) ++p;
        if (k < 2) {
            if (*p != ',') return false;
            ++p;
        }
    }
    return true;
}

bool parse_vectorfield_fga_text(const std::string &txt, FgaParsedInfo &out, std::string &err)
{
    out = FgaParsedInfo{};
    std::vector<std::string> lines;
    size_t pos = 0;
    while (pos < txt.size()) {
        size_t eol = txt.find('\n', pos);
        std::string ln = (eol == std::string::npos) ? txt.substr(pos) : txt.substr(pos, eol - pos);
        pos = (eol == std::string::npos) ? txt.size() : (eol + 1);
        std::string t = trim_ascii(ln);
        if (!t.empty() && t[0] != '#') lines.push_back(t);
    }
    if (lines.size() < 4) {
        err = ".fga file has fewer than 4 non-empty lines (missing F-805 3-line header + vectors).";
        return false;
    }

    double h_res[3];
    if (!parse_csv_3floats_line(lines[0], h_res)) {
        err = "Malformed .fga line 1 (expected res_x,res_y,res_z,).";
        return false;
    }
    for (int k = 0; k < 3; ++k) {
        int r = static_cast<int>(std::llround(h_res[k]));
        if (std::fabs(h_res[k] - static_cast<double>(r)) > 1e-6 || r < 1 || r > 256) {
            err = "Invalid .fga grid resolution on line 1 (must be integers in 1..256).";
            return false;
        }
        out.res[k] = r;
    }
    if (!parse_csv_3floats_line(lines[1], out.bmin)) {
        err = "Malformed .fga line 2 (expected min_x,min_y,min_z,).";
        return false;
    }
    if (!parse_csv_3floats_line(lines[2], out.bmax)) {
        err = "Malformed .fga line 3 (expected max_x,max_y,max_z,).";
        return false;
    }
    for (int k = 0; k < 3; ++k) {
        if (!(out.bmax[k] > out.bmin[k])) {
            err = ".fga bounds max must be strictly greater than bounds min on all axes.";
            return false;
        }
    }

    size_t expected = static_cast<size_t>(out.res[0]) *
                      static_cast<size_t>(out.res[1]) *
                      static_cast<size_t>(out.res[2]);
    if (lines.size() != 3u + expected) {
        err = ".fga vector line count mismatch: expected " + std::to_string(expected) +
              " vectors after 3-line header, found " + std::to_string(lines.size() - 3u) + ".";
        return false;
    }

    out.vector_count = expected;
    out.min_mag = std::numeric_limits<double>::infinity();
    out.max_mag = 0.0;
    double sum_mag = 0.0;
    size_t center_idx = (static_cast<size_t>(out.res[2] / 2) * static_cast<size_t>(out.res[1]) +
                         static_cast<size_t>(out.res[1] / 2)) * static_cast<size_t>(out.res[0]) +
                        static_cast<size_t>(out.res[0] / 2);

    for (size_t vi = 0; vi < expected; ++vi) {
        double v[3];
        if (!parse_csv_3floats_line(lines[3u + vi], v)) {
            err = "Malformed .fga vector on line " + std::to_string(4u + vi) + ".";
            return false;
        }
        double mag = std::sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
        if (mag < out.min_mag) out.min_mag = mag;
        if (mag > out.max_mag) out.max_mag = mag;
        sum_mag += mag;
        if (vi == 0) {
            out.sample_first[0] = v[0];
            out.sample_first[1] = v[1];
            out.sample_first[2] = v[2];
        }
        if (vi == center_idx) {
            out.sample_center[0] = v[0];
            out.sample_center[1] = v[1];
            out.sample_center[2] = v[2];
        }
    }
    if (!std::isfinite(out.min_mag)) out.min_mag = 0.0;
    out.avg_mag = expected ? (sum_mag / static_cast<double>(expected)) : 0.0;
    return true;
}

/* Analytic multi-octave vector potential Psi(x,y,z) for divergence-free curl_turbulence. */
void eval_curl_potential(double nx, double ny, double nz, double freq, double seed, double psi[3])
{
    const double pi2 = 6.283185307179586;
    double fx = nx * freq * pi2 + seed * 1.37;
    double fy = ny * freq * pi2 + seed * 2.91;
    double fz = nz * freq * pi2 + seed * 4.13;

    psi[0] = std::sin(fy) * std::cos(fz) + 0.5 * std::cos(2.0 * fz + 0.7) * std::sin(2.0 * fx);
    psi[1] = std::sin(fz) * std::cos(fx) + 0.5 * std::cos(2.0 * fx + 1.3) * std::sin(2.0 * fy);
    psi[2] = std::sin(fx) * std::cos(fy) + 0.5 * std::cos(2.0 * fy + 2.1) * std::sin(2.0 * fz);
}

void evaluate_fga_preset_vector(const std::string &preset,
                                double px, double py, double pz,
                                const double bmin[3], const double bmax[3],
                                double intensity, double frequency, double seed,
                                const double wind_dir[3],
                                double out_v[3])
{
    double cx = 0.5 * (bmin[0] + bmax[0]);
    double cy = 0.5 * (bmin[1] + bmax[1]);
    double cz = 0.5 * (bmin[2] + bmax[2]);
    double ext_x = std::max(0.5 * (bmax[0] - bmin[0]), 1e-4);
    double ext_y = std::max(0.5 * (bmax[1] - bmin[1]), 1e-4);
    double ext_z = std::max(0.5 * (bmax[2] - bmin[2]), 1e-4);

    /* Normalized coordinates in [-1, 1] */
    double nx = (px - cx) / ext_x;
    double ny = (py - cy) / ext_y;
    double nz = (pz - cz) / ext_z;

    if (preset == "vortex") {
        double r2 = nx * nx + ny * ny;
        double r = std::sqrt(r2);
        double inv = 1.0 / std::max(r, 0.15);
        double core = r / (r + 0.2);
        double tx = -ny * inv * core;
        double ty =  nx * inv * core;
        double pull_x = -0.22 * nx;
        double pull_y = -0.22 * ny;
        double lift_z = 0.35 * std::exp(-r2 * 1.2);
        out_v[0] = (tx + pull_x) * intensity;
        out_v[1] = (ty + pull_y) * intensity;
        out_v[2] = lift_z * intensity;
    } else if (preset == "curl_turbulence") {
        const double eps = 1e-3;
        double px_p[3], px_m[3], py_p[3], py_m[3], pz_p[3], pz_m[3];
        eval_curl_potential(nx + eps, ny, nz, frequency, seed, px_p);
        eval_curl_potential(nx - eps, ny, nz, frequency, seed, px_m);
        eval_curl_potential(nx, ny + eps, nz, frequency, seed, py_p);
        eval_curl_potential(nx, ny - eps, nz, frequency, seed, py_m);
        eval_curl_potential(nx, ny, nz + eps, frequency, seed, pz_p);
        eval_curl_potential(nx, ny, nz - eps, frequency, seed, pz_m);

        double dPsiz_dy = (py_p[2] - py_m[2]) / (2.0 * eps);
        double dPsiy_dz = (pz_p[1] - pz_m[1]) / (2.0 * eps);
        double dPsix_dz = (pz_p[0] - pz_m[0]) / (2.0 * eps);
        double dPsiz_dx = (px_p[2] - px_m[2]) / (2.0 * eps);
        double dPsiy_dx = (px_p[1] - px_m[1]) / (2.0 * eps);
        double dPsix_dy = (py_p[0] - py_m[0]) / (2.0 * eps);

        double cx_v = (dPsiz_dy - dPsiy_dz) * 0.16;
        double cy_v = (dPsix_dz - dPsiz_dx) * 0.16;
        double cz_v = (dPsiy_dx - dPsix_dy) * 0.16;
        out_v[0] = cx_v * intensity;
        out_v[1] = cy_v * intensity;
        out_v[2] = cz_v * intensity;
    } else if (preset == "radial_burst") {
        double dx = nx;
        double dy = ny;
        double dz = nz;
        double r = std::sqrt(dx * dx + dy * dy + dz * dz);
        if (r < 1e-5) {
            out_v[0] = 0.0;
            out_v[1] = 0.0;
            out_v[2] = intensity;
        } else {
            double falloff = 1.0 / (1.0 + 0.5 * r * r);
            out_v[0] = (dx / r) * falloff * intensity;
            out_v[1] = (dy / r) * falloff * intensity;
            out_v[2] = (dz / r) * falloff * intensity;
        }
    } else if (preset == "updraft_column") {
        double r2 = nx * nx + ny * ny;
        double plume = std::exp(-r2 * 2.0);
        /* Entrain inward near bottom (nz < 0), spread outward near top (nz > 0). */
        double radial_gain = 0.30 * nz * plume;
        out_v[0] = nx * radial_gain * intensity;
        out_v[1] = ny * radial_gain * intensity;
        out_v[2] = (0.25 + 0.85 * plume) * intensity;
    } else {
        /* directional_wind */
        double wx = wind_dir[0];
        double wy = wind_dir[1];
        double wz = wind_dir[2];
        double wlen = std::sqrt(wx * wx + wy * wy + wz * wz);
        if (wlen < 1e-6) { wx = 1.0; wy = 0.0; wz = 0.0; wlen = 1.0; }
        wx /= wlen; wy /= wlen; wz /= wlen;
        double gust = 1.0 + 0.20 * std::sin((nx * 1.7 + ny * 2.3 + nz * 3.1) * frequency * 3.14159265 + seed);
        out_v[0] = wx * gust * intensity;
        out_v[1] = wy * gust * intensity;
        out_v[2] = wz * gust * intensity;
    }
}

int handle_cook_vectorfield_fga(df_coedit_bus_t *bus, const std::string &mod_dir,
                                const JsonVal &params, char **out_result_json, df_diag_list_t *diags)
{
    std::string raw_name = params.str("name", "vortex_default");
    std::string name = sanitize_stem(raw_name);
    if (name.empty()) {
        return fail_response(diags, "DF_WBFX_FGA_BAD_NAME", "",
                             "cook_vectorfield_fga requires a valid 'name'.", out_result_json);
    }

    std::string preset = normalize_fga_preset(params.str("preset", "vortex"));
    if (preset.empty()) {
        return fail_response(diags, "DF_WBFX_FGA_BAD_PRESET", "",
                             "Unsupported .fga preset '" + params.str("preset", "") +
                             "'. Supported: vortex, curl_turbulence, radial_burst, updraft_column, directional_wind.",
                             out_result_json);
    }

    double res_d[3] = { 16.0, 16.0, 16.0 };
    parse_vec_n(params.find("resolution"), res_d, 3, res_d);
    if (params.has("res_x")) res_d[0] = params.num("res_x", res_d[0]);
    if (params.has("res_y")) res_d[1] = params.num("res_y", res_d[1]);
    if (params.has("res_z")) res_d[2] = params.num("res_z", res_d[2]);

    int rx = std::clamp(static_cast<int>(std::llround(res_d[0])), 1, 128);
    int ry = std::clamp(static_cast<int>(std::llround(res_d[1])), 1, 128);
    int rz = std::clamp(static_cast<int>(std::llround(res_d[2])), 1, 128);

    double bmin[3] = { -128.0, -128.0, -128.0 };
    double bmax[3] = {  128.0,  128.0,  128.0 };
    parse_vec_n(params.find("bounds_min"), bmin, 3, bmin);
    parse_vec_n(params.find("bounds_max"), bmax, 3, bmax);
    for (int k = 0; k < 3; ++k) {
        if (!(bmax[k] > bmin[k])) {
            return fail_response(diags, "DF_WBFX_FGA_BAD_BOUNDS", "",
                                 "cook_vectorfield_fga requires bounds_max > bounds_min on all 3 axes.",
                                 out_result_json);
        }
    }

    double intensity = params.num("intensity", 120.0);
    if (!std::isfinite(intensity) || std::fabs(intensity) < 1e-6) intensity = 120.0;
    double frequency = std::clamp(params.num("frequency", 1.0), 0.1, 16.0);
    double seed = params.num("seed", 0.0);
    double wind_dir[3] = { 1.0, 0.25, 0.05 };
    parse_vec_n(params.find("direction"), wind_dir, 3, wind_dir);

    std::string rel_path = trim_ascii(params.str("rel_path", ""));
    if (rel_path.empty()) {
        rel_path = ".studio/sources/vectorfields/" + name + ".fga";
    } else {
        rel_path = normalize_slashes(rel_path);
        if (!ends_with_ci(rel_path, ".fga")) rel_path += ".fga";
    }

    /* Emit F-805 ASCII CSV Fluid Grid:
     *   res_x,res_y,res_z,
     *   min_x,min_y,min_z,
     *   max_x,max_y,max_z,
     *   vx,vy,vz, (rz * ry * rx lines)
     */
    std::string out_csv;
    out_csv.reserve(128u + static_cast<size_t>(rx) * ry * rz * 36u);
    {
        char hdr[256];
        std::snprintf(hdr, sizeof(hdr),
                      "%d,%d,%d,\n%.6f,%.6f,%.6f,\n%.6f,%.6f,%.6f,\n",
                      rx, ry, rz,
                      bmin[0], bmin[1], bmin[2],
                      bmax[0], bmax[1], bmax[2]);
        out_csv += hdr;
    }

    for (int iz = 0; iz < rz; ++iz) {
        double uz = (iz + 0.5) / static_cast<double>(rz);
        double pz = bmin[2] + uz * (bmax[2] - bmin[2]);
        for (int iy = 0; iy < ry; ++iy) {
            double uy = (iy + 0.5) / static_cast<double>(ry);
            double py = bmin[1] + uy * (bmax[1] - bmin[1]);
            for (int ix = 0; ix < rx; ++ix) {
                double ux = (ix + 0.5) / static_cast<double>(rx);
                double px = bmin[0] + ux * (bmax[0] - bmin[0]);
                double v[3] = { 0.0, 0.0, 0.0 };
                evaluate_fga_preset_vector(preset, px, py, pz, bmin, bmax,
                                           intensity, frequency, seed, wind_dir, v);
                char line[128];
                std::snprintf(line, sizeof(line), "%.6f,%.6f,%.6f,\n", v[0], v[1], v[2]);
                out_csv += line;
            }
        }
    }

    FgaParsedInfo info;
    std::string perr;
    if (!parse_vectorfield_fga_text(out_csv, info, perr)) {
        return fail_response(diags, "DF_WBFX_FGA_VERIFY_FAILED", rel_path.c_str(),
                             "Internal F-805 .fga validation failed: " + perr, out_result_json);
    }

    if (!write_raw_transactional(bus, mod_dir, rel_path, out_csv.data(), out_csv.size(),
                                 "wb.fx", diags)) {
        return fail_response(diags, "DF_WBFX_FGA_WRITE_FAILED", rel_path.c_str(),
                             "Failed writing .fga vector field '" + rel_path + "'.", out_result_json);
    }

    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("name", JsonVal::make_str(name));
    res.set("preset", JsonVal::make_str(preset));
    res.set("rel_path", JsonVal::make_str(rel_path));
    double r_arr[3] = { static_cast<double>(info.res[0]), static_cast<double>(info.res[1]), static_cast<double>(info.res[2]) };
    res.set("resolution", vec_to_json_arr(r_arr, 3));
    res.set("bounds_min", vec_to_json_arr(info.bmin, 3));
    res.set("bounds_max", vec_to_json_arr(info.bmax, 3));
    res.set("vector_count", JsonVal::make_num(static_cast<double>(info.vector_count)));
    res.set("bytes", JsonVal::make_num(static_cast<double>(out_csv.size())));
    res.set("min_magnitude", JsonVal::make_num(info.min_mag));
    res.set("max_magnitude", JsonVal::make_num(info.max_mag));
    res.set("avg_magnitude", JsonVal::make_num(info.avg_mag));
    res.set("sample_center", vec_to_json_arr(info.sample_center, 3));
    return write_json_response(res, out_result_json);
}

int handle_inspect_vectorfield_fga(const std::string &mod_dir, const JsonVal &params,
                                   char **out_result_json, df_diag_list_t *diags)
{
    std::string rel = trim_ascii(params.str("rel_path", ""));
    if (rel.empty()) {
        std::string nm = sanitize_stem(params.str("name", ""));
        if (!nm.empty()) rel = ".studio/sources/vectorfields/" + nm + ".fga";
    }
    rel = normalize_slashes(rel);
    if (rel.empty()) {
        return fail_response(diags, "DF_WBFX_FGA_BAD_PATH", "",
                             "inspect_vectorfield_fga requires 'name' or 'rel_path'.", out_result_json);
    }
    std::string txt;
    if (!read_file_text(join_path(mod_dir, rel), txt)) {
        return fail_response(diags, "DF_WBFX_FGA_NOT_FOUND", rel.c_str(),
                             "Vector field file '" + rel + "' not found.", out_result_json);
    }
    FgaParsedInfo info;
    std::string perr;
    if (!parse_vectorfield_fga_text(txt, info, perr)) {
        return fail_response(diags, "DF_WBFX_FGA_PARSE_ERROR", rel.c_str(), perr, out_result_json);
    }
    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("rel_path", JsonVal::make_str(rel));
    double r_arr[3] = { static_cast<double>(info.res[0]), static_cast<double>(info.res[1]), static_cast<double>(info.res[2]) };
    res.set("resolution", vec_to_json_arr(r_arr, 3));
    res.set("bounds_min", vec_to_json_arr(info.bmin, 3));
    res.set("bounds_max", vec_to_json_arr(info.bmax, 3));
    res.set("vector_count", JsonVal::make_num(static_cast<double>(info.vector_count)));
    res.set("min_magnitude", JsonVal::make_num(info.min_mag));
    res.set("max_magnitude", JsonVal::make_num(info.max_mag));
    res.set("avg_magnitude", JsonVal::make_num(info.avg_mag));
    res.set("sample_first", vec_to_json_arr(info.sample_first, 3));
    res.set("sample_center", vec_to_json_arr(info.sample_center, 3));
    return write_json_response(res, out_result_json);
}

/* -------------------------------------------------------------------------
 * FX & Particle Decl Listing, Inspection, Recipe Persistence & Cooking
 * ------------------------------------------------------------------------- */

struct ParsedFxSummary {
    int stage_count = 0;
    std::vector<std::string> stage_types;
    bool has_color2_driver = false;
    double peak_color2[4] = { 0.0, 0.0, 0.0, 1.0 };
    std::string vectorfield_fga;
};

ParsedFxSummary summarize_fx_decl_text(const std::string &txt)
{
    ParsedFxSummary s;
    size_t pos = 0;
    bool in_color2_event = false;
    while (pos < txt.size()) {
        size_t eol = txt.find('\n', pos);
        std::string raw_ln = (eol == std::string::npos) ? txt.substr(pos) : txt.substr(pos, eol - pos);
        pos = (eol == std::string::npos) ? txt.size() : (eol + 1);

        size_t vf = raw_ln.find("doomforge_vectorfield_fga:");
        if (vf != std::string::npos) {
            s.vectorfield_fga = trim_ascii(raw_ln.substr(vf + std::strlen("doomforge_vectorfield_fga:")));
        }

        std::string ln = raw_ln;
        size_t cmt = ln.find("//");
        if (cmt != std::string::npos) ln.erase(cmt);
        ln = trim_ascii(ln);
        if (ln.empty()) continue;

        if (starts_with_ci(ln, "item[") && ln.find('{') != std::string::npos) {
            in_color2_event = false;
        }
        if (starts_with_ci(ln, "type") && ln.find("FX_") != std::string::npos) {
            size_t q1 = ln.find('"');
            size_t q2 = (q1 != std::string::npos) ? ln.find('"', q1 + 1) : std::string::npos;
            if (q1 != std::string::npos && q2 != std::string::npos) {
                std::string st = ln.substr(q1 + 1, q2 - (q1 + 1));
                s.stage_types.push_back(st);
                s.stage_count++;
            }
        }
        if (ln.find("declRenderParm") != std::string::npos &&
            to_lower_ascii(ln).find("color2") != std::string::npos) {
            s.has_color2_driver = true;
            in_color2_event = true;
        }
        if (in_color2_event) {
            /* Match x = <num>; y = <num>; z = <num>; inside color block */
            for (int c = 0; c < 4; ++c) {
                const char *ck = (c == 0) ? "x =" : (c == 1) ? "y =" : (c == 2) ? "z =" : "w =";
                if (starts_with_ci(ln, ck)) {
                    double val = std::atof(ln.c_str() + 3);
                    if (val > s.peak_color2[c]) s.peak_color2[c] = val;
                }
            }
        }
    }
    return s;
}

int handle_list_fx(const std::string &mod_dir, char **out_result_json)
{
    struct FxEntry {
        bool has_recipe = false;
        std::string recipe_rel;
        bool has_decl = false;
        std::string decl_rel;
        bool has_particle = false;
        std::string particle_rel;
    };
    std::map<std::string, FxEntry> catalog;

    std::vector<std::string> recipes;
    list_files_recursive(join_path(mod_dir, ".studio\\recipes\\fx"),
                         ".studio/recipes/fx", ".fx.json", recipes);
    for (const auto &r : recipes) {
        std::string stem = sanitize_stem(r);
        if (stem.empty()) continue;
        catalog[stem].has_recipe = true;
        catalog[stem].recipe_rel = r;
    }

    std::vector<std::string> effects_decls;
    list_files_recursive(join_path(mod_dir, "effects"), "effects", ".decl", effects_decls);
    for (const auto &d : effects_decls) {
        std::string stem = sanitize_stem(d);
        if (stem.empty()) continue;
        catalog[stem].has_decl = true;
        catalog[stem].decl_rel = d;
    }

    std::vector<std::string> legacy_fx_decls;
    list_files_recursive(join_path(mod_dir, "fx"), "fx", ".decl", legacy_fx_decls);
    for (const auto &d : legacy_fx_decls) {
        std::string stem = sanitize_stem(d);
        if (stem.empty() || catalog[stem].has_decl) continue;
        catalog[stem].has_decl = true;
        catalog[stem].decl_rel = d;
    }

    std::vector<std::string> particle_decls;
    list_files_recursive(join_path(mod_dir, "particles"), "particles", ".decl", particle_decls);
    for (const auto &p : particle_decls) {
        std::string stem = sanitize_stem(p);
        if (stem.empty()) continue;
        catalog[stem].has_particle = true;
        catalog[stem].particle_rel = p;
    }

    JsonVal fx_arr = JsonVal::make_arr();
    for (const auto &kv : catalog) {
        const std::string &name = kv.first;
        const FxEntry &e = kv.second;
        ParsedFxSummary sum;
        if (e.has_decl) {
            std::string txt;
            if (read_file_text(join_path(mod_dir, e.decl_rel), txt)) {
                sum = summarize_fx_decl_text(txt);
            }
        }
        JsonVal item = JsonVal::make_obj();
        item.set("name", JsonVal::make_str(name));
        item.set("has_recipe", JsonVal::make_bool(e.has_recipe));
        item.set("recipe_rel_path", JsonVal::make_str(e.has_recipe ? e.recipe_rel : (".studio/recipes/fx/" + name + ".fx.json")));
        item.set("has_decl", JsonVal::make_bool(e.has_decl));
        item.set("decl_rel_path", JsonVal::make_str(e.has_decl ? e.decl_rel : ("effects/" + name + ".decl")));
        item.set("has_particle_decl", JsonVal::make_bool(e.has_particle));
        item.set("particle_rel_path", JsonVal::make_str(e.has_particle ? e.particle_rel : ("particles/" + name + ".decl")));
        item.set("stage_count", JsonVal::make_num(sum.stage_count));
        item.set("has_color2_driver", JsonVal::make_bool(sum.has_color2_driver));
        JsonVal st_arr = JsonVal::make_arr();
        for (const auto &st : sum.stage_types) st_arr.push(JsonVal::make_str(st));
        item.set("stage_types", std::move(st_arr));
        fx_arr.push(std::move(item));
    }

    std::vector<std::string> fga_files;
    list_files_recursive(join_path(mod_dir, ".studio\\sources\\vectorfields"),
                         ".studio/sources/vectorfields", ".fga", fga_files);
    JsonVal fga_arr = JsonVal::make_arr();
    for (const auto &f : fga_files) {
        JsonVal fo = JsonVal::make_obj();
        fo.set("name", JsonVal::make_str(sanitize_stem(f)));
        fo.set("rel_path", JsonVal::make_str(f));
        fga_arr.push(std::move(fo));
    }

    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("salt", JsonVal::make_str(read_mod_salt(mod_dir)));
    JsonVal types = JsonVal::make_arr();
    for (const char *t : kFxStageTypes) types.push(JsonVal::make_str(t));
    res.set("supported_stage_types", std::move(types));
    JsonVal presets = JsonVal::make_arr();
    for (const char *p : kFgaPresets) presets.push(JsonVal::make_str(p));
    res.set("fga_presets", std::move(presets));
    res.set("count", JsonVal::make_num(static_cast<double>(fx_arr.arr.size())));
    res.set("fx", std::move(fx_arr));
    res.set("vectorfields", std::move(fga_arr));
    return write_json_response(res, out_result_json);
}

int handle_inspect_fx(const std::string &mod_dir, const JsonVal &params,
                      char **out_result_json, df_diag_list_t *diags)
{
    std::string name = sanitize_stem(params.str("name", params.str("rel_path", "")));
    if (name.empty()) {
        return fail_response(diags, "DF_WBFX_BAD_NAME", "",
                             "inspect_fx requires a valid 'name'.", out_result_json);
    }

    std::string recipe_rel = ".studio/recipes/fx/" + name + ".fx.json";
    std::string eff_rel = "effects/" + name + ".decl";
    std::string leg_rel = "fx/" + name + ".decl";
    std::string prt_rel = "particles/" + name + ".decl";

    bool has_recipe = file_exists(join_path(mod_dir, recipe_rel));
    std::string decl_rel = file_exists(join_path(mod_dir, eff_rel)) ? eff_rel :
                           (file_exists(join_path(mod_dir, leg_rel)) ? leg_rel : eff_rel);
    bool has_decl = file_exists(join_path(mod_dir, decl_rel));
    bool has_prt = file_exists(join_path(mod_dir, prt_rel));

    if (!has_recipe && !has_decl && !has_prt) {
        return fail_response(diags, "DF_WBFX_NOT_FOUND", decl_rel.c_str(),
                             "FX '" + name + "' not found in recipes, effects/, or particles/.",
                             out_result_json);
    }

    JsonVal recipe_obj = JsonVal::make_null();
    if (has_recipe) {
        std::string rtxt;
        if (read_file_text(join_path(mod_dir, recipe_rel), rtxt)) parse_json(rtxt, recipe_obj, nullptr);
    }

    std::string decl_txt, prt_txt;
    ParsedFxSummary sum;
    if (has_decl && read_file_text(join_path(mod_dir, decl_rel), decl_txt)) {
        sum = summarize_fx_decl_text(decl_txt);
    }
    if (has_prt) read_file_text(join_path(mod_dir, prt_rel), prt_txt);

    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("name", JsonVal::make_str(name));
    res.set("has_recipe", JsonVal::make_bool(has_recipe));
    res.set("recipe_rel_path", JsonVal::make_str(recipe_rel));
    res.set("recipe", std::move(recipe_obj));
    res.set("has_decl", JsonVal::make_bool(has_decl));
    res.set("decl_rel_path", JsonVal::make_str(decl_rel));
    res.set("decl_text", JsonVal::make_str(decl_txt));
    res.set("has_particle_decl", JsonVal::make_bool(has_prt));
    res.set("particle_rel_path", JsonVal::make_str(prt_rel));
    res.set("particle_decl_text", JsonVal::make_str(prt_txt));
    res.set("stage_count", JsonVal::make_num(sum.stage_count));
    res.set("has_color2_driver", JsonVal::make_bool(sum.has_color2_driver));
    res.set("peak_color2", vec_to_json_arr(sum.peak_color2, 4));
    JsonVal st_arr = JsonVal::make_arr();
    for (const auto &st : sum.stage_types) st_arr.push(JsonVal::make_str(st));
    res.set("stage_types", std::move(st_arr));
    return write_json_response(res, out_result_json);
}

JsonVal extract_fx_recipe_obj(const JsonVal &params)
{
    const JsonVal *sub = params.find("recipe");
    if (sub && sub->kind == J_OBJ) {
        JsonVal m = *sub;
        if (!m.has("name") && params.has("name")) m.set("name", JsonVal::make_str(params.str("name", "")));
        return m;
    }
    return params;
}

bool validate_fx_recipe(const JsonVal &in, JsonVal &out_norm, std::string &out_name, std::string &err)
{
    out_name = sanitize_stem(in.str("name", ""));
    if (out_name.empty()) {
        err = "FX recipe requires a non-empty 'name'.";
        return false;
    }
    const JsonVal *stages = in.find("stages");
    if (!stages) stages = in.find("events");
    if (!stages || stages->kind != J_ARR || stages->arr.empty()) {
        err = "FX recipe requires a non-empty 'stages' array.";
        return false;
    }
    for (size_t i = 0; i < stages->arr.size(); ++i) {
        const JsonVal &s = stages->arr[i];
        if (s.kind != J_OBJ) {
            err = "FX stage " + std::to_string(i) + " must be a JSON object.";
            return false;
        }
        std::string st = normalize_fx_stage_type(s.str("type", ""));
        if (st.empty()) {
            err = "Unsupported FX stage type '" + s.str("type", "") + "' at stage " + std::to_string(i) + ".";
            return false;
        }
    }
    out_norm = in;
    out_norm.set("schema_version", JsonVal::make_num(1));
    out_norm.set("name", JsonVal::make_str(out_name));
    if (!out_norm.has("stages") && stages) out_norm.set("stages", *stages);
    return true;
}

int handle_save_fx_recipe(df_coedit_bus_t *bus, const std::string &mod_dir,
                          const JsonVal &params, char **out_result_json, df_diag_list_t *diags)
{
    JsonVal raw = extract_fx_recipe_obj(params);
    JsonVal norm;
    std::string name, err;
    if (!validate_fx_recipe(raw, norm, name, err)) {
        return fail_response(diags, "DF_WBFX_INVALID_RECIPE", "", err, out_result_json);
    }

    std::string recipe_rel = ".studio/recipes/fx/" + name + ".fx.json";
    std::string text = serialize_json(norm, true, 0);
    if (!write_raw_transactional(bus, mod_dir, recipe_rel, text.data(), text.size(),
                                 "wb.fx", diags)) {
        return fail_response(diags, "DF_WBFX_SAVE_FAILED", recipe_rel.c_str(),
                             "Failed writing FX recipe '" + recipe_rel + "'.", out_result_json);
    }

    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("name", JsonVal::make_str(name));
    res.set("recipe_rel_path", JsonVal::make_str(recipe_rel));
    return write_json_response(res, out_result_json);
}

std::string resolve_mod_material_or_stock(const std::string &mod_dir,
                                          const std::string &salt,
                                          const std::string &raw_mtr,
                                          const std::string &stock_fallback)
{
    std::string m = trim_ascii(raw_mtr);
    if (m.empty()) return stock_fallback;
    if (starts_with_ci(m, "mods/")) return m;
    std::string stem = sanitize_stem(m);
    if (!stem.empty() && file_exists(join_path(mod_dir, "materials/" + stem + ".decl"))) {
        return "mods/" + salt + "/" + stem;
    }
    return m;
}

std::string build_particle_decl_text(const std::string &mod_dir,
                                     const std::string &salt,
                                     const JsonVal &pconf)
{
    std::string mtr = resolve_mod_material_or_stock(
        mod_dir, salt, pconf.str("material", ""), "textures/particles/ember_01");
    int count = std::clamp(pconf.integer("count", 32), 1, 4096);
    int cycles = std::max(pconf.integer("cycles", pconf.flag("looping", false) ? 0 : 1), 0);
    double life_min = std::max(pconf.num("life_min", pconf.num("lifetime", 1.2)), 0.05);
    double life_max = std::max(pconf.num("life_max", life_min), life_min);
    double speed = pconf.num("speed", 64.0);
    double gravity = pconf.num("gravity", 0.0);
    double drag = std::max(pconf.num("drag", 0.0), 0.0);
    double size0 = std::max(pconf.num("size_start", pconf.num("size", 6.0)), 0.1);
    double size1 = std::max(pconf.num("size_end", size0), 0.0);
    double col_defs[4] = { 1.0, 0.7, 0.3, 1.0 };
    double col[4];
    parse_vec_n(pconf.find("color"), col, 4, col_defs);
    std::string vf_fga = trim_ascii(pconf.str("vectorfield_fga", ""));
    double vf_tightness = std::max(pconf.num("vectorfield_tightness", drag > 0.0 ? drag : 0.65), 0.0);
    bool vf_repeat = pconf.flag("vectorfield_repeat", true);

    double reach = std::fabs(speed) * life_max + std::fabs(gravity) * life_max * life_max + std::max(size0, size1) + 64.0;
    double max_dur_ms = (life_max * 2.0) * 1000.0 * static_cast<double>(cycles ? cycles : 1);

    std::ostringstream s;
    s << "{\n";
    if (!vf_fga.empty()) {
        s << "\t// doomforge_vectorfield_fga: " << vf_fga << "\n";
    }
    s << "\tedit = {\n";
    s << "\t\tstages = {\n";
    s << "\t\t\tnum = 1;\n";
    s << "\t\t\titem[0] = {\n";
    s << "\t\t\t\tbounds = {\n";
    s << "\t\t\t\t\tb = {\n";
    s << "\t\t\t\t\t\tb[0] = {\n";
    s << "\t\t\t\t\t\t\tx = " << format_float(-reach, 4) << ";\n";
    s << "\t\t\t\t\t\t\ty = " << format_float(-reach, 4) << ";\n";
    s << "\t\t\t\t\t\t\tz = " << format_float(-reach, 4) << ";\n";
    s << "\t\t\t\t\t\t}\n";
    s << "\t\t\t\t\t\tb[1] = {\n";
    s << "\t\t\t\t\t\t\tx = " << format_float(reach, 4) << ";\n";
    s << "\t\t\t\t\t\t\ty = " << format_float(reach, 4) << ";\n";
    s << "\t\t\t\t\t\t\tz = " << format_float(reach, 4) << ";\n";
    s << "\t\t\t\t\t\t}\n";
    s << "\t\t\t\t\t}\n";
    s << "\t\t\t\t}\n";
    s << "\t\t\t\tstageName = \"particles\";\n";
    s << "\t\t\t\tsystemProperties = {\n";
    s << "\t\t\t\t\tmaterial = \"" << mtr << "\";\n";
    s << "\t\t\t\t\ttotalParticles = " << count << ";\n";
    s << "\t\t\t\t\tcycles = " << cycles << ";\n";
    s << "\t\t\t\t\tparticleLife = {\n";
    s << "\t\t\t\t\t\tval0 = " << format_float(life_min, 4) << ";\n";
    s << "\t\t\t\t\t\tval1 = " << format_float(life_max, 4) << ";\n";
    s << "\t\t\t\t\t}\n";
    s << "\t\t\t\t\tspawnBunching = " << (pconf.flag("burst", false) ? 0 : 1) << ";\n";
    s << "\t\t\t\t}\n";
    s << "\t\t\t\tdirection = {\n";
    s << "\t\t\t\t\ttype = \"PDIR_OUTWARD\";\n";
    s << "\t\t\t\t}\n";
    if (std::fabs(speed) > 1e-6) {
        s << "\t\t\t\tspeed = {\n";
        s << "\t\t\t\t\tspeed = {\n";
        for (int axis = 0; axis < 3; ++axis) {
            s << "\t\t\t\t\t\tspeed[" << axis << "] = {\n";
            s << "\t\t\t\t\t\t\tval0 = " << format_float(speed, 4) << ";\n";
            s << "\t\t\t\t\t\t\tval1 = " << format_float(speed, 4) << ";\n";
            s << "\t\t\t\t\t\t}\n";
        }
        s << "\t\t\t\t\t}\n";
        s << "\t\t\t\t}\n";
    }
    if (std::fabs(gravity) > 1e-6 && vf_fga.empty() && drag <= 0.0) {
        s << "\t\t\t\tgravity = {\n";
        s << "\t\t\t\t\tgravity = {\n";
        s << "\t\t\t\t\t\tval0 = " << format_float(gravity * 0.5, 4) << ";\n";
        s << "\t\t\t\t\t\tval1 = " << format_float(gravity * 0.5, 4) << ";\n";
        s << "\t\t\t\t\t}\n";
        s << "\t\t\t\t\tworld = true;\n";
        s << "\t\t\t\t}\n";
    }
    s << "\t\t\t\tcolorAttributes = {\n";
    s << "\t\t\t\t\tbaseColor = {\n";
    for (int c = 0; c < 4; ++c) {
        s << "\t\t\t\t\t\tbaseColor[" << c << "] = {\n";
        s << "\t\t\t\t\t\t\tval0 = " << format_float(col[c], 4) << ";\n";
        s << "\t\t\t\t\t\t\tval1 = " << format_float(col[c], 4) << ";\n";
        s << "\t\t\t\t\t\t\tcalcType = \"PARTICLE_CALC_GENERIC\";\n";
        s << "\t\t\t\t\t\t}\n";
    }
    s << "\t\t\t\t\t}\n";
    s << "\t\t\t\t\tfadeInFraction = 0.1000;\n";
    s << "\t\t\t\t\tfadeOutFraction = 0.2500;\n";
    s << "\t\t\t\t}\n";
    s << "\t\t\t\tsize = {\n";
    s << "\t\t\t\t\tsize = {\n";
    s << "\t\t\t\t\t\tsize[0] = {\n";
    s << "\t\t\t\t\t\t\tval0 = " << format_float(size0, 4) << ";\n";
    s << "\t\t\t\t\t\t\tval1 = " << format_float(size1, 4) << ";\n";
    s << "\t\t\t\t\t\t\tcalcType = \"" << ((std::fabs(size0 - size1) > 1e-5) ? "PARTICLE_CALC_PARAMETRIC_EVAL" : "PARTICLE_CALC_GENERIC") << "\";\n";
    s << "\t\t\t\t\t\t}\n";
    s << "\t\t\t\t\t}\n";
    s << "\t\t\t\t}\n";
    if (!vf_fga.empty() || drag > 0.0) {
        s << "\t\t\t\tvectorFieldGPU = {\n";
        s << "\t\t\t\t\trepeat = " << (vf_repeat ? "true" : "false") << ";\n";
        s << "\t\t\t\t\ttightness = " << format_float(vf_tightness, 4) << ";\n";
        s << "\t\t\t\t}\n";
        if (std::fabs(gravity) > 1e-6) {
            s << "\t\t\t\taccelerationGPU = {\n";
            s << "\t\t\t\t\tacceleration = {\n";
            s << "\t\t\t\t\t\tx = 0.0000;\n";
            s << "\t\t\t\t\t\ty = 0.0000;\n";
            s << "\t\t\t\t\t\tz = " << format_float(-gravity, 4) << ";\n";
            s << "\t\t\t\t\t}\n";
            s << "\t\t\t\t}\n";
        }
    }
    s << "\t\t\t}\n";
    s << "\t\t}\n";
    s << "\t\tbounds = {\n";
    s << "\t\t\tb = {\n";
    s << "\t\t\t\tb[0] = {\n";
    s << "\t\t\t\t\tx = " << format_float(-reach, 4) << ";\n";
    s << "\t\t\t\t\ty = " << format_float(-reach, 4) << ";\n";
    s << "\t\t\t\t\tz = " << format_float(-reach, 4) << ";\n";
    s << "\t\t\t\t}\n";
    s << "\t\t\t\tb[1] = {\n";
    s << "\t\t\t\t\tx = " << format_float(reach, 4) << ";\n";
    s << "\t\t\t\t\ty = " << format_float(reach, 4) << ";\n";
    s << "\t\t\t\t\tz = " << format_float(reach, 4) << ";\n";
    s << "\t\t\t\t}\n";
    s << "\t\t\t}\n";
    s << "\t\t}\n";
    s << "\t\tmaxSystemDuration = " << format_float(max_dur_ms, 2) << ";\n";
    s << "\t}\n";
    s << "}\n";
    return s.str();
}

struct ExpandedFxEvent {
    std::string name;
    std::string type;
    bool has_duration = false;
    double duration = 1.0;
    bool has_delay = false;
    double delay0 = 0.0;
    double delay1 = 0.0;
    bool looping = false;
    bool restart = false;
    bool follows = false;
    bool has_fade_in = false;
    double fade_in = 0.0;
    bool has_fade_out = false;
    double fade_out = 0.0;
    bool has_size = false;
    double size = 1.0;
    bool has_color = false;
    double color[4] = { 1.0, 1.0, 1.0, 1.0 };
    bool has_offset = false;
    double offset[3] = { 0.0, 0.0, 0.0 };
    std::string tag_name;
    std::string start_cond = "FX_NONE";
    std::string stop_cond = "FX_NONE";
    std::string parms_block;
};

std::string normalize_fx_condition(const std::string &raw)
{
    std::string t = trim_ascii(raw);
    if (t.empty()) return "FX_NONE";
    std::string up = t;
    for (char &c : up) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    if (!starts_with_ci(up, "FX_")) up = "FX_" + up;
    return up;
}

void write_fx_event_decl(std::ostringstream &b, size_t index, const ExpandedFxEvent &e)
{
    b << "\t\t\titem[" << index << "] = {\n";
    b << "\t\t\t\tname = \"" << e.name << "\";\n";
    b << "\t\t\t\ttype = \"" << e.type << "\";\n";
    if (e.has_duration) b << "\t\t\t\tduration = " << format_float(e.duration, 4) << ";\n";
    if (e.has_delay) {
        b << "\t\t\t\tdelay = {\n";
        b << "\t\t\t\t\tx = " << format_float(e.delay0, 4) << ";\n";
        b << "\t\t\t\t\ty = " << format_float(e.delay1, 4) << ";\n";
        b << "\t\t\t\t}\n";
    }
    if (e.restart) b << "\t\t\t\trestart = true;\n";
    if (e.looping) b << "\t\t\t\tlooping = true;\n";
    if (e.has_fade_in) b << "\t\t\t\tfadeInTime = " << format_float(e.fade_in, 4) << ";\n";
    if (e.has_fade_out) b << "\t\t\t\tfadeOutTime = " << format_float(e.fade_out, 4) << ";\n";
    if (e.has_size) b << "\t\t\t\tsize = " << format_float(e.size, 4) << ";\n";
    if (e.has_color) {
        b << "\t\t\t\tcolor = {\n";
        b << "\t\t\t\t\tx = " << format_float(e.color[0], 6) << ";\n";
        b << "\t\t\t\t\ty = " << format_float(e.color[1], 6) << ";\n";
        b << "\t\t\t\t\tz = " << format_float(e.color[2], 6) << ";\n";
        b << "\t\t\t\t\tw = " << format_float(e.color[3], 6) << ";\n";
        b << "\t\t\t\t}\n";
    }
    b << "\t\t\t\tstartCondition = {\n";
    b << "\t\t\t\t\tnum = 1;\n";
    b << "\t\t\t\t\titem[0] = \"" << e.start_cond << "\";\n";
    b << "\t\t\t\t}\n";
    b << "\t\t\t\tstopCondition = {\n";
    b << "\t\t\t\t\tnum = 1;\n";
    b << "\t\t\t\t\titem[0] = \"" << e.stop_cond << "\";\n";
    b << "\t\t\t\t}\n";
    if (e.follows) b << "\t\t\t\toriginType = \"FX_ORG_TRACK_POS\";\n";
    if (e.has_offset) {
        b << "\t\t\t\toffset = {\n";
        b << "\t\t\t\t\tx = " << format_float(e.offset[0], 4) << ";\n";
        b << "\t\t\t\t\ty = " << format_float(e.offset[1], 4) << ";\n";
        b << "\t\t\t\t\tz = " << format_float(e.offset[2], 4) << ";\n";
        b << "\t\t\t\t}\n";
    }
    if (!e.tag_name.empty()) {
        b << "\t\t\t\ttagNames = {\n";
        b << "\t\t\t\t\tnum = 1;\n";
        b << "\t\t\t\t\titem[0] = \"" << e.tag_name << "\";\n";
        b << "\t\t\t\t}\n";
    }
    b << e.parms_block;
    b << "\t\t\t}\n";
}

int handle_cook_fx(df_coedit_bus_t *bus, const std::string &mod_dir,
                   const JsonVal &params, char **out_result_json, df_diag_list_t *diags)
{
    JsonVal raw = extract_fx_recipe_obj(params);
    std::string lookup_name = sanitize_stem(raw.str("name", ""));
    if (!lookup_name.empty() && !raw.has("stages") && !raw.has("events")) {
        std::string saved_rel = ".studio/recipes/fx/" + lookup_name + ".fx.json";
        std::string saved_txt;
        JsonVal saved_doc;
        if (read_file_text(join_path(mod_dir, saved_rel), saved_txt) && parse_json(saved_txt, saved_doc, nullptr)) {
            for (const auto &kv : raw.obj) saved_doc.set(kv.first, kv.second);
            raw = std::move(saved_doc);
        }
    }

    JsonVal recipe;
    std::string name, verr;
    if (!validate_fx_recipe(raw, recipe, name, verr)) {
        return fail_response(diags, "DF_WBFX_INVALID_RECIPE", "", verr, out_result_json);
    }

    const std::string salt = read_mod_salt(mod_dir);
    const std::string recipe_rel = ".studio/recipes/fx/" + name + ".fx.json";
    const std::string decl_rel = "effects/" + name + ".decl";

    /* Optional top-level companion particle decl */
    bool emit_top_particle = recipe.flag("emit_particle_decl", recipe.has("particle_system"));
    std::string top_prt_rel;
    size_t prt_conflicts = 0;
    if (emit_top_particle) {
        const JsonVal *psys = recipe.find("particle_system");
        JsonVal pconf = (psys && psys->kind == J_OBJ) ? *psys : recipe;
        std::string prt_stem = sanitize_stem(pconf.str("particle_name", name));
        if (prt_stem.empty()) prt_stem = name;
        top_prt_rel = "particles/" + prt_stem + ".decl";
        std::string prt_text = build_particle_decl_text(mod_dir, salt, pconf);
        if (!write_cooked_decl_transactional(bus, mod_dir, top_prt_rel, prt_text,
                                             "wb.fx", &prt_conflicts, diags)) {
            return fail_response(diags, "DF_WBFX_PARTICLE_WRITE_FAILED", top_prt_rel.c_str(),
                                 "Failed writing companion particle decl '" + top_prt_rel + "'.", out_result_json);
        }
    }

    const JsonVal *stages = recipe.find("stages");
    std::vector<ExpandedFxEvent> events;
    bool saw_color2_renderparm = false;
    bool color2_curve_enforced = false;
    double peak_color2_rgb = 0.0;
    std::vector<size_t> color2_event_indices;

    for (size_t si = 0; si < stages->arr.size(); ++si) {
        const JsonVal &st = stages->arr[si];
        std::string stype = normalize_fx_stage_type(st.str("type", ""));

        auto populate_common = [&](ExpandedFxEvent &ev, const std::string &def_name) {
            ev.name = trim_ascii(st.str("name", def_name));
            if (ev.name.empty()) ev.name = def_name;
            ev.type = stype;
            if (st.has("duration")) {
                ev.has_duration = true;
                ev.duration = std::max(st.num("duration", 1.0), 0.0);
            }
            if (st.has("delay")) {
                ev.has_delay = true;
                const JsonVal *dv = st.find("delay");
                if (dv && dv->kind == J_ARR && dv->arr.size() >= 2) {
                    ev.delay0 = std::max(dv->arr[0].nval, 0.0);
                    ev.delay1 = std::max(dv->arr[1].nval, ev.delay0);
                } else {
                    ev.delay0 = ev.delay1 = std::max(st.num("delay", 0.0), 0.0);
                }
            }
            ev.looping = st.flag("looping", false);
            ev.restart = st.flag("restart", false);
            ev.follows = st.flag("follows", false);
            if (st.has("fade_in")) { ev.has_fade_in = true; ev.fade_in = std::max(st.num("fade_in", 0.0), 0.0); }
            if (st.has("fade_out")) { ev.has_fade_out = true; ev.fade_out = std::max(st.num("fade_out", 0.0), 0.0); }
            if (st.has("size")) { ev.has_size = true; ev.size = std::max(st.num("size", 1.0), 0.01); }
            if (st.has("color")) {
                ev.has_color = true;
                double cdef[4] = { 1.0, 1.0, 1.0, 1.0 };
                parse_vec_n(st.find("color"), ev.color, 4, cdef);
            }
            if (st.has("offset")) {
                ev.has_offset = true;
                double odef[3] = { 0.0, 0.0, 0.0 };
                parse_vec_n(st.find("offset"), ev.offset, 3, odef);
            }
            ev.tag_name = trim_ascii(st.str("tag", ""));
            ev.start_cond = normalize_fx_condition(st.str("start_condition", "FX_NONE"));
            ev.stop_cond = normalize_fx_condition(st.str("stop_condition", "FX_NONE"));
        };

        if (stype == "FX_RENDERPARM") {
            std::string parm_name = trim_ascii(st.str("parm", st.str("declRenderParm", "color2")));
            if (parm_name.empty()) parm_name = "color2";
            bool is_c2 = (_stricmp(parm_name.c_str(), "color2") == 0);
            bool force_stopped = st.flag("force_when_stopped", st.flag("stays", false));

            const JsonVal *kfs = st.find("keyframes");
            if (kfs && kfs->kind == J_ARR && !kfs->arr.empty()) {
                for (size_t ki = 0; ki < kfs->arr.size(); ++ki) {
                    const JsonVal &kf = kfs->arr[ki];
                    ExpandedFxEvent ev;
                    populate_common(ev, "renderparm_" + std::to_string(si) + "_kf" + std::to_string(ki));
                    double t_start = kf.num("time", kf.num("delay", static_cast<double>(ki) * 0.25));
                    double dur = kf.num("duration", 0.25);
                    ev.has_delay = true;
                    ev.delay0 = ev.delay1 = std::max(t_start, 0.0);
                    ev.has_duration = true;
                    ev.duration = std::max(dur, 0.01);
                    if (kf.has("fade_in")) { ev.has_fade_in = true; ev.fade_in = std::max(kf.num("fade_in", 0.0), 0.0); }
                    if (kf.has("fade_out")) { ev.has_fade_out = true; ev.fade_out = std::max(kf.num("fade_out", 0.0), 0.0); }

                    double cdef[4] = { 1.0, 1.0, 1.0, 1.0 };
                    const JsonVal *cv = kf.find("color2");
                    if (!cv) cv = kf.find("value");
                    if (!cv) cv = kf.find("color");
                    parse_vec_n(cv, ev.color, 4, cdef);
                    double scale = kf.num("intensity", 1.0);
                    ev.color[0] *= scale;
                    ev.color[1] *= scale;
                    ev.color[2] *= scale;
                    ev.has_color = true;

                    std::ostringstream pb;
                    pb << "\t\t\t\trenderParmParms = {\n";
                    pb << "\t\t\t\t\tdeclRenderParm = \"" << parm_name << "\";\n";
                    if (force_stopped || kf.flag("force_when_stopped", false)) {
                        pb << "\t\t\t\t\tforceValueWhenStopped = true;\n";
                    }
                    pb << "\t\t\t\t}\n";
                    ev.parms_block = pb.str();

                    if (is_c2) {
                        saw_color2_renderparm = true;
                        peak_color2_rgb = std::max({ peak_color2_rgb, ev.color[0], ev.color[1], ev.color[2] });
                        color2_event_indices.push_back(events.size());
                    }
                    events.push_back(std::move(ev));
                }
                continue;
            }

            ExpandedFxEvent ev;
            populate_common(ev, "renderparm_" + std::to_string(si));
            double cdef[4] = { 1.0, 1.0, 1.0, 1.0 };
            const JsonVal *cv = st.find("color2");
            if (!cv) cv = st.find("value");
            if (!cv) cv = st.find("color");
            parse_vec_n(cv, ev.color, 4, cdef);
            double scale = st.num("intensity", 1.0);
            ev.color[0] *= scale;
            ev.color[1] *= scale;
            ev.color[2] *= scale;
            ev.has_color = true;

            std::ostringstream pb;
            pb << "\t\t\t\trenderParmParms = {\n";
            pb << "\t\t\t\t\tdeclRenderParm = \"" << parm_name << "\";\n";
            if (force_stopped) pb << "\t\t\t\t\tforceValueWhenStopped = true;\n";
            pb << "\t\t\t\t}\n";
            ev.parms_block = pb.str();

            if (is_c2) {
                saw_color2_renderparm = true;
                peak_color2_rgb = std::max({ peak_color2_rgb, ev.color[0], ev.color[1], ev.color[2] });
                color2_event_indices.push_back(events.size());
            }
            events.push_back(std::move(ev));
        } else if (stype == "FX_PARTICLE") {
            ExpandedFxEvent ev;
            populate_common(ev, "particle_" + std::to_string(si));
            std::string prt_ref = trim_ascii(st.str("particle", st.str("declPrt", "")));

            /* Auto-emit stage companion particle decl if inline particle props or mod particle missing. */
            if (st.flag("emit_particle_decl", false) || st.has("vectorfield_fga") || st.has("count")) {
                std::string pstem = sanitize_stem(prt_ref.empty() ? (name + "_p" + std::to_string(si)) : prt_ref);
                if (pstem.empty()) pstem = name;
                std::string prel = "particles/" + pstem + ".decl";
                if (prel != top_prt_rel) {
                    std::string ptxt = build_particle_decl_text(mod_dir, salt, st);
                    size_t pc = 0;
                    if (!write_cooked_decl_transactional(bus, mod_dir, prel, ptxt, "wb.fx", &pc, diags)) {
                        return fail_response(diags, "DF_WBFX_STAGE_PRT_FAILED", prel.c_str(),
                                             "Failed cooking stage particle decl '" + prel + "'.", out_result_json);
                    }
                    if (top_prt_rel.empty()) top_prt_rel = prel;
                }
                prt_ref = "mods/" + salt + "/" + pstem;
            } else if (prt_ref.empty()) {
                if (!top_prt_rel.empty()) prt_ref = "mods/" + salt + "/" + sanitize_stem(top_prt_rel);
                else if (file_exists(join_path(mod_dir, "particles/" + name + ".decl"))) prt_ref = "mods/" + salt + "/" + name;
                else prt_ref = "weapons/plasma_rifle/impact_default";
            } else if (!starts_with_ci(prt_ref, "mods/")) {
                std::string pstem = sanitize_stem(prt_ref);
                if (!pstem.empty() && file_exists(join_path(mod_dir, "particles/" + pstem + ".decl"))) {
                    prt_ref = "mods/" + salt + "/" + pstem;
                }
            }

            std::ostringstream pb;
            pb << "\t\t\t\tparticleParms = {\n";
            pb << "\t\t\t\t\tdeclPrt = \"" << prt_ref << "\";\n";
            if (st.flag("screen_space", false)) pb << "\t\t\t\t\tisScreenPrt = true;\n";
            pb << "\t\t\t\t}\n";
            ev.parms_block = pb.str();
            events.push_back(std::move(ev));
        } else if (stype == "FX_LIGHT") {
            ExpandedFxEvent ev;
            populate_common(ev, "light_" + std::to_string(si));
            if (!ev.has_color) {
                ev.has_color = true;
                ev.color[0] = 1.0; ev.color[1] = 0.85; ev.color[2] = 0.6; ev.color[3] = 1.0;
            }
            double rdef[3] = { 256.0, 256.0, 256.0 };
            double rad[3];
            parse_vec_n(st.find("radius"), rad, 3, rdef);
            double intensity = std::max(st.num("intensity", 4.0), 0.0);
            double spec_scale = std::max(st.num("specular_scale", 1.0), 0.0);
            std::string light_mtr = resolve_mod_material_or_stock(
                mod_dir, salt, st.str("light_material", st.str("lightMtr", "")), "lights/gaus");

            std::ostringstream pb;
            pb << "\t\t\t\tlightParms = {\n";
            pb << "\t\t\t\t\tradius = {\n";
            pb << "\t\t\t\t\t\tx = " << format_float(rad[0], 4) << ";\n";
            pb << "\t\t\t\t\t\ty = " << format_float(rad[1], 4) << ";\n";
            pb << "\t\t\t\t\t\tz = " << format_float(rad[2], 4) << ";\n";
            pb << "\t\t\t\t\t}\n";
            pb << "\t\t\t\t\tintensity = " << format_float(intensity, 4) << ";\n";
            if (std::fabs(spec_scale - 1.0) > 1e-5) {
                pb << "\t\t\t\t\tspecularScale = " << format_float(spec_scale, 4) << ";\n";
            }
            pb << "\t\t\t\t\tlightMtr = \"" << light_mtr << "\";\n";
            pb << "\t\t\t\t}\n";
            ev.parms_block = pb.str();
            events.push_back(std::move(ev));
        } else if (stype == "FX_SOUND") {
            ExpandedFxEvent ev;
            populate_common(ev, "sound_" + std::to_string(si));
            std::string snd = trim_ascii(st.str("sound", "play_explosion_medium"));
            if (snd.empty()) snd = "play_explosion_medium";
            std::ostringstream pb;
            pb << "\t\t\t\tsoundParms = {\n";
            pb << "\t\t\t\t\tsound = \"" << snd << "\";\n";
            if (st.flag("stop_sound", false)) pb << "\t\t\t\t\tstopSound = true;\n";
            pb << "\t\t\t\t}\n";
            ev.parms_block = pb.str();
            events.push_back(std::move(ev));
        } else if (stype == "FX_MODEL") {
            ExpandedFxEvent ev;
            populate_common(ev, "model_" + std::to_string(si));
            std::string mdl = trim_ascii(st.str("model", st.str("modelName", "models/fx/shockwave_ring.lwo")));
            if (mdl.empty()) mdl = "models/fx/shockwave_ring.lwo";
            std::string custom_mtr = resolve_mod_material_or_stock(
                mod_dir, salt, st.str("material", st.str("customMaterial", "")), "");
            std::ostringstream pb;
            pb << "\t\t\t\tmodelParms = {\n";
            pb << "\t\t\t\t\tmodelName = \"" << mdl << "\";\n";
            if (!custom_mtr.empty()) pb << "\t\t\t\t\tcustomMaterial = \"" << custom_mtr << "\";\n";
            pb << "\t\t\t\t}\n";
            ev.parms_block = pb.str();
            events.push_back(std::move(ev));
        } else if (stype == "FX_RIBBON") {
            ExpandedFxEvent ev;
            populate_common(ev, "ribbon_" + std::to_string(si));
            std::string rib = trim_ascii(st.str("ribbon", st.str("declRibbon", "ribbons/plasma_trail")));
            if (rib.empty()) rib = "ribbons/plasma_trail";
            std::ostringstream pb;
            pb << "\t\t\t\tribbonParms = {\n";
            pb << "\t\t\t\t\tdeclRibbon = \"" << rib << "\";\n";
            pb << "\t\t\t\t}\n";
            ev.parms_block = pb.str();
            events.push_back(std::move(ev));
        } else if (stype == "FX_DECAL") {
            ExpandedFxEvent ev;
            populate_common(ev, "decal_" + std::to_string(si));
            /* DOOM 2016 projects decals only when duration > 0. */
            if (!ev.has_duration || ev.duration <= 0.0) {
                ev.has_duration = true;
                ev.duration = 10.0;
            }
            if (!ev.has_size) {
                ev.has_size = true;
                ev.size = 64.0;
            }
            std::string dmtr = resolve_mod_material_or_stock(
                mod_dir, salt, st.str("material", st.str("decalMtr", "")),
                "textures/decals/scorch/scorch_01");
            double depth = std::max(st.num("depth", 16.0), 0.1);
            std::ostringstream pb;
            pb << "\t\t\t\tdecalParms = {\n";
            pb << "\t\t\t\t\tdepth = " << format_float(depth, 4) << ";\n";
            pb << "\t\t\t\t\tdecalMtr = \"" << dmtr << "\";\n";
            if (st.flag("persistent", false)) pb << "\t\t\t\t\tisPersistent = true;\n";
            pb << "\t\t\t\t}\n";
            ev.parms_block = pb.str();
            events.push_back(std::move(ev));
        } else if (stype == "FX_FLARE") {
            ExpandedFxEvent ev;
            populate_common(ev, "flare_" + std::to_string(si));
            std::string flr = trim_ascii(st.str("flare", st.str("declFlare", "flares/argent_glow")));
            if (flr.empty()) flr = "flares/argent_glow";
            std::ostringstream pb;
            pb << "\t\t\t\tflareParms = {\n";
            pb << "\t\t\t\t\tdeclFlare = \"" << flr << "\";\n";
            pb << "\t\t\t\t\tisAutosprited = true;\n";
            pb << "\t\t\t\t}\n";
            ev.parms_block = pb.str();
            events.push_back(std::move(ev));
        } else if (stype == "FX_HURT_TRIGGER") {
            ExpandedFxEvent ev;
            populate_common(ev, "hurt_trigger_" + std::to_string(si));
            std::string trig = trim_ascii(st.str("trigger_def", st.str("triggerDef", "trigger/hurt/default")));
            std::string dmg = trim_ascii(st.str("damage_decl", st.str("damageDecl", "damage/hazard/fire")));
            std::ostringstream pb;
            pb << "\t\t\t\thurtTriggerParms = {\n";
            if (!trig.empty()) pb << "\t\t\t\t\ttriggerDef = \"" << trig << "\";\n";
            if (!dmg.empty()) pb << "\t\t\t\t\tdamageDecl = \"" << dmg << "\";\n";
            pb << "\t\t\t\t}\n";
            ev.parms_block = pb.str();
            events.push_back(std::move(ev));
        }
    }

    /* Enforce non-zero peak HDR color2 across FX_RENDERPARM color2 curves so basicemissive never goes black. */
    if (saw_color2_renderparm && peak_color2_rgb <= 0.0 && !color2_event_indices.empty()) {
        ExpandedFxEvent &first_c2 = events[color2_event_indices[0]];
        first_c2.color[0] = 1.0;
        first_c2.color[1] = 1.0;
        first_c2.color[2] = 1.0;
        if (first_c2.color[3] <= 0.0) first_c2.color[3] = 1.0;
        peak_color2_rgb = 1.0;
        color2_curve_enforced = true;
    }

    /* Persist recipe sidecar quietly so 1-keystroke df_coedit_undo pops effects/<name>.decl directly. */
    std::string recipe_txt = serialize_json(recipe, true, 0);
    if (!write_sidecar_quiet(bus, mod_dir, recipe_rel, recipe_txt.data(), recipe_txt.size())) {
        return fail_response(diags, "DF_WBFX_RECIPE_WRITE_FAILED", recipe_rel.c_str(),
                             "Failed writing FX recipe sidecar.", out_result_json);
    }

    std::ostringstream fx_decl;
    fx_decl << "{\n";
    std::string vf_top = trim_ascii(recipe.str("vectorfield_fga", ""));
    if (!vf_top.empty()) {
        fx_decl << "\t// doomforge_vectorfield_fga: " << vf_top << "\n";
    }
    fx_decl << "\tedit = {\n";
    fx_decl << "\t\teditEvents = {\n";
    fx_decl << "\t\t\tnum = " << events.size() << ";\n";
    for (size_t ei = 0; ei < events.size(); ++ei) {
        write_fx_event_decl(fx_decl, ei, events[ei]);
    }
    fx_decl << "\t\t}\n";
    fx_decl << "\t}\n";
    fx_decl << "}\n";

    size_t fx_conflicts = 0;
    if (!write_cooked_decl_transactional(bus, mod_dir, decl_rel, fx_decl.str(),
                                         "wb.fx", &fx_conflicts, diags)) {
        return fail_response(diags, "DF_WBFX_DECL_WRITE_FAILED", decl_rel.c_str(),
                             "Failed writing cooked FX decl '" + decl_rel + "'.", out_result_json);
    }

    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("name", JsonVal::make_str(name));
    res.set("recipe_rel_path", JsonVal::make_str(recipe_rel));
    res.set("decl_rel_path", JsonVal::make_str(decl_rel));
    res.set("has_particle_decl", JsonVal::make_bool(!top_prt_rel.empty()));
    if (!top_prt_rel.empty()) res.set("particle_rel_path", JsonVal::make_str(top_prt_rel));
    res.set("event_count", JsonVal::make_num(static_cast<double>(events.size())));
    res.set("has_color2_driver", JsonVal::make_bool(saw_color2_renderparm));
    res.set("color2_enforced", JsonVal::make_bool(color2_curve_enforced));
    res.set("peak_color2_rgb", JsonVal::make_num(peak_color2_rgb));
    res.set("cst_conflicts", JsonVal::make_num(static_cast<double>(fx_conflicts + prt_conflicts)));
    return write_json_response(res, out_result_json);
}

} /* namespace */

int dispatch_fx_workbench(df_core_ctx_t *core,
                          df_coedit_bus_t *bus,
                          const std::string &mod_dir,
                          const std::string &action,
                          const JsonVal &params,
                          char **out_result_json,
                          df_diag_list_t *diags)
{
    (void)core;
    if (action == "list_fx") {
        return handle_list_fx(mod_dir, out_result_json);
    }
    if (action == "inspect_fx") {
        return handle_inspect_fx(mod_dir, params, out_result_json, diags);
    }
    if (action == "cook_vectorfield_fga") {
        return handle_cook_vectorfield_fga(bus, mod_dir, params, out_result_json, diags);
    }
    if (action == "inspect_vectorfield_fga") {
        return handle_inspect_vectorfield_fga(mod_dir, params, out_result_json, diags);
    }
    if (action == "save_fx_recipe") {
        return handle_save_fx_recipe(bus, mod_dir, params, out_result_json, diags);
    }
    if (action == "cook_fx") {
        return handle_cook_fx(bus, mod_dir, params, out_result_json, diags);
    }
    return fail_response(diags, "DF_WBFX_UNKNOWN_ACTION", "",
                         "Unknown fx workbench action '" + action + "'.",
                         out_result_json);
}

} /* namespace wbmf */
