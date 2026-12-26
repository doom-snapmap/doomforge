/* wbwd_stages_geom_bcm.cpp -- WorldDoc Stages 1..3 & Ballistic Raycast Probe:
 *   Stage 1 (stage_geometry): Scale (52.493438x meters / 1.0x DOOM units), caulk/nodraw strip,
 *     legacy 2D WaW/Doom3 fire-sprite card stripper -> native FX emitter anchors,
 *     open-roof _sky_surface cubemap cap, and slot -> materials/*.decl remaps.
 *   Stage 2 (stage_portals): Cardinal 4-yaw (0/90/180/270 deg) 512x256 (384x256 clear)
 *     non-destructive doorway CSG subtraction, approach-box clearance, and playable bounds.
 *   Stage 3 (stage_collision & probe_raycast): Keyed multi-mask BCM8 surface rules
 *     (0x01 solid, 0x18 shoot-through clearing 0x01, 0x10 monsterclip, 0x4000 flight, 0x00 visual,
 *     floor_support, 0x9400 sanitizer, <= 928 B scratch guard) + 3D ballistic vs actor raycast probe.
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbwd_internal.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>

namespace wbwd {

namespace {

constexpr float kMetersToDoomUnits = 52.493438f;

std::string to_lower_ascii(const std::string &s)
{
    std::string out = s;
    for (char &c : out) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return out;
}

bool ends_with_ci(const std::string &s, const char *suf)
{
    size_t sl = std::strlen(suf);
    if (s.size() < sl) return false;
    return _stricmp(s.c_str() + s.size() - sl, suf) == 0;
}

bool contains_ci_str(const std::string &hay, const std::string &needle)
{
    if (needle.empty()) return false;
    std::string h = to_lower_ascii(hay);
    std::string n = to_lower_ascii(needle);
    if (n == "*") return true;
    /* Support leading/trailing '*' wildcard or plain substring match */
    while (!n.empty() && n.front() == '*') n.erase(n.begin());
    while (!n.empty() && n.back() == '*') n.pop_back();
    if (n.empty()) return true;
    return h.find(n) != std::string::npos;
}

bool is_caulk_or_tool_mat(const std::string &m)
{
    std::string low = to_lower_ascii(m);
    return low.find("caulk") != std::string::npos ||
           low.find("nodraw") != std::string::npos ||
           low.find("common/skip") != std::string::npos ||
           low.find("common/hint") != std::string::npos ||
           low.find("common/trigger") != std::string::npos ||
           low.find("common/portal") != std::string::npos ||
           low.find("playerclip") != std::string::npos ||
           low.find("monsterclip") != std::string::npos ||
           low.find("actorclip") != std::string::npos ||
           low.find("weapclip") != std::string::npos;
}

bool is_legacy_fire_card_surface(const std::string &mat, const std::string &mesh, const std::string &coll)
{
    std::string combined = to_lower_ascii(mat + " " + mesh + " " + coll);
    return combined.find("fire_card") != std::string::npos ||
           combined.find("fire_sprite") != std::string::npos ||
           combined.find("flame_card") != std::string::npos ||
           combined.find("flame_sprite") != std::string::npos ||
           combined.find("torch_card") != std::string::npos ||
           combined.find("waw_fire") != std::string::npos ||
           combined.find("d3_fire") != std::string::npos ||
           combined.find("sfx/fire") != std::string::npos ||
           combined.find("fx_fire_plane") != std::string::npos;
}

bool is_grate_or_railing_name(const std::string &s)
{
    std::string low = to_lower_ascii(s);
    return low.find("grate") != std::string::npos ||
           low.find("railing") != std::string::npos ||
           low.find("rail") != std::string::npos ||
           low.find("iron_bar") != std::string::npos ||
           low.find("bars") != std::string::npos ||
           low.find("fence") != std::string::npos ||
           low.find("cage") != std::string::npos ||
           low.find("catwalk") != std::string::npos;
}

void compute_flat_normal(world_tri_t &t)
{
    float ux = t.v[1][0] - t.v[0][0];
    float uy = t.v[1][1] - t.v[0][1];
    float uz = t.v[1][2] - t.v[0][2];
    float vx = t.v[2][0] - t.v[0][0];
    float vy = t.v[2][1] - t.v[0][1];
    float vz = t.v[2][2] - t.v[0][2];
    float nx = uy * vz - uz * vy;
    float ny = uz * vx - ux * vz;
    float nz = ux * vy - uy * vx;
    float len = std::sqrt(nx * nx + ny * ny + nz * nz);
    if (len > 1e-6f) { nx /= len; ny /= len; nz /= len; }
    else { nx = 0.0f; ny = 0.0f; nz = 1.0f; }
    for (int c = 0; c < 3; ++c) {
        t.n[c][0] = nx; t.n[c][1] = ny; t.n[c][2] = nz;
    }
}

/* Tagged Wavefront .obj parser preserving `o` (mesh_name), `g` (collection_name), and `usemtl` */
bool parse_tagged_obj(const std::string &full_path, std::vector<WbTaggedTri> &out_tris, df_diag_list_t *diags)
{
    std::string txt;
    if (!wbwd_read_text(full_path, txt)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBWD_OBJ_READ_FAILED", full_path.c_str(), 0, "Failed to read .obj source.");
        return false;
    }

    std::vector<Vec3> pos;
    std::vector<Vec3> nrm;
    std::vector<std::pair<float, float>> uvs;
    std::string cur_obj = "default_mesh";
    std::string cur_grp = "default_collection";
    std::string cur_mat = "_default";

    std::istringstream iss(txt);
    std::string line;
    while (std::getline(iss, line)) {
        size_t hash = line.find('#');
        if (hash != std::string::npos) line.resize(hash);
        const char *s = line.c_str();
        while (*s && std::isspace(static_cast<unsigned char>(*s))) ++s;
        if (!*s) continue;

        if (s[0] == 'v' && std::isspace(static_cast<unsigned char>(s[1]))) {
            Vec3 v{};
            if (std::sscanf(s + 2, "%f %f %f", &v.x, &v.y, &v.z) == 3) pos.push_back(v);
        } else if (s[0] == 'v' && s[1] == 'n' && std::isspace(static_cast<unsigned char>(s[2]))) {
            Vec3 v{};
            if (std::sscanf(s + 3, "%f %f %f", &v.x, &v.y, &v.z) == 3) nrm.push_back(v);
        } else if (s[0] == 'v' && s[1] == 't' && std::isspace(static_cast<unsigned char>(s[2]))) {
            float u = 0.0f, w = 0.0f;
            if (std::sscanf(s + 3, "%f %f", &u, &w) >= 2) uvs.emplace_back(u, w);
        } else if (s[0] == 'o' && std::isspace(static_cast<unsigned char>(s[1]))) {
            const char *p = s + 2;
            while (*p && std::isspace(static_cast<unsigned char>(*p))) ++p;
            std::string name(p);
            while (!name.empty() && std::isspace(static_cast<unsigned char>(name.back()))) name.pop_back();
            if (!name.empty()) cur_obj = name;
        } else if (s[0] == 'g' && std::isspace(static_cast<unsigned char>(s[1]))) {
            const char *p = s + 2;
            while (*p && std::isspace(static_cast<unsigned char>(*p))) ++p;
            std::string name(p);
            while (!name.empty() && std::isspace(static_cast<unsigned char>(name.back()))) name.pop_back();
            if (!name.empty()) cur_grp = name;
        } else if ( std::strncmp(s, "usemtl", 6) == 0 && std::isspace(static_cast<unsigned char>(s[6]))) {
            const char *p = s + 7;
            while (*p && std::isspace(static_cast<unsigned char>(*p))) ++p;
            std::string name(p);
            while (!name.empty() && std::isspace(static_cast<unsigned char>(name.back()))) name.pop_back();
            if (!name.empty()) cur_mat = name;
        } else if (s[0] == 'f' && std::isspace(static_cast<unsigned char>(s[1]))) {
            struct Corner { int vi = 0, ti = 0, ni = 0; };
            std::vector<Corner> corners;
            std::istringstream fss(s + 2);
            std::string tok;
            while (fss >> tok) {
                Corner c{};
                size_t s1 = tok.find('/');
                if (s1 == std::string::npos) {
                    c.vi = std::atoi(tok.c_str());
                } else {
                    c.vi = std::atoi(tok.substr(0, s1).c_str());
                    size_t s2 = tok.find('/', s1 + 1u);
                    if (s2 == std::string::npos) {
                        c.ti = std::atoi(tok.substr(s1 + 1u).c_str());
                    } else {
                        if (s2 > s1 + 1u) c.ti = std::atoi(tok.substr(s1 + 1u, s2 - s1 - 1u).c_str());
                        c.ni = std::atoi(tok.substr(s2 + 1u).c_str());
                    }
                }
                corners.push_back(c);
            }
            auto resolve_idx = [](int idx, size_t n) -> int {
                if (idx > 0 && static_cast<size_t>(idx) <= n) return idx - 1;
                if (idx < 0 && static_cast<size_t>(-idx) <= n) return static_cast<int>(n) + idx;
                return -1;
            };
            for (size_t k = 1; k + 1u < corners.size(); ++k) {
                const Corner cs[3] = { corners[0], corners[k], corners[k + 1u] };
                WbTaggedTri wt;
                wt.raw_material = cur_mat;
                wt.mesh_name = cur_obj;
                wt.collection_name = cur_grp;
                int emit_render = 1, fl = 0, po = 0;
                uint32_t contents = DF_BCM_CONTENTS_SOLID;
                world_classify_material(cur_mat.c_str(), &emit_render, &contents, &fl, &po);
                wt.tri.emit_render = emit_render;
                wt.tri.contents = contents;
                strncpy_s(wt.tri.material, sizeof(wt.tri.material), cur_mat.c_str(), _TRUNCATE);

                bool valid = true;
                bool had_norm = true;
                for (int c = 0; c < 3; ++c) {
                    int pi = resolve_idx(cs[c].vi, pos.size());
                    if (pi < 0) { valid = false; break; }
                    wt.tri.v[c][0] = pos[pi].x;
                    wt.tri.v[c][1] = pos[pi].y;
                    wt.tri.v[c][2] = pos[pi].z;
                    int ti = resolve_idx(cs[c].ti, uvs.size());
                    if (ti >= 0) {
                        wt.tri.uv[c][0] = uvs[ti].first;
                        wt.tri.uv[c][1] = 1.0f - uvs[ti].second;
                    }
                    int ni = resolve_idx(cs[c].ni, nrm.size());
                    if (ni >= 0) {
                        wt.tri.n[c][0] = nrm[ni].x;
                        wt.tri.n[c][1] = nrm[ni].y;
                        wt.tri.n[c][2] = nrm[ni].z;
                    } else {
                        had_norm = false;
                    }
                }
                if (!valid) continue;
                if (!had_norm) compute_flat_normal(wt.tri);
                out_tris.push_back(std::move(wt));
            }
        }
    }

    if (out_tris.empty()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBWD_OBJ_EMPTY", full_path.c_str(), 0, "No triangles decoded from .obj source.");
        return false;
    }
    return true;
}

