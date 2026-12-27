/* stock_vt_cache.cpp -- cached offline DOOM 2016 .vmtr + _vmtr_sq1..16.mega2
 * decoder backed by df_mega2_read_cell_page and df_vt_page_decode_planes.
 * Pure 7-bit ASCII.
 */
#include "stock_vt_cache.h"
#include "../cook/image/df_image_ext.h"

#define NOMINMAX
#include <windows.h>
#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <unordered_map>

namespace df_stock_vt {

namespace {

struct VmtrRect {
    uint32_t x = 0;
    uint32_t y = 0;
    uint32_t w = 0;
    uint32_t h = 0;
};

struct CachedTex {
    uint32_t w = 0;
    uint32_t h = 0;
    std::vector<uint8_t> albedo;
    std::vector<uint8_t> emissive;
};

static std::mutex g_vt_mu;
static std::string g_cached_root;
static std::unordered_map<std::string, VmtrRect> g_rects;
static std::unordered_map<std::string, CachedTex> g_decoded;
static std::unordered_map<std::string, df_vt_mega2_info_t> g_shard_info;
static std::unordered_map<std::string, bool> g_shard_missing;

static std::string lower_slash(const std::string &in)
{
    std::string s = in;
    for (char &c : s) {
        if (c == '\\') c = '/';
        else c = (char)std::tolower((unsigned char)c);
    }
    return s;
}

static bool contains_ci(const std::string &hay, const char *needle)
{
    std::string h = lower_slash(hay);
    std::string n = lower_slash(needle);
    return h.find(n) != std::string::npos;
}

static void load_one_vmtr(const std::string &path)
{
    FILE *f = nullptr;
    if (fopen_s(&f, path.c_str(), "r") != 0 || !f) return;
    char line[1024];
    while (std::fgets(line, sizeof(line), f)) {
        int x = 0, y = 0, w = 0, h = 0, flags = 0;
        long long ts = 0, chk = 0;
        char name[192]{};
        if (sscanf_s(line, " %d %d %d %d %d %lld %lld \"%191[^\"]\"",
                     &x, &y, &w, &h, &flags, &ts, &chk, name, (unsigned)sizeof(name)) != 8) {
            continue;
        }
        if (w <= 0 || h <= 0 || x < 0 || y < 0) continue;
        std::string key = norm_stock_key(name);
        if (!key.empty()) {
            g_rects[key] = { (uint32_t)x, (uint32_t)y, (uint32_t)w, (uint32_t)h };
        }
    }
    std::fclose(f);
}

static void ensure_vmtr_index_locked(const std::string &doom_root)
{
    std::string root = doom_root;
    while (!root.empty() && (root.back() == '\\' || root.back() == '/')) root.pop_back();
    if (root == g_cached_root && !g_rects.empty()) return;
    g_cached_root = root;
    g_rects.clear();
    g_decoded.clear();
    g_shard_info.clear();
    g_shard_missing.clear();
    if (root.empty()) return;

    std::string vt_dir = root + "\\virtualtextures";
    for (char &c : vt_dir) if (c == '/') c = '\\';
    WIN32_FIND_DATAA fd{};
    HANDLE h = FindFirstFileExA((vt_dir + "\\*.vmtr").c_str(), FindExInfoBasic, &fd,
                                FindExSearchNameMatch, nullptr, 0);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
        load_one_vmtr(vt_dir + "\\" + fd.cFileName);
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static bool get_shard_info_locked(const std::string &path, df_vt_mega2_info_t &out)
{
    auto it = g_shard_info.find(path);
    if (it != g_shard_info.end()) {
        out = it->second;
        return true;
    }
    if (g_shard_missing[path]) return false;
    df_diag_list_t ign{};
    df_diag_list_init(&ign);
    df_vt_mega2_info_t info{};
    bool ok = (df_mega2_inspect_file(path.c_str(), &info, &ign) != 0);
    df_diag_list_free(&ign);
    if (!ok) {
        g_shard_missing[path] = true;
        return false;
    }
    g_shard_info[path] = info;
    out = info;
    return true;
}

static bool decode_page_at_locked(const std::string &vt_dir, uint32_t level,
                                  uint32_t gx_global, uint32_t gy_global,
                                  uint8_t out_p0[128 * 128 * 4],
                                  uint8_t out_p2[128 * 128 * 4],
                                  bool want_p2)
{
    if (level >= 10u) return false;
    uint32_t axis = 512u >> level;
    if (axis == 0u || gx_global >= axis * 4u || gy_global >= axis * 4u) return false;
    uint32_t sq = 1u + (gx_global / axis) + 4u * (gy_global / axis);
    std::string spath = vt_dir + "\\_vmtr_sq" + std::to_string(sq) + ".mega2";
    df_vt_mega2_info_t info{};
    if (!get_shard_info_locked(spath, info)) return false;

    uint32_t lx = info.levels[level].x + (gx_global % axis);
    uint32_t ly = info.levels[level].y + (gy_global % axis);
    uint8_t *page = nullptr;
    size_t page_len = 0;
    df_diag_list_t ign{};
    df_diag_list_init(&ign);
    bool got = (df_mega2_read_cell_page(spath.c_str(), level, lx, ly, &page, &page_len, &ign) != 0);
    bool ok = false;
    if (got && page && page_len >= 16u) {
        ok = (df_vt_page_decode_planes(page, page_len, out_p0, nullptr, want_p2 ? out_p2 : nullptr, &ign) != 0);
    }
    if (page) std::free(page);
    df_diag_list_free(&ign);
    return ok;
}

} /* namespace */

std::string norm_stock_key(const std::string &raw)
{
    std::string s = lower_slash(raw);
    while (!s.empty() && (s.front() == '"' || s.front() == '\'' || s.front() == ' ' || s.front() == '\t' || s.front() == '/'))
        s.erase(s.begin());
    while (!s.empty() && (s.back() == '"' || s.back() == '\'' || s.back() == ' ' || s.back() == '\t' || s.back() == ';'))
        s.pop_back();

    static const char *const kPrefixes[] = {
        "assets/generated/image/", "generated/image/",
        "assets/generated/decls/material/", "generated/decls/material/", "decls/material/",
        "assets/generated/decls/md6def/", "generated/decls/md6def/", "decls/md6def/",
        "assets/generated/decls/entitydef/", "generated/decls/entitydef/", "decls/entitydef/",
        "assets/generated/decls/snapeditorentitydef/", "generated/decls/snapeditorentitydef/", "decls/snapeditorentitydef/",
        "assets/generated/decls/weapon/", "generated/decls/weapon/", "decls/weapon/",
        "assets/generated/basemodel/md6/", "generated/basemodel/md6/",
        "assets/generated/basemodel/", "generated/basemodel/",
        "cooked/model/models/", "cooked/model/",
        "assets/generated/model/md6/", "native/generated/model/md6/", "generated/model/md6/",
        "generated/model/models/", "assets/generated/model/", "generated/model/",
        "assets/generated/skeleton/md6/", "native/generated/skeleton/md6/", "generated/skeleton/md6/",
        "assets/generated/anim/md6/", "native/cooked/anim/md6/", "generated/anim/md6/",
        ".studio/sources/models/", "materials/", "images/", "meshes/", "models/", "entities/", "animations/", "md6/"
    };
    bool changed = true;
    while (changed) {
        changed = false;
        for (const char *pre : kPrefixes) {
            size_t pl = std::strlen(pre);
            if (s.compare(0, pl, pre) == 0) {
                s.erase(0, pl);
                changed = true;
                break;
            }
        }
        if (s.compare(0, 5, "mods/") == 0) {
            size_t sl = s.find('/', 5);
            if (sl != std::string::npos) {
                s.erase(0, sl + 1);
                changed = true;
            }
        }
    }
    for (int ep = 0; ep < 2; ++ep) {
        size_t dot = s.find_last_of('.');
        if (dot == std::string::npos) break;
        std::string ext = s.substr(dot);
        if (ext == ".bimage" || ext == ".png" || ext == ".tga" || ext == ".jpg" || ext == ".bmp" ||
            ext == ".decl" || ext == ".bmodel" || ext == ".bmd6model" || ext == ".bmd6skl" ||
            ext == ".bmd6anim" || ext == ".md6mesh" || ext == ".md6skl" || ext == ".md6" ||
            ext == ".dmodel" || ext == ".pmodel" || ext == ".obj" || ext == ".glb" ||
            ext == ".gltf" || ext == ".fbx" || ext == ".lwo" || ext == ".ase") {
            s.erase(dot);
        } else {
            break;
        }
    }
    return s;
}

bool is_gui_2d_material(const std::string &decl_path, const std::string &decl_text)
{
    std::string lp = lower_slash(decl_path);
    if (lp.find("textures/guis/") != std::string::npos ||
        lp.find("entity_icons/") != std::string::npos ||
        lp.compare(0, 5, "guis/") == 0 ||
        lp.compare(0, 4, "hud/") == 0 ||
        lp.find("/hud/") != std::string::npos) {
        return true;
    }
    if (contains_ci(decl_text, "stageprogram guiblend") ||
        contains_ci(decl_text, "stageprogram\tguiblend") ||
        contains_ci(decl_text, "guiblend")) {
        return true;
    }
    return false;
}

bool decode_material_rgba8(const std::string &doom_root,
                           const std::string &material_or_tex_key,
                           uint32_t max_dim,
                           bool request_emissive,
                           uint32_t &out_w,
                           uint32_t &out_h,
                           std::vector<uint8_t> &out_albedo_rgba,
                           std::vector<uint8_t> &out_emissive_rgba)
{
    out_w = 0;
    out_h = 0;
    out_albedo_rgba.clear();
    out_emissive_rgba.clear();
    if (doom_root.empty() || material_or_tex_key.empty()) return false;
    if (max_dim < 64u) max_dim = 512u;

    std::string key = norm_stock_key(material_or_tex_key);
    if (key.empty()) return false;

    std::lock_guard<std::mutex> lock(g_vt_mu);
    ensure_vmtr_index_locked(doom_root);

    auto cit = g_decoded.find(key);
    if (cit != g_decoded.end()) {
        out_w = cit->second.w;
        out_h = cit->second.h;
        out_albedo_rgba = cit->second.albedo;
        if (request_emissive) out_emissive_rgba = cit->second.emissive;
        return out_w > 0 && out_h > 0 && !out_albedo_rgba.empty();
    }

    auto rit = g_rects.find(key);
    if (rit == g_rects.end()) {
        /* Try stripping common map suffixes (_d, _diff, _albedo, _local, _s) */
        std::string alt = key;
        static const char *const kSuffixes[] = {"_d", "_diff", "_diffuse", "_albedo", "_base", "_col"};
        for (const char *sfx : kSuffixes) {
            size_t sl = std::strlen(sfx);
            if (alt.size() > sl && alt.compare(alt.size() - sl, sl, sfx) == 0) {
                std::string stripped = alt.substr(0, alt.size() - sl);
                auto it2 = g_rects.find(stripped);
                if (it2 != g_rects.end()) { rit = it2; break; }
            }
        }
        if (rit == g_rects.end()) return false;
    }

    const VmtrRect r = rit->second;
    uint32_t level = 0;
    while (level < 8u && std::max(r.w >> level, r.h >> level) > max_dim) {
        level++;
    }
    const uint32_t out_w_loc = std::max(1u, r.w >> level);
    const uint32_t out_h_loc = std::max(1u, r.h >> level);
    const uint32_t ox = r.x >> level;
    const uint32_t oy = r.y >> level;
    const uint32_t px0 = ox / 120u;
    const uint32_t py0 = oy / 120u;
    const uint32_t px1 = (ox + out_w_loc - 1u) / 120u;
    const uint32_t py1 = (oy + out_h_loc - 1u) / 120u;

    std::string vt_dir = g_cached_root + "\\virtualtextures";
    for (char &c : vt_dir) if (c == '/') c = '\\';

    std::vector<uint8_t> albedo((size_t)out_w_loc * (size_t)out_h_loc * 4u, 0u);
    std::vector<uint8_t> emissive(request_emissive ? ((size_t)out_w_loc * (size_t)out_h_loc * 4u) : 0u, 0u);
    std::vector<uint8_t> p0(128u * 128u * 4u, 0u);
    std::vector<uint8_t> p2(128u * 128u * 4u, 0u);

    uint32_t decoded_pages = 0;
    bool any_emissive = false;
    for (uint32_t py = py0; py <= py1; ++py) {
        for (uint32_t px = px0; px <= px1; ++px) {
            bool ok = decode_page_at_locked(vt_dir, level, px, py, p0.data(), p2.data(), request_emissive);
            uint32_t fb_shift = 0;
            if (!ok) {
                /* Sparse fallback: pull quadrant from next coarser mip level */
                for (uint32_t up = 1u; up <= 3u && level + up < 9u; ++up) {
                    if (decode_page_at_locked(vt_dir, level + up, px >> up, py >> up, p0.data(), p2.data(), false)) {
                        ok = true;
                        fb_shift = up;
                        break;
                    }
                }
            }
            if (!ok) continue;
            decoded_pages++;

            uint32_t cell_x0 = px * 120u;
            uint32_t cell_y0 = py * 120u;
            uint32_t dst_x0 = (cell_x0 > ox) ? (cell_x0 - ox) : 0u;
            uint32_t dst_y0 = (cell_y0 > oy) ? (cell_y0 - oy) : 0u;
            uint32_t dst_x1 = std::min(out_w_loc, (cell_x0 + 120u > ox) ? (cell_x0 + 120u - ox) : 0u);
            uint32_t dst_y1 = std::min(out_h_loc, (cell_y0 + 120u > oy) ? (cell_y0 + 120u - oy) : 0u);

            for (uint32_t dy = dst_y0; dy < dst_y1; ++dy) {
                uint32_t ly = (oy + dy) - cell_y0;
                uint32_t sy = fb_shift ? (4u + ((ly + (py % (1u << fb_shift)) * 120u) >> fb_shift)) : (4u + ly);
                if (sy > 127u) sy = 127u;
                for (uint32_t dx = dst_x0; dx < dst_x1; ++dx) {
                    uint32_t lx = (ox + dx) - cell_x0;
                    uint32_t sx = fb_shift ? (4u + ((lx + (px % (1u << fb_shift)) * 120u) >> fb_shift)) : (4u + lx);
                    if (sx > 127u) sx = 127u;
                    const size_t si = ((size_t)sy * 128u + (size_t)sx) * 4u;
                    const size_t di = ((size_t)dy * (size_t)out_w_loc + (size_t)dx) * 4u;
                    albedo[di + 0] = p0[si + 0];
                    albedo[di + 1] = p0[si + 1];
                    albedo[di + 2] = p0[si + 2];
                    albedo[di + 3] = 255u;
                    if (request_emissive && !fb_shift) {
                        uint8_t em = p2[si + 0];
                        if (em > 4u) any_emissive = true;
                        emissive[di + 0] = (uint8_t)(((uint32_t)p0[si + 0] * (uint32_t)em) / 255u);
                        emissive[di + 1] = (uint8_t)(((uint32_t)p0[si + 1] * (uint32_t)em) / 255u);
                        emissive[di + 2] = (uint8_t)(((uint32_t)p0[si + 2] * (uint32_t)em) / 255u);
                        emissive[di + 3] = 255u;
                    }
                }
            }
        }
    }

    if (decoded_pages == 0u) return false;
    CachedTex ct;
    ct.w = out_w_loc;
    ct.h = out_h_loc;
    ct.albedo = albedo;
    if (request_emissive && any_emissive) ct.emissive = emissive;
    g_decoded[key] = ct;

    out_w = ct.w;
    out_h = ct.h;
    out_albedo_rgba = std::move(albedo);
    if (request_emissive && any_emissive) out_emissive_rgba = std::move(emissive);
    return true;
}

} /* namespace df_stock_vt */
