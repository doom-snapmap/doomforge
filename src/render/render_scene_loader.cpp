/* render_scene_loader.cpp -- Loads real DOOM 2016 mod (and warm stock) assets
 * into ScenePackage: .bmodel, .bmd6skl + .bmd6model + .bmd6anim, .dmodel, .pmodel,
 * .bimage (BC1..BC7/BC6H/RGBA8) + .mega2 VT mip tiles, .decl material/entity/weapon/module
 * bindings, BCM8 collision tris + 3D ballistic raycast probes, AAS2 navmesh areas,
 * and BSW v23 (.bswf) vector/bitmap HUD shapes.
 */
#define _CRT_SECURE_NO_WARNINGS
#include "render_internal.h"
#include "stock_vt_cache.h"
#include "../cook/swf/swf_internal.h"
extern "C" {
#include "decl_tree.h"
}

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace df_render {

namespace {

uint16_t rd_be16(const uint8_t *p) {
    return static_cast<uint16_t>((static_cast<uint16_t>(p[0]) << 8) | p[1]);
}
int16_t rd_bes16(const uint8_t *p) {
    return static_cast<int16_t>(rd_be16(p));
}
uint32_t rd_be32(const uint8_t *p) {
    return (static_cast<uint32_t>(p[0]) << 24) |
           (static_cast<uint32_t>(p[1]) << 16) |
           (static_cast<uint32_t>(p[2]) << 8)  |
            static_cast<uint32_t>(p[3]);
}
int32_t rd_bes32(const uint8_t *p) {
    return static_cast<int32_t>(rd_be32(p));
}
uint32_t rd_le32(const uint8_t *p) {
    return static_cast<uint32_t>(p[0]) |
          (static_cast<uint32_t>(p[1]) << 8) |
          (static_cast<uint32_t>(p[2]) << 16) |
          (static_cast<uint32_t>(p[3]) << 24);
}
float rd_bef32(const uint8_t *p) {
    uint32_t u = rd_be32(p);
    float f = 0.0f;
    std::memcpy(&f, &u, 4u);
    return std::isfinite(f) ? f : 0.0f;
}
float unpack_unit_u8(uint8_t b) {
    return (static_cast<float>(b) / 127.5f) - 1.0f;
}

std::string to_lower_ascii(std::string s) {
    for (char &c : s) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
        if (c == '\\') c = '/';
    }
    return s;
}

bool ends_with_ci(const std::string &s, const char *suf) {
    size_t n = s.size(), k = std::strlen(suf);
    return n >= k && _stricmp(s.c_str() + (n - k), suf) == 0;
}

bool contains_ci(const std::string &hay, const char *needle) {
    if (!needle || !needle[0]) return false;
    size_t nl = std::strlen(needle);
    if (hay.size() < nl) return false;
    for (size_t i = 0; i + nl <= hay.size(); ++i) {
        if (_strnicmp(hay.c_str() + i, needle, nl) == 0) return true;
    }
    return false;
}

bool has_word_ci(const std::string &txt, const char *word) {
    size_t wl = std::strlen(word);
    if (txt.size() < wl) return false;
    for (size_t i = 0; i + wl <= txt.size(); ++i) {
        if (_strnicmp(txt.c_str() + i, word, wl) == 0) {
            bool l_ok = (i == 0) || (!std::isalnum(static_cast<unsigned char>(txt[i - 1])) && txt[i - 1] != '_');
            bool r_ok = (i + wl == txt.size()) || (!std::isalnum(static_cast<unsigned char>(txt[i + wl])) && txt[i + wl] != '_');
            if (l_ok && r_ok) return true;
        }
    }
    return false;
}

std::string stem_of(const std::string &path) {
    std::string p = to_lower_ascii(path);
    size_t sl = p.find_last_of('/');
    if (sl != std::string::npos) p = p.substr(sl + 1);
    size_t dot = p.find('.');
    if (dot != std::string::npos) p = p.substr(0, dot);
    return p;
}

std::string normalize_asset_key(const std::string &raw) {
    std::string s = to_lower_ascii(raw);
    while (!s.empty() && (s.front() == '"' || s.front() == '\'' || s.front() == ' ' || s.front() == '\t')) s.erase(s.begin());
    while (!s.empty() && (s.back() == '"' || s.back() == '\'' || s.back() == ' ' || s.back() == '\t' || s.back() == ';')) s.pop_back();

    static const char *const kPrefixes[] = {
        "assets/generated/image/", "generated/image/",
        "assets/generated/decls/material/", "generated/decls/material/", "decls/material/",
        "assets/generated/model/md6/", "native/generated/model/md6/", "generated/model/md6/",
        "assets/generated/skeleton/md6/", "native/generated/skeleton/md6/", "generated/skeleton/md6/",
        "assets/generated/anim/md6/", "native/cooked/anim/md6/", "generated/anim/md6/",
        "materials/", "images/", "meshes/", "animations/", "md6/"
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
    size_t dot = s.find_last_of('.');
    if (dot != std::string::npos) {
        std::string ext = s.substr(dot);
        if (ext == ".bimage" || ext == ".png" || ext == ".tga" || ext == ".decl" ||
            ext == ".bmodel" || ext == ".bmd6model" || ext == ".bmd6skl" || ext == ".bmd6anim" ||
            ext == ".md6mesh" || ext == ".md6skl" || ext == ".md6") {
            s.erase(dot);
        }
    }
    return s;
}

bool read_disk_file(const std::string &path, std::vector<uint8_t> &out) {
    out.clear();
    HANDLE h = CreateFileA(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    LARGE_INTEGER sz{};
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart < 0 || sz.QuadPart > (256ll << 20)) {
        CloseHandle(h);
        return false;
    }
    size_t n = static_cast<size_t>(sz.QuadPart);
    out.resize(n);
    DWORD got = 0;
    if (n > 0 && (!ReadFile(h, out.data(), static_cast<DWORD>(n), &got, nullptr) || got != static_cast<DWORD>(n))) {
        CloseHandle(h);
        out.clear();
        return false;
    }
    CloseHandle(h);
    return true;
}

bool read_text_file(const std::string &path, std::string &out) {
    std::vector<uint8_t> b;
    if (!read_disk_file(path, b)) return false;
    out.assign(reinterpret_cast<const char *>(b.data()), b.size());
    return true;
}

struct ModFileEntry {
    std::string rel; /* forward-slash relative path */
    std::string abs; /* backslash absolute path */
};

void scan_mod_files_rec(const std::string &root, const std::string &rel_dir, std::vector<ModFileEntry> &out) {
    std::string pat = rel_dir.empty() ? (root + "\\*") : (root + "\\" + rel_dir + "\\*");
    for (char &c : pat) if (c == '/') c = '\\';

    WIN32_FIND_DATAA fd{};
    HANDLE h = FindFirstFileExA(pat.c_str(), FindExInfoBasic, &fd, FindExSearchNameMatch, nullptr, 0);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
        if (fd.cFileName[0] == '.') {
            if (_stricmp(fd.cFileName, ".git") == 0 || _stricmp(fd.cFileName, ".build") == 0) continue;
        }
        std::string child_rel = rel_dir.empty() ? std::string(fd.cFileName) : (rel_dir + "/" + fd.cFileName);
        if (_stricmp(child_rel.c_str(), ".studio/local") == 0) continue;

        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            scan_mod_files_rec(root, child_rel, out);
        } else {
            std::string abs_p = root + "\\" + child_rel;
            for (char &c : abs_p) if (c == '/') c = '\\';
            out.push_back({ child_rel, abs_p });
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

void stamp_dir_rec(const std::string &root, const std::string &rel_dir, uint64_t &hash) {
    std::string pat = rel_dir.empty() ? (root + "\\*") : (root + "\\" + rel_dir + "\\*");
    for (char &c : pat) if (c == '/') c = '\\';

    WIN32_FIND_DATAA fd{};
    HANDLE h = FindFirstFileExA(pat.c_str(), FindExInfoBasic, &fd, FindExSearchNameMatch, nullptr, 0);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
        if (fd.cFileName[0] == '.' &&
            (_stricmp(fd.cFileName, ".git") == 0 || _stricmp(fd.cFileName, ".build") == 0)) {
            continue;
        }
        std::string child_rel = rel_dir.empty() ? std::string(fd.cFileName) : (rel_dir + "/" + fd.cFileName);
        if (_stricmp(child_rel.c_str(), ".studio/local") == 0) continue;

        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            stamp_dir_rec(root, child_rel, hash);
        } else {
            for (unsigned char ch : child_rel) {
                hash ^= ch;
                hash *= 1099511628211ull;
            }
            uint64_t sz = (static_cast<uint64_t>(fd.nFileSizeHigh) << 32) | fd.nFileSizeLow;
            uint64_t wt = (static_cast<uint64_t>(fd.ftLastWriteTime.dwHighDateTime) << 32) |
                           fd.ftLastWriteTime.dwLowDateTime;
            hash ^= sz; hash *= 1099511628211ull;
            hash ^= wt; hash *= 1099511628211ull;
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

void compute_texture_stats(TextureData &td) {
    if (td.is_cubemap || td.width == 0 || td.height == 0 || td.rgba.size() < static_cast<size_t>(td.width) * td.height * 4u) {
        return;
    }
    size_t npx = static_cast<size_t>(td.width) * td.height;
    size_t zero_a = 0, opq_a = 0;
    double max_lum = 0.0;
    for (size_t i = 0; i < npx; ++i) {
        uint8_t r = td.rgba[i * 4 + 0];
        uint8_t g = td.rgba[i * 4 + 1];
        uint8_t b = td.rgba[i * 4 + 2];
        uint8_t a = td.rgba[i * 4 + 3];
        if (a < 16u) zero_a++;
        else if (a > 240u) opq_a++;
        double lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0;
        if (lum > max_lum) max_lum = lum;
    }
    td.zero_alpha_pct = static_cast<double>(zero_a) * 100.0 / static_cast<double>(npx);
    td.opaque_alpha_pct = static_cast<double>(opq_a) * 100.0 / static_cast<double>(npx);
    td.max_luminance = max_lum;
}

int parse_float_tuple(const char *s, float *out, int max_n) {
    if (!s) return 0;
    const char *p = s;
    while (*p && *p != '{' && *p != '(' && *p != '[' &&
           !std::isdigit(static_cast<unsigned char>(*p)) && *p != '-' && *p != '+') {
        if (*p == '\n') break;
        ++p;
    }
    if (*p == '{' || *p == '(' || *p == '[') ++p;
    int cnt = 0;
    while (*p && cnt < max_n) {
        while (*p && (std::isspace(static_cast<unsigned char>(*p)) || *p == ',' || *p == '=')) ++p;
        if (*p == '}' || *p == ')' || *p == ']' || *p == ';' || *p == '\0') break;
        /* Skip x = / y = / z = field labels inside braces */
        if (std::isalpha(static_cast<unsigned char>(*p))) {
            while (*p && (std::isalnum(static_cast<unsigned char>(*p)) || *p == '_')) ++p;
            while (*p && (std::isspace(static_cast<unsigned char>(*p)) || *p == '=')) ++p;
        }
        char *endp = nullptr;
        float v = std::strtof(p, &endp);
        if (!endp || endp == p) break;
        out[cnt++] = v;
        p = endp;
        while (*p == ';') ++p;
    }
    return cnt;
}

bool extract_quoted_on_line(const char *s, std::string &out) {
    const char *nl = std::strchr(s, '\n');
    const char *q1 = std::strchr(s, '"');
    if (!q1 || (nl && q1 > nl)) return false;
    const char *q2 = std::strchr(q1 + 1, '"');
    if (!q2 || (nl && q2 > nl)) return false;
    out.assign(q1 + 1, static_cast<size_t>(q2 - (q1 + 1)));
    return true;
}

bool is_grate_keyword(const std::string &s) {
    return contains_ci(s, "grate") || contains_ci(s, "railing") || contains_ci(s, "rail") ||
           contains_ci(s, "bars") || contains_ci(s, "iron_bar") || contains_ci(s, "stair") ||
           contains_ci(s, "fence") || contains_ci(s, "cage") || contains_ci(s, "catwalk") ||
           contains_ci(s, "balustrade") || contains_ci(s, "wire_mesh") || contains_ci(s, "playerclip") ||
           contains_ci(s, "actorclip");
}

void unpack_drawvert_48(const uint8_t dv[48], bool is_md6_skinned, bool is_dmodel_piece,
                        uint32_t joint_offset, const uint8_t *joint_remap, uint16_t joint_remap_len,
                        const float (*piece_coms)[3], uint32_t piece_count,
                        df_render_vertex_t &out_v)
{
    std::memset(&out_v, 0, sizeof(out_v));
    out_v.pos[0] = rd_bef32(dv + 0x00);
    out_v.pos[1] = rd_bef32(dv + 0x04);
    out_v.pos[2] = rd_bef32(dv + 0x08);
    out_v.uv0[0] = rd_bef32(dv + 0x0C);
    out_v.uv0[1] = rd_bef32(dv + 0x10);

    Vec3 n = v3_norm(Vec3{ unpack_unit_u8(dv[0x14]), unpack_unit_u8(dv[0x15]), unpack_unit_u8(dv[0x16]) });
    out_v.normal[0] = n.x; out_v.normal[1] = n.y; out_v.normal[2] = n.z;

    Vec3 t = v3_norm(Vec3{ unpack_unit_u8(dv[0x18]), unpack_unit_u8(dv[0x19]), unpack_unit_u8(dv[0x1A]) },
                     Vec3{1.0f, 0.0f, 0.0f});
    out_v.tangent[0] = t.x;
    out_v.tangent[1] = t.y;
    out_v.tangent[2] = t.z;
    out_v.tangent[3] = (dv[0x1B] & 0x80u) ? 1.0f : -1.0f;

    if (is_md6_skinned) {
        out_v.color[0] = out_v.color[1] = out_v.color[2] = out_v.color[3] = 255u;
        float w1 = static_cast<float>(dv[0x1B] & 0x7Fu) / 254.0f;
        float w2 = static_cast<float>((dv[0x17] >> 4) & 0x0Fu) / 45.0f;
        float w3 = static_cast<float>(dv[0x17] & 0x0Fu) / 60.0f;
        float w0 = std::max(0.0f, 1.0f - (w1 + w2 + w3));
        float wsum = w0 + w1 + w2 + w3;
        if (wsum > 1e-6f) { w0 /= wsum; w1 /= wsum; w2 /= wsum; w3 /= wsum; }
        else { w0 = 1.0f; w1 = w2 = w3 = 0.0f; }

        int q1 = std::clamp(static_cast<int>(w1 * 255.0f + 0.5f), 0, 255);
        int q2 = std::clamp(static_cast<int>(w2 * 255.0f + 0.5f), 0, 255);
        int q3 = std::clamp(static_cast<int>(w3 * 255.0f + 0.5f), 0, 255);
        int q0 = std::max(0, 255 - (q1 + q2 + q3));
        out_v.weights[0] = static_cast<uint8_t>(q0);
        out_v.weights[1] = static_cast<uint8_t>(q1);
        out_v.weights[2] = static_cast<uint8_t>(q2);
        out_v.weights[3] = static_cast<uint8_t>(q3);

        for (int k = 0; k < 4; ++k) {
            uint32_t j = joint_offset + static_cast<uint32_t>(dv[0x1C + k]);
            if (joint_remap && j < joint_remap_len) j = joint_remap[j];
            out_v.joints[k] = static_cast<uint8_t>(j <= 255u ? j : 0u);
        }
    } else {
        out_v.weights[0] = 255u;
        if (is_dmodel_piece) {
            uint32_t pidx = dv[0x1C];
            if (piece_coms && pidx < piece_count) {
                out_v.pos[0] += piece_coms[pidx][0];
                out_v.pos[1] += piece_coms[pidx][1];
                out_v.pos[2] += piece_coms[pidx][2];
            }
            out_v.color[0] = out_v.color[1] = out_v.color[2] = out_v.color[3] = 255u;
        } else {
            uint8_t c0 = dv[0x1C], c1 = dv[0x1D], c2 = dv[0x1E], c3 = dv[0x1F];
            if (c0 == 0 && c1 == 0 && c2 == 0 && c3 == 0) {
                c0 = c1 = c2 = c3 = 255u;
            }
            out_v.color[0] = c0; out_v.color[1] = c1; out_v.color[2] = c2; out_v.color[3] = c3;
            out_v.uv1[0] = rd_bef32(dv + 0x20);
            out_v.uv1[1] = rd_bef32(dv + 0x24);
        }
    }
}

/* Moller-Trumbore ray-triangle hitscan intersection */
bool ray_hits_triangle(Vec3 orig, Vec3 dir, const float v[3][3], float t_max, float &out_t) {
    Vec3 v0{v[0][0], v[0][1], v[0][2]};
    Vec3 v1{v[1][0], v[1][1], v[1][2]};
    Vec3 v2{v[2][0], v[2][1], v[2][2]};
    Vec3 e1 = v3_sub(v1, v0);
    Vec3 e2 = v3_sub(v2, v0);
    Vec3 pvec = v3_cross(dir, e2);
    float det = v3_dot(e1, pvec);
    if (std::fabs(det) < 1e-7f) return false;
    float inv_det = 1.0f / det;
    Vec3 tvec = v3_sub(orig, v0);
    float u = v3_dot(tvec, pvec) * inv_det;
    if (u < -1e-4f || u > 1.0001f) return false;
    Vec3 qvec = v3_cross(tvec, e1);
    float vv = v3_dot(dir, qvec) * inv_det;
    if (vv < -1e-4f || u + vv > 1.0001f) return false;
    float t = v3_dot(e2, qvec) * inv_det;
    if (t > 1e-3f && t <= t_max) {
        out_t = t;
        return true;
    }
    return false;
}

/* Minimal bit reader for SWF PlaceObject2/3 matrix decoding */
struct SwfBitReader {
    const uint8_t *d = nullptr;
    size_t len = 0;
    size_t pos = 0;
    int bit = 8;

    void align() { if (bit < 8) { pos++; bit = 8; } }
    uint32_t ubits(int n) {
        uint32_t v = 0;
        for (int i = 0; i < n; ++i) {
            if (pos >= len) return v;
            if (bit == 0) { pos++; bit = 8; if (pos >= len) return v; }
            bit--;
            v = (v << 1) | ((d[pos] >> bit) & 1u);
        }
        if (bit == 0) { pos++; bit = 8; }
        return v;
    }
    int32_t sbits(int n) {
        if (n <= 0) return 0;
        uint32_t u = ubits(n);
        if (u & (1u << (n - 1))) {
            uint32_t mask = (n >= 32) ? 0u : (~((1u << n) - 1u));
            u |= mask;
        }
        return static_cast<int32_t>(u);
    }
};

df_swf::Matrix mul_swf_mat(const df_swf::Matrix &p, const df_swf::Matrix &c) {
    df_swf::Matrix o;
    o.xx = p.xx * c.xx + p.xy * c.yx;
    o.xy = p.xx * c.xy + p.xy * c.yy;
    o.yx = p.yx * c.xx + p.yy * c.yx;
    o.yy = p.yx * c.xy + p.yy * c.yy;
    o.tx = p.xx * c.tx + p.xy * c.ty + p.tx;
    o.ty = p.yx * c.tx + p.yy * c.ty + p.ty;
    return o;
}

void emit_bsw_sprite_meshes(const df_swf::Movie &movie, const df_swf::Sprite &sp,
                            const df_swf::Matrix &parent_m, int atlas_mat_idx,
                            int white_mat_idx, int depth_bias, int recursion,
                            ScenePackage &scene)
{
    if (recursion > 8) return;
    struct PlacedItem {
        bool active = false;
        uint16_t cid = 0;
        df_swf::Matrix mat{};
    };
    std::vector<PlacedItem> display(1024);

    uint32_t f1_end = (sp.frame_offsets.size() >= 2) ? sp.frame_offsets[1] : static_cast<uint32_t>(sp.commands.size());
    if (f1_end == 0 && !sp.commands.empty()) f1_end = static_cast<uint32_t>(sp.commands.size());
    f1_end = std::min<uint32_t>(f1_end, static_cast<uint32_t>(sp.commands.size()));

    for (uint32_t ci = 0; ci < f1_end; ++ci) {
        const auto &cmd = sp.commands[ci];
        if (cmd.tag == DF_SWF_TAG_REMOVEOBJECT2 && cmd.payload.size() >= 2u) {
            uint16_t d = static_cast<uint16_t>(cmd.payload[0]) | static_cast<uint16_t>(cmd.payload[1] << 8);
            if (d < display.size()) display[d].active = false;
        } else if ((cmd.tag == DF_SWF_TAG_PLACEOBJECT2 && cmd.payload.size() >= 3u) ||
                   (cmd.tag == DF_SWF_TAG_PLACEOBJECT3 && cmd.payload.size() >= 4u)) {
            size_t p = 0;
            uint8_t f1 = cmd.payload[p++];
            uint8_t f2 = (cmd.tag == DF_SWF_TAG_PLACEOBJECT3) ? cmd.payload[p++] : 0u;
            uint16_t d = static_cast<uint16_t>(cmd.payload[p]) | static_cast<uint16_t>(cmd.payload[p + 1] << 8);
            p += 2u;
            if (d >= display.size() && d < 16384u) display.resize(static_cast<size_t>(d) + 1u);
            if (d >= display.size()) continue;

            if ((cmd.tag == DF_SWF_TAG_PLACEOBJECT3) && (f2 & 0x08u)) {
                while (p < cmd.payload.size() && cmd.payload[p] != 0u) p++;
                if (p < cmd.payload.size()) p++;
            }
            if ((f1 & 0x02u) && p + 2u <= cmd.payload.size()) {
                display[d].cid = static_cast<uint16_t>(cmd.payload[p]) | static_cast<uint16_t>(cmd.payload[p + 1] << 8);
                display[d].active = true;
                p += 2u;
            }
            if ((f1 & 0x04u) && p < cmd.payload.size()) {
                SwfBitReader br{ cmd.payload.data(), cmd.payload.size(), p, 8 };
                df_swf::Matrix m{};
                if (br.ubits(1)) {
                    int nb = static_cast<int>(br.ubits(5));
                    m.xx = static_cast<float>(br.sbits(nb)) / 65536.0f;
                    m.yy = static_cast<float>(br.sbits(nb)) / 65536.0f;
                }
                if (br.ubits(1)) {
                    int nb = static_cast<int>(br.ubits(5));
                    m.yx = static_cast<float>(br.sbits(nb)) / 65536.0f;
                    m.xy = static_cast<float>(br.sbits(nb)) / 65536.0f;
                }
                int ntr = static_cast<int>(br.ubits(5));
                if (ntr > 0) {
                    m.tx = static_cast<float>(br.sbits(ntr)) * 0.05f;
                    m.ty = static_cast<float>(br.sbits(ntr)) * 0.05f;
                }
                display[d].mat = m;
            }
        }
    }

    auto xf_pt = [](const df_swf::Matrix &m, float x, float y, float &ox, float &oy) {
        ox = m.xx * x + m.xy * y + m.tx;
        oy = m.yx * x + m.yy * y + m.ty;
    };

    for (size_t d = 0; d < display.size(); ++d) {
        if (!display[d].active) continue;
        uint16_t cid = display[d].cid;
        if (cid >= movie.dict.size()) continue;
        const auto &ent = movie.dict[cid];
        df_swf::Matrix wm = mul_swf_mat(parent_m, display[d].mat);

        if (ent.kind == DF_SWF_DICT_SPRITE) {
            emit_bsw_sprite_meshes(movie, ent.sprite, wm, atlas_mat_idx, white_mat_idx,
                                   depth_bias + static_cast<int>(d) * 16, recursion + 1, scene);
        } else if (ent.kind == DF_SWF_DICT_SHAPE || ent.kind == DF_SWF_DICT_MORPH) {
            for (const auto &fd : ent.fills) {
                if (fd.start_verts.empty() || fd.indices.size() < 3u) continue;
                DrawMesh dm;
                dm.name = "bsw_fill";
                dm.is_hud_2d = true;
                dm.hud_sort_depth = depth_bias + static_cast<int>(d);
                mat4_identity(dm.model_mat);

                bool use_bmp = (fd.style_type == 4u && atlas_mat_idx >= 0 &&
                                fd.bitmap_id < movie.dict.size() &&
                                movie.dict[fd.bitmap_id].kind == DF_SWF_DICT_IMAGE &&
                                movie.pack_image_width > 0 && movie.pack_image_height > 0);
                dm.material_idx = use_bmp ? atlas_mat_idx : white_mat_idx;

                for (const auto &sv : fd.start_verts) {
                    float px = 0.0f, py = 0.0f;
                    xf_pt(wm, sv.x, sv.y, px, py);
                    df_render_vertex_t v{};
                    v.pos[0] = px; v.pos[1] = py; v.pos[2] = 0.0f;
                    v.normal[2] = 1.0f;
                    v.tangent[0] = 1.0f; v.tangent[3] = 1.0f;
                    v.color[0] = fd.start_color.r;
                    v.color[1] = fd.start_color.g;
                    v.color[2] = fd.start_color.b;
                    v.color[3] = fd.start_color.a;
                    if (fd.style_type == 1u && !fd.gradients.empty()) {
                        v.color[0] = fd.gradients[0].start_color.r;
                        v.color[1] = fd.gradients[0].start_color.g;
                        v.color[2] = fd.gradients[0].start_color.b;
                        v.color[3] = fd.gradients[0].start_color.a;
                    }
                    if (use_bmp) {
                        const auto &ie = movie.dict[fd.bitmap_id];
                        float rx0 = ent.start_bounds.x0, ry0 = ent.start_bounds.y0;
                        float rw = std::max(1.0f, ent.start_bounds.x1 - rx0);
                        float rh = std::max(1.0f, ent.start_bounds.y1 - ry0);
                        float lu = std::clamp((sv.x - rx0) / rw, 0.0f, 1.0f);
                        float lv = std::clamp((sv.y - ry0) / rh, 0.0f, 1.0f);
                        v.uv0[0] = (static_cast<float>(ie.atlas_offset_x) + lu * static_cast<float>(ie.img_width)) /
                                   static_cast<float>(movie.pack_image_width);
                        v.uv0[1] = (static_cast<float>(ie.atlas_offset_y) + lv * static_cast<float>(ie.img_height)) /
                                   static_cast<float>(movie.pack_image_height);
                        v.color[0] = v.color[1] = v.color[2] = v.color[3] = 255u;
                    }
                    v.weights[0] = 255u;
                    dm.verts.push_back(v);
                    dm.local_bounds.expand_pt(px, py, 0.0f);
                }
                for (uint16_t idx : fd.indices) {
                    if (idx < dm.verts.size()) dm.indices.push_back(idx);
                }
                if (dm.indices.size() >= 3u) scene.hud_meshes.push_back(std::move(dm));
            }
            for (const auto &ld : ent.lines) {
                if (ld.start_verts.size() < 2u) continue;
                DrawMesh dm;
                dm.name = "bsw_line";
                dm.is_hud_2d = true;
                dm.hud_sort_depth = depth_bias + static_cast<int>(d) + 1;
                dm.material_idx = white_mat_idx;
                mat4_identity(dm.model_mat);
                float half_w = std::max(1.2f, static_cast<float>(ld.start_width) * 0.025f);

                auto add_seg = [&](df_swf::Vec2 a0, df_swf::Vec2 b0) {
                    float ax, ay, bx, by;
                    xf_pt(wm, a0.x, a0.y, ax, ay);
                    xf_pt(wm, b0.x, b0.y, bx, by);
                    float dx = bx - ax, dy = by - ay;
                    float l = std::sqrt(dx * dx + dy * dy);
                    if (l < 1e-3f) return;
                    float nx = (-dy / l) * half_w, ny = (dx / l) * half_w;
                    float q[4][2] = { {ax - nx, ay - ny}, {bx - nx, by - ny}, {bx + nx, by + ny}, {ax + nx, ay + ny} };
                    uint32_t base = static_cast<uint32_t>(dm.verts.size());
                    for (int k = 0; k < 4; ++k) {
                        df_render_vertex_t v{};
                        v.pos[0] = q[k][0]; v.pos[1] = q[k][1]; v.pos[2] = 0.0f;
                        v.normal[2] = 1.0f; v.tangent[0] = 1.0f; v.tangent[3] = 1.0f;
                        v.color[0] = ld.start_color.r; v.color[1] = ld.start_color.g;
                        v.color[2] = ld.start_color.b; v.color[3] = ld.start_color.a;
                        v.weights[0] = 255u;
                        dm.verts.push_back(v);
                        dm.local_bounds.expand_pt(v.pos[0], v.pos[1], 0.0f);
                    }
                    dm.indices.insert(dm.indices.end(), { base, base + 1, base + 2, base, base + 2, base + 3 });
                };

                if (ld.indices.size() >= 2u) {
                    for (size_t k = 0; k + 1 < ld.indices.size(); k += 2) {
                        if (ld.indices[k] < ld.start_verts.size() && ld.indices[k + 1] < ld.start_verts.size()) {
                            add_seg(ld.start_verts[ld.indices[k]], ld.start_verts[ld.indices[k + 1]]);
                        }
                    }
                } else {
                    for (size_t k = 0; k + 1 < ld.start_verts.size(); ++k) {
                        add_seg(ld.start_verts[k], ld.start_verts[k + 1]);
                    }
                }
                if (dm.indices.size() >= 3u) scene.hud_meshes.push_back(std::move(dm));
            }
        } else if (ent.kind == DF_SWF_DICT_IMAGE && atlas_mat_idx >= 0 &&
                   movie.pack_image_width > 0 && movie.pack_image_height > 0) {
            DrawMesh dm;
            dm.name = "bsw_image";
            dm.is_hud_2d = true;
            dm.hud_sort_depth = depth_bias + static_cast<int>(d);
            dm.material_idx = atlas_mat_idx;
            mat4_identity(dm.model_mat);
            float iw = static_cast<float>(std::max(1u, ent.img_width));
            float ih = static_cast<float>(std::max(1u, ent.img_height));
            float corners[4][2] = { {0, 0}, {iw, 0}, {iw, ih}, {0, ih} };
            float u0 = static_cast<float>(ent.atlas_offset_x) / static_cast<float>(movie.pack_image_width);
            float v0 = static_cast<float>(ent.atlas_offset_y) / static_cast<float>(movie.pack_image_height);
            float u1 = static_cast<float>(ent.atlas_offset_x + ent.img_width) / static_cast<float>(movie.pack_image_width);
            float v1 = static_cast<float>(ent.atlas_offset_y + ent.img_height) / static_cast<float>(movie.pack_image_height);
            float uvs[4][2] = { {u0, v0}, {u1, v0}, {u1, v1}, {u0, v1} };
            for (int k = 0; k < 4; ++k) {
                float px, py;
                xf_pt(wm, corners[k][0], corners[k][1], px, py);
                df_render_vertex_t v{};
                v.pos[0] = px; v.pos[1] = py; v.pos[2] = 0.0f;
                v.normal[2] = 1.0f; v.tangent[0] = 1.0f; v.tangent[3] = 1.0f;
                v.uv0[0] = uvs[k][0]; v.uv0[1] = uvs[k][1];
                v.color[0] = v.color[1] = v.color[2] = v.color[3] = 255u;
                v.weights[0] = 255u;
                dm.verts.push_back(v);
            }
            dm.indices = { 0, 1, 2, 0, 2, 3 };
            scene.hud_meshes.push_back(std::move(dm));
        } else if (ent.kind == DF_SWF_DICT_TEXT || ent.kind == DF_SWF_DICT_EDITTEXT) {
            df_swf::Rect r = (ent.kind == DF_SWF_DICT_TEXT) ? ent.text_bounds : ent.edit_bounds;
            df_swf::Rgba col = (ent.kind == DF_SWF_DICT_EDITTEXT) ? ent.edit_color :
                               (!ent.text_records.empty() ? ent.text_records[0].color : df_swf::Rgba{230, 240, 255, 220});
            if (r.x1 > r.x0 && r.y1 > r.y0) {
                DrawMesh dm;
                dm.name = "bsw_text";
                dm.is_hud_2d = true;
                dm.hud_sort_depth = depth_bias + static_cast<int>(d);
                dm.material_idx = white_mat_idx;
                mat4_identity(dm.model_mat);
                float corners[4][2] = { {r.x0, r.y0}, {r.x1, r.y0}, {r.x1, r.y1}, {r.x0, r.y1} };
                for (int k = 0; k < 4; ++k) {
                    float px, py;
                    xf_pt(wm, corners[k][0], corners[k][1], px, py);
                    df_render_vertex_t v{};
                    v.pos[0] = px; v.pos[1] = py; v.pos[2] = 0.0f;
                    v.normal[2] = 1.0f; v.tangent[0] = 1.0f; v.tangent[3] = 1.0f;
                    v.color[0] = col.r; v.color[1] = col.g; v.color[2] = col.b; v.color[3] = col.a;
                    v.weights[0] = 255u;
                    dm.verts.push_back(v);
                }
                dm.indices = { 0, 1, 2, 0, 2, 3 };
                scene.hud_meshes.push_back(std::move(dm));
            }
        }
    }
}

} /* namespace */

uint64_t compute_mod_tree_stamp(const char *mod_dir)
{
    if (!mod_dir || !mod_dir[0]) return 0;
    DWORD attr = GetFileAttributesA(mod_dir);
    if (attr == INVALID_FILE_ATTRIBUTES) return 0;
    uint64_t hash = 14695981039346656037ull;
    if (attr & FILE_ATTRIBUTE_DIRECTORY) {
        stamp_dir_rec(mod_dir, "", hash);
    } else {
        WIN32_FIND_DATAA fd{};
        HANDLE h = FindFirstFileA(mod_dir, &fd);
        if (h != INVALID_HANDLE_VALUE) {
            uint64_t sz = (static_cast<uint64_t>(fd.nFileSizeHigh) << 32) | fd.nFileSizeLow;
            uint64_t wt = (static_cast<uint64_t>(fd.ftLastWriteTime.dwHighDateTime) << 32) |
                           fd.ftLastWriteTime.dwLowDateTime;
            hash ^= sz; hash *= 1099511628211ull;
            hash ^= wt; hash *= 1099511628211ull;
            FindClose(h);
        }
    }
    return hash ? hash : 1ull;
}

void evaluate_rig_pose(const RigData &rig, int clip_idx, uint32_t frame,
                       SkinCbData &out_skin_cb,
                       std::vector<float> *out_world_mats16)
{
    for (int j = 0; j < 256; ++j) {
        mat4_identity(out_skin_cb.joint_mats[j]);
    }
    if (!rig.has_skl || rig.skl.num_joints == 0) {
        if (out_world_mats16) out_world_mats16->clear();
        return;
    }

    uint32_t nj = std::min<uint32_t>(rig.skl.num_joints, 256u);
    float anim_q[256][4]{};
    float anim_t[256][3]{};
    uint8_t has_r[256]{};
    uint8_t has_t[256]{};

    if (clip_idx >= 0 && static_cast<size_t>(clip_idx) < rig.clips.size()) {
        const AnimClipData &cl = rig.clips[clip_idx];
        if (!cl.raw_bytes.empty() && cl.num_frames > 0) {
            uint32_t f = std::min<uint32_t>(frame, cl.num_frames - 1u);
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            df_md6anim_decode_frame(cl.raw_bytes.data(), cl.raw_bytes.size(), f, nj,
                                    anim_q, anim_t, has_r, has_t, &ign);
            df_diag_list_free(&ign);
        }
    }

    std::vector<float> world_m(static_cast<size_t>(nj) * 16u, 0.0f);
    for (uint32_t j = 0; j < nj; ++j) {
        const df_md6skl_joint_t &sj = rig.skl.joints[j];
        const float *q = has_r[j] ? anim_q[j] : sj.local_quat;
        const float *t = has_t[j] ? anim_t[j] : sj.local_trans;
        float s[3] = { sj.local_scale[0], sj.local_scale[1], sj.local_scale[2] };
        if (std::fabs(s[0]) < 1e-5f && std::fabs(s[1]) < 1e-5f && std::fabs(s[2]) < 1e-5f) {
            s[0] = s[1] = s[2] = 1.0f;
        }
        float loc[16];
        mat4_from_trs(t, q, s, loc);

        float *wj = &world_m[static_cast<size_t>(j) * 16u];
        if (sj.parent >= 0 && static_cast<uint32_t>(sj.parent) < j) {
            mat4_mul(&world_m[static_cast<size_t>(sj.parent) * 16u], loc, wj);
        } else {
            std::memcpy(wj, loc, sizeof(loc));
        }

        float inv_b[16];
        std::memcpy(inv_b, sj.inv_bind, 12 * sizeof(float));
        inv_b[12] = 0.0f; inv_b[13] = 0.0f; inv_b[14] = 0.0f; inv_b[15] = 1.0f;
        mat4_mul(wj, inv_b, out_skin_cb.joint_mats[j]);
    }

    if (out_world_mats16) {
        *out_world_mats16 = std::move(world_m);
    }
}

bool load_scene_package(df_core_ctx_t *core, const char *mod_dir, const char *target_name,
                        ScenePackage &scene, df_diag_list_t *diags)
{
    scene = ScenePackage{};
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_NO_MOD_DIR", "", 0,
                    "mod_dir is required for offscreen rendering.");
        return false;
    }

    DWORD root_attr = GetFileAttributesA(mod_dir);
    if (root_attr == INVALID_FILE_ATTRIBUTES) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_MISSING_DIR", mod_dir, 0,
                    "Target mod directory or asset file does not exist.");
        return false;
    }

    scene.mod_dir = mod_dir;
    scene.target_name = target_name ? target_name : "";
    std::string target_key = normalize_asset_key(scene.target_name);

    std::vector<ModFileEntry> files;
    if (root_attr & FILE_ATTRIBUTE_DIRECTORY) {
        scan_mod_files_rec(mod_dir, "", files);
    } else {
        std::string fn = mod_dir;
        size_t sl = fn.find_last_of("\\/");
        std::string rel = (sl != std::string::npos) ? fn.substr(sl + 1) : fn;
        files.push_back({ rel, fn });
    }
    std::sort(files.begin(), files.end(), [](const ModFileEntry &a, const ModFileEntry &b) {
        return a.rel < b.rel;
    });

    /* 1. Read mod.json (for salt) & .studio/project.json (for template preset hint) */
    std::string project_tpl;
    for (const auto &fe : files) {
        if (_stricmp(fe.rel.c_str(), "mod.json") == 0) {
            std::string mj;
            if (read_text_file(fe.abs, mj)) {
                size_t sp = mj.find("\"salt\"");
                if (sp != std::string::npos) {
                    size_t q1 = mj.find('"', sp + 6);
                    size_t q2 = (q1 != std::string::npos) ? mj.find('"', q1 + 1) : std::string::npos;
                    if (q1 != std::string::npos && q2 != std::string::npos && q2 > q1 + 1) {
                        scene.salt = mj.substr(q1 + 1, q2 - (q1 + 1));
                    }
                }
            }
        } else if (_stricmp(fe.rel.c_str(), ".studio/project.json") == 0) {
            std::string pj;
            if (read_text_file(fe.abs, pj)) {
                size_t tp = pj.find("\"template\"");
                if (tp != std::string::npos) {
                    size_t q1 = pj.find('"', tp + 10);
                    size_t q2 = (q1 != std::string::npos) ? pj.find('"', q1 + 1) : std::string::npos;
                    if (q1 != std::string::npos && q2 != std::string::npos) {
                        project_tpl = to_lower_ascii(pj.substr(q1 + 1, q2 - (q1 + 1)));
                    }
                }
            }
        }
    }

    /* Default white translucent-capable UI material at index 0 */
    {
        MaterialDesc def_m;
        def_m.name = "__default_lit";
        def_m.family = DF_PROG_LAYERED;
        def_m.alpha_mode = 0;
        scene.materials.push_back(def_m);

        MaterialDesc hud_white;
        hud_white.name = "__hud_white";
        hud_white.family = DF_PROG_PARTICLE;
        hud_white.alpha_mode = 2;
        hud_white.twosided = true;
        hud_white.is_emissive = false;
        scene.materials.push_back(hud_white);
    }
    const int kHudWhiteMatIdx = 1;

    /* 2. Decode all .bimage, .mega2 VT mip pages, and loose .png/.tga textures */
    auto find_texture = [&](const std::string &ref) -> int {
        if (ref.empty()) return -1;
        std::string want = normalize_asset_key(ref);
        for (size_t i = 0; i < scene.textures.size(); ++i) {
            if (scene.textures[i].key == want) return static_cast<int>(i);
        }
        std::string wstem = stem_of(want);
        for (size_t i = 0; i < scene.textures.size(); ++i) {
            if (stem_of(scene.textures[i].key) == wstem) return static_cast<int>(i);
        }
        /* Stock archive fallback via df_core_stock_read if available */
        if (core && core->has_doom_install) {
            std::string cands[3] = {
                ref,
                "generated/image/" + want + ".bimage",
                want + ".bimage"
            };
            for (const auto &c : cands) {
                unsigned char *sbytes = nullptr;
                size_t slen = 0;
                if (df_core_stock_read(core, c.c_str(), &sbytes, &slen) && sbytes && slen > 42u) {
                    df_bimage_file_t bimg{};
                    df_diag_list_t ign{};
                    df_diag_list_init(&ign);
                    if (df_bimage_parse(sbytes, slen, &bimg, &ign)) {
                        uint8_t *rgba = nullptr;
                        uint32_t tw = 0, th = 0;
                        if (bimg.texture_type != DF_BIM_TT_CUBIC &&
                            df_bimage_decode_mip_rgba8(&bimg, 0, &rgba, &tw, &th, &ign) && rgba) {
                            TextureData td;
                            td.key = want;
                            td.width = tw;
                            td.height = th;
                            td.rgba.assign(rgba, rgba + static_cast<size_t>(tw) * th * 4u);
                            std::free(rgba);
                            compute_texture_stats(td);
                            df_bimage_free(&bimg);
                            df_diag_list_free(&ign);
                            std::free(sbytes);
                            scene.textures.push_back(std::move(td));
                            return static_cast<int>(scene.textures.size() - 1);
                        }
                        df_bimage_free(&bimg);
                    }
                    df_diag_list_free(&ign);
                    std::free(sbytes);
                }
            }
        }
        return -1;
    };

    for (const auto &fe : files) {
        if (ends_with_ci(fe.rel, ".bimage")) {
            std::vector<uint8_t> raw;
            if (!read_disk_file(fe.abs, raw)) continue;
            df_bimage_file_t bimg{};
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            if (df_bimage_parse(raw.data(), raw.size(), &bimg, &ign)) {
                if (bimg.texture_type == DF_BIM_TT_CUBIC && bimg.mip_record_count >= 6u) {
                    TextureData td;
                    td.key = normalize_asset_key(fe.rel);
                    td.is_cubemap = true;
                    td.width = bimg.mips[0].width;
                    td.height = bimg.mips[0].height;
                    size_t fbytes = static_cast<size_t>(td.width) * td.height * 4u;
                    td.rgba.resize(6u * fbytes, 255u);
                    bool all_ok = true;
                    for (size_t f = 0; f < 6u; ++f) {
                        uint8_t *frgba = nullptr;
                        uint32_t fw = 0, fh = 0;
                        if (df_bimage_decode_mip_rgba8(&bimg, f, &frgba, &fw, &fh, &ign) && frgba &&
                            fw == td.width && fh == td.height) {
                            std::memcpy(td.rgba.data() + f * fbytes, frgba, fbytes);
                            std::free(frgba);
                        } else {
                            if (frgba) std::free(frgba);
                            all_ok = false;
                        }
                    }
                    if (all_ok) {
                        scene.textures.push_back(std::move(td));
                        if (scene.env_cubemap_tex < 0) {
                            scene.env_cubemap_tex = static_cast<int>(scene.textures.size() - 1);
                        }
                    }
                } else if (bimg.mip_record_count >= 1u) {
                    uint8_t *rgba = nullptr;
                    uint32_t tw = 0, th = 0;
                    if (df_bimage_decode_mip_rgba8(&bimg, 0, &rgba, &tw, &th, &ign) && rgba) {
                        TextureData td;
                        td.key = normalize_asset_key(fe.rel);
                        td.width = tw;
                        td.height = th;
                        td.rgba.assign(rgba, rgba + static_cast<size_t>(tw) * th * 4u);
                        std::free(rgba);
                        compute_texture_stats(td);
                        scene.textures.push_back(std::move(td));
                    }
                }
                df_bimage_free(&bimg);
            }
            df_diag_list_free(&ign);
        } else if (ends_with_ci(fe.rel, ".mega2")) {
            df_mega2_info_t minfo{};
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            if (df_core_mega2_inspect(fe.abs.c_str(), &minfo, &ign) && minfo.num_levels > 0) {
                const struct { df_mega2_channel_t ch; const char *suf; } kChs[4] = {
                    { DF_MEGA2_CH_ALBEDO,     "_vt_albedo" },
                    { DF_MEGA2_CH_NORMAL,     "_vt_normal" },
                    { DF_MEGA2_CH_SPECULAR,   "_vt_spec" },
                    { DF_MEGA2_CH_SMOOTHNESS, "_vt_smooth" }
                };
                std::string base_k = normalize_asset_key(fe.rel);
                for (const auto &kc : kChs) {
                    for (uint32_t lv = 0; lv < minfo.num_levels; ++lv) {
                        unsigned char *trgba = nullptr;
                        int tw = 0, th = 0;
                        if (df_core_mega2_decode_tile(fe.abs.c_str(), lv, 0, 0, kc.ch, 1, &trgba, &tw, &th, &ign) &&
                            trgba && tw > 0 && th > 0) {
                            TextureData td;
                            td.key = base_k + kc.suf;
                            td.width = static_cast<uint32_t>(tw);
                            td.height = static_cast<uint32_t>(th);
                            td.rgba.assign(trgba, trgba + static_cast<size_t>(tw) * th * 4u);
                            std::free(trgba);
                            compute_texture_stats(td);
                            scene.textures.push_back(std::move(td));
                            break;
                        }
                    }
                }
            }
            df_diag_list_free(&ign);
        } else if ((ends_with_ci(fe.rel, ".png") || ends_with_ci(fe.rel, ".tga")) &&
                   !contains_ci(fe.rel, ".studio/local")) {
            uint8_t *rgba = nullptr;
            int tw = 0, th = 0;
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            if (df_image_load_rgba8(fe.abs.c_str(), &rgba, &tw, &th, &ign) && rgba && tw > 0 && th > 0) {
                std::string key = normalize_asset_key(fe.rel);
                bool exists = false;
                for (const auto &et : scene.textures) if (et.key == key) { exists = true; break; }
                if (!exists) {
                    TextureData td;
                    td.key = key;
                    td.width = static_cast<uint32_t>(tw);
                    td.height = static_cast<uint32_t>(th);
                    td.rgba.assign(rgba, rgba + static_cast<size_t>(tw) * th * 4u);
                    compute_texture_stats(td);
                    scene.textures.push_back(std::move(td));
                }
                std::free(rgba);
            }
            df_diag_list_free(&ign);
        }
    }

    /* 3. Pre-scan FX, entity parmBlocks, and Lua scripts for dynamic color2 overrides */
    bool global_color2_driver = false;
    float driven_color2_rgb[3] = { 1.0f, 1.0f, 1.0f };
    for (const auto &fe : files) {
        if (ends_with_ci(fe.rel, ".decl") || ends_with_ci(fe.rel, ".lua")) {
            std::string txt;
            if (!read_text_file(fe.abs, txt)) continue;
            if (contains_ci(txt, "color2") &&
                (contains_ci(txt, "FX_RENDERPARM") || contains_ci(txt, "render_parm") ||
                 contains_ci(txt, "renderparm") || contains_ci(txt, "parmBlock") ||
                 contains_ci(txt, "set_parm"))) {
                global_color2_driver = true;
                size_t cp = to_lower_ascii(txt).find("color2");
                if (cp != std::string::npos) {
                    float tmp[4]{};
                    if (parse_float_tuple(txt.c_str() + cp + 6, tmp, 4) >= 3 &&
                        (tmp[0] > 0.0f || tmp[1] > 0.0f || tmp[2] > 0.0f)) {
                        driven_color2_rgb[0] = tmp[0];
                        driven_color2_rgb[1] = tmp[1];
                        driven_color2_rgb[2] = tmp[2];
                    }
                }
            }
        }
    }

    /* 4. Parse Material .decl files (sh_dt_parse + line token scan) */
    int vt_alb_idx = -1, vt_nrm_idx = -1, vt_spc_idx = -1, vt_smt_idx = -1;
    for (size_t ti = 0; ti < scene.textures.size(); ++ti) {
        if (ends_with_ci(scene.textures[ti].key, "_vt_albedo")) vt_alb_idx = static_cast<int>(ti);
        else if (ends_with_ci(scene.textures[ti].key, "_vt_normal")) vt_nrm_idx = static_cast<int>(ti);
        else if (ends_with_ci(scene.textures[ti].key, "_vt_spec")) vt_spc_idx = static_cast<int>(ti);
        else if (ends_with_ci(scene.textures[ti].key, "_vt_smooth")) vt_smt_idx = static_cast<int>(ti);
    }

    bool saw_enemy_decl = false, saw_weapon_decl = false, saw_module_decl = false, saw_hud_decl = false;
    std::vector<std::string> all_fx_required_tags;
    bool saw_fx_origin_at_root = false;
    std::string fx_origin_file;

    for (const auto &fe : files) {
        if (!ends_with_ci(fe.rel, ".decl")) continue;
        std::string low_rel = to_lower_ascii(fe.rel);
        std::string txt;
        if (!read_text_file(fe.abs, txt)) continue;

        /* Parse via sh_dt_parse where brace grammar applies */
        char dt_cause[256]{};
        sh_dt *dtree = sh_dt_parse(txt.c_str(), txt.size(), dt_cause, sizeof(dt_cause));

        bool is_mat_file = (low_rel.compare(0, 10, "materials/") == 0 ||
                            contains_ci(low_rel, "decls/material/"));
        if (is_mat_file) {
            MaterialDesc md;
            md.rel_path = fe.rel;
            md.name = normalize_asset_key(fe.rel);
            if (df_stock_vt::is_gui_2d_material(fe.rel, txt)) continue;
            md.is_grate_or_railing = is_grate_keyword(fe.rel) || is_grate_keyword(txt);

            if (has_word_ci(txt, "sky") || contains_ci(txt, "snapskyboxportal")) {
                md.family = DF_PROG_SKYBOX_DEGAMMA;
                md.is_sky = true;
            } else if (has_word_ci(txt, "particle") || contains_ci(txt, "distortedclouds")) {
                md.family = DF_PROG_PARTICLE;
                md.alpha_mode = 2;
            } else if (has_word_ci(txt, "hair")) {
                md.family = DF_PROG_HAIR;
                md.alpha_mode = 1;
            } else if (has_word_ci(txt, "ribbon")) {
                md.family = DF_PROG_RIBBON;
                md.alpha_mode = 2;
            } else if (has_word_ci(txt, "modelframes")) {
                md.family = DF_PROG_MODELFRAMES;
            } else if (has_word_ci(txt, "softsurface")) {
                md.family = DF_PROG_SOFTSURFACE;
            } else if (has_word_ci(txt, "distortion") || has_word_ci(txt, "refraction") || has_word_ci(txt, "glass")) {
                md.family = DF_PROG_REFRACTION;
                md.alpha_mode = 2;
            } else {
                md.family = DF_PROG_LAYERED;
            }

            if (has_word_ci(txt, "alphatest") || has_word_ci(txt, "alpha_test") ||
                contains_ci(txt, "outsidetrans") || contains_ci(txt, "covermap")) {
                md.alpha_mode = 1;
            } else if (has_word_ci(txt, "translucent") || has_word_ci(txt, "blend") ||
                       contains_ci(txt, "basicblend")) {
                md.alpha_mode = 2;
            }

            if (has_word_ci(txt, "twosided") || has_word_ci(txt, "two_sided") || has_word_ci(txt, "nosided")) {
                md.twosided = true;
            }
            if (contains_ci(txt, "basicemissive") || contains_ci(txt, "rgb_emission")) {
                md.is_emissive = true;
            }

            /* Line-by-line texture & parameter extraction */
            size_t pos = 0;
            while (pos < txt.size()) {
                size_t eol = txt.find('\n', pos);
                std::string line = (eol == std::string::npos) ? txt.substr(pos) : txt.substr(pos, eol - pos);
                pos = (eol == std::string::npos) ? txt.size() : (eol + 1);

                size_t cmt = line.find("//");
                if (cmt != std::string::npos) line.erase(cmt);
                const char *s = line.c_str();
                while (*s && std::isspace(static_cast<unsigned char>(*s))) ++s;
                if (!*s) continue;

                const char *ke = s;
                while (*ke && (std::isalnum(static_cast<unsigned char>(*ke)) || *ke == '_')) ++ke;
                std::string key = to_lower_ascii(std::string(s, static_cast<size_t>(ke - s)));
                const char *rest = ke;
                while (*rest && (std::isspace(static_cast<unsigned char>(*rest)) || *rest == '=')) ++rest;

                std::string qval;
                bool has_q = extract_quoted_on_line(rest, qval);
                if (!has_q && *rest && *rest != '{' && *rest != '}' &&
                    !std::isdigit(static_cast<unsigned char>(*rest)) && *rest != '-' && *rest != '+') {
                    const char *ve = rest;
                    while (*ve && !std::isspace(static_cast<unsigned char>(*ve)) && *ve != ';') ++ve;
                    std::string tok(rest, static_cast<size_t>(ve - rest));
                    if (tok.find('/') != std::string::npos) {
                        qval = tok;
                        has_q = true;
                    }
                }

                if (key == "color2") {
                    float v[4]{};
                    int nf = parse_float_tuple(rest, v, 4);
                    if (nf >= 3) {
                        md.has_explicit_color2 = true;
                        md.emissive_color2[0] = v[0];
                        md.emissive_color2[1] = v[1];
                        md.emissive_color2[2] = v[2];
                        md.emissive_color2[3] = (nf >= 4 && v[3] > 0.0f) ? v[3] : 1.0f;
                    }
                } else if (key == "color" || key == "tint" || key == "albedotint" || key == "base_color") {
                    float v[4]{};
                    int nf = parse_float_tuple(rest, v, 4);
                    if (nf >= 3) {
                        md.base_color_tint[0] = v[0];
                        md.base_color_tint[1] = v[1];
                        md.base_color_tint[2] = v[2];
                        if (nf >= 4) {
                            md.base_color_tint[3] = v[3];
                            if (v[3] < 0.99f && md.alpha_mode == 0) md.alpha_mode = 2;
                        }
                    }
                } else if (key == "opacity" || key == "alpha") {
                    float v = 1.0f;
                    if (parse_float_tuple(rest, &v, 1) == 1) {
                        md.base_color_tint[3] = std::clamp(v, 0.0f, 1.0f);
                        if (v < 0.99f) md.alpha_mode = 2;
                    }
                } else if (key == "alphatest" || key == "alpha_test") {
                    float v = 0.5f;
                    if (parse_float_tuple(rest, &v, 1) == 1 && v > 0.0f && v < 1.0f) {
                        md.alphatest_ref = v;
                    }
                    md.alpha_mode = 1;
                } else if (key == "emissive_power" || key == "emissivescale" || key == "glow") {
                    float v = 1.0f;
                    if (parse_float_tuple(rest, &v, 1) == 1 && v > 0.0f) {
                        md.is_emissive = true;
                        md.emissive_color2[3] = v;
                    }
                } else if (has_q) {
                    if (key == "albedo" || key == "diffusemap" || key == "colormap" || key == "basecolor" ||
                        key == "map" || key == "image" || key == "texture" || key == "layer1" || key == "transmap") {
                        int ti = find_texture(qval);
                        if (ti >= 0) md.albedo_tex = ti;
                    } else if (key == "normal" || key == "bumpmap" || key == "normalmap") {
                        int ti = find_texture(qval);
                        if (ti >= 0) md.normal_tex = ti;
                    } else if (key == "specular" || key == "specularmap") {
                        int ti = find_texture(qval);
                        if (ti >= 0) md.spec_tex = ti;
                    } else if (key == "smoothness" || key == "smoothnessmap" || key == "powermap") {
                        int ti = find_texture(qval);
                        if (ti >= 0) md.smooth_tex = ti;
                    } else if (key == "emissive" || key == "emissivemap" || key == "glowmap") {
                        int ti = find_texture(qval);
                        if (ti >= 0) {
                            md.emissive_tex = ti;
                            if (scene.textures[ti].max_luminance > 0.02) md.is_emissive = true;
                        }
                    } else if (key == "cubemap" || key == "skybox" || key == "envmap") {
                        int ti = find_texture(qval);
                        if (ti >= 0) md.cube_tex = ti;
                    }
                }
            }

            if (md.albedo_tex < 0 && vt_alb_idx >= 0 &&
                (contains_ci(txt, "vmtr") || contains_ci(txt, "virtualtexture") || md.family == DF_PROG_LAYERED)) {
                md.albedo_tex = vt_alb_idx;
                if (md.normal_tex < 0) md.normal_tex = vt_nrm_idx;
                if (md.spec_tex < 0)   md.spec_tex = vt_spc_idx;
                if (md.smooth_tex < 0) md.smooth_tex = vt_smt_idx;
            }

            if (md.is_emissive) {
                if (!md.has_explicit_color2) {
                    md.emissive_color2[0] = md.emissive_color2[1] = md.emissive_color2[2] = 1.0f;
                    if (md.emissive_color2[3] <= 0.0f) md.emissive_color2[3] = 1.5f;
                } else if (md.emissive_color2[0] <= 0.0f &&
                           md.emissive_color2[1] <= 0.0f &&
                           md.emissive_color2[2] <= 0.0f &&
                           global_color2_driver) {
                    md.color2_dynamically_driven = true;
                    md.emissive_color2[0] = driven_color2_rgb[0];
                    md.emissive_color2[1] = driven_color2_rgb[1];
                    md.emissive_color2[2] = driven_color2_rgb[2];
                }
            }

            scene.materials.push_back(std::move(md));
        } else {
            /* Entity, Weapon, Module, HUD, FX, Wound, and Ragdoll decl classification */
            if (low_rel.compare(0, 12, "map-modules/") == 0 || contains_ci(low_rel, "snapmodule")) {
                saw_module_decl = true;
                /* Scan any explicit portal bounds in module decl */
                size_t p = 0;
                while ((p = to_lower_ascii(txt).find("portal", p)) != std::string::npos) {
                    size_t bp = to_lower_ascii(txt).find("bounds", p);
                    if (bp != std::string::npos && bp - p < 240u) {
                        float b[6]{};
                        if (parse_float_tuple(txt.c_str() + bp + 6, b, 6) == 6) {
                            Aabb3 pb;
                            pb.expand_pt(b[0], b[1], b[2]);
                            pb.expand_pt(b[3], b[4], b[5]);
                            scene.portals_512x256.push_back(pb);
                        }
                    }
                    p += 6;
                }
            } else if (low_rel.compare(0, 12, "player/huds/") == 0 || has_word_ci(txt, "type hud")) {
                saw_hud_decl = true;
            } else if (low_rel.compare(0, 8, "weapons/") == 0 || contains_ci(low_rel, "decls/weapon/") ||
                       has_word_ci(txt, "type weapon")) {
                saw_weapon_decl = true;
            } else if (low_rel.compare(0, 9, "entities/") == 0 || contains_ci(low_rel, "entitydef") ||
                       low_rel.compare(0, 17, "editor/templates/") == 0) {
                if (has_word_ci(txt, "type enemy") || contains_ci(txt, "idAI2") || contains_ci(txt, "aiBehavior")) {
                    saw_enemy_decl = true;
                } else if (has_word_ci(txt, "type weapon")) {
                    saw_weapon_decl = true;
                }

                /* Parse explicit editorBounds / editor_bounds / renderInfo.size */
                auto parse_editor_box = [&]() {
                    std::string ltxt = to_lower_ascii(txt);
                    size_t ebp = ltxt.find("editorbounds");
                    if (ebp == std::string::npos) ebp = ltxt.find("editor_bounds");
                    if (ebp != std::string::npos) {
                        float b[6]{};
                        int nf = parse_float_tuple(txt.c_str() + ebp + 12, b, 6);
                        if (nf == 6) {
                            scene.editor_aabb.reset();
                            scene.editor_aabb.expand_pt(b[0], b[1], b[2]);
                            scene.editor_aabb.expand_pt(b[3], b[4], b[5]);
                            scene.has_explicit_editor_aabb = true;
                            scene.editor_aabb_file = fe.rel;
                            return;
                        } else if (nf == 3 && b[0] > 0.0f && b[1] > 0.0f && b[2] > 0.0f) {
                            scene.editor_aabb.reset();
                            scene.editor_aabb.expand_pt(-0.5f * b[0], -0.5f * b[1], 0.0f);
                            scene.editor_aabb.expand_pt( 0.5f * b[0],  0.5f * b[1], b[2]);
                            scene.has_explicit_editor_aabb = true;
                            scene.editor_aabb_file = fe.rel;
                            return;
                        }
                    }
                    /* Also check structured sh_dt_parse tree for renderInfo { size { x y z } offset { x y z } } */
                    if (dtree) {
                        sh_dt_node *root = sh_dt_root(dtree);
                        sh_dt_node *edit = root ? sh_dt_child(root, "edit") : nullptr;
                        sh_dt_node *ri = edit ? sh_dt_child(edit, "renderInfo") : (root ? sh_dt_child(root, "renderInfo") : nullptr);
                        sh_dt_node *sz_n = ri ? sh_dt_child(ri, "size") : (root ? sh_dt_child(root, "editor_size") : nullptr);
                        if (sz_n) {
                            float sz[3] = {0, 0, 0}, off[3] = {0, 0, 0};
                            bool got_sz = false;
                            if (sz_n->val) {
                                got_sz = (parse_float_tuple(sz_n->val, sz, 3) == 3);
                            } else {
                                sh_dt_node *nx = sh_dt_child(sz_n, "x");
                                sh_dt_node *ny = sh_dt_child(sz_n, "y");
                                sh_dt_node *nz = sh_dt_child(sz_n, "z");
                                if (nx && nx->val && ny && ny->val && nz && nz->val) {
                                    sz[0] = std::strtof(nx->val, nullptr);
                                    sz[1] = std::strtof(ny->val, nullptr);
                                    sz[2] = std::strtof(nz->val, nullptr);
                                    got_sz = true;
                                }
                            }
                            sh_dt_node *of_n = ri ? sh_dt_child(ri, "offset") : (root ? sh_dt_child(root, "editor_offset") : nullptr);
                            if (of_n) {
                                if (of_n->val) {
                                    parse_float_tuple(of_n->val, off, 3);
                                } else {
                                    sh_dt_node *ox = sh_dt_child(of_n, "x");
                                    sh_dt_node *oy = sh_dt_child(of_n, "y");
                                    sh_dt_node *oz = sh_dt_child(of_n, "z");
                                    if (ox && ox->val) off[0] = std::strtof(ox->val, nullptr);
                                    if (oy && oy->val) off[1] = std::strtof(oy->val, nullptr);
                                    if (oz && oz->val) off[2] = std::strtof(oz->val, nullptr);
                                }
                            }
                            if (got_sz && sz[0] > 0.0f && sz[1] > 0.0f && sz[2] > 0.0f) {
                                scene.editor_aabb.reset();
                                scene.editor_aabb.expand_pt(off[0] - 0.5f * sz[0], off[1] - 0.5f * sz[1], off[2]);
                                scene.editor_aabb.expand_pt(off[0] + 0.5f * sz[0], off[1] + 0.5f * sz[1], off[2] + sz[2]);
                                scene.has_explicit_editor_aabb = true;
                                scene.editor_aabb_file = fe.rel;
                            }
                        }
                    }
                };
                if (!scene.has_explicit_editor_aabb) parse_editor_box();
            }

            /* Collect FX tagName / tagNames / FX_ORIGIN declarations */
            if (low_rel.compare(0, 8, "effects/") == 0 || contains_ci(low_rel, "decls/fx/") ||
                contains_ci(txt, "tagName") || contains_ci(txt, "FX_ORIGIN") || contains_ci(txt, "fx_origin")) {
                if (has_word_ci(txt, "FX_ORIGIN") || contains_ci(txt, "\"origin\"")) {
                    if (low_rel.compare(0, 8, "effects/") == 0 || contains_ci(low_rel, "decls/fx/")) {
                        if (!contains_ci(txt, "tagName")) {
                            saw_fx_origin_at_root = true;
                            fx_origin_file = fe.rel;
                        }
                    }
                }
                std::string ltxt = to_lower_ascii(txt);
                size_t p = 0;
                while ((p = ltxt.find("tagname", p)) != std::string::npos) {
                    if (p + 8 < ltxt.size() && ltxt[p + 7] == 's') {
                        size_t ob = txt.find('{', p + 8);
                        size_t cb = (ob != std::string::npos) ? txt.find('}', ob + 1) : std::string::npos;
                        if (ob != std::string::npos && cb != std::string::npos) {
                            size_t cur = ob + 1;
                            while (cur < cb) {
                                size_t q1 = txt.find('"', cur);
                                if (q1 == std::string::npos || q1 >= cb) break;
                                size_t q2 = txt.find('"', q1 + 1);
                                if (q2 == std::string::npos || q2 >= cb) break;
                                std::string tn = txt.substr(q1 + 1, q2 - (q1 + 1));
                                if (!tn.empty()) all_fx_required_tags.push_back(tn);
                                cur = q2 + 1;
                            }
                        }
                    } else {
                        std::string tn;
                        if (extract_quoted_on_line(txt.c_str() + p + 7, tn)) {
                            if (!tn.empty()) all_fx_required_tags.push_back(tn);
                            else { saw_fx_origin_at_root = true; fx_origin_file = fe.rel; }
                        }
                    }
                    p += 7;
                }
            }

            /* Parse wound3PosA..T or clippingSpheres */
            if (low_rel.compare(0, 7, "wounds/") == 0 || contains_ci(low_rel, "gore") || contains_ci(txt, "wound3Pos")) {
                size_t p = 0;
                while ((p = txt.find("wound3Pos", p)) != std::string::npos) {
                    char suf = txt[p + 9];
                    if (suf >= 'A' && suf <= 'T') {
                        int slot = suf - 'A';
                        float v[4]{};
                        if (parse_float_tuple(txt.c_str() + p + 10, v, 4) == 4 && v[3] > 0.0f) {
                            std::memcpy(scene.wound_spheres[slot], v, 16);
                            scene.active_wound_count++;
                        }
                    }
                    p += 9;
                }
            }

            /* Parse articulatedFigure ragdoll body origins for visual preview */
            if (contains_ci(low_rel, "articulatedfigure") || contains_ci(txt, "articulatedFigure")) {
                size_t p = 0;
                std::string ltxt = to_lower_ascii(txt);
                while ((p = ltxt.find("body \"", p)) != std::string::npos) {
                    size_t op = ltxt.find("origin", p);
                    size_t eb = ltxt.find('}', p);
                    if (op != std::string::npos && (eb == std::string::npos || op < eb)) {
                        float o[3]{};
                        if (parse_float_tuple(txt.c_str() + op + 6, o, 3) == 3) {
                            Aabb3 rb;
                            rb.expand_pt(o[0] - 5.0f, o[1] - 5.0f, o[2] - 5.0f);
                            rb.expand_pt(o[0] + 5.0f, o[1] + 5.0f, o[2] + 5.0f);
                            scene.ragdoll_bodies.push_back(rb);
                        }
                    }
                    p += 6;
                }
            }
        }

        if (dtree) sh_dt_free(dtree);
    }

    auto resolve_material_idx = [&](const char *mat_name) -> int {
        if (!mat_name || !mat_name[0]) {
            return 0;
        }
        std::string key = normalize_asset_key(mat_name);
        for (size_t i = 2; i < scene.materials.size(); ++i) {
            if (scene.materials[i].name == key) return static_cast<int>(i);
        }
        std::string mstem = stem_of(key);
        for (size_t i = 2; i < scene.materials.size(); ++i) {
            if (stem_of(scene.materials[i].name) == mstem) return static_cast<int>(i);
        }
        /* Synthesize a material backed by any matching texture or stock VMTR tile */
        int tidx = find_texture(mat_name);
        if (tidx < 0 && core && core->has_doom_install && core->doom_root[0]) {
            uint32_t vw = 0, vh = 0;
            std::vector<uint8_t> va, ve;
            if (df_stock_vt::decode_material_rgba8(core->doom_root, key, 512u, false, vw, vh, va, ve) &&
                vw > 0 && vh > 0 && !va.empty()) {
                TextureData td;
                td.key = key;
                td.width = vw;
                td.height = vh;
                td.rgba = std::move(va);
                compute_texture_stats(td);
                tidx = static_cast<int>(scene.textures.size());
                scene.textures.push_back(std::move(td));
            }
        }
        MaterialDesc auto_m;
        auto_m.name = key;
        auto_m.albedo_tex = tidx;
        auto_m.is_grate_or_railing = is_grate_keyword(key);
        scene.materials.push_back(std::move(auto_m));
        return static_cast<int>(scene.materials.size() - 1);
    };

    /* 5. Load MD6 Skeletons (.bmd6skl), Animations (.bmd6anim), and md6Def tags/events */
    for (const auto &fe : files) {
        if (!ends_with_ci(fe.rel, ".bmd6skl")) continue;
        std::vector<uint8_t> raw;
        if (!read_disk_file(fe.abs, raw)) continue;
        RigData rig;
        rig.skl_rel_path = fe.rel;
        rig.name = normalize_asset_key(fe.rel);
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        if (df_md6skl_parse(raw.data(), raw.size(), &rig.skl, &ign)) {
            rig.has_skl = true;
            scene.rigs.push_back(std::move(rig));
        }
        df_diag_list_free(&ign);
    }

    if (!scene.rigs.empty()) {
        scene.primary_rig_idx = 0;
    }

    /* Attach .bmd6anim clips to matching (or primary) rig */
    for (const auto &fe : files) {
        if (!ends_with_ci(fe.rel, ".bmd6anim")) continue;
        std::vector<uint8_t> raw;
        if (!read_disk_file(fe.abs, raw)) continue;
        df_md6anim_info_t ainfo{};
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        if (df_md6anim_inspect(raw.data(), raw.size(), &ainfo, &ign)) {
            int r_idx = scene.primary_rig_idx;
            std::string sk_want = normalize_asset_key(ainfo.skeleton_name);
            for (size_t ri = 0; ri < scene.rigs.size(); ++ri) {
                if (scene.rigs[ri].name == sk_want || stem_of(scene.rigs[ri].name) == stem_of(sk_want)) {
                    r_idx = static_cast<int>(ri);
                    break;
                }
            }
            if (r_idx >= 0) {
                AnimClipData cl;
                cl.rel_path = fe.rel;
                cl.name = stem_of(fe.rel);
                cl.num_frames = ainfo.num_frames;
                cl.fps = ainfo.frame_rate > 0 ? ainfo.frame_rate : 30u;
                cl.is_bringup = contains_ci(cl.name, "bringup") || contains_ci(cl.name, "equip") ||
                                contains_ci(cl.name, "draw") || contains_ci(cl.name, "intro");
                cl.is_fire = contains_ci(cl.name, "fire") || contains_ci(cl.name, "shoot") ||
                             contains_ci(cl.name, "attack") || contains_ci(cl.name, "quickdraw");
                cl.is_idle = contains_ci(cl.name, "idle") || contains_ci(cl.name, "stand");
                cl.raw_bytes = std::move(raw);
                scene.rigs[r_idx].clips.push_back(std::move(cl));
            }
        }
        df_diag_list_free(&ign);
    }

    /* Parse md6Def (.md6.decl and decls/md6def/*.decl) for bone socket tags & frame events */
    for (const auto &fe : files) {
        std::string low_rel = to_lower_ascii(fe.rel);
        if (!ends_with_ci(low_rel, ".md6.decl") && !contains_ci(low_rel, "decls/md6def/")) continue;
        std::string txt;
        if (!read_text_file(fe.abs, txt)) continue;

        bool is_snapeditor = contains_ci(low_rel, "_snapeditor");
        std::string base_rig_key = normalize_asset_key(fe.rel);
        size_t sep = base_rig_key.find("_snapeditor");
        if (sep != std::string::npos) base_rig_key.erase(sep, 11);

        int r_idx = scene.primary_rig_idx;
        for (size_t ri = 0; ri < scene.rigs.size(); ++ri) {
            if (scene.rigs[ri].name == base_rig_key || stem_of(scene.rigs[ri].name) == stem_of(base_rig_key)) {
                r_idx = static_cast<int>(ri);
                break;
            }
        }
        if (r_idx < 0) {
            RigData empty_r;
            empty_r.name = base_rig_key;
            scene.rigs.push_back(std::move(empty_r));
            r_idx = static_cast<int>(scene.rigs.size() - 1);
            if (scene.primary_rig_idx < 0) scene.primary_rig_idx = r_idx;
        }
        RigData &rig = scene.rigs[r_idx];
        if (is_snapeditor) {
            rig.has_snapeditor_md6 = true;
            rig.snapeditor_md6_file = fe.rel;
        } else {
            rig.md6_decl_file = fe.rel;
        }

        /* Parse tag "<name>" { parent "<joint>" offset (x y z) } and events */
        int depth = 0, tag_depth = -1, anim_depth = -1, ev_block_depth = -1;
        SocketTag cur_tag{};
        std::string cur_clip_name;
        size_t pos = 0;
        while (pos < txt.size()) {
            size_t eol = txt.find('\n', pos);
            std::string line = (eol == std::string::npos) ? txt.substr(pos) : txt.substr(pos, eol - pos);
            pos = (eol == std::string::npos) ? txt.size() : (eol + 1);

            size_t cmt = line.find("//");
            if (cmt != std::string::npos) line.erase(cmt);
            const char *s = line.c_str();
            while (*s && std::isspace(static_cast<unsigned char>(*s))) ++s;

            int opens = 0, closes = 0;
            bool in_q = false;
            for (const char *c = s; *c; ++c) {
                if (*c == '"') in_q = !in_q;
                else if (!in_q && *c == '{') opens++;
                else if (!in_q && *c == '}') closes++;
            }

            if (*s) {
                if (_strnicmp(s, "tag", 3) == 0 && (std::isspace(static_cast<unsigned char>(s[3])) || s[3] == '"') && opens > closes) {
                    cur_tag = SocketTag{};
                    cur_tag.decl_file = fe.rel;
                    cur_tag.is_snapeditor_rig = is_snapeditor;
                    extract_quoted_on_line(s + 3, cur_tag.name);
                    tag_depth = depth + 1;
                } else if (tag_depth > 0 && _strnicmp(s, "parent", 6) == 0) {
                    extract_quoted_on_line(s + 6, cur_tag.parent_joint);
                } else if (tag_depth > 0 && _strnicmp(s, "offset", 6) == 0) {
                    parse_float_tuple(s + 6, cur_tag.local_offset, 3);
                } else if ((_strnicmp(s, "anim", 4) == 0 && (std::isspace(static_cast<unsigned char>(s[4])) || s[4] == '"')) && opens > closes) {
                    extract_quoted_on_line(s + 4, cur_clip_name);
                    anim_depth = depth + 1;
                } else if (_strnicmp(s, "event", 5) == 0 && (std::isspace(static_cast<unsigned char>(s[5])) || s[5] == '{') && opens > closes) {
                    ev_block_depth = depth + 1;
                    cur_clip_name.clear();
                } else if (ev_block_depth > 0 && _strnicmp(s, "anim", 4) == 0 && std::isspace(static_cast<unsigned char>(s[4]))) {
                    extract_quoted_on_line(s + 4, cur_clip_name);
                } else if ((anim_depth > 0 || ev_block_depth > 0 || depth >= 2) &&
                           _strnicmp(s, "frame", 5) == 0 && std::isspace(static_cast<unsigned char>(s[5]))) {
                    char *endp = nullptr;
                    double fval = std::strtod(s + 5, &endp);
                    if (endp && endp != s + 5) {
                        /* Check inline command after frame <N> <cmd> "<arg>" */
                        const char *cp = endp;
                        while (*cp && (std::isspace(static_cast<unsigned char>(*cp)) || *cp == '{')) ++cp;
                        std::string cmd_str, arg_str;
                        const char *ce = cp;
                        while (*ce && !std::isspace(static_cast<unsigned char>(*ce)) && *ce != '"' && *ce != '}' && *ce != ';') ++ce;
                        cmd_str.assign(cp, static_cast<size_t>(ce - cp));
                        extract_quoted_on_line(ce, arg_str);

                        auto apply_ev = [&](const std::string &cname, int fr, const std::string &cmd, const std::string &arg) {
                            for (auto &cl : rig.clips) {
                                if (cname.empty() || _stricmp(cl.name.c_str(), stem_of(cname).c_str()) == 0 ||
                                    contains_ci(cname, cl.name.c_str())) {
                                    if (_stricmp(cmd.c_str(), "ae_aIPullTrigger") == 0 ||
                                        _stricmp(cmd.c_str(), "ae_fireWeapon") == 0 ||
                                        (_stricmp(cmd.c_str(), "ae_notify") == 0 &&
                                         (_stricmp(arg.c_str(), "pull_trigger") == 0 || _stricmp(arg.c_str(), "fire") == 0))) {
                                        if (cl.pull_trigger_frame < 0 || fr < cl.pull_trigger_frame) {
                                            cl.pull_trigger_frame = fr;
                                        }
                                    }
                                    if (_stricmp(cmd.c_str(), "ae_fKPoseFrame") == 0 ||
                                        _stricmp(cmd.c_str(), "ae_weaponReady") == 0 ||
                                        (_stricmp(cmd.c_str(), "ae_notify") == 0 && _stricmp(arg.c_str(), "equip_done") == 0)) {
                                        if (fr > cl.aim_ready_frame) cl.aim_ready_frame = fr;
                                    }
                                }
                            }
                        };
                        if (!cmd_str.empty()) {
                            apply_ev(cur_clip_name, static_cast<int>(fval), cmd_str, arg_str);
                        } else {
                            /* Next line in df_md6_format_decl event block is `cmd "<cmd>" ["<arg>"]` */
                            size_t next_eol = txt.find('\n', pos);
                            std::string nline = (next_eol == std::string::npos) ? txt.substr(pos) : txt.substr(pos, next_eol - pos);
                            const char *ns = nline.c_str();
                            while (*ns && std::isspace(static_cast<unsigned char>(*ns))) ++ns;
                            if (_strnicmp(ns, "cmd", 3) == 0) {
                                std::string qcmd;
                                if (extract_quoted_on_line(ns + 3, qcmd)) {
                                    const char *first_q = std::strchr(ns + 3, '"');
                                    const char *sec_q = first_q ? std::strchr(first_q + 1, '"') : nullptr;
                                    std::string qarg;
                                    if (sec_q) extract_quoted_on_line(sec_q + 1, qarg);
                                    apply_ev(cur_clip_name, static_cast<int>(fval), qcmd, qarg);
                                }
                            }
                        }
                    }
                } else if (depth == 2 && *s == '"') {
                    /* events { "<clipName>" { { frame <N> <cmd> } } } */
                    extract_quoted_on_line(s, cur_clip_name);
                }
            }

            depth += opens - closes;
            if (tag_depth > 0 && depth < tag_depth) {
                if (!cur_tag.name.empty()) {
                    if (cur_tag.parent_joint.empty() || _stricmp(cur_tag.parent_joint.c_str(), "(null)") == 0) {
                        cur_tag.parent_missing_or_null = true;
                    } else if (rig.has_skl) {
                        bool found_j = false;
                        for (uint16_t j = 0; j < rig.skl.num_joints; ++j) {
                            if (_stricmp(rig.skl.joints[j].name, cur_tag.parent_joint.c_str()) == 0) {
                                found_j = true;
                                break;
                            }
                        }
                        if (!found_j) cur_tag.parent_missing_or_null = true;
                    }
                    if (is_snapeditor) rig.snapeditor_tags.push_back(cur_tag);
                    else rig.gameplay_tags.push_back(cur_tag);
                }
                tag_depth = -1;
            }
            if (anim_depth > 0 && depth < anim_depth) { anim_depth = -1; cur_clip_name.clear(); }
            if (ev_block_depth > 0 && depth < ev_block_depth) { ev_block_depth = -1; cur_clip_name.clear(); }
        }
    }

    /* 6. Load 3D Models: .bmodel, .bmd6model, .dmodel, .pmodel (+ .obj/.gltf/.glb DCC fallback) */
    for (const auto &fe : files) {
        if (!target_key.empty() && !contains_ci(normalize_asset_key(fe.rel), target_key.c_str()) &&
            files.size() > 1u && (ends_with_ci(fe.rel, ".bmodel") || ends_with_ci(fe.rel, ".bmd6model"))) {
            /* Keep world meshes unless target_name specifically isolates a sibling model */
        }

        if (ends_with_ci(fe.rel, ".bmodel")) {
            std::vector<uint8_t> raw;
            if (!read_disk_file(fe.abs, raw)) continue;
            df_bmodel_parsed_t bm{};
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            if (df_bmodel_parse(raw.data(), raw.size(), &bm, &ign)) {
                for (uint32_t s = 0; s < bm.surface_count; ++s) {
                    const df_bmodel_surface_t &sf = bm.surfaces[s];
                    if (sf.vert_count == 0 || sf.index_count < 3u) continue;
                    DrawMesh dm;
                    dm.name = stem_of(fe.rel);
                    dm.source_file = fe.rel;
                    dm.material_idx = resolve_material_idx(sf.material);
                    mat4_identity(dm.model_mat);
                    dm.verts.resize(sf.vert_count);
                    for (uint32_t v = 0; v < sf.vert_count; ++v) {
                        unpack_drawvert_48(sf.verts_raw + static_cast<size_t>(v) * 48u,
                                           false, false, 0, nullptr, 0, nullptr, 0, dm.verts[v]);
                        dm.local_bounds.expand_pt(dm.verts[v].pos[0], dm.verts[v].pos[1], dm.verts[v].pos[2]);
                    }
                    dm.indices.resize(sf.index_count);
                    for (uint32_t k = 0; k < sf.index_count; ++k) dm.indices[k] = sf.indices[k];
                    scene.visual_bounds.expand_aabb(dm.local_bounds);
                    scene.world_meshes.push_back(std::move(dm));
                }
                df_bmodel_free(&bm);
            }
            df_diag_list_free(&ign);
        } else if (ends_with_ci(fe.rel, ".bmd6model")) {
            /* Skip duplicate *_snapeditor.bmd6model if primary gameplay .bmd6model is also present */
            if (contains_ci(fe.rel, "_snapeditor")) {
                bool has_main = false;
                for (const auto &o : files) {
                    if (ends_with_ci(o.rel, ".bmd6model") && !contains_ci(o.rel, "_snapeditor")) {
                        has_main = true;
                        break;
                    }
                }
                if (has_main) continue;
            }
            std::vector<uint8_t> raw;
            if (!read_disk_file(fe.abs, raw)) continue;
            df_md6mesh_parsed_t mm{};
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            if (df_md6mesh_parse(raw.data(), raw.size(), &mm, &ign)) {
                int r_idx = scene.primary_rig_idx;
                std::string sk_want = normalize_asset_key(mm.skeleton_name);
                for (size_t ri = 0; ri < scene.rigs.size(); ++ri) {
                    if (scene.rigs[ri].name == sk_want || stem_of(scene.rigs[ri].name) == stem_of(sk_want)) {
                        r_idx = static_cast<int>(ri);
                        break;
                    }
                }
                for (uint32_t m = 0; m < mm.mesh_count; ++m) {
                    const df_md6mesh_surface_t &sf = mm.meshes[m];
                    if (sf.num_verts == 0 || sf.num_tris == 0) continue;
                    DrawMesh dm;
                    dm.name = sf.name[0] ? sf.name : stem_of(fe.rel);
                    dm.source_file = fe.rel;
                    dm.material_idx = resolve_material_idx(sf.material);
                    dm.skinned = (r_idx >= 0 && scene.rigs[r_idx].has_skl);
                    dm.rig_idx = r_idx;
                    mat4_identity(dm.model_mat);
                    dm.verts.resize(sf.num_verts);
                    for (uint32_t v = 0; v < sf.num_verts; ++v) {
                        unpack_drawvert_48(sf.verts_raw + static_cast<size_t>(v) * 48u,
                                           true, false, sf.joint_offset, mm.joint_remap, mm.joint_remap_len,
                                           nullptr, 0, dm.verts[v]);
                        dm.local_bounds.expand_pt(dm.verts[v].pos[0], dm.verts[v].pos[1], dm.verts[v].pos[2]);
                    }
                    dm.indices.resize(static_cast<size_t>(sf.num_tris) * 3u);
                    for (uint32_t k = 0; k < sf.num_tris * 3u; ++k) dm.indices[k] = sf.indices[k];
                    scene.visual_bounds.expand_aabb(dm.local_bounds);
                    scene.world_meshes.push_back(std::move(dm));
                }
                df_md6mesh_free(&mm);
            }
            df_diag_list_free(&ign);
        } else if (ends_with_ci(fe.rel, ".dmodel")) {
            std::vector<uint8_t> raw;
            if (!read_disk_file(fe.abs, raw)) continue;
            df_dmodel_info_t dinfo{};
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            if (df_dmodel_inspect(raw.data(), raw.size(), &dinfo, &ign)) {
                /* Walk to piece 3x4 COM transforms & surfaces */
                size_t o = 36u;
                uint32_t nh = rd_be32(raw.data() + o);
                o += 4u + static_cast<size_t>(nh) * 0x600u;
                uint32_t nm = rd_be32(raw.data() + o);
                o += 4u;
                for (uint32_t i = 0; i < nm; ++i) {
                    uint32_t sl = rd_le32(raw.data() + o);
                    o += 4u + sl;
                }
                uint32_t nx = rd_be32(raw.data() + o);
                o += 4u;
                float (*coms)[3] = static_cast<float (*)[3]>(std::calloc(nx ? nx : 1u, sizeof(*coms)));
                for (uint32_t i = 0; i < nx; ++i) {
                    const uint8_t *xf = raw.data() + o + static_cast<size_t>(i) * 48u;
                    coms[i][0] = rd_bef32(xf + 12u);
                    coms[i][1] = rd_bef32(xf + 28u);
                    coms[i][2] = rd_bef32(xf + 44u);
                }
                o += static_cast<size_t>(nx) * 48u;
                uint32_t ns = rd_be32(raw.data() + o);
                o += 4u;
                for (uint32_t s = 0; s < ns; ++s) {
                    uint32_t sl = rd_le32(raw.data() + o);
                    o += 4u;
                    std::string mat_str(reinterpret_cast<const char *>(raw.data() + o), sl);
                    o += sl;
                    uint32_t nv = rd_be32(raw.data() + o + 8u);
                    uint32_t ni = rd_be32(raw.data() + o + 12u);
                    o += 16u;
                    DrawMesh dm;
                    dm.name = stem_of(fe.rel);
                    dm.source_file = fe.rel;
                    dm.material_idx = resolve_material_idx(mat_str.c_str());
                    mat4_identity(dm.model_mat);
                    dm.verts.resize(nv);
                    for (uint32_t v = 0; v < nv; ++v) {
                        unpack_drawvert_48(raw.data() + o + static_cast<size_t>(v) * 48u,
                                           false, true, 0, nullptr, 0, coms, nx, dm.verts[v]);
                        dm.local_bounds.expand_pt(dm.verts[v].pos[0], dm.verts[v].pos[1], dm.verts[v].pos[2]);
                    }
                    const uint8_t *ib = raw.data() + o + static_cast<size_t>(nv) * 48u;
                    dm.indices.resize(ni);
                    for (uint32_t k = 0; k < ni; ++k) dm.indices[k] = rd_be16(ib + static_cast<size_t>(k) * 2u);
                    o += static_cast<size_t>(nv) * 48u + static_cast<size_t>(ni) * 2u;
                    scene.visual_bounds.expand_aabb(dm.local_bounds);
                    scene.world_meshes.push_back(std::move(dm));
                }
                std::free(coms);
            }
            df_diag_list_free(&ign);
        } else if (ends_with_ci(fe.rel, ".pmodel")) {
            std::vector<uint8_t> raw;
            if (!read_disk_file(fe.abs, raw)) continue;
            df_pmodel_info_t pinfo{};
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            if (df_pmodel_inspect(raw.data(), raw.size(), &pinfo, &ign) && pinfo.quad_count > 0) {
                DrawMesh dm;
                dm.name = stem_of(fe.rel);
                dm.source_file = fe.rel;
                dm.material_idx = 0;
                mat4_identity(dm.model_mat);
                dm.verts.resize(pinfo.vert_count);
                for (uint32_t v = 0; v < pinfo.vert_count; ++v) {
                    unpack_drawvert_48(raw.data() + 12u + static_cast<size_t>(v) * 48u,
                                       false, false, 0, nullptr, 0, nullptr, 0, dm.verts[v]);
                    dm.local_bounds.expand_pt(dm.verts[v].pos[0], dm.verts[v].pos[1], dm.verts[v].pos[2]);
                }
                for (uint32_t q = 0; q < pinfo.quad_count; ++q) {
                    uint32_t b = q * 4u;
                    dm.indices.insert(dm.indices.end(), { b + 0, b + 1, b + 3, b + 0, b + 3, b + 2 });
                }
                scene.visual_bounds.expand_aabb(dm.local_bounds);
                scene.world_meshes.push_back(std::move(dm));
            }
            df_diag_list_free(&ign);
        }
    }

    /* Fallback to raw DCC scene files (.obj/.gltf/.glb/.fbx) if no cooked binary meshes were found */
    if (scene.world_meshes.empty()) {
        for (const auto &fe : files) {
            if (ends_with_ci(fe.rel, ".obj") || ends_with_ci(fe.rel, ".gltf") ||
                ends_with_ci(fe.rel, ".glb") || ends_with_ci(fe.rel, ".fbx")) {
                df_scene_t dsc{};
                df_scene_load_opts_t sopts{ 1.0f, 1 };
                df_diag_list_t ign{};
                df_diag_list_init(&ign);
                if (df_scene_load(fe.abs.c_str(), &sopts, &dsc, &ign)) {
                    for (uint32_t p = 0; p < dsc.prim_count; ++p) {
                        const df_scene_prim_t &pr = dsc.prims[p];
                        if (pr.vert_count == 0 || pr.index_count < 3u) continue;
                        DrawMesh dm;
                        dm.name = pr.name[0] ? pr.name : stem_of(fe.rel);
                        dm.source_file = fe.rel;
                        dm.material_idx = resolve_material_idx(pr.material);
                        mat4_identity(dm.model_mat);
                        dm.verts.resize(pr.vert_count);
                        for (uint32_t v = 0; v < pr.vert_count; ++v) {
                            df_render_vertex_t &rv = dm.verts[v];
                            std::memset(&rv, 0, sizeof(rv));
                            std::memcpy(rv.pos, pr.verts[v].pos, 12);
                            std::memcpy(rv.normal, pr.verts[v].norm, 12);
                            rv.tangent[0] = 1.0f; rv.tangent[3] = 1.0f;
                            std::memcpy(rv.uv0, pr.verts[v].uv0, 8);
                            std::memcpy(rv.uv1, pr.verts[v].uv1, 8);
                            std::memcpy(rv.color, pr.verts[v].color, 4);
                            if (rv.color[0] == 0 && rv.color[1] == 0 && rv.color[2] == 0 && rv.color[3] == 0) {
                                rv.color[0] = rv.color[1] = rv.color[2] = rv.color[3] = 255u;
                            }
                            rv.weights[0] = 255u;
                            dm.local_bounds.expand_pt(rv.pos[0], rv.pos[1], rv.pos[2]);
                        }
                        dm.indices.assign(pr.indices, pr.indices + pr.index_count);
                        scene.visual_bounds.expand_aabb(dm.local_bounds);
                        scene.world_meshes.push_back(std::move(dm));
                    }
                    df_scene_free(&dsc);
                }
                df_diag_list_free(&ign);
            }
        }
    }

    /* Fallback to DOOM 2016 stock archive .bmd6model / .bmodel referenced by mod decls */
    if (scene.world_meshes.empty() && core && core->has_doom_install) {
        auto read_stock_any = [&](const std::vector<std::string> &cands, std::vector<uint8_t> &out_b) -> bool {
            for (const auto &c : cands) {
                unsigned char *sb = nullptr;
                size_t sl = 0;
                if (df_core_stock_read(core, c.c_str(), &sb, &sl) && sb && sl > 0) {
                    out_b.assign(sb, sb + sl);
                    std::free(sb);
                    return true;
                }
                if (sb) std::free(sb);
            }
            return false;
        };
        auto find_quoted = [](const std::string &text, const char *kw) -> std::string {
            std::string lt = to_lower_ascii(text);
            std::string lkw = to_lower_ascii(kw);
            size_t p = lt.find(lkw);
            while (p != std::string::npos) {
                bool ok_l = (p == 0 || !std::isalnum((unsigned char)lt[p - 1]));
                size_t e = p + lkw.size();
                bool ok_r = (e >= lt.size() || !std::isalnum((unsigned char)lt[e]));
                if (ok_l && ok_r) {
                    std::string q;
                    if (extract_quoted_on_line(text.c_str() + e, q) && !q.empty()) return q;
                }
                p = lt.find(lkw, e);
            }
            return "";
        };
        auto try_load_stock_md6 = [&](const std::string &ref) -> bool {
            std::string cur = ref;
            for (int hop = 0; hop < 8 && !cur.empty(); ++hop) {
                std::string k = df_stock_vt::norm_stock_key(cur);
                std::vector<uint8_t> mraw;
                if (read_stock_any({ "generated/basemodel/md6/" + k + ".bmd6model",
                                     "generated/model/md6/" + k + ".bmd6model",
                                     k + ".bmd6model" }, mraw)) {
                    df_md6mesh_parsed_t mm{};
                    df_diag_list_t ign{};
                    df_diag_list_init(&ign);
                    if (df_md6mesh_parse(mraw.data(), mraw.size(), &mm, &ign)) {
                        int r_idx = -1;
                        std::string sk_key = df_stock_vt::norm_stock_key(mm.skeleton_name);
                        if (!sk_key.empty()) {
                            std::vector<uint8_t> sraw;
                            if (read_stock_any({ "generated/skeleton/md6/" + sk_key + ".bmd6skl",
                                                 sk_key + ".bmd6skl" }, sraw)) {
                                RigData rig;
                                rig.name = sk_key;
                                rig.has_skl = (df_md6skl_parse(sraw.data(), sraw.size(), &rig.skl, &ign) != 0);
                                if (rig.has_skl) {
                                    r_idx = static_cast<int>(scene.rigs.size());
                                    if (scene.primary_rig_idx < 0) scene.primary_rig_idx = r_idx;
                                    scene.rigs.push_back(std::move(rig));
                                }
                            }
                        }
                        for (uint32_t m = 0; m < mm.mesh_count; ++m) {
                            const df_md6mesh_surface_t &sf = mm.meshes[m];
                            if (sf.num_verts == 0 || sf.num_tris == 0) continue;
                            DrawMesh dm;
                            dm.name = sf.name[0] ? sf.name : stem_of(k);
                            dm.source_file = "stock:" + k + ".bmd6model";
                            dm.material_idx = resolve_material_idx(sf.material);
                            dm.skinned = (r_idx >= 0 && scene.rigs[r_idx].has_skl);
                            dm.rig_idx = r_idx;
                            mat4_identity(dm.model_mat);
                            dm.verts.resize(sf.num_verts);
                            for (uint32_t v = 0; v < sf.num_verts; ++v) {
                                unpack_drawvert_48(sf.verts_raw + static_cast<size_t>(v) * 48u,
                                                   true, false, sf.joint_offset, mm.joint_remap,
                                                   mm.joint_remap_len, nullptr, 0, dm.verts[v]);
                                dm.local_bounds.expand_pt(dm.verts[v].pos[0], dm.verts[v].pos[1], dm.verts[v].pos[2]);
                            }
                            dm.indices.resize(static_cast<size_t>(sf.num_tris) * 3u);
                            for (uint32_t idx = 0; idx < sf.num_tris * 3u; ++idx) dm.indices[idx] = sf.indices[idx];
                            scene.visual_bounds.expand_aabb(dm.local_bounds);
                            scene.world_meshes.push_back(std::move(dm));
                        }
                        df_md6mesh_free(&mm);
                        df_diag_list_free(&ign);
                        return !scene.world_meshes.empty();
                    }
                    df_diag_list_free(&ign);
                }
                std::string dtxt;
                bool got_d = false;
                for (const auto &fe : files) {
                    if (!ends_with_ci(fe.rel, ".decl")) continue;
                    if (df_stock_vt::norm_stock_key(fe.rel) == k) {
                        got_d = read_text_file(fe.abs, dtxt);
                        break;
                    }
                }
                if (!got_d) {
                    std::vector<uint8_t> db;
                    if (read_stock_any({ "generated/decls/md6def/" + k + ".md6.decl",
                                         "generated/decls/md6def/" + k + ".decl",
                                         "generated/decls/entitydef/" + k + ".decl",
                                         "generated/decls/snapeditorentitydef/" + k + ".decl",
                                         k + ".md6.decl",
                                         k + ".decl" }, db)) {
                        dtxt.assign(reinterpret_cast<const char *>(db.data()), db.size());
                        got_d = true;
                    }
                }
                if (!got_d) break;
                std::string next = find_quoted(dtxt, "mesh");
                if (next.empty()) next = find_quoted(dtxt, "renderModelName");
                if (next.empty()) next = find_quoted(dtxt, "model");
                if (next.empty()) next = find_quoted(dtxt, "inherit");
                if (next == cur) break;
                cur = next;
            }
            return false;
        };

        for (int pass = 0; pass < 2 && scene.world_meshes.empty(); ++pass) {
            for (const auto &fe : files) {
                if (!ends_with_ci(fe.rel, ".decl")) continue;
                std::string lr = to_lower_ascii(fe.rel);
                if (lr.compare(0, 7, "meshes/") != 0 &&
                    lr.compare(0, 17, "editor/templates/") != 0 &&
                    lr.compare(0, 9, "entities/") != 0) continue;
                std::string tnorm = df_stock_vt::norm_stock_key(scene.target_name);
                if (pass == 0 && !tnorm.empty() && !contains_ci(df_stock_vt::norm_stock_key(fe.rel), tnorm.c_str()))
                    continue;
                if (pass == 1 && !target_key.empty()) break;
                if (try_load_stock_md6(fe.rel)) break;
            }
        }
    }

    /* 7. Load BCM8 (.bcm) Collision Triangles & Run 3D Ballistic Hitscan Raycast Probes */
    for (const auto &fe : files) {
        if (!ends_with_ci(fe.rel, ".bcm")) continue;
        std::vector<uint8_t> raw;
        if (!read_disk_file(fe.abs, raw)) continue;
        df_bcm_info_t binfo{};
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        if (df_validate_bcm8_bytes(raw.data(), raw.size(), &binfo, &ign)) {
            static const unsigned kStrides[9] = { 16u, 2u, 16u, 16u, 2u, 4u, 16u, 16u, 16u };
            size_t pos = 61u + static_cast<size_t>(binfo.outer_node_count) * 16u + 4u;
            for (uint32_t a = 0; a < binfo.area_count; ++a) {
                uint32_t body_sz = rd_be32(raw.data() + pos);
                const uint8_t *body = raw.data() + pos + 32u;
                uint32_t cnt[9]{}, off[9]{};
                for (int t = 0; t < 9; ++t) {
                    cnt[t] = rd_be32(body + 36u + static_cast<size_t>(t) * 8u);
                    off[t] = rd_be32(body + 40u + static_cast<size_t>(t) * 8u);
                    (void)kStrides;
                }

                auto read_bcm_vert = [&](uint16_t vi) -> Vec3 {
                    if (vi >= cnt[6]) return Vec3{};
                    const uint8_t *vp = body + off[6] + static_cast<size_t>(vi) * 16u;
                    return Vec3{ rd_bef32(vp + 0u), rd_bef32(vp + 4u), rd_bef32(vp + 8u) };
                };

                for (uint32_t p = 0; p < cnt[3]; ++p) {
                    const uint8_t *pr = body + off[3] + static_cast<size_t>(p) * 16u;
                    uint8_t midx = pr[12];
                    uint8_t ecnt = pr[13];
                    uint16_t fdir = rd_be16(pr + 14u);
                    if (midx >= cnt[2] || ecnt < 3u) continue;
                    uint32_t mcontents = rd_be32(body + off[2] + static_cast<size_t>(midx) * 16u);

                    std::vector<Vec3> ring;
                    ring.reserve(ecnt);
                    for (uint8_t e = 0; e < ecnt; ++e) {
                        uint16_t de = rd_be16(body + off[4] + static_cast<size_t>(fdir + e) * 2u);
                        bool rev = (de & 0x8000u) != 0u;
                        uint16_t ei = de & 0x7FFFu;
                        if (ei >= cnt[5]) break;
                        const uint8_t *ep = body + off[5] + static_cast<size_t>(ei) * 4u;
                        uint16_t vu = rd_be16(ep + 0u);
                        uint16_t vv = rd_be16(ep + 2u);
                        ring.push_back(read_bcm_vert(rev ? vv : vu));
                    }
                    if (ring.size() < 3u) continue;
                    for (size_t k = 1; k + 1 < ring.size(); ++k) {
                        BcmTri bt;
                        bt.mask = mcontents;
                        bt.source_file = fe.rel;
                        bt.v[0][0] = ring[0].x;     bt.v[0][1] = ring[0].y;     bt.v[0][2] = ring[0].z;
                        bt.v[1][0] = ring[k].x;     bt.v[1][1] = ring[k].y;     bt.v[1][2] = ring[k].z;
                        bt.v[2][0] = ring[k + 1].x; bt.v[2][1] = ring[k + 1].y; bt.v[2][2] = ring[k + 1].z;
                        scene.bcm_tris.push_back(bt);
                    }
                }
                pos += 32u + body_sz;
            }
        }
        df_diag_list_free(&ign);
    }

    if (!scene.bcm_tris.empty()) {
        /* Group BCM8 triangles by contents mask into renderable D3D11 meshes */
        const uint32_t kMasks[4] = {
            DF_BCM_CONTENTS_SOLID,
            DF_BCM_CONTENTS_ACTORCLIP,
            DF_BCM_CONTENTS_MONSTERCLIP,
            DF_BCM_CONTENTS_TRIGGER
        };
        for (uint32_t target_m : kMasks) {
            DrawMesh dm;
            dm.name = "bcm8_mask";
            dm.bcm_contents_mask = target_m;
            dm.material_idx = 0;
            mat4_identity(dm.model_mat);

            for (const auto &bt : scene.bcm_tris) {
                bool match = false;
                if (target_m == DF_BCM_CONTENTS_SOLID) match = (bt.mask & DF_BCM_CONTENTS_SOLID) != 0u;
                else if (target_m == DF_BCM_CONTENTS_ACTORCLIP) match = ((bt.mask & DF_BCM_CONTENTS_ACTORCLIP) == DF_BCM_CONTENTS_ACTORCLIP && (bt.mask & 0x01u) == 0u);
                else if (target_m == DF_BCM_CONTENTS_MONSTERCLIP) match = ((bt.mask & DF_BCM_CONTENTS_MONSTERCLIP) != 0u && (bt.mask & 0x09u) == 0u);
                else match = (bt.mask == DF_BCM_CONTENTS_TRIGGER);
                if (!match) continue;

                Vec3 a{bt.v[0][0], bt.v[0][1], bt.v[0][2]};
                Vec3 b{bt.v[1][0], bt.v[1][1], bt.v[1][2]};
                Vec3 c{bt.v[2][0], bt.v[2][1], bt.v[2][2]};
                Vec3 n = v3_norm(v3_cross(v3_sub(b, a), v3_sub(c, a)));
                uint32_t base = static_cast<uint32_t>(dm.verts.size());
                const Vec3 pts[3] = { a, b, c };
                for (int k = 0; k < 3; ++k) {
                    df_render_vertex_t rv{};
                    rv.pos[0] = pts[k].x; rv.pos[1] = pts[k].y; rv.pos[2] = pts[k].z;
                    rv.normal[0] = n.x; rv.normal[1] = n.y; rv.normal[2] = n.z;
                    rv.tangent[0] = 1.0f; rv.tangent[3] = 1.0f;
                    rv.color[0] = rv.color[1] = rv.color[2] = rv.color[3] = 255u;
                    rv.weights[0] = 255u;
                    dm.verts.push_back(rv);
                    dm.local_bounds.expand_pt(rv.pos[0], rv.pos[1], rv.pos[2]);
                }
                dm.indices.insert(dm.indices.end(), { base + 0, base + 1, base + 2 });
            }
            if (!dm.indices.empty()) {
                if (!scene.visual_bounds.valid()) scene.visual_bounds.expand_aabb(dm.local_bounds);
                scene.bcm_meshes.push_back(std::move(dm));
            }
        }

        /* Execute 3D Ballistic Hitscan Raycast Probes through grate/railing/stairwell/cutout surfaces! */
        auto run_ballistic_probe = [&](Vec3 center, Vec3 normal, const std::string &src_label) {
            Vec3 n = v3_norm(normal, Vec3{1.0f, 0.0f, 0.0f});
            Vec3 orig = v3_sub(center, v3_scale(n, 24.0f));
            Vec3 end_p = v3_add(center, v3_scale(n, 24.0f));
            BallisticProbeResult res;
            res.origin = orig;
            res.end_pt = end_p;
            res.hit_pt = end_p;
            res.grate_source = src_label;

            float best_t = 48.0f;
            for (const auto &bt : scene.bcm_tris) {
                /* Ballistic hitscan MASK_SHOT checks 0x01 CONTENTS_SOLID (0x18 ACTORCLIP is shoot-through!) */
                if ((bt.mask & DF_BCM_CONTENTS_SOLID) == 0u) continue;
                float t_hit = 0.0f;
                if (ray_hits_triangle(orig, n, bt.v, best_t, t_hit)) {
                    /* Only count hits near the grate/railing plane [16..32 u along the 48 u probe] */
                    if (t_hit >= 12.0f && t_hit <= 36.0f) {
                        best_t = t_hit;
                        res.blocked_by_solid_01 = true;
                        res.hit_mask = bt.mask;
                        res.hit_pt = v3_add(orig, v3_scale(n, t_hit));
                        res.bcm_file = bt.source_file;
                    }
                }
            }
            scene.ballistic_probes.push_back(std::move(res));
        };

        /* Probe A: every visual mesh surface using a grate/railing/cutout/translucent material */
        for (const auto &dm : scene.world_meshes) {
            if (dm.indices.size() < 3u || dm.material_idx < 0 ||
                static_cast<size_t>(dm.material_idx) >= scene.materials.size()) {
                continue;
            }
            const MaterialDesc &mat = scene.materials[dm.material_idx];
            bool has_cutout_tex = (mat.albedo_tex >= 0 &&
                                   static_cast<size_t>(mat.albedo_tex) < scene.textures.size() &&
                                   scene.textures[mat.albedo_tex].is_binary_alpha_cutout());
            bool is_shoot_through_surface = mat.is_grate_or_railing || is_grate_keyword(dm.name) ||
                                            is_grate_keyword(dm.source_file) ||
                                            mat.alpha_mode == 1 || has_cutout_tex;
            if (!is_shoot_through_surface) continue;

            /* Sample representative triangle centroid & normal on this grate/railing mesh */
            uint32_t i0 = dm.indices[0], i1 = dm.indices[1], i2 = dm.indices[2];
            if (i0 < dm.verts.size() && i1 < dm.verts.size() && i2 < dm.verts.size()) {
                Vec3 a{dm.verts[i0].pos[0], dm.verts[i0].pos[1], dm.verts[i0].pos[2]};
                Vec3 b{dm.verts[i1].pos[0], dm.verts[i1].pos[1], dm.verts[i1].pos[2]};
                Vec3 c{dm.verts[i2].pos[0], dm.verts[i2].pos[1], dm.verts[i2].pos[2]};
                Vec3 cen = v3_scale(v3_add(v3_add(a, b), c), 1.0f / 3.0f);
                Vec3 nrm = v3_norm(v3_cross(v3_sub(b, a), v3_sub(c, a)));
                run_ballistic_probe(cen, nrm, mat.rel_path.empty() ? dm.source_file : mat.rel_path);
            }
        }

        /* Probe B: any standalone .bcm file explicitly named grate/railing/bars/stairs/playerclip */
        for (const auto &bt : scene.bcm_tris) {
            if (is_grate_keyword(bt.source_file)) {
                bool already = false;
                for (const auto &pr : scene.ballistic_probes) {
                    if (pr.bcm_file == bt.source_file || pr.grate_source == bt.source_file) { already = true; break; }
                }
                if (!already) {
                    Vec3 a{bt.v[0][0], bt.v[0][1], bt.v[0][2]};
                    Vec3 b{bt.v[1][0], bt.v[1][1], bt.v[1][2]};
                    Vec3 c{bt.v[2][0], bt.v[2][1], bt.v[2][2]};
                    Vec3 cen = v3_scale(v3_add(v3_add(a, b), c), 1.0f / 3.0f);
                    Vec3 nrm = v3_norm(v3_cross(v3_sub(b, a), v3_sub(c, a)));
                    run_ballistic_probe(cen, nrm, bt.source_file);
                }
            }
        }
    }

    /* 8. Load AAS2 (.baas_*) Navmesh Walkable Areas & Reachability Links */
    for (const auto &fe : files) {
        if (fe.rel.find(".baas_") == std::string::npos) continue;
        if (!scene.aas_meshes.empty() && !ends_with_ci(fe.rel, ".baas_player") && !ends_with_ci(fe.rel, ".baas_monster48")) {
            continue;
        }
        std::vector<uint8_t> raw;
        if (!read_disk_file(fe.abs, raw)) continue;
        df_aas_info_t ainfo{};
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        if (df_validate_aas2_bytes(raw.data(), raw.size(), &ainfo, &ign)) {
            scene.aas_meshes.clear();
            scene.aas_reach_lines.clear();
            static const unsigned kLumpRec[22] = {
                16, 12, 12, 4, 40, 44, 16, 12, 4, 16, 1, 132, 128, 128, 128, 56, 4, 4, 60, 24, 24, 12
            };
            size_t off[22]{};
            uint32_t cnt[22]{};
            size_t pos = 394u;
            for (int l = 0; l < 22; ++l) {
                cnt[l] = rd_be32(raw.data() + pos);
                pos += 4u;
                off[l] = pos;
                pos += static_cast<size_t>(cnt[l]) * kLumpRec[l];
            }

            auto rd_aas_v = [&](uint32_t vi) -> Vec3 {
                if (vi >= cnt[1]) return Vec3{};
                const uint8_t *p = raw.data() + off[1] + static_cast<size_t>(vi) * 12u;
                return Vec3{ rd_bef32(p), rd_bef32(p + 4u), rd_bef32(p + 8u) };
            };

            DrawMesh dm;
            dm.name = stem_of(fe.rel);
            dm.source_file = fe.rel;
            dm.is_aas_nav = true;
            dm.material_idx = 0;
            mat4_identity(dm.model_mat);

            for (uint32_t ai = 1; ai < cnt[5]; ++ai) {
                const uint8_t *ap = raw.data() + off[5] + static_cast<size_t>(ai) * 44u;
                uint16_t num_edges = rd_be16(ap + 6u);
                uint32_t first_edge = rd_be32(ap + 8u);
                if (num_edges < 3u || first_edge + num_edges > cnt[3]) continue;

                std::vector<Vec3> poly;
                poly.reserve(num_edges);
                Aabb3 area_b;
                for (uint16_t e = 0; e < num_edges; ++e) {
                    int32_t se = rd_bes32(raw.data() + off[3] + static_cast<size_t>(first_edge + e) * 4u);
                    uint32_t ei = static_cast<uint32_t>(std::abs(se));
                    if (ei == 0 || ei >= cnt[2]) continue;
                    const uint8_t *ep = raw.data() + off[2] + static_cast<size_t>(ei) * 12u;
                    uint32_t u = rd_be32(ep + 0u);
                    uint32_t v = rd_be32(ep + 4u);
                    uint32_t flags = rd_be32(ep + 8u);
                    Vec3 pt = rd_aas_v(se < 0 ? v : u);
                    poly.push_back(pt);
                    area_b.expand_pt(pt.x, pt.y, pt.z);
                    if (flags == 0xC02u && scene.portals_512x256.size() < 16u) {
                        Vec3 pt2 = rd_aas_v(se < 0 ? u : v);
                        if (v3_len(v3_sub(pt2, pt)) >= 32.0f) {
                            Aabb3 pb;
                            pb.expand_pt(std::min(pt.x, pt2.x), std::min(pt.y, pt2.y), pt.z);
                            pb.expand_pt(std::max(pt.x, pt2.x), std::max(pt.y, pt2.y), pt.z + 256.0f);
                            scene.portals_512x256.push_back(pb);
                        }
                    }
                }
                if (poly.size() < 3u) continue;
                float bspan_x = std::max(1.0f, area_b.bmax[0] - area_b.bmin[0]);
                float bspan_y = std::max(1.0f, area_b.bmax[1] - area_b.bmin[1]);

                uint32_t base = static_cast<uint32_t>(dm.verts.size());
                for (const Vec3 &pt : poly) {
                    df_render_vertex_t rv{};
                    rv.pos[0] = pt.x; rv.pos[1] = pt.y; rv.pos[2] = pt.z + 0.5f;
                    rv.normal[2] = 1.0f; rv.tangent[0] = 1.0f; rv.tangent[3] = 1.0f;
                    rv.uv0[0] = (pt.x - area_b.bmin[0]) / bspan_x;
                    rv.uv0[1] = (pt.y - area_b.bmin[1]) / bspan_y;
                    rv.color[0] = rv.color[1] = rv.color[2] = rv.color[3] = 255u;
                    rv.weights[0] = 255u;
                    dm.verts.push_back(rv);
                    dm.local_bounds.expand_pt(rv.pos[0], rv.pos[1], rv.pos[2]);
                }
                for (size_t k = 1; k + 1 < poly.size(); ++k) {
                    /* Clockwise in XY -> reverse to CCW for +Z front-face */
                    dm.indices.insert(dm.indices.end(), {
                        base + 0, base + static_cast<uint32_t>(k + 1), base + static_cast<uint32_t>(k)
                    });
                }
            }
            for (uint32_t ri = 0; ri < cnt[4]; ++ri) {
                const uint8_t *rp = raw.data() + off[4] + static_cast<size_t>(ri) * 40u;
                Vec3 s{ static_cast<float>(rd_bes16(rp + 12u)), static_cast<float>(rd_bes16(rp + 14u)), static_cast<float>(rd_bes16(rp + 16u)) + 2.0f };
                Vec3 e{ static_cast<float>(rd_bes16(rp + 18u)), static_cast<float>(rd_bes16(rp + 20u)), static_cast<float>(rd_bes16(rp + 22u)) + 2.0f };
                scene.aas_reach_lines.push_back({ s, e });
            }
            if (!dm.indices.empty()) scene.aas_meshes.push_back(std::move(dm));
        }
        df_diag_list_free(&ign);
    }

    /* 9. Load BSW v23 (.bswf + companion FMT_DXT5 .bimage) HUD Vector/Bitmap Shapes */
    for (const auto &fe : files) {
        if (!ends_with_ci(fe.rel, ".bswf")) continue;
        saw_hud_decl = true;
        std::vector<uint8_t> raw;
        if (!read_disk_file(fe.abs, raw)) continue;
        df_swf::Movie movie;
        df_bswf_info_t binfo{};
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        if (df_swf::parse_bsw23(raw.data(), raw.size(), movie, &binfo, &ign)) {
            if (movie.frame_width > 16.0f && movie.frame_height > 16.0f) {
                scene.hud_frame_w = movie.frame_width;
                scene.hud_frame_h = movie.frame_height;
            }
            int atlas_mat_idx = -1;
            /* Find companion .bimage with same stem */
            std::string bstem = stem_of(fe.rel);
            for (const auto &img_f : files) {
                if (ends_with_ci(img_f.rel, ".bimage") && stem_of(img_f.rel) == bstem) {
                    uint32_t aw = 0, ah = 0;
                    uint8_t *argba = nullptr;
                    if (df_decode_swf_bimage_rgba(img_f.abs.c_str(), &aw, &ah, &argba, &ign) && argba) {
                        TextureData td;
                        td.key = "__bswf_atlas_" + bstem;
                        td.width = aw;
                        td.height = ah;
                        td.rgba.assign(argba, argba + static_cast<size_t>(aw) * ah * 4u);
                        std::free(argba);
                        scene.textures.push_back(std::move(td));
                        int tidx = static_cast<int>(scene.textures.size() - 1);

                        MaterialDesc am;
                        am.name = "__bswf_mat_" + bstem;
                        am.family = DF_PROG_PARTICLE;
                        am.alpha_mode = 2;
                        am.twosided = true;
                        am.albedo_tex = tidx;
                        scene.materials.push_back(std::move(am));
                        atlas_mat_idx = static_cast<int>(scene.materials.size() - 1);
                    }
                    break;
                }
            }

            df_swf::Matrix id_m{};
            emit_bsw_sprite_meshes(movie, movie.main_sprite, id_m, atlas_mat_idx, kHudWhiteMatIdx, 0, 0, scene);
            /* If main_sprite had no PlaceObject commands yet, still preview any authored dictionary shapes! */
            if (scene.hud_meshes.empty()) {
                for (size_t di = 1; di < movie.dict.size(); ++di) {
                    if (movie.dict[di].kind == DF_SWF_DICT_SHAPE) {
                        df_swf::Sprite synth;
                        df_swf::SpriteCommand pc;
                        pc.tag = DF_SWF_TAG_PLACEOBJECT2;
                        pc.payload = { 0x02u, 0x01u, 0x00u, static_cast<uint8_t>(di & 0xFFu), static_cast<uint8_t>(di >> 8) };
                        synth.commands.push_back(pc);
                        synth.frame_offsets = { 0u, 1u };
                        emit_bsw_sprite_meshes(movie, synth, id_m, atlas_mat_idx, kHudWhiteMatIdx, static_cast<int>(di), 0, scene);
                    }
                }
            }
        }
        df_diag_list_free(&ign);
    }
    std::sort(scene.hud_meshes.begin(), scene.hud_meshes.end(), [](const DrawMesh &a, const DrawMesh &b) {
        return a.hud_sort_depth < b.hud_sort_depth;
    });

    /* 10. Auto-detect preset from discovered assets & project template */
    if (!scene.bcm_meshes.empty() || !scene.aas_meshes.empty() || saw_module_decl || project_tpl == "module") {
        scene.detected_preset = DF_SHEET_MODULE;
    } else if (saw_hud_decl || (!scene.hud_meshes.empty() && scene.world_meshes.empty()) || project_tpl == "hud") {
        scene.detected_preset = DF_SHEET_HUD;
    } else if (saw_weapon_decl || project_tpl == "weapon") {
        scene.detected_preset = DF_SHEET_WEAPON;
    } else if (saw_enemy_decl || project_tpl == "enemy" || (!scene.rigs.empty() && project_tpl != "prop")) {
        scene.detected_preset = DF_SHEET_ENEMY;
    } else {
        scene.detected_preset = DF_SHEET_PROP;
    }

    /* Fail cleanly if the mod or target contains zero real 3D, collision, navmesh, or HUD geometry.
     * Never synthesize fake starter_proxy / hud_visor_proxy boxes or un-authored wound spheres. */
    if (scene.world_meshes.empty() && scene.hud_meshes.empty() &&
        scene.bcm_meshes.empty() && scene.aas_meshes.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_RENDER_NO_GEOMETRY",
                    (target_name && target_name[0]) ? target_name : (mod_dir ? mod_dir : ""), 0,
                    "No renderable 3D, collision, navmesh, or HUD geometry found for target.");
        return false;
    }

    if (!scene.has_explicit_editor_aabb && scene.visual_bounds.valid()) {
        scene.editor_aabb = scene.visual_bounds;
    }

    /* 11. Evaluate Bone Sockets, FX-Origin-At-Feet Fault, and Weapon Equip->Ready->First-Fire Muzzle Pitch! */
    float body_height = scene.visual_bounds.valid() ? (scene.visual_bounds.bmax[2] - scene.visual_bounds.bmin[2]) : 0.0f;
    float feet_z = scene.visual_bounds.valid() ? scene.visual_bounds.bmin[2] : 0.0f;

    if (saw_fx_origin_at_root && body_height > 24.0f) {
        scene.fx_at_feet_detected = true;
        scene.fx_fault_file = fx_origin_file;
        scene.fx_fault_detail = "FX attaches directly to (0,0,0) FX_ORIGIN root between actor feet.";
        scene.resolved_sockets.push_back({ "FX_ORIGIN", Vec3{0, 0, 0}, Vec3{1, 0, 0}, true, fx_origin_file });
    }

    if (scene.primary_rig_idx >= 0 && static_cast<size_t>(scene.primary_rig_idx) < scene.rigs.size()) {
        const RigData &rig = scene.rigs[scene.primary_rig_idx];
        for (size_t ci = 0; ci < rig.clips.size(); ++ci) {
            if (rig.clips[ci].is_idle && scene.idle_clip_idx < 0) scene.idle_clip_idx = static_cast<int>(ci);
            if (rig.clips[ci].is_bringup && scene.equip_clip_idx < 0) scene.equip_clip_idx = static_cast<int>(ci);
            if (rig.clips[ci].is_fire && scene.fire_clip_idx < 0) scene.fire_clip_idx = static_cast<int>(ci);
        }

        SkinCbData bind_skin{};
        std::vector<float> bind_world;
        evaluate_rig_pose(rig, scene.idle_clip_idx, 0, bind_skin, &bind_world);

        auto find_joint_idx = [&](const std::string &jname) -> int {
            if (!rig.has_skl || jname.empty()) return -1;
            for (uint16_t j = 0; j < rig.skl.num_joints; ++j) {
                if (_stricmp(rig.skl.joints[j].name, jname.c_str()) == 0) return static_cast<int>(j);
            }
            return -1;
        };

        auto rig_tag_exists = [&](const std::vector<SocketTag> &tags, const std::string &tname) -> const SocketTag * {
            for (const auto &t : tags) {
                if (_stricmp(t.name.c_str(), tname.c_str()) == 0) return &t;
            }
            return nullptr;
        };

        auto is_intentional_foot_tag = [](const std::string &n) {
            return contains_ci(n, "foot") || contains_ci(n, "feet") || contains_ci(n, "toe") ||
                   contains_ci(n, "ankle") || contains_ci(n, "ground");
        };

        /* Resolve every gameplay tag and check mirror onto *_snapeditor.md6 + FX tag closure */
        for (const auto &gt : rig.gameplay_tags) {
            ResolvedSocket rs;
            rs.name = gt.name;
            rs.source_file = gt.decl_file;
            int j = find_joint_idx(gt.parent_joint);
            if (gt.parent_missing_or_null || j < 0 || bind_world.size() < static_cast<size_t>(j + 1) * 16u) {
                rs.world_pos = Vec3{0.0f, 0.0f, 0.0f};
                rs.dropped_to_origin_feet = (body_height > 24.0f && !is_intentional_foot_tag(gt.name));
            } else {
                const float *jm = &bind_world[static_cast<size_t>(j) * 16u];
                rs.world_pos = mat4_transform_point(jm, Vec3{gt.local_offset[0], gt.local_offset[1], gt.local_offset[2]});
                rs.world_fwd = v3_norm(Vec3{jm[0], jm[4], jm[8]}, Vec3{1, 0, 0});
                float dist_xy = std::sqrt(rs.world_pos.x * rs.world_pos.x + rs.world_pos.y * rs.world_pos.y);
                if (body_height > 24.0f && !is_intentional_foot_tag(gt.name) &&
                    dist_xy < 2.5f && std::fabs(rs.world_pos.z) < 2.5f && std::fabs(rs.world_pos.z - feet_z) < 6.0f &&
                    (_stricmp(gt.parent_joint.c_str(), "origin") == 0 || contains_ci(gt.name, "fx") || contains_ci(gt.name, "muzzle"))) {
                    rs.dropped_to_origin_feet = true;
                }
            }
            if (rig.has_snapeditor_md6 && !is_intentional_foot_tag(gt.name)) {
                const SocketTag *setag = rig_tag_exists(rig.snapeditor_tags, gt.name);
                if ((!setag && find_joint_idx(gt.name) < 0) || (setag && setag->parent_missing_or_null)) {
                    rs.dropped_to_origin_feet = (body_height > 24.0f);
                    rs.source_file = rig.snapeditor_md6_file;
                }
            }
            if (rs.dropped_to_origin_feet && !scene.fx_at_feet_detected) {
                scene.fx_at_feet_detected = true;
                scene.fx_fault_file = rs.source_file;
                scene.fx_fault_detail = "Socket tag '" + gt.name + "' resolves to (0,0,0) root between actor feet.";
            }
            scene.resolved_sockets.push_back(std::move(rs));
        }

        for (const auto &st : rig.snapeditor_tags) {
            if (st.parent_missing_or_null && body_height > 24.0f && !is_intentional_foot_tag(st.name) && !scene.fx_at_feet_detected) {
                scene.fx_at_feet_detected = true;
                scene.fx_fault_file = st.decl_file;
                scene.fx_fault_detail = "Editor rig socket tag '" + st.name + "' has missing/null parent and drops to (0,0,0) between feet.";
            }
        }

        for (const auto &req_tag : all_fx_required_tags) {
            if (is_intentional_foot_tag(req_tag) || body_height <= 24.0f) continue;
            bool on_play = (rig_tag_exists(rig.gameplay_tags, req_tag) != nullptr) || (find_joint_idx(req_tag) >= 0);
            bool on_edit = !rig.has_snapeditor_md6 ||
                           (rig_tag_exists(rig.snapeditor_tags, req_tag) != nullptr) || (find_joint_idx(req_tag) >= 0);
            if (!on_play || !on_edit) {
                scene.fx_at_feet_detected = true;
                scene.fx_fault_file = !on_edit ? rig.snapeditor_md6_file : rig.md6_decl_file;
                scene.fx_fault_detail = "FX tag '" + req_tag + "' is missing on rig and falls back to (0,0,0) between feet.";
                scene.resolved_sockets.push_back({ req_tag, Vec3{0, 0, 0}, Vec3{1, 0, 0}, true, scene.fx_fault_file });
            }
        }

        /* Evaluate Weapon / Quickdraw Equip -> Ready -> First-Fire Muzzle Pitch! */
        int muzzle_j = -1;
        Vec3 muzzle_local_off{0, 0, 0};
        for (const auto &gt : rig.gameplay_tags) {
            if (contains_ci(gt.name, "muzzle") || contains_ci(gt.name, "barrel")) {
                muzzle_j = find_joint_idx(gt.parent_joint);
                muzzle_local_off = Vec3{gt.local_offset[0], gt.local_offset[1], gt.local_offset[2]};
                break;
            }
        }
        if (muzzle_j < 0 && rig.has_skl) {
            for (uint16_t j = 0; j < rig.skl.num_joints; ++j) {
                std::string jn = rig.skl.joints[j].name;
                if (contains_ci(jn, "muzzle") || contains_ci(jn, "barrel")) { muzzle_j = j; break; }
            }
            if (muzzle_j < 0) {
                for (uint16_t j = 0; j < rig.skl.num_joints; ++j) {
                    std::string jn = rig.skl.joints[j].name;
                    if (contains_ci(jn, "weapon") || contains_ci(jn, "gun") || contains_ci(jn, "hand")) { muzzle_j = j; break; }
                }
            }
        }

        /* Choose active timeline clip for first-fire evaluation */
        int eval_clip = -1;
        for (size_t ci = 0; ci < rig.clips.size(); ++ci) {
            if (rig.clips[ci].pull_trigger_frame >= 0) { eval_clip = static_cast<int>(ci); break; }
        }
        if (eval_clip < 0) eval_clip = (scene.equip_clip_idx >= 0) ? scene.equip_clip_idx : scene.fire_clip_idx;
        if (eval_clip < 0 && !rig.clips.empty()) eval_clip = 0;

        if (muzzle_j >= 0 && rig.has_skl) {
            scene.has_weapon_timeline = (eval_clip >= 0) || (scene.detected_preset == DF_SHEET_WEAPON);
            uint32_t f_equip = 0, f_ready = 0, f_fire = 0;
            int clip_equip = eval_clip, clip_ready = eval_clip, clip_fire = eval_clip;

            if (eval_clip >= 0) {
                const AnimClipData &cl = rig.clips[eval_clip];
                uint32_t last_f = cl.num_frames > 0 ? (cl.num_frames - 1u) : 0u;
                f_equip = 0;
                f_ready = (cl.aim_ready_frame > 0) ? std::min<uint32_t>(static_cast<uint32_t>(cl.aim_ready_frame), last_f)
                                                   : (last_f / 2u);
                if (cl.pull_trigger_frame >= 0) {
                    f_fire = std::min<uint32_t>(static_cast<uint32_t>(cl.pull_trigger_frame), last_f);
                } else if (scene.fire_clip_idx >= 0 && scene.fire_clip_idx != eval_clip) {
                    clip_fire = scene.fire_clip_idx;
                    const auto &fcl = rig.clips[clip_fire];
                    f_fire = (fcl.pull_trigger_frame >= 0) ? static_cast<uint32_t>(fcl.pull_trigger_frame) : 0u;
                } else {
                    f_fire = last_f;
                }
                scene.weapon_fault_file = rig.md6_decl_file.empty() ? cl.rel_path : rig.md6_decl_file;
            }

            scene.equip_clip_idx = clip_equip;
            scene.fire_clip_idx = clip_fire;
            scene.equip_frame = f_equip;
            scene.ready_frame = f_ready;
            scene.first_fire_frame = f_fire;

            auto sample_muzzle = [&](int cidx, uint32_t fr, Vec3 &out_pos, Vec3 &out_dir) -> double {
                SkinCbData sk{};
                std::vector<float> wm;
                evaluate_rig_pose(rig, cidx, fr, sk, &wm);
                if (wm.size() < static_cast<size_t>(muzzle_j + 1) * 16u) {
                    out_pos = Vec3{0, 0, 0};
                    out_dir = Vec3{1, 0, 0};
                    return 0.0;
                }
                const float *m = &wm[static_cast<size_t>(muzzle_j) * 16u];
                out_pos = mat4_transform_point(m, muzzle_local_off);
                out_dir = v3_norm(Vec3{m[0], m[4], m[8]}, Vec3{1, 0, 0});
                double horiz = std::sqrt(static_cast<double>(out_dir.x) * out_dir.x +
                                         static_cast<double>(out_dir.y) * out_dir.y);
                return std::atan2(static_cast<double>(out_dir.z), horiz) * (180.0 / 3.14159265358979323846);
            };

            (void)sample_muzzle(clip_equip, f_equip, scene.muzzle_pos_equip, scene.muzzle_dir_equip);
            (void)sample_muzzle(clip_ready, f_ready, scene.muzzle_pos_ready, scene.muzzle_dir_ready);
            scene.first_fire_muzzle_pitch_deg =
                sample_muzzle(clip_fire, f_fire, scene.muzzle_pos_fire, scene.muzzle_dir_fire);
        }
    }

    return true;
}

} /* namespace df_render */
