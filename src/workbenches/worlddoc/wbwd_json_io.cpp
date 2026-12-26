/* wbwd_json_io.cpp -- Self-contained JSON DOM parser/serializer, non-destructive
 * .studio/recipes/rooms/<room>.module.json persistence, 3-way CST comment-preserving
 * .decl writer, transactional binary I/O, and Graphics-SDK fallback material provisioner.
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbwd_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>

namespace wbwd {

/* ---------------- JSON DOM Methods & Parser ---------------- */

const JsonVal *JsonVal::get(const char *key) const
{
    if (type != JType::Obj || !key) return nullptr;
    for (const auto &kv : obj) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

JsonVal *JsonVal::get_mut(const char *key)
{
    if (type != JType::Obj || !key) return nullptr;
    for (auto &kv : obj) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

std::string JsonVal::str_or(const char *key, const char *def_v) const
{
    const JsonVal *v = get(key);
    return (v && v->type == JType::Str) ? v->str : std::string(def_v ? def_v : "");
}

double JsonVal::num_or(const char *key, double def_v) const
{
    const JsonVal *v = get(key);
    if (!v) return def_v;
    if (v->type == JType::Num) return v->num;
    if (v->type == JType::Bool) return v->b ? 1.0 : 0.0;
    if (v->type == JType::Str && !v->str.empty()) return std::strtod(v->str.c_str(), nullptr);
    return def_v;
}

int JsonVal::int_or(const char *key, int def_v) const
{
    return static_cast<int>(std::llround(num_or(key, static_cast<double>(def_v))));
}

bool JsonVal::bool_or(const char *key, bool def_v) const
{
    const JsonVal *v = get(key);
    if (!v) return def_v;
    if (v->type == JType::Bool) return v->b;
    if (v->type == JType::Num) return v->num != 0.0;
    if (v->type == JType::Str) return v->str == "true" || v->str == "1";
    return def_v;
}

void JsonVal::set(const std::string &k, JsonVal v)
{
    type = JType::Obj;
    for (auto &kv : obj) {
        if (kv.first == k) {
            kv.second = std::move(v);
            return;
        }
    }
    obj.emplace_back(k, std::move(v));
}

void JsonVal::push(JsonVal v)
{
    type = JType::Arr;
    arr.push_back(std::move(v));
}

namespace {

struct JParser {
    const char *p = nullptr;

    void skip_ws() {
        while (*p && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')) ++p;
    }

    bool parse_str(std::string &out) {
        skip_ws();
        if (*p != '"') return false;
        ++p;
        out.clear();
        while (*p && *p != '"') {
            if (*p == '\\') {
                ++p;
                if (!*p) return false;
                switch (*p) {
                    case '"': out.push_back('"'); break;
                    case '\\': out.push_back('\\'); break;
                    case '/': out.push_back('/'); break;
                    case 'b': out.push_back('\b'); break;
                    case 'f': out.push_back('\f'); break;
                    case 'n': out.push_back('\n'); break;
                    case 'r': out.push_back('\r'); break;
                    case 't': out.push_back('\t'); break;
                    case 'u': {
                        unsigned code = 0;
                        for (int i = 0; i < 4 && p[1]; ++i) {
                            ++p;
                            char c = *p;
                            code <<= 4;
                            if (c >= '0' && c <= '9') code |= static_cast<unsigned>(c - '0');
                            else if (c >= 'a' && c <= 'f') code |= static_cast<unsigned>(10 + c - 'a');
                            else if (c >= 'A' && c <= 'F') code |= static_cast<unsigned>(10 + c - 'A');
                        }
                        out.push_back(code < 128u ? static_cast<char>(code) : '?');
                        break;
                    }
                    default: out.push_back(*p); break;
                }
            } else {
                out.push_back(*p);
            }
            ++p;
        }
        if (*p != '"') return false;
        ++p;
        return true;
    }

    bool parse_val(JsonVal &out) {
        skip_ws();
        if (!*p) return false;
        if (*p == '"') {
            out.type = JType::Str;
            return parse_str(out.str);
        }
        if (*p == '{') {
            ++p;
            out = JsonVal::make_obj();
            skip_ws();
            if (*p == '}') { ++p; return true; }
            while (*p) {
                std::string k;
                if (!parse_str(k)) return false;
                skip_ws();
                if (*p != ':') return false;
                ++p;
                JsonVal v;
                if (!parse_val(v)) return false;
                out.set(k, std::move(v));
                skip_ws();
                if (*p == ',') { ++p; continue; }
                if (*p == '}') { ++p; return true; }
                return false;
            }
            return false;
        }
        if (*p == '[') {
            ++p;
            out = JsonVal::make_arr();
            skip_ws();
            if (*p == ']') { ++p; return true; }
            while (*p) {
                JsonVal v;
                if (!parse_val(v)) return false;
                out.push(std::move(v));
                skip_ws();
                if (*p == ',') { ++p; continue; }
                if (*p == ']') { ++p; return true; }
                return false;
            }
            return false;
        }
        if (std::strncmp(p, "true", 4) == 0) { p += 4; out = JsonVal::make_bool(true); return true; }
        if (std::strncmp(p, "false", 5) == 0) { p += 5; out = JsonVal::make_bool(false); return true; }
        if (std::strncmp(p, "null", 4) == 0) { p += 4; out = JsonVal::make_null(); return true; }
        if (*p == '-' || (*p >= '0' && *p <= '9')) {
            char *endp = nullptr;
            double d = std::strtod(p, &endp);
            if (endp == p) return false;
            p = endp;
            out = JsonVal::make_num(d);
            return true;
        }
        return false;
    }
};

void append_escaped_json_str(std::string &out, const std::string &s)
{
    out.push_back('"');
    for (unsigned char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20u) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", static_cast<unsigned>(c));
                    out += buf;
                } else {
                    out.push_back(static_cast<char>(c));
                }
                break;
        }
    }
    out.push_back('"');
}

void stringify_rec(const JsonVal &v, bool pretty, int indent, std::string &out)
{
    auto pad = [&](int d) {
        if (pretty) out.append(static_cast<size_t>(d) * 2u, ' ');
    };
    switch (v.type) {
        case JType::Null: out += "null"; break;
        case JType::Bool: out += (v.b ? "true" : "false"); break;
        case JType::Num: {
            if (!std::isfinite(v.num)) {
                out += "0";
            } else {
                double iv = std::round(v.num);
                char buf[64];
                if (std::fabs(v.num - iv) < 1e-9 && std::fabs(iv) < 9e15) {
                    std::snprintf(buf, sizeof(buf), "%lld", static_cast<long long>(iv));
                } else {
                    std::snprintf(buf, sizeof(buf), "%.6g", v.num);
                }
                out += buf;
            }
            break;
        }
        case JType::Str:
            append_escaped_json_str(out, v.str);
            break;
        case JType::Arr: {
            if (v.arr.empty()) { out += "[]"; break; }
            out += pretty ? "[\n" : "[";
            for (size_t i = 0; i < v.arr.size(); ++i) {
                pad(indent + 1);
                stringify_rec(v.arr[i], pretty, indent + 1, out);
                if (i + 1u < v.arr.size()) out += ",";
                if (pretty) out += "\n";
            }
            pad(indent);
            out += "]";
            break;
        }
        case JType::Obj: {
            if (v.obj.empty()) { out += "{}"; break; }
            out += pretty ? "{\n" : "{";
            for (size_t i = 0; i < v.obj.size(); ++i) {
                pad(indent + 1);
                append_escaped_json_str(out, v.obj[i].first);
                out += pretty ? ": " : ":";
                stringify_rec(v.obj[i].second, pretty, indent + 1, out);
                if (i + 1u < v.obj.size()) out += ",";
                if (pretty) out += "\n";
            }
            pad(indent);
            out += "}";
            break;
        }
    }
}

void ensure_parent_dirs_win(const std::string &full_path)
{
    std::string tmp = full_path;
    for (size_t i = 0; i < tmp.size(); ++i) {
        if (tmp[i] == '/' || tmp[i] == '\\') {
            char save = tmp[i];
            tmp[i] = '\0';
            if (tmp.size() > 3 && std::strlen(tmp.c_str()) > 3) {
                CreateDirectoryA(tmp.c_str(), NULL);
            }
            tmp[i] = save;
        }
    }
}

bool write_raw_disk(const std::string &full_path, const uint8_t *bytes, size_t len)
{
    std::string win = full_path;
    for (char &c : win) if (c == '/') c = '\\';
    ensure_parent_dirs_win(win);
    FILE *fp = std::fopen(win.c_str(), "wb");
    if (!fp) return false;
    bool ok = (len == 0) || (std::fwrite(bytes, 1, len, fp) == len);
    std::fclose(fp);
    return ok;
}

std::string derive_valid_salt(const char *mod_dir)
{
    uint32_t h = 2166136261u;
    if (mod_dir) {
        for (const unsigned char *p = reinterpret_cast<const unsigned char *>(mod_dir); *p; ++p) {
            h = (h ^ *p) * 16777619u;
        }
    }
    static const char kAlpha[] = "abcdefghijklmnopqrstuvwxyz";
    static const char kAlnum[] = "abcdefghijklmnopqrstuvwxyz0123456789";
    char salt[9];
    salt[0] = kAlpha[h % 26u];
    for (int i = 1; i < 8; ++i) {
        h = h * 1664525u + 1013904223u;
        salt[i] = kAlnum[h % 36u];
    }
    salt[8] = '\0';
    if (std::strcmp(salt, "snapmap0") == 0) salt[7] = '1';
    return std::string(salt);
}

void read_f3(const JsonVal *arr_v, float dst[3])
{
    if (!arr_v || !arr_v->is_arr() || arr_v->arr.size() < 3u) return;
    for (int k = 0; k < 3; ++k) {
        if (arr_v->arr[k].is_num()) dst[k] = static_cast<float>(arr_v->arr[k].num);
    }
}

void read_f6(const JsonVal *arr_v, float dst[6])
{
    if (!arr_v || !arr_v->is_arr() || arr_v->arr.size() < 6u) return;
    for (int k = 0; k < 6; ++k) {
        if (arr_v->arr[k].is_num()) dst[k] = static_cast<float>(arr_v->arr[k].num);
    }
}

JsonVal make_f3(const float v[3])
{
    JsonVal a = JsonVal::make_arr();
    a.push(JsonVal::make_num(v[0]));
    a.push(JsonVal::make_num(v[1]));
    a.push(JsonVal::make_num(v[2]));
    return a;
}

JsonVal make_f6(const float v[6])
{
    JsonVal a = JsonVal::make_arr();
    for (int i = 0; i < 6; ++i) a.push(JsonVal::make_num(v[i]));
    return a;
}

void apply_rule_preset(SurfaceRule &sr)
{
    std::string up = sr.preset;
    for (char &c : up) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    if (up == "SHOOT_THROUGH" || up == "ACTORCLIP" || up == "0X18") {
        sr.preset = "SHOOT_THROUGH";
        sr.contents_mask = DF_BCM_CONTENTS_ACTORCLIP;
        sr.clear_solid_01 = true;
    } else if (up == "MONSTER_CLIP" || up == "MONSTERCLIP" || up == "0X10") {
        sr.preset = "MONSTER_CLIP";
        sr.contents_mask = DF_BCM_CONTENTS_MONSTERCLIP;
        sr.clear_solid_01 = true;
    } else if (up == "PLAYER_CLIP" || up == "PLAYERCLIP" || up == "0X08") {
        sr.preset = "PLAYER_CLIP";
        sr.contents_mask = DF_BCM_CONTENTS_PLAYERCLIP;
        sr.clear_solid_01 = true;
    } else if (up == "FLIGHT_VOLUME" || up == "TRIGGER" || up == "0X4000") {
        sr.preset = "FLIGHT_VOLUME";
        sr.contents_mask = DF_BCM_CONTENTS_TRIGGER;
        sr.clear_solid_01 = true;
        if (sr.emit_render_override < 0) sr.emit_render_override = 0;
    } else if (up == "VISUAL_ONLY" || up == "NONSOLID" || up == "0X00") {
        sr.preset = "VISUAL_ONLY";
        sr.contents_mask = 0u;
        sr.clear_solid_01 = true;
        if (sr.emit_render_override < 0) sr.emit_render_override = 1;
    } else if (up == "CLIP_ONLY_SHOOT_THROUGH") {
        sr.preset = "CLIP_ONLY_SHOOT_THROUGH";
        sr.contents_mask = DF_BCM_CONTENTS_ACTORCLIP;
        sr.clear_solid_01 = true;
        sr.emit_render_override = 0;
    } else if (up == "SOLID" || up == "0X01") {
        sr.preset = "SOLID";
        sr.contents_mask = DF_BCM_CONTENTS_SOLID;
        sr.clear_solid_01 = false;
    }
    sr.contents_mask &= ~DF_BCM_FORBIDDEN_MASK;
    if (sr.clear_solid_01) sr.contents_mask &= ~DF_BCM_CONTENTS_SOLID;
}

} /* namespace */

