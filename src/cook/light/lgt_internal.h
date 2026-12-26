/* lgt_internal.h -- Internal math, SAH-BVH, .bmodel v0x1b, and Monte Carlo helpers
 * for Phase 4 hybrid path-traced + OIDN/SVGF world light baking. Pure 7-bit ASCII.
 */
#ifndef DF_LGT_INTERNAL_H
#define DF_LGT_INTERNAL_H

#include "df_light_ext.h"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace df_lgt {

constexpr float kPi = 3.14159265358979323846f;
constexpr float kInvPi = 0.31830988618379067154f;

struct Vec3 {
    float x;
    float y;
    float z;

    constexpr Vec3() : x(0.0f), y(0.0f), z(0.0f) {}
    constexpr Vec3(float x_, float y_, float z_) : x(x_), y(y_), z(z_) {}

    static Vec3 from_arr(const float a[3]) {
        return a ? Vec3(a[0], a[1], a[2]) : Vec3();
    }

    void to_arr(float out[3]) const {
        out[0] = x;
        out[1] = y;
        out[2] = z;
    }

    float operator[](int i) const { return i == 0 ? x : (i == 1 ? y : z); }
    float &operator[](int i) { return i == 0 ? x : (i == 1 ? y : z); }

    Vec3 operator+(const Vec3 &o) const { return Vec3(x + o.x, y + o.y, z + o.z); }
    Vec3 operator-(const Vec3 &o) const { return Vec3(x - o.x, y - o.y, z - o.z); }
    Vec3 operator-() const { return Vec3(-x, -y, -z); }
    Vec3 operator*(float s) const { return Vec3(x * s, y * s, z * s); }
    Vec3 operator*(const Vec3 &o) const { return Vec3(x * o.x, y * o.y, z * o.z); }
    Vec3 operator/(float s) const {
        float inv = 1.0f / s;
        return Vec3(x * inv, y * inv, z * inv);
    }

    Vec3 &operator+=(const Vec3 &o) {
        x += o.x;
        y += o.y;
        z += o.z;
        return *this;
    }

    Vec3 &operator*=(float s) {
        x *= s;
        y *= s;
        z *= s;
        return *this;
    }
};

inline Vec3 operator*(float s, const Vec3 &v) {
    return Vec3(v.x * s, v.y * s, v.z * s);
}

inline float dot3(const Vec3 &a, const Vec3 &b) {
    return a.x * b.x + a.y * b.y + a.z * b.z;
}

inline Vec3 cross3(const Vec3 &a, const Vec3 &b) {
    return Vec3(
        a.y * b.z - a.z * b.y,
        a.z * b.x - a.x * b.z,
        a.x * b.y - a.y * b.x);
}

inline float length_sq(const Vec3 &v) {
    return v.x * v.x + v.y * v.y + v.z * v.z;
}

inline float length3(const Vec3 &v) {
    return std::sqrt(length_sq(v));
}

inline Vec3 normalize3(const Vec3 &v, const Vec3 &fallback = Vec3(0.0f, 0.0f, 1.0f)) {
    float l2 = length_sq(v);
    if (l2 > 1e-12f) {
        float inv = 1.0f / std::sqrt(l2);
        return Vec3(v.x * inv, v.y * inv, v.z * inv);
    }
    return fallback;
}

inline Vec3 min3(const Vec3 &a, const Vec3 &b) {
    return Vec3(
        a.x < b.x ? a.x : b.x,
        a.y < b.y ? a.y : b.y,
        a.z < b.z ? a.z : b.z);
}

inline Vec3 max3(const Vec3 &a, const Vec3 &b) {
    return Vec3(
        a.x > b.x ? a.x : b.x,
        a.y > b.y ? a.y : b.y,
        a.z > b.z ? a.z : b.z);
}

inline Vec3 sanitize_hdr(const Vec3 &v) {
    float r = (std::isfinite(v.x) && v.x > 0.0f) ? (v.x < 65504.0f ? v.x : 65504.0f) : 0.0f;
    float g = (std::isfinite(v.y) && v.y > 0.0f) ? (v.y < 65504.0f ? v.y : 65504.0f) : 0.0f;
    float b = (std::isfinite(v.z) && v.z > 0.0f) ? (v.z < 65504.0f ? v.z : 65504.0f) : 0.0f;
    return Vec3(r, g, b);
}

inline float luminance(const Vec3 &c) {
    return 0.2126f * c.x + 0.7152f * c.y + 0.0722f * c.z;
}

inline void build_onb(const Vec3 &n, Vec3 *out_t, Vec3 *out_b) {
    Vec3 up = (std::fabs(n.z) < 0.999f) ? Vec3(0.0f, 0.0f, 1.0f) : Vec3(1.0f, 0.0f, 0.0f);
    Vec3 t = normalize3(cross3(up, n), Vec3(1.0f, 0.0f, 0.0f));
    Vec3 b = cross3(n, t);
    *out_t = t;
    *out_b = b;
}

/* Deterministic PCG hash and low-discrepancy Halton / Hammersley sequences. */
inline uint32_t pcg_hash(uint32_t input) {
    uint32_t state = input * 747796405u + 2891336453u;
    uint32_t word = ((state >> ((state >> 28u) + 4u)) ^ state) * 277803737u;
    return (word >> 22u) ^ word;
}

