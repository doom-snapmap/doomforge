/* swf_bsw23.cpp -- Byte-exact DOOM 2016 BSW v23 (0x42535717) .bswf serializer,
 * binary reader, declarative .ui.json frontend, and lossless .ui.json decompiler.
 */
#include "swf_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace df_swf {

/* --------------------------------------------------------------------------
 * Mixed-Endian BSW v23 Binary Stream Writer & Reader (F-705 / R-007 Sec 2.3)
 * -------------------------------------------------------------------------- */

struct BswWriter {
    std::vector<uint8_t> buf;

    void u8(uint8_t v) { buf.push_back(v); }
    void u16be(uint16_t v) {
        buf.push_back((uint8_t)((v >> 8) & 0xFFu));
        buf.push_back((uint8_t)(v & 0xFFu));
    }
    void i16be(int16_t v) { u16be((uint16_t)v); }
    void u32be(uint32_t v) {
        buf.push_back((uint8_t)((v >> 24) & 0xFFu));
        buf.push_back((uint8_t)((v >> 16) & 0xFFu));
        buf.push_back((uint8_t)((v >> 8) & 0xFFu));
        buf.push_back((uint8_t)(v & 0xFFu));
    }
    void i32be(int32_t v) { u32be((uint32_t)v); }
    void u32le(uint32_t v) {
        buf.push_back((uint8_t)(v & 0xFFu));
        buf.push_back((uint8_t)((v >> 8) & 0xFFu));
        buf.push_back((uint8_t)((v >> 16) & 0xFFu));
        buf.push_back((uint8_t)((v >> 24) & 0xFFu));
    }
    void f32be(float v) {
        uint32_t u = 0;
        std::memcpy(&u, &v, sizeof(u));
        u32be(u);
    }
    /* Critical mixed-endian idFile::WriteString rule: u32le len + raw bytes (no NUL)! */
    void str_le(const std::string &s) {
        u32le((uint32_t)s.size());
        buf.insert(buf.end(), s.begin(), s.end());
    }
    void rgba(const Rgba &c) {
        u8(c.r); u8(c.g); u8(c.b); u8(c.a);
    }
    void vec2(const Vec2 &v) { f32be(v.x); f32be(v.y); }
    void rect(const Rect &r) { f32be(r.x0); f32be(r.y0); f32be(r.x1); f32be(r.y1); }
    void mat6(const Matrix &m) {
        f32be(m.xx); f32be(m.yy); f32be(m.xy); f32be(m.yx); f32be(m.tx); f32be(m.ty);
    }
    void bytes(const uint8_t *p, size_t n) {
        if (n) buf.insert(buf.end(), p, p + n);
    }
};

struct BswReader {
    const uint8_t *data = nullptr;
    size_t len = 0;
    size_t pos = 0;
    bool err = false;

    bool need(size_t n) {
        if (err || pos + n > len) { err = true; return false; }
        return true;
    }
    uint8_t u8() {
        if (!need(1u)) return 0u;
        return data[pos++];
    }
    uint16_t u16be() {
        if (!need(2u)) return 0u;
        uint16_t v = ((uint16_t)data[pos] << 8) | (uint16_t)data[pos + 1u];
        pos += 2u;
        return v;
    }
    int16_t i16be() { return (int16_t)u16be(); }
    uint32_t u32be() {
        if (!need(4u)) return 0u;
        uint32_t v = ((uint32_t)data[pos] << 24) | ((uint32_t)data[pos + 1u] << 16) |
                     ((uint32_t)data[pos + 2u] << 8) | (uint32_t)data[pos + 3u];
        pos += 4u;
        return v;
    }
    int32_t i32be() { return (int32_t)u32be(); }
    uint32_t u32le() {
        if (!need(4u)) return 0u;
        uint32_t v = (uint32_t)data[pos] | ((uint32_t)data[pos + 1u] << 8) |
                     ((uint32_t)data[pos + 2u] << 16) | ((uint32_t)data[pos + 3u] << 24);
        pos += 4u;
        return v;
    }
    float f32be() {
        uint32_t u = u32be();
        float f = 0.0f;
        std::memcpy(&f, &u, sizeof(f));
        return f;
    }
    std::string str_le() {
        uint32_t n = u32le();
        if (n > (16u << 20) || !need(n)) return std::string();
        std::string s((const char *)(data + pos), n);
        pos += n;
        return s;
    }
    Rgba rgba() {
        Rgba c;
        c.r = u8(); c.g = u8(); c.b = u8(); c.a = u8();
        return c;
    }
    Vec2 vec2() { Vec2 v; v.x = f32be(); v.y = f32be(); return v; }
    Rect rect() { Rect r; r.x0 = f32be(); r.y0 = f32be(); r.x1 = f32be(); r.y1 = f32be(); return r; }
    Matrix mat6() {
        Matrix m;
        m.xx = f32be(); m.yy = f32be(); m.xy = f32be(); m.yx = f32be(); m.tx = f32be(); m.ty = f32be();
        return m;
    }
};

static void write_sprite_v23(BswWriter &w, const Sprite &sp)
{
    uint16_t fcnt = std::max<uint16_t>(1u, sp.frame_count);
    w.u16be(fcnt);
    uint32_t ocnt = (uint32_t)fcnt + 1u;
    w.u32be(ocnt);
    if (sp.frame_offsets.size() == ocnt) {
        for (uint32_t off : sp.frame_offsets) w.u32be(off);
    } else {
        w.u32be(0u);
        for (uint32_t i = 1u; i < ocnt; i++) w.u32be((uint32_t)sp.commands.size());
    }
    w.u32be((uint32_t)sp.labels.size());
    for (const auto &lbl : sp.labels) {
        w.u32be(lbl.frame_num);
        w.str_le(lbl.label);
    }
    /* DOOM 2016 BSW v23 inline commands (no totalPayloadBytes blob!) */
    w.u32be((uint32_t)sp.commands.size());
    for (const auto &cmd : sp.commands) {
        w.u32be(cmd.tag);
        w.u32be((uint32_t)cmd.payload.size());
        w.bytes(cmd.payload.data(), cmd.payload.size());
    }
    w.u32be((uint32_t)sp.do_init_actions.size());
    for (const auto &bc : sp.do_init_actions) {
        w.u32be((uint32_t)bc.size());
        w.bytes(bc.data(), bc.size());
    }
}

static bool read_sprite_v23(BswReader &r, Sprite &sp)
{
    sp = Sprite{};
    sp.frame_count = r.u16be();
    uint32_t ocnt = r.u32be();
    if (r.err || sp.frame_count == 0u || ocnt != (uint32_t)sp.frame_count + 1u || ocnt > 65537u) return false;
    sp.frame_offsets.resize(ocnt);
    for (uint32_t i = 0; i < ocnt; i++) sp.frame_offsets[i] = r.u32be();

    uint32_t nlabels = r.u32be();
    if (r.err || nlabels > 65536u) return false;
    sp.labels.resize(nlabels);
    for (uint32_t i = 0; i < nlabels; i++) {
        sp.labels[i].frame_num = r.u32be();
        sp.labels[i].label = r.str_le();
    }

    uint32_t ncmds = r.u32be();
    if (r.err || ncmds > (1u << 20)) return false;
    sp.commands.resize(ncmds);
    for (uint32_t i = 0; i < ncmds; i++) {
        uint32_t tag = r.u32be();
        uint32_t plen = r.u32be();
        if (r.err || (tag != 12u && tag != 26u && tag != 28u && tag != 70u) || !r.need(plen)) return false;
        sp.commands[i].tag = tag;
        sp.commands[i].payload.assign(r.data + r.pos, r.data + r.pos + plen);
        r.pos += plen;
    }
    if (sp.frame_offsets.back() != ncmds) return false;

    uint32_t ninit = r.u32be();
    if (r.err || ninit > 65536u) return false;
    sp.do_init_actions.resize(ninit);
    for (uint32_t i = 0; i < ninit; i++) {
        uint32_t blen = r.u32be();
        if (r.err || !r.need(blen)) return false;
        sp.do_init_actions[i].assign(r.data + r.pos, r.data + r.pos + blen);
        r.pos += blen;
    }
    return !r.err;
}

