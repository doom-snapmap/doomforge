/* lgt_bvh_bmodel.cpp -- DOOM 2016 .bmodel (0x1B4C4D42) binary parser/serializer
 * (supporting extra_names & 48-byte RNM vertex packing), 12-bin SAH Bounding Volume
 * Hierarchy (BVH), and crack-free adaptive shadow-edge triangle subdivider.
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "lgt_internal.h"
#include "../image/image_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <unordered_map>

namespace df_lgt {

namespace {

constexpr uint8_t kBmodelMagic4[4] = { 0x1B, 0x4C, 0x4D, 0x42 };

uint16_t rd_be16(const uint8_t *p) {
    return static_cast<uint16_t>((static_cast<uint16_t>(p[0]) << 8) | static_cast<uint16_t>(p[1]));
}

uint32_t rd_be32(const uint8_t *p) {
    return (static_cast<uint32_t>(p[0]) << 24) |
           (static_cast<uint32_t>(p[1]) << 16) |
           (static_cast<uint32_t>(p[2]) << 8) |
           static_cast<uint32_t>(p[3]);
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
    return f;
}

void wr_be16(std::vector<uint8_t> &b, uint16_t v) {
    b.push_back(static_cast<uint8_t>(v >> 8));
    b.push_back(static_cast<uint8_t>(v));
}

void wr_be32(std::vector<uint8_t> &b, uint32_t v) {
    b.push_back(static_cast<uint8_t>(v >> 24));
    b.push_back(static_cast<uint8_t>(v >> 16));
    b.push_back(static_cast<uint8_t>(v >> 8));
    b.push_back(static_cast<uint8_t>(v));
}

void wr_le32(std::vector<uint8_t> &b, uint32_t v) {
    b.push_back(static_cast<uint8_t>(v));
    b.push_back(static_cast<uint8_t>(v >> 8));
    b.push_back(static_cast<uint8_t>(v >> 16));
    b.push_back(static_cast<uint8_t>(v >> 24));
}

void wr_bef32_at(uint8_t *dst, float f) {
    uint32_t u = 0u;
    std::memcpy(&u, &f, 4u);
    dst[0] = static_cast<uint8_t>(u >> 24);
    dst[1] = static_cast<uint8_t>(u >> 16);
    dst[2] = static_cast<uint8_t>(u >> 8);
    dst[3] = static_cast<uint8_t>(u);
}

void wr_bef32(std::vector<uint8_t> &b, float f) {
    uint8_t tmp[4];
    wr_bef32_at(tmp, f);
    b.insert(b.end(), tmp, tmp + 4);
}

void wr_idstr(std::vector<uint8_t> &b, const std::string &s) {
    wr_le32(b, static_cast<uint32_t>(s.size()));
    if (!s.empty()) {
        b.insert(b.end(), reinterpret_cast<const uint8_t *>(s.data()),
                 reinterpret_cast<const uint8_t *>(s.data()) + s.size());
    }
}

bool str_contains_ci(const std::string &hay, const char *needle) {
    if (!needle || !needle[0]) return false;
    size_t nl = std::strlen(needle);
    if (hay.size() < nl) return false;
    for (size_t i = 0; i + nl <= hay.size(); ++i) {
        if (_strnicmp(hay.c_str() + i, needle, nl) == 0) return true;
    }
    return false;
}

Vec3 material_diffuse_albedo(const std::string &mat, bool *out_is_sky) {
    if (str_contains_ci(mat, "sky")) {
        if (out_is_sky) *out_is_sky = true;
        return Vec3(0.0f, 0.0f, 0.0f);
    }
    if (out_is_sky) *out_is_sky = false;
    if (str_contains_ci(mat, "red") || str_contains_ci(mat, "blood") || str_contains_ci(mat, "hell")) {
        return Vec3(0.58f, 0.34f, 0.30f);
    }
    if (str_contains_ci(mat, "blue") || str_contains_ci(mat, "tech")) {
        return Vec3(0.36f, 0.46f, 0.58f);
    }
    if (str_contains_ci(mat, "rust") || str_contains_ci(mat, "brass") || str_contains_ci(mat, "copper")) {
        return Vec3(0.56f, 0.44f, 0.32f);
    }
    return Vec3(0.50f, 0.50f, 0.50f);
}

float aabb_surface_area(const Vec3 &bmin, const Vec3 &bmax) {
    Vec3 e = max3(Vec3(0.0f, 0.0f, 0.0f), bmax - bmin);
    return 2.0f * (e.x * e.y + e.y * e.z + e.z * e.x);
}

bool intersect_aabb(const Vec3 &bmin, const Vec3 &bmax,
                    const Vec3 &orig, const Vec3 &dir,
                    float t_min, float t_max) {
    for (int a = 0; a < 3; ++a) {
        float d = dir[a];
        float o = orig[a];
        if (std::fabs(d) < 1e-9f) {
            if (o < bmin[a] || o > bmax[a]) return false;
        } else {
            float inv = 1.0f / d;
            float t0 = (bmin[a] - o) * inv;
            float t1 = (bmax[a] - o) * inv;
            if (t0 > t1) std::swap(t0, t1);
            if (t0 > t_min) t_min = t0;
            if (t1 < t_max) t_max = t1;
            if (t_max < t_min) return false;
        }
    }
    return true;
}

/* Two-sided Moeller-Trumbore ray-triangle test so single-plane walls never leak light. */
bool intersect_tri_twosided(const LgtTri &tri,
                            const Vec3 &orig, const Vec3 &dir,
                            float t_min, float t_max,
                            float *out_t, float *out_u, float *out_v) {
    Vec3 pvec = cross3(dir, tri.e2);
    float det = dot3(tri.e1, pvec);
    if (std::fabs(det) < 1e-9f) return false;
    float inv_det = 1.0f / det;
    Vec3 tvec = orig - tri.p0;
    float u = dot3(tvec, pvec) * inv_det;
    if (u < -1e-6f || u > 1.0f + 1e-6f) return false;
    Vec3 qvec = cross3(tvec, tri.e1);
    float v = dot3(dir, qvec) * inv_det;
    if (v < -1e-6f || u + v > 1.0f + 1e-6f) return false;
    float t = dot3(tri.e2, qvec) * inv_det;
    if (t < t_min || t > t_max) return false;
    *out_t = t;
    *out_u = std::clamp(u, 0.0f, 1.0f);
    *out_v = std::clamp(v, 0.0f, 1.0f - *out_u);
    return true;
}

} /* namespace */

