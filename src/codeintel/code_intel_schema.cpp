/* code_intel_schema.cpp -- Complete 263-decl-type RTTI index (3,105 C++ structs,
 * 24,618 fields, 667 enums, 323 decl types = 263 shipped + 254 core.json runtime),
 * 12 custom-lexer grammars (250 renderParms), 46+ Rule-46/Graphics/Frontier archetypes,
 * 49 Lua API JSON loaders (~860 concrete callables, 28 namespaces, 27 handle kinds) +
 * 18 Lua SDK kits (16 kit_types.json + Phase 8 playable & frontier kits) with embedded
 * standalone fallback, workspace scanner, and 3-tier Lua static type inference.
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "code_intel_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

extern "C" {
#include "sdk_archetypes.h"
#include "../common/snapmap_decl_catalog.gen.inc"
}

namespace dfci {

#include "decl_schema_263.inc"
#include "superscript_catalog.inc"

static constexpr int kNumStrings     = (int)(sizeof(k_ci_strings) / sizeof(k_ci_strings[0]));
static constexpr int kNumStructs     = (int)(sizeof(k_ci_structs) / sizeof(k_ci_structs[0]));
static constexpr int kNumFields      = (int)(sizeof(k_ci_fields) / sizeof(k_ci_fields[0]));
static constexpr int kNumEnums       = (int)(sizeof(k_ci_enums) / sizeof(k_ci_enums[0]));
static constexpr int kNumEnumVals    = (int)(sizeof(k_ci_enum_vals) / sizeof(k_ci_enum_vals[0]));
static constexpr int kNumDeclTypes   = (int)(sizeof(k_ci_decl_types) / sizeof(k_ci_decl_types[0]));
static constexpr int kNumDeclAliases = (int)(sizeof(k_ci_decl_aliases) / sizeof(k_ci_decl_aliases[0]));
static constexpr int kNumRenderParms = (int)(sizeof(k_ci_render_parms) / sizeof(k_ci_render_parms[0]));

/* =========================================================================
 * Generic String, Path, File, Fuzzy & Levenshtein Helpers
 * ========================================================================= */

double ci_now_ms()
{
    static LARGE_INTEGER freq = { 0 };
    LARGE_INTEGER t;
    if (freq.QuadPart == 0) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t);
    return (double)t.QuadPart * 1000.0 / (double)freq.QuadPart;
}

char *ci_strdup(const std::string &s)
{
    char *p = static_cast<char *>(std::malloc(s.size() + 1));
    if (p) std::memcpy(p, s.data(), s.size() + 1);
    return p;
}

std::string ci_lower(const std::string &s)
{
    std::string o(s);
    for (char &c : o) {
        unsigned char u = (unsigned char)c;
        if (u >= 'A' && u <= 'Z') c = (char)(u + ('a' - 'A'));
    }
    return o;
}

std::string ci_trim(const std::string &s)
{
    size_t a = 0, b = s.size();
    while (a < b && std::isspace((unsigned char)s[a])) a++;
    while (b > a && std::isspace((unsigned char)s[b - 1])) b--;
    return s.substr(a, b - a);
}

std::string ci_to_forward(std::string s)
{
    for (char &c : s) if (c == '\\') c = '/';
    while (s.size() >= 2 && s[0] == '.' && s[1] == '/') s.erase(0, 2);
    return s;
}

std::string ci_to_backslash(std::string s)
{
    for (char &c : s) if (c == '/') c = '\\';
    return s;
}

std::string ci_path_join(const std::string &a, const std::string &b)
{
    if (a.empty()) return ci_to_backslash(b);
    std::string o = ci_to_backslash(a);
    while (!o.empty() && o.back() == '\\') o.pop_back();
    std::string bb = ci_to_backslash(b);
    while (!bb.empty() && bb.front() == '\\') bb.erase(0, 1);
    return o + "\\" + bb;
}

bool ci_starts_with(const std::string &s, const std::string &prefix)
{
    return s.size() >= prefix.size() && s.compare(0, prefix.size(), prefix) == 0;
}

bool ci_starts_with_ci(const std::string &s, const std::string &prefix)
{
    return s.size() >= prefix.size() && _strnicmp(s.c_str(), prefix.c_str(), prefix.size()) == 0;
}

bool ci_ends_with_ci(const std::string &s, const std::string &suffix)
{
    if (suffix.size() > s.size()) return false;
    return _stricmp(s.c_str() + (s.size() - suffix.size()), suffix.c_str()) == 0;
}

std::string ci_file_name_low(const std::string &path)
{
    std::string f = ci_to_forward(path);
    size_t sl = f.rfind('/');
    return ci_lower(sl == std::string::npos ? f : f.substr(sl + 1));
}

std::string ci_file_ext_low(const std::string &path)
{
    std::string fn = ci_file_name_low(path);
    size_t dot = fn.rfind('.');
    return dot == std::string::npos ? std::string() : fn.substr(dot);
}

std::string ci_strip_ext(const std::string &path)
{
    std::string f = ci_to_forward(path);
    size_t sl = f.rfind('/');
    size_t dot = f.rfind('.');
    if (dot != std::string::npos && (sl == std::string::npos || dot > sl)) {
        return f.substr(0, dot);
    }
    return f;
}

const char *ci_native_decl_type_for_ext(const std::string &ext_low)
{
    if (ext_low == ".ebolt")  return "ebolt";
    if (ext_low == ".flare")  return "flare";
    if (ext_low == ".ribbon") return "ribbon";
    if (ext_low == ".vo")     return "voiceover";
    if (ext_low == ".walkik") return "walkik";
    if (ext_low == ".def")    return "entitydef";
    if (ext_low == ".m2")     return "material";
    if (ext_low == ".af")     return "articulatedfigure";
    if (ext_low == ".aweb")   return "animweb";
    if (ext_low == ".md6def") return "md6def";
    if (ext_low == ".prt")    return "particle";
    if (ext_low == ".fx")     return "fx";
    if (ext_low == ".env")    return "env";
    if (ext_low == ".cloth")  return "cloth";
    if (ext_low == ".break")  return "breakable";
    if (ext_low == ".skin")   return "skins";
    if (ext_low == ".sndshd") return "sound";
    if (ext_low == ".vset")   return "visemeset";
    if (ext_low == ".tdef")   return "";
    return nullptr;
}

bool ci_is_decl_like_ext(const std::string &ext_low)
{
    if (ext_low == ".decl") return true;
    return ci_native_decl_type_for_ext(ext_low) != nullptr;
}

bool ci_read_file_bytes(const std::string &abs_path, std::vector<uint8_t> &out)
{
    out.clear();
    unsigned char *bytes = nullptr;
    size_t len = 0;
    if (!df_cli_read_file(abs_path.c_str(), &bytes, &len) || !bytes) return false;
    out.assign(bytes, bytes + len);
    std::free(bytes);
    return true;
}

bool ci_read_file_text(const std::string &abs_path, std::string &out)
{
    out.clear();
    unsigned char *bytes = nullptr;
    size_t len = 0;
    if (!df_cli_read_file(abs_path.c_str(), &bytes, &len) || !bytes) return false;
    size_t off = (len >= 3 && bytes[0] == 0xEF && bytes[1] == 0xBB && bytes[2] == 0xBF) ? 3 : 0;
    out.assign(reinterpret_cast<const char *>(bytes + off), len - off);
    std::free(bytes);
    return true;
}

int ci_levenshtein(const std::string &a, const std::string &b, int max_dist)
{
    int na = (int)a.size(), nb = (int)b.size();
    if (std::abs(na - nb) > max_dist) return max_dist + 1;
    if (na > 64 || nb > 64) return max_dist + 1;
    int dp[65];
    for (int j = 0; j <= nb; j++) dp[j] = j;
    for (int i = 1; i <= na; i++) {
        int prev = dp[0];
        dp[0] = i;
        int row_min = dp[0];
        char ca = (char)std::tolower((unsigned char)a[(size_t)(i - 1)]);
        for (int j = 1; j <= nb; j++) {
            int cur = dp[j];
            char cb = (char)std::tolower((unsigned char)b[(size_t)(j - 1)]);
            int cost = (ca == cb) ? 0 : 1;
            int v = prev + cost;
            if (dp[j] + 1 < v) v = dp[j] + 1;
            if (dp[j - 1] + 1 < v) v = dp[j - 1] + 1;
            dp[j] = v;
            if (v < row_min) row_min = v;
            prev = cur;
        }
        if (row_min > max_dist) return max_dist + 1;
    }
    return dp[nb];
}

int ci_fuzzy_score(const std::string &candidate, const std::string &query)
{
    if (query.empty()) return 100;
    std::string cl = ci_lower(candidate);
    std::string ql = ci_lower(query);
    if (cl == ql) return 1000;
    if (ci_starts_with(cl, ql)) return 850 - (int)std::min<size_t>(cl.size() - ql.size(), 120);
    /* Segment boundary prefix match (after '/', '_', '.') */
    size_t pos = cl.find(ql);
    if (pos != std::string::npos) {
        if (pos > 0 && (cl[pos - 1] == '/' || cl[pos - 1] == '_' || cl[pos - 1] == '.' || cl[pos - 1] == ':')) {
            return 720 - (int)std::min<size_t>(pos, 100);
        }
        return 560 - (int)std::min<size_t>(pos, 120);
    }
    /* Subsequence match */
    size_t qi = 0;
    int bonus = 0;
    for (size_t ci = 0; ci < cl.size() && qi < ql.size(); ci++) {
        if (cl[ci] == ql[qi]) {
            if (ci == 0 || cl[ci - 1] == '_' || cl[ci - 1] == '/' || std::isupper((unsigned char)candidate[ci])) {
                bonus += 12;
            }
            qi++;
        }
    }
    if (qi == ql.size()) return 300 + bonus - (int)std::min<size_t>(cl.size(), 100);
    return -1;
}

/* =========================================================================
 * RTTI Accessors over decl_schema_263.inc
 * ========================================================================= */

static inline const char *str_at(uint16_t id)
{
    return id < (uint16_t)kNumStrings ? k_ci_strings[id] : "";
}

int rtti_struct_count() { return kNumStructs; }
int rtti_field_count() { return kNumFields; }
int rtti_enum_count() { return kNumEnums; }
int rtti_enum_value_count() { return kNumEnumVals; }

const char *rtti_struct_name(int struct_id)
{
    if (struct_id < 0 || struct_id >= kNumStructs) return "";
    return str_at(k_ci_structs[struct_id].name_id);
}

int rtti_struct_parent(int struct_id)
{
    if (struct_id < 0 || struct_id >= kNumStructs) return -1;
    return k_ci_structs[struct_id].parent_id;
}

bool rtti_struct_is_entity(int struct_id)
{
    return struct_id >= 0 && struct_id < kNumStructs && k_ci_structs[struct_id].is_entity != 0;
}

bool rtti_struct_is_decl(int struct_id)
{
    return struct_id >= 0 && struct_id < kNumStructs && k_ci_structs[struct_id].is_decl != 0;
}

void rtti_collect_struct_fields(int struct_id, std::vector<CiStructFieldView> &out_fields)
{
    out_fields.clear();
    if (struct_id < 0 || struct_id >= kNumStructs) return;
    std::vector<int> chain;
    int cur = struct_id;
    int guard = 0;
    while (cur >= 0 && cur < kNumStructs && guard++ < 32) {
        chain.push_back(cur);
        cur = k_ci_structs[cur].parent_id;
    }
    /* Derived-first deduplication, or root-first ordering */
    std::unordered_set<std::string> seen;
    for (int sid : chain) {
        const CiRawStructRow &sr = k_ci_structs[sid];
        const char *owner = str_at(sr.name_id);
        for (uint32_t i = 0; i < sr.field_count; i++) {
            const CiRawFieldRow &fr = k_ci_fields[sr.first_field + i];
            const char *fname = str_at(fr.name_id);
            if (!seen.insert(ci_lower(fname)).second) continue;
            CiStructFieldView v;
            v.name = fname;
            v.raw_type = str_at(fr.type_id);
            v.owner_struct = owner;
            v.target_id = fr.target_id;
            v.kind = fr.kind;
            v.is_array = fr.is_array != 0;
            out_fields.push_back(v);
        }
    }
}

bool rtti_lookup_struct_field(int struct_id, const std::string &field_name, CiStructFieldView &out_field)
{
    if (struct_id < 0 || struct_id >= kNumStructs || field_name.empty()) return false;
    int cur = struct_id;
    int guard = 0;
    while (cur >= 0 && cur < kNumStructs && guard++ < 32) {
        const CiRawStructRow &sr = k_ci_structs[cur];
        const char *owner = str_at(sr.name_id);
        for (uint32_t i = 0; i < sr.field_count; i++) {
            const CiRawFieldRow &fr = k_ci_fields[sr.first_field + i];
            const char *fname = str_at(fr.name_id);
            if (_stricmp(fname, field_name.c_str()) == 0) {
                out_field.name = fname;
                out_field.raw_type = str_at(fr.type_id);
                out_field.owner_struct = owner;
                out_field.target_id = fr.target_id;
                out_field.kind = fr.kind;
                out_field.is_array = fr.is_array != 0;
                return true;
            }
        }
        cur = sr.parent_id;
    }
    return false;
}

const char *rtti_enum_name(int enum_id)
{
    if (enum_id < 0 || enum_id >= kNumEnums) return "";
    return str_at(k_ci_enums[enum_id].name_id);
}

void rtti_collect_enum_values(int enum_id, std::vector<const char *> &out_vals)
{
    out_vals.clear();
    if (enum_id < 0 || enum_id >= kNumEnums) return;
    const CiRawEnumRow &er = k_ci_enums[enum_id];
    out_vals.reserve(er.val_count);
    for (uint32_t i = 0; i < er.val_count; i++) {
        out_vals.push_back(str_at(k_ci_enum_vals[er.first_val + i]));
    }
}

bool rtti_enum_has_value(int enum_id, const std::string &val)
{
    if (enum_id < 0 || enum_id >= kNumEnums) return false;
    const CiRawEnumRow &er = k_ci_enums[enum_id];
    for (uint32_t i = 0; i < er.val_count; i++) {
        if (_stricmp(str_at(k_ci_enum_vals[er.first_val + i]), val.c_str()) == 0) return true;
    }
    return false;
}

bool ci_is_non_editable_entity_flag(const std::string &field_name, const char **out_canon)
{
    static const char *const k_non_editable_flags[] = {
        "allowSounds",
        "selected",
        "isDormant",
        "spawnedFromConsole",
        "usingJobsForThink",
        "sortedForBatching"
    };
    for (const char *fl : k_non_editable_flags) {
        if (_stricmp(field_name.c_str(), fl) == 0) {
            if (out_canon) *out_canon = fl;
            return true;
        }
    }
    return false;
}

static CiListElemInfo build_list_elem_info_for_field(const GlobalSchema &gs,
                                                     const char *raw_type_cstr,
                                                     uint8_t field_kind,
                                                     int16_t field_target_id,
                                                     bool field_is_array)
{
    CiListElemInfo info;
    std::string rt = ci_trim(raw_type_cstr ? raw_type_cstr : "");
    if (rt.empty()) return info;

    bool is_tmpl_list = (ci_starts_with(rt, "idList ") || ci_starts_with(rt, "idList<") ||
                         ci_starts_with(rt, "idStaticList ") || ci_starts_with(rt, "idStaticList<") ||
                         ci_starts_with(rt, "idGrowableList ") || ci_starts_with(rt, "idGrowableList<") ||
                         ci_starts_with(rt, "idLazyStaticList ") || ci_starts_with(rt, "idLazyStaticList<"));
    bool has_c_array = (!is_tmpl_list && rt.find('[') != std::string::npos);
    if (!field_is_array && !is_tmpl_list && !has_c_array) return info;

    info.is_list = true;
    info.is_dynamic_idlist = is_tmpl_list;

    bool was_truncated = ci_ends_with_ci(rt, "...");
    std::string inner;
    if (is_tmpl_list) {
        size_t lt = rt.find('<');
        if (lt != std::string::npos) {
            int depth = 0;
            size_t end_p = rt.size();
            for (size_t i = lt + 1; i < rt.size(); i++) {
                char c = rt[i];
                if (c == '<') depth++;
                else if (c == '>') {
                    if (depth == 0) { end_p = i; break; }
                    depth--;
                } else if (c == ',' && depth == 0) {
                    end_p = i;
                    break;
                }
            }
            inner = ci_trim(rt.substr(lt + 1, end_p - (lt + 1)));
        }
    } else if (has_c_array) {
        size_t br = rt.find('[');
        inner = ci_trim(rt.substr(0, br));
    } else {
        inner = rt;
    }

    if (ci_ends_with_ci(inner, "...")) {
        was_truncated = true;
        inner = ci_trim(inner.substr(0, inner.size() - 3));
    }

    bool had_ptr = false;
    while (!inner.empty()) {
        if (ci_starts_with(inner, "const ") || ci_starts_with(inner, "const\t")) {
            inner = ci_trim(inner.substr(6));
        } else if (ci_starts_with(inner, "struct ")) {
            inner = ci_trim(inner.substr(7));
        } else if (ci_starts_with(inner, "class ")) {
            inner = ci_trim(inner.substr(6));
        } else if (ci_starts_with(inner, "enum ")) {
            inner = ci_trim(inner.substr(5));
        } else if (inner.back() == '*' || inner.back() == '&') {
            if (inner.back() == '*') had_ptr = true;
            inner.pop_back();
            inner = ci_trim(inner);
        } else if (ci_ends_with_ci(inner, " const")) {
            inner = ci_trim(inner.substr(0, inner.size() - 6));
        } else {
            break;
        }
    }

    /* Collapse spaces around `::` */
    std::string clean_inner;
    clean_inner.reserve(inner.size());
    for (size_t i = 0; i < inner.size(); i++) {
        if (inner[i] == ' ' && (i + 2 < inner.size() && inner[i + 1] == ':' && inner[i + 2] == ':')) {
            continue;
        }
        if (inner[i] == ' ' && i >= 2 && inner[i - 1] == ':' && inner[i - 2] == ':') {
            continue;
        }
        clean_inner.push_back(inner[i]);
    }
    info.elem_type_name = clean_inner;

    /* 1. Direct RTTI schema target_id when already populated */
    if (field_target_id >= 0) {
        info.elem_kind = field_kind;
        info.target_id = field_target_id;
        return info;
    }

    /* 2. Recover target_id & elem_kind from normalized C++ element type string */
    std::string norm;
    norm.reserve(clean_inner.size());
    for (size_t i = 0; i < clean_inner.size(); i++) {
        if (clean_inner[i] == ':' && i + 1 < clean_inner.size() && clean_inner[i + 1] == ':') {
            norm.push_back('_');
            i++;
        } else {
            norm.push_back(clean_inner[i]);
        }
    }
    std::string low = ci_lower(norm);
    if (low.empty()) {
        info.elem_kind = field_kind;
        return info;
    }

    if (low == "bool") {
        info.elem_kind = CI_FK_BOOL;
        return info;
    }
    if (low == "int" || low == "float" || low == "double" || low == "short" || low == "long" ||
        low == "unsigned int" || low == "char" || low == "unsigned char" ||
        ci_starts_with(low, "uint") || ci_starts_with(low, "int8") || ci_starts_with(low, "int16") ||
        ci_starts_with(low, "int32") || ci_starts_with(low, "int64") || low == "idtypesafeTime") {
        info.elem_kind = CI_FK_NUMBER;
        return info;
    }
    if (low == "idstr" || low == "idatomicstring" || low == "idstrid" || low == "idgameeventstr") {
        info.elem_kind = CI_FK_STRING;
        return info;
    }

    /* Check pointer-to-decl (`const idDeclEntityDef *`, `idMaterial2 *`, `idSoundShader *`) */
    if (had_ptr || ci_starts_with(low, "iddecl") || low == "idmaterial2" || low == "idmaterial" ||
        low == "idsoundshader" || low == "idsoundevent") {
        for (size_t di = 0; di < gs.decl_types.size(); di++) {
            const CiDeclType &dt = gs.decl_types[di];
            if (!dt.cpp_struct.empty() && ci_lower(dt.cpp_struct) == low) {
                info.elem_kind = CI_FK_REF;
                info.target_id = (int16_t)di;
                return info;
            }
        }
        if (low == "idmaterial2" || low == "idmaterial") {
            auto dit = gs.decl_type_by_key.find("material");
            if (dit != gs.decl_type_by_key.end()) {
                info.elem_kind = CI_FK_REF;
                info.target_id = (int16_t)dit->second;
                return info;
            }
        }
    }

    auto sit = gs.struct_by_lower.find(low);
    if (sit != gs.struct_by_lower.end()) {
        if (had_ptr && rtti_struct_is_decl(sit->second)) {
            info.elem_kind = CI_FK_REF;
            info.target_id = -1;
        } else {
            info.elem_kind = (low == "idvec2" || low == "idvec3" || low == "idvec4" ||
                              low == "idcolor" || low == "idangles") ? CI_FK_VEC : CI_FK_STRUCT;
            info.target_id = (int16_t)sit->second;
        }
        return info;
    }

    auto eit = gs.enum_by_lower.find(low);
    if (eit != gs.enum_by_lower.end()) {
        info.elem_kind = CI_FK_ENUM;
        info.target_id = (int16_t)eit->second;
        return info;
    }

    /* Unique prefix recovery for 53-char `...`-truncated raw_type entries */
    if (was_truncated && low.size() >= 10) {
        int matched_sid = -1;
        int sid_hits = 0;
        for (const auto &kv : gs.struct_by_lower) {
            if (ci_starts_with(kv.first, low)) {
                matched_sid = kv.second;
                if (++sid_hits > 1) break;
            }
        }
        if (sid_hits == 1 && matched_sid >= 0) {
            info.elem_kind = CI_FK_STRUCT;
            info.target_id = (int16_t)matched_sid;
            info.elem_type_name = rtti_struct_name(matched_sid);
            return info;
        }
        int matched_eid = -1;
        int eid_hits = 0;
        for (const auto &kv : gs.enum_by_lower) {
            if (ci_starts_with(kv.first, low)) {
                matched_eid = kv.second;
                if (++eid_hits > 1) break;
            }
        }
        if (eid_hits == 1 && matched_eid >= 0) {
            info.elem_kind = CI_FK_ENUM;
            info.target_id = (int16_t)matched_eid;
            info.elem_type_name = rtti_enum_name(matched_eid);
            return info;
        }
    }

    info.elem_kind = field_kind;
    return info;
}

bool rtti_resolve_list_element(const CiStructFieldView &fv, CiListElemInfo &out_elem)
{
    out_elem = CiListElemInfo();
    const GlobalSchema &gs = global_schema();
    std::string key = std::string(fv.raw_type ? fv.raw_type : "") + "|" +
                      std::to_string((int)fv.kind) + "|" +
                      std::to_string((int)fv.target_id) + "|" +
                      (fv.is_array ? "1" : "0");
    auto it = gs.list_elem_by_type.find(key);
    if (it != gs.list_elem_by_type.end()) {
        out_elem = it->second;
        return out_elem.is_list;
    }
    out_elem = build_list_elem_info_for_field(gs, fv.raw_type, fv.kind, fv.target_id, fv.is_array);
    return out_elem.is_list;
}

/* =========================================================================
 * 12 Custom-Lexer Grammars & 46+ Rule-46/Graphics/Frontier Archetypes
 * ========================================================================= */

static CiArchetypeField fld(const char *name, const char *vtype, const char *def_val,
                            const char *doc, bool req = false, const char *asset_ns = "",
                            std::vector<std::string> enums = {})
{
    CiArchetypeField f;
    f.name = name;
    f.val_type = vtype;
    f.default_val = def_val ? def_val : "";
    f.doc = doc ? doc : "";
    f.required = req;
    f.asset_ns = asset_ns ? asset_ns : "";
    f.enum_values = std::move(enums);
    return f;
}