bool serialize_bsw23(const Movie &movie, std::vector<uint8_t> &out_bytes, df_diag_list_t *diags)
{
    BswWriter w;
    /* 1. 26-byte DOOM 2016 BSW v23 Header */
    w.u32be(DF_BSW_MAGIC_V23); /* 0x42535717 ("BSW\x17") */
    w.u32be(movie.timestamp);
    w.f32be(movie.frame_width);
    w.f32be(movie.frame_height);
    w.u16be(movie.frame_rate);
    w.u32be(movie.pack_image_width);
    w.u32be(movie.pack_image_height);

    /* 2. Root mainsprite */
    write_sprite_v23(w, movie.main_sprite);

    /* 3. Dictionary Table (kinds 0..7) */
    w.u32be((uint32_t)movie.dict.size());
    for (const auto &e : movie.dict) {
        w.u32be(e.kind);
        if (e.kind == DF_SWF_DICT_NULL) {
            continue;
        } else if (e.kind == DF_SWF_DICT_IMAGE) {
            w.str_le(e.material_name);
            /* Interleaved X before Y: width, atlasOffsetX, height, atlasOffsetY */
            w.u32be(e.img_width);
            w.u32be(e.atlas_offset_x);
            w.u32be(e.img_height);
            w.u32be(e.atlas_offset_y);
            for (int c = 0; c < 4; c++) w.f32be(e.channel_scale[c]);
        } else if (e.kind == DF_SWF_DICT_SHAPE || e.kind == DF_SWF_DICT_MORPH) {
            w.rect(e.start_bounds);
            w.rect(e.kind == DF_SWF_DICT_MORPH ? e.end_bounds : e.start_bounds);
            w.u32be((uint32_t)e.fills.size());
            for (const auto &fd : e.fills) {
                w.u8(fd.style_type);
                w.u8(fd.sub_type);
                w.rgba(fd.start_color);
                w.rgba(fd.end_color);
                w.mat6(fd.start_matrix);
                w.mat6(fd.end_matrix);
                uint8_t ng = (uint8_t)std::min<size_t>(16u, fd.gradients.size());
                w.u8(ng);
                for (uint8_t g = 0; g < ng; g++) {
                    w.u8(fd.gradients[g].start_ratio);
                    w.u8(fd.gradients[g].end_ratio);
                    w.rgba(fd.gradients[g].start_color);
                    w.rgba(fd.gradients[g].end_color);
                }
                w.f32be(fd.focal_point);
                w.u16be(fd.bitmap_id);
                w.u32be((uint32_t)fd.start_verts.size());
                for (const auto &v : fd.start_verts) w.vec2(v);
                if (e.kind == DF_SWF_DICT_MORPH) {
                    w.u32be((uint32_t)fd.end_verts.size());
                    for (const auto &v : fd.end_verts) w.vec2(v);
                } else {
                    w.u32be(0u);
                }
                w.u32be((uint32_t)fd.indices.size());
                for (uint16_t idx : fd.indices) w.u16be(idx);
            }
            w.u32be((uint32_t)e.lines.size());
            for (const auto &ld : e.lines) {
                w.u16be(ld.start_width);
                w.u16be(ld.end_width);
                w.rgba(ld.start_color);
                w.rgba(ld.end_color);
                w.u32be((uint32_t)ld.start_verts.size());
                for (const auto &v : ld.start_verts) w.vec2(v);
                if (e.kind == DF_SWF_DICT_MORPH) {
                    w.u32be((uint32_t)ld.end_verts.size());
                    for (const auto &v : ld.end_verts) w.vec2(v);
                } else {
                    w.u32be(0u);
                }
                w.u32be((uint32_t)ld.indices.size());
                for (uint16_t idx : ld.indices) w.u16be(idx);
            }
        } else if (e.kind == DF_SWF_DICT_SPRITE) {
            write_sprite_v23(w, e.sprite);
        } else if (e.kind == DF_SWF_DICT_FONT) {
            w.str_le(e.font_name);
            w.i16be(e.ascent);
            w.i16be(e.descent);
            w.i16be(e.leading);
            w.u32be((uint32_t)e.font_glyphs.size());
            for (const auto &gl : e.font_glyphs) {
                w.u16be(gl.code);
                w.i16be(gl.advance);
                w.u32be((uint32_t)gl.verts.size());
                for (const auto &v : gl.verts) w.vec2(v);
                w.u32be((uint32_t)gl.indices.size());
                for (uint16_t idx : gl.indices) w.u16be(idx);
            }
        } else if (e.kind == DF_SWF_DICT_TEXT) {
            w.rect(e.text_bounds);
            w.mat6(e.text_matrix);
            w.u32be((uint32_t)e.text_records.size());
            for (const auto &tr : e.text_records) {
                w.u16be(tr.font_id);
                w.rgba(tr.color);
                w.i16be(tr.x_offset);
                w.i16be(tr.y_offset);
                w.u16be(tr.text_height);
                w.u16be(tr.first_glyph);
                w.u8(tr.num_glyphs);
            }
            w.u32be((uint32_t)e.text_glyphs.size());
            for (const auto &tg : e.text_glyphs) {
                w.u32be(tg.index);
                w.i32be(tg.advance);
            }
        } else if (e.kind == DF_SWF_DICT_EDITTEXT) {
            w.rect(e.edit_bounds);
            w.u32be(e.edit_flags);
            w.u16be(e.edit_font_id);
            w.u16be(e.edit_font_height);
            w.rgba(e.edit_color);
            w.u16be(e.edit_max_length);
            w.u32be(e.edit_align);
            w.u16be(e.edit_left_margin);
            w.u16be(e.edit_right_margin);
            w.u16be(e.edit_indent);
            w.u16be(e.edit_leading);
            w.str_le(e.edit_variable);
            w.str_le(e.edit_initial_text);
        } else {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BAD_DICT_KIND", "", 0,
                        "Unknown BSW v23 dictionary kind (expected 0..7).");
            return false;
        }
    }

    out_bytes = std::move(w.buf);
    return true;
}