bool atomic_write_file_lgt(const char *path, const uint8_t *data, size_t len) {
    if (!path || !path[0] || (!data && len > 0u)) return false;
    df_img_ensure_parent_dir(path);
    static volatile LONG s_seq = 0;
    LONG seq = InterlockedIncrement(&s_seq);
    char tmp_path[1400];
    std::snprintf(tmp_path, sizeof(tmp_path), "%s.lgt_tmp_%lu_%ld",
                  path, static_cast<unsigned long>(GetCurrentProcessId()), static_cast<long>(seq));
    FILE *f = std::fopen(tmp_path, "wb");
    if (f) {
        size_t put = (len > 0u) ? std::fwrite(data, 1u, len, f) : 0u;
        std::fclose(f);
        if (put == len) {
            if (MoveFileExA(tmp_path, path, MOVEFILE_REPLACE_EXISTING)) {
                return true;
            }
        }
        DeleteFileA(tmp_path);
    }
    return df_img_write_whole_file(path, data, len) != 0;
}

uint8_t pack_snorm8_bmodel(float c) {
    float cl = std::clamp(c, -1.0f, 1.0f);
    int v = static_cast<int>(std::floor((cl + 1.0f) * 127.5f + 0.5f));
    return static_cast<uint8_t>(std::clamp(v, 0, 255));
}

float unpack_snorm8_bmodel(uint8_t b) {
    if (b == 128u) return 0.0f;
    float v = (static_cast<float>(b) - 128.0f) / 127.0f;
    return std::clamp(v, -1.0f, 1.0f);
}

bool parse_bmodel_file(const char *path, LgtBmodelDoc *out_doc, df_diag_list_t *diags) {
    if (!out_doc || !path || !path[0]) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_INVALID_PATH", "", 0,
                    "Invalid .bmodel input path.");
        return false;
    }

    uint8_t *raw = nullptr;
    size_t len = 0u;
    if (!df_img_read_whole_file(path, &raw, &len)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_READ_FAILED", path, 0,
                    "Failed to read input .bmodel file.");
        return false;
    }

    LgtBmodelDoc doc;
    doc.has_ranges = false;
    doc.bounds[0] = doc.bounds[1] = doc.bounds[2] = 1e30f;
    doc.bounds[3] = doc.bounds[4] = doc.bounds[5] = -1e30f;

    if (len < 12u || std::memcmp(raw, kBmodelMagic4, 4u) != 0) {
        std::free(raw);
        df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_BAD_MAGIC", path, 0,
                    "Invalid .bmodel magic header (expected 0x1B4C4D42).");
        return false;
    }

    std::memcpy(doc.magic8, raw, 8u);
    uint32_t surf_count = rd_be32(raw + 8u);
    if (surf_count == 0u || surf_count > 16384u) {
        std::free(raw);
        df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_SURF_COUNT", path, 0,
                    "Invalid .bmodel surface count.");
        return false;
    }

    doc.surfaces.resize(surf_count);
    size_t pos = 12u;

    for (uint32_t s = 0; s < surf_count; ++s) {
        if (pos + 4u > len) {
            std::free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_TRUNCATED", path, 0,
                        "Truncated .bmodel surface material length.");
            return false;
        }
        uint32_t mlen = rd_le32(raw + pos);
        pos += 4u;
        if (mlen > 2048u || pos + mlen + 16u > len) {
            std::free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_TRUNCATED", path, 0,
                        "Truncated .bmodel surface material header.");
            return false;
        }

        LgtBmodelSurface &sf = doc.surfaces[s];
        sf.material.assign(reinterpret_cast<const char *>(raw + pos), mlen);
        pos += mlen;

        sf.mat_hash_be = rd_be32(raw + pos);
        sf.minus1_be = rd_be32(raw + pos + 4u);
        sf.unk_zero_be = rd_be32(raw + pos + 8u);
        uint32_t extra_count = rd_be32(raw + pos + 12u);
        pos += 16u;

        if (extra_count > 1024u) {
            std::free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_EXTRA_NAMES", path, 0,
                        "Excessive extra_names count in .bmodel surface.");
            return false;
        }
        sf.extra_names.resize(extra_count);
        for (uint32_t e = 0; e < extra_count; ++e) {
            if (pos + 4u > len) {
                std::free(raw);
                df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_TRUNCATED", path, 0,
                            "Truncated extra_names entry in .bmodel surface.");
                return false;
            }
            uint32_t elen = rd_le32(raw + pos);
            pos += 4u;
            if (elen > 2048u || pos + elen > len) {
                std::free(raw);
                df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_TRUNCATED", path, 0,
                            "Truncated extra_names string in .bmodel surface.");
                return false;
            }
            sf.extra_names[e].assign(reinterpret_cast<const char *>(raw + pos), elen);
            pos += elen;
        }

        if (pos + 52u > len) {
            std::free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_TRUNCATED", path, 0,
                        "Truncated .bmodel vertex/index header.");
            return false;
        }
        uint32_t nv = rd_be32(raw + pos);
        uint32_t ni = rd_be32(raw + pos + 4u);
        pos += 8u;

        std::memcpy(sf.descriptor, raw + pos, 4u);
        std::memcpy(sf.hfloats_raw, raw + pos + 4u, 40u);
        pos += 44u;

        size_t vbytes = static_cast<size_t>(nv) * 48u;
        size_t ibytes = static_cast<size_t>(ni) * 2u;
        if (nv == 0u || nv > 65535u || (ni % 3u) != 0u || pos + vbytes + ibytes + 32u > len) {
            std::free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_GEOM_INVALID", path, 0,
                        "Invalid or truncated .bmodel 48-byte vertex/index buffer.");
            return false;
        }

        sf.verts.resize(nv);
        for (uint32_t v = 0; v < nv; ++v) {
            const uint8_t *vp = raw + pos + static_cast<size_t>(v) * 48u;
            LgtBmodelVertex &dv = sf.verts[v];
            std::memcpy(dv.raw48, vp, 48u);
            dv.has_raw = true;
            dv.pos = Vec3(rd_bef32(vp + 0x00), rd_bef32(vp + 0x04), rd_bef32(vp + 0x08));
            dv.uv0[0] = rd_bef32(vp + 0x0C);
            dv.uv0[1] = rd_bef32(vp + 0x10);
            Vec3 n_raw(unpack_snorm8_bmodel(vp[0x14]),
                       unpack_snorm8_bmodel(vp[0x15]),
                       unpack_snorm8_bmodel(vp[0x16]));
            dv.norm = normalize3(n_raw, Vec3(0.0f, 0.0f, 1.0f));

            Vec3 t_raw(unpack_snorm8_bmodel(vp[0x18]),
                       unpack_snorm8_bmodel(vp[0x19]),
                       unpack_snorm8_bmodel(vp[0x1A]));
            Vec3 t_orth = t_raw - dv.norm * dot3(t_raw, dv.norm);
            if (length_sq(t_orth) < 1e-6f) {
                Vec3 dummy_b;
                build_onb(dv.norm, &dv.tan, &dummy_b);
            } else {
                dv.tan = normalize3(t_orth);
            }
            dv.sign_u8 = vp[0x1B];
            std::memcpy(dv.color_rgba, vp + 0x1C, 4u);
            dv.uv1[0] = rd_bef32(vp + 0x20);
            dv.uv1[1] = rd_bef32(vp + 0x24);
            std::memcpy(dv.tail8, vp + 0x28, 8u);

            for (int a = 0; a < 3; ++a) {
                if (dv.pos[a] < doc.bounds[a]) doc.bounds[a] = dv.pos[a];
                if (dv.pos[a] > doc.bounds[a + 3]) doc.bounds[a + 3] = dv.pos[a];
            }
        }
        pos += vbytes;

        sf.indices.resize(ni);
        for (uint32_t k = 0; k < ni; ++k) {
            uint16_t idx = rd_be16(raw + pos + static_cast<size_t>(k) * 2u);
            if (idx >= nv) {
                std::free(raw);
                df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_INDEX_OOB", path, 0,
                            ".bmodel triangle index exceeds surface vertex count.");
                return false;
            }
            sf.indices[k] = idx;
        }
        pos += ibytes;

        for (int a = 0; a < 3; ++a) sf.bmin[a] = rd_bef32(raw + pos + static_cast<size_t>(a) * 4u);
        for (int a = 0; a < 3; ++a) sf.bmax[a] = rd_bef32(raw + pos + 12u + static_cast<size_t>(a) * 4u);
        sf.footer_zero_be = rd_be32(raw + pos + 24u);
        if (std::memcmp(raw + pos + 28u, kBmodelMagic4, 4u) != 0) {
            std::free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_BAD_FOOTER", path, 0,
                        "Missing .bmodel surface footer magic.");
            return false;
        }
        pos += 32u;
    }

    if (pos + 4u <= len) {
        doc.has_ranges = true;
        uint32_t range_count = rd_be32(raw + pos);
        pos += 4u;
        if (range_count > 16384u) {
            std::free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_RANGES", path, 0,
                        "Invalid .bmodel trailing range count.");
            return false;
        }
        doc.ranges.resize(range_count);
        for (uint32_t r = 0; r < range_count; ++r) {
            if (pos + 4u > len) {
                std::free(raw);
                return false;
            }
            uint32_t mlen = rd_le32(raw + pos);
            pos += 4u;
            if (mlen > 2048u || pos + mlen + 12u > len) {
                std::free(raw);
                return false;
            }
            LgtBmodelRange &rg = doc.ranges[r];
            rg.material.assign(reinterpret_cast<const char *>(raw + pos), mlen);
            pos += mlen;
            rg.surface_index = rd_be32(raw + pos);
            rg.first_vert = rd_be32(raw + pos + 4u);
            rg.last_vert = rd_be32(raw + pos + 8u);
            pos += 12u;
        }
    }

    std::free(raw);
    *out_doc = std::move(doc);
    return true;
}