/* Append 12 triangles (6 outward box faces) for a fused static dressing prop */
void append_box_tris(std::vector<WbTaggedTri> &dst, const float center[3], const float half_ext[3],
                     const std::string &mat_name, const std::string &mesh_name, const std::string &coll_name,
                     uint32_t contents, int emit_render)
{
    const float x0 = center[0] - half_ext[0], x1 = center[0] + half_ext[0];
    const float y0 = center[1] - half_ext[1], y1 = center[1] + half_ext[1];
    const float z0 = center[2] - half_ext[2], z1 = center[2] + half_ext[2];

    struct QuadFace { float c[4][3]; float n[3]; };
    const QuadFace faces[6] = {
        { { {x0,y0,z0}, {x0,y0,z1}, {x0,y1,z1}, {x0,y1,z0} }, { -1, 0, 0 } },
        { { {x1,y0,z0}, {x1,y1,z0}, {x1,y1,z1}, {x1,y0,z1} }, {  1, 0, 0 } },
        { { {x0,y0,z0}, {x1,y0,z0}, {x1,y0,z1}, {x0,y0,z1} }, {  0,-1, 0 } },
        { { {x0,y1,z0}, {x0,y1,z1}, {x1,y1,z1}, {x1,y1,z0} }, {  0, 1, 0 } },
        { { {x0,y0,z0}, {x0,y1,z0}, {x1,y1,z0}, {x1,y0,z0} }, {  0, 0,-1 } },
        { { {x0,y0,z1}, {x1,y0,z1}, {x1,y1,z1}, {x0,y1,z1} }, {  0, 0, 1 } }
    };
    const float q_uv[4][2] = { {0,0}, {1,0}, {1,1}, {0,1} };
    const int tri_idx[2][3] = { {0,1,2}, {0,2,3} };

    for (int f = 0; f < 6; ++f) {
        for (int t = 0; t < 2; ++t) {
            WbTaggedTri wt;
            wt.raw_material = mat_name;
            wt.mesh_name = mesh_name;
            wt.collection_name = coll_name;
            wt.tri.contents = contents;
            wt.tri.emit_render = emit_render;
            strncpy_s(wt.tri.material, sizeof(wt.tri.material), mat_name.c_str(), _TRUNCATE);
            for (int c = 0; c < 3; ++c) {
                int vi = tri_idx[t][c];
                std::memcpy(wt.tri.v[c], faces[f].c[vi], 12u);
                std::memcpy(wt.tri.uv[c], q_uv[vi], 8u);
                std::memcpy(wt.tri.n[c], faces[f].n, 12u);
            }
            dst.push_back(std::move(wt));
        }
    }
}

/* Non-destructive 2D doorway aperture CSG clipper preserving UV, normal, rgba, and surface tags */
struct ClipCorner {
    float p[3];
    float uv[2];
    float n[3];
};

size_t clip_ring_axis(const ClipCorner *in_v, size_t n, int axis, float val, float sign, ClipCorner *out_v)
{
    size_t out_n = 0;
    for (size_t i = 0; i < n; ++i) {
        const ClipCorner &a = in_v[(i + n - 1u) % n];
        const ClipCorner &b = in_v[i];
        float sa = sign * (a.p[axis] - val);
        float sb = sign * (b.p[axis] - val);
        if (sa * sb < 0.0f) {
            float t = sa / (sa - sb);
            ClipCorner mid{};
            for (int k = 0; k < 3; ++k) {
                mid.p[k] = a.p[k] + t * (b.p[k] - a.p[k]);
                mid.n[k] = a.n[k] + t * (b.n[k] - a.n[k]);
            }
            mid.p[axis] = val;
            for (int k = 0; k < 2; ++k) mid.uv[k] = a.uv[k] + t * (b.uv[k] - a.uv[k]);
            out_v[out_n++] = mid;
        }
        if (sb >= 0.0f) out_v[out_n++] = b;
    }
    return out_n;
}

bool tri_overlaps_aabb(const world_tri_t &t, const float box[6])
{
    float tmin[3] = { t.v[0][0], t.v[0][1], t.v[0][2] };
    float tmax[3] = { tmin[0], tmin[1], tmin[2] };
    for (int c = 1; c < 3; ++c) {
        for (int k = 0; k < 3; ++k) {
            if (t.v[c][k] < tmin[k]) tmin[k] = t.v[c][k];
            if (t.v[c][k] > tmax[k]) tmax[k] = t.v[c][k];
        }
    }
    for (int k = 0; k < 3; ++k) {
        if (tmax[k] <= box[k] + 0.25f || tmin[k] >= box[k + 3] - 0.25f) return false;
    }
    return true;
}

void pick_tint_for_stem(const std::string &stem, uint8_t out_rgba[4])
{
    uint32_t h = 2166136261u;
    for (unsigned char c : stem) h = (h ^ c) * 16777619u;
    if (is_grate_or_railing_name(stem)) {
        out_rgba[0] = 88u; out_rgba[1] = 96u; out_rgba[2] = 108u; out_rgba[3] = 255u;
    } else if (stem.find("sky") != std::string::npos) {
        out_rgba[0] = 68u; out_rgba[1] = 92u; out_rgba[2] = 132u; out_rgba[3] = 255u;
    } else if (stem.find("decal") != std::string::npos) {
        out_rgba[0] = 210u; out_rgba[1] = 158u; out_rgba[2] = 46u; out_rgba[3] = 255u;
    } else if (stem.find("floor") != std::string::npos || stem.find("stair") != std::string::npos) {
        out_rgba[0] = 112u; out_rgba[1] = 116u; out_rgba[2] = 124u; out_rgba[3] = 255u;
    } else {
        out_rgba[0] = static_cast<uint8_t>(100u + (h % 90u));
        out_rgba[1] = static_cast<uint8_t>(104u + ((h >> 8) % 85u));
        out_rgba[2] = static_cast<uint8_t>(110u + ((h >> 16) % 85u));
        out_rgba[3] = 255u;
    }
}

std::string qualify_or_provision_material(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                          const std::string &salt, const std::string &raw_slot,
                                          const std::vector<MaterialRemapRule> &remaps,
                                          bool force_two_sided, bool provision, df_diag_list_t *diags)
{
    std::string target = raw_slot.empty() ? std::string("_default") : raw_slot;
    bool two_sided = force_two_sided || is_grate_or_railing_name(target);

    for (const auto &mr : remaps) {
        if (_stricmp(mr.source_slot.c_str(), raw_slot.c_str()) == 0 || contains_ci_str(raw_slot, mr.source_slot)) {
            target = mr.target_material;
            if (mr.two_sided) two_sided = true;
            break;
        }
    }

    if (target.empty() || target[0] == '_') return "_default";

    std::string norm = wbwd_norm_slashes(target);
    std::string mod_prefix = "mods/" + salt + "/";
    if (_strnicmp(norm.c_str(), mod_prefix.c_str(), mod_prefix.size()) == 0) {
        std::string stem = wbwd_sanitize_stem(norm.substr(mod_prefix.size()));
        if (provision) {
            uint8_t tint[4];
            pick_tint_for_stem(stem, tint);
            wbwd_ensure_mod_material(bus, mod_dir, salt, stem, tint, two_sided, diags);
        }
        return mod_prefix + stem;
    }

    /* Check if stock archive explicitly carries this material decl */
    if (core && core->has_doom_install) {
        std::string stock_req = "generated/decls/material/" + to_lower_ascii(norm) + ".decl";
        if (df_core_stock_exists(core, stock_req.c_str())) {
            return to_lower_ascii(norm);
        }
    }

    /* Auto-qualify custom room/TrenchBroom/Blender slot into mod namespace & provision material+bimage */
    std::string stem = wbwd_sanitize_stem(norm);
    if (stem.empty() || stem == "default") return "_default";
    if (provision) {
        uint8_t tint[4];
        pick_tint_for_stem(stem, tint);
        wbwd_ensure_mod_material(bus, mod_dir, salt, stem, tint, two_sided, diags);
    }
    return mod_prefix + stem;
}

/* ---------------- Inline BMODEL (0x1b4c4d42) Serializer with RGBA8 Support ---------------- */

uint32_t crc32_bytes(const char *s, size_t n)
{
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; ++i) {
        crc ^= static_cast<uint8_t>(s[i]);
        for (int b = 0; b < 8; ++b) {
            crc = (crc >> 1) ^ (0xEDB88320u & static_cast<uint32_t>(-static_cast<int32_t>(crc & 1u)));
        }
    }
    return ~crc;
}

uint8_t pack_snorm_u8(float v)
{
    int q = static_cast<int>(std::floor(128.0f + 127.0f * v + 0.5f));
    if (q < 0) q = 0;
    if (q > 255) q = 255;
    return static_cast<uint8_t>(q);
}

void pack_bmodel_vert48(uint8_t dst48[48], const float p[3], const float uv[2], const float n[3], const uint8_t rgba[4])
{
    static const uint8_t kTail16[16] = {
        0, 0, 0, 0, 0, 0, 0, 0, 0xFF, 0xFF, 0, 0, 0, 0, 0, 0
    };
    w_buf_t tmp;
    w_buf_init(&tmp);
    w_buf_f32be(&tmp, p[0]); w_buf_f32be(&tmp, p[1]); w_buf_f32be(&tmp, p[2]);
    w_buf_f32be(&tmp, uv[0]); w_buf_f32be(&tmp, uv[1]);
    std::memcpy(dst48, tmp.data, 20u);
    w_buf_free(&tmp);

    dst48[20] = pack_snorm_u8(n[0]);
    dst48[21] = pack_snorm_u8(n[1]);
    dst48[22] = pack_snorm_u8(n[2]);
    dst48[23] = 0u;

    float tx = (std::fabs(n[2]) < 0.9f) ? -n[1] : 1.0f;
    float ty = (std::fabs(n[2]) < 0.9f) ?  n[0] : 0.0f;
    float tl = std::sqrt(tx * tx + ty * ty);
    if (tl > 1e-6f) { tx /= tl; ty /= tl; }
    dst48[24] = pack_snorm_u8(tx);
    dst48[25] = pack_snorm_u8(ty);
    dst48[26] = pack_snorm_u8(0.0f);
    dst48[27] = 0u;

    dst48[28] = rgba[0];
    dst48[29] = rgba[1];
    dst48[30] = rgba[2];
    dst48[31] = rgba[3];
    std::memcpy(dst48 + 32u, kTail16, 16u);
}