static void populate_custom_grammars(GlobalSchema &gs)
{
    auto add_cg = [&](uint8_t id, const char *name, const char *folder, const char *doc,
                      std::vector<CiArchetypeField> kw, std::vector<CiArchetypeSubBlock> subs = {}) {
        CiCustomGrammar cg;
        cg.id = id;
        cg.name = name;
        cg.folder_hint = folder;
        cg.doc = doc;
        cg.keywords = std::move(kw);
        cg.sub_blocks = std::move(subs);
        size_t idx = gs.custom_grammars.size();
        gs.custom_grammars.push_back(std::move(cg));
        gs.custom_grammar_by_id[id] = idx;
        gs.custom_grammar_by_name[ci_lower(name)] = idx;
    };

    /* 1. material */
    CiArchetypeSubBlock rp_sub;
    rp_sub.name = "renderParms";
    rp_sub.doc = "Typed DOOM 2016 material shader parameters (140+ renderParms).";
    for (const auto &rp : gs.render_parms) {
        const char *vt = (rp.kind == "Tex2D" || rp.kind == "TexCube" || rp.kind == "Tex3D") ? "asset" : "vec4";
        const char *ns = (rp.kind == "Tex2D" || rp.kind == "TexCube" || rp.kind == "Tex3D") ? "textures/" : "";
        rp_sub.fields.push_back(fld(rp.name.c_str(), vt, rp.def_val.c_str(),
                                    ("DOOM 2016 renderParm (" + rp.kind + ").").c_str(), false, ns));
    }
    CiArchetypeSubBlock parms_sub = rp_sub;
    parms_sub.name = "parms";

    add_cg(CI_CG_MATERIAL, "material", "materials/",
           "DOOM 2016 idMaterial2 custom-lexer surface shader declaration.",
           {
               fld("renderProg", "string", "skinvmtr", "Primary render program."),
               fld("ambientprogram", "string", "skinvmtr", "Ambient/lit stage render program."),
               fld("stageprogram", "string", "transsortblend", "Translucent/GUI stage program."),
               fld("zprepassprogram", "string", "prezdrawstatic", "Depth pre-pass program."),
               fld("shadowprogram", "string", "", "Shadow map render program."),
               fld("particlelightatlasprogram", "string", "particlelightatlas", "Lit particle atlas program."),
               fld("twosided", "bool", "0", "Disable backface culling."),
               fld("translucent", "bool", "0", "Render in blended translucent pass."),
               fld("alphatest", "number", "0.5", "Alpha cutout threshold."),
               fld("noshadows", "bool", "0", "Do not cast dynamic shadows."),
               fld("noselfshadow", "bool", "0", "Disable self-shadowing."),
               fld("polygonoffset", "number", "1", "Depth bias against z-fighting."),
               fld("surfaceflags", "string", "surf_solid", "Collision/surface type flags."),
               fld("stagesortadjust", "int", "0", "Draw sort order adjustment."),
               fld("packedspec", "bool", "0", "Read unpacked virtual-texture specular."),
               fld("usewoundclip", "bool", "1", "Enable gore wound-sphere mesh clipping."),
               fld("videoMap", "asset", "", "Bink2 .bk2 video texture stage.", false, "movies/"),
               fld("renderParms", "block", "", "Material renderParm uniform/texture block."),
               fld("parms", "block", "", "Material parms block.")
           },
           { rp_sub, parms_sub });

    /* 2. md6Def */
    add_cg(CI_CG_MD6DEF, "md6Def", "meshes/",
           "DOOM 2016 idDeclMD6 skeletal rig, socket tag, and animation clip table.",
           {
               fld("mesh", "asset", "", "Path to .bmd6model skeletal mesh.", true, "meshes/"),
               fld("skeleton", "asset", "", "Path to .bmd6skl skeleton binary.", false, "meshes/"),
               fld("bounds", "vec3", "", "Explicit model bounding box."),
               fld("channelGroup", "string", "", "Named joint weight channel group."),
               fld("tag", "block", "", "Authored socket tag attached to a parent joint."),
               fld("tagData", "block", "", "Socket tag container block."),
               fld("anim", "block", "", "Animation clip alias and frame events."),
               fld("animAliases", "block", "", "Animation alias mapping block.")
           },
           {
               { "tag", true, "Authored MD6 socket tag.", {
                   fld("parent", "string", "origin", "Parent skeleton joint name.", true, "joint"),
                   fld("offset", "vec3", "0 0 0", "Local XYZ offset from parent joint."),
                   fld("angles", "vec3", "0 0 0", "Local pitch/yaw/roll offset in degrees.")
               }},
               { "anim", true, "Animation clip alias and frame events.", {
                   fld("animFile", "asset", "", "Path to .bmd6anim clip.", false, "animations/"),
                   fld("event", "block", "", "Frame event block."),
                   fld("frame", "int", "0", "Frame index (< numFrames - 1).")
               }}
           });

    /* 3. articulatedFigure (idDeclAF -- all 8 native sub-parsers + 7 body shape primitives) */
    add_cg(CI_CG_ARTICULATED_FIGURE, "articulatedFigure", "decls/articulatedfigure/",
           "DOOM 2016 idDeclAF custom ragdoll physics: settings, 7 body shape primitives, and 6 joint constraint solvers.",
           {
               fld("settings", "block", "", "Global ragdoll simulation settings."),
               fld("body", "block", "", "Rigid physics body bound to a skeleton joint (forbids \"origin\" and \"world\")."),
               fld("fixed", "block", "", "Rigid weld constraint locking body1 and body2."),
               fld("ballAndSocketJoint", "block", "", "3-DOF ball-and-socket cone/pyramid ragdoll joint constraint."),
               fld("universalJoint", "block", "", "2-shaft universal ragdoll joint constraint."),
               fld("hinge", "block", "", "1-DOF hinge constraint (align axis with child bind-pose local Y)."),
               fld("slider", "block", "", "1-DOF prismatic slider constraint."),
               fld("spring", "block", "", "Damped spring-distance constraint between two bodies."),
               fld("constraint", "block", "", "Legacy constraint block alias.")
           },
           {
               { "settings", false, "Global idDeclAF ragdoll settings.", {
                   fld("model", "asset", "", "Target md6Def declaration.", true, "meshes/"),
                   fld("clipMaterial", "asset", "", "Collision surface material.", false, "materials/"),
                   fld("defaultBouncyness", "number", "0.0", "Default body restitution."),
                   fld("defaultLinearFriction", "number", "0.05", "Default linear velocity damping."),
                   fld("defaultAngularFriction", "number", "0.05", "Default angular velocity damping."),
                   fld("defaultContactFriction", "number", "0.8", "Default surface contact friction."),
                   fld("defaultConstraintFriction", "number", "0.5", "Default joint constraint friction."),
                   fld("suspendSpeed", "string", "", "Linear/angular sleep velocity thresholds."),
                   fld("noMoveTime", "number", "1.0", "Seconds below threshold before ragdoll sleeps."),
                   fld("noMoveTranslation", "number", "1.0", "Translation sleep epsilon."),
                   fld("noMoveRotation", "number", "1.0", "Rotation sleep epsilon."),
                   fld("minMoveTime", "number", "0.5", "Minimum active simulation time (s)."),
                   fld("maxMoveTime", "number", "10.0", "Maximum simulation time before forced rest (s)."),
                   fld("contents", "string", "corpse", "Collision contents mask."),
                   fld("clipMask", "string", "solid", "Collision query clipMask (omit corpse on stock-parity demons)."),
                   fld("selfCollision", "bool", "true", "Enable inter-body self-collision."),
                   fld("solverConstants", "string", "", "LCP solver stiffness/ERP tuning constants."),
                   fld("syncSolverConstants", "string", "", "Synced interaction solver constants.")
               }},
               { "body", true, "idDeclAF_Body rigid body (7 shape primitives: box, octahedron, dodecahedron, cylinder, cone, bone, custom).", {
                   fld("joint", "string", "", "Bound MD6 skeleton joint name (auto-lowercased).", true, "joint"),
                   fld("model", "enum", "dodecahedron", "Body collision shape primitive.", true, "",
                       {"box", "octahedron", "dodecahedron", "cylinder", "cone", "bone", "custom"}),
                   fld("box", "string", "( -4 -4 -4 ), ( 4 4 4 )", "Shape type 1: axis-aligned box(v1, v2)."),
                   fld("octahedron", "string", "( -4 -4 -4 ), ( 4 4 4 )", "Shape type 2: octahedron(v1, v2)."),
                   fld("dodecahedron", "string", "( -4 -4 -4 ), ( 4 4 4 )", "Shape type 3: dodecahedron(v1, v2)."),
                   fld("cylinder", "string", "( -4 -4 -8 ), ( 4 4 8 ), 6", "Shape type 4: cylinder(v1, v2, numSides)."),
                   fld("cone", "string", "( -4 -4 -8 ), ( 4 4 8 ), 6", "Shape type 6: cone(v1, v2, numSides)."),
                   fld("bone", "string", "joint( \"\" ), joint( \"\" ), 4.0", "Shape type 7: capsule bone(v1, v2, width)."),
                   fld("custom", "asset", "", "Shape type 10: custom(\"<bcm_path>\", v1, v2) loading a .bcm hull.", false, "meshes/"),
                   fld("mod", "enum", "orientation", "Skeleton joint transform modification mode.", false, "",
                       {"orientation", "position", "both"}),
                   fld("origin", "vec3", "( 0 0 0 )", "Body center origin or joint(\"...\")."),
                   fld("angles", "vec3", "( 0 0 0 )", "Body pitch/yaw/roll orientation."),
                   fld("density", "number", "0.2", "Mass density (> 0)."),
                   fld("inertiaScale", "vec3", "", "Inertia tensor scale matrix/vector."),
                   fld("linearFriction", "number", "0.05", "Linear damping override."),
                   fld("angularFriction", "number", "0.05", "Angular damping override."),
                   fld("contactFriction", "number", "0.8", "Surface contact friction override."),
                   fld("contents", "string", "", "Per-body collision contents mask."),
                   fld("clipMask", "string", "", "Per-body collision clipMask."),
                   fld("selfCollision", "bool", "true", "Allow self-collision against sibling bodies."),
                   fld("bouncyness", "number", "0.0", "Restitution bounce factor."),
                   fld("noSyncCollide", "bool", "false", "Disable collision during sync animations."),
                   fld("clearClipMaskInSolid", "bool", "false", "Clear clipMask if spawned intersecting solid."),
                   fld("containedjoints", "string", "", "Wildcard list of child skeleton joints driven by this body."),
                   fld("frictionDirection", "vec3", "", "Anisotropic contact friction direction."),
                   fld("contactMotorDirection", "vec3", "", "Contact surface motor direction.")
               }},
               { "fixed", true, "Fixed rigid weld constraint.", {
                   fld("body1", "string", "", "Constrained child body name.", true),
                   fld("body2", "string", "", "Parent reference body name.", true),
                   fld("syncConstraint", "bool", "false", "Keep active during synced animations.")
               }},
               { "ballAndSocketJoint", true, "Ball-and-socket 3-DOF ragdoll joint constraint.", {
                   fld("body1", "string", "", "Constrained child body name.", true),
                   fld("body2", "string", "", "Parent reference body name.", true),
                   fld("anchor", "string", "", "Anchor joint(\"...\") or vector.", true, "joint"),
                   fld("shafts", "string", "", "Primary twist and limit shaft vectors."),
                   fld("conelimit", "string", "", "Cone axis and half-angle limit."),
                   fld("pyramidlimit", "string", "", "Pyramid angular limit planes."),
                   fld("limitFudge", "number", "0.0", "Constraint limit softness."),
                   fld("friction", "number", "0.5", "Internal joint friction."),
                   fld("syncConstraint", "bool", "false", "Active during synced animations."),
                   fld("minTwist", "number", "-30", "Minimum twist angle in degrees."),
                   fld("maxTwist", "number", "30", "Maximum twist angle in degrees.")
               }},
               { "universalJoint", true, "Universal 2-shaft ragdoll joint constraint.", {
                   fld("body1", "string", "", "Constrained child body name.", true),
                   fld("body2", "string", "", "Parent reference body name.", true),
                   fld("anchor", "string", "", "Anchor joint(\"...\") or vector.", true, "joint"),
                   fld("shafts", "string", "", "Two orthogonal shaft axes."),
                   fld("conelimit", "string", "", "Cone angular limit."),
                   fld("pyramidlimit", "string", "", "Pyramid angular limit."),
                   fld("limitFudge", "number", "0.0", "Constraint limit softness."),
                   fld("friction", "number", "0.5", "Internal joint friction."),
                   fld("syncConstraint", "bool", "false", "Active during synced animations."),
                   fld("minTwist", "number", "-20", "Minimum twist angle in degrees."),
                   fld("maxTwist", "number", "20", "Maximum twist angle in degrees.")
               }},
               { "hinge", true, "Hinge 1-DOF elbow/knee constraint (align axis with child local Y).", {
                   fld("body1", "string", "", "Constrained child body name.", true),
                   fld("body2", "string", "", "Parent reference body name.", true),
                   fld("anchor", "string", "", "Hinge pivot joint(\"...\") or vector.", true, "joint"),
                   fld("shafts", "string", "", "Hinge rotation axis (must align with child local Y)."),
                   fld("limit", "string", "-5, 120, 0", "Min angle, max angle, and rest angle in degrees."),
                   fld("limitFudge", "number", "0.0", "Hinge limit softness."),
                   fld("friction", "number", "0.5", "Hinge rotational friction."),
                   fld("syncConstraint", "bool", "false", "Active during synced animations."),
                   fld("minTwist", "number", "0", "Minimum twist angle."),
                   fld("maxTwist", "number", "0", "Maximum twist angle.")
               }},
               { "slider", true, "Prismatic 1-DOF linear slider constraint.", {
                   fld("body1", "string", "", "Constrained child body name.", true),
                   fld("body2", "string", "", "Parent reference body name.", true),
                   fld("friction", "number", "0.5", "Linear slide friction."),
                   fld("syncConstraint", "bool", "false", "Active during synced animations.")
               }},
               { "spring", true, "Damped spring constraint.", {
                   fld("body1", "string", "", "First connected body name.", true),
                   fld("body2", "string", "", "Second connected body name.", true),
                   fld("anchor1", "string", "", "Attachment anchor on body1.", false, "joint"),
                   fld("anchor2", "string", "", "Attachment anchor on body2.", false, "joint"),
                   fld("friction", "number", "0.1", "Spring internal friction."),
                   fld("stretch", "number", "50.0", "Extension spring stiffness."),
                   fld("compress", "number", "50.0", "Compression spring stiffness."),
                   fld("damping", "number", "2.0", "Velocity damping coefficient."),
                   fld("restLength", "number", "16.0", "Equilibrium rest length."),
                   fld("minLength", "number", "4.0", "Hard minimum compression length."),
                   fld("maxLength", "number", "32.0", "Hard maximum extension length."),
                   fld("syncConstraint", "bool", "false", "Active during synced animations.")
               }},
               { "constraint", true, "Legacy ragdoll constraint block.", {
                   fld("type", "enum", "ballAndSocketJoint", "Constraint kind.", false, "",
                       {"fixed", "ballAndSocketJoint", "universalJoint", "hinge", "slider", "spring"}),
                   fld("body1", "string", "", "First AF body name."),
                   fld("body2", "string", "", "Second AF body name."),
                   fld("anchor", "string", "", "Anchor skeleton joint.", false, "joint")
               }}
           });

    /* 4. animWeb */
    add_cg(CI_CG_ANIMWEB, "animWeb", "decls/animweb/",
           "DOOM 2016 idDeclAnimWeb state machine and 1P hands_subweb blend graph.",
           {
               fld("model", "asset", "", "Target md6Def model.", true, "meshes/"),
               fld("defaultSubWeb", "string", "combat", "Initial sub-web entered on spawn."),
               fld("hands_subweb", "string", "", "1P weapon/throwable sub-web name."),
               fld("subWeb", "block", "", "Named animation sub-web."),
               fld("state", "block", "", "Animation state node."),
               fld("edge", "block", "", "Transition edge between states.")
           },
           {
               { "subWeb", true, "AnimWeb sub-graph.", {
                   fld("state", "block", "", "State node inside subWeb."),
                   fld("edge", "block", "", "Transition edge inside subWeb.")
               }},
               { "state", true, "AnimWeb state node.", {
                   fld("anim", "string", "", "MD6 clip alias.", true, "clip"),
                   fld("rate", "number", "1.0", "Playback speed multiplier."),
                   fld("wrapMode", "enum", "clamp", "Wrap mode.", false, "", {"clamp", "loop", "pingpong"}),
                   fld("blendIn", "number", "0.15", "Blend-in duration in seconds."),
                   fld("frameEvent", "string", "", "Frame event trigger.")
               }},
               { "edge", true, "AnimWeb transition edge.", {
                   fld("blendIn", "number", "0.12", "Transition blend duration (s)."),
                   fld("via", "string", "", "Optional intermediate transition state."),
                   fld("weightGroup", "string", "", "Partial-body joint weight group.")
               }}
           });

    /* 5. breakable */
    add_cg(CI_CG_BREAKABLE, "breakable", "decls/breakable/",
           "DOOM 2016 idDeclBreakable discrete fracture (.dmodel) declaration.",
           {
               fld("model", "asset", "", "Fractured .dmodel asset path.", true, "meshes/"),
               fld("impulseThreshold", "number", "250", "Minimum impulse required to shatter."),
               fld("health", "number", "25", "Hit points before fracture."),
               fld("fx", "asset", "", "Shatter FX decl.", false, "effects/"),
               fld("sound", "asset", "", "Shatter sound shader.", false, "sounds/"),
               fld("piece", "block", "", "Per-piece mass and debris lifetime.")
           },
           {
               { "piece", true, "Fracture piece tuning.", {
                   fld("mass", "number", "4.0", "Piece mass."),
                   fld("stayTime", "number", "8.0", "Seconds before piece fades out.")
               }}
           });

    /* 6. table */
    add_cg(CI_CG_TABLE, "table", "decls/table/",
           "DOOM 2016 idDeclTable 1D float lookup curve.",
           {
               fld("clamp", "bool", "true", "Clamp input index instead of wrapping."),
               fld("snap", "bool", "false", "Step-snap without linear interpolation."),
               fld("values", "block", "", "Brace-enclosed float sample list.")
           });

    /* 7. sound */
    add_cg(CI_CG_SOUND, "sound", "sounds/",
           "DOOM 2016 idSoundShader Wwise event & spatial attenuation declaration.",
           {
               fld("wwiseEvent", "string", "", "Wwise play_* event name."),
               fld("minDistance", "number", "80", "Full-volume inner radius (game units)."),
               fld("maxDistance", "number", "1600", "Attenuation cutoff outer radius (game units)."),
               fld("volume", "number", "0", "Gain offset in dB."),
               fld("pitch", "number", "1.0", "Pitch multiplier."),
               fld("shakes", "number", "0.0", "View shake amplitude driven by envelope."),
               fld("unclamped", "bool", "false", "Allow > 0 dB gain."),
               fld("noOcclusion", "bool", "false", "Bypass portal sound occlusion."),
               fld("omnidirectional", "bool", "false", "Disable stereo panning."),
               fld("looping", "bool", "false", "Loop continuously until stopped."),
               fld("soundShaderParms", "block", "", "Nested spatial attenuation block.")
           });

    /* 8. skins */
    add_cg(CI_CG_SKINS, "skins", "decls/skins/",
           "DOOM 2016 idDeclSkins surface material remapping table.",
           {
               fld("model", "asset", "", "Optional target model filter.", false, "meshes/"),
               fld("remap", "asset", "", "Source-to-target material pair.", false, "materials/")
           });

    /* 9. visemeSet */
    add_cg(CI_CG_VISEMESET, "visemeSet", "decls/visemeset/",
           "DOOM 2016 idDeclVisemeSet phoneme-to-facial-joint/morph lip-sync mapping.",
           {
               fld("skeleton", "asset", "", "Facial skeleton .bmd6skl.", false, "meshes/"),
               fld("smoothing", "number", "0.08", "Viseme blend smoothing time (s)."),
               fld("viseme", "block", "", "Phoneme pose definition.")
           },
           {
               { "viseme", true, "Viseme phoneme target.", {
                   fld("phoneme", "string", "AA", "Phoneme code."),
                   fld("joint", "string", "", "Driven facial bone.", false, "joint"),
                   fld("morph", "string", "", "Driven blendshape target."),
                   fld("weight", "number", "1.0", "Target weight 0..1.")
               }}
           });

    /* 10. renderParm */
    add_cg(CI_CG_RENDERPARM, "renderParm", "decls/renderparm/",
           "DOOM 2016 idDeclRenderParm shader uniform or sampler slot declaration.",
           {
               fld("Tex2D", "asset", "", "2D texture sampler binding.", false, "textures/"),
               fld("TexCube", "asset", "", "Cubemap sampler binding.", false, "textures/"),
               fld("Tex3D", "asset", "", "3D volume texture binding.", false, "textures/"),
               fld("Vec", "vec4", "{ 0, 0, 0, 0 }", "4-float vector uniform default."),
               fld("Float", "number", "0", "Scalar float uniform default."),
               fld("srgb", "bool", "0", "Hardware sRGB decode flag.")
           });

    /* 11. renderProg */
    add_cg(CI_CG_RENDERPROG, "renderProg", "decls/renderprog/",
           "DOOM 2016 idDeclRenderProg GPU shader pipeline declaration.",
           {
               fld("parms", "block", "", "Bound renderParm uniform list."),
               fld("textures", "block", "", "Bound texture renderParm list."),
               fld("hlsl_vp", "block", "", "Vertex stage shader body."),
               fld("hlsl_fp_header", "block", "", "Fragment helper functions before main()."),
               fld("hlsl_fp", "block", "", "Fragment stage shader body."),
               fld("glsl_vp", "block", "", "GLSL vertex stage body."),
               fld("glsl_fp", "block", "", "GLSL fragment stage body.")
           });

    /* 12. font */
    add_cg(CI_CG_FONT, "font", "decls/font/",
           "DOOM 2016 signed-distance-field / bitmap font metrics declaration.",
           {
               fld("fontFile", "asset", "", "Source .ttf/.otf or baked atlas.", false, "fonts/"),
               fld("material", "asset", "", "Font SDF atlas material.", false, "materials/"),
               fld("sdf", "bool", "true", "Use signed-distance-field rendering."),
               fld("pointSize", "int", "48", "Baked point size."),
               fld("ascender", "number", "38", "Ascender height in px."),
               fld("descender", "number", "-10", "Descender depth in px."),
               fld("lineHeight", "number", "52", "Baseline-to-baseline advance."),
               fld("glyphs", "block", "", "Per-codepoint UV & advance metrics."),
               fld("kerning", "block", "", "Kerning pair adjustments.")
           });

    /* 13. cloth (idDeclCloth) */
    add_cg(CI_CG_CLOTH, "cloth", "decls/cloth/",
           "DOOM 2016 idDeclCloth Verlet cape/tatter cloth simulation declaration (.cloth).",
           {
               fld("model", "asset", "", "Target md6Def skeletal rig.", true, "meshes/"),
               fld("gravity", "vec3", "0 0 -380", "World gravity acceleration vector."),
               fld("wind", "vec3", "0 0 0", "Ambient wind force vector."),
               fld("damping", "number", "0.08", "Verlet velocity damping (0..1)."),
               fld("iterations", "int", "4", "Distance/collision solver iterations per step."),
               fld("selfCollision", "bool", "false", "Enable cloth particle self-collision."),
               fld("collideWorld", "bool", "true", "Collide against world geometry."),
               fld("chain", "block", "", "Simulated joint chain strand."),
               fld("collisionSphere", "block", "", "Bone-attached collision sphere."),
               fld("collisionCapsule", "block", "", "Bone-attached collision capsule."),
               fld("edit", "block", "", "Reflected idDeclCloth edit block.")
           },
           {
               { "chain", true, "Cloth Verlet bone chain.", {
                   fld("anchorJoint", "string", "", "Pinned root skeleton joint.", true, "joint"),
                   fld("joint", "string", "", "Simulated child joint.", false, "joint"),
                   fld("radius", "number", "2.5", "Particle collision radius."),
                   fld("stiffness", "number", "0.95", "Stretch constraint stiffness (0..1).")
               }}
           });

    /* 14. particle (idDeclParticle) */
    add_cg(CI_CG_PARTICLE, "particle", "decls/particle/",
           "DOOM 2016 idDeclParticle multi-stage GPU/CPU particle declaration (.prt).",
           {
               fld("depthHack", "number", "0", "View-space depth sort offset."),
               fld("boundsExpansion", "number", "32", "Culling AABB padding in DOOM units."),
               fld("stage", "block", "", "Particle emitter stage block."),
               fld("edit", "block", "", "Reflected idDeclParticle edit block.")
           },
           {
               { "stage", false, "idParticleStage emitter block.", {
                   fld("count", "int", "24", "Total particles emitted per cycle."),
                   fld("material", "asset", "", "Particle sprite/flipbook material.", true, "materials/"),
                   fld("time", "number", "1.5", "Particle lifetime in seconds."),
                   fld("cycles", "number", "0", "Emission cycles (0 = infinite loop)."),
                   fld("bunching", "number", "1.0", "Spawn bunching (0 = burst, 1 = even stream)."),
                   fld("distribution", "enum", "sphere", "Spawn volume shape.", false, "", {"rect", "cylinder", "sphere", "model"}),
                   fld("direction", "enum", "cone", "Initial velocity cone/outward mode.", false, "", {"cone", "outward", "up"}),
                   fld("orientation", "enum", "view", "Quad billboard alignment.", false, "", {"view", "aimed", "x", "y", "z"}),
                   fld("speed", "string", "60 to 140", "Speed envelope."),
                   fld("size", "string", "8 to 24", "Quad size envelope."),
                   fld("color", "vec4", "1 0.5 0.15 1", "Birth RGBA color."),
                   fld("fadeColor", "vec4", "0 0 0 0", "Death RGBA color."),
                   fld("fadeIn", "number", "0.1", "Fade-in fraction (0..1)."),
                   fld("fadeOut", "number", "0.6", "Fade-out fraction (0..1)."),
                   fld("gravity", "number", "0", "World/local gravity acceleration."),
                   fld("vectorField", "asset", "", "3D ASCII .fga fluid turbulence vector field.", false, "fga/")
               }}
           });

    /* 15. fx (idDeclFX) */
    add_cg(CI_CG_FX, "fx", "decls/fx/",
           "DOOM 2016 idDeclFX multi-event visual/audio/renderParm effect declaration (.fx).",
           {
               fld("bindToJoint", "string", "", "Default attachment skeleton joint.", false, "joint"),
               fld("event", "block", "", "Native custom-lexer FX event stage."),
               fld("editEvents", "block", "", "Indexed FX event list."),
               fld("edit", "block", "", "Reflected idDeclFX edit block.")
           },
           {
               { "event", false, "idFXSingleAction event stage.", {
                   fld("name", "string", "", "Event identifier."),
                   fld("type", "enum", "FX_PARTICLE", "FX action kind.", false, "",
                       {"FX_PARTICLE", "FX_SOUND", "FX_LIGHT", "FX_DECAL", "FX_MODEL", "FX_FLARE", "FX_RIBBON", "FX_VIEWSHAKE", "FX_RENDERPARM", "FX_ENV_CHANGE"}),
                   fld("delay", "number", "0", "Start delay in seconds."),
                   fld("duration", "number", "1.0", "Active duration in seconds."),
                   fld("looping", "bool", "false", "Loop while startCondition holds."),
                   fld("fadeInTime", "number", "0", "Ramp-in seconds."),
                   fld("fadeOutTime", "number", "0.25", "Ramp-out seconds."),
                   fld("particle", "asset", "", "Particle decl path.", false, "decls/particle/"),
                   fld("sound", "asset", "", "Sound shader path.", false, "sounds/"),
                   fld("tag", "string", "", "Attachment tag/joint.", false, "joint")
               }}
           });

    /* 16. env (idDeclEnv) */
    add_cg(CI_CG_ENV, "env", "decls/env/",
           "DOOM 2016 idDeclEnv atmosphere, fog, exposure, bloom, and grading renderParm table (.env).",
           {
               fld("inherit", "block", "", "Parent environment decl block (`inherit { default }`)."),
               fld("renderParms", "block", "", "Environment renderParm overrides."),
               fld("envBlendTime", "number", "1.2", "Zone cross-fade duration in seconds."),
               fld("fogColor", "vec3", "0.1 0.1 0.12", "Atmosphere fog linear RGB."),
               fld("fogDensity", "number", "0.0005", "Exponential fog density."),
               fld("fogStart", "number", "128", "Fog start distance."),
               fld("fogEnd", "number", "4096", "Fog end distance."),
               fld("autoExposureMin", "number", "1.0", "Minimum eye adaptation stop."),
               fld("autoExposureMax", "number", "8.0", "Maximum eye adaptation stop."),
               fld("colorCorrectionMasterSaturation", "number", "1.0", "Master color saturation."),
               fld("colorCorrectionMasterColor", "vec3", "1 1 1", "Master color grading tint."),
               fld("colorCorrectionMasterGain", "number", "1.0", "Master brightness gain."),
               fld("vignetteScale", "number", "0.2", "Screen-edge vignette intensity."),
               fld("filmGrain", "number", "0.05", "Film grain strength."),
               fld("chromaticAberrationScale", "number", "0.02", "Fringe scale."),
               fld("edit", "block", "", "Reflected idDeclEnv edit block.")
           },
           { rp_sub });
}