bool parse_bsw23(const uint8_t *bytes, size_t len, Movie &out_movie,
                 df_bswf_info_t *out_info, df_diag_list_t *diags)
{
    if (!bytes || len < 30u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BSW_TRUNCATED", "", 0,
                    "BSW v23 .bswf stream is shorter than the 26-byte header.");
        return false;
    }
    BswReader r{ bytes, len, 0, false };
    uint32_t magic = r.u32be();
    if (magic != DF_BSW_MAGIC_V23) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BSW_BAD_MAGIC", "", 0,
                    "Expected DOOM 2016 BSW v23 magic 0x42535717 ('BSW\\x17').");
        return false;
    }

    out_movie = Movie{};
    out_movie.timestamp = r.u32be();
    out_movie.frame_width = r.f32be();
    out_movie.frame_height = r.f32be();
    out_movie.frame_rate = r.u16be();
    out_movie.pack_image_width = r.u32be();
    out_movie.pack_image_height = r.u32be();

    if (!read_sprite_v23(r, out_movie.main_sprite)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BSW_BAD_MAINSPRITE", "", 0,
                    "Malformed root mainsprite in BSW v23 stream.");
        return false;
    }

    uint32_t dcnt = r.u32be();
    if (r.err || dcnt > 65536u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BSW_BAD_DICT_COUNT", "", 0,
                    "Invalid dictionary count in BSW v23 stream.");
        return false;
    }

    df_bswf_info_t info{};
    info.magic = magic;
    info.timestamp = out_movie.timestamp;
    info.frame_width = out_movie.frame_width;
    info.frame_height = out_movie.frame_height;
    info.frame_rate_raw = out_movie.frame_rate;
    info.pack_image_width = out_movie.pack_image_width;
    info.pack_image_height = out_movie.pack_image_height;
    info.main_frame_count = out_movie.main_sprite.frame_count;
    info.main_label_count = (uint32_t)out_movie.main_sprite.labels.size();
    info.main_command_count = (uint32_t)out_movie.main_sprite.commands.size();
    info.main_init_action_count = (uint32_t)out_movie.main_sprite.do_init_actions.size();
    info.dict_count = dcnt;

    out_movie.dict.resize(dcnt);
    for (uint32_t i = 0; i < dcnt; i++) {
        DictEntry &e = out_movie.dict[i];
        e.kind = r.u32be();
        if (r.err) return false;

        if (e.kind == DF_SWF_DICT_NULL) {
            continue;
        } else if (e.kind == DF_SWF_DICT_IMAGE) {
            info.count_images++;
            e.material_name = r.str_le();
            e.img_width = r.u32be();
            e.atlas_offset_x = r.u32be();
            e.img_height = r.u32be();
            e.atlas_offset_y = r.u32be();
            for (int c = 0; c < 4; c++) e.channel_scale[c] = r.f32be();
        } else if (e.kind == DF_SWF_DICT_SHAPE || e.kind == DF_SWF_DICT_MORPH) {
            if (e.kind == DF_SWF_DICT_SHAPE) info.count_shapes++; else info.count_morphs++;
            e.start_bounds = r.rect();
            e.end_bounds = r.rect();
            uint32_t nf = r.u32be();
            if (r.err || nf > 65536u) return false;
            e.fills.resize(nf);
            for (uint32_t f = 0; f < nf; f++) {
                FillDraw &fd = e.fills[f];
                fd.style_type = r.u8();
                fd.sub_type = r.u8();
                fd.start_color = r.rgba();
                fd.end_color = r.rgba();
                fd.start_matrix = r.mat6();
                fd.end_matrix = r.mat6();
                uint8_t ng = r.u8();
                if (r.err || ng > 16u) return false;
                fd.gradients.resize(ng);
                for (uint8_t g = 0; g < ng; g++) {
                    fd.gradients[g].start_ratio = r.u8();
                    fd.gradients[g].end_ratio = r.u8();
                    fd.gradients[g].start_color = r.rgba();
                    fd.gradients[g].end_color = r.rgba();
                }
                fd.focal_point = r.f32be();
                fd.bitmap_id = r.u16be();
                uint32_t nsv = r.u32be();
                if (r.err || nsv > 65536u) return false;
                fd.start_verts.resize(nsv);
                for (uint32_t k = 0; k < nsv; k++) fd.start_verts[k] = r.vec2();
                uint32_t nev = r.u32be();
                if (r.err || nev > 65536u) return false;
                fd.end_verts.resize(nev);
                for (uint32_t k = 0; k < nev; k++) fd.end_verts[k] = r.vec2();
                uint32_t nidx = r.u32be();
                if (r.err || nidx > 262144u) return false;
                fd.indices.resize(nidx);
                for (uint32_t k = 0; k < nidx; k++) fd.indices[k] = r.u16be();
            }
            uint32_t nl = r.u32be();
            if (r.err || nl > 65536u) return false;
            e.lines.resize(nl);
            for (uint32_t l = 0; l < nl; l++) {
                LineDraw &ld = e.lines[l];
                ld.start_width = r.u16be();
                ld.end_width = r.u16be();
                ld.start_color = r.rgba();
                ld.end_color = r.rgba();
                uint32_t nsv = r.u32be();
                if (r.err || nsv > 65536u) return false;
                ld.start_verts.resize(nsv);
                for (uint32_t k = 0; k < nsv; k++) ld.start_verts[k] = r.vec2();
                uint32_t nev = r.u32be();
                if (r.err || nev > 65536u) return false;
                ld.end_verts.resize(nev);
                for (uint32_t k = 0; k < nev; k++) ld.end_verts[k] = r.vec2();
                uint32_t nidx = r.u32be();
                if (r.err || nidx > 262144u) return false;
                ld.indices.resize(nidx);
                for (uint32_t k = 0; k < nidx; k++) ld.indices[k] = r.u16be();
            }
        } else if (e.kind == DF_SWF_DICT_SPRITE) {
            info.count_sprites++;
            if (!read_sprite_v23(r, e.sprite)) return false;
        } else if (e.kind == DF_SWF_DICT_FONT) {
            info.count_fonts++;
            e.font_name = r.str_le();
            e.ascent = r.i16be();
            e.descent = r.i16be();
            e.leading = r.i16be();
            uint32_t ng = r.u32be();
            if (r.err || ng > 65536u) return false;
            e.font_glyphs.resize(ng);
            for (uint32_t g = 0; g < ng; g++) {
                e.font_glyphs[g].code = r.u16be();
                e.font_glyphs[g].advance = r.i16be();
                uint32_t nv = r.u32be();
                if (r.err || nv > 65536u) return false;
                e.font_glyphs[g].verts.resize(nv);
                for (uint32_t k = 0; k < nv; k++) e.font_glyphs[g].verts[k] = r.vec2();
                uint32_t ni = r.u32be();
                if (r.err || ni > 262144u) return false;
                e.font_glyphs[g].indices.resize(ni);
                for (uint32_t k = 0; k < ni; k++) e.font_glyphs[g].indices[k] = r.u16be();
            }
        } else if (e.kind == DF_SWF_DICT_TEXT) {
            info.count_texts++;
            e.text_bounds = r.rect();
            e.text_matrix = r.mat6();
            uint32_t ntr = r.u32be();
            if (r.err || ntr > 65536u) return false;
            e.text_records.resize(ntr);
            for (uint32_t k = 0; k < ntr; k++) {
                e.text_records[k].font_id = r.u16be();
                e.text_records[k].color = r.rgba();
                e.text_records[k].x_offset = r.i16be();
                e.text_records[k].y_offset = r.i16be();
                e.text_records[k].text_height = r.u16be();
                e.text_records[k].first_glyph = r.u16be();
                e.text_records[k].num_glyphs = r.u8();
            }
            uint32_t ntg = r.u32be();
            if (r.err || ntg > 262144u) return false;
            e.text_glyphs.resize(ntg);
            for (uint32_t k = 0; k < ntg; k++) {
                e.text_glyphs[k].index = r.u32be();
                e.text_glyphs[k].advance = r.i32be();
            }
        } else if (e.kind == DF_SWF_DICT_EDITTEXT) {
            info.count_edittexts++;
            e.edit_bounds = r.rect();
            e.edit_flags = r.u32be();
            e.edit_font_id = r.u16be();
            e.edit_font_height = r.u16be();
            e.edit_color = r.rgba();
            e.edit_max_length = r.u16be();
            e.edit_align = r.u32be();
            e.edit_left_margin = r.u16be();
            e.edit_right_margin = r.u16be();
            e.edit_indent = r.u16be();
            e.edit_leading = r.u16be();
            e.edit_variable = r.str_le();
            e.edit_initial_text = r.str_le();
        } else {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BSW_UNKNOWN_KIND", "", 0,
                        "Unknown dictionary kind in BSW v23 stream.");
            return false;
        }
        if (r.err) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BSW_DICT_TRUNCATED", "", 0,
                        "Truncated dictionary entry in BSW v23 stream.");
            return false;
        }
    }

    if (r.pos != len) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BSW_TRAILING", "", 0,
                    "Unexpected trailing bytes after BSW v23 dictionary.");
        return false;
    }
    if (out_info) *out_info = info;
    return true;
}

/* --------------------------------------------------------------------------
 * Declarative .ui.json <-> Movie Frontend & Lossless Decompiler
 * -------------------------------------------------------------------------- */

static std::string jstr(const mpj *v, const char *def_val = "")
{
    if (!v || v->type != MPJ_STR || !v->text) return std::string(def_val);
    return std::string(v->text, v->len);
}

static Rgba parse_rgba_json(const mpj *v, Rgba def_c = { 255, 255, 255, 255 })
{
    if (!v || v->type != MPJ_ARR || v->n < 3) return def_c;
    Rgba c;
    c.r = (uint8_t)std::clamp<int>((int)mpj_int(v->items[0]), 0, 255);
    c.g = (uint8_t)std::clamp<int>((int)mpj_int(v->items[1]), 0, 255);
    c.b = (uint8_t)std::clamp<int>((int)mpj_int(v->items[2]), 0, 255);
    c.a = (v->n >= 4) ? (uint8_t)std::clamp<int>((int)mpj_int(v->items[3]), 0, 255) : 255u;
    return c;
}

static Rect parse_rect_json(const mpj *v, Rect def_r = {})
{
    if (!v || v->type != MPJ_ARR || v->n != 4) return def_r;
    return Rect{
        (float)mpj_num(v->items[0]), (float)mpj_num(v->items[1]),
        (float)mpj_num(v->items[2]), (float)mpj_num(v->items[3])
    };
}

static Matrix parse_mat_json(const mpj *v)
{
    Matrix m;
    if (!v || v->type != MPJ_ARR || v->n != 6) return m;
    m.xx = (float)mpj_num(v->items[0]);
    m.yy = (float)mpj_num(v->items[1]);
    m.xy = (float)mpj_num(v->items[2]);
    m.yx = (float)mpj_num(v->items[3]);
    m.tx = (float)mpj_num(v->items[4]);
    m.ty = (float)mpj_num(v->items[5]);
    return m;
}

static void expand_bounds_verts(Rect &b, bool &inited, const std::vector<Vec2> &verts)
{
    for (const auto &v : verts) {
        if (!inited) {
            b = { v.x, v.y, v.x, v.y };
            inited = true;
        } else {
            if (v.x < b.x0) b.x0 = v.x;
            if (v.y < b.y0) b.y0 = v.y;
            if (v.x > b.x1) b.x1 = v.x;
            if (v.y > b.y1) b.y1 = v.y;
        }
    }
}

static bool parse_sprite_json(const mpj *sp_obj, Sprite &sp, const char *src_path, df_diag_list_t *diags)
{
    sp = Sprite{};
    if (!sp_obj || sp_obj->type != MPJ_OBJ) {
        sp.frame_count = 1u;
        sp.frame_offsets = { 0u, 0u };
        return true;
    }
    const mpj *fc = mpj_get(sp_obj, "frame_count");
    sp.frame_count = (fc && mpj_is_num(fc) && mpj_int(fc) >= 1) ? (uint16_t)mpj_int(fc) : 1u;

    const mpj *lbls = mpj_get(sp_obj, "frame_labels");
    if (lbls && lbls->type == MPJ_ARR) {
        for (int i = 0; i < lbls->n; i++) {
            const mpj *l = lbls->items[i];
            if (!l || l->type != MPJ_OBJ) continue;
            uint32_t fn = (uint32_t)std::max<long long>(1, mpj_int(mpj_get(l, "frame")));
            sp.labels.push_back({ fn, jstr(mpj_get(l, "label")) });
        }
    }

    const mpj *frames_arr = mpj_get(sp_obj, "frames");
    const mpj *cmds_arr = mpj_get(sp_obj, "commands");
    if (frames_arr && frames_arr->type == MPJ_ARR && frames_arr->n > 0) {
        sp.frame_count = (uint16_t)frames_arr->n;
        sp.frame_offsets.push_back(0u);
        for (int f = 0; f < frames_arr->n; f++) {
            const mpj *fo = frames_arr->items[f];
            if (fo && fo->type == MPJ_OBJ) {
                const mpj *fl = mpj_get(fo, "label");
                if (fl && fl->type == MPJ_STR && fl->len > 0) {
                    sp.labels.push_back({ (uint32_t)(f + 1), jstr(fl) });
                }
                const mpj *fcmds = mpj_get(fo, "commands");
                if (fcmds && fcmds->type == MPJ_ARR) {
                    for (int c = 0; c < fcmds->n; c++) {
                        SpriteCommand cmd;
                        if (!encode_command_from_json(fcmds->items[c], cmd, src_path, diags)) return false;
                        sp.commands.push_back(std::move(cmd));
                    }
                }
            }
            sp.frame_offsets.push_back((uint32_t)sp.commands.size());
        }
    } else {
        if (cmds_arr && cmds_arr->type == MPJ_ARR) {
            for (int c = 0; c < cmds_arr->n; c++) {
                SpriteCommand cmd;
                if (!encode_command_from_json(cmds_arr->items[c], cmd, src_path, diags)) return false;
                sp.commands.push_back(std::move(cmd));
            }
        }
        const mpj *offs = mpj_get(sp_obj, "frame_offsets");
        if (offs && offs->type == MPJ_ARR && offs->n == (int)sp.frame_count + 1) {
            for (int i = 0; i < offs->n; i++) sp.frame_offsets.push_back((uint32_t)mpj_int(offs->items[i]));
        } else {
            sp.frame_offsets.push_back(0u);
            for (uint16_t i = 0; i < sp.frame_count; i++) {
                sp.frame_offsets.push_back((uint32_t)sp.commands.size());
            }
        }
    }

    const mpj *inits = mpj_get(sp_obj, "do_init_actions");
    if (inits && inits->type == MPJ_ARR) {
        for (int i = 0; i < inits->n; i++) {
            std::vector<uint8_t> bc;
            if (!assemble_as2_json(inits->items[i], bc, src_path, diags)) return false;
            sp.do_init_actions.push_back(std::move(bc));
        }
    }
    return true;
}

