/* swf_as2_bimage.cpp -- ActionScript 2 bytecode assembler/disassembler, SWF timeline
 * command codec ({12, 26, 28, 70}), and WriteSWFBitmaps 128-aligned FMT_DXT5 (.bimage)
 * atlas packer using rgbcx::encode_bc3.
 */
#include "swf_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>

#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable: 4100 4127 4244 4267 4456 4457 4505 4701 4702 4996)
#endif

#define STB_IMAGE_STATIC
#define STB_IMAGE_IMPLEMENTATION
#include "stb/stb_image.h"

#include "bc7enc_rdo/rgbcx.h"

#ifdef _MSC_VER
#pragma warning(pop)
#endif

extern "C" {
#include "bcn.h"
}

namespace df_swf {

static std::once_flag g_rgbcx_once;

static void ensure_rgbcx_ready()
{
    std::call_once(g_rgbcx_once, []() {
        rgbcx::init(rgbcx::bc1_approx_mode::cBC1Ideal);
    });
}

static int hex_nibble(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
    if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
    return -1;
}

static bool decode_hex_string(const char *s, size_t len, std::vector<uint8_t> &out)
{
    out.clear();
    int hi = -1;
    for (size_t i = 0; i < len; i++) {
        char c = s[i];
        if (c == ' ' || c == '\t' || c == '\r' || c == '\n') continue;
        int v = hex_nibble(c);
        if (v < 0) return false;
        if (hi < 0) hi = v;
        else {
            out.push_back((uint8_t)((hi << 4) | v));
            hi = -1;
        }
    }
    return hi < 0;
}

static std::string encode_hex_string(const uint8_t *data, size_t len)
{
    static const char k_hex[] = "0123456789abcdef";
    std::string s;
    s.reserve(len * 2u);
    for (size_t i = 0; i < len; i++) {
        s.push_back(k_hex[(data[i] >> 4) & 0x0Fu]);
        s.push_back(k_hex[data[i] & 0x0Fu]);
    }
    return s;
}

static std::string mpj_str_std(const mpj *v, const char *def_val = "")
{
    if (!v || v->type != MPJ_STR || !v->text) return std::string(def_val);
    return std::string(v->text, v->len);
}

/* --------------------------------------------------------------------------
 * ActionScript 2 Bytecode Assembler & Disassembler (83-opcode DOOM 2016 VM)
 * -------------------------------------------------------------------------- */

static void as2_push_u16le(std::vector<uint8_t> &bc, uint16_t v)
{
    bc.push_back((uint8_t)(v & 0xFFu));
    bc.push_back((uint8_t)((v >> 8) & 0xFFu));
}

static void as2_push_i32le(std::vector<uint8_t> &bc, int32_t v)
{
    uint32_t u = (uint32_t)v;
    bc.push_back((uint8_t)(u & 0xFFu));
    bc.push_back((uint8_t)((u >> 8) & 0xFFu));
    bc.push_back((uint8_t)((u >> 16) & 0xFFu));
    bc.push_back((uint8_t)((u >> 24) & 0xFFu));
}

static void as2_push_f32le(std::vector<uint8_t> &bc, float v)
{
    uint32_t u = 0;
    std::memcpy(&u, &v, sizeof(u));
    as2_push_i32le(bc, (int32_t)u);
}

static void as2_emit_push_str(std::vector<uint8_t> &bc, const std::string &s)
{
    uint16_t plen = (uint16_t)(1u + s.size() + 1u);
    bc.push_back(0x96u); /* ActionPush */
    as2_push_u16le(bc, plen);
    bc.push_back(0u); /* Type 0: String */
    bc.insert(bc.end(), s.begin(), s.end());
    bc.push_back(0u);
}

static void as2_emit_push_f32(std::vector<uint8_t> &bc, float v)
{
    bc.push_back(0x96u);
    as2_push_u16le(bc, 5u);
    bc.push_back(1u); /* Type 1: Float32 */
    as2_push_f32le(bc, v);
}

static void as2_emit_push_i32(std::vector<uint8_t> &bc, int32_t v)
{
    bc.push_back(0x96u);
    as2_push_u16le(bc, 5u);
    bc.push_back(7u); /* Type 7: Int32 */
    as2_push_i32le(bc, v);
}

static void as2_emit_push_bool(std::vector<uint8_t> &bc, bool v)
{
    bc.push_back(0x96u);
    as2_push_u16le(bc, 2u);
    bc.push_back(5u); /* Type 5: Boolean */
    bc.push_back(v ? 1u : 0u);
}

static void as2_emit_push_json_val(std::vector<uint8_t> &bc, const mpj *val)
{
    if (!val || val->type == MPJ_NULL) {
        bc.push_back(0x96u);
        as2_push_u16le(bc, 1u);
        bc.push_back(2u); /* Null */
    } else if (val->type == MPJ_BOOL) {
        as2_emit_push_bool(bc, val->b != 0);
    } else if (val->type == MPJ_STR) {
        as2_emit_push_str(bc, mpj_str_std(val));
    } else if (val->type == MPJ_NUM) {
        double d = mpj_num(val);
        as2_emit_push_f32(bc, (float)d);
    }
}

bool assemble_as2_json(const mpj *node, std::vector<uint8_t> &out_bytecode,
                       const char *src_path, df_diag_list_t *diags)
{
    out_bytecode.clear();
    if (!node) return false;

    if (node->type == MPJ_STR) {
        if (!decode_hex_string(node->text, node->len, out_bytecode)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_AS2_BAD_HEX", src_path, 0,
                        "Invalid hex byte sequence in AS2 bytecode string.");
            return false;
        }
        if (out_bytecode.empty() || out_bytecode.back() != 0x00u) out_bytecode.push_back(0x00u);
        return true;
    }