static std::string normalize_gen_asset_ns(const char *raw_ns)
{
    if (!raw_ns || !raw_ns[0]) return std::string();
    std::string ns = raw_ns;
    if (ns == "joint" || ns == "clip" || ns.back() == '/') return ns;
    if (ns == "material")      return "materials/";
    if (ns == "image")         return "textures/";
    if (ns == "md6" || ns == "model" || ns == "cm") return "meshes/";
    if (ns == "anim")          return "animations/";
    if (ns == "sound")         return "sounds/";
    if (ns == "fx")            return "effects/";
    if (ns == "env")           return "environments/";
    if (ns == "entitydef")     return "entities/";
    if (ns == "lua")           return "scripts/";
    if (ns == "swf")           return "swf/";
    if (ns == "decl")          return "decls/";
    return "decls/" + ns + "/";
}

static void split_semicolon_csv(const char *csv, std::vector<std::string> &out)
{
    out.clear();
    if (!csv || !csv[0]) return;
    const char *p = csv;
    while (*p) {
        const char *semi = std::strchr(p, ';');
        size_t n = semi ? (size_t)(semi - p) : std::strlen(p);
        if (n > 0) out.emplace_back(p, n);
        if (!semi) break;
        p = semi + 1;
    }
}

static void populate_archetypes(GlobalSchema &gs)
{
    /* 1. Hydrate all 287 constructible DOOM 2016 SuperScript (idSSObject) classes */
    gs.superscript_classes.reserve(DF_CI_SUPERSCRIPT_CLASS_COUNT);
    for (size_t i = 0; i < DF_CI_SUPERSCRIPT_CLASS_COUNT; i++) {
        const CiRawSuperScriptRow &sr = k_ci_superscript_classes[i];
        CiSuperScriptClass sc;
        sc.name = sr.name;
        sc.size_bytes = sr.size_bytes;
        sc.has_fields = sr.has_fields != 0;
        sc.has_events = sr.has_events != 0;
        sc.category = sr.category;
        sc.doc = sr.doc;
        size_t idx = gs.superscript_classes.size();
        gs.superscript_classes.push_back(std::move(sc));
        gs.superscript_by_low[ci_lower(sr.name)] = idx;
    }

    /* 2. Hydrate all 12 exact enemy stand-in specs from modenemy.c */
    gs.enemy_standins.reserve(DF_GEN_ENEMY_STANDIN_COUNT);
    for (size_t i = 0; i < DF_GEN_ENEMY_STANDIN_COUNT; i++) {
        const df_gen_enemy_standin_t & row = DF_GEN_ENEMY_STANDINS[i];
        CiEnemyStandinInfo st;
        st.key = row.key;
        st.inherit_def = row.inherit_def;
        st.behavior = row.behavior;
        st.threat = row.threat;
        st.mappings = row.mappings;
        st.chainsaw_overheat_ms = row.chainsaw_overheat_ms;
        st.default_height = row.default_height;
        st.default_fov = row.default_fov;
        size_t idx = gs.enemy_standins.size();
        gs.enemy_standins.push_back(std::move(st));
        gs.enemy_standin_by_low[ci_lower(row.key)] = idx;
    }

    /* 3. Hydrate all 47+ Format-2 / Rule-46 / Graphics SDK / Frontier archetypes from generated C tables */
    gs.archetypes.reserve(DF_GEN_DECL_ARCHETYPE_COUNT);
    for (size_t i = 0; i < DF_GEN_DECL_ARCHETYPE_COUNT; i++) {
        const df_gen_decl_archetype_t &ar = DF_GEN_DECL_ARCHETYPES[i];
        CiArchetype a;
        a.name = ar.name;
        a.tier = (ar.tier == 1) ? "level1" :
                 (ar.tier == 2) ? "level2" :
                 (ar.tier == 3) ? "graphics" : "frontier";
        a.folder_hint = ar.folder_hint ? ar.folder_hint : "";
        a.lowered_class = ar.lowered_class ? ar.lowered_class : "";
        a.base_decl = ar.base_decl ? ar.base_decl : "";
        a.tone = ar.tone ? ar.tone : "blue";
        a.icon = ar.icon ? ar.icon : "cube";
        a.doc = ar.doc ? ar.doc : "";
        a.snippet = ar.snippet ? ar.snippet : "";
        size_t idx = gs.archetypes.size();
        gs.archetypes.push_back(std::move(a));
        gs.archetype_by_low[ci_lower(ar.name)] = idx;
    }

    for (size_t i = 0; i < DF_GEN_DECL_SUBBLOCK_COUNT; i++) {
        const df_gen_decl_subblock_t &sr = DF_GEN_DECL_SUBBLOCKS[i];
        auto ait = gs.archetype_by_low.find(ci_lower(sr.archetype));
        if (ait == gs.archetype_by_low.end()) continue;
        CiArchetypeSubBlock sb;
        sb.name = sr.name;
        sb.takes_name_arg = sr.takes_name_arg != 0;
        sb.doc = sr.doc ? sr.doc : "";
        gs.archetypes[ait->second].sub_blocks.push_back(std::move(sb));
    }

    for (size_t i = 0; i < DF_GEN_DECL_FIELD_COUNT; i++) {
        const df_gen_decl_field_t &fr = DF_GEN_DECL_FIELDS[i];
        auto ait = gs.archetype_by_low.find(ci_lower(fr.archetype));
        if (ait == gs.archetype_by_low.end()) continue;
        CiArchetype &a = gs.archetypes[ait->second];

        CiArchetypeField f;
        f.name = fr.name;
        f.val_type = fr.val_type ? fr.val_type : "string";
        f.asset_ns = normalize_gen_asset_ns(fr.asset_ns);
        f.default_val = fr.default_val ? fr.default_val : "";
        f.lowered_decl_path = fr.lowered_decl_path ? fr.lowered_decl_path : "";
        f.doc = fr.doc ? fr.doc : "";
        f.required = fr.required != 0;
        split_semicolon_csv(fr.enum_csv, f.enum_values);

        if (!fr.subblock || !fr.subblock[0]) {
            a.fields.push_back(std::move(f));
        } else {
            for (auto &sb : a.sub_blocks) {
                if (_stricmp(sb.name.c_str(), fr.subblock) == 0) {
                    sb.fields.push_back(std::move(f));
                    break;
                }
            }
        }
    }

    /* 4. Cross-link Level-1 archetypes directly against sh_sdk_archetype_at(i) compiler tables */
    size_t lvl1_cnt = sh_sdk_archetype_count();
    for (size_t i = 0; i < lvl1_cnt; i++) {
        const sh_sdk_archetype *sa = sh_sdk_archetype_at(i);
        if (!sa || !sa->name) continue;
        auto ait = gs.archetype_by_low.find(ci_lower(sa->name));
        if (ait == gs.archetype_by_low.end()) continue;
        CiArchetype &a = gs.archetypes[ait->second];
        if (sa->base_decl && sa->base_decl[0]) a.base_decl = sa->base_decl;
        if (sa->class_name && sa->class_name[0]) a.lowered_class = sa->class_name;
        for (size_t fi = 0; fi < sa->field_count; fi++) {
            const sh_sdk_archetype_field &sf = sa->fields[fi];
            if (!sf.name) continue;
            bool matched = false;
            for (auto &ef : a.fields) {
                if (_stricmp(ef.name.c_str(), sf.name) == 0) {
                    if (sf.decl_path && sf.decl_path[0]) ef.lowered_decl_path = sf.decl_path;
                    if (ef.default_val.empty() && sf.default_val && sf.default_val[0]) ef.default_val = sf.default_val;
                    matched = true;
                    break;
                }
            }
            if (!matched) {
                CiArchetypeField nf;
                nf.name = sf.name;
                nf.val_type = (sf.type == SH_ARCH_FT_BOOL) ? "bool" :
                              (sf.type == SH_ARCH_FT_NUMBER) ? "number" :
                              (sf.type == SH_ARCH_FT_INT) ? "int" :
                              (sf.type == SH_ARCH_FT_VEC3) ? "vec3" :
                              (sf.type == SH_ARCH_FT_COLOR) ? "color" :
                              (sf.type == SH_ARCH_FT_DECL) ? "asset" : "string";
                if (sf.need_type && sf.need_type[0]) {
                    nf.asset_ns = normalize_gen_asset_ns(sf.need_type);
                }
                if (sf.default_val && sf.default_val[0]) nf.default_val = sf.default_val;
                if (sf.decl_path && sf.decl_path[0]) nf.lowered_decl_path = sf.decl_path;
                nf.doc = std::string("Format-2 ") + a.name + " field '" + nf.name + "'.";
                a.fields.push_back(std::move(nf));
            }
        }
    }

    /* 5. Ensure every sub-block (and `edit` escape-hatch on non-graphics archetypes) is addressable as a top-level block field */
    for (auto &a : gs.archetypes) {
        std::unordered_set<std::string> seen;
        for (const auto &f : a.fields) seen.insert(ci_lower(f.name));
        for (const auto &sb : a.sub_blocks) {
            if (seen.insert(ci_lower(sb.name)).second) {
                a.fields.push_back(fld(sb.name.c_str(), "block", "", sb.doc.c_str()));
            }
        }
        if (a.tier != "graphics" && seen.insert("edit").second) {
            a.fields.push_back(fld("edit", "block", "", "Escape-hatch DOOM 2016 C++ RTTI edit { ... } override block."));
        }
    }
}

/* =========================================================================
 * .map FGD & .json Schema Definitions
 * ========================================================================= */

static void populate_fgd_and_json_schemas(GlobalSchema &gs)
{
    auto add_fgd = [&](const char *cls, const char *doc, std::vector<CiArchetypeField> keys) {
        keys.push_back(fld("classname", "string", cls, "Valve-220 entity classname.", true));
        CiFgdClass fc;
        fc.classname = cls;
        fc.doc = doc;
        fc.keys = std::move(keys);
        size_t idx = gs.fgd_classes.size();
        gs.fgd_classes.push_back(std::move(fc));
        gs.fgd_by_low[ci_lower(cls)] = idx;
    };

    add_fgd("worldspawn", "Root world geometry entity for custom SnapMap room modules.", {
        fld("message", "string", "", "Room display title."),
        fld("ambient_color", "vec3", "0.08 0.08 0.10", "Base 9-band SH ambient irradiance RGB."),
        fld("sound_env", "string", "metal_hangar", "Default room acoustic reverb bus."),
        fld("env_decl", "asset", "", "Default room post-process environment decl.", false, "environments/")
    });
    add_fgd("info_snap_doorway", "SnapMap module connection portal frame aligned to doorway grid.", {
        fld("origin", "vec3", "0 0 0", "Portal world XYZ."),
        fld("angles", "vec3", "0 0 0", "Portal facing pitch/yaw/roll."),
        fld("portal_width", "number", "192", "Clear doorway width in units.")
    });
    add_fgd("info_player_start", "Player test spawn origin and facing inside the module.", {
        fld("origin", "vec3", "0 0 32", "Spawn XYZ."),
        fld("angles", "vec3", "0 0 0", "Spawn facing angles.")
    });
    add_fgd("light", "Baked irradiance & dynamic preview point/sun light.", {
        fld("origin", "vec3", "0 0 128", "Light XYZ."),
        fld("_color", "vec3", "1.0 0.95 0.88", "Normalized RGB light color."),
        fld("light", "number", "300", "Light radius / intensity."),
        fld("radius", "number", "320", "Attenuation radius in game units."),
        fld("kind", "enum", "point", "Light emitter kind.", false, "", {"point", "sun", "sky"})
    });
    add_fgd("ai_traversal_link", "Custom AAS2 jump/mantle/drop off-mesh AI traversal link.", {
        fld("origin", "vec3", "0 0 0", "Traversal start point."),
        fld("target_origin", "vec3", "0 0 128", "Traversal landing point."),
        fld("traversal_kind", "enum", "mantle", "Traversal animation class.", false, "", {"mantle", "jump", "drop", "teleport"})
    });
    add_fgd("func_clip_shoot_through", "Blocks players and monsters (`ACTORCLIP`) while allowing bullets/projectiles through.", {
        fld("contents", "string", "actorclip", "Collision mask.")
    });
    add_fgd("func_monsterclip", "AI-only containment brush (`MONSTERCLIP`).", {});
    add_fgd("func_static", "Detail static brush group excluded from AAS hull splitting.", {
        fld("model", "asset", "", "Optional external .bmodel.", false, "meshes/")
    });
    add_fgd("env_area", "Spatial post-process environment & fog AABB volume.", {
        fld("origin", "vec3", "0 0 0", "Volume center."),
        fld("mins", "vec3", "-256 -256 0", "AABB mins."),
        fld("maxs", "vec3", "256 256 192", "AABB maxs."),
        fld("env_decl", "asset", "", "Target environments/*.decl.", true, "environments/"),
        fld("priority", "int", "10", "Nested AABB blend priority."),
        fld("blend", "number", "96", "Feather blend distance (u).")
    });
    add_fgd("sound_env_area", "Spatial acoustic `soundEnv` reverb zone.", {
        fld("mins", "vec3", "-256 -256 0", "Zone mins."),
        fld("maxs", "vec3", "256 256 192", "Zone maxs."),
        fld("reverb_bus", "string", "hell_cavern", "Acoustic reverb preset."),
        fld("environment_slot", "int", "1", "SBSP sound environment index.")
    });

    /* JSON schemas */
    {
        CiJsonSchema s;
        s.name = "mod.json";
        s.doc = "Snapmap+ & Doomforge Format-2 Mod Package Manifest.";
        s.root_keys = {
            fld("id", "string", "my-mod", "Lowercase hyphenated package identifier.", true),
            fld("name", "string", "My Custom Mod", "Human-readable package title.", true),
            fld("title", "string", "", "Display title alias."),
            fld("version", "string", "1.0.0", "Semantic version string.", true),
            fld("author", "string", "", "Creator handle or team."),
            fld("description", "string", "", "Mod Store & Studio summary."),
            fld("dependencies", "block", "", "Required mod package IDs."),
            fld("snapmap-plus", "block", "", "Format-2 compiler & 8-char salt metadata."),
            fld("player_skins", "block", "", "Compiled player skin catalog entries."),
            fld("player_huds", "block", "", "Compiled visor HUD catalog entries."),
            fld("crosshairs", "block", "", "Compiled crosshair catalog entries."),
            fld("modules", "block", "", "Custom room module catalog entries.")
        };
        s.nested_keys["snapmap-plus"] = {
            fld("format", "int", "2", "Snapmap+ manifest schema version (2).", true),
            fld("salt", "string", "dfmod001", "8-character lowercase alphanumeric mod salt.", true)
        };
        gs.json_schemas.push_back(std::move(s));
    }
    {
        CiJsonSchema s;
        s.name = "carriers.json";
        s.doc = "SnapMap carrier entity bindings, multi-actor scene companions, and posed editor preview meshes.";
        s.root_keys = {
            fld("carriers", "block", "", "Carrier entity mappings."),
            fld("companions", "block", "", "Attached companion actors and `ci_editor_prop_0..N` tags."),
            fld("tags", "block", "", "Carrier socket attachment tags."),
            fld("preview_model", "asset", "", "Rigid pose-baked `.bmodel` editor preview.", false, "meshes/")
        };
        gs.json_schemas.push_back(std::move(s));
    }
    {
        CiJsonSchema s;
        s.name = "requirements.json";
        s.doc = "Map & Prefab-Kit cryptographic unit slice and mod dependency requirements.";
        s.root_keys = {
            fld("mods", "block", "", "Required mod IDs and minimum versions."),
            fld("units", "block", "", "Required unit slice roots and SHA-256 hashes."),
            fld("decls", "block", "", "Dynamic decl closure roots."),
            fld("dlc", "block", "", "Required DLC archives.")
        };
        gs.json_schemas.push_back(std::move(s));
    }
    {
        CiJsonSchema s;
        s.name = "toybox.json";
        s.doc = "SnapMap Toybox tile categories, titles, playful descriptions, and matte icons.";
        s.root_keys = {
            fld("categories", "block", "", "Custom Toybox category definitions."),
            fld("tiles", "block", "", "Placeable Toybox tile entries."),
            fld("icons", "block", "", "Tile icon overrides."),
            fld("descriptions", "block", "", "In-world Toybox blurbs.")
        };
        gs.json_schemas.push_back(std::move(s));
    }
    {
        CiJsonSchema s;
        s.name = "panels.json";
        s.doc = "Custom SnapMap inspector & diegetic terminal UI panel layouts.";
        s.root_keys = {
            fld("panels", "block", "", "Panel definitions."),
            fld("tabs", "block", "", "Panel tab groupings."),
            fld("controls", "block", "", "Sliders, toggles, dropdowns, and action buttons."),
            fld("bindings", "block", "", "Lua net_var / node property bindings.")
        };
        gs.json_schemas.push_back(std::move(s));
    }
    {
        CiJsonSchema s;
        s.name = "md6rig";
        s.doc = "DOOM 2016 idMD6Rig secondary bone jiggle / spring dynamics rig JSON (.md6rig).";
        s.root_keys = {
            fld("groups", "block", "", "Ordered secondary bone dynamics solver groups.", true),
            fld("name", "string", "Default", "Rig or dynamics group name."),
            fld("layer", "int", "0", "Evaluation layer index."),
            fld("components", "block", "", "Dynamic spring/jiggle/pendulum joint components.")
        };
        s.nested_keys["groups"] = {
            fld("name", "string", "Default", "Dynamics group name.", true),
            fld("layer", "int", "0", "Solver layer order."),
            fld("components", "block", "", "Bone dynamics component list.", true)
        };
        s.nested_keys["components"] = {
            fld("type", "string", "spring", "Dynamics solver component type."),
            fld("name", "string", "", "Component label."),
            fld("joint", "string", "", "Driven MD6 skeleton joint.", true, "joint"),
            fld("parentJoint", "string", "", "Parent anchor MD6 skeleton joint.", false, "joint"),
            fld("stiffness", "number", "0.65", "Spring return stiffness (0..1)."),
            fld("damping", "number", "0.18", "Velocity damping coefficient (0..1)."),
            fld("gravity", "number", "1.0", "Gravity influence multiplier."),
            fld("limitAngle", "number", "35.0", "Maximum angular deflection cone in degrees."),
            fld("radius", "number", "3.0", "Collision sphere radius in DOOM units.")
        };
        gs.json_schemas.push_back(std::move(s));
    }
    {
        CiJsonSchema s;
        s.name = "font.json";
        s.doc = "Doomforge / Snapmap+ baked SDF & bitmap font metrics sidecar (fonts/*.json).";
        s.root_keys = {
            fld("id", "string", "", "Font catalog identifier."),
            fld("name", "string", "", "Human-readable font family title."),
            fld("texture", "asset", "", "Baked SDF/bitmap font atlas image path.", true, "textures/"),
            fld("material", "asset", "", "Font atlas material override.", false, "materials/"),
            fld("line_height", "number", "48", "Baseline-to-baseline line advance in px.", true),
            fld("base", "number", "38", "Baseline offset from top of line in px.", true),
            fld("scale_w", "int", "512", "Atlas width in pixels.", true),
            fld("scale_h", "int", "512", "Atlas height in pixels.", true),
            fld("glyphs", "block", "", "Per-codepoint UV rect, bearing, and xadvance table.", true),
            fld("kerning", "block", "", "Optional codepoint pair kerning table.")
        };
        gs.json_schemas.push_back(std::move(s));
    }
    {
        CiJsonSchema s;
        s.name = "episode.json";
        s.doc = "Multi-map SnapMap campaign episode manifest, chapter graph, and carry-over progression schema.";
        s.root_keys = {
            fld("format", "int", "1", "Episode manifest schema format version."),
            fld("id", "string", "my-episode", "Episode slug identifier.", true),
            fld("episode_id", "string", "my-episode", "Canonical episode slug identifier."),
            fld("title", "string", "My Episode", "Campaign display title.", true),
            fld("version", "string", "1.0.0", "Semantic version."),
            fld("entry_chapter", "string", "ch01", "Initial chapter ID on new campaign start."),
            fld("save_slots", "int", "3", "Persistent save slot count (1..3)."),
            fld("shared_mods", "block", "", "Shared Format-2 mod directories/IDs across chapters."),
            fld("maps", "block", "", "Ordered chapter map entries."),
            fld("chapters", "block", "", "Chapter definitions (id, title, map_rel, spawns, par_time_s)."),
            fld("transitions", "block", "", "Chapter exit -> destination chapter spawn edges."),
            fld("carriers", "block", "", "Shared episode carrier definitions."),
            fld("progression", "block", "", "Carry-over weapons, ammo, armor, perks, and persistent flags."),
            fld("progression_schema", "block", "", "Typed progression continuity contract.")
        };
        gs.json_schemas.push_back(std::move(s));
    }

    /* Built-in stock DOOM 2016 anchor paths so [STOCK] completion & stock_asset resolution
     * work deterministically even on CI / machines without the 70 GB Steam archives mounted. */
    gs.builtin_stock_paths = {
        "weapon/player/coop/loadout/pistol_mp_base",
        "weapon/player/coop/loadout/combat_shotgun_base",
        "weapon/player/coop/loadout/double_barrel_base",
        "weapon/player/coop/loadout/heavy_assault_rifle_base",
        "weapon/player/coop/loadout/chaingun_base",
        "weapon/player/coop/loadout/plasma_rifle_base",
        "weapon/player/coop/loadout/gauss_cannon_base",
        "weapon/player/coop/loadout/rocket_launcher_base",
        "weapon/player/coop/loadout/bfg_base",
        "weapon/player/coop/loadout/chainsaw_base",
        "throwable/zion/player/coop/frag_grenade",
        "throwable/zion/player/coop/siphon_grenade",
        "throwable/zion/player/coop/personal_teleporter",
        "prop/coop/base",
        "prop/coop/Rune_Base",
        "prop/coop/powerup_base",
        "prop/static",
        "ai/default",
        "ai/fodder/imp",
        "ai/fodder/possessed_soldier",
        "ai/heavy/hellknight",
        "ai/heavy/revenant",
        "ai/heavy/mancubus",
        "ai/heavy/cacodemon",
        "ai/heavy/pinky",
        "ai/superheavy/baron",
        "snapmaps/props/new/barrel01",
        "snapmaps/light/user_dynamic_point",
        "snapmaps/triggers/box/box",
        "snapmaps/volume/blocking",
        "snapmaps/pickups/coop_pickup_spawner_ammo_box",
        "snapmaps/doors/hell_door_hell_basic",
        "snapmaps/hazards/invisible_hazard",
        "textures/guis/snapmaps/entity_icons/prop/prop_base",
        "textures/guis/snapmaps/entity_icons/weapons/pistol_mp_base",
        "textures/guis/snapmaps/entity_icons/logic/relay",
        "textures/system/constant_color/white",
        "textures/system/constant_color/black",
        "textures/system/flat_normal_noalpha",
        "materials/editor/clip",
        "materials/editor/playerclip",
        "materials/editor/monsterclip",
        "materials/editor/actorclip",
        "materials/editor/trigger",
        "materials/editor/caulk",
        "materials/editor/skyportal",
        "materials/editor/blocking_materials",
        "models/characters/male_hero/mp/mp.md6skl",
        "meshes/props/hell/demon_rune_01.lwo",
        "decls/statuseffect/haste/coop_haste.decl",
        "decls/statuseffect/quad_damage.decl",
        "decls/statuseffect/regen/coop_regen.decl",
        "decls/damage/damage/ai/imp/fireball.decl",
        "decls/projectile/projectile/player/plasma_rifle.decl",
        "ai/demon/imp_coop",
        "ai/demon/hellknight_coop",
        "ai/demon/pinky_coop",
        "ai/demon/revenant_coop",
        "ai/demon/cacodemon_coop",
        "ai/demon/lostsoul_coop",
        "ai/demon/mancubus_coop",
        "ai/demon/mancubus_cyber_coop",
        "ai/demon/baron_coop",
        "ai/demon/pinky_spectre_coop",
        "ai/demon/archvile_coop",
        "ai/zombie/scientist_coop",
        "func/fx",
        "snapmaps/message/codex_message"
    };
    for (const std::string &bp : gs.builtin_stock_paths) {
        gs.builtin_stock_by_low.insert(ci_lower(bp));
    }

    static const std::pair<const char *, const char *> k_snap_strings[] = {
        { "#str_snapentity_metacategory_toybox",    "Toybox (Placeable Gameplay Objects & Props)" },
        { "#str_snapentity_metacategory_mechanics", "Mechanics (Logic, Volumes, Conductors & Rules)" },
        { "#str_snapentity_metacategory_ai",        "AI (Demons, Encounters & Spawners)" },
        { "#str_snapentity_metacategory_objects",   "Objects (World Architecture & Hazards)" },
        { "#str_snapentity_category_props",         "Props & Decorative World Objects" },
        { "#str_snapentity_category_weapons",       "Weapons & Loadout Pickups" },
        { "#str_snapentity_category_fx",            "Visual Effects & Dynamic Lights" },
        { "#str_snapentity_category_volumes",       "Triggers & Physics Volumes" },
        { "#str_snapentity_category_pickups",       "Health, Armor, Ammo & Powerup Pickups" },
        { "#str_snapentity_category_ai",            "Demons & AI Actors" },
        { "#str_snapentity_category_doors",         "Doors & Airlocks" },
        { "#str_snapentity_category_hazards",       "Environmental Hazards" },
        { "#str_snapentity_category_lights",        "Point & Spot Lights" },
        { "#str_snapentity_category_logic",         "Logic Nodes & Relays" },
        { "#str_snapentity_category_spawners",      "Spawners & Encounters" },
        { "#str_snapentity_category_terminals",     "Interactive Terminals & Panels" },
        { "#str_snap_module_theme_industrial",      "UAC Industrial Facility Theme" },
        { "#str_snap_module_theme_hell",            "Hell / Blood Keep Theme" },
        { "#str_snap_module_theme_tech",            "Lazarus / Advanced Tech Theme" },
        { "#str_snap_module_category_function_arena",     "Arena Combat Modules" },
        { "#str_snap_module_category_function_hallway",   "Connecting Hallways & Corridors" },
        { "#str_snap_module_category_function_room",      "Standard Chambers & Rooms" },
        { "#str_snap_module_category_function_start_end", "Start & Exit Rooms" }
    };
    for (const auto &ss : k_snap_strings) {
        CiLangStringEntry e;
        e.key = ss.first;
        e.value = ss.second;
        e.rel_path = "builtin";
        e.line = 1;
        size_t idx = gs.builtin_snap_strings.size();
        gs.builtin_snap_strings.push_back(std::move(e));
        gs.builtin_snap_string_by_low[ci_lower(ss.first)] = idx;
    }
}