static std::string resolve_sibling_path(const char *base_file, const std::string &rel)
{
    if (rel.size() >= 2u && (rel[1] == ':' || rel[0] == '\\' || rel[0] == '/')) return rel;
    std::string b(base_file ? base_file : "");
    size_t slash = b.find_last_of("\\/");
    if (slash == std::string::npos) return rel;
    return b.substr(0, slash + 1u) + rel;
}

static bool parse_ui_json_to_movie(const mpj *root, const char *src_path, Movie &movie, df_diag_list_t *diags)
{
    if (!root || root->type != MPJ_OBJ) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_JSON_NOT_OBJ", src_path, 0,
                    "Root of .ui.json must be a JSON object.");
        return false;
    }
    movie = Movie{};
    if (const mpj *ts = mpj_get(root, "timestamp"); ts && mpj_is_num(ts)) movie.timestamp = (uint32_t)mpj_int(ts);
    if (const mpj *fw = mpj_get(root, "frame_width"); fw && mpj_is_num(fw)) movie.frame_width = (float)mpj_num(fw);
    if (const mpj *fh = mpj_get(root, "frame_height"); fh && mpj_is_num(fh)) movie.frame_height = (float)mpj_num(fh);
    if (const mpj *fr_raw = mpj_get(root, "frame_rate_raw"); fr_raw && mpj_is_num(fr_raw)) {
        movie.frame_rate = (uint16_t)mpj_int(fr_raw);
    } else if (const mpj *fr = mpj_get(root, "frame_rate"); fr && mpj_is_num(fr)) {
        movie.frame_rate = (uint16_t)std::clamp<long long>((long long)std::llround(mpj_num(fr) * 256.0), 1, 65535);
    }
    if (const mpj *pw = mpj_get(root, "pack_image_width"); pw && mpj_is_num(pw)) {
        movie.pack_image_width = (uint32_t)mpj_int(pw);
    }
    if (const mpj *ph = mpj_get(root, "pack_image_height"); ph && mpj_is_num(ph)) {
        movie.pack_image_height = (uint32_t)mpj_int(ph);
    }
    movie.dict.resize(1u); /* slot 0 = SWF_DICT_NULL */

    auto slot_of = [&](const mpj *item, uint16_t &out_id) -> bool {
        const mpj *id_v = mpj_get(item, "id");
        if (!id_v || !mpj_is_num(id_v) || mpj_int(id_v) < 1 || mpj_int(id_v) > 65534) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_JSON_BAD_ID", src_path, 0,
                        "Dictionary character entry requires integer 'id' in 1..65534.");
            return false;
        }
        out_id = (uint16_t)mpj_int(id_v);
        if ((size_t)out_id >= movie.dict.size()) movie.dict.resize((size_t)out_id + 1u);
        return true;
    };

    /* 1. Images / Bitmaps (kind = 1) */
    const mpj *imgs = mpj_get(root, "images");
    if (!imgs) imgs = mpj_get(root, "bitmaps");
    if (imgs && imgs->type == MPJ_ARR) {
        for (int i = 0; i < imgs->n; i++) {
            const mpj *im = imgs->items[i];
            if (!im || im->type != MPJ_OBJ) continue;
            uint16_t cid = 0;
            if (!slot_of(im, cid)) return false;
            DictEntry &e = movie.dict[cid];
            e.kind = DF_SWF_DICT_IMAGE;
            e.material_name = jstr(mpj_get(im, "material"), ".");
            if (const mpj *w = mpj_get(im, "width"); w && mpj_is_num(w)) e.img_width = (uint32_t)mpj_int(w);
            if (const mpj *h = mpj_get(im, "height"); h && mpj_is_num(h)) e.img_height = (uint32_t)mpj_int(h);
            if (const mpj *ox = mpj_get(im, "atlas_offset_x"); ox && mpj_is_num(ox)) e.atlas_offset_x = (uint32_t)mpj_int(ox);
            if (const mpj *oy = mpj_get(im, "atlas_offset_y"); oy && mpj_is_num(oy)) e.atlas_offset_y = (uint32_t)mpj_int(oy);
            if (const mpj *cs = mpj_get(im, "channel_scale"); cs && cs->type == MPJ_ARR && cs->n == 4) {
                for (int c = 0; c < 4; c++) e.channel_scale[c] = (float)mpj_num(cs->items[c]);
            }
            if (const mpj *path_v = mpj_get(im, "path"); path_v && path_v->type == MPJ_STR && path_v->len > 0) {
                std::string full = resolve_sibling_path(src_path, jstr(path_v));
                if (!load_rgba_image_file(full.c_str(), e.img_width, e.img_height, e.raw_rgba)) {
                    df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_IMAGE_LOAD_FAILED", full.c_str(), 0,
                                "Could not decode image referenced by .ui.json.");
                    return false;
                }
            } else if (const mpj *solid = mpj_get(im, "solid_rgba"); solid && solid->type == MPJ_ARR) {
                if (e.img_width == 0u) e.img_width = 8u;
                if (e.img_height == 0u) e.img_height = 8u;
                Rgba c = parse_rgba_json(solid);
                e.raw_rgba.resize((size_t)e.img_width * (size_t)e.img_height * 4u);
                for (size_t p = 0; p < (size_t)e.img_width * (size_t)e.img_height; p++) {
                    e.raw_rgba[p * 4u + 0u] = c.r;
                    e.raw_rgba[p * 4u + 1u] = c.g;
                    e.raw_rgba[p * 4u + 2u] = c.b;
                    e.raw_rgba[p * 4u + 3u] = c.a;
                }
            } else if (const mpj *px_arr = mpj_get(im, "pixels_rgba"); px_arr && px_arr->type == MPJ_ARR) {
                if (e.img_width == 0u || e.img_height == 0u ||
                    (size_t)px_arr->n != (size_t)e.img_width * (size_t)e.img_height * 4u) {
                    df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_IMAGE_PIXELS_SIZE", src_path, 0,
                                "pixels_rgba length must equal width * height * 4.");
                    return false;
                }
                e.raw_rgba.resize((size_t)px_arr->n);
                for (int p = 0; p < px_arr->n; p++) {
                    e.raw_rgba[(size_t)p] = (uint8_t)std::clamp<int>((int)mpj_int(px_arr->items[p]), 0, 255);
                }
            }
        }
    }

    /* 2. Fonts (kind = 5) */
    if (const mpj *fonts = mpj_get(root, "fonts"); fonts && fonts->type == MPJ_ARR) {
        for (int i = 0; i < fonts->n; i++) {
            const mpj *fn = fonts->items[i];
            if (!fn || fn->type != MPJ_OBJ) continue;
            uint16_t cid = 0;
            if (!slot_of(fn, cid)) return false;
            DictEntry &e = movie.dict[cid];
            e.kind = DF_SWF_DICT_FONT;
            e.font_name = jstr(mpj_get(fn, "name"), "Eurostileconreg");
            e.ascent = (int16_t)mpj_int(mpj_get(fn, "ascent"));
            e.descent = (int16_t)mpj_int(mpj_get(fn, "descent"));
            e.leading = (int16_t)mpj_int(mpj_get(fn, "leading"));
            if (const mpj *gls = mpj_get(fn, "glyphs"); gls && gls->type == MPJ_ARR) {
                for (int g = 0; g < gls->n; g++) {
                    const mpj *go = gls->items[g];
                    if (!go || go->type != MPJ_OBJ) continue;
                    FontGlyph fg;
                    fg.code = (uint16_t)mpj_int(mpj_get(go, "code"));
                    fg.advance = (int16_t)mpj_int(mpj_get(go, "advance"));
                    if (const mpj *vs = mpj_get(go, "verts"); vs && vs->type == MPJ_ARR) {
                        for (int k = 0; k < vs->n; k++) {
                            const mpj *pt = vs->items[k];
                            if (pt && pt->type == MPJ_ARR && pt->n >= 2) {
                                fg.verts.push_back({ (float)mpj_num(pt->items[0]), (float)mpj_num(pt->items[1]) });
                            }
                        }
                    }
                    if (const mpj *ix = mpj_get(go, "indices"); ix && ix->type == MPJ_ARR) {
                        for (int k = 0; k < ix->n; k++) fg.indices.push_back((uint16_t)mpj_int(ix->items[k]));
                    }
                    e.font_glyphs.push_back(std::move(fg));
                }
            }
        }
    }

    /* 3. Shapes & Morphs (kind = 2 / 3) */
    if (const mpj *shapes = mpj_get(root, "shapes"); shapes && shapes->type == MPJ_ARR) {
        for (int i = 0; i < shapes->n; i++) {
            const mpj *sh = shapes->items[i];
            if (!sh || sh->type != MPJ_OBJ) continue;
            uint16_t cid = 0;
            if (!slot_of(sh, cid)) return false;
            DictEntry &e = movie.dict[cid];
            const mpj *morph_v = mpj_get(sh, "morph");
            e.kind = (morph_v && morph_v->type == MPJ_BOOL && morph_v->b) ? DF_SWF_DICT_MORPH : DF_SWF_DICT_SHAPE;

            bool b_inited = false;
            Rect auto_b{};

            /* High-level rects */
            if (const mpj *rects = mpj_get(sh, "rects"); rects && rects->type == MPJ_ARR) {
                for (int r = 0; r < rects->n; r++) {
                    const mpj *ro = rects->items[r];
                    if (!ro || ro->type != MPJ_OBJ) continue;
                    float x = (float)mpj_num(mpj_get(ro, "x"));
                    float y = (float)mpj_num(mpj_get(ro, "y"));
                    float w = (float)mpj_num(mpj_get(ro, "w"));
                    float h = (float)mpj_num(mpj_get(ro, "h"));
                    FillDraw fd;
                    fd.style_type = 0u;
                    fd.start_color = parse_rgba_json(mpj_get(ro, "color"));
                    fd.end_color = fd.start_color;
                    fd.start_verts = { { x, y }, { x + w, y }, { x + w, y + h }, { x, y + h } };
                    fd.indices = { 0u, 2u, 1u, 0u, 3u, 2u };
                    expand_bounds_verts(auto_b, b_inited, fd.start_verts);
                    e.fills.push_back(std::move(fd));
                }
            }

            /* High-level bitmap_quads */
            if (const mpj *bqs = mpj_get(sh, "bitmap_quads"); bqs && bqs->type == MPJ_ARR) {
                for (int q = 0; q < bqs->n; q++) {
                    const mpj *qo = bqs->items[q];
                    if (!qo || qo->type != MPJ_OBJ) continue;
                    float x = (float)mpj_num(mpj_get(qo, "x"));
                    float y = (float)mpj_num(mpj_get(qo, "y"));
                    float w = (float)mpj_num(mpj_get(qo, "w"));
                    float h = (float)mpj_num(mpj_get(qo, "h"));
                    uint16_t bid = (uint16_t)mpj_int(mpj_get(qo, "bitmap_id"));
                    const mpj *rep = mpj_get(qo, "repeat");
                    FillDraw fd;
                    fd.style_type = 4u;
                    fd.sub_type = (rep && rep->type == MPJ_BOOL && rep->b) ? 0u : 1u; /* 1 = clipped smoothed */
                    fd.bitmap_id = bid;
                    fd.start_color = parse_rgba_json(mpj_get(qo, "color"));
                    fd.end_color = fd.start_color;
                    float iw = (bid < movie.dict.size() && movie.dict[bid].img_width > 0)
                             ? (float)movie.dict[bid].img_width : std::max(1.0f, w);
                    float ih = (bid < movie.dict.size() && movie.dict[bid].img_height > 0)
                             ? (float)movie.dict[bid].img_height : std::max(1.0f, h);
                    fd.start_matrix.xx = w / iw;
                    fd.start_matrix.yy = h / ih;
                    fd.start_matrix.tx = x;
                    fd.start_matrix.ty = y;
                    fd.end_matrix = fd.start_matrix;
                    fd.start_verts = { { x, y }, { x + w, y }, { x + w, y + h }, { x, y + h } };
                    fd.indices = { 0u, 2u, 1u, 0u, 3u, 2u };
                    expand_bounds_verts(auto_b, b_inited, fd.start_verts);
                    e.fills.push_back(std::move(fd));
                }
            }

            /* High-level arbitrary simple polygons (ear-clipped) */
            if (const mpj *polys = mpj_get(sh, "polygons"); polys && polys->type == MPJ_ARR) {
                for (int p = 0; p < polys->n; p++) {
                    const mpj *po = polys->items[p];
                    if (!po || po->type != MPJ_OBJ) continue;
                    const mpj *pts = mpj_get(po, "points");
                    if (!pts || pts->type != MPJ_ARR || pts->n < 3) continue;
                    std::vector<Vec2> ring;
                    for (int k = 0; k < pts->n; k++) {
                        const mpj *pt = pts->items[k];
                        if (pt && pt->type == MPJ_ARR && pt->n >= 2) {
                            ring.push_back({ (float)mpj_num(pt->items[0]), (float)mpj_num(pt->items[1]) });
                        }
                    }
                    FillDraw fd;
                    fd.style_type = 0u;
                    fd.start_color = parse_rgba_json(mpj_get(po, "color"));
                    fd.end_color = fd.start_color;
                    triangulate_polygon(ring, fd.start_verts, fd.indices);
                    if (!fd.indices.empty()) {
                        expand_bounds_verts(auto_b, b_inited, fd.start_verts);
                        e.fills.push_back(std::move(fd));
                    }
                }
            }

            /* Lossless low-level fills & lines */
            if (const mpj *fills = mpj_get(sh, "fills"); fills && fills->type == MPJ_ARR) {
                for (int f = 0; f < fills->n; f++) {
                    const mpj *fo = fills->items[f];
                    if (!fo || fo->type != MPJ_OBJ) continue;
                    FillDraw fd;
                    fd.style_type = (uint8_t)mpj_int(mpj_get(fo, "style_type"));
                    fd.sub_type = (uint8_t)mpj_int(mpj_get(fo, "sub_type"));
                    fd.start_color = parse_rgba_json(mpj_get(fo, "start_color"));
                    fd.end_color = parse_rgba_json(mpj_get(fo, "end_color"), fd.start_color);
                    fd.start_matrix = parse_mat_json(mpj_get(fo, "start_matrix"));
                    fd.end_matrix = parse_mat_json(mpj_get(fo, "end_matrix"));
                    fd.focal_point = (float)mpj_num(mpj_get(fo, "focal_point"));
                    if (const mpj *bid = mpj_get(fo, "bitmap_id"); bid && mpj_is_num(bid)) {
                        fd.bitmap_id = (uint16_t)mpj_int(bid);
                    }
                    if (const mpj *grs = mpj_get(fo, "gradients"); grs && grs->type == MPJ_ARR) {
                        for (int g = 0; g < grs->n; g++) {
                            const mpj *go = grs->items[g];
                            if (!go || go->type != MPJ_OBJ) continue;
                            GradRecord gr;
                            gr.start_ratio = (uint8_t)mpj_int(mpj_get(go, "start_ratio"));
                            gr.end_ratio = (uint8_t)mpj_int(mpj_get(go, "end_ratio"));
                            gr.start_color = parse_rgba_json(mpj_get(go, "start_color"));
                            gr.end_color = parse_rgba_json(mpj_get(go, "end_color"), gr.start_color);
                            fd.gradients.push_back(gr);
                        }
                    }
                    if (const mpj *sv = mpj_get(fo, "start_verts"); sv && sv->type == MPJ_ARR) {
                        for (int k = 0; k < sv->n; k++) {
                            const mpj *pt = sv->items[k];
                            if (pt && pt->type == MPJ_ARR && pt->n >= 2) {
                                fd.start_verts.push_back({ (float)mpj_num(pt->items[0]), (float)mpj_num(pt->items[1]) });
                            }
                        }
                    }
                    if (const mpj *ev = mpj_get(fo, "end_verts"); ev && ev->type == MPJ_ARR) {
                        for (int k = 0; k < ev->n; k++) {
                            const mpj *pt = ev->items[k];
                            if (pt && pt->type == MPJ_ARR && pt->n >= 2) {
                                fd.end_verts.push_back({ (float)mpj_num(pt->items[0]), (float)mpj_num(pt->items[1]) });
                            }
                        }
                    }
                    if (const mpj *ix = mpj_get(fo, "indices"); ix && ix->type == MPJ_ARR) {
                        for (int k = 0; k < ix->n; k++) fd.indices.push_back((uint16_t)mpj_int(ix->items[k]));
                    }
                    expand_bounds_verts(auto_b, b_inited, fd.start_verts);
                    e.fills.push_back(std::move(fd));
                }
            }

            if (const mpj *lines = mpj_get(sh, "lines"); lines && lines->type == MPJ_ARR) {
                for (int l = 0; l < lines->n; l++) {
                    const mpj *lo = lines->items[l];
                    if (!lo || lo->type != MPJ_OBJ) continue;
                    LineDraw ld;
                    ld.start_width = (uint16_t)mpj_int(mpj_get(lo, "start_width"));
                    ld.end_width = (uint16_t)mpj_int(mpj_get(lo, "end_width"));
                    ld.start_color = parse_rgba_json(mpj_get(lo, "start_color"));
                    ld.end_color = parse_rgba_json(mpj_get(lo, "end_color"), ld.start_color);
                    if (const mpj *sv = mpj_get(lo, "start_verts"); sv && sv->type == MPJ_ARR) {
                        for (int k = 0; k < sv->n; k++) {
                            const mpj *pt = sv->items[k];
                            if (pt && pt->type == MPJ_ARR && pt->n >= 2) {
                                ld.start_verts.push_back({ (float)mpj_num(pt->items[0]), (float)mpj_num(pt->items[1]) });
                            }
                        }
                    }
                    if (const mpj *ev = mpj_get(lo, "end_verts"); ev && ev->type == MPJ_ARR) {
                        for (int k = 0; k < ev->n; k++) {
                            const mpj *pt = ev->items[k];
                            if (pt && pt->type == MPJ_ARR && pt->n >= 2) {
                                ld.end_verts.push_back({ (float)mpj_num(pt->items[0]), (float)mpj_num(pt->items[1]) });
                            }
                        }
                    }
                    if (const mpj *ix = mpj_get(lo, "indices"); ix && ix->type == MPJ_ARR) {
                        for (int k = 0; k < ix->n; k++) ld.indices.push_back((uint16_t)mpj_int(ix->items[k]));
                    }
                    expand_bounds_verts(auto_b, b_inited, ld.start_verts);
                    e.lines.push_back(std::move(ld));
                }
            }

            const mpj *sb_v = mpj_get(sh, "start_bounds");
            if (!sb_v) sb_v = mpj_get(sh, "bounds");
            e.start_bounds = sb_v ? parse_rect_json(sb_v, auto_b) : auto_b;
            const mpj *eb_v = mpj_get(sh, "end_bounds");
            e.end_bounds = eb_v ? parse_rect_json(eb_v, e.start_bounds) : e.start_bounds;
        }
    }

    /* 4. Static Texts (kind = 6) */
    if (const mpj *texts = mpj_get(root, "texts"); texts && texts->type == MPJ_ARR) {
        for (int i = 0; i < texts->n; i++) {
            const mpj *tx = texts->items[i];
            if (!tx || tx->type != MPJ_OBJ) continue;
            uint16_t cid = 0;
            if (!slot_of(tx, cid)) return false;
            DictEntry &e = movie.dict[cid];
            e.kind = DF_SWF_DICT_TEXT;
            e.text_bounds = parse_rect_json(mpj_get(tx, "bounds"));
            e.text_matrix = parse_mat_json(mpj_get(tx, "matrix"));
            if (const mpj *recs = mpj_get(tx, "records"); recs && recs->type == MPJ_ARR) {
                for (int r = 0; r < recs->n; r++) {
                    const mpj *ro = recs->items[r];
                    if (!ro || ro->type != MPJ_OBJ) continue;
                    TextRecord tr;
                    tr.font_id = (uint16_t)mpj_int(mpj_get(ro, "font_id"));
                    tr.color = parse_rgba_json(mpj_get(ro, "color"));
                    tr.x_offset = (int16_t)mpj_int(mpj_get(ro, "x_offset"));
                    tr.y_offset = (int16_t)mpj_int(mpj_get(ro, "y_offset"));
                    tr.text_height = (uint16_t)mpj_int(mpj_get(ro, "text_height"));
                    tr.first_glyph = (uint16_t)mpj_int(mpj_get(ro, "first_glyph"));
                    tr.num_glyphs = (uint8_t)mpj_int(mpj_get(ro, "num_glyphs"));
                    e.text_records.push_back(tr);
                }
            }
            if (const mpj *gls = mpj_get(tx, "glyphs"); gls && gls->type == MPJ_ARR) {
                for (int g = 0; g < gls->n; g++) {
                    const mpj *go = gls->items[g];
                    if (!go || go->type != MPJ_OBJ) continue;
                    e.text_glyphs.push_back({
                        (uint32_t)mpj_int(mpj_get(go, "index")),
                        (int32_t)mpj_int(mpj_get(go, "advance"))
                    });
                }
            }
        }
    }

    /* 5. Dynamic EditText Fields (kind = 7) */
    if (const mpj *ets = mpj_get(root, "edit_texts"); ets && ets->type == MPJ_ARR) {
        for (int i = 0; i < ets->n; i++) {
            const mpj *et = ets->items[i];
            if (!et || et->type != MPJ_OBJ) continue;
            uint16_t cid = 0;
            if (!slot_of(et, cid)) return false;
            DictEntry &e = movie.dict[cid];
            e.kind = DF_SWF_DICT_EDITTEXT;
            e.edit_bounds = parse_rect_json(mpj_get(et, "bounds"), { 0, 0, 320, 40 });
            if (const mpj *fl = mpj_get(et, "flags"); fl && mpj_is_num(fl)) {
                e.edit_flags = (uint32_t)mpj_int(fl);
            } else {
                auto bflag = [&](const char *k, uint32_t bit) {
                    const mpj *bv = mpj_get(et, k);
                    if (bv && bv->type == MPJ_BOOL && bv->b) e.edit_flags |= bit;
                };
                bflag("word_wrap", 0x01u);
                bflag("multiline", 0x02u);
                bflag("password", 0x04u);
                bflag("readonly", 0x08u);
                bflag("autosize", 0x10u);
                bflag("border", 0x20u);
            }
            e.edit_font_id = (uint16_t)mpj_int(mpj_get(et, "font_id"));
            const mpj *fh = mpj_get(et, "font_height");
            e.edit_font_height = (fh && mpj_is_num(fh)) ? (uint16_t)mpj_int(fh) : 480u;
            e.edit_color = parse_rgba_json(mpj_get(et, "color"));
            const mpj *ml = mpj_get(et, "max_length");
            e.edit_max_length = (ml && mpj_is_num(ml)) ? (uint16_t)mpj_int(ml) : 0xFFFFu;
            const mpj *al = mpj_get(et, "align");
            if (al && mpj_is_num(al)) e.edit_align = (uint32_t)mpj_int(al);
            else if (al && al->type == MPJ_STR) {
                std::string as = jstr(al);
                if (as == "right") e.edit_align = 1u;
                else if (as == "center") e.edit_align = 2u;
                else if (as == "justify") e.edit_align = 3u;
            }
            e.edit_left_margin = (uint16_t)mpj_int(mpj_get(et, "left_margin"));
            e.edit_right_margin = (uint16_t)mpj_int(mpj_get(et, "right_margin"));
            e.edit_indent = (uint16_t)mpj_int(mpj_get(et, "indent"));
            e.edit_leading = (uint16_t)mpj_int(mpj_get(et, "leading"));
            e.edit_variable = jstr(mpj_get(et, "variable"));
            e.edit_initial_text = jstr(mpj_get(et, "initial_text"));
        }
    }

    /* 6. Nested Sprites (kind = 4) */
    if (const mpj *sps = mpj_get(root, "sprites"); sps && sps->type == MPJ_ARR) {
        for (int i = 0; i < sps->n; i++) {
            const mpj *sp = sps->items[i];
            if (!sp || sp->type != MPJ_OBJ) continue;
            uint16_t cid = 0;
            if (!slot_of(sp, cid)) return false;
            DictEntry &e = movie.dict[cid];
            e.kind = DF_SWF_DICT_SPRITE;
            if (!parse_sprite_json(sp, e.sprite, src_path, diags)) return false;
        }
    }

    if (const mpj *dc_v = mpj_get(root, "dict_count"); dc_v && mpj_is_num(dc_v)) {
        size_t want = (size_t)std::max<long long>(0, mpj_int(dc_v));
        if (want > movie.dict.size() && want <= 65536u) movie.dict.resize(want);
    }

    /* 7. Root main_sprite */
    if (!parse_sprite_json(mpj_get(root, "main_sprite"), movie.main_sprite, src_path, diags)) {
        return false;
    }
    return true;
}