bool json_parse(const char *src, JsonVal &out)
{
    if (!src || !src[0]) {
        out = JsonVal::make_obj();
        return true;
    }
    JParser jp{ src };
    if (!jp.parse_val(out)) return false;
    jp.skip_ws();
    return *jp.p == '\0';
}

std::string json_stringify(const JsonVal &v, bool pretty, int indent)
{
    std::string out;
    out.reserve(512);
    stringify_rec(v, pretty, indent, out);
    if (pretty) out.push_back('\n');
    return out;
}

/* ---------------- File, CST, Undo & Material Provisioning ---------------- */

std::string wbwd_sanitize_stem(const std::string &raw)
{
    std::string base = raw;
    size_t s1 = base.find_last_of("/\\");
    if (s1 != std::string::npos) base = base.substr(s1 + 1u);
    size_t dot = base.find('.');
    if (dot != std::string::npos) base = base.substr(0, dot);

    std::string out;
    for (unsigned char c : base) {
        if (std::isalnum(c) || c == '_') out.push_back(static_cast<char>(std::tolower(c)));
        else if (c == '-' || c == ' ') out.push_back('_');
    }
    while (!out.empty() && out.front() == '_') out.erase(out.begin());
    while (!out.empty() && out.back() == '_') out.pop_back();
    return out.empty() ? std::string("custom_room") : out;
}

std::string wbwd_norm_slashes(const std::string &p)
{
    std::string out = p;
    for (char &c : out) if (c == '\\') c = '/';
    while (!out.empty() && out.front() == '/') out.erase(out.begin());
    return out;
}

std::string wbwd_join_path(const std::string &a, const std::string &b)
{
    if (a.empty()) return b;
    if (b.empty()) return a;
    if ((b.size() >= 2 && b[1] == ':') || b[0] == '\\' || b[0] == '/') {
        if (b.size() >= 2 && b[1] == ':') return b;
    }
    std::string out = a;
    if (out.back() != '\\' && out.back() != '/') out.push_back('\\');
    for (char c : b) out.push_back(c == '/' ? '\\' : c);
    return out;
}