inline float rand01_from_u32(uint32_t h) {
    return static_cast<float>(h >> 8u) * (1.0f / 16777216.0f);
}

inline float radical_inverse_vdc(uint32_t bits) {
    bits = (bits << 16u) | (bits >> 16u);
    bits = ((bits & 0x55555555u) << 1u) | ((bits & 0xAAAAAAAAu) >> 1u);
    bits = ((bits & 0x33333333u) << 2u) | ((bits & 0xCCCCCCCCu) >> 2u);
    bits = ((bits & 0x0F0F0F0Fu) << 4u) | ((bits & 0xF0F0F0F0u) >> 4u);
    bits = ((bits & 0x00FF00FFu) << 8u) | ((bits & 0xFF00FF00u) >> 8u);
    return static_cast<float>(bits) * 2.3283064365386963e-10f;
}

inline float radical_inverse_base3(uint32_t index) {
    float inv_base = 1.0f / 3.0f;
    float f = inv_base;
    float result = 0.0f;
    while (index > 0u) {
        result += static_cast<float>(index % 3u) * f;
        index /= 3u;
        f *= inv_base;
    }
    return result;
}

inline Vec3 sample_uniform_hemisphere(float u1, float u2) {
    float z = u2;
    float r = std::sqrt(std::max(0.0f, 1.0f - z * z));
    float phi = 2.0f * kPi * u1;
    return Vec3(r * std::cos(phi), r * std::sin(phi), z);
}

inline Vec3 sample_cosine_hemisphere(float u1, float u2) {
    float r = std::sqrt(std::max(0.0f, u1));
    float phi = 2.0f * kPi * u2;
    float x = r * std::cos(phi);
    float y = r * std::sin(phi);
    float z = std::sqrt(std::max(0.0f, 1.0f - u1));
    return Vec3(x, y, z);
}

/* Parsed 48-byte .bmodel vertex and surface representation (handles extra_names). */
struct LgtBmodelVertex {
    Vec3 pos;
    float uv0[2];
    Vec3 norm;
    Vec3 tan;
    uint8_t sign_u8;
    uint8_t color_rgba[4];
    float uv1[2];
    uint8_t tail8[8];
    uint8_t raw48[48];
    bool has_raw;
};

struct LgtBmodelSurface {
    std::string material;
    uint32_t mat_hash_be;
    uint32_t minus1_be;
    uint32_t unk_zero_be;
    std::vector<std::string> extra_names;
    uint8_t descriptor[4];
    uint8_t hfloats_raw[40];
    std::vector<LgtBmodelVertex> verts;
    std::vector<uint16_t> indices;
    float bmin[3];
    float bmax[3];
    uint32_t footer_zero_be;
};

struct LgtBmodelRange {
    std::string material;
    uint32_t surface_index;
    uint32_t first_vert;
    uint32_t last_vert;
};

struct LgtBmodelDoc {
    uint8_t magic8[8];
    std::vector<LgtBmodelSurface> surfaces;
    bool has_ranges;
    std::vector<LgtBmodelRange> ranges;
    float bounds[6];
};

/* SAH Bounding Volume Hierarchy over all .bmodel triangles. */
struct LgtTri {
    Vec3 p0;
    Vec3 e1;
    Vec3 e2;
    Vec3 geom_n;
    Vec3 albedo;
    bool is_sky;
    uint32_t surf_idx;
    uint16_t i0;
    uint16_t i1;
    uint16_t i2;
};

struct LgtBvhNode {
    Vec3 bmin;
    uint32_t left_or_first;
    Vec3 bmax;
    uint32_t tri_count; /* 0 = internal node, >0 = leaf */
};

struct LgtHit {
    float t;
    float u;
    float v;
    uint32_t tri_idx;
};

class LgtSceneBvh {
public:
    std::vector<LgtTri> tris;
    std::vector<LgtBvhNode> nodes;
    float bounds[6] = { 0, 0, 0, 0, 0, 0 };

    void build(const LgtBmodelDoc &doc);
    bool intersect_closest(const Vec3 &orig, const Vec3 &dir, float t_min, float t_max, LgtHit *out_hit) const;
    bool occluded(const Vec3 &orig, const Vec3 &dir, float t_min, float t_max) const;
};

/* Binary .bmodel I/O and adaptive shadow-edge subdivision in lgt_bvh_bmodel.cpp. */
bool atomic_write_file_lgt(const char *path, const uint8_t *data, size_t len);
uint8_t pack_snorm8_bmodel(float c);
float unpack_snorm8_bmodel(uint8_t b);
bool parse_bmodel_file(const char *path, LgtBmodelDoc *out_doc, df_diag_list_t *diags);
bool write_bmodel_file(const char *path, const LgtBmodelDoc &doc, df_diag_list_t *diags);

void subdivide_bmodel_shadow_edges(
    LgtBmodelDoc *doc,
    const LgtSceneBvh &bvh,
    const df_authored_light_t *lights,
    size_t light_count);

/* Direct NEE evaluation helper shared between baker and shadow-edge subdivider. */
Vec3 eval_direct_light_contribution(
    const df_authored_light_t &lt,
    const Vec3 &p_shade,
    const LgtSceneBvh &bvh,
    float max_scene_dist,
    Vec3 *out_wi);

} /* namespace df_lgt */

#endif /* DF_LGT_INTERNAL_H */