/* Serialize Movie DOM back to lossless .ui.json via mp_json. */
static mpj *jstr_make(const std::string &s)
{
    std::string esc;
    esc.reserve(s.size() + 8u);
    for (unsigned char c : s) {
        if (c == '"') esc += "\\\"";
        else if (c == '\\') esc += "\\\\";
        else if (c == '\n') esc += "\\n";
        else if (c == '\r') esc += "\\r";
        else if (c == '\t') esc += "\\t";
        else if (c < 0x20u) {
            char buf[8];
            std::snprintf(buf, sizeof(buf), "\\u%04x", (unsigned)c);
            esc += buf;
        } else esc.push_back((char)c);
    }
    return mpj_new_str(esc.c_str());
}

static mpj *rgba_to_json(const Rgba &c)
{
    mpj *a = mpj_new(MPJ_ARR);
    mpj_push(a, mpj_new_int(c.r));
    mpj_push(a, mpj_new_int(c.g));
    mpj_push(a, mpj_new_int(c.b));
    mpj_push(a, mpj_new_int(c.a));
    return a;
}

static mpj *rect_to_json(const Rect &r)
{
    mpj *a = mpj_new(MPJ_ARR);
    mpj_push(a, mpj_new_float(r.x0));
    mpj_push(a, mpj_new_float(r.y0));
    mpj_push(a, mpj_new_float(r.x1));
    mpj_push(a, mpj_new_float(r.y1));
    return a;
}