bool wbwd_file_exists(const std::string &full_path)
{
    std::string win = full_path;
    for (char &c : win) if (c == '/') c = '\\';
    DWORD attr = GetFileAttributesA(win.c_str());
    return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

size_t wbwd_file_size_or_zero(const std::string &full_path)
{
    std::string win = full_path;
    for (char &c : win) if (c == '/') c = '\\';
    WIN32_FILE_ATTRIBUTE_DATA fad{};
    if (!GetFileAttributesExA(win.c_str(), GetFileExInfoStandard, &fad)) return 0u;
    if (fad.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) return 0u;
    return static_cast<size_t>((static_cast<uint64_t>(fad.nFileSizeHigh) << 32) | fad.nFileSizeLow);
}

bool wbwd_read_file(const std::string &full_path, std::vector<uint8_t> &out)
{
    out.clear();
    std::string win = full_path;
    for (char &c : win) if (c == '/') c = '\\';
    FILE *fp = std::fopen(win.c_str(), "rb");
    if (!fp) return false;
    std::fseek(fp, 0, SEEK_END);
    long sz = std::ftell(fp);
    std::rewind(fp);
    if (sz < 0) { std::fclose(fp); return false; }
    if (sz > 0) {
        out.resize(static_cast<size_t>(sz));
        if (std::fread(out.data(), 1, static_cast<size_t>(sz), fp) != static_cast<size_t>(sz)) {
            std::fclose(fp);
            out.clear();
            return false;
        }
    }
    std::fclose(fp);
    return true;
}

bool wbwd_read_text(const std::string &full_path, std::string &out)
{
    std::vector<uint8_t> raw;
    if (!wbwd_read_file(full_path, raw)) return false;
    out.assign(reinterpret_cast<const char *>(raw.data()), raw.size());
    return true;
}

bool wbwd_ensure_mod_scaffold(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBWD_BAD_MOD_DIR", "", 0, "WorldDoc requires a valid mod_dir.");
        return false;
    }
    if (!df_studio_ensure_layout(mod_dir, diags)) return false;

    std::string mj_path = wbwd_join_path(mod_dir, "mod.json");
    std::string mj_txt;
    if (wbwd_read_text(mj_path, mj_txt)) {
        JsonVal mj;
        if (json_parse(mj_txt.c_str(), mj) && mj.is_obj()) {
            const JsonVal *sp = mj.get("snapmap-plus");
            if (sp && sp->is_obj()) {
                std::string s = sp->str_or("salt");
                if (s.size() == 8u && s != "snapmap0" && (s[0] >= 'a' && s[0] <= 'z')) {
                    out_salt = s;
                    return true;
                }
            }
        }
    }

    out_salt = derive_valid_salt(mod_dir);
    JsonVal mj = JsonVal::make_obj();
    mj.set("name", JsonVal::make_str("Doomforge Custom World Module"));
    mj.set("author", JsonVal::make_str("Doomforge WorldDoc"));
    mj.set("version", JsonVal::make_str("1.0.0"));
    JsonVal sp = JsonVal::make_obj();
    sp.set("format", JsonVal::make_num(2));
    sp.set("salt", JsonVal::make_str(out_salt));
    mj.set("snapmap-plus", std::move(sp));
    std::string s = json_stringify(mj, true);
    if (!write_raw_disk(mj_path, reinterpret_cast<const uint8_t *>(s.data()), s.size())) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBWD_MOD_JSON_WRITE", "mod.json", 0, "Failed to write mod.json.");
        return false;
    }
    return true;
}

bool wbwd_write_cooked_decl(df_coedit_bus_t *bus, const char *mod_dir, const char *rel_path,
                            const std::string &cooked_text, int *out_conflicts, df_diag_list_t *diags)
{
    if (out_conflicts) *out_conflicts = 0;
    if (!mod_dir || !rel_path || !rel_path[0]) return false;

    std::string rel_norm = wbwd_norm_slashes(rel_path);
    std::string full_path = wbwd_join_path(mod_dir, rel_norm);
    bool existed_before = wbwd_file_exists(full_path);
    std::vector<uint8_t> prior_bytes;
    if (existed_before) {
        wbwd_read_file(full_path, prior_bytes);
    }

    int conflicts = 0;
    if (!df_ledger_merge_or_write_cooked(mod_dir, rel_norm.c_str(), cooked_text.c_str(), &conflicts, diags)) {
        return false;
    }
    if (out_conflicts) *out_conflicts = conflicts;

    std::vector<uint8_t> merged_bytes;
    if (!wbwd_read_file(full_path, merged_bytes)) {
        return false;
    }

    if (existed_before) {
        if (prior_bytes == merged_bytes) {
            return true;
        }
        write_raw_disk(full_path, prior_bytes.data(), prior_bytes.size());
    } else {
        DeleteFileA(full_path.c_str());
    }

    return df_coedit_write_transactional(bus, mod_dir, rel_norm.c_str(),
                                         merged_bytes.data(), merged_bytes.size(),
                                         "wb-worlddoc", diags) != 0;
}

bool wbwd_write_binary_transactional(df_coedit_bus_t *bus, const char *mod_dir, const char *rel_path,
                                     const uint8_t *bytes, size_t len, df_diag_list_t *diags)
{
    if (!mod_dir || !rel_path || !rel_path[0]) return false;
    std::string rel_norm = wbwd_norm_slashes(rel_path);
    std::string full_path = wbwd_join_path(mod_dir, rel_norm);
    std::vector<uint8_t> prior;
    if (wbwd_file_exists(full_path) && wbwd_read_file(full_path, prior)) {
        if (prior.size() == len && (len == 0u || std::memcmp(prior.data(), bytes, len) == 0)) {
            return true;
        }
    }
    return df_coedit_write_transactional(bus, mod_dir, rel_norm.c_str(), bytes, len, "wb-worlddoc", diags) != 0;
}

bool wbwd_delete_cooked_rel(df_coedit_bus_t *bus, const char *mod_dir, const char *rel_path, df_diag_list_t *diags)
{
    (void)bus;
    (void)diags;
    if (!mod_dir || !rel_path || !rel_path[0]) return false;
    std::string full_path = wbwd_join_path(mod_dir, rel_path);
    if (!wbwd_file_exists(full_path)) return false;
    return DeleteFileA(full_path.c_str()) != 0;
}

namespace {

uint16_t pack_rgb565(uint8_t r, uint8_t g, uint8_t b)
{
    uint16_t r5 = static_cast<uint16_t>((static_cast<unsigned>(r) * 31u + 127u) / 255u);
    uint16_t g6 = static_cast<uint16_t>((static_cast<unsigned>(g) * 63u + 127u) / 255u);
    uint16_t b5 = static_cast<uint16_t>((static_cast<unsigned>(b) * 31u + 127u) / 255u);
    return static_cast<uint16_t>((r5 << 11) | (g6 << 5) | b5);
}

void put_be32_u8(uint8_t *p, uint32_t v)
{
    p[0] = static_cast<uint8_t>(v >> 24);
    p[1] = static_cast<uint8_t>((v >> 16) & 0xFFu);
    p[2] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    p[3] = static_cast<uint8_t>(v & 0xFFu);
}

} /* namespace */

bool wbwd_ensure_mod_material(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                              const std::string &mat_stem, const uint8_t rgba_tint[4],
                              bool two_sided, df_diag_list_t *diags)
{
    std::string stem = wbwd_sanitize_stem(mat_stem);
    if (stem.empty()) return false;

    std::string img_rel = "images/" + stem + ".bimage";
    std::string mat_rel = "materials/" + stem + ".decl";

    if (!wbwd_file_exists(wbwd_join_path(mod_dir, img_rel))) {
        /* Valid 8x8 opaque BC3 (FMT_DXT5 = 11) BIM v7 texture */
        const uint32_t w = 8u, h = 8u, payload_sz = 64u;
        uint8_t buf[62u + 64u];
        std::memset(buf, 0, sizeof(buf));
        put_be32_u8(buf + 4u, 0x074D4942u); /* BIM v7 */
        put_be32_u8(buf + 16u, w);
        put_be32_u8(buf + 20u, h);
        put_be32_u8(buf + 24u, 1u);
        put_be32_u8(buf + 28u, 1u); /* 1 mip */
        buf[32] = 11u;              /* FMT_DXT5 */
        put_be32_u8(buf + 50u, w);
        put_be32_u8(buf + 54u, h);
        put_be32_u8(buf + 58u, payload_sz);

        uint16_t c565 = pack_rgb565(rgba_tint[0], rgba_tint[1], rgba_tint[2]);
        for (size_t blk = 0; blk < 4u; ++blk) {
            uint8_t *bp = buf + 62u + blk * 16u;
            bp[0] = 255u; /* opaque alpha0 */
            bp[1] = 255u; /* opaque alpha1 */
            bp[8] = static_cast<uint8_t>(c565 & 0xFFu);
            bp[9] = static_cast<uint8_t>((c565 >> 8) & 0xFFu);
            bp[10] = bp[8];
            bp[11] = bp[9];
        }
        if (!wbwd_write_binary_transactional(bus, mod_dir, img_rel.c_str(), buf, sizeof(buf), diags)) {
            return false;
        }
    }

    if (!wbwd_file_exists(wbwd_join_path(mod_dir, mat_rel))) {
        std::ostringstream ss;
        ss << "{\n"
           << "\ttype layered\n";
        if (two_sided) ss << "\ttwo_sided yes\n";
        ss << "\tlayer1 \"mods/" << salt << "/" << stem << ".tga\"\n"
           << "}\n";
        if (!wbwd_write_cooked_decl(bus, mod_dir, mat_rel.c_str(), ss.str(), nullptr, diags)) {
            return false;
        }
    }
    return true;
}