/* =========================================================================
 * Lua Engine API (49 JSON files, 28 Namespaces, 27 Handle Kinds) & 18 SDK Kits
 * ========================================================================= */

static std::string norm_realm_upper(const std::string &r)
{
    std::string l = ci_lower(r);
    if (l == "server") return "SERVER";
    if (l == "client") return "CLIENT";
    return "SHARED";
}

static bool is_cheatkeep_callable(const std::string &name)
{
    std::string n = ci_lower(name);
    size_t d = n.find_last_of(".:");
    if (d != std::string::npos) n = n.substr(d + 1);
    if (n == "give_weapon" || n == "take_weapon" || n == "remove_weapon" || n == "set_loadout" ||
        n == "set_move_type" || n == "set_invulnerable") {
        return true;
    }
    if (n.find("ammo") != std::string::npos) {
        return ci_starts_with(n, "set_") || ci_starts_with(n, "add_") ||
               ci_starts_with(n, "give_") || ci_starts_with(n, "take_") ||
               ci_starts_with(n, "refill") || ci_starts_with(n, "grant_");
    }
    return false;
}

bool ci_is_lua_ident_ch(char c)
{
    unsigned char u = (unsigned char)c;
    return std::isalnum(u) != 0 || u == '_';
}

void ci_tone_icon_for_module(const std::string &mod, std::string &tone, std::string &icon)
{
    if (mod == "ai" || mod == "weapon" || mod == "combat") { tone = "rust"; icon = "skull"; }
    else if (mod == "player" || mod == "game") { tone = "gold"; icon = "user"; }
    else if (mod == "ui" || mod == "hud") { tone = "blue"; icon = "layout-dashboard"; }
    else if (mod == "render") { tone = "violet"; icon = "sparkles"; }
    else if (mod == "audio" || mod == "net" || mod == "physics") { tone = "teal"; icon = "volume-2"; }
    else if (mod == "anim") { tone = "green"; icon = "circle-play"; }
    else if (mod == "snapmap") { tone = "module"; icon = "layers"; }
    else { tone = "blue"; icon = "code"; }
}

static std::vector<std::string> split_top_level(const std::string &s, char sep)
{
    std::vector<std::string> out;
    int depth = 0;
    std::string cur;
    for (char c : s) {
        if (c == '(' || c == '<' || c == '{' || c == '[') depth++;
        else if (c == ')' || c == '>' || c == '}' || c == ']') depth--;
        if (c == sep && depth == 0) {
            out.push_back(cur);
            cur.clear();
        } else {
            cur += c;
        }
    }
    out.push_back(cur);
    return out;
}

static std::string extract_primary_return_type(const std::vector<std::string> &rets)
{
    if (rets.empty()) return std::string();
    for (const auto &part : split_top_level(rets[0], '|')) {
        std::string t = ci_trim(part);
        if (!t.empty() && t.back() == '?') t.pop_back();
        std::string tl = ci_lower(t);
        if (tl.empty() || tl == "nil" || tl == "boolean" || tl == "number" ||
            tl == "integer" || tl == "string" || tl == "any" || tl == "table" ||
            tl.find("[]") != std::string::npos) {
            continue;
        }
        return t;
    }
    return std::string();
}

static std::string format_sig_label(const std::string &head,
                                    const std::vector<CiLuaParam> &params,
                                    const std::vector<std::string> &rets)
{
    std::string s = head + "(";
    for (size_t i = 0; i < params.size(); i++) {
        if (i) s += ", ";
        s += params[i].name;
        if (params[i].optional) s += "?";
        if (!params[i].type.empty()) s += ": " + params[i].type;
    }
    s += ")";
    if (!rets.empty()) {
        s += " -> ";
        for (size_t i = 0; i < rets.size(); i++) {
            if (i) s += ", ";
            s += rets[i];
        }
    }
    return s;
}

static bool parse_luals_fun(const std::string &sig,
                            std::vector<CiLuaParam> &out_params,
                            std::vector<std::string> &out_rets)
{
    out_params.clear();
    out_rets.clear();
    std::string s = ci_trim(sig);
    if (!ci_starts_with(s, "fun(")) return false;
    int depth = 0;
    size_t close = std::string::npos;
    for (size_t i = 3; i < s.size(); i++) {
        if (s[i] == '(') depth++;
        else if (s[i] == ')') {
            depth--;
            if (depth == 0) { close = i; break; }
        }
    }
    if (close == std::string::npos) return false;
    std::string inner = ci_trim(s.substr(4, close - 4));
    if (!inner.empty()) {
        for (const auto &part : split_top_level(inner, ',')) {
            std::string p = ci_trim(part);
            if (p.empty()) continue;
            CiLuaParam lp;
            size_t colon = p.find(':');
            if (colon == std::string::npos) {
                lp.name = p;
                lp.type = "any";
            } else {
                lp.name = ci_trim(p.substr(0, colon));
                lp.type = ci_trim(p.substr(colon + 1));
            }
            if (!lp.name.empty() && lp.name.back() == '?') {
                lp.optional = true;
                lp.name.pop_back();
            }
            if (!lp.type.empty() && lp.type.back() == '?') {
                lp.optional = true;
            }
            if (lp.name == "...") lp.optional = true;
            out_params.push_back(std::move(lp));
        }
    }
    std::string rest = ci_trim(s.substr(close + 1));
    if (!rest.empty() && rest[0] == ':') {
        for (const auto &r : split_top_level(rest.substr(1), ',')) {
            std::string tr = ci_trim(r);
            if (!tr.empty()) out_rets.push_back(tr);
        }
    }
    return true;
}

static std::string locate_sdk_src_dir()
{
    char buf[MAX_PATH * 2];
    DWORD n = GetEnvironmentVariableA("DOOMFORGE_SNAPMAP_PLUS_SRC", buf, (DWORD)sizeof(buf));
    if (n > 0 && n < sizeof(buf) && df_cli_file_exists(ci_path_join(buf, "sdk\\api\\schema.json").c_str())) {
        return buf;
    }
    std::vector<std::string> starts;
    n = GetEnvironmentVariableA("DOOMFORGE_ROOT", buf, (DWORD)sizeof(buf));
    if (n > 0 && n < sizeof(buf)) {
        starts.push_back(buf);
    }
    n = GetModuleFileNameA(NULL, buf, (DWORD)sizeof(buf));
    if (n > 0 && n < sizeof(buf)) {
        std::string p = buf;
        size_t sl = p.find_last_of("\\/");
        if (sl != std::string::npos) starts.push_back(p.substr(0, sl));
    }
    n = GetCurrentDirectoryA((DWORD)sizeof(buf), buf);
    if (n > 0 && n < sizeof(buf)) starts.push_back(buf);
    for (std::string dir : starts) {
        for (int up = 0; up < 8 && !dir.empty(); up++) {
            std::string cand = ci_path_join(dir, "third_party\\snapmap_format\\src");
            if (df_cli_file_exists(ci_path_join(cand, "sdk\\api\\schema.json").c_str())) return cand;
            size_t sl = dir.find_last_of("\\/");
            if (sl == std::string::npos || sl < 3) break;
            dir = dir.substr(0, sl);
        }
    }
    return std::string();
}

static void register_callable(GlobalSchema &gs, CiLuaCallable c)
{
    if (c.primary_return_kind.empty()) {
        c.primary_return_kind = extract_primary_return_type(c.returns);
    }
    size_t idx = gs.lua_callables.size();
    std::string expr_low = ci_lower(c.full_expr);
    if (!expr_low.empty() && !gs.lua_callable_by_expr_low.count(expr_low)) {
        gs.lua_callable_by_expr_low[expr_low] = idx;
    }
    if (c.form == "hook") {
        gs.lua_hooks.push_back(idx);
        gs.lua_hook_by_low[ci_lower(c.name)] = idx;
        gs.lua_ns_members["on"].push_back(idx);
    } else if (c.form == "global") {
        gs.lua_globals.push_back(idx);
        size_t dot = c.name.find('.');
        if (dot != std::string::npos) {
            gs.lua_ns_members[ci_lower(c.name.substr(0, dot))].push_back(idx);
        }
    } else if (c.form == "field" || c.form == "property") {
        size_t dot = c.full_expr.find('.');
        if (dot != std::string::npos) {
            std::string ns = ci_lower(c.full_expr.substr(0, dot));
            gs.lua_ns_members[ns].push_back(idx);
        } else {
            gs.lua_globals.push_back(idx);
        }
    } else if (c.form == "kit") {
        if (!c.owner_type.empty()) {
            gs.lua_kit_type_members[ci_lower(c.owner_type)].push_back(idx);
        }
    }
    gs.lua_callables.push_back(std::move(c));
}

static void inject_phase8_playable_and_frontier_kits(GlobalSchema &gs)
{
    struct KitFnSpec {
        const char *member;
        const char *sig;
        const char *doc;
        const char *owner_type; /* "" = kit root module */
    };

    /* Phase 8 Kit 1: `playable` (`PlayableKit`, R-011 Section 4.1 -- 28 functions & session methods) */
    if (!gs.lua_kit_by_low.count("playable")) {
        CiLuaKit pk;
        pk.name = "playable";
        pk.module_cls = "PlayableKit";
        pk.realm = "SHARED";
        pk.tone = "rust";
        pk.icon = "flame";
        pk.doc = "Phase 8 Playable Demons, Vehicles, Mind-Control Possession & Mountable Turrets SDK kit (`require(\"playable\")`).";
        size_t kidx = gs.lua_kits.size();
        gs.lua_kits.push_back(pk);
        gs.lua_kit_by_low["playable"] = kidx;
    }
    {
        static const KitFnSpec k_playable_fns[] = {
            { "register",         "fun(id: string, spec: PlayableSpec): PlayableClass", "Register a playable demon, vehicle, or custom avatar archetype.", "" },
            { "bind_archetype",   "fun(def_name: string, handler_spec?: PlayableSpec): PlayableClass", "Auto-wire a `type playable_demon` Toybox rune and its logic pins.", "" },
            { "spec_of",          "fun(def_name: string): PlayableSpec|nil", "Read compiled `sh_props` specification for a playable/vehicle/turret decl.", "" },
            { "transform",        "fun(ply: Player, id: string, opts?: table): PlayableSession|nil, string|nil", "Transform `ply` into registered demon/vehicle `id` with 11-point Marine snapshot.", "" },
            { "possess",          "fun(ply: Player, target_ai: AI, opts?: table): PlayableSession|nil, string|nil", "Transfer player control into a living arena `idAI2` (tether or astral anchor mode).", "" },
            { "mount_turret",     "fun(ply: Player, turret_ent: Entity, spec?: table): PlayableSession|nil, string|nil", "Mount `ply` onto a gunner turret with clamped yaw/pitch optic and overheat meter.", "" },
            { "revert",           "fun(ply: Player, reason?: string): boolean", "Execute idempotent 11-point lossless restoration back to Marine.", "" },
            { "session",          "fun(ply: Player): PlayableSession|nil", "Return active PlayableSession for `ply`, or nil when in Marine form.", "" },
            { "is_transformed",   "fun(ply: Player, id?: string): boolean", "True when `ply` is currently transformed, possessing, or mounted.", "" },
            { "avatar",           "fun(ply: Player): Entity|nil", "Return the networked visual `animWeb` puppet entity for `ply`.", "" },
            { "register_turret",  "fun(def_name: string, spec: table): TurretRegistration", "Register a mountable, autonomous, or hybrid `type turret` controller.", "" },
            { "register_vehicle", "fun(def_name: string, spec: PlayableSpec): VehicleRegistration", "Register a ground or 6-DOF flying `type vehicle` controller.", "" },
            { "set_cooldown",     "fun(ply: Player, slot: integer, duration_s: number): boolean", "Publish replicated `cd_end` timestamp to `sh_playable` net_var.", "" },
            { "cooldown_left",    "fun(ply: Player, slot: integer): number", "Remaining cooldown seconds on ability `slot` (1..4).", "" },
            { "set_shield_energy","fun(ply: Player, fraction: number): boolean", "Update directional shield energy meter (0..1) on `sh_playable`.", "" },
            { "shield_energy",    "fun(ply: Player): number", "Current shield energy fraction (0..1).", "" },
            { "dash",             "fun(ply: Player, opts?: table): boolean", "Trigger directional planar evade burst with charge recharge.", "" },
            { "set_locomotion",   "fun(ply: Player, node_name: string): boolean", "Transition puppet `animWeb` locomotion node without redundant resets.", "" },
            { "play_action",      "fun(ply: Player, anim_node: string, via_node?: string, lock_s?: number): boolean", "Drive replicated combat `animWeb` state transition on puppet.", "" },
            { "attach_prop",      "fun(ply: Player, prop_def: string, joint_or_tag: string, opts?: table): Entity|nil", "Bind auxiliary shield/weapon prop to puppet bone or tag.", "" },
            { "detach_props",     "fun(ply: Player): boolean", "Destroy all bound auxiliary puppet props.", "" },
            { "dismount_safe_pos","fun(ply: Player, offsets?: table): Vec3", "Find non-overlapping 56x56x92u Slayer hull exit position.", "" },
            { "inhibit_weapons",  "fun(ply: Player, blocked: boolean): boolean", "Gate stock weapon triggers cleanly (`cheat_tracker.total_count == 0`).", "" },
            { "sync_client_view", "fun(local_ply?: Player): boolean", "Synchronize local 3P camera, 1P hands hide, and demon HUD theme from `sh_playable`.", "" },
            /* PlayableSession methods */
            { "revert",           "fun(self: PlayableSession, reason?: string): boolean", "Revert this session back to Marine.", "PlayableSession" },
            { "avatar",           "fun(self: PlayableSession): Entity|nil", "Get session puppet entity.", "PlayableSession" },
            { "cast",             "fun(self: PlayableSession, ability_id: string): boolean", "Trigger ability by id.", "PlayableSession" },
            { "remaining_time",   "fun(self: PlayableSession): number", "Seconds remaining before timed rune expiry.", "PlayableSession" }
        };
        size_t kidx = gs.lua_kit_by_low["playable"];
        std::unordered_set<std::string> existing;
        for (size_t ci : gs.lua_kits[kidx].root_callables) existing.insert(gs.lua_callables[ci].name);
        for (const auto &fn : k_playable_fns) {
            if (fn.owner_type[0] == '\0' && existing.count(fn.member)) continue;
            CiLuaCallable c;
            c.name = fn.member;
            c.module = "playable";
            c.form = "kit";
            c.kit_name = "playable";
            c.owner_type = fn.owner_type[0] ? fn.owner_type : "PlayableKit";
            c.realm = (std::strcmp(fn.member, "sync_client_view") == 0) ? "CLIENT" :
                      (std::strcmp(fn.member, "session") == 0 || std::strcmp(fn.member, "is_transformed") == 0 ||
                       std::strcmp(fn.member, "avatar") == 0 || std::strcmp(fn.member, "cooldown_left") == 0 ||
                       std::strcmp(fn.member, "shield_energy") == 0 || std::strcmp(fn.member, "spec_of") == 0) ? "SHARED" : "SERVER";
            c.client_callable = (c.realm != "SERVER");
            c.tone = "rust";
            c.icon = "flame";
            c.doc = fn.doc;
            parse_luals_fun(fn.sig, c.params, c.returns);
            if (fn.owner_type[0] == '\0') {
                c.id = std::string("kit.playable.") + fn.member;
                c.full_expr = std::string("playable.") + fn.member;
                c.signature_label = format_sig_label(c.full_expr, c.params, c.returns);
                size_t cidx = gs.lua_callables.size();
                register_callable(gs, std::move(c));
                gs.lua_kits[kidx].root_callables.push_back(cidx);
                gs.lua_ns_members["playable"].push_back(cidx);
            } else {
                if (!c.params.empty() && c.params[0].name == "self") c.params.erase(c.params.begin());
                c.id = std::string("kit.playable.") + fn.owner_type + ":" + fn.member;
                c.full_expr = std::string(fn.owner_type) + ":" + fn.member;
                c.signature_label = format_sig_label(c.full_expr, c.params, c.returns);
                register_callable(gs, std::move(c));
            }
        }
    }

    /* Phase 8 Kit 2: `frontier` (`FrontierKit`, R-011 Section 4.2 -- Frontiers 2..6 controllers) */
    if (!gs.lua_kit_by_low.count("frontier")) {
        CiLuaKit fk;
        fk.name = "frontier";
        fk.module_cls = "FrontierKit";
        fk.realm = "SHARED";
        fk.tone = "teal";
        fk.icon = "compass";
        fk.doc = "Phase 8 Frontier Domains 2..6 SDK kit: Equipment, 18 StatusEffects, Perks, Pinata, 3D Terminals, Multi-Stem Music, 11-Lang Subtitles, Codex, Atmosphere, Squadmates & Wave Director (`require(\"frontier\")`).";
        size_t kidx = gs.lua_kits.size();
        gs.lua_kits.push_back(fk);
        gs.lua_kit_by_low["frontier"] = kidx;
    }
    {
        static const KitFnSpec k_frontier_fns[] = {
            { "spec_of",                "fun(def_name: string): table|nil", "Read compiled Frontier `sh_props` table for any Frontier archetype decl.", "" },
            { "register_equipment",     "fun(id: string, spec: table): table", "Register a custom throwable or shoulder launcher equipment item with co-op `sh_equip` HUD cooldown sync.", "" },
            { "register_status_effect", "fun(decl_name: string, spec: table): table", "Bind apply/tick/remove Lua callbacks to any of the 18 C++ `idStatusEffect` classes.", "" },
            { "register_perk",          "fun(id: string, spec: table): table", "Register a custom Slayer rune, passive perk, or multi-jump upgrade.", "" },
            { "grant_perk",             "fun(ply: Player, id: string): boolean", "Grant registered Frontier perk `id` to `ply`.", "" },
            { "revoke_perk",            "fun(ply: Player, id: string): boolean", "Revoke Frontier perk `id` from `ply`.", "" },
            { "has_perk",               "fun(ply: Player, id: string): boolean", "True when `ply` currently holds Frontier perk `id`.", "" },
            { "register_pinata",        "fun(id: string, spec: table): table", "Register conditional pinata loot-fountain rules (`when_burning`, `when_chainsaw`, `when_glory_kill`, `when_frozen`).", "" },
            { "register_terminal",      "fun(def_name: string, spec: table): table", "Register a Zero-Flash 3D touchscreen kiosk with camera framing, `ui.set_cursor(true)`, and validated `net.on` clicks.", "" },
            { "music_director",         "fun(spec: table): table", "Start threat-driven multi-stem `.wav`/`.bnk` combat music crossfader with hysteresis.", "" },
            { "set_music_state",        "fun(state_name: string): boolean", "Broadcast synchronized music stem transition (`ambient`, `light_combat`, `heavy_combat`, `boss`, `victory`).", "" },
            { "transmission",           "fun(target: Player|string|nil, spec: table): boolean", "Play voiceover/baked speech and render 11-language localized lower-third subtitle + portrait.", "" },
            { "register_audiolog",      "fun(def_name: string, spec: table): table", "Register collectable 3D audio log with persistent `store.player` unlock and Codex link.", "" },
            { "show_codex",             "fun(target: Player|nil, codex_entity: Entity|string): boolean", "Open 6-page GUI-26 modal Datapad Codex entry via reliable `net.send_codex` (`0x7F`).", "" },
            { "apply_atmosphere",       "fun(room_or_box: table|string, spec: table): table", "Apply post-process `environment_area`, reversible `soundEnv` reverb bus, skybox, and room-culled weather FX.", "" },
            { "register_squadmate",     "fun(def_name: string, spec: table): table", "Register `TEAM_ONE` allied `idAI2` companion (or `bot.add` fallback) with follow/hold/focus/revive orders.", "" },
            { "order_squadmate",        "fun(leader: Player, order: string, target?: Entity|Vec3): boolean", "Issue `follow`, `hold`, `focus_target`, or `revive_cover` command to allied squadmates.", "" },
            { "wave_director",          "fun(spec: table): table", "Create deterministic seeded horde/roguelike wave scheduler enforcing SnapMap's 12-active-AI ceiling.", "" }
        };
        size_t kidx = gs.lua_kit_by_low["frontier"];
        std::unordered_set<std::string> existing;
        for (size_t ci : gs.lua_kits[kidx].root_callables) existing.insert(gs.lua_callables[ci].name);
        for (const auto &fn : k_frontier_fns) {
            if (existing.count(fn.member)) continue;
            CiLuaCallable c;
            c.id = std::string("kit.frontier.") + fn.member;
            c.name = fn.member;
            c.full_expr = std::string("frontier.") + fn.member;
            c.module = "frontier";
            c.form = "kit";
            c.kit_name = "frontier";
            c.owner_type = "FrontierKit";
            c.realm = (std::strcmp(fn.member, "has_perk") == 0 || std::strcmp(fn.member, "spec_of") == 0) ? "SHARED" : "SERVER";
            c.client_callable = (c.realm != "SERVER");
            c.tone = "teal";
            c.icon = "compass";
            c.doc = fn.doc;
            parse_luals_fun(fn.sig, c.params, c.returns);
            c.signature_label = format_sig_label(c.full_expr, c.params, c.returns);
            size_t cidx = gs.lua_callables.size();
            register_callable(gs, std::move(c));
            gs.lua_kits[kidx].root_callables.push_back(cidx);
            gs.lua_ns_members["frontier"].push_back(cidx);
        }
    }
}