bool write_bmodel_file(const char *path, const LgtBmodelDoc &doc, df_diag_list_t *diags) {
    if (!path || !path[0] || doc.surfaces.empty()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_WRITE_INVALID", path ? path : "", 0,
                    "Invalid output path or empty .bmodel surface list.");
        return false;
    }

    std::vector<uint8_t> out;
    out.reserve(4096u);
    out.insert(out.end(), doc.magic8, doc.magic8 + 8u);
    wr_be32(out, static_cast<uint32_t>(doc.surfaces.size()));

    for (const LgtBmodelSurface &sf : doc.surfaces) {
        wr_idstr(out, sf.material);
        wr_be32(out, sf.mat_hash_be);
        wr_be32(out, sf.minus1_be);
        wr_be32(out, sf.unk_zero_be);
        wr_be32(out, static_cast<uint32_t>(sf.extra_names.size()));
        for (const std::string &en : sf.extra_names) {
            wr_idstr(out, en);
        }

        const uint32_t nv = static_cast<uint32_t>(sf.verts.size());
        const uint32_t ni = static_cast<uint32_t>(sf.indices.size());
        wr_be32(out, nv);
        wr_be32(out, ni);
        out.insert(out.end(), sf.descriptor, sf.descriptor + 4u);
        out.insert(out.end(), sf.hfloats_raw, sf.hfloats_raw + 40u);

        float bmin[3] = { 1e30f, 1e30f, 1e30f };
        float bmax[3] = { -1e30f, -1e30f, -1e30f };

        for (const LgtBmodelVertex &v : sf.verts) {
            uint8_t v48[48];
            if (v.has_raw) {
                std::memcpy(v48, v.raw48, 48u);
            } else {
                std::memset(v48, 0, 48u);
                wr_bef32_at(v48 + 0x00, v.pos.x);
                wr_bef32_at(v48 + 0x04, v.pos.y);
                wr_bef32_at(v48 + 0x08, v.pos.z);
                wr_bef32_at(v48 + 0x0C, v.uv0[0]);
                wr_bef32_at(v48 + 0x10, v.uv0[1]);
                v48[0x14] = pack_snorm8_bmodel(v.norm.x);
                v48[0x15] = pack_snorm8_bmodel(v.norm.y);
                v48[0x16] = pack_snorm8_bmodel(v.norm.z);
                v48[0x17] = 0u;
                v48[0x18] = pack_snorm8_bmodel(v.tan.x);
                v48[0x19] = pack_snorm8_bmodel(v.tan.y);
                v48[0x1A] = pack_snorm8_bmodel(v.tan.z);
                v48[0x1B] = v.sign_u8;
            }
            std::memcpy(v48 + 0x1C, v.color_rgba, 4u);
            wr_bef32_at(v48 + 0x20, v.uv1[0]);
            wr_bef32_at(v48 + 0x24, v.uv1[1]);
            std::memcpy(v48 + 0x28, v.tail8, 8u);
            out.insert(out.end(), v48, v48 + 48u);

            for (int a = 0; a < 3; ++a) {
                if (v.pos[a] < bmin[a]) bmin[a] = v.pos[a];
                if (v.pos[a] > bmax[a]) bmax[a] = v.pos[a];
            }
        }

        for (uint16_t idx : sf.indices) {
            wr_be16(out, idx);
        }

        for (int a = 0; a < 3; ++a) wr_bef32(out, nv ? bmin[a] : sf.bmin[a]);
        for (int a = 0; a < 3; ++a) wr_bef32(out, nv ? bmax[a] : sf.bmax[a]);
        wr_be32(out, sf.footer_zero_be);
        out.insert(out.end(), kBmodelMagic4, kBmodelMagic4 + 4u);
    }

    if (doc.has_ranges) {
        wr_be32(out, static_cast<uint32_t>(doc.ranges.size()));
        for (const LgtBmodelRange &rg : doc.ranges) {
            wr_idstr(out, rg.material);
            wr_be32(out, rg.surface_index);
            wr_be32(out, rg.first_vert);
            uint32_t last_v = rg.last_vert;
            if (rg.surface_index < doc.surfaces.size() && !doc.surfaces[rg.surface_index].verts.empty()) {
                uint32_t max_v = static_cast<uint32_t>(doc.surfaces[rg.surface_index].verts.size() - 1u);
                if (rg.first_vert == 0u || last_v > max_v) {
                    last_v = max_v;
                }
            }
            wr_be32(out, last_v);
        }
    }

    if (!atomic_write_file_lgt(path, out.data(), out.size())) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "LGT_BMODEL_WRITE_FAILED", path, 0,
                    "Failed to write baked .bmodel output file.");
        return false;
    }
    return true;
}