bool serialize_bmodel_bytes(const std::vector<WbTaggedTri> &in_tris, std::vector<uint8_t> &out_bytes)
{
    static const uint8_t kEditorHdr[8] = { 0x1B, 0x4C, 0x4D, 0x42, 0x50, 0xE5, 0xBC, 0x05 };
    static const uint8_t kDesc[4] = { 0x00, 0x01, 0x80, 0x1F };
    static const uint8_t kMark[4] = { 0x1B, 0x4C, 0x4D, 0x42 };
    static const float kHFloats[10] = { 1, 1, 1, 0, 0, 0, 1, 1, 0, 0 };

    if (in_tris.empty()) return false;
    std::vector<WbTaggedTri> sorted = in_tris;
    std::sort(sorted.begin(), sorted.end(), [](const WbTaggedTri &a, const WbTaggedTri &b) {
        const char *ma = a.tri.material[0] ? a.tri.material : "_default";
        const char *mb = b.tri.material[0] ? b.tri.material : "_default";
        return std::strcmp(ma, mb) < 0;
    });

    const size_t kMaxTrisPerSurf = 21845u;
    size_t num_surfs = 0;
    for (size_t i = 0; i < sorted.size(); ) {
        const char *m0 = sorted[i].tri.material[0] ? sorted[i].tri.material : "_default";
        size_t end = i + 1u;
        while (end < sorted.size() && (end - i) < kMaxTrisPerSurf) {
            const char *m1 = sorted[end].tri.material[0] ? sorted[end].tri.material : "_default";
            if (std::strcmp(m0, m1) != 0) break;
            ++end;
        }
        ++num_surfs;
        i = end;
    }

    w_buf_t b;
    w_buf_init(&b);
    w_buf_put(&b, kEditorHdr, 8u);
    w_buf_u32be(&b, static_cast<uint32_t>(num_surfs));

    for (size_t start = 0; start < sorted.size(); ) {
        const char *mat = sorted[start].tri.material[0] ? sorted[start].tri.material : "_default";
        size_t end = start + 1u;
        while (end < sorted.size() && (end - start) < kMaxTrisPerSurf) {
            const char *m1 = sorted[end].tri.material[0] ? sorted[end].tri.material : "_default";
            if (std::strcmp(mat, m1) != 0) break;
            ++end;
        }
        size_t ntri = end - start;
        size_t mlen = std::strlen(mat);
        uint32_t nv = static_cast<uint32_t>(ntri * 3u);

        w_buf_u32le(&b, static_cast<uint32_t>(mlen));
        w_buf_put(&b, mat, mlen);
        w_buf_u32be(&b, crc32_bytes(mat, mlen));
        w_buf_u32be(&b, 0xFFFFFFFFu);
        w_buf_u32be(&b, 0u);
        w_buf_u32be(&b, 0u);
        w_buf_u32be(&b, nv);
        w_buf_u32be(&b, nv);
        w_buf_put(&b, kDesc, 4u);
        for (int f = 0; f < 10; ++f) w_buf_f32be(&b, kHFloats[f]);

        float smin[3] = {  1e30f,  1e30f,  1e30f };
        float smax[3] = { -1e30f, -1e30f, -1e30f };
        for (size_t t = 0; t < ntri; ++t) {
            const WbTaggedTri &wt = sorted[start + t];
            const int order[3] = { 0, 2, 1 };
            for (int c = 0; c < 3; ++c) {
                int sc = order[c];
                uint8_t v48[48];
                pack_bmodel_vert48(v48, wt.tri.v[sc], wt.tri.uv[sc], wt.tri.n[sc], wt.rgba);
                w_buf_put(&b, v48, 48u);
                for (int k = 0; k < 3; ++k) {
                    if (wt.tri.v[sc][k] < smin[k]) smin[k] = wt.tri.v[sc][k];
                    if (wt.tri.v[sc][k] > smax[k]) smax[k] = wt.tri.v[sc][k];
                }
            }
        }
        for (uint32_t idx = 0; idx < nv; ++idx) w_buf_u16be(&b, static_cast<uint16_t>(idx));
        for (int k = 0; k < 3; ++k) w_buf_f32be(&b, smin[k]);
        for (int k = 0; k < 3; ++k) w_buf_f32be(&b, smax[k]);
        w_buf_u32be(&b, 0u);
        w_buf_put(&b, kMark, 4u);
        start = end;
    }

    w_buf_u32be(&b, static_cast<uint32_t>(num_surfs));
    size_t surf_idx = 0;
    for (size_t start = 0; start < sorted.size(); ++surf_idx) {
        const char *mat = sorted[start].tri.material[0] ? sorted[start].tri.material : "_default";
        size_t end = start + 1u;
        while (end < sorted.size() && (end - start) < kMaxTrisPerSurf) {
            const char *m1 = sorted[end].tri.material[0] ? sorted[end].tri.material : "_default";
            if (std::strcmp(mat, m1) != 0) break;
            ++end;
        }
        size_t ntri = end - start;
        size_t mlen = std::strlen(mat);
        w_buf_u32le(&b, static_cast<uint32_t>(mlen));
        w_buf_put(&b, mat, mlen);
        w_buf_u32be(&b, static_cast<uint32_t>(surf_idx));
        w_buf_u32be(&b, 0u);
        w_buf_u32be(&b, static_cast<uint32_t>(ntri * 3u - 1u));
        start = end;
    }

    if (b.oom) { w_buf_free(&b); return false; }
    out_bytes.assign(b.data, b.data + b.len);
    w_buf_free(&b);
    return true;
}

void make_schematic_quad(const float c0[3], const float c1[3], const float c2[3], const float c3[3],
                         const float n[3], std::vector<WbTaggedTri> &out)
{
    WbTaggedTri t0, t1;
    std::memcpy(t0.tri.v[0], c0, 12u); std::memcpy(t0.tri.v[1], c1, 12u); std::memcpy(t0.tri.v[2], c2, 12u);
    std::memcpy(t1.tri.v[0], c0, 12u); std::memcpy(t1.tri.v[1], c2, 12u); std::memcpy(t1.tri.v[2], c3, 12u);
    for (int c = 0; c < 3; ++c) {
        std::memcpy(t0.tri.n[c], n, 12u);
        std::memcpy(t1.tri.n[c], n, 12u);
    }
    t0.tri.emit_render = t1.tri.emit_render = 1;
    strncpy_s(t0.tri.material, sizeof(t0.tri.material), "_default", _TRUNCATE);
    strncpy_s(t1.tri.material, sizeof(t1.tri.material), "_default", _TRUNCATE);
    out.push_back(std::move(t0));
    out.push_back(std::move(t1));
}

/* Patch BCM8 Table 2 surface_type (bytes +8..+11 of each 16-byte Table 2 record) when authored */
void patch_bcm8_surface_types(std::vector<uint8_t> &bcm, const std::vector<SurfaceRule> &rules)
{
    df_bcm_info_t binfo{};
    df_diag_list_t ign{};
    df_diag_list_init(&ign);
    if (!df_validate_bcm8_bytes(bcm.data(), bcm.size(), &binfo, &ign)) {
        df_diag_list_free(&ign);
        return;
    }
    df_diag_list_free(&ign);

    auto put_be32 = [](uint8_t *p, uint32_t v) {
        p[0] = static_cast<uint8_t>(v >> 24);
        p[1] = static_cast<uint8_t>((v >> 16) & 0xFFu);
        p[2] = static_cast<uint8_t>((v >> 8) & 0xFFu);
        p[3] = static_cast<uint8_t>(v & 0xFFu);
    };

    size_t pos = 61u + static_cast<size_t>(binfo.outer_node_count) * 16u + 4u;
    for (uint32_t a = 0; a < binfo.area_count; ++a) {
        uint32_t body_sz = w_rd_u32be(bcm.data() + pos);
        uint8_t *body = bcm.data() + pos + 32u;
        uint32_t cnt2 = w_rd_u32be(body + 36u + 2u * 8u);
        uint32_t off2 = w_rd_u32be(body + 40u + 2u * 8u);
        for (uint32_t m = 0; m < cnt2; ++m) {
            uint8_t *rec = body + off2 + static_cast<size_t>(m) * 16u;
            uint32_t mcontents = w_rd_u32be(rec);
            for (const auto &sr : rules) {
                if (sr.surface_type > 0u && sr.contents_mask == mcontents) {
                    put_be32(rec + 8u, std::min<uint32_t>(sr.surface_type, 41u));
                }
            }
        }
        pos += 32u + body_sz;
    }
}

struct BcmPolyTri {
    double v[3][3];
    uint32_t mask = 0u;
};

bool extract_bcm8_tris(const uint8_t *raw, size_t len, std::vector<BcmPolyTri> &out_tris)
{
    out_tris.clear();
    df_bcm_info_t binfo{};
    df_diag_list_t ign{};
    df_diag_list_init(&ign);
    if (!df_validate_bcm8_bytes(raw, len, &binfo, &ign)) {
        df_diag_list_free(&ign);
        return false;
    }
    df_diag_list_free(&ign);

    size_t pos = 61u + static_cast<size_t>(binfo.outer_node_count) * 16u + 4u;
    for (uint32_t a = 0; a < binfo.area_count; ++a) {
        uint32_t body_sz = w_rd_u32be(raw + pos);
        const uint8_t *body = raw + pos + 32u;
        uint32_t cnt[9]{}, off[9]{};
        for (int t = 0; t < 9; ++t) {
            cnt[t] = w_rd_u32be(body + 36u + static_cast<size_t>(t) * 8u);
            off[t] = w_rd_u32be(body + 40u + static_cast<size_t>(t) * 8u);
        }

        auto read_vert = [&](uint16_t vi, double dst[3]) {
            if (vi >= cnt[6]) { dst[0] = dst[1] = dst[2] = 0.0; return; }
            const uint8_t *vp = body + off[6] + static_cast<size_t>(vi) * 16u;
            dst[0] = static_cast<double>(w_rd_f32be(vp + 0u));
            dst[1] = static_cast<double>(w_rd_f32be(vp + 4u));
            dst[2] = static_cast<double>(w_rd_f32be(vp + 8u));
        };

        for (uint32_t p = 0; p < cnt[3]; ++p) {
            const uint8_t *pr = body + off[3] + static_cast<size_t>(p) * 16u;
            uint8_t midx = pr[12];
            uint8_t ecnt = pr[13];
            uint16_t fdir = w_rd_u16be(pr + 14u);
            if (midx >= cnt[2] || ecnt < 3u) continue;
            uint32_t mcontents = w_rd_u32be(body + off[2] + static_cast<size_t>(midx) * 16u);

            std::vector<std::array<double, 3>> ring;
            ring.reserve(ecnt);
            for (uint8_t e = 0; e < ecnt; ++e) {
                uint16_t de = w_rd_u16be(body + off[4] + static_cast<size_t>(fdir + e) * 2u);
                bool rev = (de & 0x8000u) != 0u;
                uint16_t ei = de & 0x7FFFu;
                if (ei >= cnt[5]) break;
                const uint8_t *ep = body + off[5] + static_cast<size_t>(ei) * 4u;
                uint16_t vu = w_rd_u16be(ep + 0u);
                uint16_t vv = w_rd_u16be(ep + 2u);
                std::array<double, 3> pt{};
                read_vert(rev ? vv : vu, pt.data());
                ring.push_back(pt);
            }
            if (ring.size() < 3u) continue;
            for (size_t k = 1; k + 1u < ring.size(); ++k) {
                BcmPolyTri bt{};
                bt.mask = mcontents;
                for (int d = 0; d < 3; ++d) {
                    bt.v[0][d] = ring[0][d];
                    bt.v[1][d] = ring[k][d];
                    bt.v[2][d] = ring[k + 1u][d];
                }
                out_tris.push_back(bt);
            }
        }
        pos += 32u + body_sz;
    }
    return true;
}

/* Double-precision two-sided segment [orig -> orig + seg] vs triangle intersection (t in [0, 1]) */
bool segment_hits_tri(const double orig[3], const double seg[3], const double v[3][3], double &out_t)
{
    const double e1[3] = { v[1][0] - v[0][0], v[1][1] - v[0][1], v[1][2] - v[0][2] };
    const double e2[3] = { v[2][0] - v[0][0], v[2][1] - v[0][1], v[2][2] - v[0][2] };
    const double h[3] = {
        seg[1] * e2[2] - seg[2] * e2[1],
        seg[2] * e2[0] - seg[0] * e2[2],
        seg[0] * e2[1] - seg[1] * e2[0]
    };
    const double a = e1[0] * h[0] + e1[1] * h[1] + e1[2] * h[2];
    if (std::fabs(a) < 1e-9) return false;
    const double f = 1.0 / a;
    const double s[3] = { orig[0] - v[0][0], orig[1] - v[0][1], orig[2] - v[0][2] };
    const double u = f * (s[0] * h[0] + s[1] * h[1] + s[2] * h[2]);
    if (u < -1e-6 || u > 1.0 + 1e-6) return false;
    const double q[3] = {
        s[1] * e1[2] - s[2] * e1[1],
        s[2] * e1[0] - s[0] * e1[2],
        s[0] * e1[1] - s[1] * e1[0]
    };
    const double w = f * (seg[0] * q[0] + seg[1] * q[1] + seg[2] * q[2]);
    if (w < -1e-6 || u + w > 1.0 + 1e-6) return false;
    const double t = f * (e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2]);
    if (t < 0.0 || t > 1.0) return false;
    out_t = t;
    return true;
}

} /* namespace */

/* ---------------- Unified Non-Destructive Room Scene Pipeline ---------------- */

