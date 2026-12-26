/* swf_raw_import.cpp -- Ear-clipping polygon triangulator and raw Adobe Flash
 * FWS/CWS (SWF <= v15) importer into the DOOM 2016 BSW v23 DOM.
 */
#include "swf_internal.h"

#include <algorithm>
#include <cmath>
#include <cstring>

extern "C" {
#include "raw_deflate.h"
}

namespace df_swf {

/* --------------------------------------------------------------------------
 * Ear-Clipping Simple Polygon Triangulator
 * -------------------------------------------------------------------------- */

static float cross2d(const Vec2 &a, const Vec2 &b, const Vec2 &c)
{
    return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
}

static bool point_in_tri(const Vec2 &p, const Vec2 &a, const Vec2 &b, const Vec2 &c)
{
    float c1 = cross2d(a, b, p);
    float c2 = cross2d(b, c, p);
    float c3 = cross2d(c, a, p);
    bool has_neg = (c1 < -1e-5f) || (c2 < -1e-5f) || (c3 < -1e-5f);
    bool has_pos = (c1 > 1e-5f) || (c2 > 1e-5f) || (c3 > 1e-5f);
    return !(has_neg && has_pos);
}

void triangulate_polygon(const std::vector<Vec2> &poly,
                         std::vector<Vec2> &out_verts,
                         std::vector<uint16_t> &out_indices)
{
    out_verts.clear();
    out_indices.clear();
    if (poly.size() < 3u) return;

    std::vector<Vec2> clean;
    clean.reserve(poly.size());
    for (const auto &pt : poly) {
        if (!clean.empty()) {
            float dx = pt.x - clean.back().x;
            float dy = pt.y - clean.back().y;
            if (dx * dx + dy * dy < 1e-8f) continue;
        }
        clean.push_back(pt);
    }
    if (clean.size() >= 2u) {
        float dx = clean.front().x - clean.back().x;
        float dy = clean.front().y - clean.back().y;
        if (dx * dx + dy * dy < 1e-8f) clean.pop_back();
    }
    if (clean.size() < 3u || clean.size() > 65535u) return;

    out_verts = clean;
    double signed_area2 = 0.0;
    for (size_t i = 0; i < clean.size(); i++) {
        const Vec2 &p = clean[i];
        const Vec2 &q = clean[(i + 1u) % clean.size()];
        signed_area2 += (double)p.x * (double)q.y - (double)q.x * (double)p.y;
    }

    std::vector<uint16_t> V(clean.size());
    if (signed_area2 >= 0.0) {
        for (size_t i = 0; i < clean.size(); i++) V[i] = (uint16_t)i;
    } else {
        for (size_t i = 0; i < clean.size(); i++) V[i] = (uint16_t)(clean.size() - 1u - i);
    }

    size_t nv = V.size();
    size_t guard = nv * nv * 2u + 16u;
    size_t v = nv - 1u;
    while (nv > 2u && guard-- > 0u) {
        size_t u = (v >= nv) ? 0u : v;
        v = (u + 1u) % nv;
        size_t w = (v + 1u) % nv;

        const Vec2 &A = out_verts[V[u]];
        const Vec2 &B = out_verts[V[v]];
        const Vec2 &C = out_verts[V[w]];
        bool is_ear = false;
        if (cross2d(A, B, C) > 1e-6f) {
            is_ear = true;
            for (size_t p = 0; p < nv; p++) {
                if (p == u || p == v || p == w) continue;
                if (point_in_tri(out_verts[V[p]], A, B, C)) {
                    is_ear = false;
                    break;
                }
            }
        }
        if (is_ear) {
            /* Match idSWFShapeParser::Parse winding reversal for non-morph triangles. */
            out_indices.push_back(V[u]);
            out_indices.push_back(V[w]);
            out_indices.push_back(V[v]);
            V.erase(V.begin() + (ptrdiff_t)v);
            nv--;
            guard = nv * nv * 2u + 16u;
        }
    }
    if (out_indices.empty() && clean.size() >= 3u) {
        for (size_t i = 1u; i + 1u < clean.size(); i++) {
            out_indices.push_back(0u);
            out_indices.push_back((uint16_t)(i + 1u));
            out_indices.push_back((uint16_t)i);
        }
    }
}

/* --------------------------------------------------------------------------
 * Raw SWF (FWS / CWS, Version < 16) Bitstream & Tag Parser
 * -------------------------------------------------------------------------- */

struct SwfBits {
    const uint8_t *data = nullptr;
    size_t len = 0;
    size_t pos = 0;
    int bit = 8;