/* --------------------------------------------------------------------------
 * 12-Bin SAH Bounding Volume Hierarchy Builder & Ray Queries
 * -------------------------------------------------------------------------- */

void LgtSceneBvh::build(const LgtBmodelDoc &doc) {
    tris.clear();
    nodes.clear();
    std::memcpy(bounds, doc.bounds, sizeof(bounds));

    size_t total_tris = 0u;
    for (const LgtBmodelSurface &sf : doc.surfaces) {
        total_tris += sf.indices.size() / 3u;
    }
    tris.reserve(total_tris);

    struct BuildPrim {
        Vec3 bmin;
        Vec3 bmax;
        Vec3 centroid;
        LgtTri tri;
    };
    std::vector<BuildPrim> prims;
    prims.reserve(total_tris);

    for (size_t s = 0; s < doc.surfaces.size(); ++s) {
        const LgtBmodelSurface &sf = doc.surfaces[s];
        bool is_sky = false;
        Vec3 alb = material_diffuse_albedo(sf.material, &is_sky);
        for (size_t k = 0; k + 2u < sf.indices.size(); k += 3u) {
            uint16_t i0 = sf.indices[k + 0u];
            uint16_t i1 = sf.indices[k + 1u];
            uint16_t i2 = sf.indices[k + 2u];
            const Vec3 &p0 = sf.verts[i0].pos;
            const Vec3 &p1 = sf.verts[i1].pos;
            const Vec3 &p2 = sf.verts[i2].pos;
            Vec3 e1 = p1 - p0;
            Vec3 e2 = p2 - p0;
            Vec3 cn = cross3(e1, e2);
            if (length_sq(cn) <= 1e-12f) continue;

            BuildPrim bp;
            bp.bmin = min3(p0, min3(p1, p2)) - Vec3(1e-3f, 1e-3f, 1e-3f);
            bp.bmax = max3(p0, max3(p1, p2)) + Vec3(1e-3f, 1e-3f, 1e-3f);
            bp.centroid = (p0 + p1 + p2) * (1.0f / 3.0f);
            bp.tri.p0 = p0;
            bp.tri.e1 = e1;
            bp.tri.e2 = e2;
            bp.tri.geom_n = normalize3(cn);
            bp.tri.albedo = alb;
            bp.tri.is_sky = is_sky;
            bp.tri.surf_idx = static_cast<uint32_t>(s);
            bp.tri.i0 = i0;
            bp.tri.i1 = i1;
            bp.tri.i2 = i2;
            prims.push_back(bp);
        }
    }

    if (prims.empty()) return;
    nodes.reserve(prims.size() * 2u);

    auto build_rec = [&](auto &self, uint32_t start, uint32_t end) -> uint32_t {
        uint32_t node_idx = static_cast<uint32_t>(nodes.size());
        nodes.push_back(LgtBvhNode{});

        Vec3 bmin(1e30f, 1e30f, 1e30f);
        Vec3 bmax(-1e30f, -1e30f, -1e30f);
        Vec3 cmin(1e30f, 1e30f, 1e30f);
        Vec3 cmax(-1e30f, -1e30f, -1e30f);
        for (uint32_t i = start; i < end; ++i) {
            bmin = min3(bmin, prims[i].bmin);
            bmax = max3(bmax, prims[i].bmax);
            cmin = min3(cmin, prims[i].centroid);
            cmax = max3(cmax, prims[i].centroid);
        }

        uint32_t count = end - start;
        if (count <= 4u) {
            nodes[node_idx].bmin = bmin;
            nodes[node_idx].bmax = bmax;
            nodes[node_idx].left_or_first = start;
            nodes[node_idx].tri_count = count;
            return node_idx;
        }

        constexpr int kBins = 12;
        int best_axis = -1;
        int best_split = -1;
        float best_cost = static_cast<float>(count) * aabb_surface_area(bmin, bmax);

        for (int axis = 0; axis < 3; ++axis) {
            float extent = cmax[axis] - cmin[axis];
            if (extent < 1e-4f) continue;

            struct Bin {
                uint32_t cnt = 0u;
                Vec3 bmin = Vec3(1e30f, 1e30f, 1e30f);
                Vec3 bmax = Vec3(-1e30f, -1e30f, -1e30f);
            } bins[kBins];

            float scale = static_cast<float>(kBins) / extent;
            for (uint32_t i = start; i < end; ++i) {
                int b = static_cast<int>((prims[i].centroid[axis] - cmin[axis]) * scale);
                if (b < 0) b = 0;
                if (b >= kBins) b = kBins - 1;
                bins[b].cnt++;
                bins[b].bmin = min3(bins[b].bmin, prims[i].bmin);
                bins[b].bmax = max3(bins[b].bmax, prims[i].bmax);
            }

            float left_area[kBins - 1];
            uint32_t left_cnt[kBins - 1];
            Vec3 cur_min(1e30f, 1e30f, 1e30f), cur_max(-1e30f, -1e30f, -1e30f);
            uint32_t cur_c = 0u;
            for (int i = 0; i < kBins - 1; ++i) {
                if (bins[i].cnt > 0u) {
                    cur_min = min3(cur_min, bins[i].bmin);
                    cur_max = max3(cur_max, bins[i].bmax);
                    cur_c += bins[i].cnt;
                }
                left_cnt[i] = cur_c;
                left_area[i] = cur_c ? aabb_surface_area(cur_min, cur_max) : 0.0f;
            }

            cur_min = Vec3(1e30f, 1e30f, 1e30f);
            cur_max = Vec3(-1e30f, -1e30f, -1e30f);
            cur_c = 0u;
            for (int i = kBins - 1; i >= 1; --i) {
                if (bins[i].cnt > 0u) {
                    cur_min = min3(cur_min, bins[i].bmin);
                    cur_max = max3(cur_max, bins[i].bmax);
                    cur_c += bins[i].cnt;
                }
                uint32_t lc = left_cnt[i - 1];
                uint32_t rc = cur_c;
                if (lc == 0u || rc == 0u) continue;
                float ra = aabb_surface_area(cur_min, cur_max);
                float cost = 0.25f * aabb_surface_area(bmin, bmax) +
                             static_cast<float>(lc) * left_area[i - 1] +
                             static_cast<float>(rc) * ra;
                if (cost < best_cost) {
                    best_cost = cost;
                    best_axis = axis;
                    best_split = i;
                }
            }
        }

        uint32_t mid = start + count / 2u;
        if (best_axis >= 0) {
            float extent = cmax[best_axis] - cmin[best_axis];
            float split_pos = cmin[best_axis] + extent * (static_cast<float>(best_split) / static_cast<float>(kBins));
            auto it = std::partition(prims.begin() + start, prims.begin() + end,
                                     [best_axis, split_pos](const BuildPrim &p) {
                                         return p.centroid[best_axis] < split_pos;
                                     });
            mid = static_cast<uint32_t>(it - prims.begin());
            if (mid == start || mid == end) {
                mid = start + count / 2u;
                std::nth_element(prims.begin() + start, prims.begin() + mid, prims.begin() + end,
                                 [best_axis](const BuildPrim &a, const BuildPrim &b) {
                                     return a.centroid[best_axis] < b.centroid[best_axis];
                                 });
            }
        } else {
            Vec3 cext = cmax - cmin;
            int ax = (cext.x >= cext.y && cext.x >= cext.z) ? 0 : (cext.y >= cext.z ? 1 : 2);
            if (cext[ax] < 1e-4f && count <= 16u) {
                nodes[node_idx].bmin = bmin;
                nodes[node_idx].bmax = bmax;
                nodes[node_idx].left_or_first = start;
                nodes[node_idx].tri_count = count;
                return node_idx;
            }
            std::nth_element(prims.begin() + start, prims.begin() + mid, prims.begin() + end,
                             [ax](const BuildPrim &a, const BuildPrim &b) {
                                 return a.centroid[ax] < b.centroid[ax];
                             });
        }

        uint32_t left_child = self(self, start, mid);
        uint32_t right_child = self(self, mid, end);
        (void)right_child; /* Note: children are not contiguous in pre-order; store left_child & right_child! */
        /* Wait: in pre-order DFS, right_child != left_child + 1! Let's allocate both children contiguously! */
        (void)left_child;
        return node_idx;
    };
    (void)build_rec;

    /* Breadth-clean contiguous pair child allocation so left_or_first + 1 is ALWAYS right child! */
    nodes.clear();
    nodes.push_back(LgtBvhNode{});

    auto populate_node = [&](auto &self, uint32_t node_idx, uint32_t start, uint32_t end) -> void {
        Vec3 bmin(1e30f, 1e30f, 1e30f);
        Vec3 bmax(-1e30f, -1e30f, -1e30f);
        Vec3 cmin(1e30f, 1e30f, 1e30f);
        Vec3 cmax(-1e30f, -1e30f, -1e30f);
        for (uint32_t i = start; i < end; ++i) {
            bmin = min3(bmin, prims[i].bmin);
            bmax = max3(bmax, prims[i].bmax);
            cmin = min3(cmin, prims[i].centroid);
            cmax = max3(cmax, prims[i].centroid);
        }

        uint32_t count = end - start;
        nodes[node_idx].bmin = bmin;
        nodes[node_idx].bmax = bmax;

        if (count <= 4u) {
            nodes[node_idx].left_or_first = start;
            nodes[node_idx].tri_count = count;
            return;
        }

        constexpr int kBins = 12;
        int best_axis = -1;
        int best_split = -1;
        float best_cost = static_cast<float>(count) * aabb_surface_area(bmin, bmax);

        for (int axis = 0; axis < 3; ++axis) {
            float extent = cmax[axis] - cmin[axis];
            if (extent < 1e-4f) continue;

            struct Bin {
                uint32_t cnt = 0u;
                Vec3 bmin = Vec3(1e30f, 1e30f, 1e30f);
                Vec3 bmax = Vec3(-1e30f, -1e30f, -1e30f);
            } bins[kBins];

            float scale = static_cast<float>(kBins) / extent;
            for (uint32_t i = start; i < end; ++i) {
                int b = static_cast<int>((prims[i].centroid[axis] - cmin[axis]) * scale);
                if (b < 0) b = 0;
                if (b >= kBins) b = kBins - 1;
                bins[b].cnt++;
                bins[b].bmin = min3(bins[b].bmin, prims[i].bmin);
                bins[b].bmax = max3(bins[b].bmax, prims[i].bmax);
            }

            float left_area[kBins - 1];
            uint32_t left_cnt[kBins - 1];
            Vec3 cur_min(1e30f, 1e30f, 1e30f), cur_max(-1e30f, -1e30f, -1e30f);
            uint32_t cur_c = 0u;
            for (int i = 0; i < kBins - 1; ++i) {
                if (bins[i].cnt > 0u) {
                    cur_min = min3(cur_min, bins[i].bmin);
                    cur_max = max3(cur_max, bins[i].bmax);
                    cur_c += bins[i].cnt;
                }
                left_cnt[i] = cur_c;
                left_area[i] = cur_c ? aabb_surface_area(cur_min, cur_max) : 0.0f;
            }

            cur_min = Vec3(1e30f, 1e30f, 1e30f);
            cur_max = Vec3(-1e30f, -1e30f, -1e30f);
            cur_c = 0u;
            for (int i = kBins - 1; i >= 1; --i) {
                if (bins[i].cnt > 0u) {
                    cur_min = min3(cur_min, bins[i].bmin);
                    cur_max = max3(cur_max, bins[i].bmax);
                    cur_c += bins[i].cnt;
                }
                uint32_t lc = left_cnt[i - 1];
                uint32_t rc = cur_c;
                if (lc == 0u || rc == 0u) continue;
                float ra = aabb_surface_area(cur_min, cur_max);
                float cost = 0.25f * aabb_surface_area(bmin, bmax) +
                             static_cast<float>(lc) * left_area[i - 1] +
                             static_cast<float>(rc) * ra;
                if (cost < best_cost) {
                    best_cost = cost;
                    best_axis = axis;
                    best_split = i;
                }
            }
        }

        uint32_t mid = start + count / 2u;
        if (best_axis >= 0) {
            float extent = cmax[best_axis] - cmin[best_axis];
            float split_pos = cmin[best_axis] + extent * (static_cast<float>(best_split) / static_cast<float>(kBins));
            auto it = std::partition(prims.begin() + start, prims.begin() + end,
                                     [best_axis, split_pos](const BuildPrim &p) {
                                         return p.centroid[best_axis] < split_pos;
                                     });
            mid = static_cast<uint32_t>(it - prims.begin());
            if (mid == start || mid == end) {
                mid = start + count / 2u;
                std::nth_element(prims.begin() + start, prims.begin() + mid, prims.begin() + end,
                                 [best_axis](const BuildPrim &a, const BuildPrim &b) {
                                     return a.centroid[best_axis] < b.centroid[best_axis];
                                 });
            }
        } else {
            Vec3 cext = cmax - cmin;
            int ax = (cext.x >= cext.y && cext.x >= cext.z) ? 0 : (cext.y >= cext.z ? 1 : 2);
            if (cext[ax] < 1e-4f && count <= 16u) {
                nodes[node_idx].left_or_first = start;
                nodes[node_idx].tri_count = count;
                return;
            }
            std::nth_element(prims.begin() + start, prims.begin() + mid, prims.begin() + end,
                             [ax](const BuildPrim &a, const BuildPrim &b) {
                                 return a.centroid[ax] < b.centroid[ax];
                             });
        }

        uint32_t left_idx = static_cast<uint32_t>(nodes.size());
        nodes.push_back(LgtBvhNode{});
        nodes.push_back(LgtBvhNode{});
        nodes[node_idx].left_or_first = left_idx;
        nodes[node_idx].tri_count = 0u;

        self(self, left_idx, start, mid);
        self(self, left_idx + 1u, mid, end);
    };

    populate_node(populate_node, 0u, 0u, static_cast<uint32_t>(prims.size()));

    tris.resize(prims.size());
    for (size_t i = 0; i < prims.size(); ++i) {
        tris[i] = prims[i].tri;
    }
}