    const mpj *hex_field = (node->type == MPJ_OBJ) ? mpj_get(node, "bytecode_hex") : nullptr;
    if (hex_field && hex_field->type == MPJ_STR) {
        if (!decode_hex_string(hex_field->text, hex_field->len, out_bytecode)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_AS2_BAD_HEX", src_path, 0,
                        "Invalid bytecode_hex in AS2 block.");
            return false;
        }
        return true;
    }

    const mpj *arr = (node->type == MPJ_ARR) ? node : mpj_get(node, "actions");
    if (!arr || arr->type != MPJ_ARR) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_AS2_EXPECTED_ACTIONS", src_path, 0,
                    "Expected bytecode_hex or actions array in AS2 block.");
        return false;
    }

    for (int i = 0; i < arr->n; i++) {
        const mpj *ins = arr->items[i];
        if (!ins || ins->type != MPJ_OBJ) continue;
        std::string op = mpj_str_std(mpj_get(ins, "op"));
        if (op == "stop") out_bytecode.push_back(0x07u);
        else if (op == "play") out_bytecode.push_back(0x06u);
        else if (op == "next_frame") out_bytecode.push_back(0x04u);
        else if (op == "prev_frame") out_bytecode.push_back(0x05u);
        else if (op == "pop") out_bytecode.push_back(0x17u);
        else if (op == "return") out_bytecode.push_back(0x3Eu);
        else if (op == "trace") out_bytecode.push_back(0x26u);
        else if (op == "get_var") out_bytecode.push_back(0x1Cu);
        else if (op == "set_var") out_bytecode.push_back(0x1Du);
        else if (op == "get_member") out_bytecode.push_back(0x4Eu);
        else if (op == "set_member") out_bytecode.push_back(0x4Fu);
        else if (op == "call_function") out_bytecode.push_back(0x3Du);
        else if (op == "call_method") out_bytecode.push_back(0x52u);
        else if (op == "push_string") as2_emit_push_str(out_bytecode, mpj_str_std(mpj_get(ins, "value")));
        else if (op == "push_float") as2_emit_push_f32(out_bytecode, (float)mpj_num(mpj_get(ins, "value")));
        else if (op == "push_int") as2_emit_push_i32(out_bytecode, (int32_t)mpj_int(mpj_get(ins, "value")));
        else if (op == "push_bool") {
            const mpj *bv = mpj_get(ins, "value");
            as2_emit_push_bool(out_bytecode, bv && bv->type == MPJ_BOOL && bv->b != 0);
        } else if (op == "goto_frame") {
            int frame = (int)mpj_int(mpj_get(ins, "frame"));
            if (frame < 1) frame = 1;
            out_bytecode.push_back(0x81u);
            as2_push_u16le(out_bytecode, 2u);
            as2_push_u16le(out_bytecode, (uint16_t)(frame - 1));
        } else if (op == "goto_label") {
            std::string lbl = mpj_str_std(mpj_get(ins, "label"));
            out_bytecode.push_back(0x8Cu);
            as2_push_u16le(out_bytecode, (uint16_t)(lbl.size() + 1u));
            out_bytecode.insert(out_bytecode.end(), lbl.begin(), lbl.end());
            out_bytecode.push_back(0u);
        } else if (op == "set_z") {
            /* DOOM 2016 3D visor/world depth property _z on MovieClip. */
            std::string target = mpj_str_std(mpj_get(ins, "target"), "_root");
            float z = (float)mpj_num(mpj_get(ins, "z"));
            as2_emit_push_str(out_bytecode, target);
            out_bytecode.push_back(0x1Cu); /* GetVariable */
            as2_emit_push_str(out_bytecode, "_z");
            as2_emit_push_f32(out_bytecode, z);
            out_bytecode.push_back(0x4Fu); /* SetMember */
        } else if (op == "set_member_prop" || op == "set_prop") {
            std::string target = mpj_str_std(mpj_get(ins, "target"), "_root");
            std::string member = mpj_str_std(mpj_get(ins, "member"), "_alpha");
            as2_emit_push_str(out_bytecode, target);
            out_bytecode.push_back(0x1Cu); /* GetVariable */
            as2_emit_push_str(out_bytecode, member);
            as2_emit_push_json_val(out_bytecode, mpj_get(ins, "value"));
            out_bytecode.push_back(0x4Fu); /* SetMember */
        } else if (op == "gui_callback" || op == "call_global") {
            /* idGuiEntity / idTarget_ShowGui callbacks (ShowGui_AcceptCallback, etc.). */
            std::string cb = mpj_str_std(mpj_get(ins, "callback"));
            if (cb.empty()) cb = mpj_str_std(mpj_get(ins, "func"));
            const mpj *args = mpj_get(ins, "args");
            int argc = (args && args->type == MPJ_ARR) ? args->n : 0;
            for (int a = argc - 1; a >= 0; a--) {
                as2_emit_push_json_val(out_bytecode, args->items[a]);
            }
            as2_emit_push_i32(out_bytecode, argc);
            as2_emit_push_str(out_bytecode, cb);
            out_bytecode.push_back(0x3Du); /* CallFunction */
            out_bytecode.push_back(0x17u); /* Pop */
        } else if (op == "play_sound") {
            std::string ev = mpj_str_std(mpj_get(ins, "event"));
            as2_emit_push_str(out_bytecode, ev);
            as2_emit_push_i32(out_bytecode, 1);
            as2_emit_push_str(out_bytecode, "_global");
            out_bytecode.push_back(0x1Cu); /* GetVariable */
            as2_emit_push_str(out_bytecode, "playSound");
            out_bytecode.push_back(0x52u); /* CallMethod */
            out_bytecode.push_back(0x17u); /* Pop */
        } else if (op == "tween") {
            std::string target = mpj_str_std(mpj_get(ins, "target"), "_root");
            std::string prop = mpj_str_std(mpj_get(ins, "prop"), "_alpha");
            float to_val = (float)mpj_num(mpj_get(ins, "to"));
            float dur = (float)mpj_num(mpj_get(ins, "duration"));
            as2_emit_push_f32(out_bytecode, dur);
            as2_emit_push_f32(out_bytecode, to_val);
            as2_emit_push_str(out_bytecode, prop);
            as2_emit_push_i32(out_bytecode, 3);
            as2_emit_push_str(out_bytecode, target);
            out_bytecode.push_back(0x1Cu); /* GetVariable */
            as2_emit_push_str(out_bytecode, "tween");
            out_bytecode.push_back(0x52u); /* CallMethod */
            out_bytecode.push_back(0x17u); /* Pop */
        } else {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_AS2_UNKNOWN_OP", src_path, 0,
                        "Unknown declarative AS2 operation in actions list.");
            return false;
        }
    }

    out_bytecode.push_back(0x00u); /* ActionEnd */
    return true;
}

