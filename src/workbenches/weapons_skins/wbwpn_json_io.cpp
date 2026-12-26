/* wbwpn_json_io.cpp -- RFC 8259 JSON DOM, 3D right-handed Z-up quaternion/matrix
 * math primitives, mod/studio layout helpers, and lossless 3-way CST + CoEdit
 * transactional writers for the Weapons & MP Player Skins Workbench.
 * Pure 7-bit ASCII.
 */
#include "wbwpn_internal.h"

#include <algorithm>
#include <cctype>

namespace wbwpn {

/* =========================================================================
 * 1. JVal Accessors & Mutators
 * ========================================================================= */

const JVal *JVal::get(const char *key) const
{
    if (type != JType::Object || !key) return nullptr;
    for (const auto &kv : obj) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

JVal *JVal::get_mut(const char *key)
{
    if (type != JType::Object || !key) return nullptr;
    for (auto &kv : obj) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

std::string JVal::str_or(const char *key, const char *def_val) const
{
    const JVal *v = get(key);
    if (v && v->type == JType::String) return v->str;
    return def_val ? def_val : "";
}

std::string JVal::str_or(const char *key, const std::string &def_val) const
{
    const JVal *v = get(key);
    if (v && v->type == JType::String) return v->str;
    return def_val;
}

double JVal::num_or(const char *key, double def_val) const
{
    const JVal *v = get(key);
    if (v && v->type == JType::Number) return v->num;
    if (v && v->type == JType::String && !v->str.empty()) {
        char *endp = nullptr;
        double parsed = std::strtod(v->str.c_str(), &endp);
        if (endp && endp != v->str.c_str()) return parsed;
    }
    return def_val;
}

int64_t JVal::int_or(const char *key, int64_t def_val) const
{
    const JVal *v = get(key);
    if (v && v->type == JType::Number) {
        return v->is_int ? v->i64 : static_cast<int64_t>(std::llround(v->num));
    }
    if (v && v->type == JType::String && !v->str.empty()) {
        char *endp = nullptr;
        long long parsed = std::strtoll(v->str.c_str(), &endp, 10);
        if (endp && endp != v->str.c_str()) return static_cast<int64_t>(parsed);
    }
    return def_val;
}

bool JVal::bool_or(const char *key, bool def_val) const
{
    const JVal *v = get(key);
    if (v && v->type == JType::Bool) return v->b;
    if (v && v->type == JType::Number) return v->num != 0.0;
    if (v && v->type == JType::String) {
        if (_stricmp(v->str.c_str(), "true") == 0 || v->str == "1") return true;
        if (_stricmp(v->str.c_str(), "false") == 0 || v->str == "0") return false;
    }
    return def_val;
}

void JVal::set(const std::string &key, JVal val)
{
    if (type != JType::Object) {
        type = JType::Object;
        obj.clear();
    }
    for (auto &kv : obj) {
        if (kv.first == key) {
            kv.second = std::move(val);
            return;
        }
    }
    obj.emplace_back(key, std::move(val));
}

void JVal::push(JVal val)
{
    if (type != JType::Array) {
        type = JType::Array;
        arr.clear();
    }
    arr.push_back(std::move(val));
}

/* =========================================================================
 * 2. RFC 8259 JSON Parser & Serializer
 * ========================================================================= */

namespace {

struct JParser {
    const char *s = nullptr;
    size_t len = 0;
    size_t pos = 0;
    int depth = 0;
    std::string err;

    void skip_ws() {
        while (pos < len) {
            unsigned char c = static_cast<unsigned char>(s[pos]);
            if (c == ' ' || c == '\t' || c == '\r' || c == '\n') {
                pos++;
            } else {
                break;
            }
        }
    }

    bool fail(const char *msg) {
        if (err.empty()) {
            char buf[192];
            std::snprintf(buf, sizeof(buf), "JSON parse error at byte %zu: %s", pos, msg);
            err = buf;
        }
        return false;
    }

    bool parse_hex4(uint32_t &out_u) {
        if (pos + 4 > len) return fail("truncated \\uXXXX escape");
        uint32_t v = 0;
        for (int i = 0; i < 4; ++i) {
            char c = s[pos++];
            uint32_t d = 0;
            if (c >= '0' && c <= '9') d = static_cast<uint32_t>(c - '0');
            else if (c >= 'a' && c <= 'f') d = static_cast<uint32_t>(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') d = static_cast<uint32_t>(c - 'A' + 10);
            else return fail("invalid hex digit in \\uXXXX");
            v = (v << 4) | d;
        }
        out_u = v;
        return true;
    }

    static void append_utf8(std::string &out, uint32_t cp) {
        if (cp <= 0x7Fu) {
            out.push_back(static_cast<char>(cp));
        } else if (cp <= 0x7FFu) {
            out.push_back(static_cast<char>(0xC0u | (cp >> 6)));
            out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
        } else if (cp <= 0xFFFFu) {
            out.push_back(static_cast<char>(0xE0u | (cp >> 12)));
            out.push_back(static_cast<char>(0x80u | ((cp >> 6) & 0x3Fu)));
            out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
        } else if (cp <= 0x10FFFFu) {
            out.push_back(static_cast<char>(0xF0u | (cp >> 18)));
            out.push_back(static_cast<char>(0x80u | ((cp >> 12) & 0x3Fu)));
            out.push_back(static_cast<char>(0x80u | ((cp >> 6) & 0x3Fu)));
            out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
        }
    }

    bool parse_string(std::string &out) {
        out.clear();
        if (pos >= len || s[pos] != '"') return fail("expected '\"'");
        pos++;
        while (pos < len) {
            char c = s[pos++];
            if (c == '"') return true;
            if (static_cast<unsigned char>(c) < 0x20u) return fail("unescaped control character in string");
            if (c == '\\') {
                if (pos >= len) return fail("unterminated escape sequence");
                char e = s[pos++];
                switch (e) {
                case '"': out.push_back('"'); break;
                case '\\': out.push_back('\\'); break;
                case '/': out.push_back('/'); break;
                case 'b': out.push_back('\b'); break;
                case 'f': out.push_back('\f'); break;
                case 'n': out.push_back('\n'); break;
                case 'r': out.push_back('\r'); break;
                case 't': out.push_back('\t'); break;
                case 'u': {
                    uint32_t cp = 0;
                    if (!parse_hex4(cp)) return false;
                    if (cp >= 0xD800u && cp <= 0xDBFFu && pos + 6 <= len && s[pos] == '\\' && s[pos + 1] == 'u') {
                        pos += 2;
                        uint32_t low = 0;
                        if (!parse_hex4(low)) return false;
                        if (low >= 0xDC00u && low <= 0xDFFFu) {
                            cp = 0x10000u + (((cp - 0xD800u) << 10) | (low - 0xDC00u));
                        }
                    }
                    append_utf8(out, cp);
                    break;
                }
                default:
                    return fail("unknown string escape");
                }
            } else {
                out.push_back(c);
            }
        }
        return fail("unclosed string literal");
    }

    bool parse_value(JVal &out) {
        if (depth > 64) return fail("maximum JSON nesting depth exceeded");
        skip_ws();
        if (pos >= len) return fail("unexpected end of JSON");
        char c = s[pos];
        if (c == '{') {
            pos++;
            depth++;
            out = JVal::make_obj();
            skip_ws();
            if (pos < len && s[pos] == '}') {
                pos++;
                depth--;
                return true;
            }
            for (;;) {
                skip_ws();
                std::string key;
                if (!parse_string(key)) return false;
                skip_ws();
                if (pos >= len || s[pos] != ':') return fail("expected ':' after object key");
                pos++;
                JVal child;
                if (!parse_value(child)) return false;
                out.set(key, std::move(child));
                skip_ws();
                if (pos < len && s[pos] == ',') {
                    pos++;
                    continue;
                }
                if (pos < len && s[pos] == '}') {
                    pos++;
                    depth--;
                    return true;
                }
                return fail("expected ',' or '}' in object");
            }
        }
        if (c == '[') {
            pos++;
            depth++;
            out = JVal::make_arr();
            skip_ws();
            if (pos < len && s[pos] == ']') {
                pos++;
                depth--;
                return true;
            }
            for (;;) {
                JVal elem;
                if (!parse_value(elem)) return false;
                out.push(std::move(elem));
                skip_ws();
                if (pos < len && s[pos] == ',') {
                    pos++;
                    continue;
                }
                if (pos < len && s[pos] == ']') {
                    pos++;
                    depth--;
                    return true;
                }
                return fail("expected ',' or ']' in array");
            }
        }
        if (c == '"') {
            std::string str;
            if (!parse_string(str)) return false;
            out = JVal::make_str(str);
            return true;
        }
        if (c == 't' && pos + 4 <= len && std::memcmp(s + pos, "true", 4) == 0) {
            pos += 4;
            out = JVal::make_bool(true);
            return true;
        }
        if (c == 'f' && pos + 5 <= len && std::memcmp(s + pos, "false", 5) == 0) {
            pos += 5;
            out = JVal::make_bool(false);
            return true;
        }
        if (c == 'n' && pos + 4 <= len && std::memcmp(s + pos, "null", 4) == 0) {
            pos += 4;
            out = JVal::make_null();
            return true;
        }
        if (c == '-' || (c >= '0' && c <= '9')) {
            size_t start = pos;
            if (s[pos] == '-') pos++;
            if (pos >= len || !(s[pos] >= '0' && s[pos] <= '9')) return fail("malformed number");
            while (pos < len && s[pos] >= '0' && s[pos] <= '9') pos++;
            bool has_frac = false;
            if (pos < len && s[pos] == '.') {
                has_frac = true;
                pos++;
                if (pos >= len || !(s[pos] >= '0' && s[pos] <= '9')) return fail("malformed decimal fraction");
                while (pos < len && s[pos] >= '0' && s[pos] <= '9') pos++;
            }
            if (pos < len && (s[pos] == 'e' || s[pos] == 'E')) {
                has_frac = true;
                pos++;
                if (pos < len && (s[pos] == '+' || s[pos] == '-')) pos++;
                if (pos >= len || !(s[pos] >= '0' && s[pos] <= '9')) return fail("malformed exponent");
                while (pos < len && s[pos] >= '0' && s[pos] <= '9') pos++;
            }
            std::string tok(s + start, pos - start);
            if (!has_frac && tok.size() <= 18) {
                char *ep = nullptr;
                long long iv = std::strtoll(tok.c_str(), &ep, 10);
                if (ep && *ep == '\0') {
                    out = JVal::make_int(static_cast<int64_t>(iv));
                    return true;
                }
            }
            char *ep = nullptr;
            double dv = std::strtod(tok.c_str(), &ep);
            if (!ep || *ep != '\0' || !std::isfinite(dv)) return fail("number out of range");
            out = JVal::make_num(dv);
            return true;
        }
        return fail("unexpected token");
    }
};

void dump_escaped_string(std::string &out, const std::string &s)
{
    static const char hex[] = "0123456789abcdef";
    out.push_back('"');
    for (unsigned char c : s) {
        switch (c) {
        case '"':  out += "\\\""; break;
        case '\\': out += "\\\\"; break;
        case '\b': out += "\\b"; break;
        case '\f': out += "\\f"; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        default:
            if (c < 0x20u || c > 0x7Eu) {
                char u[7] = { '\\', 'u', '0', '0', hex[c >> 4], hex[c & 15u], '\0' };
                out += u;
            } else {
                out.push_back(static_cast<char>(c));
            }
            break;
        }
    }
    out.push_back('"');
}

void dump_rec(std::string &out, const JVal &v, bool pretty, int indent)
{
    auto pad = [&](int d) {
        if (pretty) out.append(static_cast<size_t>(d) * 2u, ' ');
    };
    switch (v.type) {
    case JType::Null:
        out += "null";
        break;
    case JType::Bool:
        out += v.b ? "true" : "false";
        break;
    case JType::Number: {
        char buf[64];
        if (v.is_int) {
            std::snprintf(buf, sizeof(buf), "%lld", static_cast<long long>(v.i64));
        } else {
            double d = std::isfinite(v.num) ? v.num : 0.0;
            if (std::fabs(d) < 1e-12) d = 0.0;
            std::snprintf(buf, sizeof(buf), "%.6f", d);
            /* Trim redundant trailing zeros after decimal point while keeping at least 1 fractional digit if desired, or clean integer-like */
            char *dot = std::strchr(buf, '.');
            if (dot) {
                char *end = buf + std::strlen(buf) - 1;
                while (end > dot + 1 && *end == '0') *end-- = '\0';
            }
        }
        out += buf;
        break;
    }
    case JType::String:
        dump_escaped_string(out, v.str);
        break;
    case JType::Array:
        if (v.arr.empty()) {
            out += "[]";
            break;
        }
        out.push_back('[');
        if (pretty) out.push_back('\n');
        for (size_t i = 0; i < v.arr.size(); ++i) {
            pad(indent + 1);
            dump_rec(out, v.arr[i], pretty, indent + 1);
            if (i + 1 < v.arr.size()) out.push_back(',');
            if (pretty) out.push_back('\n');
        }
        pad(indent);
        out.push_back(']');
        break;
    case JType::Object:
        if (v.obj.empty()) {
            out += "{}";
            break;
        }
        out.push_back('{');
        if (pretty) out.push_back('\n');
        for (size_t i = 0; i < v.obj.size(); ++i) {
            pad(indent + 1);
            dump_escaped_string(out, v.obj[i].first);
            out += pretty ? ": " : ":";
            dump_rec(out, v.obj[i].second, pretty, indent + 1);
            if (i + 1 < v.obj.size()) out.push_back(',');
            if (pretty) out.push_back('\n');
        }
        pad(indent);
        out.push_back('}');
        break;
    }
}

} /* namespace */

bool json_parse(const char *text, JVal &out_val, std::string *out_err)
{
    if (!text || !text[0]) {
        out_val = JVal::make_obj();
        return true;
    }
    size_t len = std::strlen(text);
    if (len >= 3 &&
        static_cast<unsigned char>(text[0]) == 0xEFu &&
        static_cast<unsigned char>(text[1]) == 0xBBu &&
        static_cast<unsigned char>(text[2]) == 0xBFu) {
        text += 3;
        len -= 3;
    }
    JParser p;
    p.s = text;
    p.len = len;
    if (!p.parse_value(out_val)) {
        if (out_err) *out_err = p.err;
        return false;
    }
    p.skip_ws();
    if (p.pos != p.len) {
        if (out_err) *out_err = "trailing characters after JSON root value";
        return false;
    }
    return true;
}

std::string json_dump(const JVal &val, bool pretty)
{
    std::string out;
    out.reserve(512);
    dump_rec(out, val, pretty, 0);
    if (pretty) out.push_back('\n');
    return out;
}

char *json_to_malloc(const JVal &val, bool pretty)
{
    std::string s = json_dump(val, pretty);
    char *buf = static_cast<char *>(std::malloc(s.size() + 1));
    if (buf) std::memcpy(buf, s.c_str(), s.size() + 1);
    return buf;
}

/* =========================================================================
 * 3. 3D Vector, idQuat & Matrix Math (DOOM 2016 Right-Handed Z-Up)
 * ========================================================================= */

Vec3d v3_add(Vec3d a, Vec3d b) { return Vec3d{a.x + b.x, a.y + b.y, a.z + b.z}; }
Vec3d v3_sub(Vec3d a, Vec3d b) { return Vec3d{a.x - b.x, a.y - b.y, a.z - b.z}; }
Vec3d v3_scale(Vec3d a, double s) { return Vec3d{a.x * s, a.y * s, a.z * s}; }
double v3_dot(Vec3d a, Vec3d b) { return a.x * b.x + a.y * b.y + a.z * b.z; }

Vec3d v3_cross(Vec3d a, Vec3d b)
{
    return Vec3d{
        a.y * b.z - a.z * b.y,
        a.z * b.x - a.x * b.z,
        a.x * b.y - a.y * b.x
    };
}

double v3_len(Vec3d a) { return std::sqrt(v3_dot(a, a)); }

Vec3d v3_norm(Vec3d a, Vec3d fallback)
{
    double l = v3_len(a);
    return (l > 1e-12) ? v3_scale(a, 1.0 / l) : fallback;
}

Quatd quat_canonical_norm(Quatd q)
{
    double n = std::sqrt(q.x * q.x + q.y * q.y + q.z * q.z + q.w * q.w);
    if (n < 1e-12) return Quatd{0.0, 0.0, 0.0, 1.0};
    double inv = 1.0 / n;
    q.x *= inv; q.y *= inv; q.z *= inv; q.w *= inv;
    /* idQuat::ToCQuat hemisphere convention: canonicalize w >= 0 */
    if (q.w < 0.0) {
        q.x = -q.x; q.y = -q.y; q.z = -q.z; q.w = -q.w;
    }
    return q;
}

Quatd quat_conjugate(Quatd q)
{
    return quat_canonical_norm(Quatd{-q.x, -q.y, -q.z, q.w});
}

Quatd quat_mul(Quatd a, Quatd b)
{
    Quatd r;
    r.w = a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z;
    r.x = a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y;
    r.y = a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x;
    r.z = a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w;
    return quat_canonical_norm(r);
}

Mat3d quat_to_mat3(Quatd q_in)
{
    Quatd q = quat_canonical_norm(q_in);
    double xx = q.x * q.x, yy = q.y * q.y, zz = q.z * q.z;
    double xy = q.x * q.y, xz = q.x * q.z, yz = q.y * q.z;
    double wx = q.w * q.x, wy = q.w * q.y, wz = q.w * q.z;

    Mat3d r;
    r.m[0] = 1.0 - 2.0 * (yy + zz);
    r.m[1] = 2.0 * (xy - wz);
    r.m[2] = 2.0 * (xz + wy);

    r.m[3] = 2.0 * (xy + wz);
    r.m[4] = 1.0 - 2.0 * (xx + zz);
    r.m[5] = 2.0 * (yz - wx);

    r.m[6] = 2.0 * (xz - wy);
    r.m[7] = 2.0 * (yz + wx);
    r.m[8] = 1.0 - 2.0 * (xx + yy);
    return r;
}

Quatd mat3_to_quat(const Mat3d &r)
{
    double tr = r.m[0] + r.m[4] + r.m[8];
    Quatd q;
    if (tr > 0.0) {
        double s = std::sqrt(tr + 1.0) * 2.0;
        q.w = 0.25 * s;
        q.x = (r.m[7] - r.m[5]) / s;
        q.y = (r.m[2] - r.m[6]) / s;
        q.z = (r.m[3] - r.m[1]) / s;
    } else if (r.m[0] > r.m[4] && r.m[0] > r.m[8]) {
        double s = std::sqrt(1.0 + r.m[0] - r.m[4] - r.m[8]) * 2.0;
        q.w = (r.m[7] - r.m[5]) / s;
        q.x = 0.25 * s;
        q.y = (r.m[1] + r.m[3]) / s;
        q.z = (r.m[2] + r.m[6]) / s;
    } else if (r.m[4] > r.m[8]) {
        double s = std::sqrt(1.0 + r.m[4] - r.m[0] - r.m[8]) * 2.0;
        q.w = (r.m[2] - r.m[6]) / s;
        q.x = (r.m[1] + r.m[3]) / s;
        q.y = 0.25 * s;
        q.z = (r.m[5] + r.m[7]) / s;
    } else {
        double s = std::sqrt(1.0 + r.m[8] - r.m[0] - r.m[4]) * 2.0;
        q.w = (r.m[3] - r.m[1]) / s;
        q.x = (r.m[2] + r.m[6]) / s;
        q.y = (r.m[5] + r.m[7]) / s;
        q.z = 0.25 * s;
    }
    return quat_canonical_norm(q);
}

Vec3d mat3_mul_vec(const Mat3d &r, Vec3d v)
{
    return Vec3d{
        r.m[0] * v.x + r.m[1] * v.y + r.m[2] * v.z,
        r.m[3] * v.x + r.m[4] * v.y + r.m[5] * v.z,
        r.m[6] * v.x + r.m[7] * v.y + r.m[8] * v.z
    };
}

Mat3d mat3_transpose(const Mat3d &r)
{
    Mat3d t;
    t.m[0] = r.m[0]; t.m[1] = r.m[3]; t.m[2] = r.m[6];
    t.m[3] = r.m[1]; t.m[4] = r.m[4]; t.m[5] = r.m[7];
    t.m[6] = r.m[2]; t.m[7] = r.m[5]; t.m[8] = r.m[8];
    return t;
}

Mat3d mat3_mul(const Mat3d &a, const Mat3d &b)
{
    Mat3d out{};
    for (int r = 0; r < 3; ++r) {
        for (int c = 0; c < 3; ++c) {
            out.m[r * 3 + c] =
                a.m[r * 3 + 0] * b.m[0 * 3 + c] +
                a.m[r * 3 + 1] * b.m[1 * 3 + c] +
                a.m[r * 3 + 2] * b.m[2 * 3 + c];
        }
    }
    return out;
}

Mat3d pyr_deg_to_mat3(double pitch_deg, double yaw_deg, double roll_deg)
{
    double p = pitch_deg * kDegToRad;
    double y = yaw_deg * kDegToRad;
    double r = roll_deg * kDegToRad;

    double cp = std::cos(p), sp = std::sin(p);
    double cy = std::cos(y), sy = std::sin(y);
    double cr = std::cos(r), sr = std::sin(r);

    /* R = Rz(yaw) * Ry(pitch) * Rx(roll) */
    Mat3d m;
    m.m[0] = cy * cp;
    m.m[1] = cy * sp * sr - sy * cr;
    m.m[2] = cy * sp * cr + sy * sr;

    m.m[3] = sy * cp;
    m.m[4] = sy * sp * sr + cy * cr;
    m.m[5] = sy * sp * cr - cy * sr;

    m.m[6] = -sp;
    m.m[7] = cp * sr;
    m.m[8] = cp * cr;
    return m;
}

Vec3d mat3_to_pyr_deg(const Mat3d &r)
{
    double sp = std::clamp(-r.m[6], -1.0, 1.0);
    double pitch = std::asin(sp);
    double cp = std::cos(pitch);
    double yaw = 0.0;
    double roll = 0.0;
    if (std::fabs(cp) > 1e-6) {
        yaw = std::atan2(r.m[3], r.m[0]);
        roll = std::atan2(r.m[7], r.m[8]);
    } else {
        yaw = std::atan2(-r.m[1], r.m[4]);
        roll = 0.0;
    }
    return Vec3d{ pitch * kRadToDeg, yaw * kRadToDeg, roll * kRadToDeg };
}

Quatd pyr_deg_to_quat(double pitch_deg, double yaw_deg, double roll_deg)
{
    return mat3_to_quat(pyr_deg_to_mat3(pitch_deg, yaw_deg, roll_deg));
}

Mat4d mat4_from_trs_d(Vec3d t, Quatd q, Vec3d s)
{
    Mat3d r = quat_to_mat3(q);
    Mat4d m{};
    m.m[0]  = r.m[0] * s.x; m.m[1]  = r.m[1] * s.y; m.m[2]  = r.m[2] * s.z; m.m[3]  = t.x;
    m.m[4]  = r.m[3] * s.x; m.m[5]  = r.m[4] * s.y; m.m[6]  = r.m[5] * s.z; m.m[7]  = t.y;
    m.m[8]  = r.m[6] * s.x; m.m[9]  = r.m[7] * s.y; m.m[10] = r.m[8] * s.z; m.m[11] = t.z;
    m.m[12] = 0.0;          m.m[13] = 0.0;          m.m[14] = 0.0;          m.m[15] = 1.0;
    return m;
}

Mat4d mat4_mul_d(const Mat4d &a, const Mat4d &b)
{
    Mat4d out{};
    for (int r = 0; r < 4; ++r) {
        for (int c = 0; c < 4; ++c) {
            out.m[r * 4 + c] =
                a.m[r * 4 + 0] * b.m[0 * 4 + c] +
                a.m[r * 4 + 1] * b.m[1 * 4 + c] +
                a.m[r * 4 + 2] * b.m[2 * 4 + c] +
                a.m[r * 4 + 3] * b.m[3 * 4 + c];
        }
    }
    return out;
}

Vec3d mat4_transform_point_d(const Mat4d &m, Vec3d p)
{
    return Vec3d{
        m.m[0] * p.x + m.m[1] * p.y + m.m[2]  * p.z + m.m[3],
        m.m[4] * p.x + m.m[5] * p.y + m.m[6]  * p.z + m.m[7],
        m.m[8] * p.x + m.m[9] * p.y + m.m[10] * p.z + m.m[11]
    };
}

/* =========================================================================
 * 4. Filesystem, Salt, & Transactional CST + CoEdit Writers
 * ========================================================================= */

std::string to_lower_ascii(const std::string &s)
{
    std::string out = s;
    for (char &c : out) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return out;
}

std::string sanitize_slug(const std::string &raw, const char *fallback)
{
    std::string out;
    for (char c : raw) {
        char lc = (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c;
        if ((lc >= 'a' && lc <= 'z') || (lc >= '0' && lc <= '9') || lc == '_' || lc == '-') {
            out.push_back(lc);
        } else if (lc == ' ' || lc == '.') {
            if (!out.empty() && out.back() != '_') out.push_back('_');
        }
    }
    while (!out.empty() && (out.back() == '_' || out.back() == '-')) out.pop_back();
    while (!out.empty() && (out.front() == '_' || out.front() == '-')) out.erase(out.begin());
    if (out.empty()) out = fallback ? fallback : "custom_item";
    return out;
}

std::string normalize_rel_path(const std::string &rel)
{
    std::string out;
    out.reserve(rel.size());
    for (char c : rel) {
        char sc = (c == '\\') ? '/' : c;
        if (sc == '/' && !out.empty() && out.back() == '/') continue;
        out.push_back(sc);
    }
    while (!out.empty() && out.front() == '/') out.erase(out.begin());
    return out;
}

std::string join_win_path(const std::string &dir, const std::string &rel)
{
    std::string out = dir;
    for (char &c : out) if (c == '/') c = '\\';
    while (!out.empty() && out.back() == '\\') out.pop_back();
    std::string r = normalize_rel_path(rel);
    for (char &c : r) if (c == '/') c = '\\';
    if (!r.empty()) {
        out.push_back('\\');
        out += r;
    }
    return out;
}

bool file_exists_abs(const std::string &abs_path)
{
    DWORD attr = GetFileAttributesA(abs_path.c_str());
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

bool file_exists_rel(const char *mod_dir, const std::string &rel)
{
    if (!mod_dir || !mod_dir[0] || rel.empty()) return false;
    return file_exists_abs(join_win_path(mod_dir, rel));
}

bool read_file_bytes_abs(const std::string &abs_path, std::vector<uint8_t> &out)
{
    out.clear();
    FILE *fp = std::fopen(abs_path.c_str(), "rb");
    if (!fp) return false;
    if (std::fseek(fp, 0, SEEK_END) != 0) { std::fclose(fp); return false; }
    long sz = std::ftell(fp);
    if (sz < 0) { std::fclose(fp); return false; }
    std::fseek(fp, 0, SEEK_SET);
    out.resize(static_cast<size_t>(sz));
    if (sz > 0) {
        size_t got = std::fread(out.data(), 1, static_cast<size_t>(sz), fp);
        if (got != static_cast<size_t>(sz)) {
            std::fclose(fp);
            out.clear();
            return false;
        }
    }
    std::fclose(fp);
    return true;
}

bool read_file_text_rel(const char *mod_dir, const std::string &rel, std::string &out)
{
    out.clear();
    if (!mod_dir || !mod_dir[0] || rel.empty()) return false;
    std::vector<uint8_t> bytes;
    if (!read_file_bytes_abs(join_win_path(mod_dir, rel), bytes)) return false;
    out.assign(reinterpret_cast<const char *>(bytes.data()), bytes.size());
    return true;
}

static void ensure_parent_dirs_abs(const std::string &abs_file)
{
    std::string tmp = abs_file;
    for (size_t i = 0; i < tmp.size(); ++i) {
        if (tmp[i] == '\\' || tmp[i] == '/') {
            if (i == 2 && tmp[1] == ':') continue;
            char sv = tmp[i];
            tmp[i] = '\0';
            if (!tmp.empty()) CreateDirectoryA(tmp.c_str(), nullptr);
            tmp[i] = sv;
        }
    }
}

static bool write_raw_bytes_abs(const std::string &abs_file, const void *data, size_t len)
{
    ensure_parent_dirs_abs(abs_file);
    FILE *fp = std::fopen(abs_file.c_str(), "wb");
    if (!fp) return false;
    size_t nw = len ? std::fwrite(data, 1, len, fp) : 0;
    std::fclose(fp);
    return nw == len;
}

void list_dir_files_rel(const char *mod_dir, const char *rel_dir, const char *suffix_ci,
                        std::vector<std::string> &out_rels)
{
    out_rels.clear();
    if (!mod_dir || !mod_dir[0]) return;
    std::string base = rel_dir && rel_dir[0] ? normalize_rel_path(rel_dir) : "";
    std::string dir_abs = base.empty() ? std::string(mod_dir) : join_win_path(mod_dir, base);
    std::string pat = dir_abs + "\\*";

    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    size_t sfx_len = suffix_ci ? std::strlen(suffix_ci) : 0;
    do {
        if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
        std::string fn = fd.cFileName;
        if (sfx_len > 0) {
            if (fn.size() < sfx_len) continue;
            if (_stricmp(fn.c_str() + (fn.size() - sfx_len), suffix_ci) != 0) continue;
        }
        out_rels.push_back(base.empty() ? fn : (base + "/" + fn));
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    std::sort(out_rels.begin(), out_rels.end());
}

static std::string derive_deterministic_salt(const char *mod_dir)
{
    /* 8-char salt matching mb_spell_salt_char: first char [a-z], remaining 7 chars [a-z0-9] */
    uint32_t h = 2166136261u;
    for (const char *p = mod_dir ? mod_dir : "doomforge"; *p; ++p) {
        unsigned char c = static_cast<unsigned char>(*p);
        if (c >= 'A' && c <= 'Z') c = static_cast<unsigned char>(c - 'A' + 'a');
        h = (h ^ c) * 16777619u;
    }
    static const char alpha[] = "abcdefghijklmnopqrstuvwxyz";
    static const char alnum[] = "abcdefghijklmnopqrstuvwxyz0123456789";
    char salt[9];
    salt[0] = alpha[h % 26u];
    for (int i = 1; i < 8; ++i) {
        h = (h ^ static_cast<uint32_t>(i * 73u)) * 16777619u;
        salt[i] = alnum[h % 36u];
    }
    salt[8] = '\0';
    return std::string(salt);
}

std::string ensure_mod_and_studio(const char *mod_dir, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) return "dfwpns01";
    df_studio_ensure_layout(mod_dir, diags);

    std::string recipes_wpn = join_win_path(mod_dir, ".studio/recipes/weapons/.keep");
    ensure_parent_dirs_abs(recipes_wpn);
    std::string recipes_skn = join_win_path(mod_dir, ".studio/recipes/skins/.keep");
    ensure_parent_dirs_abs(recipes_skn);

    std::string mj_text;
    if (read_file_text_rel(mod_dir, "mod.json", mj_text)) {
        JVal mj;
        if (json_parse(mj_text.c_str(), mj)) {
            const JVal *sp = mj.get("snapmap-plus");
            if (sp && sp->is_obj()) {
                std::string s = sp->str_or("salt", "");
                if (s.size() == 8) return s;
            }
        }
    } else {
        std::string salt = derive_deterministic_salt(mod_dir);
        JVal mj = JVal::make_obj();
        mj.set("name", JVal::make_cstr("Doomforge Weapons & Skins Mod"));
        mj.set("author", JVal::make_cstr("Doomforge Studio"));
        JVal sp = JVal::make_obj();
        sp.set("format", JVal::make_int(2));
        sp.set("salt", JVal::make_str(salt));
        mj.set("snapmap-plus", std::move(sp));
        std::string dumped = json_dump(mj, true);
        write_raw_bytes_abs(join_win_path(mod_dir, "mod.json"), dumped.data(), dumped.size());
        return salt;
    }
    return derive_deterministic_salt(mod_dir);
}

bool write_recipe_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                const std::string &rel_path, const JVal &recipe_obj,
                                const char *actor, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) return false;
    ensure_mod_and_studio(mod_dir, diags);
    std::string norm_rel = normalize_rel_path(rel_path);
    std::string dumped = json_dump(recipe_obj, true);
    return df_coedit_write_transactional(bus, mod_dir, norm_rel.c_str(),
                                         reinterpret_cast<const unsigned char *>(dumped.data()),
                                         dumped.size(),
                                         actor ? actor : "wb_weapons_skins",
                                         diags) == 1;
}

bool write_cooked_merged_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                       const std::string &rel_path,
                                       const std::string &cooked_text,
                                       const char *actor,
                                       int *out_conflicts,
                                       df_diag_list_t *diags)
{
    if (out_conflicts) *out_conflicts = 0;
    if (!mod_dir || !mod_dir[0] || rel_path.empty()) return false;
    ensure_mod_and_studio(mod_dir, diags);

    std::string norm_rel = normalize_rel_path(rel_path);
    std::string abs_path = join_win_path(mod_dir, norm_rel);

    /* 1. Snapshot exact pre-cook disk state so Ctrl+Z undo journal records true prior bytes */
    std::vector<uint8_t> prior_bytes;
    bool had_prior = read_file_bytes_abs(abs_path, prior_bytes);

    /* 2. Run 3-way CST Ledger merge (updates .studio/cook-state.json baseline & merges hand edits/comments) */
    int conflicts = 0;
    if (!df_ledger_merge_or_write_cooked(mod_dir, norm_rel.c_str(), cooked_text.c_str(), &conflicts, diags)) {
        return false;
    }
    if (out_conflicts) *out_conflicts = conflicts;

    /* 3. Read back merged result, restore pre-write file state, and commit via df_coedit_write_transactional */
    std::vector<uint8_t> merged_bytes;
    if (!read_file_bytes_abs(abs_path, merged_bytes)) {
        merged_bytes.assign(cooked_text.begin(), cooked_text.end());
    }
    if (had_prior) {
        write_raw_bytes_abs(abs_path, prior_bytes.data(), prior_bytes.size());
    } else {
        DeleteFileA(abs_path.c_str());
    }

    return df_coedit_write_transactional(bus, mod_dir, norm_rel.c_str(),
                                         merged_bytes.data(), merged_bytes.size(),
                                         actor ? actor : "wb_weapons_skins",
                                         diags) == 1;
}

} /* namespace wbwpn */