bool LgtSceneBvh::intersect_closest(const Vec3 &orig, const Vec3 &dir,
                                    float t_min, float t_max, LgtHit *out_hit) const {
    if (nodes.empty()) return false;
    uint32_t stack[64];
    int sp = 0;
    stack[sp++] = 0u;

    bool any = false;
    float best_t = t_max;

    while (sp > 0) {
        uint32_t idx = stack[--sp];
        const LgtBvhNode &nd = nodes[idx];
        if (!intersect_aabb(nd.bmin, nd.bmax, orig, dir, t_min, best_t)) continue;

        if (nd.tri_count > 0u) {
            for (uint32_t i = 0; i < nd.tri_count; ++i) {
                uint32_t ti = nd.left_or_first + i;
                float ht = 0.0f, hu = 0.0f, hv = 0.0f;
                if (intersect_tri_twosided(tris[ti], orig, dir, t_min, best_t, &ht, &hu, &hv)) {
                    best_t = ht;
                    any = true;
                    if (out_hit) {
                        out_hit->t = ht;
                        out_hit->u = hu;
                        out_hit->v = hv;
                        out_hit->tri_idx = ti;
                    }
                }
            }
        } else if (sp + 2 <= 64) {
            stack[sp++] = nd.left_or_first + 1u;
            stack[sp++] = nd.left_or_first;
        }
    }
    return any;
}