static mpj *make_escaped_json_str(const std::string &raw)
{
    std::string esc;
    esc.reserve(raw.size() + 8u);
    for (unsigned char c : raw) {
        if (c == '"') esc += "\\\"";
        else if (c == '\\') esc += "\\\\";
        else if (c == '\n') esc += "\\n";
        else if (c == '\r') esc += "\\r";
        else if (c == '\t') esc += "\\t";
        else if (c < 0x20u) {
            char buf[8];
            std::snprintf(buf, sizeof(buf), "\\u%04x", (unsigned)c);
            esc += buf;
        } else {
            esc.push_back((char)c);
        }
    }
    return mpj_new_str(esc.c_str());
}

mpj *disassemble_as2_to_json(const std::vector<uint8_t> &bytecode)
{
    mpj *obj = mpj_new(MPJ_OBJ);
    std::string hex = encode_hex_string(bytecode.data(), bytecode.size());
    mpj_set(obj, "bytecode_hex", make_escaped_json_str(hex));

    mpj *ins_arr = mpj_new(MPJ_ARR);
    size_t pos = 0;
    while (pos < bytecode.size()) {
        uint8_t op = bytecode[pos++];
        if (op == 0x00u) break;
        uint16_t len = 0;
        if (op >= 0x80u) {
            if (pos + 2u > bytecode.size()) break;
            len = (uint16_t)bytecode[pos] | (uint16_t)((uint16_t)bytecode[pos + 1u] << 8);
            pos += 2u;
            if (pos + len > bytecode.size()) break;
        }
        const uint8_t *pay = bytecode.data() + pos;
        pos += len;

        mpj *row = mpj_new(MPJ_OBJ);
        if (op == 0x07u) mpj_set(row, "op", make_escaped_json_str("stop"));
        else if (op == 0x06u) mpj_set(row, "op", make_escaped_json_str("play"));
        else if (op == 0x04u) mpj_set(row, "op", make_escaped_json_str("next_frame"));
        else if (op == 0x05u) mpj_set(row, "op", make_escaped_json_str("prev_frame"));
        else if (op == 0x17u) mpj_set(row, "op", make_escaped_json_str("pop"));
        else if (op == 0x1Cu) mpj_set(row, "op", make_escaped_json_str("get_var"));
        else if (op == 0x1Du) mpj_set(row, "op", make_escaped_json_str("set_var"));
        else if (op == 0x4Eu) mpj_set(row, "op", make_escaped_json_str("get_member"));
        else if (op == 0x4Fu) mpj_set(row, "op", make_escaped_json_str("set_member"));
        else if (op == 0x3Du) mpj_set(row, "op", make_escaped_json_str("call_function"));
        else if (op == 0x52u) mpj_set(row, "op", make_escaped_json_str("call_method"));
        else if (op == 0x3Eu) mpj_set(row, "op", make_escaped_json_str("return"));
        else if (op == 0x81u && len == 2u) {
            uint16_t f0 = (uint16_t)pay[0] | (uint16_t)((uint16_t)pay[1] << 8);
            mpj_set(row, "op", make_escaped_json_str("goto_frame"));
            mpj_set(row, "frame", mpj_new_int((long long)f0 + 1));
        } else if (op == 0x8Cu && len >= 1u) {
            size_t sl = 0;
            while (sl < len && pay[sl] != 0) sl++;
            mpj_set(row, "op", make_escaped_json_str("goto_label"));
            mpj_set(row, "label", make_escaped_json_str(std::string((const char *)pay, sl)));
        } else if (op == 0x96u) {
            mpj_set(row, "op", make_escaped_json_str("push"));
            mpj *vals = mpj_new(MPJ_ARR);
            size_t q = 0;
            while (q < len) {
                uint8_t pt = pay[q++];
                if (pt == 0u) {
                    size_t s0 = q;
                    while (q < len && pay[q] != 0u) q++;
                    mpj_push(vals, make_escaped_json_str(std::string((const char *)(pay + s0), q - s0)));
                    if (q < len) q++;
                } else if (pt == 1u && q + 4u <= len) {
                    uint32_t u = (uint32_t)pay[q] | ((uint32_t)pay[q + 1] << 8) |
                                 ((uint32_t)pay[q + 2] << 16) | ((uint32_t)pay[q + 3] << 24);
                    float fv = 0.0f;
                    std::memcpy(&fv, &u, sizeof(fv));
                    mpj_push(vals, mpj_new_float((double)fv));
                    q += 4u;
                } else if (pt == 2u || pt == 3u) {
                    mpj_push(vals, mpj_new(MPJ_NULL));
                } else if (pt == 4u && q + 1u <= len) {
                    mpj_push(vals, mpj_new_int((long long)pay[q++]));
                } else if (pt == 5u && q + 1u <= len) {
                    mpj *b = mpj_new(MPJ_BOOL);
                    b->b = pay[q++] != 0;
                    mpj_push(vals, b);
                } else if (pt == 7u && q + 4u <= len) {
                    int32_t iv = (int32_t)((uint32_t)pay[q] | ((uint32_t)pay[q + 1] << 8) |
                                           ((uint32_t)pay[q + 2] << 16) | ((uint32_t)pay[q + 3] << 24));
                    mpj_push(vals, mpj_new_int((long long)iv));
                    q += 4u;
                } else if (pt == 8u && q + 1u <= len) {
                    mpj_push(vals, mpj_new_int((long long)pay[q++]));
                } else if (pt == 9u && q + 2u <= len) {
                    uint16_t ci = (uint16_t)pay[q] | (uint16_t)((uint16_t)pay[q + 1] << 8);
                    mpj_push(vals, mpj_new_int((long long)ci));
                    q += 2u;
                } else {
                    break;
                }
            }
            mpj_set(row, "values", vals);
        } else {
            char op_hex[8];
            std::snprintf(op_hex, sizeof(op_hex), "0x%02x", (unsigned)op);
            mpj_set(row, "op", make_escaped_json_str(op_hex));
        }
        mpj_push(ins_arr, row);
    }
    mpj_set(obj, "instructions", ins_arr);
    return obj;
}