/* ---------------- Recipe JSON Serialization & Deserialization ---------------- */

std::string wbwd_recipe_rel_path(const std::string &room_name)
{
    return ".studio/recipes/rooms/" + wbwd_sanitize_stem(room_name) + ".module.json";
}

JsonVal wbwd_recipe_to_json(const WorldDocRecipe &r)
{
    JsonVal root = JsonVal::make_obj();
    root.set("schema", JsonVal::make_str("doomforge.worlddoc.v1"));
    root.set("room_name", JsonVal::make_str(r.room_name));
    root.set("display_name", JsonVal::make_str(r.display_name));
    root.set("theme", JsonVal::make_str(r.theme));

    /* Stage 1 */
    JsonVal s1 = JsonVal::make_obj();
    s1.set("source_path", JsonVal::make_str(r.source_path));
    s1.set("source_units", JsonVal::make_str(r.source_units));
    s1.set("custom_scale", JsonVal::make_num(r.custom_scale));
    s1.set("strip_caulk_nodraw", JsonVal::make_bool(r.strip_caulk_nodraw));
    s1.set("strip_legacy_fire_cards", JsonVal::make_bool(r.strip_legacy_fire_cards));
    s1.set("build_open_roof_sky_cap", JsonVal::make_bool(r.build_open_roof_sky_cap));
    s1.set("sky_material", JsonVal::make_str(r.sky_material));
    JsonVal remaps = JsonVal::make_arr();
    for (const auto &mr : r.material_remaps) {
        JsonVal m = JsonVal::make_obj();
        m.set("source_slot", JsonVal::make_str(mr.source_slot));
        m.set("target_material", JsonVal::make_str(mr.target_material));
        m.set("two_sided", JsonVal::make_bool(mr.two_sided));
        remaps.push(std::move(m));
    }
    s1.set("material_remaps", std::move(remaps));
    JsonVal fanchors = JsonVal::make_arr();
    for (const auto &fa : r.fire_anchors) {
        JsonVal f = JsonVal::make_obj();
        f.set("name", JsonVal::make_str(fa.name));
        f.set("origin", make_f3(fa.origin));
        f.set("fx_decl", JsonVal::make_str(fa.fx_decl));
        f.set("source_material", JsonVal::make_str(fa.source_material));
        fanchors.push(std::move(f));
    }
    s1.set("fire_anchors", std::move(fanchors));
    root.set("geometry", std::move(s1));

    /* Stage 2 */
    JsonVal s2 = JsonVal::make_obj();
    s2.set("snap_portals_512x256", JsonVal::make_bool(r.snap_portals_512x256));
    s2.set("expand_playable_bounds", JsonVal::make_bool(r.expand_playable_bounds));
    s2.set("playable_bounds_padding", JsonVal::make_num(r.playable_bounds_padding));
    JsonVal parr = JsonVal::make_arr();
    for (const auto &p : r.portals) {
        JsonVal pj = JsonVal::make_obj();
        pj.set("id", JsonVal::make_str(p.id));
        pj.set("yaw_deg", JsonVal::make_num(p.yaw_deg));
        pj.set("center_xyz", make_f3(p.center_xyz));
        pj.set("frame_width", JsonVal::make_num(p.frame_width));
        pj.set("clear_width", JsonVal::make_num(p.clear_width));
        pj.set("height", JsonVal::make_num(p.height));
        pj.set("approach_depth", JsonVal::make_num(p.approach_depth));
        pj.set("cut_csg", JsonVal::make_bool(p.cut_csg));
        parr.push(std::move(pj));
    }
    s2.set("portals", std::move(parr));
    root.set("portals_stage", std::move(s2));

    /* Stage 3 */
    JsonVal rarr = JsonVal::make_arr();
    for (const auto &sr : r.surface_rules) {
        JsonVal rj = JsonVal::make_obj();
        rj.set("id", JsonVal::make_str(sr.id));
        rj.set("match_kind", JsonVal::make_str(sr.match_kind));
        rj.set("pattern", JsonVal::make_str(sr.pattern));
        rj.set("preset", JsonVal::make_str(sr.preset));
        rj.set("contents_mask", JsonVal::make_num(static_cast<double>(sr.contents_mask)));
        rj.set("clear_solid_01", JsonVal::make_bool(sr.clear_solid_01));
        rj.set("emit_render_override", JsonVal::make_num(sr.emit_render_override));
        rj.set("floor_support", JsonVal::make_bool(sr.floor_support));
        rj.set("surface_type", JsonVal::make_num(static_cast<double>(sr.surface_type)));
        rarr.push(std::move(rj));
    }
    root.set("surface_rules", std::move(rarr));

    /* Stage 4 */
    JsonVal s4 = JsonVal::make_obj();
    s4.set("bake_all_8_aas_classes", JsonVal::make_bool(r.bake_all_8_aas_classes));
    JsonVal tarr = JsonVal::make_arr();
    for (const auto &tl : r.traversal_links) {
        JsonVal tj = JsonVal::make_obj();
        tj.set("name", JsonVal::make_str(tl.name));
        tj.set("kind", JsonVal::make_str(tl.kind));
        tj.set("start_xyz", make_f3(tl.start_xyz));
        tj.set("end_xyz", make_f3(tl.end_xyz));
        tj.set("bidirectional", JsonVal::make_bool(tl.bidirectional));
        tj.set("travel_time", JsonVal::make_num(tl.travel_time));
        tj.set("max_hull_radius", JsonVal::make_num(tl.max_hull_radius));
        tarr.push(std::move(tj));
    }
    s4.set("traversal_links", std::move(tarr));
    root.set("navigation", std::move(s4));

    /* Stage 5 */
    JsonVal s5 = JsonVal::make_obj();
    s5.set("default_reverb_bus", JsonVal::make_str(r.default_reverb_bus));
    s5.set("default_gun_environment", JsonVal::make_str(r.default_gun_environment));
    JsonVal zarr = JsonVal::make_arr();
    for (const auto &az : r.acoustic_zones) {
        JsonVal zj = JsonVal::make_obj();
        zj.set("name", JsonVal::make_str(az.name));
        zj.set("bounds", make_f6(az.bounds));
        zj.set("environment_slot", JsonVal::make_num(az.environment_slot));
        zj.set("reverb_bus", JsonVal::make_str(az.reverb_bus));
        zj.set("gun_environment", JsonVal::make_str(az.gun_environment));
        zarr.push(std::move(zj));
    }
    s5.set("acoustic_zones", std::move(zarr));
    root.set("acoustics", std::move(s5));

    /* Stage 6 */
    JsonVal s6 = JsonVal::make_obj();
    JsonVal fg = JsonVal::make_obj();
    fg.set("enabled", JsonVal::make_bool(r.fog_env.enabled));
    fg.set("fog_color_rgb", make_f3(r.fog_env.fog_color_rgb));
    fg.set("fog_density", JsonVal::make_num(r.fog_env.fog_density));
    fg.set("fog_start", JsonVal::make_num(r.fog_env.fog_start));
    fg.set("fog_end", JsonVal::make_num(r.fog_env.fog_end));
    fg.set("height_fog_density", JsonVal::make_num(r.fog_env.height_fog_density));
    fg.set("height_fog_falloff", JsonVal::make_num(r.fog_env.height_fog_falloff));
    fg.set("height_fog_base_z", JsonVal::make_num(r.fog_env.height_fog_base_z));
    fg.set("inscatter_color_rgb", make_f3(r.fog_env.inscatter_color_rgb));
    fg.set("inscatter_exponent", JsonVal::make_num(r.fog_env.inscatter_exponent));
    fg.set("bloom_scale", JsonVal::make_num(r.fog_env.bloom_scale));
    fg.set("exposure_min", JsonVal::make_num(r.fog_env.exposure_min));
    fg.set("exposure_max", JsonVal::make_num(r.fog_env.exposure_max));
    fg.set("skybox_linear_safe", JsonVal::make_bool(r.fog_env.skybox_linear_safe));
    s6.set("fog_env", std::move(fg));

    JsonVal darr = JsonVal::make_arr();
    for (const auto &dc : r.static_decals) {
        JsonVal dj = JsonVal::make_obj();
        dj.set("name", JsonVal::make_str(dc.name));
        dj.set("material", JsonVal::make_str(dc.material));
        dj.set("center_xyz", make_f3(dc.center_xyz));
        dj.set("normal_xyz", make_f3(dc.normal_xyz));
        JsonVal sxy = JsonVal::make_arr();
        sxy.push(JsonVal::make_num(dc.size_xy[0]));
        sxy.push(JsonVal::make_num(dc.size_xy[1]));
        dj.set("size_xy", std::move(sxy));
        dj.set("normal_offset_u", JsonVal::make_num(dc.normal_offset_u));
        dj.set("alpha_u8", JsonVal::make_num(dc.alpha_u8));
        darr.push(std::move(dj));
    }
    s6.set("static_decals", std::move(darr));

    JsonVal larr = JsonVal::make_arr();
    for (const auto &lt : r.authored_lights) {
        JsonVal lj = JsonVal::make_obj();
        lj.set("name", JsonVal::make_str(lt.name));
        lj.set("shape", JsonVal::make_num(lt.shape));
        lj.set("mobility", JsonVal::make_num(lt.mobility));
        lj.set("pos", make_f3(lt.pos));
        lj.set("dir", make_f3(lt.dir));
        lj.set("color_rgb", make_f3(lt.color_rgb));
        lj.set("radius", JsonVal::make_num(lt.radius));
        lj.set("spot_outer_deg", JsonVal::make_num(lt.spot_outer_deg));
        lj.set("spot_inner_deg", JsonVal::make_num(lt.spot_inner_deg));
        lj.set("cast_shadows", JsonVal::make_bool(lt.cast_shadows));
        lj.set("flickering", JsonVal::make_bool(lt.flickering));
        larr.push(std::move(lj));
    }
    s6.set("authored_lights", std::move(larr));

    JsonVal prarr = JsonVal::make_arr();
    for (const auto &pr : r.light_probes) {
        JsonVal pj = JsonVal::make_obj();
        pj.set("stem", JsonVal::make_str(pr.stem));
        pj.set("origin", make_f3(pr.origin));
        pj.set("influence_radius", JsonVal::make_num(pr.influence_radius));
        pj.set("active", JsonVal::make_bool(pr.active));
        prarr.push(std::move(pj));
    }
    s6.set("light_probes", std::move(prarr));

    JsonVal sparr = JsonVal::make_arr();
    for (const auto &sp : r.ambient_speakers) {
        JsonVal sj = JsonVal::make_obj();
        sj.set("name", JsonVal::make_str(sp.name));
        sj.set("event_name", JsonVal::make_str(sp.event_name));
        sj.set("origin", make_f3(sp.origin));
        sj.set("radius", JsonVal::make_num(sp.radius));
        sj.set("looping", JsonVal::make_bool(sp.looping));
        sj.set("active", JsonVal::make_bool(sp.active));
        sparr.push(std::move(sj));
    }
    s6.set("ambient_speakers", std::move(sparr));

    JsonVal pparr = JsonVal::make_arr();
    for (const auto &pp : r.static_props) {
        JsonVal pj = JsonVal::make_obj();
        pj.set("name", JsonVal::make_str(pp.name));
        pj.set("material", JsonVal::make_str(pp.material));
        pj.set("origin", make_f3(pp.origin));
        pj.set("half_extents", make_f3(pp.half_extents));
        pj.set("tri_count", JsonVal::make_num(pp.tri_count));
        pj.set("render_kb", JsonVal::make_num(pp.render_kb));
        pj.set("interactive", JsonVal::make_bool(pp.interactive));
        pj.set("fused_into_bmodel", JsonVal::make_bool(pp.fused_into_bmodel));
        pparr.push(std::move(pj));
    }
    s6.set("static_props", std::move(pparr));

    JsonVal varr = JsonVal::make_arr();
    for (const auto &vm : r.vista_meshes) {
        JsonVal vj = JsonVal::make_obj();
        vj.set("name", JsonVal::make_str(vm.name));
        vj.set("material", JsonVal::make_str(vm.material));
        vj.set("distance_from_walk_u", JsonVal::make_num(vm.distance_from_walk_u));
        vj.set("tri_count", JsonVal::make_num(vm.tri_count));
        vj.set("render_kb", JsonVal::make_num(vm.render_kb));
        vj.set("decimation_ratio", JsonVal::make_num(vm.decimation_ratio));
        vj.set("decimated", JsonVal::make_bool(vm.decimated));
        varr.push(std::move(vj));
    }
    s6.set("vista_meshes", std::move(varr));

    JsonVal earr = JsonVal::make_arr();
    for (const auto &ee : r.embedded_entities) {
        JsonVal ej = JsonVal::make_obj();
        ej.set("name", JsonVal::make_str(ee.name));
        ej.set("entity_def", JsonVal::make_str(ee.entity_def));
        ej.set("has_editor_template", JsonVal::make_bool(ee.has_editor_template));
        ej.set("network_static", JsonVal::make_bool(ee.network_static));
        ej.set("spawn_in_view", JsonVal::make_bool(ee.spawn_in_view));
        ej.set("layer_mask", JsonVal::make_num(ee.layer_mask));
        ej.set("origin", make_f3(ee.origin));
        earr.push(std::move(ej));
    }
    s6.set("embedded_entities", std::move(earr));
    root.set("lighting_budget", std::move(s6));

    JsonVal st = JsonVal::make_arr();
    for (int i = 0; i < 6; ++i) st.push(JsonVal::make_bool(r.stages_completed[i]));
    root.set("stages_completed", std::move(st));
    return root;
}