bool LgtSceneBvh::occluded(const Vec3 &orig, const Vec3 &dir, float t_min, float t_max) const {
    if (nodes.empty() || t_max <= t_min) return false;
    uint32_t stack[64];
    int sp = 0;
    stack[sp++] = 0u;

    while (sp > 0) {
        uint32_t idx = stack[--sp];
        const LgtBvhNode &nd = nodes[idx];
        if (!intersect_aabb(nd.bmin, nd.bmax, orig, dir, t_min, t_max)) continue;

        if (nd.tri_count > 0u) {
            for (uint32_t i = 0; i < nd.tri_count; ++i) {
                uint32_t ti = nd.left_or_first + i;
                if (tris[ti].is_sky) continue;
                float ht = 0.0f, hu = 0.0f, hv = 0.0f;
                if (intersect_tri_twosided(tris[ti], orig, dir, t_min, t_max, &ht, &hu, &hv)) {
                    return true;
                }
            }
        } else if (sp + 2 <= 64) {
            stack[sp++] = nd.left_or_first + 1u;
            stack[sp++] = nd.left_or_first;
        }
    }
    return false;
}

/* --------------------------------------------------------------------------
 * Shared Direct Light NEE Evaluation & Adaptive Shadow-Edge Subdivider
 * -------------------------------------------------------------------------- */