bool wbwd_build_tagged_scene(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                             const std::string &salt, WorldDocRecipe &recipe,
                             bool apply_stage2_portals, bool apply_stage3_rules,
                             bool provision_materials, WbRoomScene &out_scene, df_diag_list_t *diags)
{
    out_scene = WbRoomScene{};
    if (recipe.source_path.empty()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBWD_MISSING_SOURCE", wbwd_recipe_rel_path(recipe.room_name).c_str(), 0,
                    "WorldDoc recipe requires non-empty geometry.source_path (.map/.obj/.fbx/.glb/.gltf).");
        return false;
    }

    std::string full_src = wbwd_join_path(mod_dir, recipe.source_path);
    if (!wbwd_file_exists(full_src) && wbwd_file_exists(recipe.source_path)) {
        full_src = recipe.source_path;
    }
    if (!wbwd_file_exists(full_src)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBWD_SOURCE_NOT_FOUND", full_src.c_str(), 0,
                    "WorldDoc upstream geometry source file does not exist.");
        return false;
    }

    /* 1. Parse raw source geometry */
    std::vector<WbTaggedTri> raw_tris;
    if (ends_with_ci(full_src, ".obj")) {
        if (!parse_tagged_obj(full_src, raw_tris, diags)) return false;
    } else {
        world_scene_t ws;
        world_scene_init(&ws);
        if (!world_parse_mesh_file(full_src.c_str(), &ws, diags)) {
            world_scene_free(&ws);
            return false;
        }
        raw_tris.reserve(ws.tri_count);
        for (size_t i = 0; i < ws.tri_count; ++i) {
            WbTaggedTri wt;
            wt.tri = ws.tris[i];
            wt.raw_material = ws.tris[i].material;
            /* Derive mesh/collection tag from material path tokens for .map/.glb/.fbx */
            std::string sl = wbwd_norm_slashes(wt.raw_material);
            size_t slash = sl.find_last_of('/');
            wt.collection_name = (slash != std::string::npos) ? sl.substr(0, slash) : "worldspawn";
            wt.mesh_name = (slash != std::string::npos) ? sl.substr(slash + 1u) : sl;
            raw_tris.push_back(std::move(wt));
        }
        /* Adopt .map embedded flight volumes, portals, and sound zones if recipe lists are empty */
        for (size_t f = 0; f < ws.flight_count; ++f) {
            Aabb3 fb;
            fb.expand_pt(ws.flight_boxes[f].b[0], ws.flight_boxes[f].b[1], ws.flight_boxes[f].b[2]);
            fb.expand_pt(ws.flight_boxes[f].b[3], ws.flight_boxes[f].b[4], ws.flight_boxes[f].b[5]);
            out_scene.flight_boxes.push_back(fb);
        }
        if (recipe.portals.empty() && ws.portal_count > 0u) {
            for (size_t p = 0; p < ws.portal_count; ++p) {
                PortalSpec ps;
                ps.id = "map_portal_" + std::to_string(p);
                const float *pb = ws.portals[p].bounds;
                ps.center_xyz[0] = 0.5f * (pb[0] + pb[3]);
                ps.center_xyz[1] = 0.5f * (pb[1] + pb[4]);
                ps.center_xyz[2] = pb[2];
                float dx_lo = std::fabs(ps.center_xyz[0] - ws.bounds[0]);
                float dx_hi = std::fabs(ps.center_xyz[0] - ws.bounds[3]);
                float dy_lo = std::fabs(ps.center_xyz[1] - ws.bounds[1]);
                float dy_hi = std::fabs(ps.center_xyz[1] - ws.bounds[4]);
                float best = dx_hi; ps.yaw_deg = 0;
                if (dy_hi < best) { best = dy_hi; ps.yaw_deg = 90; }
                if (dx_lo < best) { best = dx_lo; ps.yaw_deg = 180; }
                if (dy_lo < best) { best = dy_lo; ps.yaw_deg = 270; }
                recipe.portals.push_back(std::move(ps));
            }
        }
        if (recipe.acoustic_zones.empty() && ws.sound_zone_count > 0u) {
            for (size_t z = 0; z < ws.sound_zone_count; ++z) {
                AcousticZoneSpec az;
                az.name = "map_zone_" + std::to_string(z);
                std::memcpy(az.bounds, ws.sound_zones[z].bounds, sizeof(az.bounds));
                az.environment_slot = ws.sound_zones[z].environment_slot;
                recipe.acoustic_zones.push_back(std::move(az));
            }
        }
        world_scene_free(&ws);
    }

    /* 2. Stage 1: Scale, caulk/nodraw strip, legacy 2D fire-card stripper -> native FX anchors */
    float unit_scale = (_stricmp(recipe.source_units.c_str(), "meters") == 0) ? kMetersToDoomUnits : 1.0f;
    float eff_scale = unit_scale * ((recipe.custom_scale > 1e-5f) ? recipe.custom_scale : 1.0f);

    std::vector<FireEmitterAnchor> detected_fires;
    out_scene.tris.reserve(raw_tris.size() + 64u);

    for (auto &wt : raw_tris) {
        if (std::fabs(eff_scale - 1.0f) > 1e-6f) {
            for (int c = 0; c < 3; ++c) {
                wt.tri.v[c][0] *= eff_scale;
                wt.tri.v[c][1] *= eff_scale;
                wt.tri.v[c][2] *= eff_scale;
            }
        }

        /* Legacy 2D WaW / Doom 3 static fire-sprite card stripper */
        if (recipe.strip_legacy_fire_cards &&
            is_legacy_fire_card_surface(wt.raw_material, wt.mesh_name, wt.collection_name)) {
            out_scene.stripped_fire_card_count++;
            float cx = (wt.tri.v[0][0] + wt.tri.v[1][0] + wt.tri.v[2][0]) / 3.0f;
            float cy = (wt.tri.v[0][1] + wt.tri.v[1][1] + wt.tri.v[2][1]) / 3.0f;
            float cz = std::min({ wt.tri.v[0][2], wt.tri.v[1][2], wt.tri.v[2][2] });
            bool merged = false;
            for (auto &fa : detected_fires) {
                float dx = fa.origin[0] - cx, dy = fa.origin[1] - cy, dz = fa.origin[2] - cz;
                if (dx * dx + dy * dy + dz * dz < 64.0f * 64.0f) {
                    fa.origin[0] = 0.5f * (fa.origin[0] + cx);
                    fa.origin[1] = 0.5f * (fa.origin[1] + cy);
                    fa.origin[2] = std::min(fa.origin[2], cz);
                    merged = true;
                    break;
                }
            }
            if (!merged) {
                FireEmitterAnchor fa;
                fa.name = "fx_fire_anchor_" + std::to_string(detected_fires.size());
                fa.origin[0] = cx; fa.origin[1] = cy; fa.origin[2] = cz;
                fa.fx_decl = "mods/" + salt + "/" + recipe.room_name + "_fire_fx";
                fa.source_material = wt.raw_material;
                detected_fires.push_back(std::move(fa));
            }
            continue;
        }

        if (recipe.strip_caulk_nodraw && is_caulk_or_tool_mat(wt.raw_material)) {
            if (wt.tri.emit_render != 0) out_scene.stripped_caulk_count++;
            wt.tri.emit_render = 0;
            if (wt.raw_material.find("caulk") != std::string::npos && wt.tri.contents == 0u) {
                /* Pure caulk structural backing keeps solid collision if classified so, else skipped */
            }
            if (wt.tri.contents == 0u) continue;
        }

        for (int c = 0; c < 3; ++c) {
            out_scene.raw_bounds.expand_pt(wt.tri.v[c][0], wt.tri.v[c][1], wt.tri.v[c][2]);
        }
        out_scene.tris.push_back(std::move(wt));
    }

    if (!detected_fires.empty()) {
        recipe.fire_anchors = detected_fires;
        out_scene.fire_anchors = detected_fires;
        if (provision_materials) {
            std::string fx_rel = "effects/" + recipe.room_name + "_fire_fx.decl";
            if (!wbwd_file_exists(wbwd_join_path(mod_dir, fx_rel))) {
                std::string fx_txt =
                    "{\n"
                    "\tedit = {\n"
                    "\t\teditEvents = {\n"
                    "\t\t\tnum = 1;\n"
                    "\t\t\titem[0] = {\n"
                    "\t\t\t\tname = \"fire_light\";\n"
                    "\t\t\t\ttype = \"FX_LIGHT\";\n"
                    "\t\t\t\tlooping = true;\n"
                    "\t\t\t\tduration = 1000;\n"
                    "\t\t\t};\n"
                    "\t\t};\n"
                    "\t};\n"
                    "}\n";
                wbwd_write_cooked_decl(bus, mod_dir, fx_rel.c_str(), fx_txt, nullptr, diags);
            }
        }
    } else {
        out_scene.fire_anchors = recipe.fire_anchors;
    }

    if (!out_scene.raw_bounds.valid() || out_scene.tris.empty()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBWD_EMPTY_SCENE", full_src.c_str(), 0,
                    "Scene produced zero triangles after Stage 1 filtering.");
        return false;
    }

    /* Open-roof `_sky_surface` cubemap cap builder (skybox_degamma-safe linear sky material) */
    if (recipe.build_open_roof_sky_cap) {
        std::string sky_stem = recipe.sky_material.empty()
                             ? (recipe.room_name + "_sky")
                             : wbwd_sanitize_stem(recipe.sky_material);
        std::string sky_mat = qualify_or_provision_material(core, bus, mod_dir, salt,
                                                            "mods/" + salt + "/" + sky_stem,
                                                            recipe.material_remaps, true, provision_materials, diags);
        const float x0 = out_scene.raw_bounds.bmin[0], x1 = out_scene.raw_bounds.bmax[0];
        const float y0 = out_scene.raw_bounds.bmin[1], y1 = out_scene.raw_bounds.bmax[1];
        const float zt = out_scene.raw_bounds.bmax[2];
        const float c0[3] = { x0, y0, zt }, c1[3] = { x0, y1, zt };
        const float c2[3] = { x1, y1, zt }, c3[3] = { x1, y0, zt };
        const float dn[3] = { 0.0f, 0.0f, -1.0f };
        const float corners[2][3][3] = { { {c0[0],c0[1],c0[2]}, {c1[0],c1[1],c1[2]}, {c2[0],c2[1],c2[2]} },
                                         { {c0[0],c0[1],c0[2]}, {c2[0],c2[1],c2[2]}, {c3[0],c3[1],c3[2]} } };
        const float uvs[2][3][2] = { { {0,0}, {0,1}, {1,1} }, { {0,0}, {1,1}, {1,0} } };
        for (int t = 0; t < 2; ++t) {
            WbTaggedTri st;
            st.raw_material = sky_mat;
            st.mesh_name = "_sky_surface";
            st.collection_name = "sky_dome";
            st.tri.contents = DF_BCM_CONTENTS_SOLID;
            st.tri.emit_render = 1;
            strncpy_s(st.tri.material, sizeof(st.tri.material), sky_mat.c_str(), _TRUNCATE);
            for (int c = 0; c < 3; ++c) {
                std::memcpy(st.tri.v[c], corners[t][c], 12u);
                std::memcpy(st.tri.uv[c], uvs[t][c], 8u);
                std::memcpy(st.tri.n[c], dn, 12u);
            }
            out_scene.tris.push_back(std::move(st));
            out_scene.sky_cap_tris++;
        }
    }

    /* Fused static dressing props (from 1-click budget optimizer or authored fusion) */
    for (const auto &pp : recipe.static_props) {
        if (!pp.fused_into_bmodel) continue;
        std::string pmat = qualify_or_provision_material(core, bus, mod_dir, salt, pp.material,
                                                         recipe.material_remaps, false, provision_materials, diags);
        size_t before = out_scene.tris.size();
        append_box_tris(out_scene.tris, pp.origin, pp.half_extents, pmat, pp.name, "fused_props",
                        DF_BCM_CONTENTS_SOLID, 1);
        out_scene.fused_prop_tris += (out_scene.tris.size() - before);
    }

    /* Stage 6 Static Coplanar Mesh Decals (0.2u normal offset, vertex.color.w = 255) */
    for (const auto &dc : recipe.static_decals) {
        std::string dmat = qualify_or_provision_material(core, bus, mod_dir, salt, dc.material,
                                                         recipe.material_remaps, true, provision_materials, diags);
        float nx = dc.normal_xyz[0], ny = dc.normal_xyz[1], nz = dc.normal_xyz[2];
        float nl = std::sqrt(nx * nx + ny * ny + nz * nz);
        if (nl > 1e-6f) { nx /= nl; ny /= nl; nz /= nl; }
        else { nx = 0.0f; ny = 0.0f; nz = 1.0f; }

        float ux = (std::fabs(nz) < 0.9f) ? -ny : 1.0f;
        float uy = (std::fabs(nz) < 0.9f) ?  nx : 0.0f;
        float uz = 0.0f;
        float ul = std::sqrt(ux * ux + uy * uy + uz * uz);
        if (ul > 1e-6f) { ux /= ul; uy /= ul; uz /= ul; }
        float vx = ny * uz - nz * uy;
        float vy = nz * ux - nx * uz;
        float vz = nx * uy - ny * ux;

        float hw = 0.5f * std::max(1.0f, dc.size_xy[0]);
        float hh = 0.5f * std::max(1.0f, dc.size_xy[1]);
        float off = std::max(0.05f, dc.normal_offset_u);
        float cx = dc.center_xyz[0] + nx * off;
        float cy = dc.center_xyz[1] + ny * off;
        float cz = dc.center_xyz[2] + nz * off;

        const float q[4][3] = {
            { cx - ux * hw - vx * hh, cy - uy * hw - vy * hh, cz - uz * hw - vz * hh },
            { cx + ux * hw - vx * hh, cy + uy * hw - vy * hh, cz + uz * hw - vz * hh },
            { cx + ux * hw + vx * hh, cy + uy * hw + vy * hh, cz + uz * hw + vz * hh },
            { cx - ux * hw + vx * hh, cy - uy * hw + vy * hh, cz - uz * hw + vz * hh }
        };
        const float uvs[4][2] = { {0,0}, {1,0}, {1,1}, {0,1} };
        const int idx[2][3] = { {0,1,2}, {0,2,3} };
        const float nvec[3] = { nx, ny, nz };

        for (int t = 0; t < 2; ++t) {
            WbTaggedTri dt;
            dt.raw_material = dmat;
            dt.mesh_name = dc.name;
            dt.collection_name = "static_decals";
            dt.tri.contents = 0u; /* Coplanar static mesh decal is visual-only */
            dt.tri.emit_render = 1;
            dt.rgba[0] = 255u; dt.rgba[1] = 255u; dt.rgba[2] = 255u; dt.rgba[3] = dc.alpha_u8;
            strncpy_s(dt.tri.material, sizeof(dt.tri.material), dmat.c_str(), _TRUNCATE);
            for (int c = 0; c < 3; ++c) {
                int vi = idx[t][c];
                std::memcpy(dt.tri.v[c], q[vi], 12u);
                std::memcpy(dt.tri.uv[c], uvs[vi], 8u);
                std::memcpy(dt.tri.n[c], nvec, 12u);
            }
            out_scene.tris.push_back(std::move(dt));
            out_scene.decal_tris++;
        }
    }

    /* Qualify & provision all visible render materials so Rule-46 sh_mb_build & render_sheet succeed */
    for (auto &wt : out_scene.tris) {
        if (wt.tri.emit_render) {
            std::string qmat = qualify_or_provision_material(
                core, bus, mod_dir, salt, wt.raw_material, recipe.material_remaps,
                is_grate_or_railing_name(wt.mesh_name) || is_grate_or_railing_name(wt.raw_material),
                provision_materials, diags);
            strncpy_s(wt.tri.material, sizeof(wt.tri.material), qmat.c_str(), _TRUNCATE);
        }
    }

    /* 3. Stage 2: 4-Yaw (0/90/180/270 deg) 512x256 (384x256 clear) Doorway CSG & Playable Bounds */
    out_scene.playable_bounds = out_scene.raw_bounds;
    if (apply_stage2_portals && !recipe.portals.empty()) {
        const Aabb3 &rb = out_scene.raw_bounds;
        for (size_t pi = 0; pi < recipe.portals.size(); ++pi) {
            const PortalSpec &ps = recipe.portals[pi];
            PortalEvalResult pev;
            pev.id = ps.id.empty() ? ("portal_" + std::to_string(pi)) : ps.id;
            int yaw = ((ps.yaw_deg % 360) + 360) % 360;
            /* Snap to nearest cardinal 90-degree yaw */
            int card = ((yaw + 45) / 90) % 4;
            pev.yaw_deg = card * 90;

            int axis = 0;       /* 0 = X wall, 1 = Y wall */
            int side = 1;       /* tangent axis along wall */
            float wall_coord = rb.bmax[0];
            float inward_sign = -1.0f;
            if (card == 0) {        /* 0 deg = East (+X) */
                axis = 0; side = 1; wall_coord = rb.bmax[0]; inward_sign = -1.0f;
                pev.dir_token = "PORTAL_DIR_POS_X";
            } else if (card == 1) { /* 90 deg = North (+Y) */
                axis = 1; side = 0; wall_coord = rb.bmax[1]; inward_sign = -1.0f;
                pev.dir_token = "PORTAL_DIR_POS_Y";
            } else if (card == 2) { /* 180 deg = West (-X) */
                axis = 0; side = 1; wall_coord = rb.bmin[0]; inward_sign =  1.0f;
                pev.dir_token = "PORTAL_DIR_NEG_X";
            } else {                /* 270 deg = South (-Y) */
                axis = 1; side = 0; wall_coord = rb.bmin[1]; inward_sign =  1.0f;
                pev.dir_token = "PORTAL_DIR_NEG_Y";
            }

            float mid = ps.center_xyz[side];
            float sill = ps.center_xyz[2];
            float frame_w = (ps.frame_width > 32.0f) ? ps.frame_width : 512.0f;
            float clear_w = (ps.clear_width > 32.0f) ? ps.clear_width : 384.0f;
            float p_h = (ps.height > 32.0f) ? ps.height : 256.0f;

            if (recipe.snap_portals_512x256) {
                frame_w = 512.0f;
                clear_w = 384.0f;
                p_h = 256.0f;
                mid = std::floor(mid / 256.0f + 0.5f) * 256.0f;
                float rlo = rb.bmin[side] + 256.0f;
                float rhi = rb.bmax[side] - 256.0f;
                if (rlo <= rhi) mid = std::clamp(mid, rlo, rhi);
                else mid = std::floor(0.5f * (rb.bmin[side] + rb.bmax[side]) + 0.5f);

                sill = std::floor(sill / 64.0f + 0.5f) * 64.0f;
                if (rb.bmax[2] - rb.bmin[2] >= 256.0f) {
                    if (sill < rb.bmin[2]) sill = std::ceil(rb.bmin[2] / 64.0f) * 64.0f;
                    if (sill + 256.0f > rb.bmax[2]) sill = std::floor((rb.bmax[2] - 256.0f) / 64.0f) * 64.0f;
                }
                wall_coord = std::floor(wall_coord + 0.5f);
            }

            pev.portal.bounds[axis] = wall_coord;
            pev.portal.bounds[axis + 3] = wall_coord;
            pev.portal.bounds[side] = mid - 0.5f * frame_w;
            pev.portal.bounds[side + 3] = mid + 0.5f * frame_w;
            pev.portal.bounds[2] = sill;
            pev.portal.bounds[5] = sill + p_h;
            pev.portal.clear_width = clear_w;

            /* Non-destructive doorway CSG subtraction across full perimeter wall slab thickness (28u) */
            const float slab_lo = (inward_sign < 0.0f) ? (wall_coord - 28.0f) : (wall_coord - 4.0f);
            const float slab_hi = (inward_sign < 0.0f) ? (wall_coord + 4.0f)  : (wall_coord + 28.0f);
            const float half_clear = 0.5f * clear_w;

            if (ps.cut_csg) {
                const float cuts[4][3] = {
                    { static_cast<float>(side), mid - half_clear,  1.0f },
                    { static_cast<float>(side), mid + half_clear, -1.0f },
                    { 2.0f,                     sill,              1.0f },
                    { 2.0f,                     sill + p_h,       -1.0f }
                };
                std::vector<WbTaggedTri> next_tris;
                next_tris.reserve(out_scene.tris.size() + 32u);

                for (const auto &wt : out_scene.tris) {
                    const world_tri_t &t = wt.tri;
                    bool coplanar_wall = (std::fabs(t.v[0][axis] - t.v[1][axis]) < 0.1f &&
                                          std::fabs(t.v[0][axis] - t.v[2][axis]) < 0.1f &&
                                          t.v[0][axis] >= slab_lo && t.v[0][axis] <= slab_hi);
                    bool overlaps = coplanar_wall;
                    if (overlaps) {
                        for (int c = 0; c < 4; ++c) {
                            int k = static_cast<int>(cuts[c][0]);
                            float lim = cuts[c][1], sgn = cuts[c][2];
                            if (!((t.v[0][k] - lim) * sgn > 1e-3f ||
                                  (t.v[1][k] - lim) * sgn > 1e-3f ||
                                  (t.v[2][k] - lim) * sgn > 1e-3f)) {
                                overlaps = false;
                                break;
                            }
                        }
                    }
                    if (!overlaps) {
                        next_tris.push_back(wt);
                        continue;
                    }

                    pev.cut_wall_tris++;
                    ClipCorner ring[32];
                    size_t rn = 3u;
                    for (int v = 0; v < 3; ++v) {
                        std::memcpy(ring[v].p, t.v[v], 12u);
                        std::memcpy(ring[v].uv, t.uv[v], 8u);
                        std::memcpy(ring[v].n, t.n[v], 12u);
                    }
                    for (int c = 0; c < 4 && rn >= 3u; ++c) {
                        int k = static_cast<int>(cuts[c][0]);
                        float lim = cuts[c][1], sgn = cuts[c][2];
                        ClipCorner outside[32], inside[32];
                        size_t on = clip_ring_axis(ring, rn, k, lim, -sgn, outside);
                        for (size_t j = 1u; j + 1u < on; ++j) {
                            WbTaggedTri piece = wt;
                            const ClipCorner *cv[3] = { &outside[0], &outside[j], &outside[j + 1u] };
                            for (int q = 0; q < 3; ++q) {
                                std::memcpy(piece.tri.v[q], cv[q]->p, 12u);
                                std::memcpy(piece.tri.uv[q], cv[q]->uv, 8u);
                                std::memcpy(piece.tri.n[q], cv[q]->n, 12u);
                            }
                            next_tris.push_back(std::move(piece));
                        }
                        rn = clip_ring_axis(ring, rn, k, lim, sgn, inside);
                        std::memcpy(ring, inside, rn * sizeof(ClipCorner));
                    }
                }
                out_scene.tris = std::move(next_tris);
            }

            /* Approach-box clearance check (inset past perimeter wall thickness into room interior) */
            float depth = std::max(64.0f, ps.approach_depth);
            float ax0 = (inward_sign < 0.0f) ? (wall_coord - depth) : (wall_coord + 30.0f);
            float ax1 = (inward_sign < 0.0f) ? (wall_coord - 30.0f) : (wall_coord + depth);
            if (ax0 > ax1) std::swap(ax0, ax1);
            pev.approach_box[axis] = ax0;
            pev.approach_box[axis + 3] = ax1;
            pev.approach_box[side] = mid - half_clear + 8.0f;
            pev.approach_box[side + 3] = mid + half_clear - 8.0f;
            pev.approach_box[2] = sill + 19.0f; /* above step height */
            pev.approach_box[5] = sill + p_h - 16.0f;

            out_scene.playable_bounds.expand_pt(pev.portal.bounds[0], pev.portal.bounds[1], pev.portal.bounds[2]);
            out_scene.playable_bounds.expand_pt(pev.portal.bounds[3], pev.portal.bounds[4], pev.portal.bounds[5]);
            out_scene.portals.push_back(std::move(pev));
        }
    }

    /* 4. Stage 3: Keyed Multi-Mask Surface Rules & 0x9400 Sanitizer */
    if (apply_stage3_rules && !recipe.surface_rules.empty()) {
        for (auto &wt : out_scene.tris) {
            bool matched_any = false;
            for (const auto &sr : recipe.surface_rules) {
                bool hit = false;
                if (_stricmp(sr.match_kind.c_str(), "mesh") == 0) {
                    hit = contains_ci_str(wt.mesh_name, sr.pattern);
                } else if (_stricmp(sr.match_kind.c_str(), "collection") == 0) {
                    hit = contains_ci_str(wt.collection_name, sr.pattern);
                } else if (_stricmp(sr.match_kind.c_str(), "any") == 0) {
                    hit = contains_ci_str(wt.raw_material, sr.pattern) ||
                          contains_ci_str(wt.tri.material, sr.pattern) ||
                          contains_ci_str(wt.mesh_name, sr.pattern) ||
                          contains_ci_str(wt.collection_name, sr.pattern);
                } else {
                    hit = contains_ci_str(wt.raw_material, sr.pattern) ||
                          contains_ci_str(wt.tri.material, sr.pattern);
                }
                if (!hit) continue;

                matched_any = true;
                wt.tri.contents = sr.contents_mask & ~DF_BCM_FORBIDDEN_MASK;
                if (sr.clear_solid_01 || sr.preset == "SHOOT_THROUGH" || sr.preset == "CLIP_ONLY_SHOOT_THROUGH") {
                    wt.tri.contents &= ~DF_BCM_CONTENTS_SOLID;
                }
                if (sr.emit_render_override == 0) wt.tri.emit_render = 0;
                else if (sr.emit_render_override == 1) wt.tri.emit_render = 1;
                if (sr.floor_support) wt.floor_support = true;
                wt.surface_type = std::min<uint32_t>(sr.surface_type, 41u);
            }
            if (matched_any) out_scene.matched_rule_tris++;
        }
    }

    /* Collect trigger/flight rule meshes into flight_boxes and strip forbidden 0x9400 bits */
    Aabb3 rule_flight_box;
    for (auto &wt : out_scene.tris) {
        wt.tri.contents &= ~DF_BCM_FORBIDDEN_MASK;
        if ((wt.tri.contents & DF_BCM_CONTENTS_TRIGGER) != 0u) {
            for (int c = 0; c < 3; ++c) {
                rule_flight_box.expand_pt(wt.tri.v[c][0], wt.tri.v[c][1], wt.tri.v[c][2]);
            }
            wt.tri.contents &= ~DF_BCM_CONTENTS_TRIGGER;
        }
        if ((wt.tri.contents & (DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_PLAYERCLIP)) != 0u &&
            wt.tri.n[0][2] >= 0.5f) {
            for (int c = 0; c < 3; ++c) {
                out_scene.walk_bounds.expand_pt(wt.tri.v[c][0], wt.tri.v[c][1], wt.tri.v[c][2]);
            }
        }
    }
    if (rule_flight_box.valid()) out_scene.flight_boxes.push_back(rule_flight_box);
    if (!out_scene.walk_bounds.valid()) out_scene.walk_bounds = out_scene.raw_bounds;

    /* Evaluate portal approach-box clearance after Stage 3 collision masks are applied */
    for (auto &pev : out_scene.portals) {
        pev.approach_clear = true;
        if (pev.approach_box[0] < pev.approach_box[3] &&
            pev.approach_box[1] < pev.approach_box[4] &&
            pev.approach_box[2] < pev.approach_box[5]) {
            for (const auto &wt : out_scene.tris) {
                if ((wt.tri.contents & (DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_PLAYERCLIP)) == 0u) continue;
                if (tri_overlaps_aabb(wt.tri, pev.approach_box)) {
                    pev.approach_clear = false;
                    break;
                }
            }
        }
    }

    /* Expand playable module bounds across traversal links, flight boxes, and authored padding */
    if (recipe.expand_playable_bounds) {
        for (const auto &tl : recipe.traversal_links) {
            out_scene.playable_bounds.expand_pt(tl.start_xyz[0], tl.start_xyz[1], tl.start_xyz[2]);
            out_scene.playable_bounds.expand_pt(tl.end_xyz[0], tl.end_xyz[1], tl.end_xyz[2] + 72.0f);
        }
        for (const auto &fb : out_scene.flight_boxes) {
            out_scene.playable_bounds.expand_aabb(fb);
        }
        float pad = std::max(0.0f, recipe.playable_bounds_padding);
        if (pad > 0.0f && out_scene.playable_bounds.valid()) {
            out_scene.playable_bounds.bmin[0] -= pad;
            out_scene.playable_bounds.bmin[1] -= pad;
            out_scene.playable_bounds.bmax[0] += pad;
            out_scene.playable_bounds.bmax[1] += pad;
            out_scene.playable_bounds.bmax[2] += pad;
        }
    }

    return true;
}