static void finalize_lua_handle_inheritance_and_polymorphic_methods(GlobalSchema &gs)
{
    /* 1. Build ancestor chain for each of the 27 handle kinds */
    for (size_t i = 0; i < gs.lua_kinds.size(); i++) {
        gs.lua_kinds[i].chain.clear();
        std::string cur = gs.lua_kinds[i].name;
        int guard = 0;
        while (!cur.empty() && guard++ < 16) {
            gs.lua_kinds[i].chain.push_back(cur);
            auto it = gs.lua_kind_by_low.find(cur);
            if (it == gs.lua_kind_by_low.end()) break;
            std::string par = gs.lua_kinds[it->second].parent;
            if (par.empty() || par == cur) break;
            cur = par;
        }
    }

    /* 2. Group direct handle methods/properties and `"*"` polymorphic handle methods */
    std::unordered_map<std::string, std::vector<size_t>> direct_by_kind;
    std::vector<size_t> star_methods;
    for (size_t ci = 0; ci < gs.lua_callables.size(); ci++) {
        const CiLuaCallable &c = gs.lua_callables[ci];
        if (c.form != "method" && c.form != "member_property") continue;
        if (c.on_kind == "*") {
            star_methods.push_back(ci);
        } else if (!c.on_kind.empty()) {
            direct_by_kind[ci_lower(c.on_kind)].push_back(ci);
        }
    }

    /* 3. Flatten inherited + `"*"` callables onto every handle kind */
    int root_kind_count = 0;
    for (const auto &kd : gs.lua_kinds) {
        if (kd.parent.empty()) root_kind_count++;
        std::vector<size_t> &dst = gs.lua_kind_members[kd.name];
        dst.clear();
        std::unordered_set<std::string> seen_names;
        for (const std::string &anc : kd.chain) {
            auto it = direct_by_kind.find(anc);
            if (it != direct_by_kind.end()) {
                for (size_t ci : it->second) {
                    if (seen_names.insert(ci_lower(gs.lua_callables[ci].name)).second) {
                        dst.push_back(ci);
                    }
                }
            }
        }
        for (size_t ci : star_methods) {
            if (seen_names.insert(ci_lower(gs.lua_callables[ci].name)).second) {
                dst.push_back(ci);
            }
        }
    }

    /* Concrete engine API callable count: explicit rows with `"on":"*"` expanded across all root handles */
    int star_cnt = (int)star_methods.size();
    int roots = root_kind_count > 0 ? root_kind_count : 12;
    gs.lua_expanded_callable_count = (gs.lua_explicit_api_rows - star_cnt) + star_cnt * roots;
}

static void load_lua_from_embedded(GlobalSchema &gs)
{
    gs.lua_source = "embedded";
    gs.lua_api_file_count = 49;
    gs.lua_explicit_api_rows = 0;

    for (const auto &kr : k_ci_emb_kinds) {
        CiLuaKind k;
        k.name = ci_lower(kr.name);
        k.parent = ci_lower(kr.parent);
        k.cpp_class = kr.cpp_class;
        k.lua_name = kr.lua_name;
        k.var_hint = kr.var_hint;
        k.is_entity = kr.is_entity != 0;
        k.doc = kr.doc;
        size_t idx = gs.lua_kinds.size();
        gs.lua_kinds.push_back(k);
        gs.lua_kind_by_low[k.name] = idx;
        gs.lua_kind_by_low[ci_lower(k.lua_name)] = idx;
        if (!k.cpp_class.empty()) gs.lua_kind_by_low[ci_lower(k.cpp_class)] = idx;
    }

    for (const auto &nr : k_ci_emb_namespaces) {
        CiLuaNamespace ns;
        ns.name = nr.name;
        ns.module = nr.module;
        ns.is_global = nr.is_global != 0;
        ns.call_sep = nr.call_sep;
        size_t idx = gs.lua_namespaces.size();
        gs.lua_namespaces.push_back(ns);
        gs.lua_ns_by_low[ci_lower(ns.name)] = idx;
    }

    for (const auto &nf : k_ci_emb_ns_fields) {
        CiLuaCallable c;
        c.name = nf.name;
        c.module = nf.module;
        c.realm = (std::string(nf.module) == "ui" || std::string(nf.module) == "audio") ? "CLIENT" : "SHARED";
        c.client_callable = true;
        c.teardown = "none";
        c.doc = nf.doc;
        c.returns.push_back(nf.type);
        ci_tone_icon_for_module(c.module, c.tone, c.icon);
        if (nf.is_global) {
            c.form = "property";
            c.full_expr = std::string(nf.ns) + "." + nf.name;
            c.id = "api." + c.full_expr;
            c.signature_label = c.full_expr + ": " + nf.type;
        } else {
            c.form = "member_property";
            c.on_kind = ci_lower(nf.ns);
            c.full_expr = std::string(nf.ns) + "." + nf.name;
            c.id = "api." + c.full_expr;
            c.signature_label = c.full_expr + ": " + nf.type;
            /* Also expose on non-global namespace map (e.g. cmd.forward, hud.width) */
            gs.lua_ns_members[ci_lower(nf.ns)].push_back(gs.lua_callables.size());
        }
        register_callable(gs, std::move(c));
    }

    auto parse_enc_params = [](const char *enc, std::vector<CiLuaParam> &out) {
        out.clear();
        if (!enc || !enc[0]) return;
        std::string s(enc);
        size_t p = 0;
        while (p <= s.size()) {
            size_t e = s.find(';', p);
            std::string tok = s.substr(p, e == std::string::npos ? std::string::npos : e - p);
            if (!tok.empty()) {
                CiLuaParam lp;
                if (tok.back() == '*') {
                    lp.optional = true;
                    tok.pop_back();
                }
                size_t col = tok.find(':');
                lp.name = col == std::string::npos ? tok : tok.substr(0, col);
                lp.type = col == std::string::npos ? "any" : tok.substr(col + 1);
                out.push_back(std::move(lp));
            }
            if (e == std::string::npos) break;
            p = e + 1;
        }
    };

    for (const auto &ar : k_ci_emb_api) {
        CiLuaCallable c;
        c.module = ar.module;
        c.form = ar.form;
        c.name = ar.name;
        c.on_kind = ci_lower(ar.on_kind);
        c.realm = norm_realm_upper(ar.realm);
        c.client_callable = ar.client_callable != 0;
        c.teardown = ar.teardown;
        c.doc = ar.doc;
        parse_enc_params(ar.args, c.params);
        if (ar.rets && ar.rets[0]) {
            std::string rs(ar.rets);
            size_t p = 0;
            while (p <= rs.size()) {
                size_t e = rs.find(';', p);
                std::string rt = rs.substr(p, e == std::string::npos ? std::string::npos : e - p);
                if (!rt.empty()) c.returns.push_back(rt);
                if (e == std::string::npos) break;
                p = e + 1;
            }
        }
        parse_enc_params(ar.handler_args, c.hook_handler_params);
        c.cheatkeep = is_cheatkeep_callable(c.name);
        ci_tone_icon_for_module(c.module, c.tone, c.icon);

        if (c.form == "hook") {
            c.tone = "gold";
            c.icon = "zap";
            c.full_expr = "on." + c.name;
            c.id = c.full_expr;
            c.signature_label = format_sig_label(c.full_expr, c.hook_handler_params, {});
        } else if (c.form == "method") {
            std::string recv = c.on_kind.empty() ? "entity" : c.on_kind;
            c.full_expr = recv + ":" + c.name;
            c.id = "api." + c.full_expr;
            c.signature_label = format_sig_label(c.full_expr, c.params, c.returns);
            /* If receiver is also a non-global namespace like `cmd`, `timer`, `decl`, `node`, `store_scope`, `net_hook`, `env_area`, index there too */
            if (gs.lua_ns_by_low.count(recv)) {
                gs.lua_ns_members[recv].push_back(gs.lua_callables.size());
            }
        } else {
            c.full_expr = c.name;
            c.id = "api." + c.name;
            c.signature_label = format_sig_label(c.full_expr, c.params, c.returns);
        }
        gs.lua_explicit_api_rows++;
        register_callable(gs, std::move(c));
    }

    for (const auto &kr : k_ci_emb_kits) {
        CiLuaKit kt;
        kt.name = kr.name;
        kt.module_cls = kr.module_cls;
        kt.alias_of = kr.alias_of;
        kt.realm = (kt.name == "hud") ? "CLIENT" : (kt.name == "player" ? "SHARED" : "SERVER");
        kt.tone = (kt.name == "hud") ? "blue" : (kt.name == "player" || kt.name == "campaign" ? "gold" : "rust");
        kt.icon = "package";
        kt.doc = std::string("Snapmap+ Lua SDK kit (`require(\"") + kt.name + "\")`).";
        size_t idx = gs.lua_kits.size();
        gs.lua_kits.push_back(kt);
        gs.lua_kit_by_low[ci_lower(kt.name)] = idx;
    }

    for (const auto &km : k_ci_emb_kit_members) {
        auto kit_it = gs.lua_kit_by_low.find(ci_lower(km.kit));
        if (kit_it == gs.lua_kit_by_low.end()) continue;
        CiLuaKit &kt = gs.lua_kits[kit_it->second];

        CiLuaCallable c;
        c.name = km.member;
        c.module = km.kit;
        c.form = "kit";
        c.kit_name = km.kit;
        c.owner_type = km.owner_type;
        c.realm = kt.realm;
        c.client_callable = (c.realm != "SERVER");
        c.tone = kt.tone;
        c.icon = kt.icon;
        c.cheatkeep = is_cheatkeep_callable(c.name);
        if (parse_luals_fun(km.sig, c.params, c.returns)) {
            bool is_colon = (!c.params.empty() && c.params[0].name == "self");
            if (is_colon) c.params.erase(c.params.begin());
            if (km.is_root_module) {
                c.full_expr = std::string(km.kit) + (is_colon ? ":" : ".") + km.member;
            } else {
                c.full_expr = std::string(km.owner_type) + (is_colon ? ":" : ".") + km.member;
            }
            c.signature_label = format_sig_label(c.full_expr, c.params, c.returns);
        } else {
            /* Constant or table field on kit */
            c.returns.push_back(km.sig);
            c.full_expr = (km.is_root_module ? std::string(km.kit) : std::string(km.owner_type)) + "." + km.member;
            c.signature_label = c.full_expr + ": " + km.sig;
        }
        c.id = "kit." + c.full_expr;
        c.doc = std::string("require(\"") + km.kit + "\") -- " + km.sig;
        size_t cidx = gs.lua_callables.size();
        register_callable(gs, std::move(c));
        if (km.is_root_module) {
            kt.root_callables.push_back(cidx);
        }
    }

    /* Resolve kit aliases (e.g. enemy_placement -> enemy_snapmap) */
    for (auto &kt : gs.lua_kits) {
        if (!kt.alias_of.empty() && kt.root_callables.empty()) {
            auto ait = gs.lua_kit_by_low.find(ci_lower(kt.alias_of));
            if (ait != gs.lua_kit_by_low.end()) {
                kt.root_callables = gs.lua_kits[ait->second].root_callables;
            }
        }
    }
}