    void align() {
        if (bit < 8) { pos++; bit = 8; }
    }

    uint32_t ub(int n) {
        if (n <= 0) return 0u;
        uint32_t v = 0;
        for (int i = 0; i < n; i++) {
            if (pos >= len) return v;
            if (bit == 0) { pos++; bit = 8; if (pos >= len) return v; }
            bit--;
            v = (v << 1) | ((data[pos] >> bit) & 1u);
        }
        if (bit == 0) { pos++; bit = 8; }
        return v;
    }

    int32_t sb(int n) {
        if (n <= 0) return 0;
        uint32_t u = ub(n);
        uint32_t sbit = 1u << (n - 1);
        if (u & sbit) {
            uint32_t mask = (n >= 32) ? 0u : (~((1u << n) - 1u));
            u |= mask;
        }
        return (int32_t)u;
    }

    uint8_t u8() { align(); return (pos < len) ? data[pos++] : 0u; }
    uint16_t u16le() { uint8_t a = u8(); uint8_t b = u8(); return (uint16_t)a | (uint16_t)((uint16_t)b << 8); }
    int16_t i16le() { return (int16_t)u16le(); }
    uint32_t u32le() { uint16_t a = u16le(); uint16_t b = u16le(); return (uint32_t)a | ((uint32_t)b << 16); }

    std::string cstr() {
        align();
        size_t s0 = pos;
        while (pos < len && data[pos] != 0u) pos++;
        std::string r((const char *)(data + s0), pos - s0);
        if (pos < len) pos++;
        return r;
    }

    Rect rect_px() {
        align();
        int nb = (int)ub(5);
        Rect r;
        r.x0 = (float)sb(nb) * 0.05f;
        r.x1 = (float)sb(nb) * 0.05f;
        r.y0 = (float)sb(nb) * 0.05f;
        r.y1 = (float)sb(nb) * 0.05f;
        align();
        return r;
    }