/* --------------------------------------------------------------------------
 * Bit-packed SWF MATRIX & Timeline Command Codec (Tags 12, 26, 28, 70)
 * -------------------------------------------------------------------------- */

struct BitWriter {
    std::vector<uint8_t> bytes;
    uint8_t cur = 0;
    int used = 0;

    void put_bits(uint32_t val, int nbits) {
        for (int i = nbits - 1; i >= 0; i--) {
            uint8_t bit = (uint8_t)((val >> i) & 1u);
            cur = (uint8_t)((cur << 1) | bit);
            used++;
            if (used == 8) {
                bytes.push_back(cur);
                cur = 0;
                used = 0;
            }
        }
    }

    void put_sbits(int32_t val, int nbits) {
        uint32_t mask = (nbits >= 32) ? 0xFFFFFFFFu : ((1u << nbits) - 1u);
        put_bits((uint32_t)val & mask, nbits);
    }

    void flush() {
        if (used > 0) {
            cur = (uint8_t)(cur << (8 - used));
            bytes.push_back(cur);
            cur = 0;
            used = 0;
        }
    }

    void put_u8(uint8_t v) { flush(); bytes.push_back(v); }
    void put_u16le(uint16_t v) { flush(); bytes.push_back((uint8_t)(v & 0xFFu)); bytes.push_back((uint8_t)(v >> 8)); }
    void put_cstr(const std::string &s) {
        flush();
        bytes.insert(bytes.end(), s.begin(), s.end());
        bytes.push_back(0u);
    }
};

static int signed_bits_needed(int32_t v)
{
    if (v == 0) return 1;
    uint32_t mag = (v < 0) ? (uint32_t)(~v) : (uint32_t)v;
    int bits = 1; /* sign bit */
    while (mag != 0u && bits < 31) {
        bits++;
        mag >>= 1;
    }
    return bits;
}

static void write_swf_matrix(BitWriter &bw, const Matrix &m)
{
    bool has_scale = (std::fabs(m.xx - 1.0f) > 1e-5f || std::fabs(m.yy - 1.0f) > 1e-5f);
    bw.put_bits(has_scale ? 1u : 0u, 1);
    if (has_scale) {
        int32_t sx = (int32_t)std::llround((double)m.xx * 65536.0);
        int32_t sy = (int32_t)std::llround((double)m.yy * 65536.0);
        int nb = std::max(signed_bits_needed(sx), signed_bits_needed(sy));
        bw.put_bits((uint32_t)nb, 5);
        bw.put_sbits(sx, nb);
        bw.put_sbits(sy, nb);
    }
    bool has_rot = (std::fabs(m.xy) > 1e-5f || std::fabs(m.yx) > 1e-5f);
    bw.put_bits(has_rot ? 1u : 0u, 1);
    if (has_rot) {
        int32_t r0 = (int32_t)std::llround((double)m.yx * 65536.0);
        int32_t r1 = (int32_t)std::llround((double)m.xy * 65536.0);
        int nb = std::max(signed_bits_needed(r0), signed_bits_needed(r1));
        bw.put_bits((uint32_t)nb, 5);
        bw.put_sbits(r0, nb);
        bw.put_sbits(r1, nb);
    }
    int32_t tx_twips = (int32_t)std::llround((double)m.tx * 20.0);
    int32_t ty_twips = (int32_t)std::llround((double)m.ty * 20.0);
    if (tx_twips == 0 && ty_twips == 0) {
        bw.put_bits(0u, 5);
    } else {
        int nb = std::max(signed_bits_needed(tx_twips), signed_bits_needed(ty_twips));
        bw.put_bits((uint32_t)nb, 5);
        bw.put_sbits(tx_twips, nb);
        bw.put_sbits(ty_twips, nb);
    }
    bw.flush();
}

struct BitReader {
    const uint8_t *data = nullptr;
    size_t len = 0;
    size_t pos = 0;
    int bit = 8;

    void align() {
        if (bit < 8) {
            pos++;
            bit = 8;
        }
    }

    uint32_t get_ubits(int n) {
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

    int32_t get_sbits(int n) {
        if (n <= 0) return 0;
        uint32_t u = get_ubits(n);
        uint32_t sign_bit = 1u << (n - 1);
        if (u & sign_bit) {
            uint32_t mask = (n >= 32) ? 0u : (~((1u << n) - 1u));
            u |= mask;
        }
        return (int32_t)u;
    }
};

static bool read_swf_matrix(BitReader &br, Matrix &m)
{
    br.align();
    if (br.pos >= br.len) return false;
    m = Matrix{};
    if (br.get_ubits(1)) {
        int nb = (int)br.get_ubits(5);
        m.xx = (float)br.get_sbits(nb) / 65536.0f;
        m.yy = (float)br.get_sbits(nb) / 65536.0f;
    }
    if (br.get_ubits(1)) {
        int nb = (int)br.get_ubits(5);
        m.yx = (float)br.get_sbits(nb) / 65536.0f;
        m.xy = (float)br.get_sbits(nb) / 65536.0f;
    }
    int ntr = (int)br.get_ubits(5);
    if (ntr > 0) {
        m.tx = (float)br.get_sbits(ntr) * 0.05f;
        m.ty = (float)br.get_sbits(ntr) * 0.05f;
    }
    br.align();
    return br.pos <= br.len;
}

bool encode_command_from_json(const mpj *cmd_obj, SpriteCommand &out_cmd,
                              const char *src_path, df_diag_list_t *diags)
{
    if (!cmd_obj || cmd_obj->type != MPJ_OBJ) return false;
    uint32_t tag = (uint32_t)mpj_int(mpj_get(cmd_obj, "tag"));
    std::string type_str = mpj_str_std(mpj_get(cmd_obj, "type"));
    if (tag == 0u) {
        if (type_str == "do_action") tag = DF_SWF_TAG_DOACTION;
        else if (type_str == "place" || type_str == "place2") tag = DF_SWF_TAG_PLACEOBJECT2;
        else if (type_str == "place3") tag = DF_SWF_TAG_PLACEOBJECT3;
        else if (type_str == "remove") tag = DF_SWF_TAG_REMOVEOBJECT2;
    }
    if (tag != 12u && tag != 26u && tag != 28u && tag != 70u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BAD_CMD_TAG", src_path, 0,
                    "BSW v23 sprite commands only allow SWF tags 12, 26, 28, or 70.");
        return false;
    }
    out_cmd.tag = tag;

