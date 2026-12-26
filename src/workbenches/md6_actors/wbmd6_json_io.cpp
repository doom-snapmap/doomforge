/* wbmd6_json_io.cpp -- RFC 8259 JSON parser/serializer, .studio/recipes/actors/<name>.md6doc.json
 * persistence, and comment-preserving 3-way CST + transactional undo/coedit writer.
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbmd6_internal.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace wbmd6 {

/* ---------------- String & Path Utilities ---------------- */

std::string wbmd6_to_lower(const std::string &s)
{
    std::string r = s;
    for (char &c : r) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return r;
}

int wbmd6_stricmp(const char *a, const char *b)
{
    if (!a) a = "";
    if (!b) b = "";
    return _stricmp(a, b);
}

bool wbmd6_contains_ci(const std::string &hay, const char *needle)
{
    if (!needle || !needle[0]) return true;
    std::string lh = wbmd6_to_lower(hay);
    std::string ln = wbmd6_to_lower(needle);
    return lh.find(ln) != std::string::npos;
}

std::string wbmd6_sanitize_stem(const std::string &raw)
{
    std::string s = raw;
    size_t slash = s.find_last_of("/\\");
    if (slash != std::string::npos) s = s.substr(slash + 1);
    size_t dot = s.find('.');
    if (dot != std::string::npos) s = s.substr(0, dot);
    std::string out;
    for (char c : s) {
        if (std::isalnum(static_cast<unsigned char>(c)) || c == '_') {
            out.push_back((c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c);
        } else if (c == '-' || c == ' ') {
            out.push_back('_');
        }
    }
    if (out.empty()) out = "custom_demon";
    if (std::isdigit(static_cast<unsigned char>(out[0]))) out = "actor_" + out;
    return out;
}

std::string wbmd6_join_path(const std::string &base, const std::string &rel)
{
    std::string out = base;
    if (!out.empty() && out.back() != '\\' && out.back() != '/') out.push_back('\\');
    for (char c : rel) out.push_back(c == '/' ? '\\' : c);
    return out;
}

static void ensure_parent_dirs_win(const std::string &full_path)
{
    std::string tmp = full_path;
    for (size_t i = 0; i < tmp.size(); ++i) {
        if (tmp[i] == '\\' || tmp[i] == '/') {
            char save = tmp[i];
            tmp[i] = '\0';
            if (std::strlen(tmp.c_str()) > 3) {
                CreateDirectoryA(tmp.c_str(), NULL);
            }
            tmp[i] = save;
        }
    }
}

bool wbmd6_file_exists(const std::string &full_path)
{
    DWORD attr = GetFileAttributesA(full_path.c_str());
    return (attr != INVALID_FILE_ATTRIBUTES) && ((attr & FILE_ATTRIBUTE_DIRECTORY) == 0);
}

bool wbmd6_read_file(const std::string &full_path, std::vector<uint8_t> &out)
{
    out.clear();
    FILE *fp = std::fopen(full_path.c_str(), "rb");
    if (!fp) return false;
    if (std::fseek(fp, 0, SEEK_END) != 0) { std::fclose(fp); return false; }
    long sz = std::ftell(fp);
    if (sz < 0) { std::fclose(fp); return false; }
    std::rewind(fp);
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

bool wbmd6_read_text(const std::string &full_path, std::string &out)
{
    std::vector<uint8_t> raw;
    if (!wbmd6_read_file(full_path, raw)) return false;
    out.assign(reinterpret_cast<const char *>(raw.data()), raw.size());
    return true;
}

static bool write_raw_disk(const std::string &full_path, const uint8_t *bytes, size_t len)
{
    ensure_parent_dirs_win(full_path);
    FILE *fp = std::fopen(full_path.c_str(), "wb");
    if (!fp) return false;
    bool ok = (len == 0) || (std::fwrite(bytes, 1, len, fp) == len);
    std::fclose(fp);
    return ok;
}

/* ---------------- JSON DOM Accessors, Parser & Serializer ---------------- */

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

void JsonVal::set(const std::string &key, JsonVal val)
{
    if (type != JType::Obj) {
        type = JType::Obj;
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

void JsonVal::push(JsonVal val)
{
    if (type != JType::Arr) {
        type = JType::Arr;
        arr.clear();
    }
    arr.push_back(std::move(val));
}

std::string JsonVal::str_or(const char *key, const std::string &def) const
{
    const JsonVal *v = get(key);
    return (v && v->type == JType::Str) ? v->s : def;
}

double JsonVal::num_or(const char *key, double def) const
{
    const JsonVal *v = get(key);
    if (!v) return def;
    if (v->type == JType::Num) return v->n;
    if (v->type == JType::Str && !v->s.empty()) return std::strtod(v->s.c_str(), nullptr);
    return def;
}

int JsonVal::int_or(const char *key, int def) const
{
    const JsonVal *v = get(key);
    if (!v) return def;
    if (v->type == JType::Num) return static_cast<int>(std::llround(v->n));
    if (v->type == JType::Bool) return v->b ? 1 : 0;
    if (v->type == JType::Str && !v->s.empty()) return static_cast<int>(std::strtol(v->s.c_str(), nullptr, 10));
    return def;
}

bool JsonVal::bool_or(const char *key, bool def) const
{
    const JsonVal *v = get(key);
    if (!v) return def;
    if (v->type == JType::Bool) return v->b;
    if (v->type == JType::Num) return v->n != 0.0;
    if (v->type == JType::Str) return v->s == "true" || v->s == "1";
    return def;
}

bool JsonVal::vec3_or(const char *key, float out[3], const float def[3]) const
{
    if (def) {
        out[0] = def[0]; out[1] = def[1]; out[2] = def[2];
    }
    const JsonVal *v = get(key);
    if (!v || v->type != JType::Arr || v->arr.size() < 3) return false;
    for (int i = 0; i < 3; ++i) {
        out[i] = (v->arr[i].type == JType::Num) ? static_cast<float>(v->arr[i].n) : 0.0f;
    }
    return true;
}

namespace {

struct JParser {
    const char *p = nullptr;

    void skip_ws() {
        while (*p && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')) ++p;
    }

    bool parse_string(std::string &out) {
        out.clear();
        if (*p != '"') return false;
        ++p;
        while (*p && *p != '"') {
            char c = *p++;
            if (c == '\\') {
                char e = *p;
                if (!e) return false;
                ++p;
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
                        unsigned code = 0;
                        for (int k = 0; k < 4; ++k) {
                            char h = *p;
                            if (!h) return false;
                            ++p;
                            code <<= 4;
                            if (h >= '0' && h <= '9') code |= static_cast<unsigned>(h - '0');
                            else if (h >= 'a' && h <= 'f') code |= static_cast<unsigned>(h - 'a' + 10);
                            else if (h >= 'A' && h <= 'F') code |= static_cast<unsigned>(h - 'A' + 10);
                            else return false;
                        }
                        out.push_back((code < 128u) ? static_cast<char>(code) : '?');
                        break;
                    }
                    default: out.push_back(e); break;
                }
            } else {
                out.push_back(c);
            }
        }
        if (*p != '"') return false;
        ++p;
        return true;
    }

    bool parse_val(JsonVal &out, int depth) {
        if (depth > 64) return false;
        skip_ws();
        if (!*p) return false;
        if (*p == '"') {
            out.type = JType::Str;
            return parse_string(out.s);
        }
        if (*p == '{') {
            ++p;
            out = JsonVal::make_obj();
            skip_ws();
            if (*p == '}') { ++p; return true; }
            for (;;) {
                skip_ws();
                std::string key;
                if (!parse_string(key)) return false;
                skip_ws();
                if (*p != ':') return false;
                ++p;
                JsonVal child;
                if (!parse_val(child, depth + 1)) return false;
                out.set(key, std::move(child));
                skip_ws();
                if (*p == ',') { ++p; continue; }
                if (*p == '}') { ++p; return true; }
                return false;
            }
        }
        if (*p == '[') {
            ++p;
            out = JsonVal::make_arr();
            skip_ws();
            if (*p == ']') { ++p; return true; }
            for (;;) {
                JsonVal elem;
                if (!parse_val(elem, depth + 1)) return false;
                out.push(std::move(elem));
                skip_ws();
                if (*p == ',') { ++p; continue; }
                if (*p == ']') { ++p; return true; }
                return false;
            }
        }
        if (std::strncmp(p, "true", 4) == 0) {
            p += 4;
            out = JsonVal::make_bool(true);
            return true;
        }
        if (std::strncmp(p, "false", 5) == 0) {
            p += 5;
            out = JsonVal::make_bool(false);
            return true;
        }
        if (std::strncmp(p, "null", 4) == 0) {
            p += 4;
            out = JsonVal::make_null();
            return true;
        }
        if (*p == '-' || (*p >= '0' && *p <= '9')) {
            char *endp = nullptr;
            double d = std::strtod(p, &endp);
            if (!endp || endp == p) return false;
            p = endp;
            out = JsonVal::make_num(d);
            return true;
        }
        return false;
    }
};

void append_escaped_str(std::string &out, const std::string &s)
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
                if (c < 0x20u || c >= 0x7Fu) {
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

void serialize_val(const JsonVal &v, std::string &out, bool pretty, int indent)
{
    auto put_indent = [&](int lvl) {
        if (pretty) out.append(static_cast<size_t>(lvl * 2), ' ');
    };
    switch (v.type) {
        case JType::Null: out += "null"; break;
        case JType::Bool: out += (v.b ? "true" : "false"); break;
        case JType::Num: {
            double n = std::isfinite(v.n) ? v.n : 0.0;
            double rounded = std::round(n);
            char buf[64];
            if (std::fabs(n - rounded) < 1e-9 && std::fabs(n) < 1e15) {
                std::snprintf(buf, sizeof(buf), "%lld", static_cast<long long>(rounded));
            } else {
                std::snprintf(buf, sizeof(buf), "%.6g", n);
            }
            out += buf;
            break;
        }
        case JType::Str:
            append_escaped_str(out, v.s);
            break;
        case JType::Arr: {
            if (v.arr.empty()) { out += "[]"; break; }
            bool simple_inline = pretty && v.arr.size() <= 4;
            if (simple_inline) {
                for (const auto &el : v.arr) {
                    if (el.type == JType::Obj || el.type == JType::Arr) { simple_inline = false; break; }
                }
            }
            if (!pretty || simple_inline) {
                out.push_back('[');
                for (size_t i = 0; i < v.arr.size(); ++i) {
                    if (i > 0) out += (pretty ? ", " : ",");
                    serialize_val(v.arr[i], out, false, 0);
                }
                out.push_back(']');
            } else {
                out += "[\n";
                for (size_t i = 0; i < v.arr.size(); ++i) {
                    put_indent(indent + 1);
                    serialize_val(v.arr[i], out, true, indent + 1);
                    if (i + 1 < v.arr.size()) out.push_back(',');
                    out.push_back('\n');
                }
                put_indent(indent);
                out.push_back(']');
            }
            break;
        }
        case JType::Obj: {
            if (v.obj.empty()) { out += "{}"; break; }
            out += (pretty ? "{\n" : "{");
            for (size_t i = 0; i < v.obj.size(); ++i) {
                if (pretty) put_indent(indent + 1);
                append_escaped_str(out, v.obj[i].first);
                out += (pretty ? ": " : ":");
                serialize_val(v.obj[i].second, out, pretty, indent + 1);
                if (i + 1 < v.obj.size()) out.push_back(',');
                if (pretty) out.push_back('\n');
            }
            if (pretty) put_indent(indent);
            out.push_back('}');
            break;
        }
    }
}

JsonVal j_vec3(const float v[3])
{
    JsonVal a = JsonVal::make_arr();
    a.push(JsonVal::make_num(v[0]));
    a.push(JsonVal::make_num(v[1]));
    a.push(JsonVal::make_num(v[2]));
    return a;
}

} /* namespace */

bool json_parse(const char *text, JsonVal &out)
{
    out = JsonVal::make_obj();
    if (!text || !text[0]) return true;
    JParser jp{text};
    JsonVal parsed;
    if (!jp.parse_val(parsed, 0)) return false;
    jp.skip_ws();
    if (*jp.p != '\0') return false;
    out = std::move(parsed);
    return true;
}

std::string json_stringify(const JsonVal &v, bool pretty)
{
    std::string out;
    out.reserve(512);
    serialize_val(v, out, pretty, 0);
    if (pretty) out.push_back('\n');
    return out;
}

/* ---------------- Mod Scaffold, Transactional CST Ledger Writer & Recipe I/O ---------------- */

static std::string derive_valid_salt(const char *mod_dir)
{
    /* Rule-46 salt: 8 lowercase alphanumeric chars matching [a-z][a-z0-9]{7}, not "snapmap0" */
    uint32_t h = 2166136261u;
    for (const char *p = mod_dir ? mod_dir : "md6actor"; *p; ++p) {
        unsigned char c = static_cast<unsigned char>(std::tolower(static_cast<unsigned char>(*p)));
        h ^= c;
        h *= 16777619u;
    }
    static const char k_alpha[] = "abcdefghjkmnpqrstuvwxyz";
    static const char k_alnum[] = "abcdefghjkmnpqrstuvwxyz23456789";
    char salt[9];
    salt[0] = k_alpha[h % (sizeof(k_alpha) - 1u)];
    for (int i = 1; i < 8; ++i) {
        h ^= (h >> 7) ^ (static_cast<uint32_t>(i) * 0x9E3779B9u);
        h *= 16777619u;
        salt[i] = k_alnum[h % (sizeof(k_alnum) - 1u)];
    }
    salt[8] = '\0';
    return std::string(salt);
}

bool wbmd6_ensure_mod_scaffold(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBMD6_NO_MOD_DIR", "", 0, "Missing mod_dir for MD6 Actors workbench.");
        return false;
    }
    if (!df_studio_ensure_layout(mod_dir, diags)) return false;

    std::string mj_path = wbmd6_join_path(mod_dir, "mod.json");
    std::string mj_txt;
    if (wbmd6_read_text(mj_path, mj_txt)) {
        JsonVal mj;
        if (json_parse(mj_txt.c_str(), mj) && mj.is_obj()) {
            const JsonVal *sp = mj.get("snapmap-plus");
            if (sp && sp->is_obj()) {
                std::string s = sp->str_or("salt");
                if (s.size() == 8 && s != "snapmap0" && (s[0] >= 'a' && s[0] <= 'z')) {
                    out_salt = s;
                    return true;
                }
            }
        }
    }

    out_salt = derive_valid_salt(mod_dir);
    JsonVal mj = JsonVal::make_obj();
    mj.set("name", JsonVal::make_str("Doomforge Custom Demon Mod"));
    mj.set("author", JsonVal::make_str("Doomforge Studio"));
    mj.set("version", JsonVal::make_str("1.0.0"));
    JsonVal sp = JsonVal::make_obj();
    sp.set("format", JsonVal::make_num(2));
    sp.set("salt", JsonVal::make_str(out_salt));
    mj.set("snapmap-plus", std::move(sp));
    std::string s = json_stringify(mj, true);
    if (!write_raw_disk(mj_path, reinterpret_cast<const uint8_t *>(s.data()), s.size())) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBMD6_MOD_JSON_WRITE", "mod.json", 0, "Failed to initialize mod.json.");
        return false;
    }
    return true;
}

bool wbmd6_write_cooked_decl(df_coedit_bus_t *bus, const char *mod_dir, const char *rel_path,
                             const std::string &cooked_text, int *out_conflicts, df_diag_list_t *diags)
{
    if (out_conflicts) *out_conflicts = 0;
    if (!mod_dir || !rel_path || !rel_path[0]) return false;

    std::string full_path = wbmd6_join_path(mod_dir, rel_path);
    bool existed_before = wbmd6_file_exists(full_path);
    std::vector<uint8_t> prior_bytes;
    if (existed_before) {
        wbmd6_read_file(full_path, prior_bytes);
    }

    /* Step 1: Run 3-way CST merge against .studio/ledger/cook-state.json so manual edits & // comments survive! */
    int conflicts = 0;
    if (!df_ledger_merge_or_write_cooked(mod_dir, rel_path, cooked_text.c_str(), &conflicts, diags)) {
        return false;
    }
    if (out_conflicts) *out_conflicts = conflicts;

    std::vector<uint8_t> merged_bytes;
    if (!wbmd6_read_file(full_path, merged_bytes)) {
        return false;
    }

    /* Step 2: Restore pre-cook disk state briefly so df_coedit_write_transactional records the genuine
     * pre-cook snapshot in .studio/local/undo.journal (making Ctrl+Z undo the cook cleanly!) and
     * notifies the ReadDirectoryChangesW expected-SHA filter & live WebView2 IDE bus. */
    if (existed_before) {
        if (prior_bytes == merged_bytes) {
            /* Unchanged bytes on disk: no redundant undo entry needed. */
            return true;
        }
        write_raw_disk(full_path, prior_bytes.data(), prior_bytes.size());
    } else {
        DeleteFileA(full_path.c_str());
    }

    return df_coedit_write_transactional(bus, mod_dir, rel_path,
                                         merged_bytes.data(), merged_bytes.size(),
                                         "wb-md6-actors", diags) != 0;
}

bool wbmd6_write_binary_transactional(df_coedit_bus_t *bus, const char *mod_dir, const char *rel_path,
                                      const uint8_t *bytes, size_t len, df_diag_list_t *diags)
{
    if (!mod_dir || !rel_path || !rel_path[0]) return false;
    std::string full_path = wbmd6_join_path(mod_dir, rel_path);
    std::vector<uint8_t> prior;
    if (wbmd6_file_exists(full_path) && wbmd6_read_file(full_path, prior)) {
        if (prior.size() == len && (len == 0 || std::memcmp(prior.data(), bytes, len) == 0)) {
            return true;
        }
    }
    return df_coedit_write_transactional(bus, mod_dir, rel_path, bytes, len, "wb-md6-actors", diags) != 0;
}

std::string wbmd6_recipe_rel_path(const std::string &actor_name)
{
    return ".studio/recipes/actors/" + wbmd6_sanitize_stem(actor_name) + ".md6doc.json";
}

JsonVal wbmd6_recipe_to_json(const Md6DocRecipe &r)
{
    JsonVal root = JsonVal::make_obj();
    root.set("schema", JsonVal::make_str("doomforge.md6doc.v1"));
    root.set("actor_name", JsonVal::make_str(r.actor_name));

    /* Stage 1 */
    JsonVal s1 = JsonVal::make_obj();
    s1.set("source_path", JsonVal::make_str(r.source_path));
    s1.set("default_material", JsonVal::make_str(r.default_material));
    s1.set("import_scale", JsonVal::make_num(r.import_scale));
    s1.set("import_z_up", JsonVal::make_bool(r.import_z_up));
    root.set("rig", std::move(s1));

    /* Stage 2 */
    JsonVal s2 = JsonVal::make_obj();
    s2.set("max_joints", JsonVal::make_num(r.max_joints));
    s2.set("fold_leaf_helpers", JsonVal::make_bool(r.fold_leaf_helpers));
    s2.set("enforce_simd_24", JsonVal::make_bool(r.enforce_simd_24));
    s2.set("last_folded_joints", JsonVal::make_num(r.last_folded_joints));
    s2.set("last_simd_padded_joints", JsonVal::make_num(r.last_simd_padded_joints));
    root.set("joint_budget", std::move(s2));

    /* Stage 3 */
    JsonVal s3 = JsonVal::make_obj();
    s3.set("mirror_snapeditor_sockets", JsonVal::make_bool(r.mirror_snapeditor_sockets));
    s3.set("emit_eye_fx_decl", JsonVal::make_bool(r.emit_eye_fx_decl));
    s3.set("eye_fx_socket", JsonVal::make_str(r.eye_fx_socket));
    JsonVal sock_arr = JsonVal::make_arr();
    for (const auto &sk : r.sockets) {
        JsonVal j = JsonVal::make_obj();
        j.set("name", JsonVal::make_str(sk.name));
        j.set("joint", JsonVal::make_str(sk.joint));
        j.set("origin", j_vec3(sk.origin));
        j.set("angles", j_vec3(sk.angles));
        sock_arr.push(std::move(j));
    }
    s3.set("items", std::move(sock_arr));
    JsonVal kits_arr = JsonVal::make_arr();
    for (const auto &mk : r.mesh_kits) {
        JsonVal j = JsonVal::make_obj();
        j.set("name", JsonVal::make_str(mk.name));
        j.set("hide_in_snapeditor", JsonVal::make_bool(mk.hide_in_snapeditor));
        JsonVal ma = JsonVal::make_arr();
        for (const auto &m : mk.meshes) ma.push(JsonVal::make_str(m));
        j.set("meshes", std::move(ma));
        kits_arr.push(std::move(j));
    }
    s3.set("mesh_kits", std::move(kits_arr));
    root.set("sockets", std::move(s3));

    /* Stage 4 */
    JsonVal s4 = JsonVal::make_obj();
    s4.set("configured", JsonVal::make_bool(r.wounds_configured));
    s4.set("use_wound_clip", JsonVal::make_num(r.use_wound_clip));
    s4.set("max_headshot_occlusion", JsonVal::make_num(r.max_headshot_occlusion));
    JsonVal sp_arr = JsonVal::make_arr();
    for (const auto &ws : r.wound_spheres) {
        JsonVal j = JsonVal::make_obj();
        j.set("slot", JsonVal::make_str(std::string(1, ws.slot)));
        j.set("name", JsonVal::make_str(ws.name));
        j.set("joint", JsonVal::make_str(ws.joint));
        j.set("offset", j_vec3(ws.offset));
        j.set("radius", JsonVal::make_num(ws.radius));
        j.set("special_slot", JsonVal::make_bool(ws.special_slot));
        sp_arr.push(std::move(j));
    }
    s4.set("spheres", std::move(sp_arr));
    JsonVal el_arr = JsonVal::make_arr();
    for (const auto &we : r.wound_ellipsoids) {
        JsonVal j = JsonVal::make_obj();
        j.set("axis_slot", JsonVal::make_str(std::string(1, we.axis_slot)));
        j.set("name", JsonVal::make_str(we.name));
        j.set("joint", JsonVal::make_str(we.joint));
        j.set("center", j_vec3(we.center));
        j.set("radii", j_vec3(we.radii));
        el_arr.push(std::move(j));
    }
    s4.set("ellipsoids", std::move(el_arr));
    JsonVal hg_arr = JsonVal::make_arr();
    for (const auto &hg : r.hit_groups) {
        JsonVal j = JsonVal::make_obj();
        j.set("name", JsonVal::make_str(hg.name));
        j.set("joint", JsonVal::make_str(hg.joint));
        j.set("surface_type", JsonVal::make_str(hg.surface_type));
        j.set("blood_fx", JsonVal::make_str(hg.blood_fx));
        j.set("damage_scale", JsonVal::make_num(hg.damage_scale));
        j.set("offset", j_vec3(hg.offset));
        j.set("radius", JsonVal::make_num(hg.radius));
        j.set("is_capsule", JsonVal::make_bool(hg.is_capsule));
        j.set("capsule_end", j_vec3(hg.capsule_end));
        j.set("is_head_weakpoint", JsonVal::make_bool(hg.is_head_weakpoint));
        hg_arr.push(std::move(j));
    }
    s4.set("hit_groups", std::move(hg_arr));
    JsonVal xr = JsonVal::make_obj();
    xr.set("executed", JsonVal::make_bool(r.last_xray.executed));
    xr.set("passed", JsonVal::make_bool(r.last_xray.passed));
    xr.set("auto_tuned", JsonVal::make_bool(r.last_xray.auto_tuned));
    xr.set("center_ray_occluded", JsonVal::make_bool(r.last_xray.center_ray_occluded));
    xr.set("total_rays", JsonVal::make_num(r.last_xray.total_rays));
    xr.set("hit_head_rays", JsonVal::make_num(r.last_xray.hit_head_rays));
    xr.set("occluded_rays", JsonVal::make_num(r.last_xray.occluded_rays));
    xr.set("occlusion_ratio", JsonVal::make_num(r.last_xray.occlusion_ratio));
    xr.set("pre_tune_occlusion_ratio", JsonVal::make_num(r.last_xray.pre_tune_occlusion_ratio));
    xr.set("head_group", JsonVal::make_str(r.last_xray.head_group));
    xr.set("worst_occluder", JsonVal::make_str(r.last_xray.worst_occluder));
    s4.set("headshot_xray", std::move(xr));
    root.set("wounds", std::move(s4));

    /* Stage 5 */
    JsonVal s5 = JsonVal::make_obj();
    s5.set("configured", JsonVal::make_bool(r.ragdoll_configured));
    s5.set("total_mass", JsonVal::make_num(r.ragdoll_total_mass));
    s5.set("renamed_forbidden_bodies", JsonVal::make_num(r.last_renamed_forbidden_bodies));
    s5.set("realigned_hinges", JsonVal::make_num(r.last_realigned_hinges));
    s5.set("clamped_anchors", JsonVal::make_num(r.last_clamped_anchors));
    JsonVal bd_arr = JsonVal::make_arr();
    for (const auto &b : r.af_bodies) {
        JsonVal j = JsonVal::make_obj();
        j.set("name", JsonVal::make_str(b.name));
        j.set("joint", JsonVal::make_str(b.joint));
        j.set("shape", JsonVal::make_str(b.shape));
        j.set("mod", JsonVal::make_str(b.mod));
        j.set("origin", j_vec3(b.origin));
        j.set("angles", j_vec3(b.angles));
        j.set("size", j_vec3(b.size));
        j.set("density", JsonVal::make_num(b.density));
        bd_arr.push(std::move(j));
    }
    s5.set("bodies", std::move(bd_arr));
    JsonVal cn_arr = JsonVal::make_arr();
    for (const auto &c : r.af_constraints) {
        JsonVal j = JsonVal::make_obj();
        j.set("name", JsonVal::make_str(c.name));
        j.set("kind", JsonVal::make_str(c.kind));
        j.set("body1", JsonVal::make_str(c.body1));
        j.set("body2", JsonVal::make_str(c.body2));
        j.set("anchor_joint", JsonVal::make_str(c.anchor_joint));
        j.set("use_explicit_anchor", JsonVal::make_bool(c.use_explicit_anchor));
        j.set("anchor_pos", j_vec3(c.anchor_pos));
        j.set("axis", j_vec3(c.axis));
        j.set("limit_min_deg", JsonVal::make_num(c.limit_min_deg));
        j.set("limit_max_deg", JsonVal::make_num(c.limit_max_deg));
        j.set("axis_child_y_cos", JsonVal::make_num(c.axis_child_y_cos));
        j.set("anchor_child_dist", JsonVal::make_num(c.anchor_child_dist));
        cn_arr.push(std::move(j));
    }
    s5.set("constraints", std::move(cn_arr));
    JsonVal at_arr = JsonVal::make_arr();
    for (const auto &a : r.af_attachments) {
        JsonVal j = JsonVal::make_obj();
        j.set("name", JsonVal::make_str(a.name));
        j.set("joint", JsonVal::make_str(a.joint));
        j.set("def_name", JsonVal::make_str(a.def_name));
        j.set("spawn_on_death_only", JsonVal::make_bool(a.spawn_on_death_only));
        j.set("start_bound_to_anim_master", JsonVal::make_bool(a.start_bound_to_anim_master));
        j.set("valid", JsonVal::make_bool(a.valid));
        at_arr.push(std::move(j));
    }
    s5.set("attachments", std::move(at_arr));
    root.set("ragdoll_af", std::move(s5));

    /* Stage 6 */
    JsonVal s6 = JsonVal::make_obj();
    s6.set("configured", JsonVal::make_bool(r.bounds_configured));
    s6.set("bmin", j_vec3(r.editor_bmin));
    s6.set("bmax", j_vec3(r.editor_bmax));
    s6.set("size", j_vec3(r.editor_size));
    s6.set("offset", j_vec3(r.editor_offset));
    s6.set("padding", JsonVal::make_num(r.bounds_padding));
    s6.set("display_name", JsonVal::make_str(r.display_name));
    s6.set("editor_category", JsonVal::make_str(r.editor_category));
    s6.set("preview_sfx", JsonVal::make_str(r.preview_sfx));
    s6.set("inherit_entity", JsonVal::make_str(r.inherit_entity));
    root.set("editor_bounds", std::move(s6));

    /* Stage 7 */
    JsonVal s7 = JsonVal::make_obj();
    s7.set("configured", JsonVal::make_bool(r.animweb_configured));
    s7.set("default_state", JsonVal::make_str(r.default_state));
    s7.set("pain_policy", JsonVal::make_str(r.pain_policy));
    s7.set("strip_eternal_dizzy_fx", JsonVal::make_bool(r.strip_eternal_dizzy_fx));
    s7.set("stripped_dizzy_count", JsonVal::make_num(r.stripped_dizzy_count));
    s7.set("sync_death_health_ratio", JsonVal::make_num(r.sync_death_health_ratio));
    s7.set("require_stagger_for_gk", JsonVal::make_bool(r.require_stagger_for_gk));
    JsonVal st_arr = JsonVal::make_arr();
    for (const auto &st : r.animweb_states) {
        JsonVal j = JsonVal::make_obj();
        j.set("name", JsonVal::make_str(st.name));
        j.set("anim_alias", JsonVal::make_str(st.anim_alias));
        j.set("looping", JsonVal::make_bool(st.looping));
        st_arr.push(std::move(j));
    }
    s7.set("states", std::move(st_arr));
    JsonVal ed_arr = JsonVal::make_arr();
    for (const auto &ed : r.animweb_edges) {
        JsonVal j = JsonVal::make_obj();
        j.set("from_state", JsonVal::make_str(ed.from_state));
        j.set("to_state", JsonVal::make_str(ed.to_state));
        j.set("blend_ms", JsonVal::make_num(ed.blend_ms));
        ed_arr.push(std::move(j));
    }
    s7.set("edges", std::move(ed_arr));
    root.set("animweb", std::move(s7));

    /* Stage 8 */
    JsonVal s8 = JsonVal::make_obj();
    s8.set("configured", JsonVal::make_bool(r.sync_configured));
    JsonVal sy_arr = JsonVal::make_arr();
    for (const auto &sy : r.sync_interactions) {
        JsonVal j = JsonVal::make_obj();
        j.set("name", JsonVal::make_str(sy.name));
        j.set("approach", JsonVal::make_str(sy.approach));
        j.set("attacker_anim", JsonVal::make_str(sy.attacker_anim));
        j.set("victim_anim", JsonVal::make_str(sy.victim_anim));
        j.set("sync_distance", JsonVal::make_num(sy.sync_distance));
        j.set("attacker_offset", j_vec3(sy.attacker_offset));
        j.set("victim_yaw_deg", JsonVal::make_num(sy.victim_yaw_deg));
        j.set("window_start_frame", JsonVal::make_num(sy.window_start_frame));
        j.set("window_end_frame", JsonVal::make_num(sy.window_end_frame));
        j.set("kill_frame", JsonVal::make_num(sy.kill_frame));
        j.set("num_frames", JsonVal::make_num(sy.num_frames));
        j.set("valid", JsonVal::make_bool(sy.valid));
        j.set("validation_note", JsonVal::make_str(sy.validation_note));
        sy_arr.push(std::move(j));
    }
    s8.set("interactions", std::move(sy_arr));
    root.set("sync_interactions", std::move(s8));

    /* Stage 9 */
    JsonVal s9 = JsonVal::make_obj();
    s9.set("configured", JsonVal::make_bool(r.events_configured));
    s9.set("last_clamped_events", JsonVal::make_num(r.last_clamped_events));
    JsonVal al_arr = JsonVal::make_arr();
    for (const auto &al : r.anim_aliases) {
        JsonVal j = JsonVal::make_obj();
        j.set("name", JsonVal::make_str(al.name));
        j.set("anim_path", JsonVal::make_str(al.anim_path));
        j.set("num_frames", JsonVal::make_num(al.num_frames));
        al_arr.push(std::move(j));
    }
    s9.set("aliases", std::move(al_arr));
    JsonVal ev_arr = JsonVal::make_arr();
    for (const auto &ev : r.anim_events) {
        JsonVal j = JsonVal::make_obj();
        j.set("anim_alias", JsonVal::make_str(ev.anim_alias));
        j.set("requested_frame", JsonVal::make_num(ev.requested_frame));
        j.set("clamped_frame", JsonVal::make_num(ev.clamped_frame));
        j.set("command", JsonVal::make_str(ev.command));
        j.set("arg", JsonVal::make_str(ev.arg));
        ev_arr.push(std::move(j));
    }
    s9.set("events", std::move(ev_arr));
    root.set("anim_events", std::move(s9));

    return root;
}

bool wbmd6_recipe_load(const char *mod_dir, const std::string &actor_name, Md6DocRecipe &out_recipe)
{
    out_recipe = Md6DocRecipe{};
    out_recipe.actor_name = wbmd6_sanitize_stem(actor_name);
    std::string full = wbmd6_join_path(mod_dir, wbmd6_recipe_rel_path(out_recipe.actor_name));
    std::string txt;
    if (!wbmd6_read_text(full, txt)) return false;
    JsonVal root;
    if (!json_parse(txt.c_str(), root) || !root.is_obj()) return false;

    out_recipe.actor_name = wbmd6_sanitize_stem(root.str_or("actor_name", out_recipe.actor_name));

    if (const JsonVal *s1 = root.get("rig")) {
        out_recipe.source_path = s1->str_or("source_path");
        out_recipe.default_material = s1->str_or("default_material");
        out_recipe.import_scale = static_cast<float>(s1->num_or("import_scale", 1.0));
        out_recipe.import_z_up = s1->bool_or("import_z_up", true);
    }
    if (const JsonVal *s2 = root.get("joint_budget")) {
        out_recipe.max_joints = s2->int_or("max_joints", 248);
        out_recipe.fold_leaf_helpers = s2->bool_or("fold_leaf_helpers", true);
        out_recipe.enforce_simd_24 = s2->bool_or("enforce_simd_24", true);
        out_recipe.last_folded_joints = s2->int_or("last_folded_joints", 0);
        out_recipe.last_simd_padded_joints = s2->int_or("last_simd_padded_joints", 0);
    }
    if (const JsonVal *s3 = root.get("sockets")) {
        out_recipe.mirror_snapeditor_sockets = s3->bool_or("mirror_snapeditor_sockets", true);
        out_recipe.emit_eye_fx_decl = s3->bool_or("emit_eye_fx_decl", false);
        out_recipe.eye_fx_socket = s3->str_or("eye_fx_socket", "tag_fx_eyes");
        if (const JsonVal *items = s3->get("items"); items && items->is_arr()) {
            for (const auto &it : items->arr) {
                SocketDef sk;
                sk.name = it.str_or("name");
                sk.joint = it.str_or("joint", "origin");
                it.vec3_or("origin", sk.origin);
                it.vec3_or("angles", sk.angles);
                if (!sk.name.empty()) out_recipe.sockets.push_back(std::move(sk));
            }
        }
        if (const JsonVal *kits = s3->get("mesh_kits"); kits && kits->is_arr()) {
            for (const auto &kt : kits->arr) {
                MeshKitDef mk;
                mk.name = kt.str_or("name");
                mk.hide_in_snapeditor = kt.bool_or("hide_in_snapeditor", false);
                if (const JsonVal *ma = kt.get("meshes"); ma && ma->is_arr()) {
                    for (const auto &m : ma->arr) if (m.is_str()) mk.meshes.push_back(m.s);
                }
                if (!mk.name.empty()) out_recipe.mesh_kits.push_back(std::move(mk));
            }
        }
    }
    if (const JsonVal *s4 = root.get("wounds")) {
        out_recipe.wounds_configured = s4->bool_or("configured", false);
        out_recipe.use_wound_clip = s4->int_or("use_wound_clip", 0);
        out_recipe.max_headshot_occlusion = static_cast<float>(s4->num_or("max_headshot_occlusion", 0.05));
        if (const JsonVal *sa = s4->get("spheres"); sa && sa->is_arr()) {
            for (const auto &it : sa->arr) {
                WoundSphereDef ws;
                std::string sl = it.str_or("slot", "A");
                ws.slot = sl.empty() ? 'A' : static_cast<char>(std::toupper(static_cast<unsigned char>(sl[0])));
                ws.name = it.str_or("name");
                ws.joint = it.str_or("joint", "origin");
                it.vec3_or("offset", ws.offset);
                ws.radius = static_cast<float>(it.num_or("radius", 8.0));
                ws.special_slot = (ws.slot == 'I' || ws.slot == 'J' || ws.slot == 'S' || ws.slot == 'T');
                out_recipe.wound_spheres.push_back(std::move(ws));
            }
        }
        if (const JsonVal *ea = s4->get("ellipsoids"); ea && ea->is_arr()) {
            for (const auto &it : ea->arr) {
                WoundEllipsoidDef we;
                std::string sl = it.str_or("axis_slot", "X");
                we.axis_slot = sl.empty() ? 'X' : static_cast<char>(std::toupper(static_cast<unsigned char>(sl[0])));
                we.name = it.str_or("name");
                we.joint = it.str_or("joint", "origin");
                it.vec3_or("center", we.center);
                it.vec3_or("radii", we.radii);
                out_recipe.wound_ellipsoids.push_back(std::move(we));
            }
        }
        if (const JsonVal *ha = s4->get("hit_groups"); ha && ha->is_arr()) {
            for (const auto &it : ha->arr) {
                HitGroupColliderDef hg;
                hg.name = it.str_or("name");
                hg.joint = it.str_or("joint", "origin");
                hg.surface_type = it.str_or("surface_type", "SURFTYPE_FLESH");
                hg.blood_fx = it.str_or("blood_fx", "fx/gore/blood_spray_1");
                hg.damage_scale = static_cast<float>(it.num_or("damage_scale", 1.0));
                it.vec3_or("offset", hg.offset);
                hg.radius = static_cast<float>(it.num_or("radius", 10.0));
                hg.is_capsule = it.bool_or("is_capsule", false);
                it.vec3_or("capsule_end", hg.capsule_end);
                hg.is_head_weakpoint = it.bool_or("is_head_weakpoint", false);
                if (!hg.name.empty()) out_recipe.hit_groups.push_back(std::move(hg));
            }
        }
        if (const JsonVal *xr = s4->get("headshot_xray"); xr && xr->is_obj()) {
            out_recipe.last_xray.executed = xr->bool_or("executed", false);
            out_recipe.last_xray.passed = xr->bool_or("passed", true);
            out_recipe.last_xray.auto_tuned = xr->bool_or("auto_tuned", false);
            out_recipe.last_xray.center_ray_occluded = xr->bool_or("center_ray_occluded", false);
            out_recipe.last_xray.total_rays = xr->int_or("total_rays", 0);
            out_recipe.last_xray.hit_head_rays = xr->int_or("hit_head_rays", 0);
            out_recipe.last_xray.occluded_rays = xr->int_or("occluded_rays", 0);
            out_recipe.last_xray.occlusion_ratio = xr->num_or("occlusion_ratio", 0.0);
            out_recipe.last_xray.pre_tune_occlusion_ratio = xr->num_or("pre_tune_occlusion_ratio", 0.0);
            out_recipe.last_xray.head_group = xr->str_or("head_group");
            out_recipe.last_xray.worst_occluder = xr->str_or("worst_occluder");
        }
    }
    if (const JsonVal *s5 = root.get("ragdoll_af")) {
        out_recipe.ragdoll_configured = s5->bool_or("configured", false);
        out_recipe.ragdoll_total_mass = static_cast<float>(s5->num_or("total_mass", 180.0));
        out_recipe.last_renamed_forbidden_bodies = s5->int_or("renamed_forbidden_bodies", 0);
        out_recipe.last_realigned_hinges = s5->int_or("realigned_hinges", 0);
        out_recipe.last_clamped_anchors = s5->int_or("clamped_anchors", 0);
        if (const JsonVal *ba = s5->get("bodies"); ba && ba->is_arr()) {
            for (const auto &it : ba->arr) {
                AfBodyDef b;
                b.name = it.str_or("name");
                b.joint = it.str_or("joint");
                b.shape = it.str_or("shape", "cylinder");
                b.mod = it.str_or("mod", "orientation");
                it.vec3_or("origin", b.origin);
                it.vec3_or("angles", b.angles);
                it.vec3_or("size", b.size);
                b.density = static_cast<float>(it.num_or("density", 0.25));
                if (!b.name.empty()) out_recipe.af_bodies.push_back(std::move(b));
            }
        }
        if (const JsonVal *ca = s5->get("constraints"); ca && ca->is_arr()) {
            for (const auto &it : ca->arr) {
                AfConstraintDef c;
                c.name = it.str_or("name");
                c.kind = it.str_or("kind", "hinge");
                c.body1 = it.str_or("body1");
                c.body2 = it.str_or("body2");
                c.anchor_joint = it.str_or("anchor_joint");
                c.use_explicit_anchor = it.bool_or("use_explicit_anchor", false);
                it.vec3_or("anchor_pos", c.anchor_pos);
                it.vec3_or("axis", c.axis);
                c.limit_min_deg = static_cast<float>(it.num_or("limit_min_deg", -45.0));
                c.limit_max_deg = static_cast<float>(it.num_or("limit_max_deg", 65.0));
                c.axis_child_y_cos = static_cast<float>(it.num_or("axis_child_y_cos", 1.0));
                c.anchor_child_dist = static_cast<float>(it.num_or("anchor_child_dist", 0.0));
                if (!c.name.empty()) out_recipe.af_constraints.push_back(std::move(c));
            }
        }
        if (const JsonVal *aa = s5->get("attachments"); aa && aa->is_arr()) {
            for (const auto &it : aa->arr) {
                AfAttachmentDef a;
                a.name = it.str_or("name");
                a.joint = it.str_or("joint");
                a.def_name = it.str_or("def_name");
                a.spawn_on_death_only = it.bool_or("spawn_on_death_only", true);
                a.start_bound_to_anim_master = it.bool_or("start_bound_to_anim_master", true);
                a.valid = it.bool_or("valid", true);
                if (!a.name.empty()) out_recipe.af_attachments.push_back(std::move(a));
            }
        }
    }
    if (const JsonVal *s6 = root.get("editor_bounds")) {
        out_recipe.bounds_configured = s6->bool_or("configured", false);
        s6->vec3_or("bmin", out_recipe.editor_bmin, out_recipe.editor_bmin);
        s6->vec3_or("bmax", out_recipe.editor_bmax, out_recipe.editor_bmax);
        s6->vec3_or("size", out_recipe.editor_size, out_recipe.editor_size);
        s6->vec3_or("offset", out_recipe.editor_offset, out_recipe.editor_offset);
        out_recipe.bounds_padding = static_cast<float>(s6->num_or("padding", 1.0));
        out_recipe.display_name = s6->str_or("display_name");
        out_recipe.editor_category = s6->str_or("editor_category", "Demons/Custom");
        out_recipe.preview_sfx = s6->str_or("preview_sfx", "play_hellknight_alert");
        out_recipe.inherit_entity = s6->str_or("inherit_entity");
    }
    if (const JsonVal *s7 = root.get("animweb")) {
        out_recipe.animweb_configured = s7->bool_or("configured", false);
        out_recipe.default_state = s7->str_or("default_state", "idle");
        out_recipe.pain_policy = s7->str_or("pain_policy", "PAIN_STAGGER_VULNERABLE");
        out_recipe.strip_eternal_dizzy_fx = s7->bool_or("strip_eternal_dizzy_fx", true);
        out_recipe.stripped_dizzy_count = s7->int_or("stripped_dizzy_count", 0);
        out_recipe.sync_death_health_ratio = static_cast<float>(s7->num_or("sync_death_health_ratio", 0.28));
        out_recipe.require_stagger_for_gk = s7->bool_or("require_stagger_for_gk", true);
        if (const JsonVal *sa = s7->get("states"); sa && sa->is_arr()) {
            for (const auto &it : sa->arr) {
                AnimWebStateDef st;
                st.name = it.str_or("name");
                st.anim_alias = it.str_or("anim_alias");
                st.looping = it.bool_or("looping", true);
                if (!st.name.empty()) out_recipe.animweb_states.push_back(std::move(st));
            }
        }
        if (const JsonVal *ea = s7->get("edges"); ea && ea->is_arr()) {
            for (const auto &it : ea->arr) {
                AnimWebEdgeDef ed;
                ed.from_state = it.str_or("from_state");
                ed.to_state = it.str_or("to_state");
                ed.blend_ms = it.int_or("blend_ms", 120);
                if (!ed.from_state.empty()) out_recipe.animweb_edges.push_back(std::move(ed));
            }
        }
    }
    if (const JsonVal *s8 = root.get("sync_interactions")) {
        out_recipe.sync_configured = s8->bool_or("configured", false);
        if (const JsonVal *ia = s8->get("interactions"); ia && ia->is_arr()) {
            for (const auto &it : ia->arr) {
                SyncInteractionDef sy;
                sy.name = it.str_or("name");
                sy.approach = it.str_or("approach", "front");
                sy.attacker_anim = it.str_or("attacker_anim");
                sy.victim_anim = it.str_or("victim_anim");
                sy.sync_distance = static_cast<float>(it.num_or("sync_distance", 72.0));
                it.vec3_or("attacker_offset", sy.attacker_offset);
                sy.victim_yaw_deg = static_cast<float>(it.num_or("victim_yaw_deg", 180.0));
                sy.window_start_frame = it.int_or("window_start_frame", 4);
                sy.window_end_frame = it.int_or("window_end_frame", 18);
                sy.kill_frame = it.int_or("kill_frame", 12);
                sy.num_frames = it.int_or("num_frames", 30);
                sy.valid = it.bool_or("valid", true);
                sy.validation_note = it.str_or("validation_note");
                if (!sy.name.empty()) out_recipe.sync_interactions.push_back(std::move(sy));
            }
        }
    }
    if (const JsonVal *s9 = root.get("anim_events")) {
        out_recipe.events_configured = s9->bool_or("configured", false);
        out_recipe.last_clamped_events = s9->int_or("last_clamped_events", 0);
        if (const JsonVal *aa = s9->get("aliases"); aa && aa->is_arr()) {
            for (const auto &it : aa->arr) {
                AnimAliasDef al;
                al.name = it.str_or("name");
                al.anim_path = it.str_or("anim_path");
                al.num_frames = it.int_or("num_frames", 20);
                if (!al.name.empty()) out_recipe.anim_aliases.push_back(std::move(al));
            }
        }
        if (const JsonVal *ea = s9->get("events"); ea && ea->is_arr()) {
            for (const auto &it : ea->arr) {
                AnimEventDef ev;
                ev.anim_alias = it.str_or("anim_alias");
                ev.requested_frame = it.int_or("requested_frame", 0);
                ev.clamped_frame = it.int_or("clamped_frame", 0);
                ev.command = it.str_or("command");
                ev.arg = it.str_or("arg");
                if (!ev.command.empty()) out_recipe.anim_events.push_back(std::move(ev));
            }
        }
    }
    return true;
}

bool wbmd6_recipe_save(df_coedit_bus_t *bus, const char *mod_dir, const Md6DocRecipe &recipe, df_diag_list_t *diags)
{
    std::string rel = wbmd6_recipe_rel_path(recipe.actor_name);
    std::string txt = json_stringify(wbmd6_recipe_to_json(recipe), true);
    return wbmd6_write_binary_transactional(bus, mod_dir, rel.c_str(),
                                            reinterpret_cast<const uint8_t *>(txt.data()),
                                            txt.size(), diags);
}

} /* namespace wbmd6 */