/* ---------------- Room .bmodel & CST .decl Emitters ---------------- */

bool wbwd_emit_room_bmodels(df_coedit_bus_t *bus, const char *mod_dir, const WorldDocRecipe &recipe,
                            const WbRoomScene &scene, size_t *out_world_bmodel_bytes, df_diag_list_t *diags)
{
    std::vector<WbTaggedTri> render_tris;
    render_tris.reserve(scene.tris.size());
    for (const auto &wt : scene.tris) {
        if (wt.tri.emit_render) render_tris.push_back(wt);
    }

    float b[6];
    scene.playable_bounds.to_bounds6(b);
    if (render_tris.empty()) {
        const float c0[3] = { b[0], b[1], b[2] }, c1[3] = { b[3], b[1], b[2] };
        const float c2[3] = { b[3], b[4], b[2] }, c3[3] = { b[0], b[4], b[2] };
        const float up[3] = { 0.0f, 0.0f, 1.0f };
        make_schematic_quad(c0, c1, c2, c3, up, render_tris);
    }

    std::vector<uint8_t> world_bm;
    if (!serialize_bmodel_bytes(render_tris, world_bm)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBWD_BMODEL_SERIALIZE", "", 0, "Failed to serialize _world.bmodel.");
        return false;
    }
    if (out_world_bmodel_bytes) *out_world_bmodel_bytes = world_bm.size();

    const std::string &stem = recipe.room_name;
    std::string world_rel = "map-modules/" + stem + "/_combo/_world.bmodel";
    std::string pal_rel = "map-modules/palettes/mega_blessed/" + stem + ".bmodel";
    if (!wbwd_write_binary_transactional(bus, mod_dir, world_rel.c_str(), world_bm.data(), world_bm.size(), diags)) return false;
    if (!wbwd_write_binary_transactional(bus, mod_dir, pal_rel.c_str(), world_bm.data(), world_bm.size(), diags)) return false;

    /* Schematic blueprint floor & 4 walls .bmodel files */
    const float z = b[2];
    const float corners[4][3] = {
        { b[0], b[1], z }, { b[3], b[1], z }, { b[3], b[4], z }, { b[0], b[4], z }
    };
    const float up_n[3] = { 0.0f, 0.0f, 1.0f };
    std::vector<WbTaggedTri> floor_q;
    make_schematic_quad(corners[0], corners[1], corners[2], corners[3], up_n, floor_q);
    std::vector<uint8_t> floor_bm;
    if (!serialize_bmodel_bytes(floor_q, floor_bm)) return false;
    std::string floor_rel = "map-modules/" + stem + "/" + stem + "_walls_floor.bmodel";
    if (!wbwd_write_binary_transactional(bus, mod_dir, floor_rel.c_str(), floor_bm.data(), floor_bm.size(), diags)) return false;

    static const float kWallNormals[4][3] = {
        { 0, 1, 0 }, { -1, 0, 0 }, { 0, -1, 0 }, { 1, 0, 0 }
    };
    std::vector<WbTaggedTri> all_walls;
    for (int w = 0; w < 4; ++w) {
        const float *a = corners[w];
        const float *c = corners[(w + 1) % 4];
        const float p0[3] = { a[0], a[1], b[2] }, p1[3] = { c[0], c[1], b[2] };
        const float p2[3] = { c[0], c[1], b[5] }, p3[3] = { a[0], a[1], b[5] };
        std::vector<WbTaggedTri> single_w;
        make_schematic_quad(p0, p1, p2, p3, kWallNormals[w], single_w);
        for (const auto &t : single_w) all_walls.push_back(t);
        std::vector<uint8_t> w_bm;
        if (!serialize_bmodel_bytes(single_w, w_bm)) return false;
        std::string w_rel = "map-modules/" + stem + "/" + stem + "_wall_" + std::to_string(w) + ".bmodel";
        if (!wbwd_write_binary_transactional(bus, mod_dir, w_rel.c_str(), w_bm.data(), w_bm.size(), diags)) return false;
    }
    std::vector<uint8_t> allw_bm;
    if (!serialize_bmodel_bytes(all_walls, allw_bm)) return false;
    std::string allw_rel = "map-modules/" + stem + "/" + stem + "_single_surface_walls.bmodel";
    return wbwd_write_binary_transactional(bus, mod_dir, allw_rel.c_str(), allw_bm.data(), allw_bm.size(), diags);
}