    const mpj *raw_hex = mpj_get(cmd_obj, "raw_hex");
    if (raw_hex && raw_hex->type == MPJ_STR) {
        if (!decode_hex_string(raw_hex->text, raw_hex->len, out_cmd.payload)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BAD_CMD_HEX", src_path, 0,
                        "Invalid raw_hex in sprite command.");
            return false;
        }
        return true;
    }

    if (tag == DF_SWF_TAG_DOACTION) {
        return assemble_as2_json(cmd_obj, out_cmd.payload, src_path, diags);
    }

    if (tag == DF_SWF_TAG_REMOVEOBJECT2) {
        uint16_t depth = (uint16_t)mpj_int(mpj_get(cmd_obj, "depth"));
        out_cmd.payload = { (uint8_t)(depth & 0xFFu), (uint8_t)(depth >> 8) };
        return true;
    }

    /* PlaceObject2 (26) or PlaceObject3 (70) */
    uint16_t depth = (uint16_t)mpj_int(mpj_get(cmd_obj, "depth"));
    if (depth == 0u) depth = 1u;
    const mpj *char_v = mpj_get(cmd_obj, "character_id");
    const mpj *move_v = mpj_get(cmd_obj, "move");
    const mpj *mat_v = mpj_get(cmd_obj, "matrix");
    const mpj *x_v = mpj_get(cmd_obj, "x");
    const mpj *y_v = mpj_get(cmd_obj, "y");
    const mpj *ratio_v = mpj_get(cmd_obj, "ratio");
    const mpj *name_v = mpj_get(cmd_obj, "name");
    const mpj *clip_v = mpj_get(cmd_obj, "clip_depth");
    const mpj *blend_v = mpj_get(cmd_obj, "blend_mode");

    uint8_t flags1 = 0u;
    uint8_t flags2 = 0u;
    if (move_v && move_v->type == MPJ_BOOL && move_v->b) flags1 |= 0x01u;
    if (char_v && mpj_is_num(char_v)) flags1 |= 0x02u;

    Matrix mat;
    bool has_mat = false;
    if (mat_v && mat_v->type == MPJ_ARR && mat_v->n == 6) {
        mat.xx = (float)mpj_num(mat_v->items[0]);
        mat.yy = (float)mpj_num(mat_v->items[1]);
        mat.xy = (float)mpj_num(mat_v->items[2]);
        mat.yx = (float)mpj_num(mat_v->items[3]);
        mat.tx = (float)mpj_num(mat_v->items[4]);
        mat.ty = (float)mpj_num(mat_v->items[5]);
        has_mat = true;
    } else if ((x_v && mpj_is_num(x_v)) || (y_v && mpj_is_num(y_v))) {
        mat.tx = x_v ? (float)mpj_num(x_v) : 0.0f;
        mat.ty = y_v ? (float)mpj_num(y_v) : 0.0f;
        has_mat = true;
    }
    if (has_mat) flags1 |= 0x04u;
    if (ratio_v && mpj_is_num(ratio_v)) flags1 |= 0x10u;
    if (name_v && name_v->type == MPJ_STR && name_v->len > 0) flags1 |= 0x20u;
    if (clip_v && mpj_is_num(clip_v)) flags1 |= 0x40u;
    if (tag == DF_SWF_TAG_PLACEOBJECT3 && blend_v && mpj_is_num(blend_v)) flags2 |= 0x02u;

    BitWriter bw;
    bw.put_u8(flags1);
    if (tag == DF_SWF_TAG_PLACEOBJECT3) bw.put_u8(flags2);
    bw.put_u16le(depth);
    if (flags1 & 0x02u) bw.put_u16le((uint16_t)mpj_int(char_v));
    if (flags1 & 0x04u) write_swf_matrix(bw, mat);
    if (flags1 & 0x10u) bw.put_u16le((uint16_t)mpj_int(ratio_v));
    if (flags1 & 0x20u) bw.put_cstr(mpj_str_std(name_v));
    if (flags1 & 0x40u) bw.put_u16le((uint16_t)mpj_int(clip_v));
    if (tag == DF_SWF_TAG_PLACEOBJECT3 && (flags2 & 0x02u)) bw.put_u8((uint8_t)mpj_int(blend_v));
    out_cmd.payload = std::move(bw.bytes);
    return true;
}