namespace {

void parse_fog_obj(const JsonVal *fg, FogEnvSpec &out)
{
    if (!fg || !fg->is_obj()) return;
    if (fg->get("enabled")) out.enabled = fg->bool_or("enabled", out.enabled);
    read_f3(fg->get("fog_color_rgb"), out.fog_color_rgb);
    if (fg->get("fog_density")) out.fog_density = static_cast<float>(fg->num_or("fog_density", out.fog_density));
    if (fg->get("fog_start")) out.fog_start = static_cast<float>(fg->num_or("fog_start", out.fog_start));
    if (fg->get("fog_end")) out.fog_end = static_cast<float>(fg->num_or("fog_end", out.fog_end));
    if (fg->get("height_fog_density")) out.height_fog_density = static_cast<float>(fg->num_or("height_fog_density", out.height_fog_density));
    if (fg->get("height_fog_falloff")) out.height_fog_falloff = static_cast<float>(fg->num_or("height_fog_falloff", out.height_fog_falloff));
    if (fg->get("height_fog_base_z")) out.height_fog_base_z = static_cast<float>(fg->num_or("height_fog_base_z", out.height_fog_base_z));
    read_f3(fg->get("inscatter_color_rgb"), out.inscatter_color_rgb);
    if (fg->get("inscatter_exponent")) out.inscatter_exponent = static_cast<float>(fg->num_or("inscatter_exponent", out.inscatter_exponent));
    if (fg->get("bloom_scale")) out.bloom_scale = static_cast<float>(fg->num_or("bloom_scale", out.bloom_scale));
    if (fg->get("exposure_min")) out.exposure_min = static_cast<float>(fg->num_or("exposure_min", out.exposure_min));
    if (fg->get("exposure_max")) out.exposure_max = static_cast<float>(fg->num_or("exposure_max", out.exposure_max));
    if (fg->get("skybox_linear_safe")) out.skybox_linear_safe = fg->bool_or("skybox_linear_safe", out.skybox_linear_safe);
}

void parse_portals_arr(const JsonVal *parr, std::vector<PortalSpec> &out)
{
    if (!parr || !parr->is_arr()) return;
    out.clear();
    for (size_t i = 0; i < parr->arr.size(); ++i) {
        const JsonVal &it = parr->arr[i];
        if (!it.is_obj()) continue;
        PortalSpec p;
        p.id = it.str_or("id");
        if (p.id.empty()) p.id = "portal_" + std::to_string(i);
        std::string dir = it.str_or("dir");
        if (!dir.empty()) {
            char d0 = static_cast<char>(std::toupper(static_cast<unsigned char>(dir[0])));
            if (d0 == 'E') p.yaw_deg = 0;
            else if (d0 == 'N') p.yaw_deg = 90;
            else if (d0 == 'W') p.yaw_deg = 180;
            else if (d0 == 'S') p.yaw_deg = 270;
        }
        if (it.get("yaw_deg")) p.yaw_deg = ((it.int_or("yaw_deg", p.yaw_deg) % 360) + 360) % 360;
        read_f3(it.get("center_xyz"), p.center_xyz);
        p.frame_width = static_cast<float>(it.num_or("frame_width", 512.0));
        p.clear_width = static_cast<float>(it.num_or("clear_width", 384.0));
        p.height = static_cast<float>(it.num_or("height", 256.0));
        p.approach_depth = static_cast<float>(it.num_or("approach_depth", 256.0));
        p.cut_csg = it.bool_or("cut_csg", true);
        out.push_back(std::move(p));
    }
}

void parse_surface_rules_arr(const JsonVal *rarr, std::vector<SurfaceRule> &out)
{
    if (!rarr || !rarr->is_arr()) return;
    out.clear();
    for (size_t i = 0; i < rarr->arr.size(); ++i) {
        const JsonVal &it = rarr->arr[i];
        if (!it.is_obj()) continue;
        SurfaceRule sr;
        sr.id = it.str_or("id");
        if (sr.id.empty()) sr.id = "rule_" + std::to_string(i);
        sr.match_kind = it.str_or("match_kind", "material");
        sr.pattern = it.str_or("pattern");
        sr.preset = it.str_or("preset", "");
        sr.floor_support = it.bool_or("floor_support", false);
        sr.emit_render_override = it.int_or("emit_render_override", -1);
        sr.surface_type = static_cast<uint32_t>(std::clamp(it.int_or("surface_type", 0), 0, 41));
        if (!sr.preset.empty()) {
            apply_rule_preset(sr);
        }
        if (it.get("contents_mask")) {
            sr.contents_mask = static_cast<uint32_t>(it.int_or("contents_mask", static_cast<int>(sr.contents_mask))) & ~DF_BCM_FORBIDDEN_MASK;
        }
        if (it.get("clear_solid_01")) {
            sr.clear_solid_01 = it.bool_or("clear_solid_01", sr.clear_solid_01);
        }
        if ((sr.contents_mask & DF_BCM_CONTENTS_ACTORCLIP) != 0u && sr.preset == "SHOOT_THROUGH") {
            sr.clear_solid_01 = true;
        }
        if (sr.clear_solid_01) sr.contents_mask &= ~DF_BCM_CONTENTS_SOLID;
        if (sr.preset.empty()) {
            if (sr.contents_mask == DF_BCM_CONTENTS_ACTORCLIP) sr.preset = "SHOOT_THROUGH";
            else if (sr.contents_mask == DF_BCM_CONTENTS_MONSTERCLIP) sr.preset = "MONSTER_CLIP";
            else if (sr.contents_mask == DF_BCM_CONTENTS_TRIGGER) sr.preset = "FLIGHT_VOLUME";
            else if (sr.contents_mask == 0u) sr.preset = "VISUAL_ONLY";
            else sr.preset = "SOLID";
        }
        if (!sr.pattern.empty()) out.push_back(std::move(sr));
    }
}

void parse_traversals_arr(const JsonVal *tarr, std::vector<TraversalLinkSpec> &out)
{
    if (!tarr || !tarr->is_arr()) return;
    out.clear();
    for (size_t i = 0; i < tarr->arr.size(); ++i) {
        const JsonVal &it = tarr->arr[i];
        if (!it.is_obj()) continue;
        TraversalLinkSpec tl;
        tl.name = it.str_or("name");
        if (tl.name.empty()) tl.name = "traversal_" + std::to_string(i);
        tl.kind = it.str_or("kind", "climb");
        read_f3(it.get("start_xyz"), tl.start_xyz);
        read_f3(it.get("end_xyz"), tl.end_xyz);
        tl.bidirectional = it.bool_or("bidirectional", false);
        tl.travel_time = static_cast<uint16_t>(std::clamp(it.int_or("travel_time", 90), 5, 5000));
        tl.max_hull_radius = static_cast<float>(it.num_or("max_hull_radius", 64.0));
        out.push_back(std::move(tl));
    }
}

void parse_zones_arr(const JsonVal *zarr, std::vector<AcousticZoneSpec> &out)
{
    if (!zarr || !zarr->is_arr()) return;
    out.clear();
    for (size_t i = 0; i < zarr->arr.size(); ++i) {
        const JsonVal &it = zarr->arr[i];
        if (!it.is_obj()) continue;
        AcousticZoneSpec az;
        az.name = it.str_or("name");
        if (az.name.empty()) az.name = "zone_" + std::to_string(i);
        read_f6(it.get("bounds"), az.bounds);
        az.environment_slot = static_cast<uint16_t>(std::clamp(it.int_or("environment_slot", static_cast<int>(i + 1u)), 0, 65535));
        az.reverb_bus = it.str_or("reverb_bus", "reverb_industrial_hall");
        az.gun_environment = it.str_or("gun_environment", "gun_indoor_medium");
        out.push_back(std::move(az));
    }
}

void parse_stage6_lists(const JsonVal *s6, WorldDocRecipe &r)
{
    if (!s6 || !s6->is_obj()) return;
    if (const JsonVal *fg = s6->get("fog_env")) parse_fog_obj(fg, r.fog_env);

    if (const JsonVal *darr = s6->get("static_decals"); darr && darr->is_arr()) {
        r.static_decals.clear();
        for (size_t i = 0; i < darr->arr.size(); ++i) {
            const JsonVal &it = darr->arr[i];
            if (!it.is_obj()) continue;
            StaticDecalSpec dc;
            dc.name = it.str_or("name", ("decal_" + std::to_string(i)).c_str());
            dc.material = it.str_or("material", "decal_warning");
            read_f3(it.get("center_xyz"), dc.center_xyz);
            read_f3(it.get("normal_xyz"), dc.normal_xyz);
            if (const JsonVal *sxy = it.get("size_xy"); sxy && sxy->is_arr() && sxy->arr.size() >= 2u) {
                dc.size_xy[0] = static_cast<float>(sxy->arr[0].num);
                dc.size_xy[1] = static_cast<float>(sxy->arr[1].num);
            }
            dc.normal_offset_u = static_cast<float>(it.num_or("normal_offset_u", 0.2));
            dc.alpha_u8 = static_cast<uint8_t>(std::clamp(it.int_or("alpha_u8", 255), 0, 255));
            r.static_decals.push_back(std::move(dc));
        }
    }

    if (const JsonVal *larr = s6->get("authored_lights"); larr && larr->is_arr()) {
        r.authored_lights.clear();
        for (size_t i = 0; i < larr->arr.size(); ++i) {
            const JsonVal &it = larr->arr[i];
            if (!it.is_obj()) continue;
            AuthoredLightSpec lt;
            lt.name = it.str_or("name", ("light_" + std::to_string(i)).c_str());
            lt.shape = std::clamp(it.int_or("shape", DF_LIGHT_SHAPE_POINT), 0, 3);
            lt.mobility = std::clamp(it.int_or("mobility", DF_LIGHT_MOB_STATIONARY_SHADOWED), 0, 3);
            read_f3(it.get("pos"), lt.pos);
            read_f3(it.get("dir"), lt.dir);
            read_f3(it.get("color_rgb"), lt.color_rgb);
            lt.radius = static_cast<float>(it.num_or("radius", 512.0));
            lt.spot_outer_deg = static_cast<float>(it.num_or("spot_outer_deg", 75.0));
            lt.spot_inner_deg = static_cast<float>(it.num_or("spot_inner_deg", 45.0));
            lt.cast_shadows = it.bool_or("cast_shadows", true);
            lt.flickering = it.bool_or("flickering", false);
            r.authored_lights.push_back(std::move(lt));
        }
    }

    if (const JsonVal *prarr = s6->get("light_probes"); prarr && prarr->is_arr()) {
        r.light_probes.clear();
        for (size_t i = 0; i < prarr->arr.size(); ++i) {
            const JsonVal &it = prarr->arr[i];
            if (!it.is_obj()) continue;
            LightProbeSpec pr;
            pr.stem = it.str_or("stem", ("probe_" + std::to_string(i)).c_str());
            read_f3(it.get("origin"), pr.origin);
            pr.influence_radius = static_cast<float>(it.num_or("influence_radius", 384.0));
            pr.active = it.bool_or("active", true);
            r.light_probes.push_back(std::move(pr));
        }
    }

    if (const JsonVal *sparr = s6->get("ambient_speakers"); sparr && sparr->is_arr()) {
        r.ambient_speakers.clear();
        for (size_t i = 0; i < sparr->arr.size(); ++i) {
            const JsonVal &it = sparr->arr[i];
            if (!it.is_obj()) continue;
            AmbientSpeakerSpec sp;
            sp.name = it.str_or("name", ("speaker_" + std::to_string(i)).c_str());
            sp.event_name = it.str_or("event_name", "play_amb_foundry_hum");
            read_f3(it.get("origin"), sp.origin);
            sp.radius = static_cast<float>(it.num_or("radius", 384.0));
            sp.looping = it.bool_or("looping", true);
            sp.active = it.bool_or("active", true);
            r.ambient_speakers.push_back(std::move(sp));
        }
    }

    if (const JsonVal *pparr = s6->get("static_props"); pparr && pparr->is_arr()) {
        r.static_props.clear();
        for (size_t i = 0; i < pparr->arr.size(); ++i) {
            const JsonVal &it = pparr->arr[i];
            if (!it.is_obj()) continue;
            StaticPropSpec pp;
            pp.name = it.str_or("name", ("prop_" + std::to_string(i)).c_str());
            pp.material = it.str_or("material", "_default");
            read_f3(it.get("origin"), pp.origin);
            read_f3(it.get("half_extents"), pp.half_extents);
            pp.tri_count = static_cast<uint32_t>(std::max(1, it.int_or("tri_count", 64)));
            pp.render_kb = static_cast<uint32_t>(std::max(1, it.int_or("render_kb", 128)));
            pp.interactive = it.bool_or("interactive", false);
            pp.fused_into_bmodel = it.bool_or("fused_into_bmodel", false);
            r.static_props.push_back(std::move(pp));
        }
    }

    if (const JsonVal *varr = s6->get("vista_meshes"); varr && varr->is_arr()) {
        r.vista_meshes.clear();
        for (size_t i = 0; i < varr->arr.size(); ++i) {
            const JsonVal &it = varr->arr[i];
            if (!it.is_obj()) continue;
            VistaMeshSpec vm;
            vm.name = it.str_or("name", ("vista_" + std::to_string(i)).c_str());
            vm.material = it.str_or("material", "_default");
            vm.distance_from_walk_u = static_cast<float>(it.num_or("distance_from_walk_u", 2048.0));
            vm.tri_count = static_cast<uint32_t>(std::max(1, it.int_or("tri_count", 100000)));
            vm.render_kb = static_cast<uint32_t>(std::max(1, it.int_or("render_kb", 50000)));
            vm.decimation_ratio = std::clamp(static_cast<float>(it.num_or("decimation_ratio", 0.08)), 0.02f, 0.50f);
            vm.decimated = it.bool_or("decimated", false);
            r.vista_meshes.push_back(std::move(vm));
        }
    }

    if (const JsonVal *earr = s6->get("embedded_entities"); earr && earr->is_arr()) {
        r.embedded_entities.clear();
        for (size_t i = 0; i < earr->arr.size(); ++i) {
            const JsonVal &it = earr->arr[i];
            if (!it.is_obj()) continue;
            EmbeddedEntitySpec ee;
            ee.name = it.str_or("name", ("entity_" + std::to_string(i)).c_str());
            ee.entity_def = it.str_or("entity_def", ee.name.c_str());
            ee.has_editor_template = it.bool_or("has_editor_template", false);
            ee.network_static = it.bool_or("network_static", false);
            ee.spawn_in_view = it.bool_or("spawn_in_view", false);
            ee.layer_mask = static_cast<uint32_t>(it.int_or("layer_mask", 1));
            read_f3(it.get("origin"), ee.origin);
            r.embedded_entities.push_back(std::move(ee));
        }
    }
}

} /* namespace */