bool wbwd_emit_room_decls(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                          const WorldDocRecipe &recipe, const WbRoomScene &scene,
                          size_t world_bmodel_bytes, size_t world_bcm_bytes,
                          int *out_cst_conflicts, df_diag_list_t *diags)
{
    const std::string &stem = recipe.room_name;
    float b[6];
    scene.playable_bounds.to_bounds6(b);

    /* Check whether volumetric fog environment decl exists on disk to wire module.environment */
    std::string env_rel = "environments/" + stem + "_env.decl";
    bool has_env_decl = recipe.fog_env.enabled && wbwd_file_exists(wbwd_join_path(mod_dir, env_rel));

    /* Build entity items: worldspawn + flight volumes + stripped fire FX emitter anchors */
    struct ModEntItem {
        std::string name;
        std::string text;
        uint32_t layer_mask = 1u;
    };
    std::vector<ModEntItem> ents;
    ents.push_back(ModEntItem{ "world", "{ inherit = \\\"worldspawn\\\"; edit = { }; }", 1u });

    for (size_t f = 0; f < scene.flight_boxes.size(); ++f) {
        float fb[6];
        scene.flight_boxes[f].to_bounds6(fb);
        float cx = 0.5f * (fb[0] + fb[3]), cy = 0.5f * (fb[1] + fb[4]), cz = 0.5f * (fb[2] + fb[5]);
        char ebuf[640];
        std::snprintf(ebuf, sizeof(ebuf),
                      "{ inherit = \\\"volume/flight\\\"; edit = { spawnPosition = { x = %.4f; y = %.4f; z = %.4f; }; "
                      "renderModelInfo = { model = \\\"maps/modules/mods/%s/%s/volume_flight_%zu\\\"; }; "
                      "clipModelInfo = { clipModelName = \\\"maps/modules/mods/%s/%s/volume_flight_%zu\\\"; }; }; }",
                      cx, cy, cz, salt.c_str(), stem.c_str(), f, salt.c_str(), stem.c_str(), f);
        ents.push_back(ModEntItem{ "volume_flight_" + std::to_string(f), ebuf, 1u });
    }

    for (size_t fi = 0; fi < scene.fire_anchors.size(); ++fi) {
        const auto &fa = scene.fire_anchors[fi];
        char ebuf[512];
        std::snprintf(ebuf, sizeof(ebuf),
                      "{ inherit = \\\"func/fx\\\"; edit = { spawnPosition = { x = %.4f; y = %.4f; z = %.4f; }; "
                      "fxDecl = \\\"%s\\\"; startFx = true; }; }",
                      fa.origin[0], fa.origin[1], fa.origin[2], fa.fx_decl.c_str());
        ents.push_back(ModEntItem{ fa.name, ebuf, 1u });
    }

    char hdr[1024];
    std::ostringstream mdecl;
    std::snprintf(hdr, sizeof(hdr),
                  "{\n"
                  "\tedit = {\n"
                  "\t\tmodule = {\n"
                  "\t\t\tname = \"modules/mods/%s/%s.map\";\n"
                  "\t\t\tbounds = { b = { b[0] = { x = %.4f; y = %.4f; z = %.4f; }; b[1] = { x = %.4f; y = %.4f; z = %.4f; }; }; };\n"
                  "\t\t\tcomments = \"\";\n"
                  "\t\t\tportals = {\n"
                  "\t\t\t\tnum = %zu;\n",
                  salt.c_str(), stem.c_str(), b[0], b[1], b[2], b[3], b[4], b[5], scene.portals.size());
    mdecl << hdr;

    for (size_t p = 0; p < scene.portals.size(); ++p) {
        const float *pb = scene.portals[p].portal.bounds;
        char pbuf[512];
        std::snprintf(pbuf, sizeof(pbuf),
                      "\t\t\t\titem[%zu] = {\n"
                      "\t\t\t\t\tbounds = { b = { b[0] = { x = %.4f; y = %.4f; z = %.4f; }; b[1] = { x = %.4f; y = %.4f; z = %.4f; }; }; };\n"
                      "\t\t\t\t\tdir = \"%s\";\n"
                      "\t\t\t\t};\n",
                      p, pb[0], pb[1], pb[2], pb[3], pb[4], pb[5], scene.portals[p].dir_token.c_str());
        mdecl << pbuf;
    }

    mdecl << "\t\t\t};\n"
          << "\t\t\tlayerMask = 1;\n"
          << "\t\t\trestrictionMask = 0;\n"
          << "\t\t\tentities = {\n"
          << "\t\t\t\tnum = " << ents.size() << ";\n";

    for (size_t ei = 0; ei < ents.size(); ++ei) {
        mdecl << "\t\t\t\titem[" << ei << "] = {\n"
              << "\t\t\t\t\tname = \"" << ents[ei].name << "\";\n"
              << "\t\t\t\t\ttext = \"" << ents[ei].text << "\";\n"
              << "\t\t\t\t\tdisplayName = \"\";\n"
              << "\t\t\t\t\tcustomIcon = NULL;\n"
              << "\t\t\t\t\tlayerMask = " << ents[ei].layer_mask << ";\n"
              << "\t\t\t\t\trestrictionMask = 0;\n"
              << "\t\t\t\t\tuniqueId = " << (ei + 1u) << ";\n"
              << "\t\t\t\t\tpinned = false;\n"
              << "\t\t\t\t\tisMegaModel = false;\n"
              << "\t\t\t\t};\n";
    }

    mdecl << "\t\t\t};\n"
          << "\t\t\tfloorDiff = 0;\n";
    if (has_env_decl) {
        mdecl << "\t\t\tenvironment = \"mods/" << salt << "/" << stem << "_env\";\n";
    } else {
        mdecl << "\t\t\tenvironment = NULL;\n";
    }
    mdecl << "\t\t\tnavClipPolytopes = { num = 0; };\n"
          << "\t\t\tnavModelInfo = { num = 0; };\n"
          << "\t\t};\n"
          << "\t};\n"
          << "}\n";

    int c1 = 0, c2 = 0;
    std::string mdecl_rel = "map-modules/" + stem + ".decl";
    if (!wbwd_write_cooked_decl(bus, mod_dir, mdecl_rel.c_str(), mdecl.str(), &c1, diags)) return false;

    /* Compute total renderKB (including active vista & unfused static props) and collisionKB */
    uint32_t extra_vista_kb = 0u;
    for (const auto &vm : recipe.vista_meshes) {
        extra_vista_kb += vm.decimated
                        ? static_cast<uint32_t>(std::max(1.0f, std::round(static_cast<float>(vm.render_kb) * vm.decimation_ratio)))
                        : vm.render_kb;
    }
    uint32_t prop_kb = 0u;
    for (const auto &pp : recipe.static_props) {
        prop_kb += pp.fused_into_bmodel ? (pp.render_kb / 2u + 1u) : pp.render_kb;
    }
    unsigned render_kb = static_cast<unsigned>((world_bmodel_bytes + 1023u) / 1024u) + extra_vista_kb + prop_kb;
    unsigned coll_kb = static_cast<unsigned>((world_bcm_bytes + 1023u) / 1024u);
    if (render_kb == 0u) render_kb = 1u;
    if (coll_kb == 0u) coll_kb = 1u;

    /* Provision clean Toybox preview material in mod so previewImage resolves both offline and online */
    uint8_t prev_tint[4] = { 76u, 118u, 168u, 255u };
    wbwd_ensure_mod_material(bus, mod_dir, salt, stem + "_preview", prev_tint, false, diags);

    char ibuf[2048];
    std::ostringstream idecl;
    std::snprintf(ibuf, sizeof(ibuf),
                  "{\n"
                  "\tedit = {\n"
                  "\t\tmoduleType = \"MODULE_TYPE_C\";\n"
                  "\t\tpreviewImage = \"mods/%s/%s_preview\";\n"
                  "\t\tdisplayName = \"%s\";\n"
                  "\t\tdisplayDescriptionTag = \"#str_about_%s\";\n"
                  "\t\ttheme = \"%s\";\n"
                  "\t\tfunction = \"#str_snap_module_category_function_arena\";\n"
                  "\t\tsizeCategory = \"#str_snap_module_category_size_large\";\n"
                  "\t\tmotif = \"#str_snap_module_category_motif_none\";\n"
                  "\t\tfloor = \"maps/modules/mods/%s/%s/%s_walls_floor.bmodel\";\n"
                  "\t\tsingleSurfaceWalls = \"maps/modules/mods/%s/%s/%s_single_surface_walls.bmodel\";\n"
                  "\t\tfloors = { num = 1; item[0] = { floorModel = \"maps/modules/mods/%s/%s/%s_walls_floor.bmodel\"; floorHeight = %.4f; }; };\n"
                  "\t\tmemoryLimitsInfo = { renderMemoryKB = %u; collisionMemoryKB = %u; };\n"
                  "\t};\n"
                  "}\n",
                  salt.c_str(), stem.c_str(),
                  recipe.display_name.c_str(), stem.c_str(), recipe.theme.c_str(),
                  salt.c_str(), stem.c_str(), stem.c_str(),
                  salt.c_str(), stem.c_str(), stem.c_str(),
                  salt.c_str(), stem.c_str(), stem.c_str(),
                  b[2], render_kb, coll_kb);
    idecl << ibuf;

    std::string idecl_rel = "decls/snapmoduleinfo/" + stem + ".decl";
    if (!wbwd_write_cooked_decl(bus, mod_dir, idecl_rel.c_str(), idecl.str(), &c2, diags)) return false;
    if (out_cst_conflicts) *out_cst_conflicts = c1 + c2;
    return true;
}