static mpj *mat_to_json(const Matrix &m)
{
    mpj *a = mpj_new(MPJ_ARR);
    mpj_push(a, mpj_new_float(m.xx));
    mpj_push(a, mpj_new_float(m.yy));
    mpj_push(a, mpj_new_float(m.xy));
    mpj_push(a, mpj_new_float(m.yx));
    mpj_push(a, mpj_new_float(m.tx));
    mpj_push(a, mpj_new_float(m.ty));
    return a;
}

static mpj *verts_to_json(const std::vector<Vec2> &vs)
{
    mpj *a = mpj_new(MPJ_ARR);
    for (const auto &v : vs) {
        mpj *p = mpj_new(MPJ_ARR);
        mpj_push(p, mpj_new_float(v.x));
        mpj_push(p, mpj_new_float(v.y));
        mpj_push(a, p);
    }
    return a;
}

static mpj *u16_vec_to_json(const std::vector<uint16_t> &ix)
{
    mpj *a = mpj_new(MPJ_ARR);
    for (uint16_t v : ix) mpj_push(a, mpj_new_int(v));
    return a;
}

static mpj *sprite_to_json(const Sprite &sp)
{
    mpj *o = mpj_new(MPJ_OBJ);
    mpj_set(o, "frame_count", mpj_new_int(sp.frame_count));
    mpj *offs = mpj_new(MPJ_ARR);
    for (uint32_t off : sp.frame_offsets) mpj_push(offs, mpj_new_int(off));
    mpj_set(o, "frame_offsets", offs);

    mpj *lbls = mpj_new(MPJ_ARR);
    for (const auto &l : sp.labels) {
        mpj *lo = mpj_new(MPJ_OBJ);
        mpj_set(lo, "frame", mpj_new_int(l.frame_num));
        mpj_set(lo, "label", jstr_make(l.label));
        mpj_push(lbls, lo);
    }
    mpj_set(o, "frame_labels", lbls);

    mpj *cmds = mpj_new(MPJ_ARR);
    for (const auto &c : sp.commands) mpj_push(cmds, decode_command_to_json(c));
    mpj_set(o, "commands", cmds);

    mpj *inits = mpj_new(MPJ_ARR);
    for (const auto &bc : sp.do_init_actions) mpj_push(inits, disassemble_as2_to_json(bc));
    mpj_set(o, "do_init_actions", inits);
    return o;
}