mpj *decode_command_to_json(const SpriteCommand &cmd)
{
    mpj *obj = mpj_new(MPJ_OBJ);
    mpj_set(obj, "tag", mpj_new_int((long long)cmd.tag));
    mpj_set(obj, "raw_hex", make_escaped_json_str(encode_hex_string(cmd.payload.data(), cmd.payload.size())));

    if (cmd.tag == DF_SWF_TAG_DOACTION) {
        mpj *as2 = disassemble_as2_to_json(cmd.payload);
        mpj_set(obj, "as2", as2);
        return obj;
    }
    if (cmd.tag == DF_SWF_TAG_REMOVEOBJECT2 && cmd.payload.size() >= 2u) {
        uint16_t depth = (uint16_t)cmd.payload[0] | (uint16_t)((uint16_t)cmd.payload[1] << 8);
        mpj_set(obj, "depth", mpj_new_int((long long)depth));
        return obj;
    }
    if ((cmd.tag == DF_SWF_TAG_PLACEOBJECT2 && cmd.payload.size() >= 3u) ||
        (cmd.tag == DF_SWF_TAG_PLACEOBJECT3 && cmd.payload.size() >= 4u)) {
        size_t p = 0;
        uint8_t f1 = cmd.payload[p++];
        uint8_t f2 = (cmd.tag == DF_SWF_TAG_PLACEOBJECT3) ? cmd.payload[p++] : 0u;
        uint16_t depth = (uint16_t)cmd.payload[p] | (uint16_t)((uint16_t)cmd.payload[p + 1u] << 8);
        p += 2u;
        mpj_set(obj, "depth", mpj_new_int((long long)depth));
        if (f1 & 0x01u) {
            mpj *mv = mpj_new(MPJ_BOOL);
            mv->b = 1;
            mpj_set(obj, "move", mv);
        }
        if ((cmd.tag == DF_SWF_TAG_PLACEOBJECT3) && (f2 & 0x08u)) {
            while (p < cmd.payload.size() && cmd.payload[p] != 0u) p++;
            if (p < cmd.payload.size()) p++;
        }
        if ((f1 & 0x02u) && p + 2u <= cmd.payload.size()) {
            uint16_t cid = (uint16_t)cmd.payload[p] | (uint16_t)((uint16_t)cmd.payload[p + 1u] << 8);
            p += 2u;
            mpj_set(obj, "character_id", mpj_new_int((long long)cid));
        }
        if ((f1 & 0x04u) && p < cmd.payload.size()) {
            BitReader br{ cmd.payload.data(), cmd.payload.size(), p, 8 };
            Matrix m;
            if (read_swf_matrix(br, m)) {
                p = br.pos;
                mpj *ma = mpj_new(MPJ_ARR);
                mpj_push(ma, mpj_new_float(m.xx));
                mpj_push(ma, mpj_new_float(m.yy));
                mpj_push(ma, mpj_new_float(m.xy));
                mpj_push(ma, mpj_new_float(m.yx));
                mpj_push(ma, mpj_new_float(m.tx));
                mpj_push(ma, mpj_new_float(m.ty));
                mpj_set(obj, "matrix", ma);
            }
        }
        if (!(f1 & 0x08u)) {
            if ((f1 & 0x10u) && p + 2u <= cmd.payload.size()) {
                uint16_t ratio = (uint16_t)cmd.payload[p] | (uint16_t)((uint16_t)cmd.payload[p + 1u] << 8);
                p += 2u;
                mpj_set(obj, "ratio", mpj_new_int((long long)ratio));
            }
            if ((f1 & 0x20u) && p < cmd.payload.size()) {
                size_t s0 = p;
                while (p < cmd.payload.size() && cmd.payload[p] != 0u) p++;
                mpj_set(obj, "name", make_escaped_json_str(std::string((const char *)(cmd.payload.data() + s0), p - s0)));
                if (p < cmd.payload.size()) p++;
            }
            if ((f1 & 0x40u) && p + 2u <= cmd.payload.size()) {
                uint16_t cd = (uint16_t)cmd.payload[p] | (uint16_t)((uint16_t)cmd.payload[p + 1u] << 8);
                p += 2u;
                mpj_set(obj, "clip_depth", mpj_new_int((long long)cd));
            }
            if (cmd.tag == DF_SWF_TAG_PLACEOBJECT3 && !(f2 & 0x01u) && (f2 & 0x02u) && p < cmd.payload.size()) {
                mpj_set(obj, "blend_mode", mpj_new_int((long long)cmd.payload[p]));
            }
        }
    }
    return obj;
}

/* --------------------------------------------------------------------------
 * WriteSWFBitmaps 128-Aligned FMT_DXT5 (.bimage) Atlas Packer & BC3 Encoder
 * -------------------------------------------------------------------------- */

bool load_rgba_image_file(const char *path, uint32_t &out_w, uint32_t &out_h,
                          std::vector<uint8_t> &out_rgba)
{
    int w = 0, h = 0, comp = 0;
    stbi_uc *px = stbi_load(path, &w, &h, &comp, 4);
    if (!px || w <= 0 || h <= 0) {
        if (px) stbi_image_free(px);
        return false;
    }
    out_w = (uint32_t)w;
    out_h = (uint32_t)h;
    out_rgba.assign(px, px + (size_t)w * (size_t)h * 4u);
    stbi_image_free(px);
    return true;
}

bool load_rgba_image_memory(const uint8_t *bytes, size_t len, uint32_t &out_w, uint32_t &out_h,
                            std::vector<uint8_t> &out_rgba)
{
    int w = 0, h = 0, comp = 0;
    stbi_uc *px = stbi_load_from_memory(bytes, (int)len, &w, &h, &comp, 4);
    if (!px || w <= 0 || h <= 0) {
        if (px) stbi_image_free(px);
        return false;
    }
    out_w = (uint32_t)w;
    out_h = (uint32_t)h;
    out_rgba.assign(px, px + (size_t)w * (size_t)h * 4u);
    stbi_image_free(px);
    return true;
}

static void put_be32(uint8_t *dst, uint32_t v)
{
    dst[0] = (uint8_t)((v >> 24) & 0xFFu);
    dst[1] = (uint8_t)((v >> 16) & 0xFFu);
    dst[2] = (uint8_t)((v >> 8) & 0xFFu);
    dst[3] = (uint8_t)(v & 0xFFu);
}

static uint32_t get_be32(const uint8_t *src)
{
    return ((uint32_t)src[0] << 24) | ((uint32_t)src[1] << 16) |
           ((uint32_t)src[2] << 8) | (uint32_t)src[3];
}