/* ---------------- Stage 1: stage_geometry ---------------- */

bool wbwd_run_stage_1_geometry(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                               const std::string &salt, WorldDocRecipe &recipe,
                               JsonVal &out_res, df_diag_list_t *diags)
{
    WbRoomScene scene;
    if (!wbwd_build_tagged_scene(core, bus, mod_dir, salt, recipe,
                                 recipe.stages_completed[1] || !recipe.portals.empty(),
                                 recipe.stages_completed[2] || !recipe.surface_rules.empty(),
                                 true, scene, diags)) {
        return false;
    }

    size_t bmodel_bytes = 0u;
    if (!wbwd_emit_room_bmodels(bus, mod_dir, recipe, scene, &bmodel_bytes, diags)) return false;

    size_t bcm_bytes = wbwd_file_size_or_zero(wbwd_join_path(mod_dir, "map-modules/" + recipe.room_name + "/_combo/world.bcm"));
    int conflicts = 0;
    if (!wbwd_emit_room_decls(bus, mod_dir, salt, recipe, scene, bmodel_bytes, bcm_bytes, &conflicts, diags)) return false;

    recipe.stages_completed[0] = true;
    if (!wbwd_save_recipe_transactional(bus, mod_dir, recipe, diags)) return false;

    float rb[6];
    scene.raw_bounds.to_bounds6(rb);
    JsonVal b_arr = JsonVal::make_arr();
    for (int i = 0; i < 6; ++i) b_arr.push(JsonVal::make_num(rb[i]));

    out_res = JsonVal::make_obj();
    out_res.set("stage", JsonVal::make_num(1));
    out_res.set("stage_id", JsonVal::make_str("stage_geometry"));
    out_res.set("world_bmodel", JsonVal::make_str("map-modules/" + recipe.room_name + "/_combo/_world.bmodel"));
    out_res.set("palette_bmodel", JsonVal::make_str("map-modules/palettes/mega_blessed/" + recipe.room_name + ".bmodel"));
    out_res.set("world_bmodel_bytes", JsonVal::make_num(static_cast<double>(bmodel_bytes)));
    out_res.set("triangle_count", JsonVal::make_num(static_cast<double>(scene.tris.size())));
    out_res.set("stripped_caulk_faces", JsonVal::make_num(static_cast<double>(scene.stripped_caulk_count)));
    out_res.set("stripped_legacy_fire_cards", JsonVal::make_num(static_cast<double>(scene.stripped_fire_card_count)));
    out_res.set("fire_fx_anchors_emitted", JsonVal::make_num(static_cast<double>(scene.fire_anchors.size())));
    out_res.set("sky_cap_tris", JsonVal::make_num(static_cast<double>(scene.sky_cap_tris)));
    out_res.set("raw_bounds", std::move(b_arr));
    out_res.set("cst_conflicts", JsonVal::make_num(conflicts));
    return true;
}

/* ---------------- Stage 2: stage_portals ---------------- */

bool wbwd_run_stage_2_portals(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                              const std::string &salt, WorldDocRecipe &recipe,
                              JsonVal &out_res, df_diag_list_t *diags)
{
    WbRoomScene scene;
    if (!wbwd_build_tagged_scene(core, bus, mod_dir, salt, recipe, true,
                                 recipe.stages_completed[2] || !recipe.surface_rules.empty(),
                                 true, scene, diags)) {
        return false;
    }

    size_t bmodel_bytes = 0u;
    if (!wbwd_emit_room_bmodels(bus, mod_dir, recipe, scene, &bmodel_bytes, diags)) return false;

    size_t bcm_bytes = wbwd_file_size_or_zero(wbwd_join_path(mod_dir, "map-modules/" + recipe.room_name + "/_combo/world.bcm"));
    int conflicts = 0;
    if (!wbwd_emit_room_decls(bus, mod_dir, salt, recipe, scene, bmodel_bytes, bcm_bytes, &conflicts, diags)) return false;

    recipe.stages_completed[1] = true;
    if (!wbwd_save_recipe_transactional(bus, mod_dir, recipe, diags)) return false;

    JsonVal parr = JsonVal::make_arr();
    bool all_clear = true;
    for (const auto &pe : scene.portals) {
        JsonVal pj = JsonVal::make_obj();
        pj.set("id", JsonVal::make_str(pe.id));
        pj.set("yaw_deg", JsonVal::make_num(pe.yaw_deg));
        pj.set("dir", JsonVal::make_str(pe.dir_token));
        pj.set("clear_width", JsonVal::make_num(pe.portal.clear_width));
        pj.set("cut_wall_tris", JsonVal::make_num(static_cast<double>(pe.cut_wall_tris)));
        pj.set("approach_clear", JsonVal::make_bool(pe.approach_clear));
        JsonVal pb = JsonVal::make_arr();
        for (int k = 0; k < 6; ++k) pb.push(JsonVal::make_num(pe.portal.bounds[k]));
        pj.set("bounds", std::move(pb));
        if (!pe.approach_clear) all_clear = false;
        parr.push(std::move(pj));
    }

    float plb[6];
    scene.playable_bounds.to_bounds6(plb);
    JsonVal pl_arr = JsonVal::make_arr();
    for (int k = 0; k < 6; ++k) pl_arr.push(JsonVal::make_num(plb[k]));

    out_res = JsonVal::make_obj();
    out_res.set("stage", JsonVal::make_num(2));
    out_res.set("stage_id", JsonVal::make_str("stage_portals"));
    out_res.set("module_decl", JsonVal::make_str("map-modules/" + recipe.room_name + ".decl"));
    out_res.set("module_info_decl", JsonVal::make_str("decls/snapmoduleinfo/" + recipe.room_name + ".decl"));
    out_res.set("portal_count", JsonVal::make_num(static_cast<double>(scene.portals.size())));
    out_res.set("all_approaches_clear", JsonVal::make_bool(all_clear));
    out_res.set("playable_bounds", std::move(pl_arr));
    out_res.set("portals", std::move(parr));
    out_res.set("cst_conflicts", JsonVal::make_num(conflicts));
    return true;
}