static void scan_live_api_dir_rec(const std::string &dir, const std::string &mod_hint, GlobalSchema &gs)
{
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(ci_path_join(dir, "*").c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    std::vector<std::string> subdirs, files;
    do {
        std::string n = fd.cFileName;
        if (n == "." || n == "..") continue;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            if (_stricmp(n.c_str(), "kinds") != 0) subdirs.push_back(n);
        } else if (ci_ends_with_ci(n, ".json") && _stricmp(n.c_str(), "schema.json") != 0) {
            files.push_back(n);
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    std::sort(subdirs.begin(), subdirs.end());
    std::sort(files.begin(), files.end());

    for (const std::string &f : files) {
        std::string txt;
        if (!ci_read_file_text(ci_path_join(dir, f), txt)) continue;
        char err[256] = {0};
        df_jval_t *root = df_json_parse(txt.c_str(), txt.size(), err, sizeof(err));
        if (!root) continue;

        std::string mod = mod_hint.empty() ? ci_strip_ext(f) : mod_hint;
        std::unordered_set<std::string> colon_handles;
        const df_jval_t *nss = df_json_get(root, "namespaces");
        if (nss && nss->type == DF_JSON_ARRAY) {
            for (size_t i = 0; i < nss->count; i++) {
                const df_jval_t *ns_obj = nss->items[i];
                std::string ns_name = df_json_str(ns_obj, "name", "");
                bool is_glob = df_json_bool(ns_obj, "global", 0) != 0;
                std::string call_sep = df_json_str(ns_obj, "call", ".");
                if (!is_glob && call_sep == ":" && !ns_name.empty()) {
                    colon_handles.insert(ns_name);
                }
                if (!ns_name.empty() && !gs.lua_ns_by_low.count(ci_lower(ns_name))) {
                    CiLuaNamespace lns;
                    lns.name = ns_name;
                    lns.module = mod;
                    lns.is_global = is_glob;
                    lns.call_sep = call_sep;
                    size_t nidx = gs.lua_namespaces.size();
                    gs.lua_namespaces.push_back(lns);
                    gs.lua_ns_by_low[ci_lower(ns_name)] = nidx;
                }
                const df_jval_t *fields = df_json_get(ns_obj, "fields");
                if (fields && fields->type == DF_JSON_ARRAY) {
                    for (size_t fi = 0; fi < fields->count; fi++) {
                        const df_jval_t *fl = fields->items[fi];
                        std::string fn = df_json_str(fl, "name", "");
                        std::string ft = df_json_str(fl, "type", "any");
                        if (ns_name.empty() || fn.empty()) continue;
                        CiLuaCallable c;
                        c.name = fn;
                        c.module = mod;
                        c.realm = (mod == "ui" || mod == "audio") ? "CLIENT" : "SHARED";
                        c.client_callable = true;
                        c.teardown = "none";
                        c.doc = df_json_str(fl, "doc", "");
                        c.returns.push_back(ft);
                        ci_tone_icon_for_module(mod, c.tone, c.icon);
                        if (is_glob) {
                            c.form = "property";
                            c.full_expr = ns_name + "." + fn;
                        } else {
                            c.form = "member_property";
                            c.on_kind = ci_lower(ns_name);
                            c.full_expr = ns_name + "." + fn;
                            gs.lua_ns_members[ci_lower(ns_name)].push_back(gs.lua_callables.size());
                        }
                        c.id = "api." + c.full_expr;
                        c.signature_label = c.full_expr + ": " + ft;
                        register_callable(gs, std::move(c));
                    }
                }
            }
        }

        const df_jval_t *api = df_json_get(root, "api");
        if (api && api->type == DF_JSON_ARRAY) {
            gs.lua_api_file_count++;
            for (size_t i = 0; i < api->count; i++) {
                const df_jval_t *row = api->items[i];
                std::string name = df_json_str(row, "name", "");
                if (name.empty()) continue;
                std::string form = df_json_str(row, "form", "field");
                std::string on_k = df_json_str(row, "on", "");
                if (form == "field" && on_k.empty()) {
                    size_t dot = name.find('.');
                    if (dot != std::string::npos) {
                        std::string pfx = name.substr(0, dot);
                        if (colon_handles.count(pfx)) {
                            form = "method";
                            on_k = pfx;
                            name = name.substr(dot + 1);
                        } else if (!gs.lua_ns_by_low.count(ci_lower(pfx))) {
                            CiLuaNamespace lns;
                            lns.name = pfx;
                            lns.module = mod;
                            lns.is_global = true;
                            lns.call_sep = ".";
                            size_t nidx = gs.lua_namespaces.size();
                            gs.lua_namespaces.push_back(lns);
                            gs.lua_ns_by_low[ci_lower(pfx)] = nidx;
                        }
                    }
                }

                CiLuaCallable c;
                c.module = mod;
                c.form = form;
                c.name = name;
                c.on_kind = ci_lower(on_k);
                c.realm = norm_realm_upper(df_json_str(row, "realm", "shared"));
                c.client_callable = df_json_bool(row, "client_callable", 0) != 0;
                const df_jval_t *tdv = df_json_get(row, "teardown");
                if (tdv && tdv->type == DF_JSON_STRING && tdv->sval) c.teardown = tdv->sval;
                else if (tdv && tdv->type == DF_JSON_ARRAY) {
                    for (size_t ti = 0; ti < tdv->count; ti++) {
                        if (tdv->items[ti]->type == DF_JSON_STRING && tdv->items[ti]->sval) {
                            if (!c.teardown.empty()) c.teardown += ",";
                            c.teardown += tdv->items[ti]->sval;
                        }
                    }
                } else c.teardown = "none";
                c.doc = df_json_str(row, "doc", "");
                c.cheatkeep = is_cheatkeep_callable(c.name);
                ci_tone_icon_for_module(mod, c.tone, c.icon);

                auto parse_jargs = [](const df_jval_t *arr, std::vector<CiLuaParam> &dst) {
                    if (!arr || arr->type != DF_JSON_ARRAY) return;
                    for (size_t ai = 0; ai < arr->count; ai++) {
                        const df_jval_t *a = arr->items[ai];
                        CiLuaParam lp;
                        lp.name = df_json_str(a, "name", "arg");
                        lp.type = df_json_str(a, "type", "any");
                        lp.optional = df_json_bool(a, "optional", 0) != 0 || lp.name == "...";
                        lp.doc = df_json_str(a, "doc", "");
                        dst.push_back(std::move(lp));
                    }
                };
                parse_jargs(df_json_get(row, "args"), c.params);
                const df_jval_t *rets = df_json_get(row, "returns");
                if (rets && rets->type == DF_JSON_ARRAY) {
                    for (size_t ri = 0; ri < rets->count; ri++) {
                        c.returns.push_back(df_json_str(rets->items[ri], "type", "any"));
                    }
                }
                const df_jval_t *hobj = df_json_get(row, "handler");
                if (hobj) parse_jargs(df_json_get(hobj, "args"), c.hook_handler_params);

                if (c.form == "hook") {
                    c.tone = "gold";
                    c.icon = "zap";
                    c.full_expr = "on." + c.name;
                    c.id = c.full_expr;
                    c.signature_label = format_sig_label(c.full_expr, c.hook_handler_params, {});
                } else if (c.form == "method") {
                    std::string recv = c.on_kind.empty() ? "entity" : c.on_kind;
                    c.full_expr = recv + ":" + c.name;
                    c.id = "api." + c.full_expr;
                    c.signature_label = format_sig_label(c.full_expr, c.params, c.returns);
                    if (gs.lua_ns_by_low.count(recv)) {
                        gs.lua_ns_members[recv].push_back(gs.lua_callables.size());
                    }
                } else {
                    c.full_expr = c.name;
                    c.id = "api." + c.name;
                    c.signature_label = format_sig_label(c.full_expr, c.params, c.returns);
                }
                gs.lua_explicit_api_rows++;
                register_callable(gs, std::move(c));
            }
        }
        df_json_free(root);
    }

    for (const std::string &sub : subdirs) {
        scan_live_api_dir_rec(ci_path_join(dir, sub), mod_hint.empty() ? sub : mod_hint, gs);
    }
}

static bool load_lua_from_disk(const std::string &sdk_src, GlobalSchema &gs)
{
    std::string api_root = ci_path_join(sdk_src, "sdk\\api");
    std::string kinds_root = ci_path_join(api_root, "kinds");
    WIN32_FIND_DATAA fd;
    HANDLE hk = FindFirstFileA(ci_path_join(kinds_root, "*.json").c_str(), &fd);
    if (hk == INVALID_HANDLE_VALUE) return false;
    std::vector<std::string> kfiles;
    do {
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) kfiles.push_back(fd.cFileName);
    } while (FindNextFileA(hk, &fd));
    FindClose(hk);
    std::sort(kfiles.begin(), kfiles.end());

    for (const std::string &kf : kfiles) {
        std::string txt;
        if (!ci_read_file_text(ci_path_join(kinds_root, kf), txt)) continue;
        char err[256] = {0};
        df_jval_t *root = df_json_parse(txt.c_str(), txt.size(), err, sizeof(err));
        if (!root) continue;
        const df_jval_t *arr = df_json_get(root, "kinds");
        if (arr && arr->type == DF_JSON_ARRAY) {
            for (size_t i = 0; i < arr->count; i++) {
                const df_jval_t *ko = arr->items[i];
                CiLuaKind k;
                k.name = ci_lower(df_json_str(ko, "name", ""));
                k.parent = ci_lower(df_json_str(ko, "parent", ""));
                k.cpp_class = df_json_str(ko, "class", "");
                k.lua_name = df_json_str(ko, "lua", k.name.c_str());
                k.var_hint = df_json_str(ko, "var", "");
                k.is_entity = df_json_bool(ko, "entity", 1) != 0;
                k.doc = df_json_str(ko, "doc", "");
                if (k.name.empty()) continue;
                size_t idx = gs.lua_kinds.size();
                gs.lua_kinds.push_back(k);
                gs.lua_kind_by_low[k.name] = idx;
                gs.lua_kind_by_low[ci_lower(k.lua_name)] = idx;
                if (!k.cpp_class.empty()) gs.lua_kind_by_low[ci_lower(k.cpp_class)] = idx;
            }
        }
        df_json_free(root);
    }

    scan_live_api_dir_rec(api_root, std::string(), gs);
    if (gs.lua_api_file_count == 0 || gs.lua_explicit_api_rows == 0) return false;

    /* Load kit_types.json */
    std::string kt_txt;
    if (ci_read_file_text(ci_path_join(sdk_src, "sdk\\lua\\kit_types.json"), kt_txt)) {
        char err[256] = {0};
        df_jval_t *kroot = df_json_parse(kt_txt.c_str(), kt_txt.size(), err, sizeof(err));
        if (kroot && kroot->type == DF_JSON_OBJECT) {
            for (size_t i = 0; i < kroot->count; i++) {
                std::string kname = kroot->pairs[i].key ? kroot->pairs[i].key : "";
                const df_jval_t *entry = kroot->pairs[i].val;
                if (kname.empty() || !entry) continue;
                CiLuaKit kt;
                kt.name = kname;
                kt.module_cls = df_json_str(entry, "module", "");
                kt.alias_of = df_json_str(entry, "alias", "");
                kt.realm = (kname == "hud") ? "CLIENT" : (kname == "player" ? "SHARED" : "SERVER");
                kt.tone = (kname == "hud") ? "blue" : (kname == "player" || kname == "campaign" ? "gold" : "rust");
                kt.icon = "package";
                kt.doc = std::string("Snapmap+ Lua SDK kit (`require(\"") + kname + "\")`).";
                size_t kidx = gs.lua_kits.size();
                gs.lua_kits.push_back(kt);
                gs.lua_kit_by_low[ci_lower(kname)] = kidx;

                const df_jval_t *types = df_json_get(entry, "types");
                if (types && types->type == DF_JSON_OBJECT) {
                    for (size_t ti = 0; ti < types->count; ti++) {
                        std::string tkey = types->pairs[ti].key ? types->pairs[ti].key : "";
                        std::string base_t = ci_trim(tkey.substr(0, tkey.find(':')));
                        bool is_root_mod = (base_t == kt.module_cls);
                        const df_jval_t *tmembers = types->pairs[ti].val;
                        if (!tmembers || tmembers->type != DF_JSON_OBJECT) continue;
                        for (size_t mi = 0; mi < tmembers->count; mi++) {
                            std::string mname = tmembers->pairs[mi].key ? tmembers->pairs[mi].key : "";
                            const df_jval_t *sv = tmembers->pairs[mi].val;
                            if (mname.empty() || !sv || sv->type != DF_JSON_STRING || !sv->sval) continue;
                            CiLuaCallable c;
                            c.name = mname;
                            c.module = kname;
                            c.form = "kit";
                            c.kit_name = kname;
                            c.owner_type = base_t;
                            c.realm = gs.lua_kits[kidx].realm;
                            c.client_callable = (c.realm != "SERVER");
                            c.tone = gs.lua_kits[kidx].tone;
                            c.icon = gs.lua_kits[kidx].icon;
                            c.cheatkeep = is_cheatkeep_callable(mname);
                            if (parse_luals_fun(sv->sval, c.params, c.returns)) {
                                bool is_colon = (!c.params.empty() && c.params[0].name == "self");
                                if (is_colon) c.params.erase(c.params.begin());
                                c.full_expr = (is_root_mod ? kname : base_t) + (is_colon ? ":" : ".") + mname;
                                c.signature_label = format_sig_label(c.full_expr, c.params, c.returns);
                            } else {
                                c.returns.push_back(sv->sval);
                                c.full_expr = (is_root_mod ? kname : base_t) + "." + mname;
                                c.signature_label = c.full_expr + ": " + sv->sval;
                            }
                            c.id = "kit." + c.full_expr;
                            c.doc = std::string("require(\"") + kname + "\") -- " + sv->sval;
                            size_t cidx = gs.lua_callables.size();
                            register_callable(gs, std::move(c));
                            if (is_root_mod) gs.lua_kits[kidx].root_callables.push_back(cidx);
                        }
                    }
                }
            }
            for (auto &kt : gs.lua_kits) {
                if (!kt.alias_of.empty() && kt.root_callables.empty()) {
                    auto ait = gs.lua_kit_by_low.find(ci_lower(kt.alias_of));
                    if (ait != gs.lua_kit_by_low.end()) kt.root_callables = gs.lua_kits[ait->second].root_callables;
                }
            }
        }
        df_json_free(kroot);
    }

    gs.lua_source = "third_party";
    return true;
}

void build_lua_schema_into(GlobalSchema &out, bool allow_disk)
{
    out.lua_kinds.clear();
    out.lua_kind_by_low.clear();
    out.lua_namespaces.clear();
    out.lua_ns_by_low.clear();
    out.lua_kits.clear();
    out.lua_kit_by_low.clear();
    out.lua_callables.clear();
    out.lua_ns_members.clear();
    out.lua_kind_members.clear();
    out.lua_kit_type_members.clear();
    out.lua_hooks.clear();
    out.lua_hook_by_low.clear();
    out.lua_globals.clear();
    out.lua_callable_by_expr_low.clear();
    out.lua_api_file_count = 0;
    out.lua_explicit_api_rows = 0;
    out.lua_expanded_callable_count = 0;

    bool loaded = false;
    if (allow_disk) {
        std::string src = locate_sdk_src_dir();
        if (!src.empty()) {
            loaded = load_lua_from_disk(src, out);
        }
    }
    if (!loaded) {
        /* Reset partial state if disk scan aborted and fall back to embedded 49-file table */
        if (!out.lua_callables.empty()) {
            build_lua_schema_into(out, false);
            return;
        }
        load_lua_from_embedded(out);
    }

    finalize_lua_handle_inheritance_and_polymorphic_methods(out);
}

/* =========================================================================
 * GlobalSchema Singleton Construction
 * ========================================================================= */

static GlobalSchema *g_schema = nullptr;
static std::once_flag g_schema_once;

static void init_global_schema()
{
    GlobalSchema *gs = new GlobalSchema();

    /* 1. Index all 3,105 C++ structs and 667 enums */
    gs->struct_by_name.reserve(kNumStructs);
    gs->struct_by_lower.reserve(kNumStructs);
    for (int i = 0; i < kNumStructs; i++) {
        const char *sn = str_at(k_ci_structs[i].name_id);
        gs->struct_by_name[sn] = i;
        gs->struct_by_lower[ci_lower(sn)] = i;
        if (k_ci_structs[i].is_entity) gs->entity_struct_ids.push_back(i);
    }

    gs->enum_by_name.reserve(kNumEnums);
    gs->enum_by_lower.reserve(kNumEnums);
    for (int i = 0; i < kNumEnums; i++) {
        const char *en = str_at(k_ci_enums[i].name_id);
        gs->enum_by_name[en] = i;
        gs->enum_by_lower[ci_lower(en)] = i;
        const CiRawEnumRow &er = k_ci_enums[i];
        for (uint32_t v = 0; v < er.val_count; v++) {
            const char *cn = str_at(k_ci_enum_vals[er.first_val + v]);
            if (!gs->enum_const_to_enum.count(cn)) gs->enum_const_to_enum[cn] = i;
        }
    }

    /* 2. Index all 323 decl types (263 shipped + 254 core.json runtime) & folder aliases */
    gs->decl_types.reserve(kNumDeclTypes);
    for (int i = 0; i < kNumDeclTypes; i++) {
        const CiRawDeclTypeRow &dr = k_ci_decl_types[i];
        CiDeclType dt;
        dt.key = dr.key;
        dt.canon = dr.canon;
        dt.struct_id = dr.struct_id;
        dt.cpp_struct = rtti_struct_name(dr.struct_id);
        dt.policy = dr.policy;
        dt.custom_grammar = dr.custom_grammar;
        dt.in_shipped_263 = dr.in_shipped_263 != 0;
        dt.in_runtime_254 = dr.in_runtime_254 != 0;
        if (dt.in_shipped_263) gs->shipped_263_count++;
        if (dt.in_runtime_254) gs->runtime_254_count++;
        if (dt.key == "cloth")         dt.custom_grammar = CI_CG_CLOTH;
        else if (dt.key == "particle") dt.custom_grammar = CI_CG_PARTICLE;
        else if (dt.key == "fx")       dt.custom_grammar = CI_CG_FX;
        else if (dt.key == "env")      dt.custom_grammar = CI_CG_ENV;
        size_t idx = gs->decl_types.size();
        gs->decl_types.push_back(dt);
        gs->decl_type_by_key[dt.key] = idx;
        gs->decl_type_by_key[ci_lower(dt.canon)] = idx;
        /* Hyphenated reference-doc slug alias (e.g. aicomponent-attack -> aicomponent_attack) */
        std::string hyph = dt.key;
        for (char &c : hyph) if (c == '_') c = '-';
        if (!gs->decl_type_by_key.count(hyph)) gs->decl_type_by_key[hyph] = idx;
    }

    static const std::pair<const char *, const char *> k_folder_aliases[] = {
        { "entities",     "entitydef" },
        { "entity",       "entitydef" },
        { "weapons",      "weapon" },
        { "projectiles",  "projectile" },
        { "materials",    "material" },
        { "material2",    "material" },
        { "perk",         "perks" },
        { "skin",         "skins" },
        { "ribbon2",      "ribbon" },
        { "electricbolt", "ebolt" },
        { "sounds",       "sound" },
        { "effects",      "fx" },
        { "particles",    "particle" },
        { "environments", "env" },
        { "meshes",       "md6def" },
        { "md6",          "md6def" },
        { "wounds",       "gorewounds" },
        { "gorewound",    "gorewounds" },
        { "tables",       "table" },
        { "fonts",        "font" },
        { "statuseffects","statuseffect" },
        { "throwables",   "throwable" },
        { "audiologs",    "audiolog" },
        { "codexes",      "codex" },
        { "syncinteraction", "syncinteractions" },
        { "turrets",      "entitydef" },
        { "vehicles",     "entitydef" },
        { "playable",     "entitydef" },
        { "allies",       "entitydef" },
        { "terminals",    "entitydef" },
        { "powerups",     "entitydef" },
        { "equipment",    "throwable" }
    };
    for (const auto &al : k_folder_aliases) {
        auto it = gs->decl_type_by_key.find(al.second);
        if (it != gs->decl_type_by_key.end() && !gs->decl_type_by_key.count(al.first)) {
            gs->decl_type_by_key[al.first] = it->second;
        }
    }

    /* 3. Deserializer alias keys + top-level decl wrapper keys */
    for (int i = 0; i < kNumDeclAliases; i++) {
        gs->decl_alias_keys_low.insert(ci_lower(k_ci_decl_aliases[i]));
    }
    for (const char *mk : { "inherit", "edit", "class", "expandinheritance", "poolcount",
                            "poolgranularity", "networkserialized", "flags", "num" }) {
        gs->decl_alias_keys_low.insert(mk);
    }

    /* 4. Shipped DOOM 2016 renderParms (1,152+) & 12 custom-lexer grammars */
    gs->render_parms.reserve(kNumRenderParms + DF_GEN_RENDER_PARM_COUNT + 48);
    for (int i = 0; i < kNumRenderParms; i++) {
        CiRenderParm rp;
        rp.name = k_ci_render_parms[i].name;
        rp.kind = k_ci_render_parms[i].kind;
        rp.def_val = k_ci_render_parms[i].def_val;
        gs->render_parm_by_low[ci_lower(rp.name)] = gs->render_parms.size();
        gs->render_parms.push_back(std::move(rp));
    }
#ifdef DF_GEN_RENDER_PARM_COUNT
    for (size_t i = 0; i < (size_t)DF_GEN_RENDER_PARM_COUNT; i++) {
        const df_gen_render_parm_t &grp = DF_GEN_RENDER_PARMS[i];
        if (!grp.name || !grp.name[0]) continue;
        std::string low = ci_lower(grp.name);
        if (!gs->render_parm_by_low.count(low)) {
            CiRenderParm rp;
            rp.name = grp.name;
            rp.kind = grp.kind ? grp.kind : "Vec4";
            rp.def_val = grp.def_val ? grp.def_val : "{ 0, 0, 0, 0 }";
            gs->render_parm_by_low[low] = gs->render_parms.size();
            gs->render_parms.push_back(std::move(rp));
        }
    }
#endif
    static const struct { const char *name; const char *kind; const char *def_val; } k_supp_render_parms[] = {
        { "virtualmapping",       "Vec4",  "{ 0, 0, 0, 0 }" },
        { "usevirtualmapping",    "Vec4",  "{ 1, 0, 0, 0 }" },
        { "ramp1",                "Vec4",  "{ 0, 1, 0, 0 }" },
        { "ramp2",                "Vec4",  "{ 0, 1, 0, 0 }" },
        { "rampmap",              "Tex2D", "textures/system/constant_color/white" },
        { "custompattern2albedo0","Vec4",  "{ 1, 1, 1, 1 }" },
        { "custompattern2albedo1","Vec4",  "{ 1, 1, 1, 1 }" },
        { "customemissivealbedo", "Vec4",  "{ 1, 1, 1, 1 }" },
        { "custombloomcolor",     "Vec4",  "{ 1, 1, 1, 1 }" },
        { "powerup",              "Vec4",  "{ 0, 0, 0, 0 }" },
        { "invisibility",         "Vec4",  "{ 0, 0, 0, 0 }" },
        { "burnaway",             "Vec4",  "{ 0, 0, 0, 0 }" },
        { "dissolve",             "Vec4",  "{ 0, 0, 0, 0 }" },
        { "hologramparms",        "Vec4",  "{ 1, 1, 1, 1 }" },
        { "shieldcolor",          "Vec4",  "{ 1, 1, 1, 1 }" },
        { "outlinecolor",         "Vec4",  "{ 1, 1, 1, 1 }" },
        { "emissivecolor",        "Vec4",  "{ 1, 1, 1, 1 }" },
        { "emissivescale",        "Vec4",  "{ 1, 1, 1, 1 }" },
        { "tintcolor",            "Vec4",  "{ 1, 1, 1, 1 }" },
        { "scrollspeed",          "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosA",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosB",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosC",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosD",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosE",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosF",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosG",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosH",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosI",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosJ",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosK",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosL",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosM",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosN",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosO",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosP",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosQ",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosR",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosS",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "wound3PosT",           "Vec4",  "{ 0, 0, 0, 0 }" },
        { "woundEllipsoidX",      "Vec4",  "{ 0, 0, 0, 0 }" },
        { "woundEllipsoidY",      "Vec4",  "{ 0, 0, 0, 0 }" },
        { "woundEllipsoidZ",      "Vec4",  "{ 0, 0, 0, 0 }" }
    };
    for (const auto &srp : k_supp_render_parms) {
        std::string low = ci_lower(srp.name);
        if (!gs->render_parm_by_low.count(low)) {
            CiRenderParm rp;
            rp.name = srp.name;
            rp.kind = srp.kind;
            rp.def_val = srp.def_val;
            gs->render_parm_by_low[low] = gs->render_parms.size();
            gs->render_parms.push_back(std::move(rp));
        }
    }
    populate_custom_grammars(*gs);

    /* 4B. Precompute unwrapped idList<T> / array element types across all 24,618 RTTI fields */
    for (int i = 0; i < kNumFields; i++) {
        const CiRawFieldRow &fr = k_ci_fields[i];
        const char *rt = str_at(fr.type_id);
        std::string key = std::string(rt) + "|" +
                          std::to_string((int)fr.kind) + "|" +
                          std::to_string((int)fr.target_id) + "|" +
                          (fr.is_array ? "1" : "0");
        if (gs->list_elem_by_type.count(key)) continue;
        CiListElemInfo le = build_list_elem_info_for_field(*gs, rt, fr.kind, fr.target_id, fr.is_array != 0);
        if (le.is_list) {
            gs->list_elem_by_type.emplace(std::move(key), std::move(le));
        }
    }

    /* 4C. Built-in SnapMap base idList counts (83+ offline stock parent entityDefs when archives are not mounted) */
#ifdef DF_GEN_BASE_LIST_COUNT
    for (size_t i = 0; i < (size_t)DF_GEN_BASE_LIST_COUNT; i++) {
        const df_gen_base_list_t &gbl = DF_GEN_BASE_LISTS[i];
        if (gbl.key && gbl.key[0] && gbl.num > 0) {
            gs->stock_base_list_counts[gbl.key] = gbl.num;
        }
    }
#endif
    gs->stock_base_list_counts["entitydef|snapmaps/volume/blocking|rendermodelinfo.renderparms"] = 3;
    gs->stock_base_list_counts["entitydef|snapmaps/volume/blocking|rendermodels"] = 3;
    gs->stock_base_list_counts["entitydef|snapmaps/volume/blocking_player|rendermodelinfo.renderparms"] = 3;
    gs->stock_base_list_counts["entitydef|snapmaps/volume/blocking_ai|rendermodelinfo.renderparms"] = 3;
    gs->stock_base_list_counts["entitydef|snapmaps/volume/blocking_all|rendermodelinfo.renderparms"] = 3;

    /* 5. 46+ Rule-46 / Graphics SDK / Phase 8 Frontier archetypes */
    populate_archetypes(*gs);

    /* 6. .map FGD & .json schemas + built-in stock anchor paths */
    populate_fgd_and_json_schemas(*gs);

    /* 7. 49 Lua API JSONs + 27 handle kinds + 18 SDK kits */
    build_lua_schema_into(*gs, true);

    g_schema = gs;
}

const GlobalSchema &global_schema()
{
    std::call_once(g_schema_once, init_global_schema);
    return *g_schema;
}

const CiDeclType *find_decl_type(const std::string &type_or_folder)
{
    const GlobalSchema &gs = global_schema();
    auto it = gs.decl_type_by_key.find(ci_lower(ci_trim(type_or_folder)));
    return it != gs.decl_type_by_key.end() ? &gs.decl_types[it->second] : nullptr;
}

const CiDeclType *resolve_decl_type_for_path(const std::string &rel_path)
{
    std::string p = ci_lower(ci_to_forward(rel_path));
    if (ci_starts_with(p, "generated/")) p.erase(0, 10);
    if (ci_ends_with_ci(p, ".md6.decl") || ci_ends_with_ci(p, ".md6def")) return find_decl_type("md6def");
    if (ci_starts_with(p, "decls/")) {
        std::string rest = p.substr(6);
        size_t sl = rest.find('/');
        if (sl != std::string::npos) {
            const CiDeclType *by_sub = find_decl_type(rest.substr(0, sl));
            if (by_sub) return by_sub;
        }
    }
    size_t sl = p.find('/');
    if (sl != std::string::npos) {
        std::string top = p.substr(0, sl);
        if (top == "player" || top == "map-modules") return nullptr;
        const CiDeclType *by_top = find_decl_type(top);
        if (by_top) return by_top;
    }
    std::string ext = ci_file_ext_low(p);
    const char *native_dt = ci_native_decl_type_for_ext(ext);
    if (native_dt) {
        if (native_dt[0] != '\0') return find_decl_type(native_dt);
        return find_decl_type("entitydef");
    }
    return nullptr;
}

const CiArchetype *find_archetype(const std::string &name)
{
    const GlobalSchema &gs = global_schema();
    auto it = gs.archetype_by_low.find(ci_lower(ci_trim(name)));
    return it != gs.archetype_by_low.end() ? &gs.archetypes[it->second] : nullptr;
}

const CiCustomGrammar *find_custom_grammar(uint8_t id)
{
    const GlobalSchema &gs = global_schema();
    auto it = gs.custom_grammar_by_id.find(id);
    return it != gs.custom_grammar_by_id.end() ? &gs.custom_grammars[it->second] : nullptr;
}

const CiSuperScriptClass *find_superscript_class(const std::string &name)
{
    const GlobalSchema &gs = global_schema();
    auto it = gs.superscript_by_low.find(ci_lower(ci_trim(name)));
    return it != gs.superscript_by_low.end() ? &gs.superscript_classes[it->second] : nullptr;
}

const CiEnemyStandinInfo *find_enemy_standin(const std::string &key)
{
    const GlobalSchema &gs = global_schema();
    auto it = gs.enemy_standin_by_low.find(ci_lower(ci_trim(key)));
    return it != gs.enemy_standin_by_low.end() ? &gs.enemy_standins[it->second] : nullptr;
}

/* =========================================================================
 * 3-Tier Lua Receiver Type Inference (Shared Across Complete, SigHelp, Hover & Linter)
 * ========================================================================= */

static std::string canonicalize_lua_type_token(const GlobalSchema &gs, const std::string &raw_tok)
{
    std::string t = ci_trim(raw_tok);
    size_t bar = t.find('|');
    if (bar != std::string::npos) t = ci_trim(t.substr(0, bar));
    if (!t.empty() && t.back() == '?') t.pop_back();
    std::string tl = ci_lower(t);
    auto kind_it = gs.lua_kind_by_low.find(tl);
    if (kind_it != gs.lua_kind_by_low.end()) return "kind:" + gs.lua_kinds[kind_it->second].name;
    if (gs.lua_kit_type_members.count(tl)) return "kittype:" + tl;
    auto ns_it = gs.lua_ns_by_low.find(tl);
    if (ns_it != gs.lua_ns_by_low.end() && !gs.lua_namespaces[ns_it->second].is_global) {
        return "ns:" + gs.lua_namespaces[ns_it->second].name;
    }
    auto kit_it = gs.lua_kit_by_low.find(tl);
    if (kit_it != gs.lua_kit_by_low.end()) return "kit:" + gs.lua_kits[kit_it->second].name;
    if (ns_it != gs.lua_ns_by_low.end()) return "ns:" + gs.lua_namespaces[ns_it->second].name;
    return std::string();
}

static std::string infer_idiomatic_lua_handle(const std::string &id_low)
{
    if (id_low == "ply" || id_low == "plr" || id_low == "local_ply") return "kind:player";
    if (id_low == "act" || id_low == "actor") return "kind:actor";
    if (id_low == "ai" || id_low == "mon" || id_low == "demon" || id_low == "target_ai") return "kind:ai";
    if (id_low == "e" || id_low == "ent" || id_low == "avatar" || id_low == "puppet") return "kind:entity";
    if (id_low == "p" || id_low == "proj" || id_low == "shot") return "kind:projectile";
    if (id_low == "mv") return "union:movie,mover";
    if (id_low == "w" || id_low == "wpn" || id_low == "weap") return "kind:weapon";
    if (id_low == "fx") return "union:status_effect,effect";
    if (id_low == "lt" || id_low == "light") return "kind:light";
    if (id_low == "snd" || id_low == "sound") return "kind:sound";
    if (id_low == "spk" || id_low == "speaker") return "kind:speaker";
    if (id_low == "cam" || id_low == "camera") return "kind:camera";
    if (id_low == "snapcam") return "kind:snapmap_camera";
    if (id_low == "body") return "kind:physics_body";
    if (id_low == "tl" || id_low == "timeline") return "kind:timeline";
    if (id_low == "elem") return "kind:hud_element";
    if (id_low == "parms" || id_low == "dmg" || id_low == "hit") return "kind:damage_view";
    if (id_low == "peer") return "kind:peer";
    if (id_low == "hands") return "kind:hands";
    if (id_low == "trig") return "kind:trigger";
    if (id_low == "session") return "kittype:playablesession";
    return std::string();
}

std::string ci_infer_lua_receiver_type(const df_code_intel_ctx_t *ctx_opt,
                                       const std::string &buffer_text,
                                       size_t cursor_offset,
                                       const std::string &ident,
                                       std::string *out_req_module,
                                       char call_sep)
{
    if (out_req_module) out_req_module->clear();
    if (ident.empty()) return std::string();
    const GlobalSchema &gs = global_schema();
    std::string id_low = ci_lower(ident);

    size_t cap = std::min(cursor_offset, buffer_text.size());
    std::string prefix = buffer_text.substr(0, cap);

    /* ---- Tier 1A: Lexical scan for `require(...)`, `---@type`/`---@param`, and factory assignments ---- */
    /* Scan lines backwards from cursor for the closest binding of `ident` */
    std::vector<std::string> lines;
    {
        size_t p = 0;
        while (p <= prefix.size()) {
            size_t e = prefix.find('\n', p);
            std::string ln = prefix.substr(p, e == std::string::npos ? std::string::npos : e - p);
            if (!ln.empty() && ln.back() == '\r') ln.pop_back();
            lines.push_back(std::move(ln));
            if (e == std::string::npos) break;
            p = e + 1;
        }
    }

    for (int li = (int)lines.size() - 1; li >= 0; li--) {
        const std::string &ln = lines[(size_t)li];
        std::string t = ci_trim(ln);

        /* 1. LuaLS `---@param <ident> <Type>` */
        if (ci_starts_with(t, "---@param")) {
            std::string rest = ci_trim(t.substr(9));
            size_t sp = rest.find_first_of(" \t");
            if (sp != std::string::npos) {
                std::string pname = rest.substr(0, sp);
                if (!pname.empty() && pname.back() == '?') pname.pop_back();
                if (pname == ident) {
                    std::string ptype = ci_trim(rest.substr(sp + 1));
                    size_t sp2 = ptype.find_first_of(" \t");
                    if (sp2 != std::string::npos) ptype = ptype.substr(0, sp2);
                    std::string res = canonicalize_lua_type_token(gs, ptype);
                    if (!res.empty()) return res;
                }
            }
        }

        /* 2. Assignment `[local] <ident> = <rhs>` (plus preceding `---@type <Type>`) */
        size_t eq = t.find('=');
        if (eq != std::string::npos && eq > 0 && t[eq - 1] != '~' && t[eq - 1] != '=' &&
            t[eq - 1] != '<' && t[eq - 1] != '>' && (eq + 1 >= t.size() || t[eq + 1] != '=')) {
            std::string lhs = ci_trim(t.substr(0, eq));
            if (ci_starts_with(lhs, "local ") || ci_starts_with(lhs, "local\t")) {
                lhs = ci_trim(lhs.substr(6));
            }
            /* Multi-return `local s, err = playable.transform(...)` -> take first var if matching */
            size_t comma = lhs.find(',');
            std::string first_var = ci_trim(comma == std::string::npos ? lhs : lhs.substr(0, comma));
            if (first_var == ident) {
                if (li > 0) {
                    std::string prev = ci_trim(lines[(size_t)(li - 1)]);
                    if (ci_starts_with(prev, "---@type")) {
                        std::string ptype = ci_trim(prev.substr(8));
                        size_t sp2 = ptype.find_first_of(" \t");
                        if (sp2 != std::string::npos) ptype = ptype.substr(0, sp2);
                        std::string res = canonicalize_lua_type_token(gs, ptype);
                        if (!res.empty()) return res;
                    }
                }
                std::string rhs = ci_trim(t.substr(eq + 1));
                /* Check `require("...")` or `require '...'` */
                if (ci_starts_with(rhs, "require")) {
                    size_t q1 = rhs.find_first_of("\"'");
                    size_t q2 = (q1 != std::string::npos) ? rhs.find(rhs[q1], q1 + 1) : std::string::npos;
                    if (q1 != std::string::npos && q2 != std::string::npos && q2 > q1 + 1) {
                        std::string mod_req = ci_to_forward(rhs.substr(q1 + 1, q2 - q1 - 1));
                        if (ci_ends_with_ci(mod_req, ".lua")) mod_req = mod_req.substr(0, mod_req.size() - 4);
                        if (ci_starts_with_ci(mod_req, "scripts/lib/")) mod_req = mod_req.substr(12);
                        else if (ci_starts_with_ci(mod_req, "lib/")) { /* keep lib/foo too */ }
                        if (out_req_module) *out_req_module = mod_req;
                        std::string base_mod = mod_req;
                        size_t sl = base_mod.rfind('/');
                        if (sl != std::string::npos) base_mod = base_mod.substr(sl + 1);
                        if (gs.lua_kit_by_low.count(ci_lower(mod_req))) {
                            return "kit:" + gs.lua_kits[gs.lua_kit_by_low.at(ci_lower(mod_req))].name;
                        }
                        if (gs.lua_kit_by_low.count(ci_lower(base_mod))) {
                            return "kit:" + gs.lua_kits[gs.lua_kit_by_low.at(ci_lower(base_mod))].name;
                        }
                        if (ctx_opt) {
                            if (ctx_opt->lua_modules_by_req.count(ci_lower(mod_req))) {
                                return "modlua:" + ci_lower(mod_req);
                            }
                            if (ctx_opt->lua_modules_by_req.count(ci_lower(base_mod))) {
                                return "modlua:" + ci_lower(base_mod);
                            }
                        }
                    }
                }
                /* Check constructor/factory call `<callee>(...)` */
                size_t lp = rhs.find('(');
                if (lp != std::string::npos && lp > 0) {
                    std::string callee = ci_trim(rhs.substr(0, lp));
                    std::string callee_low = ci_lower(callee);
                    if (callee_low == "first" || callee_low == "by_name" || callee_low == "by_tag") {
                        std::string arg0 = rhs.substr(lp + 1);
                        if (arg0.find("\"player\"") != std::string::npos || arg0.find("'player'") != std::string::npos) {
                            return "kind:player";
                        }
                        return "kind:entity";
                    }
                    /* If callee uses a local kit alias `local pl = require("playable"); local s = pl.transform(...)` */
                    size_t sep = callee.find_first_of(".:");
                    if (sep != std::string::npos && callee.substr(0, sep) != ident) {
                        std::string sub_recv = callee.substr(0, sep);
                        std::string sub_mem = callee.substr(sep + 1);
                        std::string sub_t = ci_infer_lua_receiver_type(ctx_opt, prefix, prefix.size(), sub_recv, nullptr);
                        if (ci_starts_with(sub_t, "kit:")) {
                            callee_low = ci_lower(sub_t.substr(4) + "." + sub_mem);
                        } else if (ci_starts_with(sub_t, "kind:")) {
                            callee_low = ci_lower(sub_t.substr(5) + ":" + sub_mem);
                        }
                    }
                    auto cit = gs.lua_callable_by_expr_low.find(callee_low);
                    if (cit != gs.lua_callable_by_expr_low.end()) {
                        const std::string &ret_k = gs.lua_callables[cit->second].primary_return_kind;
                        if (!ret_k.empty()) {
                            std::string res = canonicalize_lua_type_token(gs, ret_k);
                            if (!res.empty()) return res;
                        }
                    }
                }
            }
        }

        /* 3. Enclosing `on.<hook>(..., function(p1, p2, p3)` parameter inference */
        size_t on_pos = t.find("on.");
        size_t fn_pos = t.find("function");
        if (on_pos != std::string::npos && fn_pos != std::string::npos && fn_pos > on_pos) {
            size_t hstart = on_pos + 3;
            size_t hend = hstart;
            while (hend < t.size() && (std::isalnum((unsigned char)t[hend]) || t[hend] == '_')) hend++;
            std::string hook_name = ci_lower(t.substr(hstart, hend - hstart));
            auto hit = gs.lua_hook_by_low.find(hook_name);
            if (hit != gs.lua_hook_by_low.end()) {
                size_t p_open = t.find('(', fn_pos + 8);
                size_t p_close = (p_open != std::string::npos) ? t.find(')', p_open + 1) : std::string::npos;
                if (p_open != std::string::npos && p_close != std::string::npos) {
                    auto plist = split_top_level(t.substr(p_open + 1, p_close - p_open - 1), ',');
                    const auto &hparams = gs.lua_callables[hit->second].hook_handler_params;
                    for (size_t pi = 0; pi < plist.size() && pi < hparams.size(); pi++) {
                        if (ci_trim(plist[pi]) == ident) {
                            std::string res = canonicalize_lua_type_token(gs, hparams[pi].type);
                            if (!res.empty()) return res;
                        }
                    }
                }
            }
        }
    }

    /* ---- Tier 2 & Tier 3: Colon Handle Receivers vs Dot Namespaces/Kits ---- */
    if (call_sep == ':') {
        std::string h = infer_idiomatic_lua_handle(id_low);
        if (!h.empty()) return h;
        auto kind_it = gs.lua_kind_by_low.find(id_low);
        if (kind_it != gs.lua_kind_by_low.end()) {
            return "kind:" + gs.lua_kinds[kind_it->second].name;
        }
        auto ns_it = gs.lua_ns_by_low.find(id_low);
        if (ns_it != gs.lua_ns_by_low.end() && gs.lua_namespaces[ns_it->second].call_sep == ":") {
            return "ns:" + gs.lua_namespaces[ns_it->second].name;
        }
    }

    /* Special dual-role `hud`: merges `ns:hud` AND `kit:hud` */
    if (id_low == "hud") return "dual:hud";
    if (gs.lua_ns_by_low.count(id_low)) {
        return "ns:" + gs.lua_namespaces[gs.lua_ns_by_low.at(id_low)].name;
    }
    if (gs.lua_kit_by_low.count(id_low)) {
        return "kit:" + gs.lua_kits[gs.lua_kit_by_low.at(id_low)].name;
    }

    return infer_idiomatic_lua_handle(id_low);
}

/* =========================================================================
 * Workspace Indexing & Lifecycle (df_code_intel_init / set_mod_dir / notify)
 * ========================================================================= */

static void index_lua_script_exports(const std::string &mod_dir, const std::string &rel_path,
                                     df_code_intel_ctx_t *ctx)
{
    std::string txt;
    if (!ci_read_file_text(ci_path_join(mod_dir, rel_path), txt)) return;

    ModLuaModule mod;
    mod.rel_path = rel_path;
    std::string req = ci_strip_ext(rel_path);
    if (ci_starts_with_ci(req, "scripts/")) req = req.substr(8);
    mod.req_key = ci_lower(req);

    /* Scan for `function M.foo(a, b)` or `function foo(a, b)` */
    size_t p = 0;
    int line_no = 1;
    while (p <= txt.size()) {
        size_t e = txt.find('\n', p);
        std::string ln = ci_trim(txt.substr(p, e == std::string::npos ? std::string::npos : e - p));
        if (ci_starts_with(ln, "function ") || ci_starts_with(ln, "local function ")) {
            bool is_loc = ci_starts_with(ln, "local ");
            std::string rest = ci_trim(ln.substr(is_loc ? 15 : 9));
            size_t lp = rest.find('(');
            size_t rp = (lp != std::string::npos) ? rest.find(')', lp + 1) : std::string::npos;
            if (lp != std::string::npos && !is_loc) {
                std::string fn_head = ci_trim(rest.substr(0, lp));
                size_t sep = fn_head.find_first_of(".:");
                std::string fn_name = (sep != std::string::npos) ? fn_head.substr(sep + 1) : fn_head;
                if (!fn_name.empty()) {
                    ModLuaExport ex;
                    ex.name = fn_name;
                    ex.line = line_no;
                    if (rp != std::string::npos && rp > lp + 1) {
                        for (const auto &pa : split_top_level(rest.substr(lp + 1, rp - lp - 1), ',')) {
                            std::string pt = ci_trim(pa);
                            if (!pt.empty()) ex.params.push_back(pt);
                        }
                    }
                    ex.doc = "Workspace Lua function in " + rel_path + ":" + std::to_string(line_no);
                    mod.exports.push_back(std::move(ex));
                }
            }
        }
        if (e == std::string::npos) break;
        p = e + 1;
        line_no++;
    }

    ctx->lua_modules_by_req[mod.req_key] = mod;
    if (ci_starts_with(mod.req_key, "lib/")) {
        std::string short_k = mod.req_key.substr(4);
        if (!ctx->lua_modules_by_req.count(short_k)) {
            ctx->lua_modules_by_req[short_k] = mod;
        }
    }
}

static void index_sourcemap_file(const std::string &mod_dir, const std::string &rel_path,
                                 df_code_intel_ctx_t *ctx)
{
    std::string txt;
    if (!ci_read_file_text(ci_path_join(mod_dir, rel_path), txt)) return;
    char err[256] = {0};
    df_jval_t *root = df_json_parse(txt.c_str(), txt.size(), err, sizeof(err));
    if (!root) return;

    ModSourceMap sm;
    sm.sidecar_rel = ci_to_forward(df_json_str(root, "source", ""));
    sm.output_rel = ci_lower(ci_to_forward(df_json_str(root, "output", "")));
    sm.kind = df_json_str(root, "kind", "logic");
    if (sm.sidecar_rel.empty() && ci_ends_with_ci(rel_path, ".sourcemap.json")) {
        sm.sidecar_rel = rel_path.substr(0, rel_path.size() - 15) + ".json";
    }
    const df_jval_t *nodes = df_json_get(root, "nodes");
    if (nodes && nodes->type == DF_JSON_OBJECT) {
        for (size_t i = 0; i < nodes->count; i++) {
            const char *nid = nodes->pairs[i].key;
            const df_jval_t *nv = nodes->pairs[i].val;
            if (!nid || !nv) continue;
            int sl = (int)df_json_i64(nv, "start_line", 0);
            int el = (int)df_json_i64(nv, "end_line", sl);
            if (sl > 0) {
                sm.node_ranges[nid] = { sl, el };
                for (int l = sl; l <= el; l++) sm.line_to_node[l] = nid;
            }
        }
    }
    df_json_free(root);
    if (!sm.output_rel.empty() || !sm.node_ranges.empty()) {
        ctx->sourcemaps.push_back(std::move(sm));
    }
}

static void index_bmd6anim_frames(const std::string &mod_dir, const std::string &rel_path,
                                  df_code_intel_ctx_t *ctx)
{
    std::vector<uint8_t> bytes;
    if (!ci_read_file_bytes(ci_path_join(mod_dir, rel_path), bytes)) return;
    df_md6anim_info_t info;
    std::memset(&info, 0, sizeof(info));
    df_diag_list_t quiet;
    df_diag_list_init(&quiet);
    int ok = df_md6anim_inspect(bytes.data(), bytes.size(), &info, &quiet);
    df_diag_list_free(&quiet);
    if (ok && info.num_frames > 0) {
        std::string low = ci_lower(ci_to_forward(rel_path));
        ctx->anim_frames_by_key[low] = (int)info.num_frames;
        ctx->anim_frames_by_key[ci_strip_ext(low)] = (int)info.num_frames;
        size_t sl = low.rfind('/');
        std::string base = sl == std::string::npos ? low : low.substr(sl + 1);
        ctx->anim_frames_by_key[ci_strip_ext(base)] = (int)info.num_frames;
    }
}

static void add_logical_asset_aliases(const std::string &rel_fwd,
                                      std::vector<std::pair<std::string, std::string>> &out_assets)
{
    out_assets.push_back({ rel_fwd, rel_fwd });
    std::string ext = ci_file_ext_low(rel_fwd);
    if (ci_ends_with_ci(rel_fwd, ".md6.decl")) {
        std::string no_decl = rel_fwd.substr(0, rel_fwd.size() - 5);
        out_assets.push_back({ no_decl, rel_fwd });
        out_assets.push_back({ rel_fwd.substr(0, rel_fwd.size() - 9), rel_fwd });
    } else if (ci_is_decl_like_ext(ext)) {
        std::string stem_rel = ci_strip_ext(rel_fwd);
        out_assets.push_back({ stem_rel, rel_fwd });
        if (ci_starts_with_ci(stem_rel, "entities/")) {
            out_assets.push_back({ stem_rel.substr(9), rel_fwd });
        } else if (ci_starts_with_ci(stem_rel, "decls/")) {
            std::string rest = stem_rel.substr(6);
            size_t sl = rest.find('/');
            if (sl != std::string::npos) {
                out_assets.push_back({ rest.substr(sl + 1), rel_fwd });
            }
        }
    }
}

static void record_mod_lang_string(df_code_intel_ctx_t *ctx,
                                   const std::string &raw_key,
                                   const std::string &val,
                                   const std::string &rel_path,
                                   int line_no)
{
    if (!ctx || raw_key.empty()) return;
    std::string k = raw_key;
    if (!ci_starts_with_ci(k, "#str_")) k = "#str_" + k;
    std::string kl = ci_lower(k);
    auto it = ctx->mod_string_by_low.find(kl);
    if (it != ctx->mod_string_by_low.end()) {
        if (ci_ends_with_ci(rel_path, "english.lang") || ctx->mod_strings[it->second].value.empty()) {
            ctx->mod_strings[it->second].value = val;
            ctx->mod_strings[it->second].rel_path = rel_path;
            ctx->mod_strings[it->second].line = line_no;
        }
        return;
    }
    CiLangStringEntry e;
    e.key = k;
    e.value = val;
    e.rel_path = rel_path;
    e.line = line_no;
    size_t idx = ctx->mod_strings.size();
    ctx->mod_strings.push_back(std::move(e));
    ctx->mod_string_by_low[kl] = idx;
}

static void index_lang_file(const std::string &mod_dir, const std::string &rel_path,
                            df_code_intel_ctx_t *ctx)
{
    std::string txt;
    if (!ci_read_file_text(ci_path_join(mod_dir, rel_path), txt)) return;
    size_t i = 0, n = txt.size();
    int line_no = 1;
    auto skip_ws = [&]() {
        while (i < n) {
            char c = txt[i];
            if (c == '\n') { line_no++; i++; continue; }
            if (c == ' ' || c == '\t' || c == '\r' || c == '{' || c == '}') { i++; continue; }
            if (c == '/' && i + 1 < n && txt[i + 1] == '/') {
                while (i < n && txt[i] != '\n') i++;
                continue;
            }
            if (c == '/' && i + 1 < n && txt[i + 1] == '*') {
                i += 2;
                while (i + 1 < n && !(txt[i] == '*' && txt[i + 1] == '/')) {
                    if (txt[i] == '\n') line_no++;
                    i++;
                }
                i = (i + 2 <= n) ? (i + 2) : n;
                continue;
            }
            break;
        }
    };
    auto read_q = [&](std::string &out) -> bool {
        out.clear();
        if (i >= n || txt[i] != '"') return false;
        i++;
        while (i < n && txt[i] != '"') {
            if (txt[i] == '\n') line_no++;
            if (txt[i] == '\\' && i + 1 < n) {
                i++;
                char esc = txt[i++];
                if (esc == 'n') out.push_back('\n');
                else if (esc == 't') out.push_back('\t');
                else out.push_back(esc);
            } else {
                out.push_back(txt[i++]);
            }
        }
        if (i >= n || txt[i] != '"') return false;
        i++;
        return true;
    };
    while (i < n) {
        skip_ws();
        if (i >= n) break;
        int kline = line_no;
        std::string k, v;
        if (!read_q(k)) { i++; continue; }
        skip_ws();
        if (!read_q(v)) continue;
        record_mod_lang_string(ctx, k, v, rel_path, kline);
    }
}

static void index_mod_json_strings(const std::string &mod_dir, const std::string &rel_path,
                                   df_code_intel_ctx_t *ctx)
{
    std::string txt;
    if (!ci_read_file_text(ci_path_join(mod_dir, rel_path), txt)) return;
    char err[256] = {0};
    df_jval_t *root = df_json_parse(txt.c_str(), txt.size(), err, sizeof(err));
    if (!root) return;
    const df_jval_t *strs = df_json_get(root, "strings");
    if (strs && strs->type == DF_JSON_OBJECT) {
        for (size_t i = 0; i < strs->count; i++) {
            const char *k = strs->pairs[i].key;
            const df_jval_t *v = strs->pairs[i].val;
            if (k && k[0] && v && v->type == DF_JSON_STRING && v->sval) {
                record_mod_lang_string(ctx, k, v->sval, rel_path, 1);
            }
        }
    }
    df_json_free(root);
}

static void extract_decl_class_and_inherit_text(const std::string &txt,
                                                std::string &out_cls,
                                                std::string &out_inh,
                                                std::string *out_model = nullptr)
{
    out_cls.clear();
    out_inh.clear();
    if (out_model) out_model->clear();
    size_t cap = std::min<size_t>(txt.size(), 16384);
    size_t p = 0;
    std::string top_arch, standin, base_d;
    while (p < cap) {
        size_t nl = txt.find('\n', p);
        size_t e = (nl == std::string::npos || nl > cap) ? cap : nl;
        std::string ln = ci_trim(txt.substr(p, e - p));
        size_t cmt = ln.find("//");
        if (cmt != std::string::npos) ln = ci_trim(ln.substr(0, cmt));
        if (!ln.empty()) {
            auto pull_val = [&](size_t kl) -> std::string {
                std::string rest = ci_trim(ln.substr(kl));
                if (!rest.empty() && rest.front() == '=') rest = ci_trim(rest.substr(1));
                if (!rest.empty() && rest.front() == '"') {
                    size_t q2 = rest.find('"', 1);
                    return q2 != std::string::npos ? rest.substr(1, q2 - 1) : std::string();
                }
                size_t sp = rest.find_first_of(" \t;{");
                return sp == std::string::npos ? rest : rest.substr(0, sp);
            };
            if (top_arch.empty() && ci_starts_with_ci(ln, "type") && ln.size() > 4 && std::isspace((unsigned char)ln[4])) {
                top_arch = ci_lower(pull_val(4));
            } else if (out_cls.empty() && ci_starts_with_ci(ln, "class") && ln.size() > 5 &&
                       (std::isspace((unsigned char)ln[5]) || ln[5] == '=')) {
                out_cls = pull_val(5);
            } else if (out_inh.empty() && ci_starts_with_ci(ln, "inherit") && ln.size() > 7 &&
                       (std::isspace((unsigned char)ln[7]) || ln[7] == '=')) {
                out_inh = pull_val(7);
            } else if (standin.empty() && ci_starts_with_ci(ln, "standin") && ln.size() > 7 &&
                       (std::isspace((unsigned char)ln[7]) || ln[7] == '=')) {
                standin = pull_val(7);
            } else if (base_d.empty() && ci_starts_with_ci(ln, "base") && ln.size() > 4 &&
                       (std::isspace((unsigned char)ln[4]) || ln[4] == '=')) {
                base_d = pull_val(4);
            } else if (out_model && out_model->empty()) {
                for (const char *mk : { "model", "demon_model", "handsModelMD6", "thirdPersonMD6" }) {
                    size_t kl = std::strlen(mk);
                    if (ci_starts_with_ci(ln, mk) && ln.size() > kl &&
                        (std::isspace((unsigned char)ln[kl]) || ln[kl] == '=' || ln[kl] == '"')) {
                        std::string mv = pull_val(kl);
                        if (!mv.empty() && mv != "box" && mv != "octahedron" && mv != "dodecahedron" &&
                            mv != "cylinder" && mv != "cone" && mv != "bone") {
                            *out_model = mv;
                            break;
                        }
                    }
                }
            }
        }
        if (e >= cap) break;
        p = e + 1;
    }
    if (out_cls.empty() && !top_arch.empty()) {
        if (top_arch == "enemy") {
            out_cls = "idAI2";
            const CiEnemyStandinInfo *st = find_enemy_standin(standin);
            if (st) out_inh = st->inherit_def;
            else if (!standin.empty() && standin.find('/') != std::string::npos) out_inh = standin;
        } else {
            const CiArchetype *ar = find_archetype(top_arch);
            if (ar) {
                out_cls = ar->lowered_class;
                out_inh = !base_d.empty() ? base_d : ar->base_decl;
            }
        }
    } else if (out_inh.empty() && !base_d.empty()) {
        out_inh = base_d;
    }
}

static CiRenderParm parse_render_parm_decl_text(const std::string &parm_name, const std::string &txt)
{
    CiRenderParm rp;
    rp.name = parm_name;
    rp.kind = "Vec4";
    rp.def_val = "{ 0, 0, 0, 0 }";
    if (txt.find("PT_TEXTURE_2D") != std::string::npos || txt.find("image2d") != std::string::npos ||
        txt.find("_2d") != std::string::npos) {
        rp.kind = "Tex2D";
        rp.def_val = "textures/system/constant_color/white";
    } else if (txt.find("PT_TEXTURE_CUBE") != std::string::npos || txt.find("cubemap") != std::string::npos) {
        rp.kind = "TexCube";
        rp.def_val = "textures/system/constant_color/black";
    } else if (txt.find("PT_TEXTURE_3D") != std::string::npos || txt.find("image3d") != std::string::npos) {
        rp.kind = "Tex3D";
        rp.def_val = "textures/system/constant_color/black";
    } else if (txt.find("PT_PROGRAM") != std::string::npos) {
        rp.kind = "Prog";
        rp.def_val = "skinvmtr";
    }
    return rp;
}

static void index_decl_entity_inheritance(const std::string &mod_dir, const std::string &rel_path,
                                          df_code_intel_ctx_t *ctx)
{
    const CiDeclType *dt = resolve_decl_type_for_path(rel_path);
    if (dt && dt->key == "renderparm") {
        std::string txt;
        if (!ci_read_file_text(ci_path_join(mod_dir, rel_path), txt)) return;
        std::string stem = ci_strip_ext(ci_to_forward(rel_path));
        if (ci_starts_with_ci(stem, "generated/")) stem.erase(0, 10);
        if (ci_starts_with_ci(stem, "decls/renderparm/")) stem.erase(0, 17);
        if (!stem.empty()) {
            ctx->mod_render_parms[ci_lower(stem)] = parse_render_parm_decl_text(stem, txt);
        }
        return;
    }
    if (dt && dt->key != "entitydef") return;
    std::string txt;
    if (!ci_read_file_text(ci_path_join(mod_dir, rel_path), txt)) return;
    std::string cls, inh, mdl;
    extract_decl_class_and_inherit_text(txt, cls, inh, &mdl);
    if (cls.empty() && inh.empty() && mdl.empty()) return;

    std::string stem = ci_lower(ci_strip_ext(ci_to_forward(rel_path)));
    std::vector<std::string> keys = { stem, ci_lower(ci_to_forward(rel_path)) };
    if (ci_starts_with(stem, "entities/")) keys.push_back(stem.substr(9));
    else if (ci_starts_with(stem, "decls/entitydef/")) keys.push_back(stem.substr(16));
    else if (ci_starts_with(stem, "generated/decls/entitydef/")) keys.push_back(stem.substr(26));
    for (const std::string &k : keys) {
        if (!cls.empty()) ctx->mod_entity_class_by_id[k] = cls;
        if (!inh.empty()) ctx->mod_entity_inherit_by_id[k] = inh;
        if (!mdl.empty()) ctx->mod_entity_model_by_id[k] = mdl;
    }
}

bool ci_lookup_render_parm(const df_code_intel_ctx_t *ctx_opt,
                           const std::string &parm_name,
                           CiRenderParm &out_rp)
{
    out_rp = CiRenderParm();
    std::string clean = ci_trim(parm_name);
    if (clean.empty()) return false;
    std::string low = ci_lower(clean);

    if (ctx_opt) {
        auto mit = ctx_opt->mod_render_parms.find(low);
        if (mit != ctx_opt->mod_render_parms.end()) {
            out_rp = mit->second;
            return true;
        }
    }

    const GlobalSchema &gs = global_schema();
    auto git = gs.render_parm_by_low.find(low);
    if (git != gs.render_parm_by_low.end()) {
        out_rp = gs.render_parms[git->second];
        return true;
    }

    if (ctx_opt && ctx_opt->core && ctx_opt->core->initialized && ctx_opt->core->has_doom_install) {
        auto cit = ctx_opt->stock_render_parm_cache.find(low);
        if (cit != ctx_opt->stock_render_parm_cache.end()) {
            out_rp = cit->second;
            return true;
        }
        if (ctx_opt->stock_render_parm_miss.count(low)) return false;

        std::string req = "generated/decls/renderparm/" + low + ".decl";
        uint8_t *raw = nullptr;
        size_t rlen = 0;
        if (df_core_stock_read(ctx_opt->core, req.c_str(), &raw, &rlen) && raw && rlen > 0) {
            std::string stxt(reinterpret_cast<const char *>(raw), rlen);
            std::free(raw);
            CiRenderParm parsed = parse_render_parm_decl_text(clean, stxt);
            ctx_opt->stock_render_parm_cache[low] = parsed;
            out_rp = std::move(parsed);
            return true;
        }
        if (raw) std::free(raw);
        ctx_opt->stock_render_parm_miss.insert(low);
    }

    return false;
}

std::string ci_suggest_render_parm(const df_code_intel_ctx_t *ctx_opt,
                                   const std::string &bad_name,
                                   int max_dist)
{
    std::string clean = ci_trim(bad_name);
    if (clean.empty()) return "color2";
    const GlobalSchema &gs = global_schema();
    std::string best;
    int best_d = max_dist + 1;
    if (ctx_opt) {
        for (const auto &kv : ctx_opt->mod_render_parms) {
            int d = ci_levenshtein(clean, kv.second.name, max_dist);
            if (d < best_d) { best_d = d; best = kv.second.name; }
        }
    }
    for (const auto &rp : gs.render_parms) {
        int d = ci_levenshtein(clean, rp.name, max_dist);
        if (d < best_d) { best_d = d; best = rp.name; }
    }
    return best;
}

static void extract_decl_edit_list_info_text(const std::string &txt,
                                             const std::string &want_dot_path_low,
                                             bool &out_found_block,
                                             bool &out_had_reset_bang,
                                             int &out_num_declared,
                                             int &out_max_item_plus_one,
                                             std::string &out_parent_inherit)
{
    out_found_block = false;
    out_had_reset_bang = false;
    out_num_declared = -1;
    out_max_item_plus_one = 0;
    out_parent_inherit.clear();

    std::string cls_unused;
    extract_decl_class_and_inherit_text(txt, cls_unused, out_parent_inherit);

    struct MiniFrame {
        std::string key_low;
        std::string dot_path;
        bool in_edit = false;
        bool is_target = false;
    };
    std::vector<MiniFrame> stack;
    std::string cur_stmt;
    bool in_q = false;
    bool in_line_cmt = false;
    bool in_blk_cmt = false;

    auto split_stmt = [](const std::string &raw_st, std::string &out_key, std::string &out_rhs, bool &out_bang) {
        out_key.clear();
        out_rhs.clear();
        out_bang = false;
        std::string t = ci_trim(raw_st);
        if (t.empty()) return;
        size_t ke = 0;
        if (std::isalpha((unsigned char)t[0]) || t[0] == '_') {
            while (ke < t.size() && (std::isalnum((unsigned char)t[ke]) || t[ke] == '_' ||
                                     t[ke] == '[' || t[ke] == ']')) {
                ke++;
            }
            out_key = t.substr(0, ke);
        }
        std::string r = ci_trim(t.substr(ke));
        if (!r.empty() && r[0] == '=') r = ci_trim(r.substr(1));
        if (!r.empty() && r[0] == '!') {
            out_bang = true;
            r = ci_trim(r.substr(1));
        }
        out_rhs = r;
    };

    for (size_t i = 0; i < txt.size(); i++) {
        char c = txt[i];
        if (in_line_cmt) {
            if (c == '\n') in_line_cmt = false;
            continue;
        }
        if (in_blk_cmt) {
            if (c == '*' && i + 1 < txt.size() && txt[i + 1] == '/') { in_blk_cmt = false; i++; }
            continue;
        }
        if (in_q) {
            cur_stmt.push_back(c);
            if (c == '\\' && i + 1 < txt.size()) { cur_stmt.push_back(txt[++i]); continue; }
            if (c == '"' || c == '\n') in_q = false;
            continue;
        }
        if (c == '/' && i + 1 < txt.size() && txt[i + 1] == '/') { in_line_cmt = true; i++; continue; }
        if (c == '/' && i + 1 < txt.size() && txt[i + 1] == '*') { in_blk_cmt = true; i++; continue; }
        if (c == '"') { in_q = true; cur_stmt.push_back(c); continue; }

        if (c == '{') {
            std::string k, r;
            bool bang = false;
            split_stmt(cur_stmt, k, r, bang);
            cur_stmt.clear();

            std::string kl = ci_lower(k);
            if (!stack.empty() && stack.back().is_target && ci_starts_with(kl, "item[")) {
                size_t rb = kl.find(']', 5);
                if (rb != std::string::npos) {
                    int idx = std::atoi(kl.substr(5, rb - 5).c_str());
                    if (idx >= 0 && idx + 1 > out_max_item_plus_one) out_max_item_plus_one = idx + 1;
                }
            }

            MiniFrame mf;
            mf.key_low = kl;
            if (stack.empty()) {
                mf.in_edit = false;
            } else if (kl == "edit") {
                mf.in_edit = true;
                mf.dot_path.clear();
            } else {
                mf.in_edit = stack.back().in_edit || (stack.size() == 1 && !kl.empty());
                if (mf.in_edit && !kl.empty()) {
                    mf.dot_path = stack.back().dot_path.empty() ? kl : (stack.back().dot_path + "." + kl);
                } else {
                    mf.dot_path = stack.back().dot_path;
                }
            }
            if (mf.in_edit && mf.dot_path == want_dot_path_low) {
                mf.is_target = true;
                out_found_block = true;
                out_had_reset_bang = bang;
            }
            stack.push_back(std::move(mf));
        } else if (c == '}') {
            std::string k, r;
            bool bang = false;
            split_stmt(cur_stmt, k, r, bang);
            cur_stmt.clear();
            if (!stack.empty() && stack.back().is_target && !k.empty()) {
                std::string kl = ci_lower(k);
                if (kl == "num" && !r.empty()) {
                    out_num_declared = std::max(0, std::atoi(r.c_str()));
                } else if (ci_starts_with(kl, "item[")) {
                    size_t rb = kl.find(']', 5);
                    if (rb != std::string::npos) {
                        int idx = std::atoi(kl.substr(5, rb - 5).c_str());
                        if (idx >= 0 && idx + 1 > out_max_item_plus_one) out_max_item_plus_one = idx + 1;
                    }
                }
            }
            if (!stack.empty()) stack.pop_back();
        } else if (c == ';') {
            std::string k, r;
            bool bang = false;
            split_stmt(cur_stmt, k, r, bang);
            cur_stmt.clear();
            if (!stack.empty() && stack.back().is_target && !k.empty()) {
                std::string kl = ci_lower(k);
                if (kl == "num" && !r.empty()) {
                    out_num_declared = std::max(0, std::atoi(r.c_str()));
                } else if (ci_starts_with(kl, "item[")) {
                    size_t rb = kl.find(']', 5);
                    if (rb != std::string::npos) {
                        int idx = std::atoi(kl.substr(5, rb - 5).c_str());
                        if (idx >= 0 && idx + 1 > out_max_item_plus_one) out_max_item_plus_one = idx + 1;
                    }
                }
            }
        } else {
            cur_stmt.push_back(c);
        }
    }
}

int ci_resolve_inherited_list_base_num(const df_code_intel_ctx_t *ctx_opt,
                                       const std::string &decl_type_key,
                                       const std::string &inherit_path,
                                       const std::string &edit_dot_path_low,
                                       int depth)
{
    if (depth > 8 || inherit_path.empty() || edit_dot_path_low.empty()) return 0;
    const GlobalSchema &gs = global_schema();

    std::string dtype = decl_type_key.empty() ? "entitydef" : ci_lower(decl_type_key);
    std::string key = ci_lower(ci_to_forward(ci_trim(inherit_path)));
    if (const CiEnemyStandinInfo *st = find_enemy_standin(key)) {
        key = ci_lower(st->inherit_def);
    }
    if (ci_starts_with(key, "generated/")) key.erase(0, 10);
    std::string dpfx = "decls/" + dtype + "/";
    if (ci_starts_with(key, dpfx)) key.erase(0, dpfx.size());
    else if (dtype == "entitydef" && ci_starts_with(key, "entities/")) key.erase(0, 9);
    if (ci_ends_with_ci(key, ".decl") || ci_ends_with_ci(key, ".def")) key = ci_strip_ext(key);

    std::string cache_key = dtype + "|" + key + "|" + edit_dot_path_low;
    if (ctx_opt) {
        auto cit = ctx_opt->inherited_list_count_cache.find(cache_key);
        if (cit != ctx_opt->inherited_list_count_cache.end()) return cit->second;
    }

    std::string parent_txt;
    bool have_txt = false;

    /* 1. Probe workspace mod files */
    if (ctx_opt && !ctx_opt->mod_dir.empty()) {
        std::vector<std::string> cands = {
            key + ".decl",
            key + ".def",
            "decls/" + dtype + "/" + key + ".decl",
            "generated/decls/" + dtype + "/" + key + ".decl"
        };
        if (dtype == "entitydef") {
            cands.push_back("entities/" + key + ".decl");
            cands.push_back("entities/" + key + ".def");
        } else if (dtype == "weapon") {
            cands.push_back("weapons/" + key + ".decl");
        }
        for (const std::string &c : cands) {
            auto fit = ctx_opt->mod_file_by_low.find(c);
            if (fit != ctx_opt->mod_file_by_low.end()) {
                if (ci_read_file_text(ci_path_join(ctx_opt->mod_dir, fit->second), parent_txt)) {
                    have_txt = true;
                    break;
                }
            }
        }
    }

    /* 2. Probe mounted stock DOOM 2016 archives */
    if (!have_txt && ctx_opt && ctx_opt->core && ctx_opt->core->initialized && ctx_opt->core->has_doom_install) {
        std::string req = "generated/decls/" + dtype + "/" + key + ".decl";
        uint8_t *raw = nullptr;
        size_t rlen = 0;
        if (df_core_stock_read(ctx_opt->core, req.c_str(), &raw, &rlen) && raw && rlen > 0) {
            parent_txt.assign(reinterpret_cast<const char *>(raw), rlen);
            have_txt = true;
        }
        if (raw) std::free(raw);
    }

    int result = 0;
    if (have_txt) {
        bool found_blk = false;
        bool had_bang = false;
        int num_decl = -1;
        int max_item_p1 = 0;
        std::string parent_inh;
        extract_decl_edit_list_info_text(parent_txt, edit_dot_path_low,
                                         found_blk, had_bang, num_decl, max_item_p1, parent_inh);
        int anc_num = 0;
        if (!(found_blk && had_bang) && !parent_inh.empty() && ci_lower(parent_inh) != key) {
            anc_num = ci_resolve_inherited_list_base_num(ctx_opt, dtype, parent_inh, edit_dot_path_low, depth + 1);
        }
        if (found_blk && num_decl >= 0) {
            result = num_decl;
        } else if (found_blk && max_item_p1 > anc_num) {
            result = max_item_p1;
        } else {
            result = anc_num;
        }
    } else {
        auto bit = gs.stock_base_list_counts.find(cache_key);
        if (bit != gs.stock_base_list_counts.end()) result = bit->second;
    }

    if (ctx_opt) {
        ctx_opt->inherited_list_count_cache[cache_key] = result;
    }
    return result;
}

std::string ci_resolve_inherited_entity_model(const df_code_intel_ctx_t *ctx_opt,
                                              const std::string &inherit_path,
                                              int depth)
{
    if (depth > 8 || inherit_path.empty()) return std::string();
    std::string key = ci_lower(ci_to_forward(ci_trim(inherit_path)));
    if (const CiEnemyStandinInfo *st = find_enemy_standin(key)) {
        key = ci_lower(st->inherit_def);
    }
    if (ci_starts_with(key, "generated/")) key.erase(0, 10);
    if (ci_starts_with(key, "decls/entitydef/")) key.erase(0, 16);
    if (ci_starts_with(key, "entities/")) key.erase(0, 9);
    if (ci_ends_with_ci(key, ".decl") || ci_ends_with_ci(key, ".def")) key = ci_strip_ext(key);

    if (ctx_opt) {
        auto mit = ctx_opt->mod_entity_model_by_id.find(key);
        if (mit != ctx_opt->mod_entity_model_by_id.end() && !mit->second.empty()) {
            return mit->second;
        }
        auto iit = ctx_opt->mod_entity_inherit_by_id.find(key);
        if (iit != ctx_opt->mod_entity_inherit_by_id.end() && ci_lower(iit->second) != key) {
            std::string sub = ci_resolve_inherited_entity_model(ctx_opt, iit->second, depth + 1);
            if (!sub.empty()) return sub;
        }
    }

    if (ctx_opt && ctx_opt->core && ctx_opt->core->initialized && ctx_opt->core->has_doom_install) {
        std::string req = "generated/decls/entitydef/" + key + ".decl";
        uint8_t *raw = nullptr;
        size_t rlen = 0;
        if (df_core_stock_read(ctx_opt->core, req.c_str(), &raw, &rlen) && raw && rlen > 0) {
            std::string stxt(reinterpret_cast<const char *>(raw), rlen);
            std::free(raw);
            std::string cls, inh, mdl;
            extract_decl_class_and_inherit_text(stxt, cls, inh, &mdl);
            if (!mdl.empty()) return mdl;
            if (!inh.empty() && ci_lower(inh) != key) {
                return ci_resolve_inherited_entity_model(ctx_opt, inh, depth + 1);
            }
        } else if (raw) {
            std::free(raw);
        }
    }

    if (key == "snapmaps/volume/blocking" || key == "snapmaps/volume/blocking_player" ||
        key == "snapmaps/volume/blocking_ai" || key == "snapmaps/volume/blocking_all") {
        return "models/mapobjects/snapmaps/box_trigger.lwo";
    }
    return std::string();
}

int ci_resolve_inherited_entity_struct(const df_code_intel_ctx_t *ctx_opt,
                                       const std::string &inherit_path,
                                       int depth)
{
    if (depth > 8 || inherit_path.empty()) return -1;
    const GlobalSchema &gs = global_schema();
    std::string key = ci_lower(ci_to_forward(ci_trim(inherit_path)));
    if (ci_starts_with(key, "generated/")) key.erase(0, 10);
    if (ci_starts_with(key, "decls/entitydef/")) key.erase(0, 16);
    if (ci_ends_with_ci(key, ".decl") || ci_ends_with_ci(key, ".def")) key = ci_strip_ext(key);

    auto struct_for_cls = [&](const std::string &cls) -> int {
        if (cls.empty()) return -1;
        auto it = gs.struct_by_lower.find(ci_lower(cls));
        return it != gs.struct_by_lower.end() ? it->second : -1;
    };

    /* 1. Check standin short-name ("imp", "hellknight", ...) */
    if (const CiEnemyStandinInfo *st = find_enemy_standin(key)) {
        int sid = struct_for_cls("idAI2");
        if (sid >= 0) return sid;
        key = ci_lower(st->inherit_def);
    }

    /* 2. Check mod workspace entityDefs */
    if (ctx_opt) {
        auto cit = ctx_opt->mod_entity_class_by_id.find(key);
        if (cit != ctx_opt->mod_entity_class_by_id.end()) {
            int sid = struct_for_cls(cit->second);
            if (sid >= 0) return sid;
        }
        auto iit = ctx_opt->mod_entity_inherit_by_id.find(key);
        if (iit != ctx_opt->mod_entity_inherit_by_id.end() && ci_lower(iit->second) != key) {
            int sid = ci_resolve_inherited_entity_struct(ctx_opt, iit->second, depth + 1);
            if (sid >= 0) return sid;
        }
    }

    /* 3. Check mounted stock DOOM 2016 archives if available */
    if (ctx_opt && ctx_opt->core && ctx_opt->core->initialized && ctx_opt->core->has_doom_install) {
        std::string req = "generated/decls/entitydef/" + key + ".decl";
        uint8_t *raw = nullptr;
        size_t rlen = 0;
        if (df_core_stock_read(ctx_opt->core, req.c_str(), &raw, &rlen) && raw && rlen > 0) {
            std::string stxt(reinterpret_cast<const char *>(raw), rlen);
            std::free(raw);
            std::string cls, inh;
            extract_decl_class_and_inherit_text(stxt, cls, inh);
            int sid = struct_for_cls(cls);
            if (sid >= 0) return sid;
            if (!inh.empty() && ci_lower(inh) != key) {
                sid = ci_resolve_inherited_entity_struct(ctx_opt, inh, depth + 1);
                if (sid >= 0) return sid;
            }
        } else if (raw) {
            std::free(raw);
        }
    }

    /* 4. Built-in DOOM 2016 stock entityDef prefix -> C++ RTTI class heuristics */
    if (ci_starts_with(key, "ai/") || ci_starts_with(key, "snapmaps/ai/")) {
        int sid = struct_for_cls("idAI2");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "weapon/") || ci_starts_with(key, "weapons/")) {
        int sid = struct_for_cls("idWeapon");
        if (sid >= 0) return sid;
        sid = struct_for_cls("idSnapMapGameEntity_Spawner");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "snapmaps/light/")) {
        int sid = struct_for_cls("idSnapMapGameEntity_Light");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "light/")) {
        int sid = struct_for_cls("idLight");
        if (sid >= 0) return sid;
    }
    if (key == "func/fx" || ci_starts_with(key, "func/fx/") || ci_starts_with(key, "zion/ai/spawnfx/")) {
        int sid = struct_for_cls("idEntityFx");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "snapmaps/triggers/")) {
        int sid = struct_for_cls("idVolume_Trigger_Editable");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "trigger/")) {
        int sid = struct_for_cls("idTrigger");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "snapmaps/volume/") || ci_starts_with(key, "volume/")) {
        int sid = struct_for_cls("idVolume_Blocking");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "snapmaps/doors/") || ci_starts_with(key, "door/")) {
        int sid = struct_for_cls("idInteractable_Obstacle_SnapDoor");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "snapmaps/hazards/")) {
        int sid = struct_for_cls("idVolume_ToggleableDamageOverTime");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "snapmaps/pickups/")) {
        int sid = struct_for_cls("idSnapMapGameEntity_Spawner");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "snapmaps/logic/")) {
        int sid = struct_for_cls("idSnapMapLogic_Relay");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "snapmaps/message/codex")) {
        int sid = struct_for_cls("idSnapMapGameEntity_CodexMessage");
        if (sid >= 0) return sid;
    }
    if (ci_starts_with(key, "prop/") || ci_starts_with(key, "snapmaps/props/")) {
        int sid = struct_for_cls("idProp_Coop");
        if (sid >= 0) return sid;
    }
    return -1;
}