void wbwd_recipe_from_json(const JsonVal &root, WorldDocRecipe &r)
{
    if (!root.is_obj()) return;
    if (root.get("room_name")) r.room_name = wbwd_sanitize_stem(root.str_or("room_name"));
    if (root.get("display_name")) r.display_name = root.str_or("display_name", r.display_name.c_str());
    if (root.get("theme")) r.theme = root.str_or("theme", r.theme.c_str());

    if (const JsonVal *s1 = root.get("geometry"); s1 && s1->is_obj()) {
        if (s1->get("source_path")) r.source_path = s1->str_or("source_path");
        if (s1->get("source_units")) r.source_units = s1->str_or("source_units", "doom_units");
        if (s1->get("custom_scale")) r.custom_scale = static_cast<float>(s1->num_or("custom_scale", 1.0));
        if (s1->get("strip_caulk_nodraw")) r.strip_caulk_nodraw = s1->bool_or("strip_caulk_nodraw", true);
        if (s1->get("strip_legacy_fire_cards")) r.strip_legacy_fire_cards = s1->bool_or("strip_legacy_fire_cards", true);
        if (s1->get("build_open_roof_sky_cap")) r.build_open_roof_sky_cap = s1->bool_or("build_open_roof_sky_cap", false);
        if (s1->get("sky_material")) r.sky_material = s1->str_or("sky_material");
        if (const JsonVal *rm = s1->get("material_remaps"); rm && rm->is_arr()) {
            r.material_remaps.clear();
            for (const auto &it : rm->arr) {
                if (!it.is_obj()) continue;
                MaterialRemapRule mr;
                mr.source_slot = it.str_or("source_slot");
                mr.target_material = it.str_or("target_material");
                mr.two_sided = it.bool_or("two_sided", false);
                if (!mr.source_slot.empty() && !mr.target_material.empty()) {
                    r.material_remaps.push_back(std::move(mr));
                }
            }
        }
        if (const JsonVal *fa = s1->get("fire_anchors"); fa && fa->is_arr()) {
            r.fire_anchors.clear();
            for (const auto &it : fa->arr) {
                if (!it.is_obj()) continue;
                FireEmitterAnchor f;
                f.name = it.str_or("name");
                read_f3(it.get("origin"), f.origin);
                f.fx_decl = it.str_or("fx_decl");
                f.source_material = it.str_or("source_material");
                r.fire_anchors.push_back(std::move(f));
            }
        }
    }

    if (const JsonVal *s2 = root.get("portals_stage"); s2 && s2->is_obj()) {
        if (s2->get("snap_portals_512x256")) r.snap_portals_512x256 = s2->bool_or("snap_portals_512x256", true);
        if (s2->get("expand_playable_bounds")) r.expand_playable_bounds = s2->bool_or("expand_playable_bounds", true);
        if (s2->get("playable_bounds_padding")) r.playable_bounds_padding = static_cast<float>(s2->num_or("playable_bounds_padding", 16.0));
        if (const JsonVal *pa = s2->get("portals")) parse_portals_arr(pa, r.portals);
    }

    if (const JsonVal *sr = root.get("surface_rules")) parse_surface_rules_arr(sr, r.surface_rules);

    if (const JsonVal *s4 = root.get("navigation"); s4 && s4->is_obj()) {
        if (s4->get("bake_all_8_aas_classes")) r.bake_all_8_aas_classes = s4->bool_or("bake_all_8_aas_classes", true);
        if (const JsonVal *ta = s4->get("traversal_links")) parse_traversals_arr(ta, r.traversal_links);
    }

    if (const JsonVal *s5 = root.get("acoustics"); s5 && s5->is_obj()) {
        if (s5->get("default_reverb_bus")) r.default_reverb_bus = s5->str_or("default_reverb_bus", r.default_reverb_bus.c_str());
        if (s5->get("default_gun_environment")) r.default_gun_environment = s5->str_or("default_gun_environment", r.default_gun_environment.c_str());
        if (const JsonVal *za = s5->get("acoustic_zones")) parse_zones_arr(za, r.acoustic_zones);
    }

    if (const JsonVal *s6 = root.get("lighting_budget")) parse_stage6_lists(s6, r);

    if (const JsonVal *st = root.get("stages_completed"); st && st->is_arr()) {
        for (size_t i = 0; i < 6u && i < st->arr.size(); ++i) {
            r.stages_completed[i] = (st->arr[i].type == JType::Bool) ? st->arr[i].b : (st->arr[i].num != 0.0);
        }
    }
}