/* ---------------- Stage 3: stage_collision & probe_raycast ---------------- */

bool wbwd_run_stage_3_collision(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                const std::string &salt, WorldDocRecipe &recipe,
                                JsonVal &out_res, df_diag_list_t *diags)
{
    WbRoomScene scene;
    if (!wbwd_build_tagged_scene(core, bus, mod_dir, salt, recipe, true, true, true, scene, diags)) {
        return false;
    }

    std::vector<world_tri_t> all_coll_tris;
    std::vector<world_tri_t> floor_tris;
    all_coll_tris.reserve(scene.tris.size());
    floor_tris.reserve(scene.tris.size() / 2u + 8u);

    for (const auto &wt : scene.tris) {
        if (wt.tri.contents != 0u) {
            all_coll_tris.push_back(wt.tri);
        }
        bool is_floor = wt.floor_support ||
                        ((wt.tri.contents & (DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_PLAYERCLIP)) != 0u &&
                         wt.tri.n[0][2] >= 0.5f);
        if (is_floor) {
            world_tri_t ft = wt.tri;
            if ((ft.contents & (DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_PLAYERCLIP)) == 0u) {
                ft.contents |= DF_BCM_CONTENTS_SOLID;
            }
            floor_tris.push_back(ft);
        }
    }

    /* Fallback collision floor quad if scene had only visual-only rules */
    if (all_coll_tris.empty()) {
        float b[6];
        scene.playable_bounds.to_bounds6(b);
        world_tri_t fq{};
        fq.v[0][0] = b[0]; fq.v[0][1] = b[1]; fq.v[0][2] = b[2];
        fq.v[1][0] = b[3]; fq.v[1][1] = b[1]; fq.v[1][2] = b[2];
        fq.v[2][0] = b[3]; fq.v[2][1] = b[4]; fq.v[2][2] = b[2];
        fq.n[0][2] = fq.n[1][2] = fq.n[2][2] = 1.0f;
        fq.contents = DF_BCM_CONTENTS_SOLID;
        all_coll_tris.push_back(fq);
        floor_tris.push_back(fq);
    }

    w_buf_t wbcm;
    w_buf_init(&wbcm);
    if (!world_compile_bcm8(all_coll_tris.data(), all_coll_tris.size(), 0, &wbcm, diags)) {
        w_buf_free(&wbcm);
        return false;
    }
    std::vector<uint8_t> wbcm_vec(wbcm.data, wbcm.data + wbcm.len);
    w_buf_free(&wbcm);
    patch_bcm8_surface_types(wbcm_vec, recipe.surface_rules);

    df_bcm_info_t binfo{};
    if (!df_validate_bcm8_bytes(wbcm_vec.data(), wbcm_vec.size(), &binfo, diags)) {
        return false;
    }

    const std::string &stem = recipe.room_name;
    std::string wbcm_rel = "map-modules/" + stem + "/_combo/world.bcm";
    if (!wbwd_write_binary_transactional(bus, mod_dir, wbcm_rel.c_str(), wbcm_vec.data(), wbcm_vec.size(), diags)) {
        return false;
    }

    w_buf_t fbcm;
    w_buf_init(&fbcm);
    int floor_ok = floor_tris.empty()
                 ? world_compile_bcm8(all_coll_tris.data(), all_coll_tris.size(), 1, &fbcm, diags)
                 : world_compile_bcm8(floor_tris.data(), floor_tris.size(), 0, &fbcm, diags);
    if (!floor_ok || !df_validate_bcm8_bytes(fbcm.data, fbcm.len, nullptr, diags)) {
        w_buf_free(&fbcm);
        return false;
    }
    std::string fbcm_rel = "map-modules/" + stem + "/" + stem + "_floor_collision.bcm";
    bool f_wrote = wbwd_write_binary_transactional(bus, mod_dir, fbcm_rel.c_str(), fbcm.data, fbcm.len, diags);
    w_buf_free(&fbcm);
    if (!f_wrote) return false;

    for (size_t f = 0; f < scene.flight_boxes.size(); ++f) {
        float fb[6];
        scene.flight_boxes[f].to_bounds6(fb);
        w_buf_t fl_buf;
        w_buf_init(&fl_buf);
        if (!world_compile_flight_bcm8(fb, &fl_buf, diags) ||
            !df_validate_bcm8_bytes(fl_buf.data, fl_buf.len, nullptr, diags)) {
            w_buf_free(&fl_buf);
            return false;
        }
        std::string fl_rel = "map-modules/" + stem + "/volume_flight_" + std::to_string(f) + ".bcm";
        bool fl_ok = wbwd_write_binary_transactional(bus, mod_dir, fl_rel.c_str(), fl_buf.data, fl_buf.len, diags);
        w_buf_free(&fl_buf);
        if (!fl_ok) return false;
    }

    /* Refresh .bmodel if any surface rule overrode emit_render, and refresh snapmoduleinfo collisionMemoryKB */
    size_t bmodel_bytes = wbwd_file_size_or_zero(wbwd_join_path(mod_dir, "map-modules/" + stem + "/_combo/_world.bmodel"));
    if (bmodel_bytes == 0u) {
        if (!wbwd_emit_room_bmodels(bus, mod_dir, recipe, scene, &bmodel_bytes, diags)) return false;
    } else {
        for (const auto &sr : recipe.surface_rules) {
            if (sr.emit_render_override >= 0) {
                if (!wbwd_emit_room_bmodels(bus, mod_dir, recipe, scene, &bmodel_bytes, diags)) return false;
                break;
            }
        }
    }
    if (!wbwd_emit_room_decls(bus, mod_dir, salt, recipe, scene, bmodel_bytes, wbcm_vec.size(), nullptr, diags)) {
        return false;
    }

    recipe.stages_completed[2] = true;
    if (!wbwd_save_recipe_transactional(bus, mod_dir, recipe, diags)) return false;

    out_res = JsonVal::make_obj();
    out_res.set("stage", JsonVal::make_num(3));
    out_res.set("stage_id", JsonVal::make_str("stage_collision"));
    out_res.set("world_bcm", JsonVal::make_str(wbcm_rel));
    out_res.set("floor_bcm", JsonVal::make_str(fbcm_rel));
    out_res.set("flight_volumes", JsonVal::make_num(static_cast<double>(scene.flight_boxes.size())));
    out_res.set("matched_rule_tris", JsonVal::make_num(static_cast<double>(scene.matched_rule_tris)));
    out_res.set("total_polygons", JsonVal::make_num(binfo.total_polygons));
    out_res.set("solid_polygons", JsonVal::make_num(binfo.solid_polygons));
    out_res.set("actorclip_polygons", JsonVal::make_num(binfo.actorclip_polygons));
    out_res.set("monsterclip_polygons", JsonVal::make_num(binfo.monsterclip_polygons));
    out_res.set("max_area_scratch_bytes", JsonVal::make_num(binfo.max_area_scratch_bytes));
    out_res.set("area_count", JsonVal::make_num(binfo.area_count));
    out_res.set("forbidden_0x9400_clear", JsonVal::make_bool((binfo.model_mask & DF_BCM_FORBIDDEN_MASK) == 0u));
    return true;
}

bool wbwd_probe_raycast(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                        const std::string &salt, WorldDocRecipe &recipe,
                        const float start_xyz[3], const float end_xyz[3],
                        JsonVal &out_res, df_diag_list_t *diags)
{
    std::string wbcm_full = wbwd_join_path(mod_dir, "map-modules/" + recipe.room_name + "/_combo/world.bcm");
    std::vector<BcmPolyTri> polys;
    std::vector<uint8_t> raw_bcm;

    if (wbwd_file_exists(wbcm_full) && wbwd_read_file(wbcm_full, raw_bcm)) {
        if (!extract_bcm8_tris(raw_bcm.data(), raw_bcm.size(), polys)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "WBWD_PROBE_BAD_BCM", wbcm_full.c_str(), 0,
                        "Cooked world.bcm failed BCM8 validation during probe_raycast.");
            return false;
        }
    } else {
        WbRoomScene scene;
        if (!wbwd_build_tagged_scene(core, bus, mod_dir, salt, recipe, true, true, false, scene, diags)) {
            return false;
        }
        for (const auto &wt : scene.tris) {
            if (wt.tri.contents == 0u) continue;
            BcmPolyTri bt{};
            bt.mask = wt.tri.contents;
            for (int c = 0; c < 3; ++c) {
                for (int d = 0; d < 3; ++d) bt.v[c][d] = static_cast<double>(wt.tri.v[c][d]);
            }
            polys.push_back(bt);
        }
    }

    const double orig[3] = { start_xyz[0], start_xyz[1], start_xyz[2] };
    const double seg[3] = {
        static_cast<double>(end_xyz[0]) - orig[0],
        static_cast<double>(end_xyz[1]) - orig[1],
        static_cast<double>(end_xyz[2]) - orig[2]
    };
    const double seg_len = std::sqrt(seg[0] * seg[0] + seg[1] * seg[1] + seg[2] * seg[2]);

    constexpr uint32_t kMaskShot        = DF_BCM_CONTENTS_SOLID;                                   /* 0x01 */
    constexpr uint32_t kMaskPlayerSolid = DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_PLAYERCLIP;      /* 0x09 */
    constexpr uint32_t kMaskAiSolid     = DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_MONSTERCLIP;     /* 0x11 */

    bool blocks_bullets_los = false;
    bool blocks_player = false;
    bool blocks_ai = false;
    double best_any_t = 2.0;
    uint32_t closest_mask = 0u;
    uint32_t combined_mask = 0u;
    uint32_t hit_count = 0u;

    for (const auto &bt : polys) {
        if (bt.mask == 0u) continue;
        double t = 0.0;
        if (!segment_hits_tri(orig, seg, bt.v, t)) continue;

        hit_count++;
        combined_mask |= bt.mask;
        if ((bt.mask & kMaskShot) != 0u) blocks_bullets_los = true;
        if ((bt.mask & kMaskPlayerSolid) != 0u) blocks_player = true;
        if ((bt.mask & kMaskAiSolid) != 0u) blocks_ai = true;

        if (t < best_any_t) {
            best_any_t = t;
            closest_mask = bt.mask;
        }
    }

    float hit_pos[3] = { end_xyz[0], end_xyz[1], end_xyz[2] };
    double hit_dist = seg_len;
    if (best_any_t <= 1.0) {
        hit_pos[0] = static_cast<float>(orig[0] + best_any_t * seg[0]);
        hit_pos[1] = static_cast<float>(orig[1] + best_any_t * seg[1]);
        hit_pos[2] = static_cast<float>(orig[2] + best_any_t * seg[2]);
        hit_dist = best_any_t * seg_len;
    }

    JsonVal hp = JsonVal::make_arr();
    hp.push(JsonVal::make_num(hit_pos[0]));
    hp.push(JsonVal::make_num(hit_pos[1]));
    hp.push(JsonVal::make_num(hit_pos[2]));

    out_res = JsonVal::make_obj();
    out_res.set("blocks_bullets_los", JsonVal::make_bool(blocks_bullets_los));
    out_res.set("blocks_player", JsonVal::make_bool(blocks_player));
    out_res.set("blocks_ai", JsonVal::make_bool(blocks_ai));
    out_res.set("hit_mask", JsonVal::make_num(static_cast<double>(closest_mask)));
    out_res.set("combined_mask", JsonVal::make_num(static_cast<double>(combined_mask)));
    out_res.set("hit_count", JsonVal::make_num(hit_count));
    out_res.set("hit_distance", JsonVal::make_num(hit_dist));
    out_res.set("hit_pos", std::move(hp));
    return true;
}

} /* namespace wbwd */