bool ci_is_known_stock_or_mod_asset(const df_code_intel_ctx_t *ctx_opt,
                                    const std::string &asset_ref,
                                    std::string *out_nearest_mod)
{
    if (out_nearest_mod) out_nearest_mod->clear();
    std::string ref = ci_to_forward(ci_trim(asset_ref));
    if (ref.empty()) return true;
    if (ci_starts_with_ci(ref, "native:")) return true;
    if (ref == "player" || ref == "*" || ref == "world" || ref == "self") return true;

    std::string low = ci_lower(ref);
    const GlobalSchema &gs = global_schema();

    /* 1. Check active mod files & logical asset aliases */
    int best_dist = 4;
    std::string best_cand;
    if (ctx_opt) {
        if (ctx_opt->mod_file_by_low.count(low)) return true;
        for (const auto &kv : ctx_opt->mod_logical_assets) {
            std::string al = ci_lower(kv.first);
            if (al == low) return true;
            int d = ci_levenshtein(low, al, 3);
            if (d < best_dist) {
                best_dist = d;
                best_cand = kv.first;
            }
        }
    }
    if (out_nearest_mod && best_dist <= 3) {
        *out_nearest_mod = best_cand;
    }

    /* 2. Check built-in stock anchor table */
    if (gs.builtin_stock_by_low.count(low)) return true;
    if (find_enemy_standin(low) != nullptr) return true;

    /* 3. If a live DOOM 2016 archive is mounted, check df_core_stock_exists across common prefixes */
    if (ctx_opt && ctx_opt->core && ctx_opt->core->initialized && ctx_opt->core->has_doom_install) {
        std::vector<std::string> probes = {
            ref,
            "generated/" + ref,
            "generated/decls/entitydef/" + ref + ".decl",
            "generated/decls/fx/" + ref + ".decl",
            "generated/decls/env/" + ref + ".decl",
            "generated/decls/sound/" + ref + ".decl",
            "generated/decls/weapon/" + ref + ".decl",
            "generated/decls/projectile/" + ref + ".decl",
            "generated/decls/damage/" + ref + ".decl",
            "generated/decls/statuseffect/" + ref + ".decl",
            "generated/decls/material2/" + ref + ".decl"
        };
        for (const std::string &pr : probes) {
            if (df_core_stock_exists(ctx_opt->core, pr.c_str())) return true;
        }
    } else {
        /* Offline / CI mode without 70 GB Steam archive: recognize canonical stock DOOM 2016 prefixes
         * unless the path closely typos an existing mod-local asset (best_dist <= 2). */
        if (best_dist > 2) {
            static const char *const k_stock_prefixes[] = {
                "ai/", "weapon/", "prop/", "snapmaps/", "throwable/", "func/", "zion/",
                "light/", "trigger/", "volume/", "door/", "info/", "target/", "env/",
                "fx/", "effects/", "damage/", "projectile/", "statuseffect/", "perks/",
                "lootdrop/", "wounds/", "outlines/", "behaviors/", "threat/",
                "textures/", "materials/", "models/", "md6/", "meshes/props/hell/",
                "sounds/", "play_", "stop_", "generated/", "cooked/", "decls/", "maps/", "video/"
            };
            for (const char *pfx : k_stock_prefixes) {
                if (ci_starts_with(low, pfx)) return true;
            }
        }
    }

    return false;
}