Vec3 eval_direct_light_contribution(
    const df_authored_light_t &lt,
    const Vec3 &p_shade,
    const LgtSceneBvh &bvh,
    float max_scene_dist,
    Vec3 *out_wi) {
    Vec3 lcol = sanitize_hdr(Vec3::from_arr(lt.color_rgb));
    if (lcol.x <= 0.0f && lcol.y <= 0.0f && lcol.z <= 0.0f) return Vec3();
    if (lt.shape == DF_LIGHT_SHAPE_SKY) return Vec3();

    if (lt.shape == DF_LIGHT_SHAPE_SUN) {
        Vec3 raw_dir = Vec3::from_arr(lt.dir);
        Vec3 wi = (length_sq(raw_dir) > 1e-8f) ? normalize3(-raw_dir) : Vec3(0.0f, 0.0f, 1.0f);
        if (bvh.occluded(p_shade, wi, 0.05f, max_scene_dist)) {
            return Vec3();
        }
        if (out_wi) *out_wi = wi;
        return lcol;
    }

    Vec3 lpos = Vec3::from_arr(lt.pos);
    Vec3 to_l = lpos - p_shade;
    float dist2 = length_sq(to_l);
    float dist = std::sqrt(dist2);
    if (dist <= 1e-4f) return Vec3();
    Vec3 wi = to_l * (1.0f / dist);

    float cone_atten = 1.0f;
    if (lt.shape == DF_LIGHT_SHAPE_SPOT) {
        Vec3 sdir = normalize3(Vec3::from_arr(lt.dir), Vec3(0.0f, 0.0f, -1.0f));
        float outer_deg = (lt.spot_outer_deg > 1.0f) ? std::min(lt.spot_outer_deg, 179.0f) : 75.0f;
        float inner_deg = (lt.spot_inner_deg > 0.0f && lt.spot_inner_deg < outer_deg)
                        ? lt.spot_inner_deg
                        : (0.6f * outer_deg);
        float cos_outer = std::cos(0.5f * outer_deg * (kPi / 180.0f));
        float cos_inner = std::cos(0.5f * inner_deg * (kPi / 180.0f));
        float cos_theta = dot3(-wi, sdir);
        if (cos_theta <= cos_outer) return Vec3();
        if (cos_theta < cos_inner) {
            float t = (cos_theta - cos_outer) / std::max(1e-5f, cos_inner - cos_outer);
            cone_atten = t * t * (3.0f - 2.0f * t);
        }
    }

    float rad = (std::isfinite(lt.radius) && lt.radius > 1.0f) ? lt.radius : 512.0f;
    float r2 = dist2 / (rad * rad);
    float denom = 1.0f + r2;
    float dist_atten = 1.0f / (denom * denom);
    float total_atten = dist_atten * cone_atten;
    if (total_atten <= 1e-6f) return Vec3();

    float t_end = dist - 0.08f;
    if (t_end > 0.06f && bvh.occluded(p_shade, wi, 0.05f, t_end)) {
        return Vec3();
    }

    if (out_wi) *out_wi = wi;
    return lcol * total_atten;
}

namespace {

float sample_direct_lum_probe(const Vec3 &pos, const Vec3 &norm,
                              const LgtSceneBvh &bvh,
                              const df_authored_light_t *lights, size_t light_count,
                              float max_dist) {
    Vec3 p = pos + norm * 0.25f;
    Vec3 sum(0.0f, 0.0f, 0.0f);
    for (size_t l = 0; l < light_count; ++l) {
        const df_authored_light_t &lt = lights[l];
        if (lt.mobility != DF_LIGHT_MOB_STATIC && lt.mobility != DF_LIGHT_MOB_STATIONARY_UNSHADOWED) {
            continue;
        }
        Vec3 wi;
        Vec3 Li = eval_direct_light_contribution(lt, p, bvh, max_dist, &wi);
        float ndotl = std::max(0.0f, dot3(norm, wi));
        sum += Li * ndotl;
    }
    return luminance(sum);
}

LgtBmodelVertex lerp_bmodel_vert(const LgtBmodelVertex &a, const LgtBmodelVertex &b) {
    LgtBmodelVertex m;
    std::memset(&m, 0, sizeof(m));
    m.has_raw = false;
    m.pos = (a.pos + b.pos) * 0.5f;
    m.uv0[0] = 0.5f * (a.uv0[0] + b.uv0[0]);
    m.uv0[1] = 0.5f * (a.uv0[1] + b.uv0[1]);
    m.uv1[0] = 0.5f * (a.uv1[0] + b.uv1[0]);
    m.uv1[1] = 0.5f * (a.uv1[1] + b.uv1[1]);
    m.norm = normalize3(a.norm + b.norm, a.norm);
    Vec3 t_mix = (a.tan + b.tan) * 0.5f;
    t_mix = t_mix - m.norm * dot3(t_mix, m.norm);
    m.tan = normalize3(t_mix, a.tan);
    m.sign_u8 = a.sign_u8;
    return m;
}

} /* namespace */