static mpj *movie_to_ui_json(const Movie &movie)
{
    mpj *root = mpj_new(MPJ_OBJ);
    mpj_set(root, "format", jstr_make("doom2016_bsw_v23"));
    mpj_set(root, "timestamp", mpj_new_int(movie.timestamp));
    mpj_set(root, "frame_width", mpj_new_float(movie.frame_width));
    mpj_set(root, "frame_height", mpj_new_float(movie.frame_height));
    mpj_set(root, "frame_rate", mpj_new_float((double)movie.frame_rate / 256.0));
    mpj_set(root, "frame_rate_raw", mpj_new_int(movie.frame_rate));
    mpj_set(root, "pack_image_width", mpj_new_int(movie.pack_image_width));
    mpj_set(root, "pack_image_height", mpj_new_int(movie.pack_image_height));
    mpj_set(root, "dict_count", mpj_new_int((long long)movie.dict.size()));

    mpj *images = mpj_new(MPJ_ARR);
    mpj *shapes = mpj_new(MPJ_ARR);
    mpj *sprites = mpj_new(MPJ_ARR);
    mpj *fonts = mpj_new(MPJ_ARR);
    mpj *texts = mpj_new(MPJ_ARR);
    mpj *edit_texts = mpj_new(MPJ_ARR);

    for (size_t id = 0; id < movie.dict.size(); id++) {
        const DictEntry &e = movie.dict[id];
        if (e.kind == DF_SWF_DICT_NULL) continue;
        if (e.kind == DF_SWF_DICT_IMAGE) {
            mpj *o = mpj_new(MPJ_OBJ);
            mpj_set(o, "id", mpj_new_int((long long)id));
            mpj_set(o, "material", jstr_make(e.material_name));
            mpj_set(o, "width", mpj_new_int(e.img_width));
            mpj_set(o, "atlas_offset_x", mpj_new_int(e.atlas_offset_x));
            mpj_set(o, "height", mpj_new_int(e.img_height));
            mpj_set(o, "atlas_offset_y", mpj_new_int(e.atlas_offset_y));
            mpj *cs = mpj_new(MPJ_ARR);
            for (int c = 0; c < 4; c++) mpj_push(cs, mpj_new_float(e.channel_scale[c]));
            mpj_set(o, "channel_scale", cs);
            mpj_push(images, o);
        } else if (e.kind == DF_SWF_DICT_SHAPE || e.kind == DF_SWF_DICT_MORPH) {
            mpj *o = mpj_new(MPJ_OBJ);
            mpj_set(o, "id", mpj_new_int((long long)id));
            mpj *mv = mpj_new(MPJ_BOOL);
            mv->b = (e.kind == DF_SWF_DICT_MORPH) ? 1 : 0;
            mpj_set(o, "morph", mv);
            mpj_set(o, "start_bounds", rect_to_json(e.start_bounds));
            mpj_set(o, "end_bounds", rect_to_json(e.end_bounds));
            mpj *fa = mpj_new(MPJ_ARR);
            for (const auto &fd : e.fills) {
                mpj *fo = mpj_new(MPJ_OBJ);
                mpj_set(fo, "style_type", mpj_new_int(fd.style_type));
                mpj_set(fo, "sub_type", mpj_new_int(fd.sub_type));
                mpj_set(fo, "start_color", rgba_to_json(fd.start_color));
                mpj_set(fo, "end_color", rgba_to_json(fd.end_color));
                mpj_set(fo, "start_matrix", mat_to_json(fd.start_matrix));
                mpj_set(fo, "end_matrix", mat_to_json(fd.end_matrix));
                mpj *ga = mpj_new(MPJ_ARR);
                for (const auto &gr : fd.gradients) {
                    mpj *go = mpj_new(MPJ_OBJ);
                    mpj_set(go, "start_ratio", mpj_new_int(gr.start_ratio));
                    mpj_set(go, "end_ratio", mpj_new_int(gr.end_ratio));
                    mpj_set(go, "start_color", rgba_to_json(gr.start_color));
                    mpj_set(go, "end_color", rgba_to_json(gr.end_color));
                    mpj_push(ga, go);
                }
                mpj_set(fo, "gradients", ga);
                mpj_set(fo, "focal_point", mpj_new_float(fd.focal_point));
                mpj_set(fo, "bitmap_id", mpj_new_int(fd.bitmap_id));
                mpj_set(fo, "start_verts", verts_to_json(fd.start_verts));
                mpj_set(fo, "end_verts", verts_to_json(fd.end_verts));
                mpj_set(fo, "indices", u16_vec_to_json(fd.indices));
                mpj_push(fa, fo);
            }
            mpj_set(o, "fills", fa);

            mpj *la = mpj_new(MPJ_ARR);
            for (const auto &ld : e.lines) {
                mpj *lo = mpj_new(MPJ_OBJ);
                mpj_set(lo, "start_width", mpj_new_int(ld.start_width));
                mpj_set(lo, "end_width", mpj_new_int(ld.end_width));
                mpj_set(lo, "start_color", rgba_to_json(ld.start_color));
                mpj_set(lo, "end_color", rgba_to_json(ld.end_color));
                mpj_set(lo, "start_verts", verts_to_json(ld.start_verts));
                mpj_set(lo, "end_verts", verts_to_json(ld.end_verts));
                mpj_set(lo, "indices", u16_vec_to_json(ld.indices));
                mpj_push(la, lo);
            }
            mpj_set(o, "lines", la);
            mpj_push(shapes, o);
        } else if (e.kind == DF_SWF_DICT_SPRITE) {
            mpj *o = sprite_to_json(e.sprite);
            mpj_set(o, "id", mpj_new_int((long long)id));
            mpj_push(sprites, o);
        } else if (e.kind == DF_SWF_DICT_FONT) {
            mpj *o = mpj_new(MPJ_OBJ);
            mpj_set(o, "id", mpj_new_int((long long)id));
            mpj_set(o, "name", jstr_make(e.font_name));
            mpj_set(o, "ascent", mpj_new_int(e.ascent));
            mpj_set(o, "descent", mpj_new_int(e.descent));
            mpj_set(o, "leading", mpj_new_int(e.leading));
            mpj *ga = mpj_new(MPJ_ARR);
            for (const auto &gl : e.font_glyphs) {
                mpj *go = mpj_new(MPJ_OBJ);
                mpj_set(go, "code", mpj_new_int(gl.code));
                mpj_set(go, "advance", mpj_new_int(gl.advance));
                mpj_set(go, "verts", verts_to_json(gl.verts));
                mpj_set(go, "indices", u16_vec_to_json(gl.indices));
                mpj_push(ga, go);
            }
            mpj_set(o, "glyphs", ga);
            mpj_push(fonts, o);
        } else if (e.kind == DF_SWF_DICT_TEXT) {
            mpj *o = mpj_new(MPJ_OBJ);
            mpj_set(o, "id", mpj_new_int((long long)id));
            mpj_set(o, "bounds", rect_to_json(e.text_bounds));
            mpj_set(o, "matrix", mat_to_json(e.text_matrix));
            mpj *ra = mpj_new(MPJ_ARR);
            for (const auto &tr : e.text_records) {
                mpj *ro = mpj_new(MPJ_OBJ);
                mpj_set(ro, "font_id", mpj_new_int(tr.font_id));
                mpj_set(ro, "color", rgba_to_json(tr.color));
                mpj_set(ro, "x_offset", mpj_new_int(tr.x_offset));
                mpj_set(ro, "y_offset", mpj_new_int(tr.y_offset));
                mpj_set(ro, "text_height", mpj_new_int(tr.text_height));
                mpj_set(ro, "first_glyph", mpj_new_int(tr.first_glyph));
                mpj_set(ro, "num_glyphs", mpj_new_int(tr.num_glyphs));
                mpj_push(ra, ro);
            }
            mpj_set(o, "records", ra);
            mpj *ga = mpj_new(MPJ_ARR);
            for (const auto &tg : e.text_glyphs) {
                mpj *go = mpj_new(MPJ_OBJ);
                mpj_set(go, "index", mpj_new_int(tg.index));
                mpj_set(go, "advance", mpj_new_int(tg.advance));
                mpj_push(ga, go);
            }
            mpj_set(o, "glyphs", ga);
            mpj_push(texts, o);
        } else if (e.kind == DF_SWF_DICT_EDITTEXT) {
            mpj *o = mpj_new(MPJ_OBJ);
            mpj_set(o, "id", mpj_new_int((long long)id));
            mpj_set(o, "bounds", rect_to_json(e.edit_bounds));
            mpj_set(o, "flags", mpj_new_int(e.edit_flags));
            mpj_set(o, "font_id", mpj_new_int(e.edit_font_id));
            mpj_set(o, "font_height", mpj_new_int(e.edit_font_height));
            mpj_set(o, "color", rgba_to_json(e.edit_color));
            mpj_set(o, "max_length", mpj_new_int(e.edit_max_length));
            mpj_set(o, "align", mpj_new_int(e.edit_align));
            mpj_set(o, "left_margin", mpj_new_int(e.edit_left_margin));
            mpj_set(o, "right_margin", mpj_new_int(e.edit_right_margin));
            mpj_set(o, "indent", mpj_new_int(e.edit_indent));
            mpj_set(o, "leading", mpj_new_int(e.edit_leading));
            mpj_set(o, "variable", jstr_make(e.edit_variable));
            mpj_set(o, "initial_text", jstr_make(e.edit_initial_text));
            mpj_push(edit_texts, o);
        }
    }

    mpj_set(root, "images", images);
    mpj_set(root, "fonts", fonts);
    mpj_set(root, "shapes", shapes);
    mpj_set(root, "texts", texts);
    mpj_set(root, "edit_texts", edit_texts);
    mpj_set(root, "sprites", sprites);
    mpj_set(root, "main_sprite", sprite_to_json(movie.main_sprite));
    return root;
}