static void scan_mod_tree_rec(const std::string &root_dir, const std::string &abs_dir,
                              const std::string &rel_prefix, int depth,
                              df_code_intel_ctx_t *ctx)
{
    if (depth > 20) return;
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(ci_path_join(abs_dir, "*").c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        std::string name = fd.cFileName;
        if (name == "." || name == "..") continue;
        if (_stricmp(name.c_str(), ".git") == 0 || _stricmp(name.c_str(), ".build") == 0 ||
            _stricmp(name.c_str(), "__pycache__") == 0) {
            continue;
        }
        std::string child_abs = ci_path_join(abs_dir, name);
        std::string child_rel = rel_prefix.empty() ? name : (rel_prefix + "/" + name);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            scan_mod_tree_rec(root_dir, child_abs, child_rel, depth + 1, ctx);
        } else {
            if (ci_starts_with_ci(child_rel, ".studio/")) {
                if (ci_ends_with_ci(child_rel, ".sourcemap.json")) {
                    index_sourcemap_file(root_dir, child_rel, ctx);
                }
                continue;
            }
            ctx->mod_files.push_back(child_rel);
            ctx->mod_file_by_low[ci_lower(child_rel)] = child_rel;
            add_logical_asset_aliases(child_rel, ctx->mod_logical_assets);
            if (ci_ends_with_ci(child_rel, ".lua")) {
                index_lua_script_exports(root_dir, child_rel, ctx);
            } else if (ci_ends_with_ci(child_rel, ".bmd6anim")) {
                index_bmd6anim_frames(root_dir, child_rel, ctx);
            } else if (ci_ends_with_ci(child_rel, ".lang")) {
                index_lang_file(root_dir, child_rel, ctx);
            } else if (_stricmp(child_rel.c_str(), "mod.json") == 0) {
                index_mod_json_strings(root_dir, child_rel, ctx);
            } else if (ci_is_decl_like_ext(ci_file_ext_low(child_rel))) {
                index_decl_entity_inheritance(root_dir, child_rel, ctx);
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static void rebuild_mod_workspace_locked(df_code_intel_ctx_t *ctx)
{
    ctx->mod_files.clear();
    ctx->mod_file_by_low.clear();
    ctx->mod_logical_assets.clear();
    ctx->lua_modules_by_req.clear();
    ctx->sourcemaps.clear();
    ctx->rig_cache.clear();
    ctx->anim_frames_by_key.clear();
    ctx->mod_strings.clear();
    ctx->mod_string_by_low.clear();
    ctx->mod_entity_class_by_id.clear();
    ctx->mod_entity_inherit_by_id.clear();
    ctx->mod_entity_model_by_id.clear();
    ctx->mod_render_parms.clear();
    ctx->inherited_list_count_cache.clear();

    if (ctx->mod_dir.empty() || !df_cli_dir_exists(ctx->mod_dir.c_str())) return;
    scan_mod_tree_rec(ctx->mod_dir, ctx->mod_dir, std::string(), 0, ctx);
    std::sort(ctx->mod_files.begin(), ctx->mod_files.end());
}

void ci_collect_stock_paths_locked(const df_code_intel_ctx_t *ctx,
                                   const std::string &ns_prefix,
                                   std::vector<std::string> &out_paths)
{
    out_paths.clear();
    const GlobalSchema &gs = global_schema();
    std::string pfx = ci_lower(ci_to_forward(ns_prefix));

    if (ctx) {
        auto it = ctx->stock_prefix_cache.find(pfx);
        if (it != ctx->stock_prefix_cache.end()) {
            out_paths = it->second;
            return;
        }
    }

    std::unordered_set<std::string> seen;
    for (const std::string &bp : gs.builtin_stock_paths) {
        if (pfx.empty() || ci_starts_with_ci(bp, pfx) ||
            (pfx == "decls/weapon/" && ci_starts_with_ci(bp, "weapon/")) ||
            (pfx == "entities/" && (ci_starts_with_ci(bp, "prop/") || ci_starts_with_ci(bp, "ai/") || ci_starts_with_ci(bp, "snapmaps/"))) ||
            (pfx == "materials/" && ci_starts_with_ci(bp, "textures/"))) {
            if (seen.insert(ci_lower(bp)).second) out_paths.push_back(bp);
        }
    }

    if (ctx && ctx->core && ctx->core->initialized && ctx->core->has_doom_install && !pfx.empty()) {
        df_stock_list_t sl;
        std::memset(&sl, 0, sizeof(sl));
        std::string query_pfx = pfx;
        if (ci_starts_with(query_pfx, "decls/")) query_pfx = "generated/" + query_pfx;
        if (df_core_stock_list(ctx->core, query_pfx.c_str(), &sl)) {
            size_t limit = std::min<size_t>(sl.count, 512);
            for (size_t i = 0; i < limit; i++) {
                if (!sl.paths[i]) continue;
                std::string sp = ci_to_forward(sl.paths[i]);
                if (ci_starts_with_ci(sp, "generated/")) sp.erase(0, 10);
                if (seen.insert(ci_lower(sp)).second) out_paths.push_back(sp);
            }
        }
        df_stock_list_free(&sl);
    }

    if (ctx) {
        ctx->stock_prefix_cache[pfx] = out_paths;
    }
}

} /* namespace dfci */

/* =========================================================================
 * Public C Lifecycle API
 * ========================================================================= */

extern "C" int df_code_intel_init(df_code_intel_ctx_t **out_ctx, df_core_ctx_t *core_opt, df_diag_list_t *diags)
{
    (void)diags;
    if (!out_ctx) return 0;
    /* Warm the immutable process-wide schema singleton once */
    (void)dfci::global_schema();
    df_code_intel_ctx_t *ctx = new (std::nothrow) df_code_intel_ctx_t();
    if (!ctx) {
        *out_ctx = nullptr;
        return 0;
    }
    ctx->core = core_opt;
    *out_ctx = ctx;
    return 1;
}

extern "C" void df_code_intel_shutdown(df_code_intel_ctx_t *ctx)
{
    delete ctx;
}

extern "C" int df_code_intel_set_mod_dir(df_code_intel_ctx_t *ctx, const char *mod_dir, df_diag_list_t *diags)
{
    (void)diags;
    if (!ctx) return 0;
    std::unique_lock<std::shared_mutex> lk(ctx->mu);
    ctx->mod_dir = mod_dir ? dfci::ci_to_backslash(mod_dir) : std::string();
    dfci::rebuild_mod_workspace_locked(ctx);
    return 1;
}

extern "C" int df_code_intel_notify_file_changed(df_code_intel_ctx_t *ctx, const char *rel_path)
{
    if (!ctx) return 0;
    std::unique_lock<std::shared_mutex> lk(ctx->mu);
    if (!rel_path || !rel_path[0]) {
        dfci::rebuild_mod_workspace_locked(ctx);
        return 1;
    }
    std::string rel = dfci::ci_to_forward(rel_path);
    std::string low = dfci::ci_lower(rel);
    ctx->rig_cache.erase(low);
    if (!ctx->mod_dir.empty()) {
        std::string full = dfci::ci_path_join(ctx->mod_dir, rel);
        if (df_cli_file_exists(full.c_str())) {
            if (!ctx->mod_file_by_low.count(low)) {
                ctx->mod_files.push_back(rel);
                std::sort(ctx->mod_files.begin(), ctx->mod_files.end());
                ctx->mod_file_by_low[low] = rel;
                dfci::add_logical_asset_aliases(rel, ctx->mod_logical_assets);
            }
            if (dfci::ci_ends_with_ci(rel, ".lua")) {
                dfci::index_lua_script_exports(ctx->mod_dir, rel, ctx);
            } else if (dfci::ci_ends_with_ci(rel, ".bmd6anim")) {
                dfci::index_bmd6anim_frames(ctx->mod_dir, rel, ctx);
            } else if (dfci::ci_ends_with_ci(rel, ".lang") || _stricmp(rel.c_str(), "mod.json") == 0) {
                dfci::rebuild_mod_workspace_locked(ctx);
            } else if (dfci::ci_is_decl_like_ext(dfci::ci_file_ext_low(rel))) {
                ctx->inherited_list_count_cache.clear();
                dfci::index_decl_entity_inheritance(ctx->mod_dir, rel, ctx);
            } else if (dfci::ci_ends_with_ci(rel, ".sourcemap.json")) {
                ctx->sourcemaps.clear();
                dfci::rebuild_mod_workspace_locked(ctx);
            }
        } else {
            dfci::rebuild_mod_workspace_locked(ctx);
        }
    }
    return 1;
}