bool pack_and_write_swf_bimage(Movie &movie, const char *out_bimage_path, df_diag_list_t *diags)
{
    if (!out_bimage_path || !out_bimage_path[0]) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BIMAGE_PATH_EMPTY", "", 0,
                    "df_cook_swf requires non-empty out_atlas_bimage_path.");
        return false;
    }

    struct PackItem {
        size_t dict_idx;
        uint32_t bw;
        uint32_t bh;
        uint32_t bx;
        uint32_t by;
    };
    std::vector<PackItem> items;
    bool any_prepacked = false;
    for (size_t i = 0; i < movie.dict.size(); i++) {
        DictEntry &e = movie.dict[i];
        if (e.kind != DF_SWF_DICT_IMAGE || e.material_name != ".") continue;
        if (!e.raw_rgba.empty() && e.img_width > 0 && e.img_height > 0) {
            uint32_t bw = (e.img_width + 2u + 3u) / 4u;
            uint32_t bh = (e.img_height + 2u + 3u) / 4u;
            items.push_back({ i, bw, bh, 0u, 0u });
        } else if (e.img_width > 0 && e.img_height > 0) {
            any_prepacked = true;
        }
    }

    uint32_t pack_w = 128u;
    uint32_t pack_h = 4u;

    if (!items.empty()) {
        /* Sort taller sub-images first for tight shelf packing in 4x4 block units. */
        std::sort(items.begin(), items.end(), [](const PackItem &a, const PackItem &b) {
            if (a.bh != b.bh) return a.bh > b.bh;
            if (a.bw != b.bw) return a.bw > b.bw;
            return a.dict_idx < b.dict_idx;
        });

        uint64_t total_blocks = 0;
        uint32_t max_item_bw = 1u;
        for (const auto &it : items) {
            total_blocks += (uint64_t)it.bw * (uint64_t)it.bh;
            if (it.bw > max_item_bw) max_item_bw = it.bw;
        }
        uint32_t target_bw = std::max<uint32_t>(32u, max_item_bw);
        while ((uint64_t)target_bw * (uint64_t)target_bw < total_blocks && target_bw < 2048u) {
            target_bw = ((target_bw + 32u) + 31u) & ~31u;
        }
        if (target_bw > 2048u) target_bw = 2048u;

        uint32_t cur_x = 0u, cur_y = 0u, shelf_h = 0u;
        uint32_t used_bw = 0u, used_bh = 0u;
        for (auto &it : items) {
            if (cur_x > 0u && cur_x + it.bw > target_bw) {
                cur_y += shelf_h;
                cur_x = 0u;
                shelf_h = 0u;
            }
            if (cur_x + it.bw > 2048u || cur_y + it.bh > 2048u) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_ATLAS_OVERFLOW", out_bimage_path, 0,
                            "SWF bitmap atlas exceeds DOOM 2016 8192x8192 maximum dimensions.");
                return false;
            }
            it.bx = cur_x;
            it.by = cur_y;
            cur_x += it.bw;
            if (it.bh > shelf_h) shelf_h = it.bh;
            if (cur_x > used_bw) used_bw = cur_x;
            if (cur_y + it.bh > used_bh) used_bh = cur_y + it.bh;
        }

        pack_h = std::max<uint32_t>(4u, used_bh * 4u);
        pack_w = (std::max<uint32_t>(4u, used_bw * 4u) + 0x7Fu) & ~0x7Fu;
    } else if (any_prepacked) {
        pack_w = (std::max<uint32_t>(128u, movie.pack_image_width) + 0x7Fu) & ~0x7Fu;
        pack_h = (std::max<uint32_t>(4u, movie.pack_image_height) + 3u) & ~3u;
    }

    movie.pack_image_width = pack_w;
    movie.pack_image_height = pack_h;

    /* Initialize entire RGBA canvas with DOOM 2016 WriteSWFBitmaps red sentinel (255, 0, 0, 255). */
    std::vector<uint8_t> canvas((size_t)pack_w * (size_t)pack_h * 4u);
    for (size_t p = 0; p < (size_t)pack_w * (size_t)pack_h; p++) {
        canvas[p * 4u + 0u] = 255u;
        canvas[p * 4u + 1u] = 0u;
        canvas[p * 4u + 2u] = 0u;
        canvas[p * 4u + 3u] = 255u;
    }

    /* Normalize each sub-image per channel (max_c -> 255) and stamp with 1-texel clamped border. */
    for (const auto &it : items) {
        DictEntry &e = movie.dict[it.dict_idx];
        uint32_t w = e.img_width;
        uint32_t h = e.img_height;
        uint8_t max_c[4] = { 1u, 1u, 1u, 1u };
        for (size_t p = 0; p < (size_t)w * (size_t)h; p++) {
            for (int c = 0; c < 4; c++) {
                if (e.raw_rgba[p * 4u + (size_t)c] > max_c[c]) {
                    max_c[c] = e.raw_rgba[p * 4u + (size_t)c];
                }
            }
        }
        for (int c = 0; c < 4; c++) {
            e.channel_scale[c] = (float)max_c[c] / 255.0f;
        }
        e.atlas_offset_x = it.bx * 4u + 1u;
        e.atlas_offset_y = it.by * 4u + 1u;

        uint32_t span_w = it.bw * 4u;
        uint32_t span_h = it.bh * 4u;
        for (uint32_t dy = 0; dy < span_h; dy++) {
            int sy = (int)dy - 1;
            if (sy < 0) sy = 0;
            if (sy >= (int)h) sy = (int)h - 1;
            for (uint32_t dx = 0; dx < span_w; dx++) {
                int sx = (int)dx - 1;
                if (sx < 0) sx = 0;
                if (sx >= (int)w) sx = (int)w - 1;
                const uint8_t *src_px = &e.raw_rgba[((size_t)sy * w + (size_t)sx) * 4u];
                uint8_t *dst_px = &canvas[((size_t)(it.by * 4u + dy) * pack_w + (size_t)(it.bx * 4u + dx)) * 4u];
                for (int c = 0; c < 4; c++) {
                    dst_px[c] = (uint8_t)(((uint32_t)src_px[c] * 255u) / (uint32_t)max_c[c]);
                }
            }
        }
    }

    /* Encode FMT_DXT5 (BC3) blocks via rgbcx::encode_bc3 and serialize 62-byte BIM v7 header + mip0. */
    ensure_rgbcx_ready();
    uint32_t blocks_x = pack_w / 4u;
    uint32_t blocks_y = pack_h / 4u;
    size_t bc3_bytes = (size_t)blocks_x * (size_t)blocks_y * 16u;
    std::vector<uint8_t> bim(62u + bc3_bytes, 0u);

    put_be32(bim.data() + 0, movie.timestamp);
    put_be32(bim.data() + 4, DF_BIM_MAGIC_V7); /* 0x074D4942 */
    put_be32(bim.data() + 8, 0u);              /* TT_2D */
    put_be32(bim.data() + 12, pack_w);
    put_be32(bim.data() + 16, pack_h);
    put_be32(bim.data() + 20, 1u);             /* depth = 1 */
    put_be32(bim.data() + 24, 1u);             /* numLevels = 1 */
    put_be32(bim.data() + 28, 0u);             /* CFM_DEFAULT */
    bim[32] = (uint8_t)DF_BIM_FMT_DXT5;        /* format = 11 (FMT_DXT5) */
    bim[36] = 2u;                              /* TF_DEFAULT (linear, no mips) */
    bim[40] = 1u;                              /* TR_CLAMP */
    put_be32(bim.data() + 42, 0u);             /* level = 0 */
    put_be32(bim.data() + 46, 0u);             /* destZ = 0 */
    put_be32(bim.data() + 50, pack_w);
    put_be32(bim.data() + 54, pack_h);
    put_be32(bim.data() + 58, (uint32_t)bc3_bytes);

    uint8_t block_rgba[16 * 4];
    uint8_t *dst_bc3 = bim.data() + 62u;
    for (uint32_t by = 0; by < blocks_y; by++) {
        for (uint32_t bx = 0; bx < blocks_x; bx++) {
            for (uint32_t py = 0; py < 4u; py++) {
                const uint8_t *row = &canvas[((size_t)(by * 4u + py) * pack_w + (size_t)(bx * 4u)) * 4u];
                std::memcpy(block_rgba + py * 16u, row, 16u);
            }
            rgbcx::encode_bc3(10u, dst_bc3, block_rgba);
            dst_bc3 += 16u;
        }
    }

    FILE *f = nullptr;
    if (fopen_s(&f, out_bimage_path, "wb") != 0 || !f) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BIMAGE_WRITE_FAILED", out_bimage_path, 0,
                    "Could not open companion .bimage output file for writing.");
        return false;
    }
    size_t wrote = std::fwrite(bim.data(), 1, bim.size(), f);
    std::fclose(f);
    if (wrote != bim.size()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BIMAGE_WRITE_TRUNC", out_bimage_path, 0,
                    "Short write on companion .bimage output file.");
        return false;
    }
    return true;
}

} /* namespace df_swf */