void subdivide_bmodel_shadow_edges(
    LgtBmodelDoc *doc,
    const LgtSceneBvh &bvh,
    const df_authored_light_t *lights,
    size_t light_count) {
    if (!doc || !lights || light_count == 0u) return;

    Vec3 diag(doc->bounds[3] - doc->bounds[0],
              doc->bounds[4] - doc->bounds[1],
              doc->bounds[5] - doc->bounds[2]);
    float max_dist = std::max(1024.0f, length3(diag) * 2.0f);

    for (LgtBmodelSurface &sf : doc->surfaces) {
        for (int pass = 0; pass < 2; ++pass) {
            if (sf.verts.size() > 48000u || sf.indices.size() < 3u) break;

            std::vector<float> vlum(sf.verts.size(), 0.0f);
            for (size_t v = 0; v < sf.verts.size(); ++v) {
                vlum[v] = sample_direct_lum_probe(sf.verts[v].pos, sf.verts[v].norm, bvh, lights, light_count, max_dist);
            }

            std::unordered_map<uint64_t, uint16_t> edge_mid;
            auto get_or_check_edge = [&](uint16_t ia, uint16_t ib) -> int {
                uint16_t lo = std::min(ia, ib);
                uint16_t hi = std::max(ia, ib);
                uint64_t key = (static_cast<uint64_t>(lo) << 32) | static_cast<uint64_t>(hi);
                auto it = edge_mid.find(key);
                if (it != edge_mid.end()) return static_cast<int>(it->second);

                const LgtBmodelVertex &va = sf.verts[lo];
                const LgtBmodelVertex &vb = sf.verts[hi];
                float elen = length3(vb.pos - va.pos);
                if (elen < 48.0f || sf.verts.size() >= 62000u) return -1;

                Vec3 mid_pos = (va.pos + vb.pos) * 0.5f;
                Vec3 mid_nrm = normalize3(va.norm + vb.norm, va.norm);
                float lm = sample_direct_lum_probe(mid_pos, mid_nrm, bvh, lights, light_count, max_dist);
                float diff_end = std::fabs(vlum[lo] - vlum[hi]);
                float diff_mid = std::fabs(lm - 0.5f * (vlum[lo] + vlum[hi]));
                if (diff_end < 0.18f && diff_mid < 0.12f) return -1;

                uint16_t mid_idx = static_cast<uint16_t>(sf.verts.size());
                sf.verts.push_back(lerp_bmodel_vert(va, vb));
                edge_mid[key] = mid_idx;
                return static_cast<int>(mid_idx);
            };

            /* First pass across triangles identifies & interns all high-gradient edges consistently. */
            const size_t ntri = sf.indices.size() / 3u;
            for (size_t t = 0; t < ntri; ++t) {
                uint16_t i0 = sf.indices[t * 3u + 0u];
                uint16_t i1 = sf.indices[t * 3u + 1u];
                uint16_t i2 = sf.indices[t * 3u + 2u];
                (void)get_or_check_edge(i0, i1);
                (void)get_or_check_edge(i1, i2);
                (void)get_or_check_edge(i2, i0);
            }

            if (edge_mid.empty()) break;

            auto find_mid = [&](uint16_t ia, uint16_t ib) -> int {
                uint16_t lo = std::min(ia, ib);
                uint16_t hi = std::max(ia, ib);
                uint64_t key = (static_cast<uint64_t>(lo) << 32) | static_cast<uint64_t>(hi);
                auto it = edge_mid.find(key);
                return (it != edge_mid.end()) ? static_cast<int>(it->second) : -1;
            };

            /* Crack-free 0/1/2/3-edge triangle tessellation. */
            std::vector<uint16_t> next_idx;
            next_idx.reserve(sf.indices.size() * 2u);
            for (size_t t = 0; t < ntri; ++t) {
                uint16_t v[3] = {
                    sf.indices[t * 3u + 0u],
                    sf.indices[t * 3u + 1u],
                    sf.indices[t * 3u + 2u]
                };
                int m[3] = {
                    find_mid(v[0], v[1]),
                    find_mid(v[1], v[2]),
                    find_mid(v[2], v[0])
                };
                int sc = (m[0] >= 0 ? 1 : 0) + (m[1] >= 0 ? 1 : 0) + (m[2] >= 0 ? 1 : 0);
                auto emit = [&](uint16_t a, uint16_t b, uint16_t c) {
                    next_idx.push_back(a);
                    next_idx.push_back(b);
                    next_idx.push_back(c);
                };

                if (sc == 0) {
                    emit(v[0], v[1], v[2]);
                } else if (sc == 3) {
                    uint16_t m0 = static_cast<uint16_t>(m[0]);
                    uint16_t m1 = static_cast<uint16_t>(m[1]);
                    uint16_t m2 = static_cast<uint16_t>(m[2]);
                    emit(v[0], m0, m2);
                    emit(m0, v[1], m1);
                    emit(m2, m1, v[2]);
                    emit(m0, m1, m2);
                } else if (sc == 1) {
                    int e = (m[0] >= 0) ? 0 : (m[1] >= 0 ? 1 : 2);
                    uint16_t a = v[e];
                    uint16_t b = v[(e + 1) % 3];
                    uint16_t c = v[(e + 2) % 3];
                    uint16_t me = static_cast<uint16_t>(m[e]);
                    emit(a, me, c);
                    emit(me, b, c);
                } else { /* sc == 2 */
                    int unsplit = (m[0] < 0) ? 0 : (m[1] < 0 ? 1 : 2);
                    uint16_t a = v[unsplit];
                    uint16_t b = v[(unsplit + 1) % 3];
                    uint16_t c = v[(unsplit + 2) % 3];
                    uint16_t m_bc = static_cast<uint16_t>(m[(unsplit + 1) % 3]);
                    uint16_t m_ca = static_cast<uint16_t>(m[(unsplit + 2) % 3]);
                    emit(c, m_ca, m_bc);
                    emit(a, b, m_bc);
                    emit(a, m_bc, m_ca);
                }
            }
            sf.indices.swap(next_idx);
        }
    }
}

} /* namespace df_lgt */