    Matrix matrix_px(bool scale_div_20 = false) {
        align();
        Matrix m;
        if (ub(1)) {
            int nb = (int)ub(5);
            m.xx = (float)sb(nb) / 65536.0f;
            m.yy = (float)sb(nb) / 65536.0f;
        }
        if (ub(1)) {
            int nb = (int)ub(5);
            m.yx = (float)sb(nb) / 65536.0f;
            m.xy = (float)sb(nb) / 65536.0f;
        }
        int ntr = (int)ub(5);
        if (ntr > 0) {
            m.tx = (float)sb(ntr) * 0.05f;
            m.ty = (float)sb(ntr) * 0.05f;
        }
        if (scale_div_20) {
            m.xx *= 0.05f; m.yy *= 0.05f;
            m.xy *= 0.05f; m.yx *= 0.05f;
        }
        align();
        return m;
    }
};

static bool decompress_zlib_stream(const uint8_t *src, size_t src_len,
                                   std::vector<uint8_t> &out, size_t expected_len = 0)
{
    if (src_len < 6u) return false;
    uint8_t cmf = src[0];
    uint8_t flg = src[1];
    if ((cmf & 0x0Fu) != 8u || (((unsigned)cmf * 256u + (unsigned)flg) % 31u) != 0u) return false;
    size_t hdr = 2u + ((flg & 0x20u) ? 4u : 0u);
    if (src_len < hdr + 4u) return false;
    const uint8_t *deflate_src = src + hdr;
    size_t deflate_len = src_len - hdr - 4u;

    if (expected_len > 0u) {
        out.resize(expected_len);
        return sh_inflate_raw_exact(deflate_src, deflate_len, out.data(), expected_len) != 0;
    }
    size_t cap = std::max<size_t>(256u, deflate_len * 4u);
    for (int attempt = 0; attempt < 8; attempt++) {
        out.resize(cap);
        size_t got = sh_inflate_raw_upto(deflate_src, deflate_len, out.data(), cap);
        if (got > 0u) {
            out.resize(got);
            return true;
        }
        cap *= 2u;
        if (cap > (64u << 20)) break;
    }
    return false;
}

static void ensure_dict_slot(Movie &m, uint16_t char_id)
{
    if ((size_t)char_id >= m.dict.size()) {
        m.dict.resize((size_t)char_id + 1u);
    }
}

static void parse_define_shape_tag(uint32_t tag, const uint8_t *pay, size_t len, Movie &movie)
{
    SwfBits b{ pay, len, 0, 8 };
    uint16_t cid = b.u16le();
    ensure_dict_slot(movie, cid);
    DictEntry &e = movie.dict[cid];
    e.kind = DF_SWF_DICT_SHAPE;
    e.start_bounds = b.rect_px();
    e.end_bounds = e.start_bounds;
    if (tag == 83u) {
        (void)b.rect_px(); /* edgeBounds */
        (void)b.u8();      /* shapeFlags */
    }

    bool has_alpha = (tag >= 32u);
    uint32_t fill_cnt = b.u8();
    if (fill_cnt == 0xFFu && tag >= 22u) fill_cnt = b.u16le();

    struct RawFillStyle {
        uint8_t style_type = 0;
        uint8_t sub_type = 0;
        Rgba color;
        Matrix mat;
        std::vector<GradRecord> grads;
        float focal = 0.0f;
        uint16_t bmp_id = 0xFFFFu;
    };
    std::vector<RawFillStyle> fill_styles(fill_cnt);
    for (uint32_t i = 0; i < fill_cnt; i++) {
        uint8_t ft = b.u8();
        RawFillStyle &fs = fill_styles[i];
        if (ft == 0x00u) {
            fs.style_type = 0u;
            fs.color = { b.u8(), b.u8(), b.u8(), has_alpha ? b.u8() : (uint8_t)255u };
        } else if (ft == 0x10u || ft == 0x12u || ft == 0x13u) {
            fs.style_type = 1u;
            fs.sub_type = (ft == 0x10u) ? 0u : (ft == 0x12u ? 2u : 3u);
            fs.mat = b.matrix_px(true);
            b.align();
            uint8_t ghead = b.u8();
            uint8_t ng = ghead & 0x0Fu;
            for (uint8_t g = 0; g < ng; g++) {
                GradRecord gr;
                gr.start_ratio = b.u8();
                gr.end_ratio = gr.start_ratio;
                gr.start_color = { b.u8(), b.u8(), b.u8(), has_alpha ? b.u8() : (uint8_t)255u };
                gr.end_color = gr.start_color;
                fs.grads.push_back(gr);
            }
            if (ft == 0x13u) fs.focal = (float)b.i16le() / 256.0f;
        } else if (ft >= 0x40u && ft <= 0x43u) {
            fs.style_type = 4u;
            fs.sub_type = (uint8_t)(ft - 0x40u);
            fs.bmp_id = b.u16le();
            fs.mat = b.matrix_px(true);
        }
    }

    uint32_t line_cnt = b.u8();
    if (line_cnt == 0xFFu && tag >= 22u) line_cnt = b.u16le();
    for (uint32_t i = 0; i < line_cnt; i++) {
        (void)b.u16le(); /* width */
        if (tag == 83u) {
            uint16_t lf = b.u16le();
            if (((lf >> 12) & 3u) == 2u) (void)b.u16le();
            if (lf & 0x0008u) {
                /* HasFillFlag: skip embedded fill style */
                uint8_t ft = b.u8();
                if (ft == 0x00u) { (void)b.u32le(); }
                else if (ft >= 0x40u && ft <= 0x43u) { (void)b.u16le(); (void)b.matrix_px(true); }
            } else {
                (void)b.u32le();
            }
        } else {
            (void)b.u8(); (void)b.u8(); (void)b.u8();
            if (has_alpha) (void)b.u8();
        }
    }

    b.align();
    int n_fill_bits = (int)b.ub(4);
    int n_line_bits = (int)b.ub(4);

    struct Seg { Vec2 a, b; uint32_t fill; };
    std::vector<Seg> segs;
    int32_t cx = 0, cy = 0;
    uint32_t f0 = 0, f1 = 0;

    while (b.pos < b.len) {
        if (b.ub(1) == 0u) {
            uint32_t flags = b.ub(5);
            if (flags == 0u) break;
            if (flags & 0x01u) {
                int mb = (int)b.ub(5);
                cx = b.sb(mb);
                cy = b.sb(mb);
            }
            if (flags & 0x02u) f0 = b.ub(n_fill_bits);
            if (flags & 0x04u) f1 = b.ub(n_fill_bits);
            if (flags & 0x08u) (void)b.ub(n_line_bits);
            if ((flags & 0x10u) && tag >= 22u) {
                /* NewStyles boundary */
                break;
            }
        } else {
            if (b.ub(1) == 1u) {
                /* StraightEdgeRecord */
                int nb = (int)b.ub(4) + 2;
                int32_t dx = 0, dy = 0;
                if (b.ub(1)) { dx = b.sb(nb); dy = b.sb(nb); }
                else if (b.ub(1)) { dy = b.sb(nb); }
                else { dx = b.sb(nb); }
                Vec2 p0{ (float)cx * 0.05f, (float)cy * 0.05f };
                cx += dx; cy += dy;
                Vec2 p1{ (float)cx * 0.05f, (float)cy * 0.05f };
                if (f0 > 0u) segs.push_back({ p0, p1, f0 });
                if (f1 > 0u) segs.push_back({ p1, p0, f1 });
            } else {
                /* CurvedEdgeRecord (quadratic Bezier subdivided into 4 segments) */
                int nb = (int)b.ub(4) + 2;
                int32_t cdx = b.sb(nb), cdy = b.sb(nb);
                int32_t adx = b.sb(nb), ady = b.sb(nb);
                Vec2 p0{ (float)cx * 0.05f, (float)cy * 0.05f };
                Vec2 pc{ (float)(cx + cdx) * 0.05f, (float)(cy + cdy) * 0.05f };
                cx += cdx + adx; cy += cdy + ady;
                Vec2 p2{ (float)cx * 0.05f, (float)cy * 0.05f };
                Vec2 prev = p0;
                for (int s = 1; s <= 4; s++) {
                    float t = (float)s * 0.25f;
                    float omt = 1.0f - t;
                    Vec2 cur{
                        omt * omt * p0.x + 2.0f * omt * t * pc.x + t * t * p2.x,
                        omt * omt * p0.y + 2.0f * omt * t * pc.y + t * t * p2.y
                    };
                    if (f0 > 0u) segs.push_back({ prev, cur, f0 });
                    if (f1 > 0u) segs.push_back({ cur, prev, f1 });
                    prev = cur;
                }
            }
        }
    }

    /* Assemble closed loops per fill style and ear-clip into FillDraw triangles. */
    for (uint32_t fi = 1u; fi <= fill_styles.size(); fi++) {
        std::vector<Seg> fsegs;
        for (const auto &sg : segs) if (sg.fill == fi) fsegs.push_back(sg);
        if (fsegs.empty()) continue;

        const RawFillStyle &fs = fill_styles[fi - 1u];
        FillDraw draw;
        draw.style_type = fs.style_type;
        draw.sub_type = fs.sub_type;
        draw.start_color = fs.color;
        draw.end_color = fs.color;
        draw.start_matrix = fs.mat;
        draw.end_matrix = fs.mat;
        draw.gradients = fs.grads;
        draw.focal_point = fs.focal;
        draw.bitmap_id = fs.bmp_id;

        std::vector<bool> used(fsegs.size(), false);
        for (size_t s = 0; s < fsegs.size(); s++) {
            if (used[s]) continue;
            used[s] = true;
            std::vector<Vec2> loop = { fsegs[s].a, fsegs[s].b };
            for (size_t step = 0; step < fsegs.size(); step++) {
                Vec2 tail = loop.back();
                float close_d2 = (tail.x - loop.front().x) * (tail.x - loop.front().x) +
                                 (tail.y - loop.front().y) * (tail.y - loop.front().y);
                if (loop.size() >= 3u && close_d2 < 1e-4f) {
                    loop.pop_back();
                    break;
                }
                int best = -1;
                float best_d2 = 1e-2f;
                for (size_t k = 0; k < fsegs.size(); k++) {
                    if (used[k]) continue;
                    float d2 = (fsegs[k].a.x - tail.x) * (fsegs[k].a.x - tail.x) +
                               (fsegs[k].a.y - tail.y) * (fsegs[k].a.y - tail.y);
                    if (d2 < best_d2) { best_d2 = d2; best = (int)k; }
                }
                if (best < 0) break;
                used[(size_t)best] = true;
                loop.push_back(fsegs[(size_t)best].b);
            }
            std::vector<Vec2> lverts;
            std::vector<uint16_t> lidx;
            triangulate_polygon(loop, lverts, lidx);
            if (!lidx.empty() && draw.start_verts.size() + lverts.size() <= 65535u) {
                uint16_t base = (uint16_t)draw.start_verts.size();
                draw.start_verts.insert(draw.start_verts.end(), lverts.begin(), lverts.end());
                for (uint16_t id : lidx) draw.indices.push_back((uint16_t)(base + id));
            }
        }
        if (!draw.indices.empty()) e.fills.push_back(std::move(draw));
    }
}

static void parse_define_bits_lossless(uint32_t tag, const uint8_t *pay, size_t len, Movie &movie)
{
    if (len < 8u) return;
    SwfBits b{ pay, len, 0, 8 };
    uint16_t cid = b.u16le();
    uint8_t fmt = b.u8();
    uint16_t w = b.u16le();
    uint16_t h = b.u16le();
    uint32_t pal_size = (fmt == 3u) ? ((uint32_t)b.u8() + 1u) : 0u;
    if (w == 0u || h == 0u || b.pos >= len) return;

    std::vector<uint8_t> raw;
    if (!decompress_zlib_stream(pay + b.pos, len - b.pos, raw)) return;

    bool has_alpha = (tag == 36u);
    std::vector<uint8_t> rgba((size_t)w * (size_t)h * 4u, 255u);
    if (fmt == 5u && raw.size() >= (size_t)w * (size_t)h * 4u) {
        /* 32-bit ARGB (premultiplied in tag 36 -> un-premultiply per F-704) */
        for (size_t p = 0; p < (size_t)w * (size_t)h; p++) {
            uint8_t a = has_alpha ? raw[p * 4u + 0u] : 255u;
            uint8_t r = raw[p * 4u + 1u];
            uint8_t g = raw[p * 4u + 2u];
            uint8_t bl = raw[p * 4u + 3u];
            if (has_alpha && a > 0u && a < 255u) {
                r = (uint8_t)std::min<uint32_t>(255u, ((uint32_t)r * 255u) / a);
                g = (uint8_t)std::min<uint32_t>(255u, ((uint32_t)g * 255u) / a);
                bl = (uint8_t)std::min<uint32_t>(255u, ((uint32_t)bl * 255u) / a);
            }
            rgba[p * 4u + 0u] = r;
            rgba[p * 4u + 1u] = g;
            rgba[p * 4u + 2u] = bl;
            rgba[p * 4u + 3u] = a;
        }
    } else if (fmt == 3u) {
        size_t pal_bytes = (size_t)pal_size * (has_alpha ? 4u : 3u);
        size_t pitch = ((size_t)w + 3u) & ~3u;
        if (raw.size() < pal_bytes + pitch * (size_t)h) return;
        const uint8_t *idx_base = raw.data() + pal_bytes;
        for (uint16_t y = 0; y < h; y++) {
            for (uint16_t x = 0; x < w; x++) {
                uint8_t idx = idx_base[(size_t)y * pitch + x];
                if (idx >= pal_size) idx = 0;
                const uint8_t *pe = raw.data() + (size_t)idx * (has_alpha ? 4u : 3u);
                uint8_t r = pe[0], g = pe[1], bl = pe[2], a = has_alpha ? pe[3] : 255u;
                if (has_alpha && a > 0u && a < 255u) {
                    r = (uint8_t)std::min<uint32_t>(255u, ((uint32_t)r * 255u) / a);
                    g = (uint8_t)std::min<uint32_t>(255u, ((uint32_t)g * 255u) / a);
                    bl = (uint8_t)std::min<uint32_t>(255u, ((uint32_t)bl * 255u) / a);
                }
                size_t dst = ((size_t)y * w + x) * 4u;
                rgba[dst + 0] = r; rgba[dst + 1] = g; rgba[dst + 2] = bl; rgba[dst + 3] = a;
            }
        }
    } else {
        return;
    }

    ensure_dict_slot(movie, cid);
    DictEntry &e = movie.dict[cid];
    e.kind = DF_SWF_DICT_IMAGE;
    e.material_name = ".";
    e.img_width = w;
    e.img_height = h;
    e.raw_rgba = std::move(rgba);
}

static void parse_define_edittext(const uint8_t *pay, size_t len, Movie &movie)
{
    SwfBits b{ pay, len, 0, 8 };
    uint16_t cid = b.u16le();
    ensure_dict_slot(movie, cid);
    DictEntry &e = movie.dict[cid];
    e.kind = DF_SWF_DICT_EDITTEXT;
    e.edit_bounds = b.rect_px();
    b.align();
    uint32_t has_text = b.ub(1);
    uint32_t word_wrap = b.ub(1);
    uint32_t multiline = b.ub(1);
    uint32_t password = b.ub(1);
    uint32_t readonly = b.ub(1);
    uint32_t has_color = b.ub(1);
    uint32_t has_maxlen = b.ub(1);
    uint32_t has_font = b.ub(1);
    uint32_t has_font_class = b.ub(1);
    uint32_t autosize = b.ub(1);
    uint32_t has_layout = b.ub(1);
    (void)b.ub(1); /* NoSelect */
    uint32_t border = b.ub(1);
    (void)b.ub(3); /* WasStatic, HTML, UseOutlines */
    b.align();

    e.edit_flags = (word_wrap ? 0x01u : 0u) | (multiline ? 0x02u : 0u) |
                   (password ? 0x04u : 0u) | (readonly ? 0x08u : 0u) |
                   (autosize ? 0x10u : 0u) | (border ? 0x20u : 0u);
    if (has_font) e.edit_font_id = b.u16le();
    if (has_font_class) (void)b.cstr();
    if (has_font) e.edit_font_height = b.u16le();
    if (has_color) e.edit_color = { b.u8(), b.u8(), b.u8(), b.u8() };
    if (has_maxlen) e.edit_max_length = b.u16le();
    if (has_layout) {
        e.edit_align = b.u8();
        e.edit_left_margin = b.u16le();
        e.edit_right_margin = b.u16le();
        e.edit_indent = b.u16le();
        e.edit_leading = (uint16_t)b.i16le();
    }
    e.edit_variable = b.cstr();
    if (has_text) e.edit_initial_text = b.cstr();
}

static void parse_sprite_timeline(const uint8_t *tags, size_t len, uint16_t declared_frames,
                                  Sprite &sp, Movie *root_movie)
{
    sp = Sprite{};
    sp.frame_count = (declared_frames >= 1u) ? declared_frames : 1u;
    sp.frame_offsets.clear();
    sp.frame_offsets.push_back(0u);
    uint32_t cur_frame = 0u;

    size_t pos = 0;
    while (pos + 2u <= len) {
        uint16_t hdr = (uint16_t)tags[pos] | (uint16_t)((uint16_t)tags[pos + 1u] << 8);
        pos += 2u;
        uint32_t tag = (uint32_t)(hdr >> 6);
        uint32_t tlen = (uint32_t)(hdr & 0x3Fu);
        if (tlen == 0x3Fu) {
            if (pos + 4u > len) break;
            tlen = (uint32_t)tags[pos] | ((uint32_t)tags[pos + 1] << 8) |
                   ((uint32_t)tags[pos + 2] << 16) | ((uint32_t)tags[pos + 3] << 24);
            pos += 4u;
        }
        if (pos + tlen > len) break;
        const uint8_t *pay = tags + pos;
        pos += tlen;

        if (tag == 0u) break;
        if (tag == 1u) { /* ShowFrame */
            cur_frame++;
            sp.frame_offsets.push_back((uint32_t)sp.commands.size());
        } else if (tag == 43u && tlen >= 1u) { /* FrameLabel */
            size_t sl = 0;
            while (sl < tlen && pay[sl] != 0u) sl++;
            sp.labels.push_back({ cur_frame + 1u, std::string((const char *)pay, sl) });
        } else if (tag == 12u || tag == 26u || tag == 28u || tag == 70u) {
            SpriteCommand cmd;
            cmd.tag = tag;
            cmd.payload.assign(pay, pay + tlen);
            sp.commands.push_back(std::move(cmd));
        } else if (tag == 59u && tlen >= 2u) { /* DoInitAction: strip leading u16le spriteID */
            sp.do_init_actions.emplace_back(pay + 2u, pay + tlen);
        } else if (root_movie) {
            if (tag == 2u || tag == 22u || tag == 32u || tag == 83u) {
                parse_define_shape_tag(tag, pay, tlen, *root_movie);
            } else if (tag == 20u || tag == 36u) {
                parse_define_bits_lossless(tag, pay, tlen, *root_movie);
            } else if ((tag == 21u || tag == 35u) && tlen > 6u) {
                uint16_t cid = (uint16_t)pay[0] | (uint16_t)((uint16_t)pay[1] << 8);
                const uint8_t *jpg = pay + 2u;
                size_t jlen = tlen - 2u;
                if (tag == 35u && tlen > 6u) {
                    uint32_t aoff = (uint32_t)pay[2] | ((uint32_t)pay[3] << 8) |
                                    ((uint32_t)pay[4] << 16) | ((uint32_t)pay[5] << 24);
                    jpg = pay + 6u;
                    jlen = (aoff <= tlen - 6u) ? aoff : (tlen - 6u);
                }
                uint32_t w = 0, h = 0;
                std::vector<uint8_t> rgba;
                if (load_rgba_image_memory(jpg, jlen, w, h, rgba)) {
                    if (tag == 35u && 6u + jlen < tlen) {
                        std::vector<uint8_t> alpha;
                        if (decompress_zlib_stream(pay + 6u + jlen, tlen - 6u - jlen, alpha, (size_t)w * h)) {
                            for (size_t p = 0; p < (size_t)w * h; p++) rgba[p * 4u + 3u] = alpha[p];
                        }
                    }
                    ensure_dict_slot(*root_movie, cid);
                    DictEntry &e = root_movie->dict[cid];
                    e.kind = DF_SWF_DICT_IMAGE;
                    e.material_name = ".";
                    e.img_width = w;
                    e.img_height = h;
                    e.raw_rgba = std::move(rgba);
                }
            } else if (tag == 37u) {
                parse_define_edittext(pay, tlen, *root_movie);
            } else if ((tag == 48u || tag == 75u) && tlen >= 5u) {
                SwfBits fb{ pay, tlen, 0, 8 };
                uint16_t cid = fb.u16le();
                uint8_t fflags = fb.u8();
                (void)fb.u8(); /* langCode */
                uint8_t nlen = fb.u8();
                std::string fname;
                for (uint8_t k = 0; k < nlen; k++) {
                    uint8_t c = fb.u8();
                    if (c != 0u) fname.push_back((char)c);
                }
                ensure_dict_slot(*root_movie, cid);
                DictEntry &e = root_movie->dict[cid];
                e.kind = DF_SWF_DICT_FONT;
                e.font_name = fname;
                (void)fflags;
            } else if (tag == 39u && tlen >= 4u) { /* DefineSprite */
                uint16_t cid = (uint16_t)pay[0] | (uint16_t)((uint16_t)pay[1] << 8);
                uint16_t fcnt = (uint16_t)pay[2] | (uint16_t)((uint16_t)pay[3] << 8);
                ensure_dict_slot(*root_movie, cid);
                DictEntry &e = root_movie->dict[cid];
                e.kind = DF_SWF_DICT_SPRITE;
                parse_sprite_timeline(pay + 4u, tlen - 4u, fcnt, e.sprite, nullptr);
            }
        }
    }

    while (sp.frame_offsets.size() < (size_t)sp.frame_count + 1u) {
        sp.frame_offsets.push_back((uint32_t)sp.commands.size());
    }
    if (sp.frame_offsets.size() > (size_t)sp.frame_count + 1u) {
        sp.frame_count = (uint16_t)(sp.frame_offsets.size() - 1u);
    }
    sp.frame_offsets.back() = (uint32_t)sp.commands.size();
}

bool parse_raw_swf_bytes(const uint8_t *bytes, size_t len, const char *src_path,
                         Movie &out_movie, df_diag_list_t *diags)
{
    if (!bytes || len < 12u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_RAW_TRUNCATED", src_path, 0,
                    "Raw .swf file is shorter than 12 bytes.");
        return false;
    }
    if (std::memcmp(bytes, "ZWS", 3) == 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_ZWS_UNSUPPORTED", src_path, 0,
                    "DOOM 2016 idSWF::LoadSWF rejects LZMA-compressed ZWS SWF streams; use FWS or CWS.");
        return false;
    }
    bool is_cws = (std::memcmp(bytes, "CWS", 3) == 0);
    bool is_fws = (std::memcmp(bytes, "FWS", 3) == 0);
    if (!is_fws && !is_cws) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_RAW_BAD_MAGIC", src_path, 0,
                    "Expected FWS or CWS signature in raw .swf input.");
        return false;
    }
    uint8_t version = bytes[3];
    if (version >= 16u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_VERSION_TOO_HIGH", src_path, 0,
                    "DOOM 2016 idSWF::LoadSWF requires SWF version <= 15 (< 0x10).");
        return false;
    }
    uint32_t file_len = (uint32_t)bytes[4] | ((uint32_t)bytes[5] << 8) |
                        ((uint32_t)bytes[6] << 16) | ((uint32_t)bytes[7] << 24);
    if (file_len < 12u || file_len > (64u << 20)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_RAW_BAD_LENGTH", src_path, 0,
                    "Invalid uncompressed fileLength in SWF header.");
        return false;
    }

    std::vector<uint8_t> uncomp;
    const uint8_t *body = nullptr;
    size_t body_len = 0;
    if (is_cws) {
        std::vector<uint8_t> tail;
        if (!decompress_zlib_stream(bytes + 8u, len - 8u, tail, file_len - 8u)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_CWS_INFLATE_FAILED", src_path, 0,
                        "Could not decompress CWS zlib SWF stream.");
            return false;
        }
        uncomp = std::move(tail);
        body = uncomp.data();
        body_len = uncomp.size();
    } else {
        body = bytes + 8u;
        body_len = len - 8u;
    }

    SwfBits b{ body, body_len, 0, 8 };
    Rect stage = b.rect_px();
    uint16_t fps_le = b.u16le();
    uint16_t fcnt = b.u16le();

    out_movie = Movie{};
    out_movie.timestamp = 1u;
    out_movie.frame_width = std::max(1.0f, stage.x1 - stage.x0);
    out_movie.frame_height = std::max(1.0f, stage.y1 - stage.y0);
    out_movie.frame_rate = fps_le ? fps_le : 0x3C00u;
    out_movie.dict.resize(1u); /* slot 0 is always SWF_DICT_NULL */

    parse_sprite_timeline(body + b.pos, body_len - b.pos, fcnt, out_movie.main_sprite, &out_movie);
    return true;
}

} /* namespace df_swf */