extern "C" int df_decode_swf_bimage_rgba(const char *bimage_path, uint32_t *out_w, uint32_t *out_h,
                                         uint8_t **out_rgba, df_diag_list_t *diags)
{
    if (out_rgba) *out_rgba = nullptr;
    if (out_w) *out_w = 0;
    if (out_h) *out_h = 0;
    FILE *f = nullptr;
    if (!bimage_path || fopen_s(&f, bimage_path, "rb") != 0 || !f) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BIMAGE_READ_FAILED", bimage_path ? bimage_path : "", 0,
                    "Could not open .bimage file.");
        return 0;
    }
    std::fseek(f, 0, SEEK_END);
    long sz = std::ftell(f);
    std::fseek(f, 0, SEEK_SET);
    if (sz < 62) { std::fclose(f); return 0; }
    std::vector<uint8_t> raw((size_t)sz);
    if (std::fread(raw.data(), 1, raw.size(), f) != raw.size()) { std::fclose(f); return 0; }
    std::fclose(f);

    if (df_swf::get_be32(raw.data() + 4) != DF_BIM_MAGIC_V7 || raw[32] != DF_BIM_FMT_DXT5) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BIMAGE_NOT_DXT5", bimage_path, 0,
                    "Companion SWF .bimage must be BIM v7 FMT_DXT5 (11).");
        return 0;
    }
    uint32_t w = df_swf::get_be32(raw.data() + 12);
    uint32_t h = df_swf::get_be32(raw.data() + 16);
    uint32_t dsz = df_swf::get_be32(raw.data() + 58);
    if (w == 0 || h == 0 || (w % 4u) != 0u || (h % 4u) != 0u || 62u + (size_t)dsz > raw.size()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BIMAGE_BAD_DIMS", bimage_path, 0,
                    "Invalid dimensions or truncated payload in SWF .bimage.");
        return 0;
    }
    size_t rgba_bytes = bcn_rgba_size(w, h);
    uint8_t *rgba = (uint8_t *)std::malloc(rgba_bytes);
    if (!rgba) return 0;
    if (!bcn_decode_bc3(raw.data() + 62u, dsz, w, h, rgba)) {
        std::free(rgba);
        return 0;
    }
    if (out_w) *out_w = w;
    if (out_h) *out_h = h;
    if (out_rgba) *out_rgba = rgba; else std::free(rgba);
    return 1;
}

extern "C" int df_inspect_swf_bimage_file(const char *bimage_path, df_swf_bimage_info_t *out_info,
                                          uint8_t *out_texel0_rgba4, df_diag_list_t *diags)
{
    FILE *f = nullptr;
    if (!bimage_path || fopen_s(&f, bimage_path, "rb") != 0 || !f) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BIMAGE_READ_FAILED", bimage_path ? bimage_path : "", 0,
                    "Could not open .bimage file.");
        return 0;
    }
    std::fseek(f, 0, SEEK_END);
    long sz = std::ftell(f);
    std::fseek(f, 0, SEEK_SET);
    if (sz < 62) { std::fclose(f); return 0; }
    std::vector<uint8_t> raw((size_t)sz);
    if (std::fread(raw.data(), 1, raw.size(), f) != raw.size()) { std::fclose(f); return 0; }
    std::fclose(f);

    df_swf_bimage_info_t info{};
    info.magic = df_swf::get_be32(raw.data() + 4);
    info.texture_type = df_swf::get_be32(raw.data() + 8);
    info.width = df_swf::get_be32(raw.data() + 12);
    info.height = df_swf::get_be32(raw.data() + 16);
    info.mip_count = df_swf::get_be32(raw.data() + 24);
    info.format = raw[32];
    info.filter = raw[36];
    info.mip0_data_size = df_swf::get_be32(raw.data() + 58);

    if (info.magic != DF_BIM_MAGIC_V7 || info.format != DF_BIM_FMT_DXT5 ||
        info.width < 128u || (info.width & 0x7Fu) != 0u || info.height < 4u || (info.height & 3u) != 0u ||
        62u + (size_t)info.mip0_data_size != raw.size()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SWF_BIMAGE_CONTRACT_FAILED", bimage_path, 0,
                    "SWF .bimage failed BIM v7 FMT_DXT5 128-aligned contract.");
        return 0;
    }
    if (out_texel0_rgba4) {
        uint8_t block4x4[16 * 4];
        if (!bcn_decode_bc3(raw.data() + 62u, 16u, 4u, 4u, block4x4)) return 0;
        std::memcpy(out_texel0_rgba4, block4x4, 4u);
    }
    if (out_info) *out_info = info;
    return 1;
}
