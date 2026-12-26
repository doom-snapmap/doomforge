/* wbmf_material.cpp -- Material, Shader (.rp) & 1-Click Virtual-Texture (.vmtr + .mega2) Workbench.
 * Owned by p3-wb-material-fx. Pure 7-bit ASCII.
 */
#include "wbmf_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <sstream>

namespace wbmf {

namespace {

static const char *const kShaderFamilies[] = {
    "layered",
    "basicemissive",
    "skinvmtr",
    "outside",
    "particle",
    "hair",
    "ribbon",
    "modelframes",
    "softsurface",
    "refraction"
};

std::string normalize_shader_family(const std::string &raw)
{
    std::string f = to_lower_ascii(trim_ascii(raw));
    if (f.empty()) return "layered";
    if (f == "distortion" || f == "glass") return "refraction";
    if (f == "emissive") return "basicemissive";
    if (f == "skin" || f == "skinned") return "skinvmtr";
    if (f == "world" || f == "environment" || f == "vmtr") return "outside";
    if (f == "soft" || f == "soft_surface") return "softsurface";
    if (f == "model_frames" || f == "flipbook_model") return "modelframes";
    for (const char *fam : kShaderFamilies) {
        if (f == fam) return f;
    }
    return "";
}

bool is_emissive_color2_family(const std::string &fam)
{
    return fam == "basicemissive" || fam == "particle" || fam == "ribbon";
}

float srgb_byte_to_linear(uint8_t b)
{
    float s = static_cast<float>(b) / 255.0f;
    return (s <= 0.04045f) ? (s / 12.92f) : std::pow((s + 0.055f) / 1.055f, 2.4f);
}

uint8_t linear_to_srgb_byte(float l)
{
    l = std::clamp(l, 0.0f, 1.0f);
    float s = (l <= 0.0031308f) ? (l * 12.92f) : (1.055f * std::pow(l, 1.0f / 2.4f) - 0.055f);
    int v = static_cast<int>(std::lround(std::clamp(s, 0.0f, 1.0f) * 255.0f));
    return static_cast<uint8_t>(std::clamp(v, 0, 255));
}

uint8_t float_to_byte(float x)
{
    int v = static_cast<int>(std::lround(std::clamp(x, 0.0f, 1.0f) * 255.0f));
    return static_cast<uint8_t>(std::clamp(v, 0, 255));
}

void quiet_expect_existing_file(df_coedit_bus_t *bus, const std::string &mod_dir, const std::string &rel_path)
{
    if (!bus) return;
    std::vector<uint8_t> bytes;
    if (read_file_bytes(join_path(mod_dir, rel_path), bytes)) {
        (void)df_coedit_expect_write(bus, normalize_slashes(rel_path).c_str(), bytes.data(), bytes.size());
    }
}

struct AlphaCardStats {
    bool analyzed = false;
    uint32_t width = 0;
    uint32_t height = 0;
    double zero_alpha_pct = 0.0;
    double opaque_alpha_pct = 0.0;
    double mid_alpha_pct = 0.0;
    bool is_cutout_card = false;
};

AlphaCardStats analyze_rgba_alpha(const uint8_t *rgba, uint32_t w, uint32_t h)
{
    AlphaCardStats st;
    if (!rgba || w == 0 || h == 0) return st;
    st.analyzed = true;
    st.width = w;
    st.height = h;
    size_t total = static_cast<size_t>(w) * static_cast<size_t>(h);
    size_t zero_cnt = 0;
    size_t opaque_cnt = 0;
    size_t mid_cnt = 0;
    for (size_t i = 0; i < total; ++i) {
        uint8_t a = rgba[i * 4u + 3u];
        if (a < 16u) ++zero_cnt;
        else if (a > 240u) ++opaque_cnt;
        else ++mid_cnt;
    }
    st.zero_alpha_pct = (100.0 * static_cast<double>(zero_cnt)) / static_cast<double>(total);
    st.opaque_alpha_pct = (100.0 * static_cast<double>(opaque_cnt)) / static_cast<double>(total);
    st.mid_alpha_pct = (100.0 * static_cast<double>(mid_cnt)) / static_cast<double>(total);
    /* Matches Layer 3 L3_OPAQUE_ALPHA_CARD_HAZARD threshold (>=5% transparent border + >=10% opaque card). */
    st.is_cutout_card = (st.zero_alpha_pct >= 5.0 && st.opaque_alpha_pct >= 10.0);
    return st;
}

bool write_solid_staging_png(const std::string &path, uint32_t w, uint32_t h,
                             uint8_t r, uint8_t g, uint8_t b, uint8_t a,
                             df_diag_list_t *diags)
{
    (void)diags;
    ensure_parent_dirs(path);
    std::vector<uint8_t> px(static_cast<size_t>(w) * h * 4u);
    for (size_t i = 0; i < static_cast<size_t>(w) * h; ++i) {
        px[i * 4u + 0u] = r;
        px[i * 4u + 1u] = g;
        px[i * 4u + 2u] = b;
        px[i * 4u + 3u] = a;
    }
    return df_image_write_png(path.c_str(), static_cast<int>(w), static_cast<int>(h), px.data()) != 0;
}

bool load_rgba8_u32(const char *path, uint8_t **out_rgba, uint32_t *out_w, uint32_t *out_h, df_diag_list_t *diags)
{
    int iw = 0, ih = 0;
    if (!df_image_load_rgba8(path, out_rgba, &iw, &ih, diags) || iw <= 0 || ih <= 0) {
        if (out_rgba && *out_rgba) { std::free(*out_rgba); *out_rgba = nullptr; }
        return false;
    }
    *out_w = static_cast<uint32_t>(iw);
    *out_h = static_cast<uint32_t>(ih);
    return true;
}

void free_rgba8_buf(uint8_t *p)
{
    std::free(p);
}

void sample_rgba_nearest(const uint8_t *src, uint32_t sw, uint32_t sh,
                         uint32_t x, uint32_t y, uint32_t dw, uint32_t dh,
                         uint8_t out_px[4])
{
    uint32_t sx = (dw > 0) ? std::min<uint32_t>((x * sw) / dw, sw - 1u) : 0u;
    uint32_t sy = (dh > 0) ? std::min<uint32_t>((y * sh) / dh, sh - 1u) : 0u;
    const uint8_t *p = src + (static_cast<size_t>(sy) * sw + sx) * 4u;
    out_px[0] = p[0];
    out_px[1] = p[1];
    out_px[2] = p[2];
    out_px[3] = p[3];
}

void parse_color4_from_json(const JsonVal *arr_or_obj, double def_r, double def_g, double def_b, double def_a,
                            double out_c[4])
{
    out_c[0] = def_r;
    out_c[1] = def_g;
    out_c[2] = def_b;
    out_c[3] = def_a;
    if (!arr_or_obj) return;
    if (arr_or_obj->kind == J_ARR) {
        if (arr_or_obj->arr.size() >= 1 && arr_or_obj->arr[0].kind == J_NUM) out_c[0] = arr_or_obj->arr[0].nval;
        if (arr_or_obj->arr.size() >= 2 && arr_or_obj->arr[1].kind == J_NUM) out_c[1] = arr_or_obj->arr[1].nval;
        if (arr_or_obj->arr.size() >= 3 && arr_or_obj->arr[2].kind == J_NUM) out_c[2] = arr_or_obj->arr[2].nval;
        if (arr_or_obj->arr.size() >= 4 && arr_or_obj->arr[3].kind == J_NUM) out_c[3] = arr_or_obj->arr[3].nval;
    } else if (arr_or_obj->kind == J_OBJ) {
        out_c[0] = arr_or_obj->num("r", arr_or_obj->num("x", def_r));
        out_c[1] = arr_or_obj->num("g", arr_or_obj->num("y", def_g));
        out_c[2] = arr_or_obj->num("b", arr_or_obj->num("z", def_b));
        out_c[3] = arr_or_obj->num("a", arr_or_obj->num("w", def_a));
    }
}

JsonVal make_color4_json(const double c[4])
{
    JsonVal a = JsonVal::make_arr();
    a.push(JsonVal::make_num(c[0]));
    a.push(JsonVal::make_num(c[1]));
    a.push(JsonVal::make_num(c[2]));
    a.push(JsonVal::make_num(c[3]));
    return a;
}

std::string sanitize_vt_family_stem(const std::string &raw_name)
{
    std::string flat = flatten_stem_id(to_lower_ascii(raw_name));
    /* sh_mb_vt_member forbids "_vmtr" anywhere in a mod VT family name. */
    for (;;) {
        size_t pos = flat.find("_vmtr");
        if (pos == std::string::npos) break;
        flat.erase(pos, 5);
    }
    for (;;) {
        size_t pos = flat.find("vmtr");
        if (pos == std::string::npos) break;
        flat.replace(pos, 4, "vt");
    }
    while (!flat.empty() && flat.front() == '_') flat.erase(flat.begin());
    while (!flat.empty() && flat.back() == '_') flat.pop_back();
    if (flat.size() < 2) flat = "vt_" + (flat.empty() ? std::string("surface") : flat);
    return flat;
}

struct ParsedDeclSummary {
    std::string shader_family = "layered";
    bool alphatest = false;
    double alphatest_ref = 0.5;
    bool twosided = false;
    bool has_vt = false;
    std::string landpagefile;
    bool has_videomap = false;
    std::string videomap;
    std::string video_loop_mode;
    std::string lightprojectmap;
    std::string vectorfield_fga;
    std::string diffusemap;
    std::string bumpmap;
    std::string specularmap;
    std::string powermap;
    std::string transmap;
    bool has_color2 = false;
    double color2[4] = { 1.0, 1.0, 1.0, 1.0 };
};

bool extract_quoted_str(const std::string &s, std::string &out)
{
    size_t q1 = s.find('"');
    if (q1 == std::string::npos) return false;
    size_t q2 = s.find('"', q1 + 1);
    if (q2 == std::string::npos) return false;
    out = s.substr(q1 + 1, q2 - (q1 + 1));
    return true;
}

int parse_brace_floats(const std::string &s, double *out, int max_n)
{
    size_t b = s.find('{');
    if (b == std::string::npos) b = s.find('(');
    const char *p = s.c_str() + ((b != std::string::npos) ? (b + 1) : 0);
    int cnt = 0;
    while (*p && cnt < max_n) {
        while (*p && (std::isspace(static_cast<unsigned char>(*p)) || *p == ',')) ++p;
        if (!*p || *p == '}' || *p == ')') break;
        char *ep = nullptr;
        double v = std::strtod(p, &ep);
        if (ep == p) break;
        out[cnt++] = v;
        p = ep;
    }
    return cnt;
}

ParsedDeclSummary summarize_material_decl(const std::string &txt)
{
    ParsedDeclSummary sum;
    bool saw_explicit_family_tag = false;
    size_t pos = 0;
    while (pos < txt.size()) {
        size_t eol = txt.find('\n', pos);
        std::string raw_line = (eol == std::string::npos) ? txt.substr(pos) : txt.substr(pos, eol - pos);
        pos = (eol == std::string::npos) ? txt.size() : (eol + 1);

        size_t fam_tag = raw_line.find("doomforge_shader_family:");
        if (fam_tag != std::string::npos) {
            std::string tf = normalize_shader_family(
                raw_line.substr(fam_tag + std::strlen("doomforge_shader_family:")));
            if (!tf.empty()) {
                sum.shader_family = tf;
                saw_explicit_family_tag = true;
            }
        }
        size_t vf_tag = raw_line.find("doomforge_vectorfield_fga:");
        if (vf_tag != std::string::npos) {
            sum.vectorfield_fga = trim_ascii(raw_line.substr(vf_tag + std::strlen("doomforge_vectorfield_fga:")));
        }

        std::string line = raw_line;
        size_t cmt = line.find("//");
        if (cmt != std::string::npos) line.erase(cmt);
        line = trim_ascii(line);
        if (line.empty() || line == "{" || line == "}") continue;

        size_t sp = 0;
        while (sp < line.size() && !std::isspace(static_cast<unsigned char>(line[sp])) && line[sp] != '=') ++sp;
        std::string key = to_lower_ascii(line.substr(0, sp));
        std::string rest = trim_ascii(line.substr(sp));
        if (!rest.empty() && rest.front() == '=') rest = trim_ascii(rest.substr(1));
        if (!rest.empty() && rest.back() == ';') {
            rest.pop_back();
            rest = trim_ascii(rest);
        }

        std::string qval;
        bool has_q = extract_quoted_str(rest, qval);

        if (key == "type" && !saw_explicit_family_tag) {
            std::string fam = normalize_shader_family(has_q ? qval : rest);
            if (!fam.empty()) sum.shader_family = fam;
        } else if (key == "flipbook" && sum.shader_family == "softsurface" && !saw_explicit_family_tag) {
            sum.shader_family = "modelframes";
        } else if ((key == "stageprogram" || key == "ambientprogram") && !saw_explicit_family_tag) {
            std::string prog = to_lower_ascii(has_q ? qval : rest);
            if (prog.find("basicemissive") != std::string::npos) sum.shader_family = "basicemissive";
            else if (prog.find("modelframes") != std::string::npos || prog.find("flatframes") != std::string::npos ||
                     prog.find("frames/") != std::string::npos) sum.shader_family = "modelframes";
            else if (prog.find("hair") != std::string::npos) sum.shader_family = "hair";
            else if (prog.find("outside") != std::string::npos) sum.shader_family = "outside";
            else if (prog.find("refraction") != std::string::npos || prog.find("distortion") != std::string::npos)
                sum.shader_family = "refraction";
            else if (prog.find("soft") != std::string::npos) sum.shader_family = "softsurface";
            else if (prog.find("ribbon") != std::string::npos) sum.shader_family = "ribbon";
            else if (prog.find("particle") != std::string::npos) sum.shader_family = "particle";
            else if (prog == "skinvmtr" || prog == "skinvmtrwounds") sum.shader_family = "skinvmtr";
        } else if (key == "alphatest") {
            sum.alphatest = true;
            if (!rest.empty()) {
                double r = std::atof(rest.c_str());
                if (r > 0.0 && r < 1.0) sum.alphatest_ref = r;
            }
        } else if (key == "twosided") {
            sum.twosided = true;
        } else if (key == "landpagefile") {
            sum.has_vt = true;
            sum.landpagefile = has_q ? qval : rest;
        } else if (key == "usevirtualmapping") {
            if (std::atof(rest.c_str()) > 0.0) sum.has_vt = true;
        } else if (key == "videomap") {
            sum.has_videomap = true;
            sum.videomap = has_q ? qval : rest;
            std::string low_rest = to_lower_ascii(rest);
            sum.video_loop_mode = (low_rest.find("clamp") != std::string::npos) ? "clamp" :
                                  (low_rest.find("loop") != std::string::npos ? "loop" : "clamp");
        } else if (key == "lightprojectmap") {
            sum.lightprojectmap = has_q ? qval : rest;
        } else if (key == "diffusemap") {
            sum.diffusemap = has_q ? qval : rest;
        } else if (key == "bumpmap") {
            sum.bumpmap = has_q ? qval : rest;
        } else if (key == "specularmap") {
            sum.specularmap = has_q ? qval : rest;
        } else if (key == "powermap") {
            sum.powermap = has_q ? qval : rest;
        } else if (key == "transmap") {
            sum.transmap = has_q ? qval : rest;
        } else if (key == "color2") {
            double c[4] = { 1.0, 1.0, 1.0, 1.0 };
            int nf = parse_brace_floats(rest, c, 4);
            if (nf >= 3) {
                sum.has_color2 = true;
                sum.color2[0] = c[0];
                sum.color2[1] = c[1];
                sum.color2[2] = c[2];
                sum.color2[3] = (nf >= 4) ? c[3] : 1.0;
            }
        }
    }
    return sum;
}

JsonVal summary_to_json(const std::string &name,
                        bool has_recipe, const std::string &recipe_rel,
                        bool has_decl, const std::string &decl_rel,
                        const ParsedDeclSummary &s)
{
    JsonVal o = JsonVal::make_obj();
    o.set("name", JsonVal::make_str(name));
    o.set("has_recipe", JsonVal::make_bool(has_recipe));
    o.set("recipe_rel_path", JsonVal::make_str(recipe_rel));
    o.set("has_decl", JsonVal::make_bool(has_decl));
    o.set("decl_rel_path", JsonVal::make_str(decl_rel));
    o.set("shader_family", JsonVal::make_str(s.shader_family));
    o.set("alphatest", JsonVal::make_bool(s.alphatest));
    o.set("alphatest_ref", JsonVal::make_num(s.alphatest_ref));
    o.set("twosided", JsonVal::make_bool(s.twosided));
    o.set("has_vt", JsonVal::make_bool(s.has_vt));
    o.set("landpagefile", JsonVal::make_str(s.landpagefile));
    o.set("has_videomap", JsonVal::make_bool(s.has_videomap));
    o.set("videomap", JsonVal::make_str(s.videomap));
    o.set("video_loop_mode", JsonVal::make_str(s.video_loop_mode));
    o.set("lightprojectmap", JsonVal::make_str(s.lightprojectmap));
    o.set("vectorfield_fga", JsonVal::make_str(s.vectorfield_fga));
    o.set("diffusemap", JsonVal::make_str(s.diffusemap));
    o.set("bumpmap", JsonVal::make_str(s.bumpmap));
    o.set("specularmap", JsonVal::make_str(s.specularmap));
    o.set("powermap", JsonVal::make_str(s.powermap));
    o.set("transmap", JsonVal::make_str(s.transmap));
    if (s.has_color2) o.set("color2", make_color4_json(s.color2));
    return o;
}

int handle_list_materials(const std::string &mod_dir, char **out_result_json)
{
    struct Entry {
        bool has_recipe = false;
        std::string recipe_rel;
        bool has_decl = false;
        std::string decl_rel;
    };
    std::map<std::string, Entry> catalog;

    std::vector<std::string> recipes;
    list_files_recursive(join_path(mod_dir, ".studio\\recipes\\materials"),
                         ".studio/recipes/materials", ".mat.json", recipes);
    for (const auto &r : recipes) {
        std::string stem = sanitize_stem(r);
        if (stem.empty()) continue;
        catalog[stem].has_recipe = true;
        catalog[stem].recipe_rel = r;
    }

    std::vector<std::string> decls;
    list_files_recursive(join_path(mod_dir, "materials"), "materials", ".decl", decls);
    for (const auto &d : decls) {
        std::string stem = sanitize_stem(d);
        if (stem.empty()) continue;
        catalog[stem].has_decl = true;
        catalog[stem].decl_rel = d;
    }

    JsonVal arr = JsonVal::make_arr();
    for (const auto &kv : catalog) {
        const std::string &name = kv.first;
        const Entry &e = kv.second;
        ParsedDeclSummary sum;
        if (e.has_decl) {
            std::string txt;
            if (read_file_text(join_path(mod_dir, e.decl_rel), txt)) {
                sum = summarize_material_decl(txt);
            }
        } else if (e.has_recipe) {
            std::string rtxt;
            JsonVal rdoc;
            if (read_file_text(join_path(mod_dir, e.recipe_rel), rtxt) && parse_json(rtxt, rdoc, nullptr)) {
                std::string fam = normalize_shader_family(rdoc.str("shader_family", "layered"));
                if (!fam.empty()) sum.shader_family = fam;
                sum.alphatest = rdoc.flag("alphatest", false);
                sum.twosided = rdoc.flag("twosided", false);
                sum.has_vt = rdoc.flag("bake_vt", false);
                sum.videomap = rdoc.str("videomap", "");
                sum.has_videomap = !sum.videomap.empty();
                sum.vectorfield_fga = rdoc.str("vectorfield_fga", "");
            }
        }
        arr.push(summary_to_json(name, e.has_recipe,
                                 e.has_recipe ? e.recipe_rel : (".studio/recipes/materials/" + name + ".mat.json"),
                                 e.has_decl,
                                 e.has_decl ? e.decl_rel : ("materials/" + name + ".decl"),
                                 sum));
    }

    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("salt", JsonVal::make_str(read_mod_salt(mod_dir)));
    JsonVal fams = JsonVal::make_arr();
    for (const char *f : kShaderFamilies) fams.push(JsonVal::make_str(f));
    res.set("shader_families", std::move(fams));
    res.set("count", JsonVal::make_num(static_cast<double>(arr.arr.size())));
    res.set("materials", std::move(arr));
    return write_json_response(res, out_result_json);
}

int handle_inspect_material(const std::string &mod_dir, const JsonVal &params,
                            char **out_result_json, df_diag_list_t *diags)
{
    std::string raw_name = params.str("name", params.str("rel_path", ""));
    std::string name = sanitize_stem(raw_name);
    if (name.empty()) {
        return fail_response(diags, "DF_WBMAT_BAD_NAME", "",
                             "inspect_material requires a valid material 'name'.",
                             out_result_json);
    }

    std::string recipe_rel = ".studio/recipes/materials/" + name + ".mat.json";
    std::string decl_rel = "materials/" + name + ".decl";
    std::string recipe_abs = join_path(mod_dir, recipe_rel);
    std::string decl_abs = join_path(mod_dir, decl_rel);

    bool has_recipe = file_exists(recipe_abs);
    bool has_decl = file_exists(decl_abs);
    if (!has_recipe && !has_decl) {
        return fail_response(diags, "DF_WBMAT_NOT_FOUND", decl_rel.c_str(),
                             "Material '" + name + "' not found in recipes or materials/.",
                             out_result_json);
    }

    JsonVal recipe_obj = JsonVal::make_null();
    if (has_recipe) {
        std::string rtxt;
        if (read_file_text(recipe_abs, rtxt)) {
            parse_json(rtxt, recipe_obj, nullptr);
        }
    }

    std::string decl_txt;
    ParsedDeclSummary sum;
    if (has_decl && read_file_text(decl_abs, decl_txt)) {
        sum = summarize_material_decl(decl_txt);
    }

    JsonVal res = summary_to_json(name, has_recipe, recipe_rel, has_decl, decl_rel, sum);
    res.set("ok", JsonVal::make_bool(true));
    res.set("recipe", recipe_obj);
    res.set("decl_text", JsonVal::make_str(decl_txt));

    if (sum.has_vt) {
        std::string vt_stem = sanitize_vt_family_stem(name);
        if (!sum.landpagefile.empty()) {
            size_t sl = sum.landpagefile.rfind('/');
            if (sl != std::string::npos && sl + 1 < sum.landpagefile.size()) {
                vt_stem = sum.landpagefile.substr(sl + 1);
            }
        }
        std::string mega_rel = "virtual-textures/" + vt_stem + "_sq1.mega2";
        std::string mega_abs = join_path(mod_dir, mega_rel);
        if (file_exists(mega_abs)) {
            df_vt_mega2_info_t minfo{};
            if (df_mega2_inspect_file(mega_abs.c_str(), &minfo, nullptr)) {
                JsonVal vt = JsonVal::make_obj();
                vt.set("mega2_rel_path", JsonVal::make_str(mega_rel));
                vt.set("virtual_width", JsonVal::make_num(DF_MEGA2_TEXELS));
                vt.set("virtual_height", JsonVal::make_num(DF_MEGA2_TEXELS));
                vt.set("square", JsonVal::make_num(minfo.square));
                vt.set("page_count", JsonVal::make_num(minfo.page_count));
                vt.set("cell_count", JsonVal::make_num(minfo.cell_count));
                res.set("vt_info", std::move(vt));
            }
        }
    }

    return write_json_response(res, out_result_json);
}

JsonVal extract_recipe_object(const JsonVal &params)
{
    const JsonVal *sub = params.find("recipe");
    if (sub && sub->kind == J_OBJ) {
        JsonVal merged = *sub;
        if (!merged.has("name") && params.has("name")) {
            merged.set("name", JsonVal::make_str(params.str("name", "")));
        }
        return merged;
    }
    return params;
}

int normalize_and_validate_material_recipe(const JsonVal &input,
                                           JsonVal &out_norm,
                                           std::string &out_name,
                                           std::string &out_family,
                                           std::string &out_err)
{
    out_name = sanitize_stem(input.str("name", ""));
    if (out_name.empty()) {
        out_err = "Material recipe requires a non-empty 'name'.";
        return 0;
    }
    out_family = normalize_shader_family(input.str("shader_family", input.str("family", "layered")));
    if (out_family.empty()) {
        out_err = "Unsupported shader_family '" + input.str("shader_family", "") +
                  "'. Supported: layered, basicemissive, skinvmtr, outside, particle, hair, ribbon, modelframes, softsurface, refraction.";
        return 0;
    }

    out_norm = input;
    out_norm.set("schema_version", JsonVal::make_num(1));
    out_norm.set("name", JsonVal::make_str(out_name));
    out_norm.set("shader_family", JsonVal::make_str(out_family));
    return 1;
}

int handle_save_material_recipe(df_coedit_bus_t *bus, const std::string &mod_dir,
                                const JsonVal &params, char **out_result_json, df_diag_list_t *diags)
{
    JsonVal raw = extract_recipe_object(params);
    JsonVal norm;
    std::string name, family, err;
    if (!normalize_and_validate_material_recipe(raw, norm, name, family, err)) {
        return fail_response(diags, "DF_WBMAT_INVALID_RECIPE", "", err, out_result_json);
    }

    std::string recipe_rel = ".studio/recipes/materials/" + name + ".mat.json";
    std::string serialized = serialize_json(norm, true, 0);
    if (!write_raw_transactional(bus, mod_dir, recipe_rel, serialized.data(), serialized.size(),
                                 "wb.material", diags)) {
        return fail_response(diags, "DF_WBMAT_SAVE_FAILED", recipe_rel.c_str(),
                             "Failed saving material recipe '" + recipe_rel + "'.", out_result_json);
    }

    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("name", JsonVal::make_str(name));
    res.set("shader_family", JsonVal::make_str(family));
    res.set("recipe_rel_path", JsonVal::make_str(recipe_rel));
    return write_json_response(res, out_result_json);
}

bool cook_bimage_helper(df_coedit_bus_t *bus,
                        const std::string &mod_dir,
                        const std::string &src_abs,
                        const std::string &out_rel,
                        df_bimage_usage_t usage,
                        int preserve_alpha_cov,
                        int flip_normal_green,
                        JsonVal &cooked_list,
                        df_diag_list_t *diags)
{
    std::string out_abs = join_path(mod_dir, out_rel);
    ensure_parent_dirs(out_abs);
    df_cook_image_ext_req_t req{};
    req.base.input_path = src_abs.c_str();
    req.base.output_path = out_abs.c_str();
    req.base.usage = usage;
    req.base.generate_mips = 1;
    req.base.preserve_alpha_coverage = preserve_alpha_cov;
    req.format_override = 0;
    req.flip_normal_green = flip_normal_green;
    if (!df_cook_image_ex(&req, diags)) {
        return false;
    }
    quiet_expect_existing_file(bus, mod_dir, out_rel);
    cooked_list.push(JsonVal::make_str(normalize_slashes(out_rel)));
    return true;
}

int handle_cook_material(df_coedit_bus_t *bus, const std::string &mod_dir,
                         const JsonVal &params, char **out_result_json, df_diag_list_t *diags)
{
    JsonVal raw = extract_recipe_object(params);
    std::string lookup_name = sanitize_stem(raw.str("name", ""));
    /* If caller passed only {"name":"..."} with an existing saved recipe on disk, load it. */
    if (!lookup_name.empty() && raw.obj.size() <= 2 && !raw.has("shader_family") && !raw.has("albedo_source")) {
        std::string saved_rel = ".studio/recipes/materials/" + lookup_name + ".mat.json";
        std::string saved_txt;
        JsonVal saved_doc;
        if (read_file_text(join_path(mod_dir, saved_rel), saved_txt) && parse_json(saved_txt, saved_doc, nullptr)) {
            for (const auto &kv : raw.obj) {
                saved_doc.set(kv.first, kv.second);
            }
            raw = std::move(saved_doc);
        }
    }

    JsonVal recipe;
    std::string name, family, verr;
    if (!normalize_and_validate_material_recipe(raw, recipe, name, family, verr)) {
        return fail_response(diags, "DF_WBMAT_INVALID_RECIPE", "", verr, out_result_json);
    }

    const std::string salt = read_mod_salt(mod_dir);
    const std::string flat_id = flatten_stem_id(name);
    const std::string staging_dir = join_path(mod_dir, ".studio\\local\\staging\\materials\\" + flat_id);
    const std::string recipe_rel = ".studio/recipes/materials/" + name + ".mat.json";
    const std::string decl_rel = "materials/" + name + ".decl";

    /* Source map paths */
    std::string albedo_src = trim_ascii(recipe.str("albedo_source", recipe.str("diffuse_source", "")));
    std::string normal_src = trim_ascii(recipe.str("normal_source", ""));
    std::string mr_src = trim_ascii(recipe.str("metallic_roughness_source", ""));
    std::string metallic_src = trim_ascii(recipe.str("metallic_source", ""));
    std::string roughness_src = trim_ascii(recipe.str("roughness_source", ""));
    std::string specular_src = trim_ascii(recipe.str("specular_source", ""));
    std::string smoothness_src = trim_ascii(recipe.str("smoothness_source", ""));
    std::string alpha_mask_src = trim_ascii(recipe.str("alpha_mask_source", ""));
    std::string emissive_src = trim_ascii(recipe.str("emissive_source", ""));
    std::string lightatlas_src = trim_ascii(recipe.str("lightatlas_source", ""));
    std::string layermask_src = trim_ascii(recipe.str("layermask_source", ""));

    bool flip_normal_y = recipe.flag("flip_normal_y", recipe.flag("directx_normal_y_flip", false));
    bool bake_vt = recipe.flag("bake_vt", false);
    bool translucent = recipe.flag("translucent", false);
    bool explicit_alphatest = recipe.flag("alphatest", false);
    bool disable_auto_alphatest = recipe.flag("disable_auto_alphatest", false);
    double alphatest_ref = std::clamp(recipe.num("alphatest_ref", 0.5), 0.01, 0.99);
    bool explicit_twosided = recipe.flag("twosided", family == "hair");

    /* Analyze albedo / alpha mask for cutout alpha cards BEFORE cooking .bimage textures. */
    AlphaCardStats alpha_stats;
    uint8_t *albedo_rgba = nullptr;
    uint32_t alb_w = 0, alb_h = 0;
    std::string albedo_abs;
    if (!albedo_src.empty()) {
        albedo_abs = resolve_source_path(mod_dir, albedo_src);
        if (!load_rgba8_u32(albedo_abs.c_str(), &albedo_rgba, &alb_w, &alb_h, diags)) {
            return fail_response(diags, "DF_WBMAT_ALBEDO_LOAD_FAILED", albedo_src.c_str(),
                                 "Could not load albedo_source '" + albedo_src + "'.", out_result_json);
        }
        alpha_stats = analyze_rgba_alpha(albedo_rgba, alb_w, alb_h);
    }

    std::string alpha_mask_abs;
    if (!alpha_mask_src.empty()) {
        alpha_mask_abs = resolve_source_path(mod_dir, alpha_mask_src);
        uint8_t *mask_rgba = nullptr;
        uint32_t mw = 0, mh = 0;
        if (!load_rgba8_u32(alpha_mask_abs.c_str(), &mask_rgba, &mw, &mh, diags)) {
            if (albedo_rgba) free_rgba8_buf(albedo_rgba);
            return fail_response(diags, "DF_WBMAT_MASK_LOAD_FAILED", alpha_mask_src.c_str(),
                                 "Could not load alpha_mask_source '" + alpha_mask_src + "'.", out_result_json);
        }
        AlphaCardStats mst = analyze_rgba_alpha(mask_rgba, mw, mh);
        /* Also detect grayscale mask stored in red channel when alpha is 255. */
        if (!mst.is_cutout_card && mw > 0 && mh > 0) {
            size_t tot = static_cast<size_t>(mw) * mh;
            size_t zc = 0, oc = 0;
            for (size_t i = 0; i < tot; ++i) {
                uint8_t r = mask_rgba[i * 4u];
                if (r < 16u) ++zc;
                else if (r > 240u) ++oc;
            }
            if ((100.0 * zc / tot) >= 5.0 && (100.0 * oc / tot) >= 10.0) {
                mst.is_cutout_card = true;
            }
        }
        free_rgba8_buf(mask_rgba);
        if (mst.is_cutout_card) alpha_stats.is_cutout_card = true;
    }

    bool auto_cutout_triggered = false;
    bool emit_alphatest = explicit_alphatest || (family == "hair");
    bool emit_twosided = explicit_twosided || (family == "hair");
    if (alpha_stats.is_cutout_card && !translucent && !disable_auto_alphatest &&
        family != "particle" && family != "ribbon" && family != "softsurface" && family != "refraction") {
        if (!emit_alphatest) auto_cutout_triggered = true;
        emit_alphatest = true;
        emit_twosided = true;
    }
    int preserve_cov = (emit_alphatest || alpha_stats.is_cutout_card || !alpha_mask_src.empty()) ? 1 : 0;

    JsonVal cooked_bimages = JsonVal::make_arr();
    std::string diffuse_ref = trim_ascii(recipe.str("diffusemap", ""));
    std::string normal_ref = trim_ascii(recipe.str("bumpmap", ""));
    std::string spec_ref = trim_ascii(recipe.str("specularmap", ""));
    std::string smooth_ref = trim_ascii(recipe.str("powermap", ""));
    std::string mask_ref;
    std::string emissive_ref;
    std::string lightatlas_ref = trim_ascii(recipe.str("lightatlas", recipe.str("lightprojectmap", "")));

    /* Track staging PNGs for 1-click VT bake as well. */
    std::string vt_albedo_png = albedo_abs;
    std::string vt_normal_png;
    std::string vt_spec_png;
    std::string vt_smooth_png;

    const bool has_mr_workflow = !mr_src.empty() || !metallic_src.empty() || recipe.has("metallic_factor");
    if (has_mr_workflow && (!albedo_abs.empty() || !mr_src.empty() || !metallic_src.empty() || !roughness_src.empty())) {
        uint8_t *mr_rgba = nullptr;
        uint32_t mr_w = 0, mr_h = 0;
        if (!mr_src.empty()) {
            std::string mr_abs = resolve_source_path(mod_dir, mr_src);
            if (!load_rgba8_u32(mr_abs.c_str(), &mr_rgba, &mr_w, &mr_h, diags)) {
                if (albedo_rgba) free_rgba8_buf(albedo_rgba);
                return fail_response(diags, "DF_WBMAT_MR_LOAD_FAILED", mr_src.c_str(),
                                     "Could not load metallic_roughness_source '" + mr_src + "'.", out_result_json);
            }
        }

        uint8_t *met_only = nullptr;
        uint32_t met_w = 0, met_h = 0;
        if (!metallic_src.empty()) {
            std::string m_abs = resolve_source_path(mod_dir, metallic_src);
            if (!load_rgba8_u32(m_abs.c_str(), &met_only, &met_w, &met_h, diags)) {
                if (mr_rgba) free_rgba8_buf(mr_rgba);
                if (albedo_rgba) free_rgba8_buf(albedo_rgba);
                return fail_response(diags, "DF_WBMAT_METALLIC_LOAD_FAILED", metallic_src.c_str(),
                                     "Could not load metallic_source '" + metallic_src + "'.", out_result_json);
            }
        }

        uint8_t *rgh_only = nullptr;
        uint32_t rgh_w = 0, rgh_h = 0;
        if (!roughness_src.empty()) {
            std::string r_abs = resolve_source_path(mod_dir, roughness_src);
            if (!load_rgba8_u32(r_abs.c_str(), &rgh_only, &rgh_w, &rgh_h, diags)) {
                if (met_only) free_rgba8_buf(met_only);
                if (mr_rgba) free_rgba8_buf(mr_rgba);
                if (albedo_rgba) free_rgba8_buf(albedo_rgba);
                return fail_response(diags, "DF_WBMAT_ROUGHNESS_LOAD_FAILED", roughness_src.c_str(),
                                     "Could not load roughness_source '" + roughness_src + "'.", out_result_json);
            }
        }

        uint32_t w = alb_w ? alb_w : (mr_w ? mr_w : (met_w ? met_w : (rgh_w ? rgh_w : 16u)));
        uint32_t h = alb_h ? alb_h : (mr_h ? mr_h : (met_h ? met_h : (rgh_h ? rgh_h : 16u)));

        double base_col[4] = { 0.8, 0.8, 0.8, 1.0 };
        parse_color4_from_json(recipe.find("base_color"), 0.8, 0.8, 0.8, 1.0, base_col);
        float metal_factor = static_cast<float>(std::clamp(recipe.num("metallic_factor", 1.0), 0.0, 1.0));
        float rough_factor = static_cast<float>(std::clamp(recipe.num("roughness_factor", 1.0), 0.0, 1.0));
        int mr_rough_ch = std::clamp(recipe.integer("roughness_channel", 1), 0, 3); /* glTF G = 1 */
        int mr_metal_ch = std::clamp(recipe.integer("metallic_channel", 2), 0, 3);  /* glTF B = 2 */

        std::vector<uint8_t> diff_px(static_cast<size_t>(w) * h * 4u);
        std::vector<uint8_t> spec_px(static_cast<size_t>(w) * h * 4u);
        std::vector<uint8_t> rgh_px(static_cast<size_t>(w) * h * 4u);
        std::vector<uint8_t> smt_px(static_cast<size_t>(w) * h * 4u);

        for (uint32_t y = 0; y < h; ++y) {
            for (uint32_t x = 0; x < w; ++x) {
                uint8_t a_px[4] = {
                    float_to_byte(static_cast<float>(base_col[0])),
                    float_to_byte(static_cast<float>(base_col[1])),
                    float_to_byte(static_cast<float>(base_col[2])),
                    float_to_byte(static_cast<float>(base_col[3]))
                };
                if (albedo_rgba) sample_rgba_nearest(albedo_rgba, alb_w, alb_h, x, y, w, h, a_px);

                float metal = recipe.has("metallic_factor") && !mr_rgba && !met_only
                              ? metal_factor : 0.0f;
                float rough = recipe.has("roughness_factor") && !mr_rgba && !rgh_only
                              ? rough_factor : 0.5f;

                if (mr_rgba) {
                    uint8_t m_px[4];
                    sample_rgba_nearest(mr_rgba, mr_w, mr_h, x, y, w, h, m_px);
                    rough = (static_cast<float>(m_px[mr_rough_ch]) / 255.0f) * rough_factor;
                    metal = (static_cast<float>(m_px[mr_metal_ch]) / 255.0f) * metal_factor;
                }
                if (met_only) {
                    uint8_t m_px[4];
                    sample_rgba_nearest(met_only, met_w, met_h, x, y, w, h, m_px);
                    metal = (static_cast<float>(m_px[0]) / 255.0f) * metal_factor;
                }
                if (rgh_only) {
                    uint8_t r_px[4];
                    sample_rgba_nearest(rgh_only, rgh_w, rgh_h, x, y, w, h, r_px);
                    rough = (static_cast<float>(r_px[0]) / 255.0f) * rough_factor;
                }

                metal = std::clamp(metal, 0.0f, 1.0f);
                rough = std::clamp(rough, 0.0f, 1.0f);

                /* Dielectric/metal PBR energy split in linear space:
                 * Diffuse = Albedo * (1 - metallic)
                 * Specular F0 = lerp(0.04, Albedo_linear, metallic)
                 */
                float lin_r = srgb_byte_to_linear(a_px[0]);
                float lin_g = srgb_byte_to_linear(a_px[1]);
                float lin_b = srgb_byte_to_linear(a_px[2]);

                float diff_r = lin_r * (1.0f - metal);
                float diff_g = lin_g * (1.0f - metal);
                float diff_b = lin_b * (1.0f - metal);

                float f0_r = 0.04f * (1.0f - metal) + lin_r * metal;
                float f0_g = 0.04f * (1.0f - metal) + lin_g * metal;
                float f0_b = 0.04f * (1.0f - metal) + lin_b * metal;

                size_t idx = (static_cast<size_t>(y) * w + x) * 4u;
                diff_px[idx + 0u] = linear_to_srgb_byte(diff_r);
                diff_px[idx + 1u] = linear_to_srgb_byte(diff_g);
                diff_px[idx + 2u] = linear_to_srgb_byte(diff_b);
                diff_px[idx + 3u] = a_px[3];

                /* DF_IMG_SPECULAR_LINEAR encodes RGB8 directly as linear specular reflectance. */
                spec_px[idx + 0u] = float_to_byte(f0_r);
                spec_px[idx + 1u] = float_to_byte(f0_g);
                spec_px[idx + 2u] = float_to_byte(f0_b);
                spec_px[idx + 3u] = 255u;

                uint8_t rb = float_to_byte(rough);
                rgh_px[idx + 0u] = rb;
                rgh_px[idx + 1u] = rb;
                rgh_px[idx + 2u] = rb;
                rgh_px[idx + 3u] = 255u;

                uint8_t sb = static_cast<uint8_t>(255u - rb);
                smt_px[idx + 0u] = sb;
                smt_px[idx + 1u] = sb;
                smt_px[idx + 2u] = sb;
                smt_px[idx + 3u] = 255u;
            }
        }

        if (mr_rgba) free_rgba8_buf(mr_rgba);
        if (met_only) free_rgba8_buf(met_only);
        if (rgh_only) free_rgba8_buf(rgh_only);

        std::string stg_diff = join_path(staging_dir, "pbr_diffuse.png");
        std::string stg_spec = join_path(staging_dir, "pbr_specular.png");
        std::string stg_rgh = join_path(staging_dir, "pbr_roughness.png");
        std::string stg_smt = join_path(staging_dir, "pbr_smoothness.png");
        ensure_parent_dirs(stg_diff);

        if (!df_image_write_png(stg_diff.c_str(), static_cast<int>(w), static_cast<int>(h), diff_px.data()) ||
            !df_image_write_png(stg_spec.c_str(), static_cast<int>(w), static_cast<int>(h), spec_px.data()) ||
            !df_image_write_png(stg_rgh.c_str(), static_cast<int>(w), static_cast<int>(h), rgh_px.data()) ||
            !df_image_write_png(stg_smt.c_str(), static_cast<int>(w), static_cast<int>(h), smt_px.data())) {
            if (albedo_rgba) free_rgba8_buf(albedo_rgba);
            return fail_response(diags, "DF_WBMAT_STAGING_PNG_FAILED", staging_dir.c_str(),
                                 "Failed writing PBR metallic-roughness staging textures.", out_result_json);
        }

        std::string out_d_rel = "images/" + name + "_d.bimage";
        std::string out_s_rel = "images/" + name + "_s.bimage";
        std::string out_g_rel = "images/" + name + "_g.bimage";
        if (!cook_bimage_helper(bus, mod_dir, stg_diff, out_d_rel, DF_IMG_ALBEDO_SRGB, preserve_cov, 0, cooked_bimages, diags) ||
            !cook_bimage_helper(bus, mod_dir, stg_spec, out_s_rel, DF_IMG_SPECULAR_LINEAR, 0, 0, cooked_bimages, diags) ||
            !cook_bimage_helper(bus, mod_dir, stg_rgh, out_g_rel, DF_IMG_ROUGHNESS_TO_SMOOTHNESS, 0, 0, cooked_bimages, diags)) {
            if (albedo_rgba) free_rgba8_buf(albedo_rgba);
            return fail_response(diags, "DF_WBMAT_PBR_COOK_FAILED", name.c_str(),
                                 "Failed cooking metallic-roughness split .bimage textures.", out_result_json);
        }

        diffuse_ref = "mods/" + salt + "/" + name + "_d.tga";
        spec_ref = "mods/" + salt + "/" + name + "_s.tga";
        smooth_ref = "mods/" + salt + "/" + name + "_g.tga";
        vt_albedo_png = stg_diff;
        vt_spec_png = stg_spec;
        vt_smooth_png = stg_smt;
    } else {
        if (!albedo_abs.empty()) {
            std::string out_d_rel = "images/" + name + "_d.bimage";
            if (!cook_bimage_helper(bus, mod_dir, albedo_abs, out_d_rel, DF_IMG_ALBEDO_SRGB, preserve_cov, 0, cooked_bimages, diags)) {
                if (albedo_rgba) free_rgba8_buf(albedo_rgba);
                return fail_response(diags, "DF_WBMAT_ALBEDO_COOK_FAILED", albedo_src.c_str(),
                                     "Failed cooking albedo .bimage.", out_result_json);
            }
            diffuse_ref = "mods/" + salt + "/" + name + "_d.tga";
            vt_albedo_png = albedo_abs;
        }
        if (!specular_src.empty()) {
            std::string s_abs = resolve_source_path(mod_dir, specular_src);
            std::string out_s_rel = "images/" + name + "_s.bimage";
            if (!cook_bimage_helper(bus, mod_dir, s_abs, out_s_rel, DF_IMG_SPECULAR_LINEAR, 0, 0, cooked_bimages, diags)) {
                if (albedo_rgba) free_rgba8_buf(albedo_rgba);
                return fail_response(diags, "DF_WBMAT_SPEC_COOK_FAILED", specular_src.c_str(),
                                     "Failed cooking specular .bimage.", out_result_json);
            }
            spec_ref = "mods/" + salt + "/" + name + "_s.tga";
            vt_spec_png = s_abs;
        }
        if (!roughness_src.empty()) {
            std::string r_abs = resolve_source_path(mod_dir, roughness_src);
            std::string out_g_rel = "images/" + name + "_g.bimage";
            if (!cook_bimage_helper(bus, mod_dir, r_abs, out_g_rel, DF_IMG_ROUGHNESS_TO_SMOOTHNESS, 0, 0, cooked_bimages, diags)) {
                if (albedo_rgba) free_rgba8_buf(albedo_rgba);
                return fail_response(diags, "DF_WBMAT_ROUGH_COOK_FAILED", roughness_src.c_str(),
                                     "Failed cooking roughness->smoothness .bimage.", out_result_json);
            }
            smooth_ref = "mods/" + salt + "/" + name + "_g.tga";
            /* Invert roughness into staging smoothness PNG if VT bake is requested. */
            if (bake_vt) {
                uint8_t *rp = nullptr;
                uint32_t rw = 0, rh = 0;
                if (load_rgba8_u32(r_abs.c_str(), &rp, &rw, &rh, nullptr)) {
                    for (size_t i = 0; i < static_cast<size_t>(rw) * rh; ++i) {
                        uint8_t s = static_cast<uint8_t>(255u - rp[i * 4u]);
                        rp[i * 4u + 0u] = rp[i * 4u + 1u] = rp[i * 4u + 2u] = s;
                        rp[i * 4u + 3u] = 255u;
                    }
                    std::string stg_smt = join_path(staging_dir, "rough_to_smooth.png");
                    ensure_parent_dirs(stg_smt);
                    if (df_image_write_png(stg_smt.c_str(), static_cast<int>(rw), static_cast<int>(rh), rp))
                        vt_smooth_png = stg_smt;
                    free_rgba8_buf(rp);
                }
            }
        } else if (!smoothness_src.empty()) {
            std::string g_abs = resolve_source_path(mod_dir, smoothness_src);
            std::string out_g_rel = "images/" + name + "_g.bimage";
            if (!cook_bimage_helper(bus, mod_dir, g_abs, out_g_rel, DF_IMG_SMOOTHNESS_LINEAR, 0, 0, cooked_bimages, diags)) {
                if (albedo_rgba) free_rgba8_buf(albedo_rgba);
                return fail_response(diags, "DF_WBMAT_SMOOTH_COOK_FAILED", smoothness_src.c_str(),
                                     "Failed cooking smoothness .bimage.", out_result_json);
            }
            smooth_ref = "mods/" + salt + "/" + name + "_g.tga";
            vt_smooth_png = g_abs;
        }
    }

    if (albedo_rgba) {
        free_rgba8_buf(albedo_rgba);
        albedo_rgba = nullptr;
    }

    /* Normal map cooking (with optional DirectX -> OpenGL green-channel Y-flip). */
    if (!normal_src.empty()) {
        std::string n_abs = resolve_source_path(mod_dir, normal_src);
        std::string out_n_rel = "images/" + name + "_n.bimage";
        if (!cook_bimage_helper(bus, mod_dir, n_abs, out_n_rel, DF_IMG_NORMAL_RG, 0,
                                flip_normal_y ? 1 : 0, cooked_bimages, diags)) {
            return fail_response(diags, "DF_WBMAT_NORMAL_COOK_FAILED", normal_src.c_str(),
                                 "Failed cooking normal .bimage.", out_result_json);
        }
        normal_ref = "mods/" + salt + "/" + name + "_n.tga";
        vt_normal_png = n_abs;
        if (bake_vt && flip_normal_y) {
            uint8_t *np = nullptr;
            uint32_t nw = 0, nh = 0;
            if (load_rgba8_u32(n_abs.c_str(), &np, &nw, &nh, nullptr)) {
                for (size_t i = 0; i < static_cast<size_t>(nw) * nh; ++i) {
                    np[i * 4u + 1u] = static_cast<uint8_t>(255u - np[i * 4u + 1u]);
                }
                std::string stg_nrm = join_path(staging_dir, "normal_yflipped.png");
                ensure_parent_dirs(stg_nrm);
                if (df_image_write_png(stg_nrm.c_str(), static_cast<int>(nw), static_cast<int>(nh), np))
                    vt_normal_png = stg_nrm;
                free_rgba8_buf(np);
            }
        }
    }

    /* Alpha mask cooking (preserve_alpha_coverage = 1). */
    if (!alpha_mask_abs.empty()) {
        std::string out_a_rel = "images/" + name + "_a.bimage";
        if (!cook_bimage_helper(bus, mod_dir, alpha_mask_abs, out_a_rel, DF_IMG_MASK_ALPHA, 1, 0, cooked_bimages, diags)) {
            return fail_response(diags, "DF_WBMAT_MASK_COOK_FAILED", alpha_mask_src.c_str(),
                                 "Failed cooking alpha mask .bimage.", out_result_json);
        }
        mask_ref = "mods/" + salt + "/" + name + "_a.tga";
    }

    /* Emissive map cooking. */
    if (!emissive_src.empty()) {
        std::string e_abs = resolve_source_path(mod_dir, emissive_src);
        std::string out_e_rel = "images/" + name + "_e.bimage";
        if (!cook_bimage_helper(bus, mod_dir, e_abs, out_e_rel, DF_IMG_ALBEDO_SRGB, 0, 0, cooked_bimages, diags)) {
            return fail_response(diags, "DF_WBMAT_EMISSIVE_COOK_FAILED", emissive_src.c_str(),
                                 "Failed cooking emissive .bimage.", out_result_json);
        }
        emissive_ref = "mods/" + salt + "/" + name + "_e.tga";
    }

    /* Light atlas cookie cooking (atlases/lights/<name>_light.bimage in BC4). */
    if (!lightatlas_src.empty()) {
        std::string la_abs = resolve_source_path(mod_dir, lightatlas_src);
        std::string out_la_rel = "atlases/lights/" + name + "_light.bimage";
        if (!cook_bimage_helper(bus, mod_dir, la_abs, out_la_rel, DF_IMG_SMOOTHNESS_LINEAR, 0, 0, cooked_bimages, diags)) {
            return fail_response(diags, "DF_WBMAT_LIGHTATLAS_COOK_FAILED", lightatlas_src.c_str(),
                                 "Failed cooking lightatlas .bimage.", out_result_json);
        }
        lightatlas_ref = "mods/" + salt + "/" + name + "_light.tga";
    }

    /* Multi-layer blend textures for 'layered' shader family. */
    std::string layermask_ref = trim_ascii(recipe.str("layermask", ""));
    if (!layermask_src.empty()) {
        std::string lm_abs = resolve_source_path(mod_dir, layermask_src);
        std::string out_lm_rel = "images/" + name + "_lmask.bimage";
        if (!cook_bimage_helper(bus, mod_dir, lm_abs, out_lm_rel, DF_IMG_MASK_ALPHA, 0, 0, cooked_bimages, diags)) {
            return fail_response(diags, "DF_WBMAT_LAYERMASK_COOK_FAILED", layermask_src.c_str(),
                                 "Failed cooking layermask .bimage.", out_result_json);
        }
        layermask_ref = "mods/" + salt + "/" + name + "_lmask.tga";
    }

    struct LayerRefs {
        std::string albedo;
        std::string normal;
        std::string smoothness;
        std::string specular;
        std::string glow;
    };
    LayerRefs layer_refs[4];
    const JsonVal *layers_arr = recipe.find("layers");
    if (family == "layered" && layers_arr && layers_arr->kind == J_ARR) {
        size_t max_l = std::min<size_t>(layers_arr->arr.size(), 4u);
        for (size_t li = 0; li < max_l; ++li) {
            const JsonVal &lj = layers_arr->arr[li];
            if (lj.kind != J_OBJ) continue;
            std::string ltag = "l" + std::to_string(li + 1);
            layer_refs[li].albedo = trim_ascii(lj.str("albedo", ""));
            layer_refs[li].normal = trim_ascii(lj.str("normal", ""));
            layer_refs[li].smoothness = trim_ascii(lj.str("smoothness", ""));
            layer_refs[li].specular = trim_ascii(lj.str("specular", ""));
            layer_refs[li].glow = trim_ascii(lj.str("glow", ""));

            std::string la_src = trim_ascii(lj.str("albedo_source", ""));
            if (!la_src.empty()) {
                std::string p = resolve_source_path(mod_dir, la_src);
                std::string rel = "images/" + name + "_" + ltag + "_d.bimage";
                if (!cook_bimage_helper(bus, mod_dir, p, rel, DF_IMG_ALBEDO_SRGB, 0, 0, cooked_bimages, diags)) {
                    return fail_response(diags, "DF_WBMAT_LAYER_COOK_FAILED", la_src.c_str(),
                                         "Failed cooking layer albedo .bimage.", out_result_json);
                }
                layer_refs[li].albedo = "mods/" + salt + "/" + name + "_" + ltag + "_d.tga";
            }
            std::string ln_src = trim_ascii(lj.str("normal_source", ""));
            if (!ln_src.empty()) {
                std::string p = resolve_source_path(mod_dir, ln_src);
                std::string rel = "images/" + name + "_" + ltag + "_n.bimage";
                if (!cook_bimage_helper(bus, mod_dir, p, rel, DF_IMG_NORMAL_RG, 0,
                                        lj.flag("flip_normal_y", flip_normal_y) ? 1 : 0, cooked_bimages, diags)) {
                    return fail_response(diags, "DF_WBMAT_LAYER_COOK_FAILED", ln_src.c_str(),
                                         "Failed cooking layer normal .bimage.", out_result_json);
                }
                layer_refs[li].normal = "mods/" + salt + "/" + name + "_" + ltag + "_n.tga";
            }
            std::string lr_src = trim_ascii(lj.str("roughness_source", ""));
            std::string lg_src = trim_ascii(lj.str("smoothness_source", ""));
            if (!lr_src.empty()) {
                std::string p = resolve_source_path(mod_dir, lr_src);
                std::string rel = "images/" + name + "_" + ltag + "_g.bimage";
                if (!cook_bimage_helper(bus, mod_dir, p, rel, DF_IMG_ROUGHNESS_TO_SMOOTHNESS, 0, 0, cooked_bimages, diags)) {
                    return fail_response(diags, "DF_WBMAT_LAYER_COOK_FAILED", lr_src.c_str(),
                                         "Failed cooking layer roughness .bimage.", out_result_json);
                }
                layer_refs[li].smoothness = "mods/" + salt + "/" + name + "_" + ltag + "_g.tga";
            } else if (!lg_src.empty()) {
                std::string p = resolve_source_path(mod_dir, lg_src);
                std::string rel = "images/" + name + "_" + ltag + "_g.bimage";
                if (!cook_bimage_helper(bus, mod_dir, p, rel, DF_IMG_SMOOTHNESS_LINEAR, 0, 0, cooked_bimages, diags)) {
                    return fail_response(diags, "DF_WBMAT_LAYER_COOK_FAILED", lg_src.c_str(),
                                         "Failed cooking layer smoothness .bimage.", out_result_json);
                }
                layer_refs[li].smoothness = "mods/" + salt + "/" + name + "_" + ltag + "_g.tga";
            }
        }
    }

    /* 1-Click Virtual-Texture (.vmtr + .mega2) HDP Family Baker. */
    std::string vt_mega2_rel;
    std::string vt_vmtr_rel;
    std::string vt_family_logical;
    double vt_vm_w = 0.0, vt_vm_h = 0.0;
    uint32_t vt_page_count = 0;

    if (bake_vt) {
        std::string vt_stem = sanitize_vt_family_stem(recipe.str("vt_family", name));
        vt_mega2_rel = "virtual-textures/" + vt_stem + "_sq1.mega2";
        vt_vmtr_rel = ".studio/sources/vt/" + vt_stem + ".vmtr";
        std::string vt_mega2_abs = join_path(mod_dir, vt_mega2_rel);
        std::string vt_vmtr_abs = join_path(mod_dir, vt_vmtr_rel);
        ensure_parent_dirs(vt_mega2_abs);
        ensure_parent_dirs(vt_vmtr_abs);

        /* Ensure all 4 source planes exist for df_cook_vt_family. */
        if (vt_albedo_png.empty() || !file_exists(vt_albedo_png)) {
            vt_albedo_png = join_path(staging_dir, "vt_fallback_albedo.png");
            if (!write_solid_staging_png(vt_albedo_png, 64, 64, 200, 200, 200, 255, diags)) {
                return fail_response(diags, "DF_WBMAT_VT_FALLBACK_FAILED", vt_albedo_png.c_str(),
                                     "Failed generating VT fallback albedo plane.", out_result_json);
            }
        }
        if (vt_normal_png.empty() || !file_exists(vt_normal_png)) {
            vt_normal_png = join_path(staging_dir, "vt_fallback_normal.png");
            if (!write_solid_staging_png(vt_normal_png, 64, 64, 128, 128, 255, 255, diags)) {
                return fail_response(diags, "DF_WBMAT_VT_FALLBACK_FAILED", vt_normal_png.c_str(),
                                     "Failed generating VT fallback normal plane.", out_result_json);
            }
        }
        if (vt_spec_png.empty() || !file_exists(vt_spec_png)) {
            vt_spec_png = join_path(staging_dir, "vt_fallback_spec.png");
            if (!write_solid_staging_png(vt_spec_png, 64, 64, 56, 56, 56, 255, diags)) {
                return fail_response(diags, "DF_WBMAT_VT_FALLBACK_FAILED", vt_spec_png.c_str(),
                                     "Failed generating VT fallback specular plane.", out_result_json);
            }
        }
        if (vt_smooth_png.empty() || !file_exists(vt_smooth_png)) {
            vt_smooth_png = join_path(staging_dir, "vt_fallback_smooth.png");
            if (!write_solid_staging_png(vt_smooth_png, 64, 64, 128, 128, 128, 255, diags)) {
                return fail_response(diags, "DF_WBMAT_VT_FALLBACK_FAILED", vt_smooth_png.c_str(),
                                     "Failed generating VT fallback smoothness plane.", out_result_json);
            }
        }

        /* Measure plane0 dimensions for virtualmapping { w/DF_MEGA2_TEXELS, h/DF_MEGA2_TEXELS, 0, 0 }. */
        uint8_t *probe_px = nullptr;
        uint32_t pw = 64, ph = 64;
        if (load_rgba8_u32(vt_albedo_png.c_str(), &probe_px, &pw, &ph, nullptr)) {
            free_rgba8_buf(probe_px);
        }
        uint32_t rw = std::min<uint32_t>(std::max<uint32_t>(pw, 1u), DF_MEGA2_SQ_TEXELS);
        uint32_t rh = std::min<uint32_t>(std::max<uint32_t>(ph, 1u), DF_MEGA2_SQ_TEXELS);
        vt_vm_w = static_cast<double>(rw) / static_cast<double>(DF_MEGA2_TEXELS);
        vt_vm_h = static_cast<double>(rh) / static_cast<double>(DF_MEGA2_TEXELS);
        vt_family_logical = "mods/" + salt + "/" + vt_stem;

        /* Pass virtualtextures/mods/<salt>/<vt_stem>_sq1.mega2 friendly logical stem. */
        std::string mat_logical = "mods/" + salt + "/" + name;
        df_cook_vt_req_t vt_req{};
        vt_req.albedo_path = vt_albedo_png.c_str();
        vt_req.normal_path = vt_normal_png.c_str();
        vt_req.specular_path = vt_spec_png.c_str();
        vt_req.smoothness_path = vt_smooth_png.c_str();
        vt_req.roughness_input = 0;
        vt_req.material_logical_path = mat_logical.c_str();
        vt_req.out_mega2_path = vt_mega2_abs.c_str();
        vt_req.out_vmtr_path = vt_vmtr_abs.c_str();

        if (!df_cook_vt_family(&vt_req, diags)) {
            return fail_response(diags, "DF_WBMAT_VT_COOK_FAILED", vt_mega2_rel.c_str(),
                                 "df_cook_vt_family failed baking .vmtr + .mega2 VT family.", out_result_json);
        }
        quiet_expect_existing_file(bus, mod_dir, vt_mega2_rel);
        quiet_expect_existing_file(bus, mod_dir, vt_vmtr_rel);

        df_vt_mega2_info_t minfo{};
        if (df_mega2_inspect_file(vt_mega2_abs.c_str(), &minfo, nullptr)) {
            vt_page_count = minfo.page_count;
        }
    }

    /* HDR color2 enforcement on basicemissive / particle / ribbon (and optional color2 on any family). */
    bool has_color2_key = recipe.has("color2") || is_emissive_color2_family(family) ||
                          family == "modelframes" || !emissive_ref.empty();
    double color2[4] = { 1.0, 1.0, 1.0, 1.0 };
    parse_color4_from_json(recipe.find("color2"), 1.0, 1.0, 1.0, 1.0, color2);
    bool color2_enforced = false;
    bool allow_zero_fx = recipe.flag("allow_zero_color2_fx_driven", false);
    if (is_emissive_color2_family(family) && !allow_zero_fx) {
        if (color2[0] <= 0.0 && color2[1] <= 0.0 && color2[2] <= 0.0) {
            double intensity = std::max(recipe.num("emissive_intensity", 1.0), 1.0);
            color2[0] = intensity;
            color2[1] = intensity;
            color2[2] = intensity;
            if (color2[3] <= 0.0) color2[3] = 1.0;
            color2_enforced = true;
        }
    }

    /* Persist normalized recipe JSON quietly before writing the cooked .decl transactionally,
     * so 1-keystroke df_coedit_undo pops materials/<name>.decl directly.
     */
    std::string recipe_text = serialize_json(recipe, true, 0);
    if (!write_sidecar_quiet(bus, mod_dir, recipe_rel, recipe_text.data(), recipe_text.size())) {
        return fail_response(diags, "DF_WBMAT_RECIPE_WRITE_FAILED", recipe_rel.c_str(),
                             "Failed persisting material recipe sidecar.", out_result_json);
    }

    /* Compose DOOM 2016 / SnapMap+ Graphics SDK material .decl text. */
    std::string surf_type = trim_ascii(recipe.str("surfacetype", ""));
    std::string videomap_path = trim_ascii(recipe.str("videomap", recipe.str("video_path", "")));
    std::string video_mode_str = to_lower_ascii(trim_ascii(recipe.str("video_loop_mode", "")));
    bool video_loop = true;
    if (recipe.has("video_loop")) video_loop = recipe.flag("video_loop", true);
    else if (video_mode_str == "clamp" || video_mode_str == "once" || video_mode_str == "false") video_loop = false;

    std::string vectorfield_fga = trim_ascii(recipe.str("vectorfield_fga", ""));

    const std::string primary_tex = !diffuse_ref.empty() ? diffuse_ref :
                                    (!emissive_ref.empty() ? emissive_ref :
                                     (!mask_ref.empty() ? mask_ref : std::string("_white")));

    std::ostringstream decl;
    decl << "{\n";

    /* NOTE: modlook.c requires 'type <look>' to be the VERY FIRST key when used!
     * 'modelframes' compiles through SnapMap+ Graphics SDK's flipbook softsurface look
     * (snapmapplus/flatframes/snapmapplus/soft/basicblendtwoside).
     */
    if (family == "layered") {
        decl << "type\tlayered\n";
    } else if (family == "particle") {
        decl << "type\tparticle\n";
    } else if (family == "ribbon") {
        decl << "type\tribbon\n";
    } else if (family == "softsurface" || family == "modelframes") {
        decl << "type\tsoftsurface\n";
    } else if (family == "refraction") {
        decl << "type\tdistortion\n";
    }

    if (family == "modelframes") {
        decl << "// doomforge_shader_family: modelframes\n";
    }
    if (!vectorfield_fga.empty()) {
        decl << "// doomforge_vectorfield_fga: " << vectorfield_fga << "\n";
    }

    if (!surf_type.empty()) {
        decl << "surfacetype\t" << surf_type << "\n";
    } else if (family == "layered" || family == "outside" || family == "skinvmtr") {
        decl << "surfacetype\tsurftype_metal\n";
    }

    /* Program bindings for native idMaterial families */
    if (family == "basicemissive") {
        decl << "stageprogram\t\"basicemissive\"\n";
    } else if (family == "skinvmtr") {
        decl << "ambientprogram\t\"" << (recipe.flag("wounds", false) ? "skinvmtrwounds" : "skinvmtr") << "\"\n";
        decl << "shadowprogram\t\"shadowvmtr\"\n";
        decl << "zprepassprogram\t\"prezdraw\"\n";
    } else if (family == "outside") {
        decl << "ambientprogram\t\"outside\"\n";
        decl << "shadowprogram\t\"shadowvmtr\"\n";
        decl << "zprepassprogram\t\"prezdraw\"\n";
    } else if (family == "hair") {
        decl << "ambientprogram\t\"hair\"\n";
        decl << "shadowprogram\t\"shadowvmtr\"\n";
        decl << "zprepassprogram\t\"prezdraw\"\n";
    }

    /* Family-specific look parameters & texture bindings */
    if (family == "particle") {
        std::string lighting = to_lower_ascii(trim_ascii(recipe.str("lighting", "unlit")));
        if (lighting != "lit" && lighting != "explosion") lighting = "unlit";
        double glow = std::max(recipe.num("glow", 1.0), 0.0);
        decl << "transmap\t\"" << primary_tex << "\"\n";
        decl << "lighting\t" << lighting << "\n";
        {
            char gbuf[32];
            std::snprintf(gbuf, sizeof(gbuf), "%.6g", glow);
            decl << "glow\t" << gbuf << "\n";
        }
        double soft_d = recipe.num("softdistance", 0.0);
        if (soft_d > 0.0) {
            char sbuf[32];
            std::snprintf(sbuf, sizeof(sbuf), "%.6g", soft_d);
            decl << "softdistance\t" << sbuf << "\n";
        }
    } else if (family == "ribbon") {
        double soft_d = recipe.num("softdistance", 8.0);
        if (soft_d <= 0.0) soft_d = 8.0; /* modlook.c requires positive softdistance */
        decl << "transmap\t\"" << primary_tex << "\"\n";
        {
            char sbuf[32];
            std::snprintf(sbuf, sizeof(sbuf), "%.6g", soft_d);
            decl << "softdistance\t" << sbuf << "\n";
        }
    } else if (family == "softsurface") {
        double soft_d = recipe.num("softdistance", 12.0);
        if (soft_d <= 0.0) soft_d = 12.0; /* modlook.c requires positive softdistance */
        decl << "transmap\t\"" << primary_tex << "\"\n";
        {
            char sbuf[32];
            std::snprintf(sbuf, sizeof(sbuf), "%.6g", soft_d);
            decl << "softdistance\t" << sbuf << "\n";
        }
    } else if (family == "modelframes") {
        int fb_cols = 2, fb_rows = 2;
        const JsonVal *fb = recipe.find("flipbook");
        if (fb && fb->kind == J_ARR && fb->arr.size() >= 2) {
            fb_cols = std::max(1, static_cast<int>(std::llround(fb->arr[0].nval)));
            fb_rows = std::max(1, static_cast<int>(std::llround(fb->arr[1].nval)));
        }
        decl << "flipbook\t{ " << fb_cols << ", " << fb_rows << " }\n";
        decl << "transmap\t\"" << primary_tex << "\"\n";
        double soft_d = recipe.num("softdistance", 0.0);
        if (soft_d > 0.0) {
            char sbuf[32];
            std::snprintf(sbuf, sizeof(sbuf), "%.6g", soft_d);
            decl << "softdistance\t" << sbuf << "\n";
        }
    } else if (family == "refraction") {
        double strength = std::max(recipe.num("strength", 0.08), 0.0);
        const std::string dist_map = !normal_ref.empty() ? normal_ref :
                                     (!diffuse_ref.empty() ? diffuse_ref : std::string("_flat"));
        decl << "transmap\t\"" << dist_map << "\"\n";
        {
            char stbuf[32];
            std::snprintf(stbuf, sizeof(stbuf), "%.6g", strength);
            decl << "strength\t" << stbuf << "\n";
        }
    } else {
        decl << "diffusemap\t\"" << primary_tex << "\"\n";
    }

    /* Emit secondary cooked maps whenever present so every cooked .bimage is bound in closure. */
    if (!diffuse_ref.empty() &&
        (family == "particle" || family == "ribbon" || family == "softsurface" ||
         (family == "refraction" && !normal_ref.empty()))) {
        if (family == "refraction") decl << "diffusemap\t\"" << diffuse_ref << "\"\n";
    }
    if (!normal_ref.empty() && !(family == "refraction" && diffuse_ref.empty())) {
        decl << "bumpmap\t\"" << normal_ref << "\"\n";
    } else if (normal_ref.empty() && (family == "skinvmtr" || family == "outside" || family == "hair")) {
        decl << "bumpmap\t\"_flat\"\n";
    }
    if (!spec_ref.empty()) {
        decl << "specularmap\t\"" << spec_ref << "\"\n";
    }
    if (!smooth_ref.empty()) {
        decl << "powermap\t\"" << smooth_ref << "\"\n";
    }
    if (!mask_ref.empty() && primary_tex != mask_ref) {
        decl << "covermap\t\"" << mask_ref << "\"\n";
    }
    if (!emissive_ref.empty() && primary_tex != emissive_ref) {
        decl << "emissivemap\t\"" << emissive_ref << "\"\n";
    }

    /* Layered 4-layer blend inputs */
    if (family == "layered") {
        if (recipe.flag("wounds", false)) {
            decl << "wounds\tyes\n";
        }
        if (!layermask_ref.empty()) {
            decl << "layermask\t\"" << layermask_ref << "\"\n";
        }
        for (int li = 0; li < 4; ++li) {
            std::string pfx = "layer" + std::to_string(li + 1);
            if (!layer_refs[li].albedo.empty())
                decl << pfx << "\t\"" << layer_refs[li].albedo << "\"\n";
            if (!layer_refs[li].normal.empty())
                decl << pfx << "normal\t\"" << layer_refs[li].normal << "\"\n";
            if (!layer_refs[li].smoothness.empty())
                decl << pfx << "smoothness\t\"" << layer_refs[li].smoothness << "\"\n";
            if (!layer_refs[li].specular.empty())
                decl << pfx << "specular\t\"" << layer_refs[li].specular << "\"\n";
            if (!layer_refs[li].glow.empty())
                decl << pfx << "glow\t\"" << layer_refs[li].glow << "\"\n";
        }
    }

    /* Cutout alpha-card & two-sided surface flags */
    if (emit_alphatest) {
        decl << "alphatest\t" << format_float(alphatest_ref, 6) << "\n";
    }
    if (translucent) {
        decl << "translucent\n";
    }
    if (emit_twosided) {
        decl << "twosided\n";
    }

    /* HDR color2 vector */
    if (has_color2_key) {
        decl << "color2\t{ "
             << format_float(color2[0], 6) << ", "
             << format_float(color2[1], 6) << ", "
             << format_float(color2[2], 6) << ", "
             << format_float(color2[3], 6) << " }\n";
    }

    /* Light atlas projection binding */
    if (!lightatlas_ref.empty()) {
        decl << "lightprojectmap\t\"" << lightatlas_ref << "\"\n";
    }

    /* Virtual Texture (.vmtr / .mega2) surface mapping keys */
    if (bake_vt && !vt_family_logical.empty()) {
        decl << "landpagefile\t\"" << vt_family_logical << "\"\n";
        decl << "usevirtualmapping\t1.000000\n";
        decl << "virtualmapping\t{ "
             << format_float(vt_vm_w, 10) << ", "
             << format_float(vt_vm_h, 10) << ", 0.0000000000, 0.0000000000 }\n";
        decl << "virtualtexturefeedbackfloat\t{ 1.000000, 2048.000000, 245760.000000, 16.000000 }\n";
    }

    /* Bink2 videoMap stage declaration (.bk2 / .bik + loop/clamp mode) */
    if (!videomap_path.empty()) {
        decl << "{\n";
        if (video_loop) {
            decl << "\tvideoMap\tloop \"" << videomap_path << "\"\n";
        } else {
            decl << "\tvideoMap\tclamp \"" << videomap_path << "\"\n";
        }
        decl << "}\n";
    }

    decl << "}\n";
    std::string cooked_decl_text = decl.str();

    /* Commit materials/<name>.decl via 3-way CST merge + undo.journal + co-edit bus. */
    size_t cst_conflicts = 0;
    if (!write_cooked_decl_transactional(bus, mod_dir, decl_rel, cooked_decl_text,
                                         "wb.material", &cst_conflicts, diags)) {
        return fail_response(diags, "DF_WBMAT_DECL_WRITE_FAILED", decl_rel.c_str(),
                             "Failed writing cooked material decl '" + decl_rel + "'.", out_result_json);
    }

    JsonVal res = JsonVal::make_obj();
    res.set("ok", JsonVal::make_bool(true));
    res.set("name", JsonVal::make_str(name));
    res.set("shader_family", JsonVal::make_str(family));
    res.set("recipe_rel_path", JsonVal::make_str(recipe_rel));
    res.set("decl_rel_path", JsonVal::make_str(decl_rel));
    res.set("cooked_bimages", std::move(cooked_bimages));
    res.set("cutout_detected", JsonVal::make_bool(alpha_stats.is_cutout_card));
    res.set("auto_alphatest_applied", JsonVal::make_bool(auto_cutout_triggered));
    res.set("alphatest", JsonVal::make_bool(emit_alphatest));
    res.set("alphatest_ref", JsonVal::make_num(alphatest_ref));
    res.set("twosided", JsonVal::make_bool(emit_twosided));
    res.set("flip_normal_y", JsonVal::make_bool(flip_normal_y));
    res.set("color2_enforced", JsonVal::make_bool(color2_enforced));
    if (has_color2_key) res.set("color2", make_color4_json(color2));
    res.set("vt_baked", JsonVal::make_bool(bake_vt));
    if (bake_vt) {
        res.set("vt_mega2_rel_path", JsonVal::make_str(vt_mega2_rel));
        res.set("vt_vmtr_rel_path", JsonVal::make_str(vt_vmtr_rel));
        res.set("vt_family", JsonVal::make_str(vt_family_logical));
        res.set("vt_page_count", JsonVal::make_num(vt_page_count));
    }
    res.set("has_videomap", JsonVal::make_bool(!videomap_path.empty()));
    if (!videomap_path.empty()) {
        res.set("videomap", JsonVal::make_str(videomap_path));
        res.set("video_loop_mode", JsonVal::make_str(video_loop ? "loop" : "clamp"));
    }
    if (!lightatlas_ref.empty()) res.set("lightprojectmap", JsonVal::make_str(lightatlas_ref));
    if (!vectorfield_fga.empty()) res.set("vectorfield_fga", JsonVal::make_str(vectorfield_fga));
    res.set("cst_conflicts", JsonVal::make_num(static_cast<double>(cst_conflicts)));
    return write_json_response(res, out_result_json);
}

} /* namespace */

int dispatch_material_workbench(df_core_ctx_t *core,
                                df_coedit_bus_t *bus,
                                const std::string &mod_dir,
                                const std::string &action,
                                const JsonVal &params,
                                char **out_result_json,
                                df_diag_list_t *diags)
{
    (void)core;
    if (action == "list_materials") {
        return handle_list_materials(mod_dir, out_result_json);
    }
    if (action == "inspect_material") {
        return handle_inspect_material(mod_dir, params, out_result_json, diags);
    }
    if (action == "save_material_recipe") {
        return handle_save_material_recipe(bus, mod_dir, params, out_result_json, diags);
    }
    if (action == "cook_material") {
        return handle_cook_material(bus, mod_dir, params, out_result_json, diags);
    }
    return fail_response(diags, "DF_WBMAT_UNKNOWN_ACTION", "",
                         "Unknown material workbench action '" + action + "'.",
                         out_result_json);
}

} /* namespace wbmf */