static bool read_file_vec(const char *path, std::vector<uint8_t> &out)
{
    FILE *f = nullptr;
    if (!path || fopen_s(&f, path, "rb") != 0 || !f) return false;
    std::fseek(f, 0, SEEK_END);
    long sz = std::ftell(f);
    std::fseek(f, 0, SEEK_SET);
    if (sz < 0) { std::fclose(f); return false; }
    out.resize((size_t)sz);
    if (sz > 0 && std::fread(out.data(), 1, (size_t)sz, f) != (size_t)sz) {
        std::fclose(f);
        return false;
    }
    std::fclose(f);
    return true;
}

static bool write_file_vec(const char *path, const uint8_t *data, size_t len)
{
    FILE *f = nullptr;
    if (!path || fopen_s(&f, path, "wb") != 0 || !f) return false;
    size_t wrote = len ? std::fwrite(data, 1, len, f) : 0u;
    std::fclose(f);
    return wrote == len;
}

} /* namespace df_swf */

extern "C" int df_inspect_bswf_bytes(const uint8_t *bytes, size_t len, df_bswf_info_t *out_info, df_diag_list_t *diags)
{
    df_swf::Movie movie;
    return df_swf::parse_bsw23(bytes, len, movie, out_info, diags) ? 1 : 0;
}

extern "C" int df_inspect_bswf_file(const char *bswf_path, df_bswf_info_t *out_info, df_diag_list_t *diags)
{
    std::vector<uint8_t> raw;
    if (!df_swf::read_file_vec(bswf_path, raw)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BSW_READ_FAILED", bswf_path ? bswf_path : "", 0,
                    "Could not read .bswf file.");
        return 0;
    }
    return df_inspect_bswf_bytes(raw.data(), raw.size(), out_info, diags);
}

extern "C" int swf_bsw23_cook_impl(const df_cook_swf_req_t *req, df_diag_list_t *diags)
{
    if (!req || !req->input_ui_json_path || !req->out_bswf_path || !req->out_atlas_bimage_path) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BAD_REQ", "", 0,
                    "df_cook_swf requires input_ui_json_path, out_bswf_path, and out_atlas_bimage_path.");
        return 0;
    }

    std::vector<uint8_t> raw;
    if (!df_swf::read_file_vec(req->input_ui_json_path, raw) || raw.empty()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_INPUT_READ_FAILED", req->input_ui_json_path, 0,
                    "Could not read SWF/.ui.json input file.");
        return 0;
    }

    df_swf::Movie movie;
    if (raw.size() >= 4u && (std::memcmp(raw.data(), "FWS", 3) == 0 ||
                             std::memcmp(raw.data(), "CWS", 3) == 0 ||
                             std::memcmp(raw.data(), "ZWS", 3) == 0)) {
        if (!df_swf::parse_raw_swf_bytes(raw.data(), raw.size(), req->input_ui_json_path, movie, diags)) {
            return 0;
        }
    } else {
        size_t start = 0;
        if (raw.size() >= 3u && raw[0] == 0xEFu && raw[1] == 0xBBu && raw[2] == 0xBFu) start = 3u;
        mpj *dom = mpj_parse_decoded((const char *)(raw.data() + start), raw.size() - start, 0);
        if (!dom) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_JSON_PARSE_FAILED", req->input_ui_json_path, 0,
                        "Malformed JSON syntax in .ui.json input.");
            return 0;
        }
        bool ok = df_swf::parse_ui_json_to_movie(dom, req->input_ui_json_path, movie, diags);
        mpj_free(dom);
        if (!ok) return 0;
    }

    /* Pack and write mandatory FMT_DXT5 companion .bimage first so packImageWidth/Height
     * and dictionary kind=1 atlas offsets + channelScale[4] are finalized before WriteBinary. */
    if (!df_swf::pack_and_write_swf_bimage(movie, req->out_atlas_bimage_path, diags)) {
        return 0;
    }

    std::vector<uint8_t> bswf;
    if (!df_swf::serialize_bsw23(movie, bswf, diags)) {
        return 0;
    }

    /* Self-verify emitted BSW v23 binary before writing. */
    df_bswf_info_t check_info{};
    if (!df_inspect_bswf_bytes(bswf.data(), bswf.size(), &check_info, diags)) {
        return 0;
    }

    if (!df_swf::write_file_vec(req->out_bswf_path, bswf.data(), bswf.size())) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BSW_WRITE_FAILED", req->out_bswf_path, 0,
                    "Could not write output .bswf file.");
        return 0;
    }
    return 1;
}

extern "C" int swf_bsw23_decompile_impl(const char *bswf_path, const char *out_ui_json_path, df_diag_list_t *diags)
{
    if (!bswf_path || !out_ui_json_path) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_DECOMP_BAD_REQ", "", 0,
                    "df_decompile_swf requires non-NULL bswf_path and out_ui_json_path.");
        return 0;
    }
    std::vector<uint8_t> raw;
    if (!df_swf::read_file_vec(bswf_path, raw)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_DECOMP_READ_FAILED", bswf_path, 0,
                    "Could not read input .bswf file.");
        return 0;
    }
    df_swf::Movie movie;
    if (!df_swf::parse_bsw23(raw.data(), raw.size(), movie, nullptr, diags)) {
        return 0;
    }
    mpj *dom = df_swf::movie_to_ui_json(movie);
    size_t json_len = 0;
    char *json_text = mpj_dump(dom, &json_len);
    mpj_free(dom);
    if (!json_text) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_DECOMP_JSON_DUMP_FAILED", out_ui_json_path, 0,
                    "Failed to serialize decompiled .ui.json.");
        return 0;
    }
    bool ok = df_swf::write_file_vec(out_ui_json_path, (const uint8_t *)json_text, json_len);
    std::free(json_text);
    if (!ok) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_DECOMP_WRITE_FAILED", out_ui_json_path, 0,
                    "Could not write decompiled .ui.json file.");
        return 0;
    }
    return 1;
}