void wbwd_apply_params_to_recipe(const JsonVal *params, WorldDocRecipe &r)
{
    if (!params || !params->is_obj()) return;

    /* Allow both nested recipe sub-objects and flat top-level parameter overrides */
    wbwd_recipe_from_json(*params, r);
    if (const JsonVal *rec = params->get("recipe"); rec && rec->is_obj()) {
        wbwd_recipe_from_json(*rec, r);
    }

    if (params->get("source_path")) r.source_path = params->str_or("source_path");
    if (params->get("source_units")) r.source_units = params->str_or("source_units", r.source_units.c_str());
    if (params->get("custom_scale")) r.custom_scale = static_cast<float>(params->num_or("custom_scale", r.custom_scale));
    if (params->get("strip_caulk_nodraw")) r.strip_caulk_nodraw = params->bool_or("strip_caulk_nodraw", r.strip_caulk_nodraw);
    if (params->get("strip_legacy_fire_cards")) r.strip_legacy_fire_cards = params->bool_or("strip_legacy_fire_cards", r.strip_legacy_fire_cards);
    if (params->get("build_open_roof_sky_cap")) r.build_open_roof_sky_cap = params->bool_or("build_open_roof_sky_cap", r.build_open_roof_sky_cap);
    if (params->get("sky_material")) r.sky_material = params->str_or("sky_material", r.sky_material.c_str());

    if (const JsonVal *rm = params->get("material_remaps"); rm && rm->is_arr()) {
        r.material_remaps.clear();
        for (const auto &it : rm->arr) {
            if (!it.is_obj()) continue;
            MaterialRemapRule mr;
            mr.source_slot = it.str_or("source_slot");
            mr.target_material = it.str_or("target_material");
            mr.two_sided = it.bool_or("two_sided", false);
            if (!mr.source_slot.empty() && !mr.target_material.empty()) {
                r.material_remaps.push_back(std::move(mr));
            }
        }
    }

    if (params->get("snap_portals_512x256")) r.snap_portals_512x256 = params->bool_or("snap_portals_512x256", r.snap_portals_512x256);
    if (params->get("expand_playable_bounds")) r.expand_playable_bounds = params->bool_or("expand_playable_bounds", r.expand_playable_bounds);
    if (params->get("playable_bounds_padding")) r.playable_bounds_padding = static_cast<float>(params->num_or("playable_bounds_padding", r.playable_bounds_padding));
    if (const JsonVal *pa = params->get("portals")) parse_portals_arr(pa, r.portals);
    if (const JsonVal *sr = params->get("surface_rules")) parse_surface_rules_arr(sr, r.surface_rules);
    if (params->get("bake_all_8_aas_classes")) r.bake_all_8_aas_classes = params->bool_or("bake_all_8_aas_classes", r.bake_all_8_aas_classes);
    if (const JsonVal *ta = params->get("traversal_links")) parse_traversals_arr(ta, r.traversal_links);
    if (params->get("default_reverb_bus")) r.default_reverb_bus = params->str_or("default_reverb_bus", r.default_reverb_bus.c_str());
    if (params->get("default_gun_environment")) r.default_gun_environment = params->str_or("default_gun_environment", r.default_gun_environment.c_str());
    if (const JsonVal *za = params->get("acoustic_zones")) parse_zones_arr(za, r.acoustic_zones);

    parse_stage6_lists(params, r);
}

bool wbwd_load_or_init_recipe(const char *mod_dir, const std::string &room_name,
                              const JsonVal *params, WorldDocRecipe &out_recipe, df_diag_list_t *diags)
{
    (void)diags;
    out_recipe = WorldDocRecipe{};
    std::string stem = wbwd_sanitize_stem(room_name);
    out_recipe.room_name = stem;
    out_recipe.display_name = stem;

    std::string rec_full = wbwd_join_path(mod_dir, wbwd_recipe_rel_path(stem));
    std::string txt;
    if (wbwd_read_text(rec_full, txt)) {
        JsonVal dom;
        if (json_parse(txt.c_str(), dom) && dom.is_obj()) {
            wbwd_recipe_from_json(dom, out_recipe);
            out_recipe.room_name = stem;
        }
    } else {
        /* Auto-discover default room source in .studio/sources/rooms/ or .studio/sources/world/ */
        const std::string exts[5] = { ".map", ".obj", ".glb", ".gltf", ".fbx" };
        const std::string dirs[2] = { ".studio/sources/rooms/", ".studio/sources/world/" };
        for (const auto &d : dirs) {
            for (const auto &e : exts) {
                std::string cand = d + stem + e;
                if (wbwd_file_exists(wbwd_join_path(mod_dir, cand))) {
                    out_recipe.source_path = cand;
                    break;
                }
            }
            if (!out_recipe.source_path.empty()) break;
        }
    }

    wbwd_apply_params_to_recipe(params, out_recipe);
    out_recipe.room_name = stem;
    return true;
}

bool wbwd_save_recipe_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                    const WorldDocRecipe &recipe, df_diag_list_t *diags)
{
    std::string rel = wbwd_recipe_rel_path(recipe.room_name);
    std::string txt = json_stringify(wbwd_recipe_to_json(recipe), true);
    return wbwd_write_cooked_decl(bus, mod_dir, rel.c_str(), txt, nullptr, diags);
}

JsonVal wbwd_list_rooms_json(const char *mod_dir)
{
    std::vector<std::string> stems;
    auto add_unique = [&](const std::string &s) {
        std::string cl = wbwd_sanitize_stem(s);
        if (cl.empty()) return;
        for (const auto &ex : stems) if (ex == cl) return;
        stems.push_back(cl);
    };

    auto scan_dir = [&](const std::string &rel_dir, const char *req_suffix) {
        std::string pat = wbwd_join_path(mod_dir, rel_dir) + "\\*";
        WIN32_FIND_DATAA fd;
        HANDLE h = FindFirstFileA(pat.c_str(), &fd);
        if (h == INVALID_HANDLE_VALUE) return;
        do {
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
            std::string fn = fd.cFileName;
            if (req_suffix && req_suffix[0]) {
                size_t sl = std::strlen(req_suffix);
                if (fn.size() <= sl || _stricmp(fn.c_str() + fn.size() - sl, req_suffix) != 0) continue;
            }
            add_unique(fn);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    };

    if (mod_dir && mod_dir[0]) {
        scan_dir(".studio\\recipes\\rooms", ".module.json");
        scan_dir(".studio\\sources\\rooms", "");
        scan_dir("map-modules", ".decl");
    }

    JsonVal arr = JsonVal::make_arr();
    for (const auto &st : stems) {
        JsonVal item = JsonVal::make_obj();
        item.set("room_name", JsonVal::make_str(st));
        item.set("recipe_path", JsonVal::make_str(wbwd_recipe_rel_path(st)));
        item.set("has_recipe", JsonVal::make_bool(wbwd_file_exists(wbwd_join_path(mod_dir, wbwd_recipe_rel_path(st)))));
        item.set("has_module_decl", JsonVal::make_bool(wbwd_file_exists(wbwd_join_path(mod_dir, "map-modules/" + st + ".decl"))));
        arr.push(std::move(item));
    }
    return arr;
}

int wbwd_parse_stage_index(const JsonVal *params, const char *action_fallback)
{
    auto match_name = [](const std::string &s) -> int {
        if (s == "1" || s == "geometry" || s == "stage_geometry") return 1;
        if (s == "2" || s == "portals" || s == "stage_portals") return 2;
        if (s == "3" || s == "collision" || s == "stage_collision") return 3;
        if (s == "4" || s == "navigation" || s == "stage_navigation") return 4;
        if (s == "5" || s == "acoustics" || s == "stage_acoustics") return 5;
        if (s == "6" || s == "lighting" || s == "stage_lighting") return 6;
        return 0;
    };
    if (params && params->is_obj()) {
        if (const JsonVal *sv = params->get("stage")) {
            if (sv->is_num()) {
                int n = static_cast<int>(std::llround(sv->num));
                if (n >= 1 && n <= 6) return n;
            } else if (sv->is_str()) {
                int n = match_name(sv->str);
                if (n >= 1 && n <= 6) return n;
            }
        }
    }
    if (action_fallback) {
        int n = match_name(action_fallback);
        if (n >= 1 && n <= 6) return n;
    }
    return 0;
}

} /* namespace wbwd */
