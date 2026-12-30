/* code_intel_complete.cpp -- Fast (< 1.2 ms) schema-driven bootstrap metadata,
 * context-sensitive autocomplete (.decl 263 types + 12 custom lexers + 46 archetypes +
 * live [MOD]/[STOCK] assets + .md6 rig joints/tags/submeshes/clips; .lua ~860 engine
 * APIs + 27 handle kinds + 18 SDK kits with 3-tier receiver inference; .map FGD; .json),
 * parameter signature help, and hover documentation.
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "code_intel_internal.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace dfci {

/* =========================================================================
 * Fast Buffer Cursor & Context Scanner (O(1) bounded window on 15,000+ lines)
 * ========================================================================= */

struct CursorPos {
    size_t offset = 0;          /* byte offset in buffer_text */
    size_t line_start = 0;      /* byte offset of current line start */
    size_t line_end = 0;        /* byte offset of current line end (\r or \n or EOF) */
    int line_1based = 1;
    int col_1based = 1;
    std::string line_prefix;    /* text on current line before cursor */
    std::string full_line;      /* entire current line */
};

static CursorPos locate_cursor(const char *buffer_text, int line_1based, int col_1based)
{
    CursorPos cp;
    if (!buffer_text) return cp;
    size_t len = std::strlen(buffer_text);
    if (line_1based < 1) line_1based = 1;
    if (col_1based < 1) col_1based = 1;
    cp.line_1based = line_1based;
    cp.col_1based = col_1based;

    size_t pos = 0;
    int cur_line = 1;
    while (cur_line < line_1based && pos < len) {
        const char *nl = static_cast<const char *>(std::memchr(buffer_text + pos, '\n', len - pos));
        if (!nl) {
            pos = len;
            break;
        }
        pos = (size_t)(nl - buffer_text) + 1;
        cur_line++;
    }
    cp.line_start = pos;
    const char *nl = (pos < len) ? static_cast<const char *>(std::memchr(buffer_text + pos, '\n', len - pos)) : nullptr;
    size_t raw_end = nl ? (size_t)(nl - buffer_text) : len;
    if (raw_end > cp.line_start && buffer_text[raw_end - 1] == '\r') raw_end--;
    cp.line_end = raw_end;

    size_t line_len = cp.line_end - cp.line_start;
    size_t col_off = (size_t)(col_1based - 1);
    if (col_off > line_len) col_off = line_len;
    cp.offset = cp.line_start + col_off;
    cp.line_prefix.assign(buffer_text + cp.line_start, col_off);
    cp.full_line.assign(buffer_text + cp.line_start, line_len);
    return cp;
}

static bool is_ident_ch(char c)
{
    unsigned char u = (unsigned char)c;
    return std::isalnum(u) || u == '_' || u == '-';
}

static bool is_lua_ident_ch(char c)
{
    unsigned char u = (unsigned char)c;
    return std::isalnum(u) || u == '_';
}

/* Build a compact context slice combining top 4 KB header + 32 KB before cursor so
 * top-level `type <arch>`, `class = "..."`, and `local k = require(...)` remain visible
 * in < 0.1 ms even on line 15,000 of a 15,000-line buffer. */
static std::string make_bounded_prefix_slice(const char *buf, size_t cursor_offset)
{
    if (!buf || cursor_offset == 0) return std::string();
    constexpr size_t kHeadBytes = 4096;
    constexpr size_t kTailBytes = 32768;
    if (cursor_offset <= kHeadBytes + kTailBytes) {
        return std::string(buf, cursor_offset);
    }
    size_t head_end = kHeadBytes;
    while (head_end < cursor_offset && buf[head_end] != '\n') head_end++;
    size_t tail_start = cursor_offset - kTailBytes;
    while (tail_start < cursor_offset && buf[tail_start] != '\n') tail_start++;
    std::string out;
    out.reserve(head_end + (cursor_offset - tail_start) + 2);
    out.append(buf, head_end);
    out.push_back('\n');
    out.append(buf + tail_start, cursor_offset - tail_start);
    return out;
}

/* ---------------- Completion Candidate Ranking & Serialization ---------------- */

struct CompItem {
    std::string label;
    std::string insert_text;
    std::string kind;
    std::string detail;
    std::string doc;
    std::string realm;
    std::string badge;
    std::string tone;
    bool deprecated = false;
    int score = 0;
};

static void push_candidate(std::vector<CompItem> &items,
                           std::unordered_set<std::string> &seen,
                           const std::string &query,
                           const std::string &label,
                           const std::string &insert_text,
                           const std::string &kind,
                           const std::string &detail,
                           const std::string &doc,
                           const std::string &realm,
                           const std::string &badge,
                           const std::string &tone,
                           int priority_boost = 0,
                           bool deprecated = false)
{
    if (label.empty()) return;
    int sc = ci_fuzzy_score(label, query);
    if (sc < 0) return;
    std::string dedup_key = kind + "|" + ci_lower(label);
    if (!seen.insert(dedup_key).second) return;
    CompItem it;
    it.label = label;
    it.insert_text = insert_text.empty() ? label : insert_text;
    it.kind = kind;
    it.detail = detail;
    it.doc = doc;
    it.realm = realm;
    it.badge = badge;
    it.tone = tone;
    it.deprecated = deprecated;
    it.score = sc + priority_boost;
    items.push_back(std::move(it));
}

static char *serialize_completions(const std::string &prefix, int start_col_1based, int end_col_1based,
                                   std::vector<CompItem> &items, int max_items)
{
    if (max_items <= 0) max_items = 40;
    if (max_items > 500) max_items = 500;

    std::sort(items.begin(), items.end(), [](const CompItem &a, const CompItem &b) {
        if (a.score != b.score) return a.score > b.score;
        return a.label < b.label;
    });
    if ((int)items.size() > max_items) items.resize((size_t)max_items);

    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_raw(&b, "{\"ok\":true,\"prefix\":");
    df_jbuf_str(&b, prefix.c_str());
    df_jbuf_printf(&b, ",\"replaceCols\":[%d,%d],\"items\":[", start_col_1based, end_col_1based);
    for (size_t i = 0; i < items.size(); i++) {
        const CompItem &it = items[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"label\":"); df_jbuf_str(&b, it.label.c_str());
        df_jbuf_raw(&b, ",\"insertText\":"); df_jbuf_str(&b, it.insert_text.c_str());
        df_jbuf_raw(&b, ",\"kind\":"); df_jbuf_str(&b, it.kind.c_str());
        df_jbuf_raw(&b, ",\"detail\":"); df_jbuf_str(&b, it.detail.c_str());
        df_jbuf_raw(&b, ",\"doc\":"); df_jbuf_str(&b, it.doc.c_str());
        df_jbuf_raw(&b, ",\"realm\":"); df_jbuf_str(&b, it.realm.c_str());
        df_jbuf_raw(&b, ",\"badge\":"); df_jbuf_str(&b, it.badge.c_str());
        df_jbuf_raw(&b, ",\"tone\":"); df_jbuf_str(&b, it.tone.c_str());
        df_jbuf_raw(&b, ",\"deprecated\":"); df_jbuf_bool(&b, it.deprecated ? 1 : 0);
        df_jbuf_raw(&b, "}");
    }
    df_jbuf_raw(&b, "]}");
    return b.p ? b.p : ci_strdup("{\"ok\":true,\"prefix\":\"\",\"replaceCols\":[1,1],\"items\":[]}");
}

/* =========================================================================
 * .decl Context Parser & Schema Resolver
 * ========================================================================= */

struct DeclContext {
    std::string top_archetype;              /* e.g. "playable_demon", "weapon", "layered", "" */
    std::string entity_class;               /* e.g. "idAI2", "idProp_Coop" from `class = "..."` */
    std::string inherit_decl;               /* e.g. "ai/demon/imp_coop" from `inherit = "..."` */
    std::string standin_key;                /* e.g. "hellknight" from `standin ...` */
    std::string base_decl;                  /* e.g. "snapmaps/props/..." from `base ...` */
    std::string referenced_rig;             /* model / mesh / skeleton path found in buffer */
    std::vector<std::string> block_stack;   /* enclosing block headers from root to inner */
    bool in_quote = false;
    size_t quote_open_col0 = 0;
    std::string lhs_key;                    /* key on current line before `=` or whitespace/quote */
    bool after_equals_or_key = false;
    std::string token_prefix;
    int replace_start_col1 = 1;
};

static std::string pull_decl_line_scalar(const std::string &ln, size_t kl)
{
    std::string rest = ci_trim(ln.substr(kl));
    if (!rest.empty() && rest.front() == '=') rest = ci_trim(rest.substr(1));
    if (!rest.empty() && rest.front() == '"') {
        size_t q2 = rest.find('"', 1);
        return q2 != std::string::npos ? rest.substr(1, q2 - 1) : std::string();
    }
    size_t sp = rest.find_first_of(" \t;{");
    return sp == std::string::npos ? rest : rest.substr(0, sp);
}

static void scan_decl_header_metadata(const char *buf, size_t len, DeclContext &dc)
{
    /* Fast scan of top 32 KB for `type <arch>`, `class`, `inherit`, `standin`, `base`, and `model/mesh/skeleton` */
    size_t cap = std::min<size_t>(len, 32768);
    size_t p = 0;
    while (p < cap) {
        const char *nl = static_cast<const char *>(std::memchr(buf + p, '\n', cap - p));
        size_t e = nl ? (size_t)(nl - buf) : cap;
        std::string ln = ci_trim(std::string(buf + p, e - p));
        size_t cmt = ln.find("//");
        if (cmt != std::string::npos) ln = ci_trim(ln.substr(0, cmt));
        if (!ln.empty()) {
            if (dc.top_archetype.empty() &&
                ci_starts_with_ci(ln, "type") && ln.size() > 4 && std::isspace((unsigned char)ln[4])) {
                std::string rest = pull_decl_line_scalar(ln, 4);
                if (find_archetype(rest)) dc.top_archetype = ci_lower(rest);
            } else if (dc.entity_class.empty() && ci_starts_with_ci(ln, "class") &&
                       (ln.size() > 5 && (std::isspace((unsigned char)ln[5]) || ln[5] == '='))) {
                dc.entity_class = pull_decl_line_scalar(ln, 5);
            } else if (dc.inherit_decl.empty() && ci_starts_with_ci(ln, "inherit") &&
                       (ln.size() > 7 && (std::isspace((unsigned char)ln[7]) || ln[7] == '='))) {
                dc.inherit_decl = pull_decl_line_scalar(ln, 7);
            } else if (dc.standin_key.empty() && ci_starts_with_ci(ln, "standin") &&
                       (ln.size() > 7 && (std::isspace((unsigned char)ln[7]) || ln[7] == '='))) {
                dc.standin_key = pull_decl_line_scalar(ln, 7);
            } else if (dc.base_decl.empty() && ci_starts_with_ci(ln, "base") &&
                       (ln.size() > 4 && (std::isspace((unsigned char)ln[4]) || ln[4] == '='))) {
                dc.base_decl = pull_decl_line_scalar(ln, 4);
            } else if (dc.referenced_rig.empty()) {
                for (const char *rk : { "model", "mesh", "skeleton", "handsModelMD6", "thirdPersonMD6", "demon_model" }) {
                    size_t kl = std::strlen(rk);
                    if (ci_starts_with_ci(ln, rk) && ln.size() > kl &&
                        (std::isspace((unsigned char)ln[kl]) || ln[kl] == '=' || ln[kl] == '"')) {
                        size_t q1 = ln.find('"', kl);
                        size_t q2 = (q1 != std::string::npos) ? ln.find('"', q1 + 1) : std::string::npos;
                        if (q1 != std::string::npos && q2 != std::string::npos && q2 > q1 + 1) {
                            std::string cand = ln.substr(q1 + 1, q2 - q1 - 1);
                            if (cand != "box" && cand != "octahedron" && cand != "dodecahedron" &&
                                cand != "cylinder" && cand != "cone" && cand != "bone") {
                                dc.referenced_rig = cand;
                                break;
                            }
                        }
                    }
                }
            }
        }
        p = nl ? (e + 1) : cap;
    }
}

static DeclContext parse_decl_context(const char *buffer_text, const CursorPos &cp)
{
    DeclContext dc;
    size_t full_len = buffer_text ? std::strlen(buffer_text) : 0;
    scan_decl_header_metadata(buffer_text, full_len, dc);

    /* Walk brace stack over bounded slice up to cursor */
    std::string slice = make_bounded_prefix_slice(buffer_text, cp.offset);
    std::string last_word;
    bool line_fresh = true;
    bool in_str = false;
    bool in_line_cmt = false;
    bool in_blk_cmt = false;
    for (size_t i = 0; i < slice.size(); i++) {
        char c = slice[i];
        if (in_line_cmt) {
            if (c == '\n') { in_line_cmt = false; line_fresh = true; }
            continue;
        }
        if (in_blk_cmt) {
            if (c == '*' && i + 1 < slice.size() && slice[i + 1] == '/') { in_blk_cmt = false; i++; }
            continue;
        }
        if (in_str) {
            if (c == '\\' && i + 1 < slice.size()) { i++; continue; }
            if (c == '"' || c == '\n') { in_str = false; if (c == '\n') line_fresh = true; }
            continue;
        }
        if (c == '/' && i + 1 < slice.size() && slice[i + 1] == '/') { in_line_cmt = true; i++; continue; }
        if (c == '/' && i + 1 < slice.size() && slice[i + 1] == '*') { in_blk_cmt = true; i++; continue; }
        if (c == '"') { in_str = true; line_fresh = false; continue; }
        if (std::isalnum((unsigned char)c) || c == '_' || c == '[' || c == ']') {
            size_t j = i;
            while (j < slice.size() && (std::isalnum((unsigned char)slice[j]) || slice[j] == '_' ||
                                        slice[j] == '[' || slice[j] == ']')) {
                j++;
            }
            std::string tok = slice.substr(i, j - i);
            /* Preserve Allman `renderParms =\n{` across `\n`, while replacing on a new statement line */
            if (last_word.empty() || line_fresh) last_word = tok;
            line_fresh = false;
            i = j - 1;
            continue;
        }
        if (c == '\n') {
            line_fresh = true;
        } else if (c == ';') {
            last_word.clear();
            line_fresh = true;
        } else if (c == '{') {
            dc.block_stack.push_back(last_word);
            last_word.clear();
            line_fresh = true;
        } else if (c == '}') {
            if (!dc.block_stack.empty()) dc.block_stack.pop_back();
            last_word.clear();
            line_fresh = true;
        } else if (!std::isspace((unsigned char)c)) {
            line_fresh = false;
        }
    }

    /* Inspect current line_prefix for quotes, LHS key, and token prefix */
    const std::string &lp = cp.line_prefix;
    bool q = false;
    size_t q_col0 = 0;
    for (size_t i = 0; i < lp.size(); i++) {
        if (q) {
            if (lp[i] == '\\' && i + 1 < lp.size()) { i++; continue; }
            if (lp[i] == '"') q = false;
        } else {
            if (lp[i] == '/' && i + 1 < lp.size() && lp[i + 1] == '/') break;
            if (lp[i] == '"') { q = true; q_col0 = i; }
        }
    }
    dc.in_quote = q;
    dc.quote_open_col0 = q_col0;

    if (dc.in_quote) {
        dc.token_prefix = lp.substr(q_col0 + 1);
        dc.replace_start_col1 = (int)(q_col0 + 2);
        std::string before_q = ci_trim(lp.substr(0, q_col0));
        if (!before_q.empty() && before_q.back() == '=') {
            before_q.pop_back();
            before_q = ci_trim(before_q);
        }
        size_t sp = before_q.find_last_of(" \t{;");
        dc.lhs_key = (sp == std::string::npos) ? before_q : before_q.substr(sp + 1);
        dc.after_equals_or_key = !dc.lhs_key.empty();
    } else {
        size_t ts = lp.size();
        while (ts > 0 && is_ident_ch(lp[ts - 1])) ts--;
        dc.token_prefix = lp.substr(ts);
        dc.replace_start_col1 = (int)(ts + 1);

        std::string before_tok = ci_trim(lp.substr(0, ts));
        /* Strip anything before last `{` or `;` on same line */
        size_t sep = before_tok.find_last_of("{;");
        if (sep != std::string::npos) before_tok = ci_trim(before_tok.substr(sep + 1));
        if (!before_tok.empty()) {
            if (before_tok.back() == '=') {
                before_tok.pop_back();
                dc.lhs_key = ci_trim(before_tok);
                dc.after_equals_or_key = true;
            } else {
                /* Rule-46 space-separated key value: `type <cursor>`, `lighting <cursor>` */
                size_t sp = before_tok.find_first_of(" \t");
                dc.lhs_key = (sp == std::string::npos) ? before_tok : before_tok.substr(0, sp);
                dc.after_equals_or_key = true;
            }
        }
    }
    return dc;
}

struct RttiScopeInfo {
    int struct_id = -1;
    bool in_list_container = false;
    std::string list_field_name;
    CiListElemInfo list_elem;
};

/* Walk nested C++ struct & idList<T> blocks from `root_struct_id` down `block_stack`,
 * distinguishing list container blocks (`renderParms { num; item[k] }`) from unwrapped
 * element blocks (`item[k] { parm; value }`). */
static RttiScopeInfo resolve_nested_rtti_scope(int root_struct_id, const std::vector<std::string> &block_stack)
{
    RttiScopeInfo scope;
    scope.struct_id = root_struct_id;
    if (root_struct_id < 0) return scope;

    size_t start_idx = 0;
    for (size_t i = 0; i < block_stack.size(); i++) {
        if (_stricmp(block_stack[i].c_str(), "edit") == 0) {
            start_idx = i + 1;
        }
    }
    for (size_t i = start_idx; i < block_stack.size(); i++) {
        const std::string &raw_seg = block_stack[i];
        if (i == 0 && raw_seg.empty()) continue; /* outermost file `{` */
        if (_stricmp(raw_seg.c_str(), "edit") == 0) continue;

        std::string seg = raw_seg;
        size_t br = seg.find('[');
        if (br != std::string::npos) seg = seg.substr(0, br);

        if (scope.in_list_container) {
            scope.in_list_container = false;
            if (seg.empty() || _stricmp(seg.c_str(), "item") == 0) {
                if ((scope.list_elem.elem_kind == CI_FK_STRUCT ||
                     scope.list_elem.elem_kind == CI_FK_VEC) &&
                    scope.list_elem.target_id >= 0) {
                    scope.struct_id = scope.list_elem.target_id;
                } else {
                    scope.struct_id = -1;
                }
            } else {
                scope.struct_id = -1;
            }
            continue;
        }

        if (scope.struct_id < 0) break;
        if (seg.empty() || _stricmp(seg.c_str(), "item") == 0) continue;

        CiStructFieldView fv;
        if (rtti_lookup_struct_field(scope.struct_id, seg, fv)) {
            CiListElemInfo le;
            if (rtti_resolve_list_element(fv, le) && le.is_dynamic_idlist) {
                scope.in_list_container = true;
                scope.list_field_name = fv.name;
                scope.list_elem = std::move(le);
                scope.struct_id = -1;
            } else if ((fv.kind == CI_FK_STRUCT || fv.kind == CI_FK_VEC) && fv.target_id >= 0) {
                scope.struct_id = fv.target_id;
            } else if (le.is_list && (le.elem_kind == CI_FK_STRUCT || le.elem_kind == CI_FK_VEC) &&
                       le.target_id >= 0) {
                scope.struct_id = le.target_id;
            } else {
                scope.struct_id = -1;
                break;
            }
        } else {
            scope.struct_id = -1;
            break;
        }
    }
    return scope;
}

static int resolve_nested_rtti_struct(int root_struct_id, const std::vector<std::string> &block_stack)
{
    return resolve_nested_rtti_scope(root_struct_id, block_stack).struct_id;
}

/* Scan the enclosing `item[k] = { ... }` block around `cp.offset` for `parm = "<name>"` */
static std::string find_sibling_renderparm_name(const char *buffer_text, const CursorPos &cp)
{
    if (!buffer_text) return std::string();
    size_t len = std::strlen(buffer_text);
    size_t cur = std::min(cp.offset, len);

    /* Walk backwards up to 1 KB to find opening `{` of current item[k] block */
    size_t back_limit = (cur > 1024) ? (cur - 1024) : 0;
    int depth = 0;
    size_t open_p = std::string::npos;
    bool in_q = false;
    for (size_t k = cur; k > back_limit; k--) {
        char c = buffer_text[k - 1];
        if (c == '"') { in_q = !in_q; continue; }
        if (in_q) continue;
        if (c == '}') depth++;
        else if (c == '{') {
            if (depth == 0) { open_p = k - 1; break; }
            depth--;
        }
    }
    if (open_p == std::string::npos) return std::string();

    /* Walk forwards from `open_p + 1` up to matching `}` (bounded to 1 KB) */
    size_t fwd_limit = std::min(len, open_p + 1024);
    depth = 0;
    in_q = false;
    size_t close_p = fwd_limit;
    for (size_t k = open_p + 1; k < fwd_limit; k++) {
        char c = buffer_text[k];
        if (in_q) {
            if (c == '\\' && k + 1 < fwd_limit) { k++; continue; }
            if (c == '"') in_q = false;
            continue;
        }
        if (c == '"') { in_q = true; continue; }
        if (c == '{') depth++;
        else if (c == '}') {
            if (depth == 0) { close_p = k; break; }
            depth--;
        }
    }

    std::string blk(buffer_text + open_p + 1, close_p - (open_p + 1));
    size_t p = 0;
    while ((p = blk.find("parm", p)) != std::string::npos) {
        bool left_ok = (p == 0 || (!std::isalnum((unsigned char)blk[p - 1]) && blk[p - 1] != '_'));
        size_t after = p + 4;
        bool right_ok = (after < blk.size() && (std::isspace((unsigned char)blk[after]) || blk[after] == '='));
        if (left_ok && right_ok) {
            while (after < blk.size() && (blk[after] == ' ' || blk[after] == '\t')) after++;
            if (after < blk.size() && blk[after] == '=') {
                after++;
                while (after < blk.size() && (blk[after] == ' ' || blk[after] == '\t')) after++;
                if (after < blk.size() && blk[after] == '"') {
                    size_t q2 = blk.find('"', after + 1);
                    if (q2 != std::string::npos) {
                        return ci_trim(blk.substr(after + 1, q2 - (after + 1)));
                    }
                }
            }
        }
        p += 4;
    }
    return std::string();
}

static int resolve_root_rtti_struct_for_decl(const df_code_intel_ctx_t *ctx_opt,
                                             const GlobalSchema &gs,
                                             const std::string &rel_path,
                                             const DeclContext &dc,
                                             const CiDeclType **out_dt = nullptr)
{
    const CiDeclType *dt = resolve_decl_type_for_path(rel_path);
    if (out_dt) *out_dt = dt;
    if (!dc.entity_class.empty()) {
        auto it = gs.struct_by_lower.find(ci_lower(dc.entity_class));
        if (it != gs.struct_by_lower.end()) return it->second;
    }
    if (!dc.top_archetype.empty()) {
        const CiArchetype *arch = find_archetype(dc.top_archetype);
        if (arch && arch->name != "weapon" && arch->name != "status_effect" && arch->name != "perk" &&
            arch->name != "loot_drop" && arch->name != "loot_pool") {
            if (!dc.standin_key.empty()) {
                int sid = ci_resolve_inherited_entity_struct(ctx_opt, dc.standin_key);
                if (sid >= 0) return sid;
            }
            if (!dc.base_decl.empty()) {
                int sid = ci_resolve_inherited_entity_struct(ctx_opt, dc.base_decl);
                if (sid >= 0) return sid;
            }
        }
        if (arch && !arch->lowered_class.empty()) {
            auto it = gs.struct_by_lower.find(ci_lower(arch->lowered_class));
            if (it != gs.struct_by_lower.end()) return it->second;
        }
    }
    if (!dc.inherit_decl.empty() && (!dt || dt->key == "entitydef")) {
        int sid = ci_resolve_inherited_entity_struct(ctx_opt, dc.inherit_decl);
        if (sid >= 0) return sid;
    }
    if (dt && dt->struct_id >= 0) {
        if (dt->key == "entitydef") {
            auto it = gs.struct_by_lower.find("idprop_coop");
            if (it != gs.struct_by_lower.end()) return it->second;
        }
        return dt->struct_id;
    }
    return -1;
}

static bool is_in_superscript_block(const std::vector<std::string> &block_stack, const std::string &key_low)
{
    if (key_low == "superscriptobjects") return true;
    for (const std::string &b : block_stack) {
        std::string bl = ci_lower(b);
        size_t br = bl.find('[');
        if (br != std::string::npos) bl = bl.substr(0, br);
        if (bl == "superscriptobjects") return true;
    }
    return false;
}

static void add_lang_string_completions(const df_code_intel_ctx_t *ctx,
                                        const std::string &query,
                                        std::vector<CompItem> &items,
                                        std::unordered_set<std::string> &seen)
{
    const GlobalSchema &gs = global_schema();
    if (ctx) {
        std::shared_lock<std::shared_mutex> lk(ctx->mu);
        for (const auto &e : ctx->mod_strings) {
            push_candidate(items, seen, query, e.key, e.key, "string",
                           e.value, "Mod localized string (" + e.rel_path + "): \"" + e.value + "\"",
                           "", "MOD STR", "green", 210);
        }
    }
    for (const auto &e : gs.builtin_snap_strings) {
        push_candidate(items, seen, query, e.key, e.key, "string",
                       e.value, "Built-in SnapMap localization key: " + e.value,
                       "", "SNAP STR", "teal", 170);
    }
}

static std::string find_fallback_mod_rig_path(const df_code_intel_ctx_t *ctx)
{
    if (!ctx) return std::string();
    std::shared_lock<std::shared_mutex> lk(ctx->mu);
    for (const std::string &f : ctx->mod_files) {
        if (ci_ends_with_ci(f, ".md6.decl") || ci_ends_with_ci(f, ".md6def") ||
            ci_ends_with_ci(f, ".bmd6skl") || ci_ends_with_ci(f, ".md6rig")) {
            return f;
        }
    }
    return std::string();
}

static bool is_rig_symbol_key(const std::string &key_low, std::string &out_category)
{
    if (key_low == "joint" || key_low == "parentjoint" || key_low == "attachjoint" ||
        key_low == "bindtojoint" || key_low == "bindtotag" ||
        key_low == "synccamerajoint" || key_low == "muzzlejoint" || key_low == "muzzle_tag" ||
        key_low == "camera_tag" || key_low == "muzzle" || key_low == "parent" ||
        key_low == "head_joint" || key_low == "attach" || key_low == "anchor1" ||
        key_low == "anchor2" || key_low == "anchorjoint" || key_low == "tagjoint" ||
        key_low == "fxtagjoint" ||
        key_low == "anchor" || key_low == "at" || key_low == "tag" || key_low == "socket") {
        out_category = "joint_or_tag";
        return true;
    }
    if (key_low == "hidesubmesh" || key_low == "showsubmesh" || key_low == "submesh") {
        out_category = "submesh";
        return true;
    }
    if (key_low == "clip" || key_low == "anim" || key_low == "idle_node" ||
        key_low == "walk_node" || key_low == "run_node" || key_low == "sprint_node" ||
        key_low == "idle_anim" || key_low == "move_anim") {
        out_category = "clip";
        return true;
    }
    return false;
}

static std::string asset_namespace_for_key(const std::string &key_low,
                                           const std::string &top_archetype,
                                           const CiDeclType *file_dt,
                                           const CiStructFieldView *fv_opt)
{
    if (fv_opt && fv_opt->kind == CI_FK_REF && fv_opt->target_id >= 0) {
        const GlobalSchema &gs = global_schema();
        if ((size_t)fv_opt->target_id < gs.decl_types.size()) {
            const CiDeclType &dt = gs.decl_types[(size_t)fv_opt->target_id];
            if (dt.key == "material") return "materials/";
            if (dt.key == "sound") return "sounds/";
            if (dt.key == "md6def") return "meshes/";
            if (dt.key == "fx") return "effects/";
            if (dt.key == "env") return "environments/";
            if (dt.key == "entitydef") return "entities/";
            return "decls/" + dt.key + "/";
        }
    }
    if (key_low == "base" || key_low == "inherit") {
        if (top_archetype == "weapon") return "decls/weapon/";
        if (top_archetype == "status_effect") return "decls/statuseffect/";
        if (top_archetype == "equipment") return "decls/throwable/";
        if (top_archetype == "perk") return "decls/perks/";
        if (top_archetype == "loot_drop" || top_archetype == "loot_pool") return "decls/lootdrop/";
        if (top_archetype == "codex_entry") return "decls/codex/";
        if (top_archetype == "audiolog") return "decls/audiolog/";
        if (top_archetype == "environment" || top_archetype == "atmosphere_theme") return "environments/";
        if (file_dt && file_dt->key != "entitydef") {
            if (file_dt->key == "material") return "materials/";
            if (file_dt->key == "sound") return "sounds/";
            if (file_dt->key == "fx") return "effects/";
            if (file_dt->key == "env") return "environments/";
            return "decls/" + file_dt->key + "/";
        }
        return "entities/";
    }
    if (key_low.find("material") != std::string::npos || key_low == "skybox" || key_low == "icon") return "materials/";
    if (key_low.find("image") != std::string::npos || key_low.find("mask") != std::string::npos ||
        key_low == "regions" || key_low == "pattern" || key_low == "detail" ||
        key_low == "colourramp" || key_low.find("map") != std::string::npos) return "textures/";
    if (key_low.find("model") != std::string::npos || key_low == "mesh" || key_low == "skeleton" ||
        key_low == "first_person" || key_low == "third_person") return "meshes/";
    if (key_low.find("sound") != std::string::npos || key_low == "ambient" ||
        key_low.find("combat") != std::string::npos || key_low == "boss") return "sounds/";
    if (key_low.find("fx") != std::string::npos || key_low == "effect" || key_low == "screen_fx") return "effects/";
    if (key_low.find("projectile") != std::string::npos) return "decls/projectile/";
    if (key_low.find("damage") != std::string::npos) return "decls/damage/";
    if (key_low.find("status_effect") != std::string::npos || key_low.find("statuseffect") != std::string::npos) return "decls/statuseffect/";
    if (key_low.find("weapon") != std::string::npos) return "decls/weapon/";
    if (key_low.find("animweb") != std::string::npos || key_low == "hands") return "decls/animweb/";
    if (key_low.find("env") != std::string::npos) return "environments/";
    if (key_low == "video" || key_low == "videomap") return "movies/";
    if (key_low == "script") return "scripts/";
    if (key_low == "avatar" || key_low == "standin" || key_low == "item" || key_low == "drop_item") return "entities/";
    return "";
}

static void add_asset_path_completions(const df_code_intel_ctx_t *ctx,
                                       const std::string &ns_prefix,
                                       const std::string &query,
                                       std::vector<CompItem> &items,
                                       std::unordered_set<std::string> &seen)
{
    if (ctx) {
        std::shared_lock<std::shared_mutex> lk(ctx->mu);
        for (const auto &kv : ctx->mod_logical_assets) {
            const std::string &logical = kv.first;
            const std::string &rel = kv.second;
            if (!ns_prefix.empty() && !query.empty() && query.find('/') == std::string::npos) {
                /* Match either namespace or logical alias */
            } else if (!ns_prefix.empty()) {
                bool ns_ok = ci_starts_with_ci(rel, ns_prefix) || ci_starts_with_ci(logical, ns_prefix);
                if (!ns_ok && ns_prefix == "textures/" && ci_starts_with_ci(rel, "images/")) ns_ok = true;
                if (!ns_ok && ns_prefix == "materials/" && ci_starts_with_ci(rel, "textures/")) ns_ok = true;
                if (!ns_ok && ci_starts_with(ns_prefix, "decls/")) {
                    std::string sub = ns_prefix.substr(6);
                    if (ci_starts_with_ci(rel, sub) || ci_starts_with_ci(logical, sub)) ns_ok = true;
                }
                if (!ns_ok) continue;
            }
            push_candidate(items, seen, query, logical, logical, "asset",
                           "Mod file (" + rel + ")", "Active mod override/asset: " + rel,
                           "", "MOD", "green", 180);
        }
    }

    std::vector<std::string> stock;
    if (ctx) {
        std::unique_lock<std::shared_mutex> lk(ctx->mu);
        ci_collect_stock_paths_locked(ctx, ns_prefix, stock);
    } else {
        ci_collect_stock_paths_locked(nullptr, ns_prefix, stock);
    }
    for (const std::string &sp : stock) {
        push_candidate(items, seen, query, sp, sp, "asset",
                       "DOOM 2016 stock archive", "Mounted DOOM 2016 stock resource: " + sp,
                       "", "STOCK", "muted", 0);
    }
    /* When the author typed an explicit slash-prefixed path, also match built-in stock anchors directly */
    if (!ns_prefix.empty() && query.find('/') != std::string::npos) {
        const GlobalSchema &gs = global_schema();
        for (const std::string &bp : gs.builtin_stock_paths) {
            push_candidate(items, seen, query, bp, bp, "asset",
                           "DOOM 2016 stock archive", "Mounted DOOM 2016 stock resource: " + bp,
                           "", "STOCK", "muted", 0);
        }
    }
}

static char *complete_decl(df_code_intel_ctx_t *ctx, const std::string &rel_path,
                           const char *buffer_text, const CursorPos &cp,
                           const char *active_rig_rel_opt, int max_items)
{
    const GlobalSchema &gs = global_schema();
    DeclContext dc = parse_decl_context(buffer_text, cp);
    std::vector<CompItem> items;
    std::unordered_set<std::string> seen;

    std::string key_low = ci_lower(dc.lhs_key);
    bool in_edit_block = false;
    for (const std::string &b : dc.block_stack) {
        if (_stricmp(b.c_str(), "edit") == 0) { in_edit_block = true; break; }
    }

    const CiDeclType *file_dt = nullptr;
    int root_struct_id = resolve_root_rtti_struct_for_decl(ctx, gs, rel_path, dc, &file_dt);
    RttiScopeInfo rtti_scope = resolve_nested_rtti_scope(root_struct_id, dc.block_stack);
    int active_struct_id = rtti_scope.struct_id;
    bool in_ss_block = is_in_superscript_block(dc.block_stack, key_low);

    int id_render_parm_sid = -1;
    int id_entity_flags_sid = -1;
    int id_aim_point_joint_sid = -1;
    {
        auto it1 = gs.struct_by_lower.find("idrenderparm");
        if (it1 != gs.struct_by_lower.end()) id_render_parm_sid = it1->second;
        auto it2 = gs.struct_by_lower.find("identity_entityflags_t");
        if (it2 != gs.struct_by_lower.end()) id_entity_flags_sid = it2->second;
        auto it3 = gs.struct_by_lower.find("idactor_idactorconstant_aimpointjoint_t");
        if (it3 != gs.struct_by_lower.end()) id_aim_point_joint_sid = it3->second;
    }

    /* Case 1: `type <cursor>` at top level */
    if (key_low == "type" && dc.block_stack.size() <= 1) {
        bool is_mat_path = ci_starts_with_ci(ci_to_forward(rel_path), "materials/");
        for (const CiArchetype &a : gs.archetypes) {
            int boost = (is_mat_path && a.tier == "graphics") ? 120 : (a.tier == "frontier" ? 60 : 40);
            std::string badge = ci_lower(a.tier) == "frontier" ? "FRONTIER" :
                                (a.tier == "graphics" ? "LOOK" : "RULE-46");
            /* Offer clean archetype name when inside quotes or existing line, or full snippet template */
            std::string ins = dc.in_quote ? a.name : a.name;
            push_candidate(items, seen, dc.token_prefix, a.name, ins, "archetype",
                           a.lowered_class + " (" + a.folder_hint + ")",
                           a.doc + "\n\nTemplate:\n" + a.snippet,
                           "", badge, a.tone, boost);
        }
        return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
    }

    /* Case 2: Quoted string value `"<cursor>"` */
    if (dc.in_quote) {
        if (ci_starts_with(dc.token_prefix, "#")) {
            add_lang_string_completions(ctx, dc.token_prefix, items, seen);
            return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
        }

        if (in_ss_block) {
            for (const auto &ss : gs.superscript_classes) {
                int boost = (ss.name == "horde_enemy_tracking") ? 240 : 160;
                std::string det = ss.category + " (" + std::to_string(ss.size_bytes) + " B)";
                push_candidate(items, seen, dc.token_prefix, ss.name, ss.name, "classname",
                               det, ss.doc, "", "SSOBJ",
                               ss.name == "horde_enemy_tracking" ? "gold" : "violet", boost);
            }
            return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
        }

        if (key_low == "class") {
            for (int sid : gs.entity_struct_ids) {
                const char *cname = rtti_struct_name(sid);
                int pid = rtti_struct_parent(sid);
                std::string pstr = pid >= 0 ? (std::string(": ") + rtti_struct_name(pid)) : "";
                push_candidate(items, seen, dc.token_prefix, cname, cname, "classname",
                               "idEntity C++ class " + pstr,
                               std::string("DOOM 2016 reflected entity class ") + cname,
                               "", "RTTI", "rust", 40);
            }
            return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
        }

        /* Check archetype enum options (e.g. `effect_class` -> 18 idStatusEffect* classes) */
        if (!dc.top_archetype.empty() && !in_edit_block) {
            const CiArchetype *arch = find_archetype(dc.top_archetype);
            if (arch) {
                for (const auto &f : arch->fields) {
                    if (_stricmp(f.name.c_str(), key_low.c_str()) == 0 && !f.enum_values.empty()) {
                        for (const std::string &ev : f.enum_values) {
                            push_candidate(items, seen, dc.token_prefix, ev, ev, "enum",
                                           arch->name + "." + f.name, f.doc, "", "ENUM", arch->tone, 150);
                        }
                        return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
                    }
                }
            }
        }

        /* `idRenderParm` (`renderParms { item[k] { parm = "|"; value = "|"; } }`) intelligence */
        if (active_struct_id >= 0 && active_struct_id == id_render_parm_sid) {
            if (key_low == "parm") {
                if (ctx) {
                    std::shared_lock<std::shared_mutex> lk(ctx->mu);
                    for (const auto &kv : ctx->mod_render_parms) {
                        const CiRenderParm &rp = kv.second;
                        push_candidate(items, seen, dc.token_prefix, rp.name, rp.name, "property",
                                       rp.kind + " (default: " + rp.def_val + ")",
                                       "Mod idDeclRenderParm (" + rp.kind + "), default: " + rp.def_val,
                                       "", "MOD " + rp.kind, "green", 230);
                    }
                }
                for (const auto &rp : gs.render_parms) {
                    push_candidate(items, seen, dc.token_prefix, rp.name, rp.name, "property",
                                   rp.kind + " (default: " + rp.def_val + ")",
                                   "DOOM 2016 idDeclRenderParm (" + rp.kind + "), default: " + rp.def_val,
                                   "", rp.kind, "teal", 190);
                }
                return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
            }
            if (key_low == "value") {
                std::string sib_parm = find_sibling_renderparm_name(buffer_text, cp);
                CiRenderParm rp;
                bool have_rp = false;
                if (!sib_parm.empty()) {
                    std::shared_lock<std::shared_mutex> lk;
                    if (ctx) lk = std::shared_lock<std::shared_mutex>(ctx->mu);
                    have_rp = ci_lookup_render_parm(ctx, sib_parm, rp);
                }
                if (have_rp) {
                    if (rp.kind == "Vec4") {
                        std::string dv = (!rp.def_val.empty() && rp.def_val.front() == '{') ? rp.def_val : "{ 0, 0, 0, 0 }";
                        push_candidate(items, seen, dc.token_prefix, dv, dv, "value",
                                       rp.name + " default (Vec4)",
                                       "Default Vec4 tuple for renderParm '" + rp.name + "' (DOOM 2016 idDeclRenderParm::ParseVectorValue).",
                                       "", "DEFAULT", "teal", 250);
                        push_candidate(items, seen, dc.token_prefix, "{ 0, 0, 0, 0 }", "{ 0, 0, 0, 0 }", "value",
                                       "Vec4 zero tuple", "Zeroed 4-component `{ x, y, z, w }` tuple.",
                                       "", "Vec4", "blue", 225);
                        push_candidate(items, seen, dc.token_prefix, "{ 1, 1, 1, 1 }", "{ 1, 1, 1, 1 }", "value",
                                       "Vec4 unit tuple", "Unit 4-component `{ x, y, z, w }` tuple.",
                                       "", "Vec4", "blue", 215);
                        push_candidate(items, seen, dc.token_prefix, "1", "1", "value",
                                       "Vec4 broadcast scalar", "Broadcast scalar `1` across all 4 Vec4 lanes.",
                                       "", "SCALAR", "gold", 190);
                        push_candidate(items, seen, dc.token_prefix, "0", "0", "value",
                                       "Vec4 broadcast scalar", "Broadcast scalar `0` across all 4 Vec4 lanes.",
                                       "", "SCALAR", "gold", 185);
                        return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
                    }
                    if (rp.kind == "Tex2D" || rp.kind == "TexCube" || rp.kind == "Tex3D") {
                        if (!rp.def_val.empty()) {
                            push_candidate(items, seen, dc.token_prefix, rp.def_val, rp.def_val, "asset",
                                           rp.name + " default (" + rp.kind + ")",
                                           "Default texture path for renderParm '" + rp.name + "'.",
                                           "", "DEFAULT", "teal", 240);
                        }
                        add_asset_path_completions(ctx, "textures/", dc.token_prefix, items, seen);
                        return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
                    }
                    if (rp.kind == "Prog") {
                        std::string dv = rp.def_val.empty() ? "skinvmtr" : rp.def_val;
                        push_candidate(items, seen, dc.token_prefix, dv, dv, "value",
                                       rp.name + " default (Prog)", "Default DOOM 2016 renderProg.", "", "Prog", "violet", 240);
                        for (const char *pg : { "skinvmtr", "transsortblend", "prezdrawstatic", "particlelightatlas" }) {
                            push_candidate(items, seen, dc.token_prefix, pg, pg, "value",
                                           "DOOM 2016 renderProg", "Built-in render program.", "", "Prog", "violet", 190);
                        }
                        return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
                    }
                } else {
                    push_candidate(items, seen, dc.token_prefix, "{ 0, 0, 0, 0 }", "{ 0, 0, 0, 0 }", "value",
                                   "Vec4 zero tuple", "DOOM 2016 Vec4 renderParm tuple `{ x, y, z, w }`.",
                                   "", "Vec4", "teal", 230);
                    push_candidate(items, seen, dc.token_prefix, "{ 1, 1, 1, 1 }", "{ 1, 1, 1, 1 }", "value",
                                   "Vec4 unit tuple", "DOOM 2016 Vec4 renderParm tuple `{ x, y, z, w }`.",
                                   "", "Vec4", "blue", 220);
                    add_asset_path_completions(ctx, "textures/", dc.token_prefix, items, seen);
                    return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
                }
            }
        }

        /* Check live `.md6` rig joints, authored tags, submeshes, and clips! */
        std::string rig_cat;
        bool want_rig = is_rig_symbol_key(key_low, rig_cat);
        if (!want_rig && active_struct_id >= 0 && active_struct_id == id_aim_point_joint_sid && key_low == "name") {
            rig_cat = "joint_or_tag";
            want_rig = true;
        }
        if (!want_rig && rtti_scope.in_list_container &&
            _stricmp(rtti_scope.list_field_name.c_str(), "radiusDamageJoints") == 0 &&
            ci_starts_with(key_low, "item[")) {
            rig_cat = "joint_or_tag";
            want_rig = true;
        }
        if (want_rig) {
            std::string inh_model;
            if (dc.referenced_rig.empty() && !dc.inherit_decl.empty()) {
                std::shared_lock<std::shared_mutex> lk;
                if (ctx) lk = std::shared_lock<std::shared_mutex>(ctx->mu);
                inh_model = ci_resolve_inherited_entity_model(ctx, dc.inherit_decl);
            }
            std::string rig_target = (active_rig_rel_opt && active_rig_rel_opt[0])
                                   ? std::string(active_rig_rel_opt)
                                   : (!dc.referenced_rig.empty() ? dc.referenced_rig
                                      : (!inh_model.empty() ? inh_model : rel_path));
            RigSymbolSet rig;
            if ((!ci_extract_rig_symbols(ctx, rig_target, rig) || !rig.ok) && dc.referenced_rig.empty()) {
                std::string fb = find_fallback_mod_rig_path(ctx);
                if (!fb.empty()) ci_extract_rig_symbols(ctx, fb, rig);
            }
            if (rig.ok) {
                if (rig_cat == "joint_or_tag") {
                    for (const auto &tg : rig.tags) {
                        push_candidate(items, seen, dc.token_prefix, tg.name, tg.name, "tag",
                                       "socket tag -> " + (tg.parent.empty() ? "origin" : tg.parent),
                                       "Authored MD6 socket tag in " + rig.rig_path,
                                       "", "TAG", "teal", 220);
                    }
                    for (const auto &jt : rig.joints) {
                        std::string det = "bone #" + std::to_string(jt.index) +
                                          (jt.parent_name.empty() ? " (root)" : (" (parent: " + jt.parent_name + ")"));
                        push_candidate(items, seen, dc.token_prefix, jt.name, jt.name, "joint",
                                       det, "MD6 skeleton joint in " + rig.skel_path,
                                       "", "JOINT", "green", 200);
                    }
                } else if (rig_cat == "submesh") {
                    for (const auto &sm : rig.submeshes) {
                        push_candidate(items, seen, dc.token_prefix, sm.name, sm.name, "submesh",
                                       sm.material + " (" + std::to_string(sm.verts) + " verts)",
                                       "MD6 mesh surface in " + rig.mesh_path,
                                       "", "MESH", "violet", 210);
                    }
                } else if (rig_cat == "clip") {
                    for (const auto &cl : rig.clips) {
                        std::string det = cl.num_frames > 0
                            ? (std::to_string(cl.num_frames) + " frames @ " + std::to_string(cl.fps) + " fps")
                            : cl.path;
                        push_candidate(items, seen, dc.token_prefix, cl.alias, cl.alias, "clip",
                                       det, "MD6 animation clip alias -> " + cl.path,
                                       "", "CLIP", "gold", 210);
                    }
                }
                if (!items.empty()) {
                    return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
                }
            }
        }

        /* Check unwrapped idList<Enum> / idList<Decl*> scalar `item[k] = "|"` */
        if (rtti_scope.in_list_container && ci_starts_with(key_low, "item[")) {
            if (rtti_scope.list_elem.elem_kind == CI_FK_ENUM && rtti_scope.list_elem.target_id >= 0) {
                std::vector<const char *> evals;
                rtti_collect_enum_values(rtti_scope.list_elem.target_id, evals);
                const char *ename = rtti_enum_name(rtti_scope.list_elem.target_id);
                for (const char *ev : evals) {
                    push_candidate(items, seen, dc.token_prefix, ev, ev, "enum", ename,
                                   std::string("DOOM 2016 enum constant of ") + ename, "", "ENUM", "blue", 150);
                }
                return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
            }
            if (rtti_scope.list_elem.elem_kind == CI_FK_REF && rtti_scope.list_elem.target_id >= 0) {
                CiStructFieldView elem_fv;
                elem_fv.kind = CI_FK_REF;
                elem_fv.target_id = rtti_scope.list_elem.target_id;
                std::string ns = asset_namespace_for_key(ci_lower(rtti_scope.list_field_name), dc.top_archetype, file_dt, &elem_fv);
                add_asset_path_completions(ctx, ns, dc.token_prefix, items, seen);
                return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
            }
        }

        /* Check C++ enum if inside edit block with quoted enum */
        CiStructFieldView fv;
        bool have_fv = (active_struct_id >= 0 && rtti_lookup_struct_field(active_struct_id, dc.lhs_key, fv));
        if (have_fv && fv.kind == CI_FK_ENUM && fv.target_id >= 0) {
            std::vector<const char *> evals;
            rtti_collect_enum_values(fv.target_id, evals);
            const char *ename = rtti_enum_name(fv.target_id);
            for (const char *ev : evals) {
                push_candidate(items, seen, dc.token_prefix, ev, ev, "enum", ename,
                               std::string("DOOM 2016 enum constant of ") + ename, "", "ENUM", "blue", 140);
            }
        }

        /* Asset path completion ([MOD] + [STOCK]) */
        std::string ns = asset_namespace_for_key(key_low, dc.top_archetype, file_dt, have_fv ? &fv : nullptr);
        add_asset_path_completions(ctx, ns, dc.token_prefix, items, seen);
        return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
    }

    /* Case 3: Unquoted RHS value after `=` or field key (e.g. `monsterType = <cursor>`, `lighting <cursor>`) */
    if (dc.after_equals_or_key && !key_low.empty()) {
        if (in_ss_block && (key_low == "object" || key_low.find("item") == 0)) {
            for (const auto &ss : gs.superscript_classes) {
                int boost = (ss.name == "horde_enemy_tracking") ? 240 : 150;
                push_candidate(items, seen, dc.token_prefix, ss.name, "\"" + ss.name + "\";", "classname",
                               ss.category, ss.doc, "", "SSOBJ", "violet", boost);
            }
            return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
        }
        if (!dc.top_archetype.empty() && !in_edit_block) {
            const CiArchetype *arch = find_archetype(dc.top_archetype);
            if (arch) {
                const std::vector<CiArchetypeField> *flds = &arch->fields;
                if (dc.block_stack.size() >= 2) {
                    std::string inner_b = ci_lower(dc.block_stack.back());
                    for (const auto &sb : arch->sub_blocks) {
                        if (ci_lower(sb.name) == inner_b) { flds = &sb.fields; break; }
                    }
                }
                for (const auto &f : *flds) {
                    if (_stricmp(f.name.c_str(), key_low.c_str()) == 0) {
                        if (f.val_type == "bool") {
                            push_candidate(items, seen, dc.token_prefix, "true", "true", "enum", "bool", f.doc, "", "", "gold", 120);
                            push_candidate(items, seen, dc.token_prefix, "false", "false", "enum", "bool", f.doc, "", "", "gold", 110);
                        } else if (f.val_type == "yes_no") {
                            push_candidate(items, seen, dc.token_prefix, "yes", "yes", "enum", "yes_no", f.doc, "", "ENUM", "gold", 130);
                            push_candidate(items, seen, dc.token_prefix, "no", "no", "enum", "yes_no", f.doc, "", "ENUM", "gold", 120);
                        }
                        for (const std::string &ev : f.enum_values) {
                            push_candidate(items, seen, dc.token_prefix, ev, ev, "enum", arch->name + "." + f.name, f.doc, "", "ENUM", arch->tone, 140);
                        }
                    }
                }
                if (arch->name == "effect") {
                    for (const char *tv : { "pulse", "flicker", "fade", "curve" }) {
                        push_candidate(items, seen, dc.token_prefix, tv, tv, "keyword", "temporal evaluator",
                                       "Time-varying Graphics SDK curve/oscillator.", "", "FX", "violet", 80);
                    }
                }
            }
        }
        if (in_ss_block && dc.block_stack.size() >= 2) {
        push_candidate(items, seen, dc.token_prefix, "object", "object = \"\";", "field",
                       "idSSObject class name", "DOOM 2016 compiled C++ SuperScript object class.",
                       "", "SSOBJ", "violet", 220);
        push_candidate(items, seen, dc.token_prefix, "num", "num = 1;", "field",
                       "int (idList count)", "Number of superScriptObjects entries.", "", "LIST", "gold", 180);
        push_candidate(items, seen, dc.token_prefix, "item[0]", "item[0] = {\n    object = \"\";\n}", "block",
                       "SuperScript slot 0", "Attach an idSSObject entry.", "", "LIST", "gold", 175);
    }

    if (rtti_scope.in_list_container && ci_starts_with(key_low, "item[")) {
        if (rtti_scope.list_elem.elem_kind == CI_FK_BOOL) {
            push_candidate(items, seen, dc.token_prefix, "true", "true;", "enum", "bool", rtti_scope.list_field_name, "", "BOOL", "gold", 140);
            push_candidate(items, seen, dc.token_prefix, "false", "false;", "enum", "bool", rtti_scope.list_field_name, "", "BOOL", "gold", 130);
        } else if (rtti_scope.list_elem.elem_kind == CI_FK_ENUM && rtti_scope.list_elem.target_id >= 0) {
            std::vector<const char *> evals;
            rtti_collect_enum_values(rtti_scope.list_elem.target_id, evals);
            const char *ename = rtti_enum_name(rtti_scope.list_elem.target_id);
            for (const char *ev : evals) {
                push_candidate(items, seen, dc.token_prefix, ev, std::string(ev) + ";", "enum",
                               ename, std::string("DOOM 2016 enum ") + ename + " (" + rtti_scope.list_field_name + ")",
                               "", "ENUM", "blue", 150);
            }
        }
    }

    if (active_struct_id >= 0) {
            CiStructFieldView fv;
            if (rtti_lookup_struct_field(active_struct_id, dc.lhs_key, fv)) {
                if (fv.kind == CI_FK_BOOL) {
                    push_candidate(items, seen, dc.token_prefix, "true", "true;", "enum", "bool", fv.owner_struct, "", "BOOL", "gold", 140);
                    push_candidate(items, seen, dc.token_prefix, "false", "false;", "enum", "bool", fv.owner_struct, "", "BOOL", "gold", 130);
                } else if (fv.kind == CI_FK_ENUM && fv.target_id >= 0) {
                    std::vector<const char *> evals;
                    rtti_collect_enum_values(fv.target_id, evals);
                    const char *ename = rtti_enum_name(fv.target_id);
                    for (const char *ev : evals) {
                        push_candidate(items, seen, dc.token_prefix, ev, std::string(ev) + ";", "enum",
                                       ename, std::string("DOOM 2016 enum ") + ename + " (" + fv.owner_struct + ")",
                                       "", "ENUM", "blue", 150);
                    }
                }
            }
        }
        if (!items.empty()) {
            return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
        }
    }

    /* Case 4: Field / Block key position (`<cursor>`) */
    /* 4A: Inside Rule-46 / Graphics / Frontier archetype (outside `edit { ... }`) */
    if (!dc.top_archetype.empty() && !in_edit_block) {
        const CiArchetype *arch = find_archetype(dc.top_archetype);
        if (arch) {
            const std::vector<CiArchetypeField> *target_fields = &arch->fields;
            if (dc.block_stack.size() >= 2) {
                std::string inner_blk = ci_lower(dc.block_stack.back());
                for (const auto &sb : arch->sub_blocks) {
                    if (ci_lower(sb.name) == inner_blk) {
                        target_fields = &sb.fields;
                        break;
                    }
                }
            }
            for (const auto &f : *target_fields) {
                std::string ins = f.name;
                if (f.val_type == "block") ins = f.name + " {\n    \n}";
                else if (f.val_type == "string" || f.val_type == "asset" || f.val_type == "decl") ins = f.name + " \"\"";
                else if (!f.default_val.empty()) ins = f.name + " " + f.default_val;
                push_candidate(items, seen, dc.token_prefix, f.name, ins,
                               f.val_type == "block" ? "block" : "field",
                               f.val_type + (f.default_val.empty() ? "" : (" = " + f.default_val)),
                               f.doc, "", f.required ? "REQ" : arch->tier, arch->tone,
                               f.required ? 160 : 120);
            }
            return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
        }
    }

    /* 4B: Custom-lexer decl grammar (material w/ 250 renderParms, md6Def, articulatedFigure, animWeb, ...) */
    if (!in_edit_block && file_dt && file_dt->custom_grammar != CI_CG_NONE) {
        const CiCustomGrammar *cg = find_custom_grammar(file_dt->custom_grammar);
        if (cg) {
            if (dc.block_stack.size() <= 1 && cg->id == CI_CG_MATERIAL) {
                push_candidate(items, seen, dc.token_prefix, "type", "type layered", "keyword",
                               "Graphics SDK look", "Declare a Rule-46 Graphics SDK material look.",
                               "", "LOOK", "violet", 170);
            }
            const std::vector<CiArchetypeField> *kw_list = &cg->keywords;
            if (dc.block_stack.size() >= 2) {
                std::string inner_blk = ci_lower(dc.block_stack.back());
                for (const auto &sb : cg->sub_blocks) {
                    if (ci_lower(sb.name) == inner_blk) {
                        kw_list = &sb.fields;
                        break;
                    }
                }
            }
            for (const auto &f : *kw_list) {
                std::string ins = f.val_type == "block" ? (f.name + " {\n    \n}") : f.name;
                push_candidate(items, seen, dc.token_prefix, f.name, ins,
                               f.val_type == "block" ? "block" : "field",
                               cg->name + " (" + f.val_type + ")", f.doc,
                               "", cg->name, "violet", 130);
            }
            /* Also offer top renderParms directly at root of `materials/*.decl` */
            if (cg->id == CI_CG_MATERIAL && kw_list == &cg->keywords) {
                for (const auto &rp : gs.render_parms) {
                    push_candidate(items, seen, dc.token_prefix, rp.name, rp.name + "\t" + rp.def_val,
                                   "property", "renderParm (" + rp.kind + ")",
                                   "DOOM 2016 material renderParm (" + rp.kind + "), default: " + rp.def_val,
                                   "", rp.kind, "teal", 80);
                }
            }
            return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
        }
    }

    /* 4C: DOOM 2016 C++ RTTI `idDeclTypeInfo` / `edit { ... }` struct fields (all 263+ decl types!) */
    if (dc.block_stack.size() <= 1 && !in_edit_block) {
        push_candidate(items, seen, dc.token_prefix, "type", "type ", "keyword",
                       "Rule-46 / Frontier archetype", "Select a declarative Rule-46 or Frontier archetype.",
                       "", "KW", "violet", 180);
        push_candidate(items, seen, dc.token_prefix, "inherit", "inherit = \"\";", "keyword",
                       "Parent decl inheritance", "Inherit baseline fields from a stock or mod decl.",
                       "", "DECL", "violet", 170);
        push_candidate(items, seen, dc.token_prefix, "class", "class = \"idProp_Coop\";", "keyword",
                       "C++ idEntity class", "Bind entityDef runtime C++ class.",
                       "", "RTTI", "rust", 165);
        push_candidate(items, seen, dc.token_prefix, "edit", "edit = {\n    \n}", "block",
                       root_struct_id >= 0 ? rtti_struct_name(root_struct_id) : "idDeclTypeInfo",
                       "DOOM 2016 reflected C++ fields block.", "", "RTTI", "violet", 175);
    }

    if (in_ss_block && dc.block_stack.size() >= 2) {
        push_candidate(items, seen, dc.token_prefix, "object", "object = \"\";", "field",
                       "idSSObject class name", "DOOM 2016 compiled C++ SuperScript object class.",
                       "", "SSOBJ", "violet", 220);
        push_candidate(items, seen, dc.token_prefix, "num", "num = 1;", "field",
                       "int (idList count)", "Number of superScriptObjects entries.", "", "LIST", "gold", 180);
        push_candidate(items, seen, dc.token_prefix, "item[0]", "item[0] = {\n    object = \"\";\n}", "block",
                       "SuperScript slot 0", "Attach an idSSObject entry.", "", "LIST", "gold", 175);
    }

    if (rtti_scope.in_list_container) {
        std::string elem_desc = rtti_scope.list_elem.elem_type_name.empty() ? "element" : rtti_scope.list_elem.elem_type_name;
        std::string item_ins = "item[0] = {\n    \n}";
        std::string item_kind = "block";
        if (rtti_scope.list_elem.target_id >= 0 && rtti_scope.list_elem.target_id == id_render_parm_sid) {
            item_ins = "item[0] = {\n    parm = \"\";\n    value = \"{ 0, 0, 0, 0 }\";\n}";
        } else if (rtti_scope.list_elem.elem_kind == CI_FK_STRING || rtti_scope.list_elem.elem_kind == CI_FK_REF) {
            item_ins = "item[0] = \"\";";
            item_kind = "field";
        } else if (rtti_scope.list_elem.elem_kind == CI_FK_NUMBER) {
            item_ins = "item[0] = 0;";
            item_kind = "field";
        } else if (rtti_scope.list_elem.elem_kind == CI_FK_BOOL) {
            item_ins = "item[0] = true;";
            item_kind = "field";
        } else if (rtti_scope.list_elem.elem_kind == CI_FK_ENUM) {
            item_ins = "item[0] = ";
            item_kind = "field";
        }
        push_candidate(items, seen, dc.token_prefix, "num", "num = 1;", "field", "int (idList count)",
                       "Number of `item[0..num-1]` elements in `" + rtti_scope.list_field_name + "` (`idList<" + elem_desc + ">`).",
                       "", "LIST", "gold", 210);
        push_candidate(items, seen, dc.token_prefix, "item[0]", item_ins, item_kind,
                       elem_desc + " (slot 0)",
                       "Indexed `" + elem_desc + "` element inside `" + rtti_scope.list_field_name + "`.",
                       "", "LIST", "gold", 200);
    }

    if (active_struct_id >= 0) {
        std::vector<CiStructFieldView> fields;
        rtti_collect_struct_fields(active_struct_id, fields);
        for (const auto &fv : fields) {
            std::string ins = fv.name;
            std::string kstr = "field";
            CiListElemInfo le;
            bool is_dyn_list = rtti_resolve_list_element(fv, le) && le.is_dynamic_idlist;
            if (fv.is_array || is_dyn_list) {
                kstr = "block";
                if (le.target_id >= 0 && le.target_id == id_render_parm_sid) {
                    ins = std::string(fv.name) + " = {\n    num = 1;\n    item[0] = {\n        parm = \"\";\n        value = \"{ 0, 0, 0, 0 }\";\n    }\n}";
                } else if (le.elem_kind == CI_FK_STRING || le.elem_kind == CI_FK_REF) {
                    ins = std::string(fv.name) + " = {\n    num = 1;\n    item[0] = \"\";\n}";
                } else {
                    ins = std::string(fv.name) + " = {\n    num = 1;\n    item[0] = {\n        \n    }\n}";
                }
            } else if (fv.kind == CI_FK_STRUCT || fv.kind == CI_FK_VEC) {
                kstr = "block";
                ins = std::string(fv.name) + " = {\n    \n}";
            } else if (fv.kind == CI_FK_STRING || fv.kind == CI_FK_REF) {
                ins = std::string(fv.name) + " = \"\";";
            } else if (fv.kind == CI_FK_BOOL) {
                ins = std::string(fv.name) + " = true;";
            } else {
                ins = std::string(fv.name) + " = ";
            }
            std::string det = std::string(fv.raw_type) + (fv.is_array ? "[]" : "");
            std::string doc = std::string("C++ owner: ") + fv.owner_struct + "::" + fv.name +
                              " (" + fv.raw_type + ")";
            if (file_dt) {
                doc += " | Policy: " + std::string(file_dt->policy_str());
            }
            bool non_editable_flag = (active_struct_id == id_entity_flags_sid && ci_is_non_editable_entity_flag(fv.name));
            std::string badge = non_editable_flag ? "RUNTIME" : fv.owner_struct;
            std::string tone = non_editable_flag ? "muted" : (kstr == "block" ? "violet" : "blue");
            int boost = non_editable_flag ? 15 : 100;
            if (non_editable_flag) {
                doc = "[Non-Editable Runtime Flag -- ignored with console warning on spawn] " + doc;
            }
            push_candidate(items, seen, dc.token_prefix, fv.name, ins, kstr, det, doc,
                           "", badge, tone, boost, non_editable_flag);
        }
    }

    return serialize_completions(dc.token_prefix, dc.replace_start_col1, cp.col_1based, items, max_items);
}

/* =========================================================================
 * .lua Context Autocomplete (~860 Engine Callables + 27 Handle Kinds + 18 SDK Kits)
 * ========================================================================= */

static bool is_inside_client_only_lua_hook(const std::string &bounded_prefix)
{
    const GlobalSchema &gs = global_schema();
    /* Scan backwards for last unclosed `on.<hook>(` */
    size_t pos = bounded_prefix.rfind("on.");
    if (pos == std::string::npos) return false;
    size_t hs = pos + 3;
    size_t he = hs;
    while (he < bounded_prefix.size() && is_lua_ident_ch(bounded_prefix[he])) he++;
    std::string hname = ci_lower(bounded_prefix.substr(hs, he - hs));
    if (hname == "hud_paint" || hname == "hud_draw" || hname == "camera" ||
        hname == "client_tick" || ci_starts_with(hname, "ui_") || ci_starts_with(hname, "hud_")) {
        return true;
    }
    auto it = gs.lua_hook_by_low.find(hname);
    if (it != gs.lua_hook_by_low.end()) {
        return gs.lua_callables[it->second].realm == "CLIENT";
    }
    return false;
}

static void emit_lua_callable_candidate(const CiLuaCallable &c,
                                        bool in_client_hook,
                                        char sep_used,
                                        const std::string &query,
                                        std::vector<CompItem> &items,
                                        std::unordered_set<std::string> &seen,
                                        int boost = 100)
{
    std::string badge = c.realm;
    std::string tone = c.tone;
    if (c.cheatkeep) {
        badge = "CHEATKEEP";
        tone = "gold";
    }
    if (in_client_hook && c.is_server_only()) {
        badge = "[Host-Only]";
        tone = "rust";
    }
    std::string ins = c.name;
    std::string kind = "function";
    if (c.form == "hook") {
        kind = "hook";
        std::string hargs;
        for (size_t i = 0; i < c.hook_handler_params.size(); i++) {
            if (i) hargs += ", ";
            hargs += c.hook_handler_params[i].name;
        }
        ins = c.name + "(function(" + hargs + ")\n    \nend)";
    } else if (c.form == "property" || c.form == "member_property") {
        kind = "property";
    } else if (c.form == "method") {
        kind = "method";
        (void)sep_used;
    } else if (c.form == "kit") {
        kind = "kit";
    }
    push_candidate(items, seen, query, c.name, ins, kind, c.signature_label, c.doc,
                   c.realm, badge, tone, boost);
}

static char *complete_lua(df_code_intel_ctx_t *ctx, const char *buffer_text,
                          const CursorPos &cp, int max_items)
{
    const GlobalSchema &gs = global_schema();
    std::vector<CompItem> items;
    std::unordered_set<std::string> seen;

    const std::string &lp = cp.line_prefix;
    std::string bounded = make_bounded_prefix_slice(buffer_text, cp.offset);
    bool in_client_hook = is_inside_client_only_lua_hook(bounded);

    /* Check if inside string literal (`require("<cursor>")` or asset path) */
    bool in_q = false;
    char q_ch = '"';
    size_t q_pos = 0;
    for (size_t i = 0; i < lp.size(); i++) {
        if (in_q) {
            if (lp[i] == '\\' && i + 1 < lp.size()) { i++; continue; }
            if (lp[i] == q_ch) in_q = false;
        } else {
            if (lp[i] == '-' && i + 1 < lp.size() && lp[i + 1] == '-') break;
            if (lp[i] == '"' || lp[i] == '\'') { in_q = true; q_ch = lp[i]; q_pos = i; }
        }
    }
    if (in_q) {
        std::string q_prefix = lp.substr(q_pos + 1);
        int rep_col1 = (int)(q_pos + 2);
        if (ci_starts_with(q_prefix, "#")) {
            add_lang_string_completions(ctx, q_prefix, items, seen);
            return serialize_completions(q_prefix, rep_col1, cp.col_1based, items, max_items);
        }
        std::string before_q = ci_trim(lp.substr(0, q_pos));
        if (before_q.find("require") != std::string::npos) {
            for (const CiLuaKit &kt : gs.lua_kits) {
                push_candidate(items, seen, q_prefix, kt.name, kt.name, "kit",
                               kt.module_cls + " (" + std::to_string(kt.root_callables.size()) + " fns)",
                               kt.doc, kt.realm, "SDK KIT", kt.tone, 200);
            }
            if (ctx) {
                std::shared_lock<std::shared_mutex> lk(ctx->mu);
                for (const auto &kv : ctx->lua_modules_by_req) {
                    push_candidate(items, seen, q_prefix, kv.second.req_key, kv.second.req_key, "module",
                                   kv.second.rel_path, "Workspace Lua module: " + kv.second.rel_path,
                                   "SHARED", "MOD", "green", 220);
                }
            }
            return serialize_completions(q_prefix, rep_col1, cp.col_1based, items, max_items);
        }
        add_asset_path_completions(ctx, "", q_prefix, items, seen);
        return serialize_completions(q_prefix, rep_col1, cp.col_1based, items, max_items);
    }

    /* Extract trailing Lua identifier & check preceding `.` or `:` receiver */
    size_t ts = lp.size();
    while (ts > 0 && is_lua_ident_ch(lp[ts - 1])) ts--;
    std::string tok_prefix = lp.substr(ts);
    int rep_col1 = (int)(ts + 1);

    if (ts > 0 && (lp[ts - 1] == '.' || lp[ts - 1] == ':')) {
        char sep = lp[ts - 1];
        size_t re = ts - 1;
        size_t rs = re;
        while (rs > 0 && is_lua_ident_ch(lp[rs - 1])) rs--;
        std::string recv = lp.substr(rs, re - rs);

        if (recv == "on" && sep == '.') {
            for (size_t hi : gs.lua_hooks) {
                emit_lua_callable_candidate(gs.lua_callables[hi], in_client_hook, '.', tok_prefix, items, seen, 160);
            }
            return serialize_completions(tok_prefix, rep_col1, cp.col_1based, items, max_items);
        }

        std::string rtype = ci_infer_lua_receiver_type(ctx, bounded, bounded.size(), recv, nullptr, sep);
        /* Also scan buffer for `local <recv> = require("<kit>")` alias binding */
        if (rtype.empty() || rtype == "unknown") {
            size_t rp = 0;
            std::string req_pat = recv + " = require";
            size_t hit_r = bounded.find(req_pat);
            if (hit_r == std::string::npos) {
                std::string req_pat2 = recv + "=require";
                hit_r = bounded.find(req_pat2);
            }
            if (hit_r != std::string::npos) {
                rp = bounded.find('(', hit_r);
                if (rp != std::string::npos && rp < hit_r + 32) {
                    size_t qs = bounded.find_first_of("\"'", rp + 1);
                    if (qs != std::string::npos && qs < rp + 8) {
                        char qc = bounded[qs];
                        size_t qe = bounded.find(qc, qs + 1);
                        if (qe != std::string::npos && qe > qs + 1 && qe < qs + 64) {
                            std::string kname = ci_lower(bounded.substr(qs + 1, qe - qs - 1));
                            if (gs.lua_kit_by_low.count(kname)) rtype = "kit:" + kname;
                        }
                    }
                }
            }
        }
        /* Lua 5.4 stdlib table completions */
        if (sep == '.') {
            auto push_std = [&](const char *fn, const char *sig, const char *doc) {
                push_candidate(items, seen, tok_prefix, fn, std::string(fn) + "($0)", "function", sig, doc, "SHARED", "LUA", "teal", 135);
            };
            if (recv == "math") {
                push_std("abs", "math.abs(x)", "Returns the absolute value of x.");
                push_std("ceil", "math.ceil(x)", "Smallest integer >= x.");
                push_std("floor", "math.floor(x)", "Largest integer <= x.");
                push_std("min", "math.min(x, ...)", "Returns minimum value.");
                push_std("max", "math.max(x, ...)", "Returns maximum value.");
                push_std("clamp", "math.clamp(x, lo, hi)", "Clamps value if provided by runtime.");
                push_std("sqrt", "math.sqrt(x)", "Square root of x.");
                push_std("sin", "math.sin(x)", "Sine of x in radians.");
                push_std("cos", "math.cos(x)", "Cosine of x in radians.");
                push_std("atan", "math.atan(y, x)", "Arc tangent of y/x in radians.");
                push_std("rad", "math.rad(x)", "Converts degrees to radians.");
                push_std("deg", "math.deg(x)", "Converts radians to degrees.");
                push_std("random", "math.random([m [, n]])", "Pseudo-random number generator.");
                push_std("huge", "math.huge", "Positive infinity constant.");
                return serialize_completions(tok_prefix, rep_col1, cp.col_1based, items, max_items);
            }
            if (recv == "string") {
                push_std("format", "string.format(fmt, ...)", "Printf-style string formatting.");
                push_std("sub", "string.sub(s, i [, j])", "Returns substring s[i..j].");
                push_std("find", "string.find(s, pattern [, init [, plain]])", "Finds pattern match.");
                push_std("match", "string.match(s, pattern [, init])", "Extracts pattern captures.");
                push_std("gmatch", "string.gmatch(s, pattern)", "Iterates pattern captures.");
                push_std("gsub", "string.gsub(s, pattern, repl [, n])", "Replaces pattern matches.");
                push_std("lower", "string.lower(s)", "Lowercase copy of s.");
                push_std("upper", "string.upper(s)", "Uppercase copy of s.");
                push_std("len", "string.len(s)", "Byte length of s.");
                push_std("rep", "string.rep(s, n [, sep])", "Repeats string n times.");
                return serialize_completions(tok_prefix, rep_col1, cp.col_1based, items, max_items);
            }
            if (recv == "table") {
                push_std("insert", "table.insert(list, [pos,] value)", "Inserts element into array.");
                push_std("remove", "table.remove(list [, pos])", "Removes and returns element.");
                push_std("sort", "table.sort(list [, comp])", "Sorts list elements in-place.");
                push_std("concat", "table.concat(list [, sep [, i [, j]]])", "Joins array strings.");
                push_std("unpack", "table.unpack(list [, i [, j]])", "Returns elements as multiple values.");
                push_std("move", "table.move(a1, f, e, t [, a2])", "Copies range between tables.");
                return serialize_completions(tok_prefix, rep_col1, cp.col_1based, items, max_items);
            }
            if (recv == "utf8") {
                push_std("len", "utf8.len(s [, i [, j]])", "Counts UTF-8 codepoints.");
                push_std("codes", "utf8.codes(s)", "Iterates UTF-8 codepoints.");
                push_std("char", "utf8.char(...)", "Builds UTF-8 string from codepoints.");
                return serialize_completions(tok_prefix, rep_col1, cp.col_1based, items, max_items);
            }
            if (recv == "coroutine") {
                push_std("create", "coroutine.create(f)", "Creates a new coroutine.");
                push_std("resume", "coroutine.resume(co [, val1, ...])", "Resumes coroutine.");
                push_std("yield", "coroutine.yield(...)", "Suspends running coroutine.");
                push_std("status", "coroutine.status(co)", "Returns coroutine status string.");
                return serialize_completions(tok_prefix, rep_col1, cp.col_1based, items, max_items);
            }
        }
        auto emit_kind_list = [&](const std::string &kname) {
            std::string kl = ci_lower(kname);
            auto it = gs.lua_kind_members.find(kl);
            if (it != gs.lua_kind_members.end()) {
                for (size_t ci : it->second) {
                    const CiLuaCallable &c = gs.lua_callables[ci];
                    int boost = (sep == ':' && c.form == "method") ? 160 : 120;
                    if (c.on_kind == kl) boost += 25;
                    emit_lua_callable_candidate(c, in_client_hook, sep, tok_prefix, items, seen, boost);
                }
            }
        };
        auto emit_ns_list = [&](const std::string &ns_name) {
            auto it = gs.lua_ns_members.find(ci_lower(ns_name));
            if (it != gs.lua_ns_members.end()) {
                for (size_t ci : it->second) {
                    emit_lua_callable_candidate(gs.lua_callables[ci], in_client_hook, sep, tok_prefix, items, seen, 150);
                }
            }
        };
        auto emit_kit_list = [&](const std::string &kit_name) {
            auto it = gs.lua_kit_by_low.find(ci_lower(kit_name));
            if (it != gs.lua_kit_by_low.end()) {
                for (size_t ci : gs.lua_kits[it->second].root_callables) {
                    emit_lua_callable_candidate(gs.lua_callables[ci], in_client_hook, sep, tok_prefix, items, seen, 160);
                }
            }
        };

        if (rtype == "dual:hud") {
            emit_ns_list("hud");
            emit_kit_list("hud");
        } else if (ci_starts_with(rtype, "kit:")) {
            emit_kit_list(rtype.substr(4));
        } else if (ci_starts_with(rtype, "ns:")) {
            emit_ns_list(rtype.substr(3));
        } else if (ci_starts_with(rtype, "kind:")) {
            emit_kind_list(rtype.substr(5));
        } else if (ci_starts_with(rtype, "union:")) {
            std::string u = rtype.substr(6);
            size_t cm = u.find(',');
            if (cm != std::string::npos) {
                emit_kind_list(u.substr(0, cm));
                emit_kind_list(u.substr(cm + 1));
            }
        } else if (ci_starts_with(rtype, "kittype:")) {
            auto it = gs.lua_kit_type_members.find(rtype.substr(8));
            if (it != gs.lua_kit_type_members.end()) {
                for (size_t ci : it->second) {
                    emit_lua_callable_candidate(gs.lua_callables[ci], in_client_hook, sep, tok_prefix, items, seen, 150);
                }
            }
        } else if (ci_starts_with(rtype, "modlua:") && ctx) {
            std::shared_lock<std::shared_mutex> lk(ctx->mu);
            auto it = ctx->lua_modules_by_req.find(rtype.substr(7));
            if (it != ctx->lua_modules_by_req.end()) {
                for (const auto &ex : it->second.exports) {
                    std::string sig = recv + "." + ex.name + "(";
                    for (size_t pi = 0; pi < ex.params.size(); pi++) {
                        if (pi) sig += ", ";
                        sig += ex.params[pi];
                    }
                    sig += ")";
                    push_candidate(items, seen, tok_prefix, ex.name, ex.name, "function",
                                   sig, ex.doc, "SHARED", "MOD", "green", 180);
                }
            }
        } else if (sep == ':') {
            /* Unknown receiver with colon call: fall back to Entity root handle methods */
            emit_kind_list("entity");
        }
        return serialize_completions(tok_prefix, rep_col1, cp.col_1based, items, max_items);
    }

    /* Bare identifier completion: `api = 1`, namespaces (28), globals (17+), SDK kits (18), keywords */
    if (cp.line_1based <= 4) {
        push_candidate(items, seen, tok_prefix, "api", "api = 1", "keyword",
                       "Snapmap+ Lua v1 module header", "Required version header at the top of every mod entry script.",
                       "SHARED", "HEADER", "violet", 220);
    }
    for (const CiLuaNamespace &ns : gs.lua_namespaces) {
        if (!ns.is_global && ns.name != "hud" && ns.name != "cmd") continue;
        std::string tone, icon;
        ci_tone_icon_for_module(ns.module, tone, icon);
        push_candidate(items, seen, tok_prefix, ns.name, ns.name, "namespace",
                       "Engine namespace (" + ns.module + ")",
                       "Snapmap+ engine Lua namespace `" + ns.name + "`.",
                       "SHARED", "NS", tone, 140);
    }
    for (size_t gi : gs.lua_globals) {
        emit_lua_callable_candidate(gs.lua_callables[gi], in_client_hook, '.', tok_prefix, items, seen, 130);
    }
    for (const CiLuaKit &kt : gs.lua_kits) {
        push_candidate(items, seen, tok_prefix, kt.name,
                       "local " + kt.name + " = require(\"" + kt.name + "\")", "kit",
                       "require(\"" + kt.name + "\")", kt.doc, kt.realm, "KIT", kt.tone, 90);
    }
    static const char *const k_lua_kw[] = {
        "local", "function", "return", "if", "then", "elseif", "else", "for", "in",
        "while", "do", "repeat", "until", "end", "and", "or", "not", "true", "false", "nil", "require"
    };
    for (const char *kw : k_lua_kw) {
        push_candidate(items, seen, tok_prefix, kw, kw, "keyword", "Lua 5.4 keyword", "", "", "", "violet", 70);
    }
    /* Lua 5.4 standard library globals */
    static const char *const k_lua_std[] = {
        "pairs", "ipairs", "next", "pcall", "xpcall", "select", "tonumber", "tostring",
        "type", "assert", "error", "rawget", "rawset", "setmetatable", "getmetatable",
        "math", "string", "table", "utf8", "coroutine"
    };
    for (const char *sf : k_lua_std) {
        push_candidate(items, seen, tok_prefix, sf, sf, "function", "Lua 5.4 stdlib", "", "SHARED", "LUA", "teal", 85);
    }
    /* Extract current-buffer local variables and function definitions */
    if (!bounded.empty()) {
        size_t pos = 0;
        while (pos < bounded.size()) {
            size_t nl = bounded.find('\n', pos);
            std::string ln = (nl == std::string::npos) ? bounded.substr(pos) : bounded.substr(pos, nl - pos);
            pos = (nl == std::string::npos) ? bounded.size() : (nl + 1);
            std::string tl = ci_trim(ln);
            if (ci_starts_with(tl, "--")) continue;
            if (ci_starts_with(tl, "local function ")) {
                size_t p = 15;
                size_t e = p;
                while (e < tl.size() && is_lua_ident_ch(tl[e])) e++;
                if (e > p) {
                    std::string id = tl.substr(p, e - p);
                    push_candidate(items, seen, tok_prefix, id, id, "function", "local function", "Declared in this script.", "SHARED", "LOCAL", "gold", 175);
                }
            } else if (ci_starts_with(tl, "local ")) {
                size_t p = 6;
                while (p < tl.size() && (tl[p] == ' ' || tl[p] == '\t')) p++;
                size_t e = p;
                while (e < tl.size() && is_lua_ident_ch(tl[e])) e++;
                if (e > p) {
                    std::string id = tl.substr(p, e - p);
                    push_candidate(items, seen, tok_prefix, id, id, "variable", "local variable", "Declared in this script.", "SHARED", "LOCAL", "blue", 170);
                }
            } else if (ci_starts_with(tl, "function ")) {
                size_t p = 9;
                size_t e = p;
                while (e < tl.size() && (is_lua_ident_ch(tl[e]) || tl[e] == '.' || tl[e] == ':')) e++;
                if (e > p) {
                    std::string id = tl.substr(p, e - p);
                    push_candidate(items, seen, tok_prefix, id, id, "function", "script function", "Declared in this script.", "SHARED", "LOCAL", "gold", 165);
                }
            }
        }
    }
    return serialize_completions(tok_prefix, rep_col1, cp.col_1based, items, max_items);
}

/* =========================================================================
 * .map (Valve-220) & .json Context Autocomplete
 * ========================================================================= */

static char *complete_map(df_code_intel_ctx_t *ctx, const char *buffer_text,
                          const CursorPos &cp, int max_items)
{
    const GlobalSchema &gs = global_schema();
    std::vector<CompItem> items;
    std::unordered_set<std::string> seen;

    const std::string &lp = cp.line_prefix;
    /* Brush plane line starts with `(` -> after 3rd `)`, complete material paths! */
    std::string trimmed = ci_trim(lp);
    if (!trimmed.empty() && trimmed[0] == '(') {
        int closes = 0;
        for (char c : lp) if (c == ')') closes++;
        if (closes >= 3) {
            size_t ts = lp.size();
            while (ts > 0 && !std::isspace((unsigned char)lp[ts - 1]) && lp[ts - 1] != '"') ts--;
            std::string pfx = lp.substr(ts);
            add_asset_path_completions(ctx, "materials/", pfx, items, seen);
            return serialize_completions(pfx, (int)(ts + 1), cp.col_1based, items, max_items);
        }
    }

    /* Entity `"key" "value"` pair */
    int quotes = 0;
    size_t last_q = 0;
    for (size_t i = 0; i < lp.size(); i++) {
        if (lp[i] == '"') { quotes++; last_q = i; }
    }
    std::string pfx = (quotes % 2 == 1) ? lp.substr(last_q + 1) : "";
    int rep_col1 = (quotes % 2 == 1) ? (int)(last_q + 2) : cp.col_1based;

    if (quotes == 3) {
        /* Inside value quote `"key" "<cursor>"` */
        size_t q1 = lp.find('"');
        size_t q2 = (q1 != std::string::npos) ? lp.find('"', q1 + 1) : std::string::npos;
        std::string key = (q1 != std::string::npos && q2 != std::string::npos) ? ci_lower(lp.substr(q1 + 1, q2 - q1 - 1)) : "";
        if (key == "classname") {
            for (const CiFgdClass &fc : gs.fgd_classes) {
                push_candidate(items, seen, pfx, fc.classname, fc.classname, "classname",
                               "SnapmapPlus.fgd entity", fc.doc, "", "FGD", "rust", 180);
            }
        } else if (key == "env_decl") {
            add_asset_path_completions(ctx, "environments/", pfx, items, seen);
        } else if (key == "model") {
            add_asset_path_completions(ctx, "meshes/", pfx, items, seen);
        } else {
            add_asset_path_completions(ctx, "materials/", pfx, items, seen);
        }
    } else {
        /* Entity property key `"<cursor>"` */
        /* Scan nearby lines for `"classname" "<cls>"` */
        std::string bounded = make_bounded_prefix_slice(buffer_text, cp.offset);
        size_t last_brace = bounded.rfind('{');
        std::string ent_cls;
        if (last_brace != std::string::npos) {
            std::string ent_blk = bounded.substr(last_brace);
            size_t cn = ent_blk.find("\"classname\"");
            if (cn != std::string::npos) {
                size_t vq1 = ent_blk.find('"', cn + 11);
                size_t vq2 = (vq1 != std::string::npos) ? ent_blk.find('"', vq1 + 1) : std::string::npos;
                if (vq1 != std::string::npos && vq2 != std::string::npos) {
                    ent_cls = ci_lower(ent_blk.substr(vq1 + 1, vq2 - vq1 - 1));
                }
            }
        }
        if (!ent_cls.empty() && gs.fgd_by_low.count(ent_cls)) {
            const CiFgdClass &fc = gs.fgd_classes[gs.fgd_by_low.at(ent_cls)];
            for (const auto &f : fc.keys) {
                push_candidate(items, seen, pfx, f.name, f.name, "property",
                               fc.classname + " (" + f.val_type + ")", f.doc, "", "FGD", "teal", 160);
            }
        } else {
            for (const CiFgdClass &fc : gs.fgd_classes) {
                for (const auto &f : fc.keys) {
                    push_candidate(items, seen, pfx, f.name, f.name, "property",
                                   f.val_type, f.doc, "", "FGD", "teal", 110);
                }
            }
        }
    }
    return serialize_completions(pfx, rep_col1, cp.col_1based, items, max_items);
}

static char *complete_vmtr(df_code_intel_ctx_t *ctx, const CursorPos &cp, int max_items)
{
    std::vector<CompItem> items;
    std::unordered_set<std::string> seen;
    const std::string &lp = cp.line_prefix;

    int quotes = 0;
    size_t last_q = 0;
    for (size_t i = 0; i < lp.size(); i++) {
        if (lp[i] == '"') { quotes++; last_q = i; }
    }
    if (quotes % 2 == 1) {
        std::string pfx = lp.substr(last_q + 1);
        add_asset_path_completions(ctx, "textures/", pfx, items, seen);
        add_asset_path_completions(ctx, "materials/", pfx, items, seen);
        return serialize_completions(pfx, (int)(last_q + 2), cp.col_1based, items, max_items);
    }

    size_t ts = lp.size();
    while (ts > 0 && is_ident_ch(lp[ts - 1])) ts--;
    std::string pfx = lp.substr(ts);
    int rep_col1 = (int)(ts + 1);

    static const struct { const char *kw; const char *ins; const char *det; const char *doc; } k_vmtr_kw[] = {
        { "virtualtexture", "virtualtexture \"\"", "mega2 virtual texture", "Target .mega2 virtual texture page table." },
        { "material",       "material {\n    \n}", "VMTR surface block",   "Virtual material surface mapping block." },
        { "page",           "page 0",              "int",                  "Mega2 virtual texture page index." },
        { "scale",          "scale { 1, 1 }",      "vec2",                 "UV virtual page scale { u, v }." },
        { "offset",         "offset { 0, 0 }",     "vec2",                 "UV virtual page offset { u, v }." },
        { "albedo",         "albedo \"\"",         "Tex2D",                "Base color albedo layer source image." },
        { "normal",         "normal \"\"",         "Tex2D",                "Tangent-space normal layer source image." },
        { "specular",       "specular \"\"",       "Tex2D",                "Specular reflectance layer source image." },
        { "smoothness",     "smoothness \"\"",     "Tex2D / scalar",       "Smoothness layer source image or scalar." }
    };
    for (const auto &k : k_vmtr_kw) {
        push_candidate(items, seen, pfx, k.kw, k.ins, "keyword", k.det, k.doc, "", "VMTR", "violet", 160);
    }
    return serialize_completions(pfx, rep_col1, cp.col_1based, items, max_items);
}

static char *complete_json(df_code_intel_ctx_t *ctx, const std::string &rel_path,
                           const char *buffer_text, const CursorPos &cp,
                           const char *active_rig_rel_opt, int max_items)
{
    (void)buffer_text;
    const GlobalSchema &gs = global_schema();
    std::vector<CompItem> items;
    std::unordered_set<std::string> seen;

    std::string rel_low = ci_lower(ci_to_forward(rel_path));
    std::string fn = ci_file_name_low(rel_path);
    std::string ext = ci_file_ext_low(rel_path);
    std::string target_schema = fn;
    if (ext == ".md6rig") target_schema = "md6rig";
    else if (ci_starts_with(rel_low, "fonts/") && ext == ".json") target_schema = "font.json";

    const CiJsonSchema *matched = nullptr;
    for (const auto &js : gs.json_schemas) {
        if (ci_lower(js.name) == target_schema) { matched = &js; break; }
    }

    const std::string &lp = cp.line_prefix;
    int quotes = 0;
    size_t last_q = 0;
    for (size_t i = 0; i < lp.size(); i++) {
        if (lp[i] == '"') { quotes++; last_q = i; }
    }
    bool in_q = (quotes % 2 == 1);
    std::string pfx = in_q ? lp.substr(last_q + 1) : "";
    int rep_col1 = in_q ? (int)(last_q + 2) : cp.col_1based;
    std::string before_val = lp.substr(0, in_q ? last_q : lp.size());
    size_t colon_pos = before_val.rfind(':');
    bool after_colon = (colon_pos != std::string::npos);

    if (after_colon && in_q) {
        if (ci_starts_with(pfx, "#")) {
            add_lang_string_completions(ctx, pfx, items, seen);
            return serialize_completions(pfx, rep_col1, cp.col_1based, items, max_items);
        }
        /* Extract JSON property key before ':' */
        std::string key_part = before_val.substr(0, colon_pos);
        size_t kq2 = key_part.rfind('"');
        size_t kq1 = (kq2 != std::string::npos && kq2 > 0) ? key_part.rfind('"', kq2 - 1) : std::string::npos;
        std::string jkey = (kq1 != std::string::npos && kq2 != std::string::npos)
                         ? ci_lower(key_part.substr(kq1 + 1, kq2 - kq1 - 1))
                         : std::string();
        if (ext == ".md6rig" && (jkey == "joint" || jkey == "parentjoint")) {
            std::string rig_target = (active_rig_rel_opt && active_rig_rel_opt[0])
                                   ? std::string(active_rig_rel_opt)
                                   : find_fallback_mod_rig_path(ctx);
            RigSymbolSet rig;
            if (!rig_target.empty() && ci_extract_rig_symbols(ctx, rig_target, rig) && rig.ok) {
                for (const auto &jt : rig.joints) {
                    std::string det = "bone #" + std::to_string(jt.index) +
                                      (jt.parent_name.empty() ? " (root)" : (" (parent: " + jt.parent_name + ")"));
                    push_candidate(items, seen, pfx, jt.name, jt.name, "joint",
                                   det, "MD6 skeleton joint in " + rig.skel_path,
                                   "", "JOINT", "green", 210);
                }
                if (!items.empty()) {
                    return serialize_completions(pfx, rep_col1, cp.col_1based, items, max_items);
                }
            }
        }
        add_asset_path_completions(ctx, "", pfx, items, seen);
        return serialize_completions(pfx, rep_col1, cp.col_1based, items, max_items);
    }

    if (matched) {
        for (const auto &f : matched->root_keys) {
            std::string ins = in_q ? f.name : ("\"" + f.name + "\": ");
            push_candidate(items, seen, pfx, f.name, ins, "property",
                           matched->name + " (" + f.val_type + ")", f.doc,
                           "", f.required ? "REQ" : "JSON", "teal", f.required ? 170 : 130);
        }
        for (const auto &nkv : matched->nested_keys) {
            for (const auto &f : nkv.second) {
                std::string ins = in_q ? f.name : ("\"" + f.name + "\": ");
                push_candidate(items, seen, pfx, f.name, ins, "property",
                               nkv.first + "." + f.name, f.doc, "", "JSON", "blue", 110);
            }
        }
    }
    return serialize_completions(pfx, rep_col1, cp.col_1based, items, max_items);
}

/* =========================================================================
 * Parameter Signature Help & Hover Documentation
 * ========================================================================= */

static const CiLuaCallable *resolve_lua_callable_expr(const df_code_intel_ctx_t *ctx,
                                                      const std::string &bounded_prefix,
                                                      const std::string &callee_expr)
{
    const GlobalSchema &gs = global_schema();
    std::string cl = ci_lower(ci_trim(callee_expr));
    auto direct = gs.lua_callable_by_expr_low.find(cl);
    if (direct != gs.lua_callable_by_expr_low.end()) {
        return &gs.lua_callables[direct->second];
    }
    size_t sep = callee_expr.find_first_of(".:");
    if (sep == std::string::npos) return nullptr;
    std::string recv = ci_trim(callee_expr.substr(0, sep));
    std::string mem = ci_lower(ci_trim(callee_expr.substr(sep + 1)));
    if (recv == "on") {
        auto hit = gs.lua_hook_by_low.find(mem);
        if (hit != gs.lua_hook_by_low.end()) return &gs.lua_callables[hit->second];
    }

    std::string rtype = ci_infer_lua_receiver_type(ctx, bounded_prefix, bounded_prefix.size(), recv, nullptr, callee_expr[sep]);
    auto search_list = [&](const std::vector<size_t> &vec) -> const CiLuaCallable * {
        for (size_t ci : vec) {
            if (ci_lower(gs.lua_callables[ci].name) == mem) return &gs.lua_callables[ci];
        }
        return nullptr;
    };

    if (rtype == "dual:hud") {
        if (gs.lua_ns_members.count("hud")) {
            if (const auto *h = search_list(gs.lua_ns_members.at("hud"))) return h;
        }
        if (gs.lua_kit_by_low.count("hud")) {
            if (const auto *h = search_list(gs.lua_kits[gs.lua_kit_by_low.at("hud")].root_callables)) return h;
        }
    } else if (ci_starts_with(rtype, "kit:")) {
        auto it = gs.lua_kit_by_low.find(ci_lower(rtype.substr(4)));
        if (it != gs.lua_kit_by_low.end()) return search_list(gs.lua_kits[it->second].root_callables);
    } else if (ci_starts_with(rtype, "ns:")) {
        auto it = gs.lua_ns_members.find(ci_lower(rtype.substr(3)));
        if (it != gs.lua_ns_members.end()) return search_list(it->second);
    } else if (ci_starts_with(rtype, "kind:")) {
        auto it = gs.lua_kind_members.find(ci_lower(rtype.substr(5)));
        if (it != gs.lua_kind_members.end()) return search_list(it->second);
    } else if (ci_starts_with(rtype, "union:")) {
        std::string u = rtype.substr(6);
        size_t cm = u.find(',');
        if (cm != std::string::npos) {
            auto it1 = gs.lua_kind_members.find(u.substr(0, cm));
            if (it1 != gs.lua_kind_members.end()) {
                if (const auto *h = search_list(it1->second)) return h;
            }
            auto it2 = gs.lua_kind_members.find(u.substr(cm + 1));
            if (it2 != gs.lua_kind_members.end()) {
                if (const auto *h = search_list(it2->second)) return h;
            }
        }
    } else if (ci_starts_with(rtype, "kittype:")) {
        auto it = gs.lua_kit_type_members.find(rtype.substr(8));
        if (it != gs.lua_kit_type_members.end()) return search_list(it->second);
    }
    /* Fallback: scan entity handle methods */
    if (gs.lua_kind_members.count("entity")) {
        return search_list(gs.lua_kind_members.at("entity"));
    }
    return nullptr;
}

} /* namespace dfci */

/* =========================================================================
 * Public C Entry Points (Bootstrap, Complete, Signature, Hover)
 * ========================================================================= */

extern "C" char *df_code_intel_bootstrap_json(df_code_intel_ctx_t *ctx)
{
    (void)ctx;
    const dfci::GlobalSchema &gs = dfci::global_schema();
    df_jbuf_t b;
    df_jbuf_init(&b);

    df_jbuf_raw(&b, "{\"ok\":true,\"bootstrap\":false,\"schemaVersion\":\"doomforge.codeintel/8.1\"");
    df_jbuf_printf(&b, ",\"declTypeCount\":%d,\"runtimeDeclTypeCount\":%d,\"totalDeclTypeCount\":%zu",
                   gs.shipped_263_count, gs.runtime_254_count, gs.decl_types.size());
    df_jbuf_printf(&b, ",\"rttiStructCount\":%d,\"rttiFieldCount\":%d,\"rttiEnumCount\":%d,\"rttiEnumValueCount\":%d",
                   dfci::rtti_struct_count(), dfci::rtti_field_count(),
                   dfci::rtti_enum_count(), dfci::rtti_enum_value_count());
    df_jbuf_printf(&b, ",\"customGrammarCount\":%zu,\"archetypeCount\":%zu,\"superScriptClassCount\":%zu",
                   gs.custom_grammars.size(), gs.archetypes.size(), gs.superscript_classes.size());
    df_jbuf_raw(&b, ",\"luaSource\":"); df_jbuf_str(&b, gs.lua_source.c_str());
    df_jbuf_printf(&b, ",\"luaApiFileCount\":%d,\"luaExplicitApiRows\":%d,\"luaCallableCount\":%d,\"handleKindCount\":%zu,\"kitCount\":%zu",
                   gs.lua_api_file_count, gs.lua_explicit_api_rows, gs.lua_expanded_callable_count,
                   gs.lua_kinds.size(), gs.lua_kits.size());

    /* Complete Archetypes Catalog for zero-duplication JS hydration */
    df_jbuf_raw(&b, ",\"archetypes\":[");
    for (size_t i = 0; i < gs.archetypes.size(); i++) {
        const auto &a = gs.archetypes[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"id\":"); df_jbuf_str(&b, a.name.c_str());
        df_jbuf_raw(&b, ",\"name\":"); df_jbuf_str(&b, a.name.c_str());
        df_jbuf_raw(&b, ",\"tier\":"); df_jbuf_str(&b, a.tier.c_str());
        df_jbuf_raw(&b, ",\"folderHint\":"); df_jbuf_str(&b, a.folder_hint.c_str());
        df_jbuf_raw(&b, ",\"folder\":"); df_jbuf_str(&b, a.folder_hint.c_str());
        df_jbuf_raw(&b, ",\"loweredClass\":"); df_jbuf_str(&b, a.lowered_class.c_str());
        df_jbuf_raw(&b, ",\"baseDecl\":"); df_jbuf_str(&b, a.base_decl.c_str());
        df_jbuf_raw(&b, ",\"tone\":"); df_jbuf_str(&b, a.tone.c_str());
        df_jbuf_raw(&b, ",\"icon\":"); df_jbuf_str(&b, a.icon.c_str());
        df_jbuf_raw(&b, ",\"doc\":"); df_jbuf_str(&b, a.doc.c_str());
        df_jbuf_raw(&b, ",\"snippet\":"); df_jbuf_str(&b, a.snippet.c_str());
        df_jbuf_raw(&b, ",\"keys\":[");
        for (size_t fi = 0; fi < a.fields.size(); fi++) {
            if (fi) df_jbuf_raw(&b, ",");
            df_jbuf_str(&b, a.fields[fi].name.c_str());
        }
        df_jbuf_raw(&b, "],\"subBlocks\":[");
        for (size_t si = 0; si < a.sub_blocks.size(); si++) {
            if (si) df_jbuf_raw(&b, ",");
            df_jbuf_str(&b, a.sub_blocks[si].name.c_str());
        }
        df_jbuf_raw(&b, "]}");
    }
    df_jbuf_raw(&b, "]");

    /* 12 Custom Grammars */
    df_jbuf_raw(&b, ",\"customGrammars\":[");
    for (size_t i = 0; i < gs.custom_grammars.size(); i++) {
        const auto &cg = gs.custom_grammars[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_printf(&b, "{\"id\":%u,\"name\":", (unsigned)cg.id);
        df_jbuf_str(&b, cg.name.c_str());
        df_jbuf_raw(&b, ",\"folder\":"); df_jbuf_str(&b, cg.folder_hint.c_str());
        df_jbuf_raw(&b, "}");
    }
    df_jbuf_raw(&b, "]");

    /* Shipped + Supplemental DOOM 2016 idDeclRenderParm Catalog */
    df_jbuf_raw(&b, ",\"renderParms\":[");
    for (size_t i = 0; i < gs.render_parms.size(); i++) {
        const auto &rp = gs.render_parms[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"name\":"); df_jbuf_str(&b, rp.name.c_str());
        df_jbuf_raw(&b, ",\"kind\":"); df_jbuf_str(&b, rp.kind.c_str());
        df_jbuf_raw(&b, ",\"defVal\":"); df_jbuf_str(&b, rp.def_val.c_str());
        df_jbuf_raw(&b, "}");
    }
    df_jbuf_raw(&b, "]");

    /* 28 Lua Namespaces */
    df_jbuf_raw(&b, ",\"luaNamespaces\":[");
    for (size_t i = 0; i < gs.lua_namespaces.size(); i++) {
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_str(&b, gs.lua_namespaces[i].name.c_str());
    }
    df_jbuf_raw(&b, "]");

    /* 18 Lua SDK Kits */
    df_jbuf_raw(&b, ",\"luaKits\":[");
    for (size_t i = 0; i < gs.lua_kits.size(); i++) {
        const auto &kt = gs.lua_kits[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"name\":"); df_jbuf_str(&b, kt.name.c_str());
        df_jbuf_raw(&b, ",\"module\":"); df_jbuf_str(&b, kt.module_cls.c_str());
        df_jbuf_raw(&b, ",\"realm\":"); df_jbuf_str(&b, kt.realm.c_str());
        df_jbuf_raw(&b, ",\"tone\":"); df_jbuf_str(&b, kt.tone.c_str());
        df_jbuf_printf(&b, ",\"functions\":%zu}", kt.root_callables.size());
    }
    df_jbuf_raw(&b, "]");

    /* 27 Handle Kinds */
    df_jbuf_raw(&b, ",\"handleKinds\":[");
    for (size_t i = 0; i < gs.lua_kinds.size(); i++) {
        const auto &kd = gs.lua_kinds[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"name\":"); df_jbuf_str(&b, kd.name.c_str());
        df_jbuf_raw(&b, ",\"luaName\":"); df_jbuf_str(&b, kd.lua_name.c_str());
        df_jbuf_raw(&b, ",\"parent\":"); df_jbuf_str(&b, kd.parent.c_str());
        df_jbuf_raw(&b, ",\"cppClass\":"); df_jbuf_str(&b, kd.cpp_class.c_str());
        df_jbuf_raw(&b, ",\"varHint\":"); df_jbuf_str(&b, kd.var_hint.c_str());
        df_jbuf_raw(&b, "}");
    }
    df_jbuf_raw(&b, "]");

    /* 90 Hooks */
    df_jbuf_raw(&b, ",\"luaHooks\":[");
    for (size_t i = 0; i < gs.lua_hooks.size(); i++) {
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_str(&b, gs.lua_callables[gs.lua_hooks[i]].name.c_str());
    }
    df_jbuf_raw(&b, "]");

    /* Map FGD Classnames */
    df_jbuf_raw(&b, ",\"mapClassnames\":[");
    for (size_t i = 0; i < gs.fgd_classes.size(); i++) {
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_str(&b, gs.fgd_classes[i].classname.c_str());
    }
    df_jbuf_raw(&b, "]");

    /* Decl Types Summary */
    df_jbuf_raw(&b, ",\"declTypes\":[");
    for (size_t i = 0; i < gs.decl_types.size(); i++) {
        const auto &dt = gs.decl_types[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"key\":"); df_jbuf_str(&b, dt.key.c_str());
        df_jbuf_raw(&b, ",\"canon\":"); df_jbuf_str(&b, dt.canon.c_str());
        df_jbuf_raw(&b, ",\"cppStruct\":"); df_jbuf_str(&b, dt.cpp_struct.c_str());
        df_jbuf_raw(&b, ",\"policy\":"); df_jbuf_str(&b, dt.policy_str());
        df_jbuf_printf(&b, ",\"customGrammar\":%u,\"shipped263\":%s,\"runtime254\":%s}",
                       (unsigned)dt.custom_grammar,
                       dt.in_shipped_263 ? "true" : "false",
                       dt.in_runtime_254 ? "true" : "false");
    }
    df_jbuf_raw(&b, "]");
    /* Full Lua API Tables (namespaces + SDK kits) and Handle Methods/Parents
     * so the editor hydrates hover, signature help, and client-hook lint strictly
     * from the single C++ GlobalSchema without duplicating API lists in JS. */
    auto emit_lua_member_arr = [&](const std::vector<size_t> &indices) {
        std::unordered_set<std::string> seen;
        bool first = true;
        df_jbuf_raw(&b, "[");
        for (size_t idx : indices) {
            if (idx >= gs.lua_callables.size()) continue;
            const auto &c = gs.lua_callables[idx];
            std::string mname = c.name;
            size_t dot = mname.rfind('.');
            if (dot != std::string::npos && dot + 1 < mname.size()) mname = mname.substr(dot + 1);
            if (mname.empty() || !seen.insert(mname).second) continue;
            if (!first) df_jbuf_raw(&b, ",");
            first = false;
            std::string sig = c.signature_label.empty() ? c.full_expr : c.signature_label;
            std::string realm = c.realm.empty() ? "SHARED" : c.realm;
            std::string ret;
            for (size_t ri = 0; ri < c.returns.size(); ri++) {
                if (ri) ret += ", ";
                ret += c.returns[ri];
            }
            if (ret.empty()) ret = "nil";
            df_jbuf_raw(&b, "{\"name\":"); df_jbuf_str(&b, mname.c_str());
            df_jbuf_raw(&b, ",\"sig\":"); df_jbuf_str(&b, sig.c_str());
            df_jbuf_raw(&b, ",\"realm\":"); df_jbuf_str(&b, realm.c_str());
            df_jbuf_raw(&b, ",\"ret\":"); df_jbuf_str(&b, ret.c_str());
            df_jbuf_raw(&b, ",\"doc\":"); df_jbuf_str(&b, c.doc.c_str());
            df_jbuf_raw(&b, ",\"params\":[");
            for (size_t pi = 0; pi < c.params.size(); pi++) {
                const auto &p = c.params[pi];
                if (pi) df_jbuf_raw(&b, ",");
                std::string ptype = p.type.empty() ? "any" : p.type;
                std::string plabel = p.name + (p.optional ? "?: " : ": ") + ptype;
                df_jbuf_raw(&b, "{\"name\":"); df_jbuf_str(&b, p.name.c_str());
                df_jbuf_raw(&b, ",\"label\":"); df_jbuf_str(&b, plabel.c_str());
                df_jbuf_raw(&b, ",\"doc\":"); df_jbuf_str(&b, p.doc.c_str());
                df_jbuf_raw(&b, "}");
            }
            df_jbuf_raw(&b, "]}");
        }
        df_jbuf_raw(&b, "]");
    };

    struct LuaTblEntry {
        std::string tone = "blue";
        std::string icon = "braces";
        std::string doc;
        std::vector<size_t> members;
    };
    std::map<std::string, LuaTblEntry> api_tables;
    for (const auto &ns : gs.lua_namespaces) {
        if (ns.name.empty()) continue;
        LuaTblEntry &e = api_tables[ns.name];
        if (!ns.doc.empty()) e.doc = ns.doc;
        auto it = gs.lua_ns_members.find(dfci::ci_lower(ns.name));
        if (it != gs.lua_ns_members.end()) {
            for (size_t idx : it->second) {
                e.members.push_back(idx);
                if (idx < gs.lua_callables.size()) {
                    const auto &c = gs.lua_callables[idx];
                    if (e.tone == "blue" && !c.tone.empty()) e.tone = c.tone;
                    if (e.icon == "braces" && !c.icon.empty()) e.icon = c.icon;
                }
            }
        }
        if (dfci::ci_lower(ns.name) == "on") {
            for (size_t idx : gs.lua_hooks) e.members.push_back(idx);
        }
    }
    for (const auto &kt : gs.lua_kits) {
        if (kt.name.empty()) continue;
        LuaTblEntry &e = api_tables[kt.name];
        if (!kt.tone.empty()) e.tone = kt.tone;
        if (!kt.icon.empty()) e.icon = kt.icon;
        if (!kt.doc.empty()) e.doc = kt.doc;
        for (size_t idx : kt.root_callables) e.members.push_back(idx);
    }

    df_jbuf_raw(&b, ",\"luaApiTables\":{");
    bool first_tbl = true;
    for (const auto &kv : api_tables) {
        if (!first_tbl) df_jbuf_raw(&b, ",");
        first_tbl = false;
        df_jbuf_str(&b, kv.first.c_str());
        df_jbuf_raw(&b, ":{\"tone\":"); df_jbuf_str(&b, kv.second.tone.empty() ? "blue" : kv.second.tone.c_str());
        df_jbuf_raw(&b, ",\"icon\":"); df_jbuf_str(&b, kv.second.icon.empty() ? "braces" : kv.second.icon.c_str());
        df_jbuf_raw(&b, ",\"doc\":"); df_jbuf_str(&b, kv.second.doc.c_str());
        df_jbuf_raw(&b, ",\"members\":");
        emit_lua_member_arr(kv.second.members);
        df_jbuf_raw(&b, "}");
    }
    df_jbuf_raw(&b, "}");

    df_jbuf_raw(&b, ",\"handleParents\":{");
    bool first_hp = true;
    for (const auto &kd : gs.lua_kinds) {
        if (kd.lua_name.empty()) continue;
        if (!first_hp) df_jbuf_raw(&b, ",");
        first_hp = false;
        df_jbuf_str(&b, kd.lua_name.c_str());
        df_jbuf_raw(&b, ":[");
        if (kd.chain.empty()) {
            df_jbuf_str(&b, kd.lua_name.c_str());
        } else {
            for (size_t ci = 0; ci < kd.chain.size(); ci++) {
                if (ci) df_jbuf_raw(&b, ",");
                auto kit = gs.lua_kind_by_low.find(dfci::ci_lower(kd.chain[ci]));
                if (kit != gs.lua_kind_by_low.end() && kit->second < gs.lua_kinds.size() &&
                    !gs.lua_kinds[kit->second].lua_name.empty()) {
                    df_jbuf_str(&b, gs.lua_kinds[kit->second].lua_name.c_str());
                } else {
                    df_jbuf_str(&b, kd.chain[ci].c_str());
                }
            }
        }
        df_jbuf_raw(&b, "]");
    }
    df_jbuf_raw(&b, "}");

    df_jbuf_raw(&b, ",\"handleMethods\":{");
    bool first_hm = true;
    for (const auto &kd : gs.lua_kinds) {
        if (kd.lua_name.empty()) continue;
        if (!first_hm) df_jbuf_raw(&b, ",");
        first_hm = false;
        df_jbuf_str(&b, kd.lua_name.c_str());
        df_jbuf_raw(&b, ":");
        auto mit = gs.lua_kind_members.find(dfci::ci_lower(kd.name));
        if (mit != gs.lua_kind_members.end()) emit_lua_member_arr(mit->second);
        else df_jbuf_raw(&b, "[]");
    }
    df_jbuf_raw(&b, "}");

    df_jbuf_raw(&b, "}");

    return b.p ? b.p : dfci::ci_strdup("{\"ok\":false}");
}

extern "C" char *df_code_intel_complete_json(df_code_intel_ctx_t *ctx,
                                             const char *rel_path,
                                             const char *buffer_text,
                                             int line_1based,
                                             int col_1based,
                                             const char *active_rig_rel_opt,
                                             int max_items)
{
    std::string rel = rel_path ? dfci::ci_to_forward(rel_path) : "untitled.decl";
    const char *buf = buffer_text ? buffer_text : "";
    dfci::CursorPos cp = dfci::locate_cursor(buf, line_1based, col_1based);
    std::string ext = dfci::ci_file_ext_low(rel);

    if (ext == ".lua") {
        return dfci::complete_lua(ctx, buf, cp, max_items);
    }
    if (ext == ".map") {
        return dfci::complete_map(ctx, buf, cp, max_items);
    }
    if (ext == ".json" || ext == ".md6rig") {
        return dfci::complete_json(ctx, rel, buf, cp, active_rig_rel_opt, max_items);
    }
    if (ext == ".vmtr") {
        return dfci::complete_vmtr(ctx, cp, max_items);
    }
    if (ext == ".lang") {
        std::vector<dfci::CompItem> items;
        std::unordered_set<std::string> seen;
        const std::string &lp = cp.line_prefix;
        size_t q = lp.rfind('"');
        std::string pfx = (q != std::string::npos) ? lp.substr(q + 1) : "";
        int rep = (q != std::string::npos) ? (int)(q + 2) : cp.col_1based;
        dfci::add_lang_string_completions(ctx, pfx, items, seen);
        return dfci::serialize_completions(pfx, rep, cp.col_1based, items, max_items);
    }
    return dfci::complete_decl(ctx, rel, buf, cp, active_rig_rel_opt, max_items);
}

extern "C" char *df_code_intel_signature_json(df_code_intel_ctx_t *ctx,
                                              const char *rel_path,
                                              const char *buffer_text,
                                              int line_1based,
                                              int col_1based)
{
    (void)rel_path;
    const char *buf = buffer_text ? buffer_text : "";
    dfci::CursorPos cp = dfci::locate_cursor(buf, line_1based, col_1based);
    std::string bounded = dfci::make_bounded_prefix_slice(buf, cp.offset);

    /* Walk forwards over `bounded` tracking comments, strings (including unclosed strings!),
     * nested `{...}` / `[...]` / `(...)`, and top-level commas per open call frame. */
    struct SigCallFrame {
        size_t open_paren = 0;
        int commas = 0;
        int brace_depth = 0;
        int bracket_depth = 0;
    };
    std::vector<SigCallFrame> frames;
    bool in_q = false;
    char q_ch = '"';
    for (size_t i = 0; i < bounded.size(); i++) {
        char c = bounded[i];
        if (in_q) {
            if (c == '\\' && i + 1 < bounded.size()) { i++; continue; }
            if (c == q_ch || c == '\n') in_q = false;
            continue;
        }
        if (c == '-' && i + 1 < bounded.size() && bounded[i + 1] == '-') {
            while (i < bounded.size() && bounded[i] != '\n') i++;
            continue;
        }
        if (c == '"' || c == '\'') {
            in_q = true;
            q_ch = c;
            continue;
        }
        if (c == '(') {
            SigCallFrame f;
            f.open_paren = i;
            frames.push_back(f);
        } else if (c == ')') {
            if (!frames.empty()) frames.pop_back();
        } else if (!frames.empty()) {
            SigCallFrame &top = frames.back();
            if (c == '{') top.brace_depth++;
            else if (c == '}' && top.brace_depth > 0) top.brace_depth--;
            else if (c == '[') top.bracket_depth++;
            else if (c == ']' && top.bracket_depth > 0) top.bracket_depth--;
            else if (c == ',' && top.brace_depth == 0 && top.bracket_depth == 0) {
                top.commas++;
            }
        }
    }

    if (frames.empty()) {
        return dfci::ci_strdup("{\"ok\":true,\"activeSig\":0,\"activeParam\":0,\"signatures\":[]}");
    }
    size_t open_paren = frames.back().open_paren;
    int active_param = frames.back().commas;

    /* Extract `recv:method` or `ns.fn` before `open_paren` */
    size_t ce = open_paren;
    while (ce > 0 && std::isspace((unsigned char)bounded[ce - 1])) ce--;
    size_t cs = ce;
    while (cs > 0 && (dfci::is_lua_ident_ch(bounded[cs - 1]) || bounded[cs - 1] == '.' || bounded[cs - 1] == ':')) {
        cs--;
    }
    std::string callee = bounded.substr(cs, ce - cs);
    const dfci::CiLuaCallable *hit = dfci::resolve_lua_callable_expr(ctx, bounded.substr(0, cs), callee);
    if (!hit) {
        return dfci::ci_strdup("{\"ok\":true,\"activeSig\":0,\"activeParam\":0,\"signatures\":[]}");
    }

    const auto &plist = (hit->form == "hook" && hit->params.empty()) ? hit->hook_handler_params : hit->params;
    if (!plist.empty() && active_param >= (int)plist.size() && plist.back().name == "...") {
        active_param = (int)plist.size() - 1;
    }

    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_printf(&b, "{\"ok\":true,\"activeSig\":0,\"activeParam\":%d,\"signatures\":[{\"label\":", active_param);
    df_jbuf_str(&b, hit->signature_label.c_str());
    df_jbuf_raw(&b, ",\"realm\":"); df_jbuf_str(&b, hit->realm.c_str());
    df_jbuf_raw(&b, ",\"doc\":"); df_jbuf_str(&b, hit->doc.c_str());
    df_jbuf_raw(&b, ",\"params\":[");
    for (size_t i = 0; i < plist.size(); i++) {
        const auto &p = plist[i];
        if (i) df_jbuf_raw(&b, ",");
        std::string plab = p.name + (p.optional ? "?: " : ": ") + p.type;
        df_jbuf_raw(&b, "{\"label\":"); df_jbuf_str(&b, plab.c_str());
        df_jbuf_raw(&b, ",\"name\":"); df_jbuf_str(&b, p.name.c_str());
        df_jbuf_raw(&b, ",\"type\":"); df_jbuf_str(&b, p.type.c_str());
        df_jbuf_raw(&b, ",\"optional\":"); df_jbuf_bool(&b, p.optional ? 1 : 0);
        df_jbuf_raw(&b, ",\"doc\":"); df_jbuf_str(&b, p.doc.c_str());
        df_jbuf_raw(&b, "}");
    }
    df_jbuf_raw(&b, "]}]}");
    return b.p ? b.p : dfci::ci_strdup("{\"ok\":true,\"activeSig\":0,\"activeParam\":0,\"signatures\":[]}");
}

extern "C" char *df_code_intel_hover_json(df_code_intel_ctx_t *ctx,
                                          const char *rel_path,
                                          const char *buffer_text,
                                          int line_1based,
                                          int col_1based)
{
    const dfci::GlobalSchema &gs = dfci::global_schema();
    std::string rel = rel_path ? dfci::ci_to_forward(rel_path) : "untitled.decl";
    const char *buf = buffer_text ? buffer_text : "";
    dfci::CursorPos cp = dfci::locate_cursor(buf, line_1based, col_1based);
    std::string ext = dfci::ci_file_ext_low(rel);
    const std::string &ln = cp.full_line;
    size_t col0 = (size_t)(cp.col_1based - 1);
    if (col0 > ln.size()) col0 = ln.size();

    /* 0. Fast .fga 3D fluid vector-field grid hover readout */
    if (ext == ".fga") {
        int rx = 0, ry = 0, rz = 0;
        double minx = 0, miny = 0, minz = 0, maxx = 0, maxy = 0, maxz = 0;
        const char *p = buf;
        const char *nl1 = std::strchr(p, '\n');
        if (sscanf_s(p, " %d , %d , %d", &rx, &ry, &rz) == 3 && rx > 0 && ry > 0 && rz > 0 && nl1) {
            const char *p2 = nl1 + 1;
            const char *nl2 = std::strchr(p2, '\n');
            sscanf_s(p2, " %lf , %lf , %lf", &minx, &miny, &minz);
            if (nl2) sscanf_s(nl2 + 1, " %lf , %lf , %lf", &maxx, &maxy, &maxz);
            long long voxels = (long long)rx * (long long)ry * (long long)rz;
            char title[128], sub[160], body[320];
            std::snprintf(title, sizeof(title), "idVectorFieldResource (%d x %d x %d)", rx, ry, rz);
            std::snprintf(sub, sizeof(sub), "%lld voxels (%lld float values)", voxels, voxels * 3LL);
            std::snprintf(body, sizeof(body),
                          "DOOM 2016 GPU particle turbulence 3D vector field (.fga). Grid resolution: %d x %d x %d (%lld voxels). AABB: (%.2f, %.2f, %.2f) .. (%.2f, %.2f, %.2f).",
                          rx, ry, rz, voxels, minx, miny, minz, maxx, maxy, maxz);
            df_jbuf_t b;
            df_jbuf_init(&b);
            df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":"); df_jbuf_str(&b, title);
            df_jbuf_raw(&b, ",\"subtitle\":"); df_jbuf_str(&b, sub);
            df_jbuf_raw(&b, ",\"realm\":\"\",\"body\":"); df_jbuf_str(&b, body);
            df_jbuf_raw(&b, "}");
            return b.p;
        }
    }

    /* 1. Check if pointer dwells inside a quoted string `"..."` (Asset / Rig / Require hover) */
    bool in_q = false;
    size_t q_start = 0, q_end = 0;
    for (size_t i = 0; i < ln.size(); i++) {
        if (ln[i] == '"' || ln[i] == '\'') {
            char qc = ln[i];
            size_t j = i + 1;
            while (j < ln.size()) {
                if (ln[j] == '\\' && j + 1 < ln.size()) { j += 2; continue; }
                if (ln[j] == qc) break;
                j++;
            }
            if (col0 >= i && col0 <= j && j > i + 1) {
                in_q = true;
                q_start = i + 1;
                q_end = j;
                break;
            }
            i = j;
        }
    }

    if (in_q) {
        std::string quoted = dfci::ci_to_forward(ln.substr(q_start, q_end - q_start));
        /* Check #str_* localized string key */
        if (dfci::ci_starts_with_ci(quoted, "#str_")) {
            std::string qlow = dfci::ci_lower(quoted);
            if (ctx) {
                std::shared_lock<std::shared_mutex> lk(ctx->mu);
                auto mit = ctx->mod_string_by_low.find(qlow);
                if (mit != ctx->mod_string_by_low.end()) {
                    const auto &se = ctx->mod_strings[mit->second];
                    df_jbuf_t b;
                    df_jbuf_init(&b);
                    df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":"); df_jbuf_str(&b, se.key.c_str());
                    df_jbuf_raw(&b, ",\"subtitle\":"); df_jbuf_str(&b, ("Mod String (" + se.rel_path + ")").c_str());
                    df_jbuf_raw(&b, ",\"realm\":\"\",\"body\":"); df_jbuf_str(&b, ("\"" + se.value + "\"").c_str());
                    df_jbuf_raw(&b, "}");
                    return b.p;
                }
            }
            auto sit = gs.builtin_snap_string_by_low.find(qlow);
            if (sit != gs.builtin_snap_string_by_low.end()) {
                const auto &se = gs.builtin_snap_strings[sit->second];
                df_jbuf_t b;
                df_jbuf_init(&b);
                df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":"); df_jbuf_str(&b, se.key.c_str());
                df_jbuf_raw(&b, ",\"subtitle\":\"DOOM 2016 SnapMap Localization Key\",\"realm\":\"\",\"body\":");
                df_jbuf_str(&b, se.value.c_str());
                df_jbuf_raw(&b, "}");
                return b.p;
            }
        }

        /* Check DOOM 2016 idDeclRenderParm inside `parm = "<name>"` */
        if (ext != ".lua" && quoted.find('/') == std::string::npos) {
            std::string before_q = dfci::ci_trim(ln.substr(0, q_start > 0 ? q_start - 1 : 0));
            if (!before_q.empty() && before_q.back() == '=') {
                before_q.pop_back();
                before_q = dfci::ci_trim(before_q);
            }
            size_t sp = before_q.find_last_of(" \t{;");
            std::string lhs_k = (sp == std::string::npos) ? before_q : before_q.substr(sp + 1);
            if (_stricmp(lhs_k.c_str(), "parm") == 0) {
                dfci::CiRenderParm rp;
                bool ok_rp = false;
                {
                    std::shared_lock<std::shared_mutex> lk;
                    if (ctx) lk = std::shared_lock<std::shared_mutex>(ctx->mu);
                    ok_rp = dfci::ci_lookup_render_parm(ctx, quoted, rp);
                }
                if (ok_rp) {
                    df_jbuf_t b;
                    df_jbuf_init(&b);
                    df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
                    df_jbuf_str(&b, ("renderParm " + rp.name).c_str());
                    df_jbuf_raw(&b, ",\"subtitle\":");
                    df_jbuf_str(&b, (rp.kind + " | Default: " + rp.def_val).c_str());
                    std::string body = "DOOM 2016 idDeclRenderParm shader parameter (" + rp.kind + ").";
                    if (rp.kind == "Vec4") {
                        body += " Value grammar: `{ x, y, z, w }` (1..4 comma-separated numbers) or a single broadcast scalar.";
                    }
                    df_jbuf_raw(&b, ",\"realm\":\"\",\"body\":"); df_jbuf_str(&b, body.c_str());
                    df_jbuf_raw(&b, "}");
                    return b.p;
                }
            }
        }

        /* Check DOOM 2016 SuperScript idSSObject class */
        if (const dfci::CiSuperScriptClass *ss = dfci::find_superscript_class(quoted)) {
            df_jbuf_t b;
            df_jbuf_init(&b);
            df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
            df_jbuf_str(&b, ("idSSObject: " + ss->name).c_str());
            std::string sub = ss->category + " | " + std::to_string(ss->size_bytes) + " bytes | superscriptx64.dll";
            df_jbuf_raw(&b, ",\"subtitle\":"); df_jbuf_str(&b, sub.c_str());
            df_jbuf_raw(&b, ",\"realm\":\"SERVER\",\"body\":"); df_jbuf_str(&b, ss->doc.c_str());
            df_jbuf_raw(&b, "}");
            return b.p;
        }

        /* Check if it's a Lua SDK kit name inside `require("...")` */
        auto kit_it = gs.lua_kit_by_low.find(dfci::ci_lower(quoted));
        if (ext == ".lua" && kit_it != gs.lua_kit_by_low.end()) {
            const auto &kt = gs.lua_kits[kit_it->second];
            df_jbuf_t b;
            df_jbuf_init(&b);
            df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
            df_jbuf_str(&b, ("SDK Kit: " + kt.name + " (" + kt.module_cls + ")").c_str());
            df_jbuf_raw(&b, ",\"subtitle\":");
            df_jbuf_str(&b, (std::to_string(kt.root_callables.size()) + " functions").c_str());
            df_jbuf_raw(&b, ",\"realm\":"); df_jbuf_str(&b, kt.realm.c_str());
            df_jbuf_raw(&b, ",\"body\":"); df_jbuf_str(&b, kt.doc.c_str());
            df_jbuf_raw(&b, "}");
            return b.p;
        }

        /* Check mod override vs DOOM 2016 stock archive resolution */
        std::string status = "Missing";
        std::string resolved_rel;
        uint64_t byte_size = 0;
        std::string extra_meta;

        if (ctx && !ctx->mod_dir.empty()) {
            std::shared_lock<std::shared_mutex> lk(ctx->mu);
            std::string qlow = dfci::ci_lower(quoted);
            const std::string cands[] = {
                qlow,
                qlow + ".decl",
                qlow + ".md6.decl",
                "entities/" + qlow + ".decl",
                "weapons/" + qlow + ".decl",
                "materials/" + qlow + ".decl",
                "sounds/" + qlow + ".decl",
                "effects/" + qlow + ".decl",
                "environments/" + qlow + ".decl",
                "scripts/" + qlow + ".lua",
                "decls/weapon/" + qlow + ".decl",
                "decls/projectile/" + qlow + ".decl",
                "decls/damage/" + qlow + ".decl",
                "decls/statuseffect/" + qlow + ".decl"
            };
            for (const std::string &cand : cands) {
                auto mit = ctx->mod_file_by_low.find(cand);
                if (mit != ctx->mod_file_by_low.end()) {
                    status = "Mod override";
                    resolved_rel = mit->second;
                    std::string abs_p = dfci::ci_path_join(ctx->mod_dir, resolved_rel);
                    WIN32_FILE_ATTRIBUTE_DATA fad;
                    if (GetFileAttributesExA(abs_p.c_str(), GetFileExInfoStandard, &fad)) {
                        byte_size = ((uint64_t)fad.nFileSizeHigh << 32) | fad.nFileSizeLow;
                    }
                    break;
                }
            }
        }

        if (status == "Missing") {
            if (ctx && ctx->core && ctx->core->initialized && ctx->core->has_doom_install) {
                df_stock_info_t sinfo;
                std::memset(&sinfo, 0, sizeof(sinfo));
                std::string probe = quoted;
                if (df_core_stock_identify(ctx->core, probe.c_str(), &sinfo) ||
                    df_core_stock_identify(ctx->core, ("generated/decls/entitydef/" + probe + ".decl").c_str(), &sinfo) ||
                    df_core_stock_identify(ctx->core, ("generated/decls/weapon/" + probe + ".decl").c_str(), &sinfo) ||
                    df_core_stock_identify(ctx->core, ("generated/decls/material2/" + probe + ".decl").c_str(), &sinfo)) {
                    status = std::string("Stock: ") + sinfo.container;
                    byte_size = sinfo.size;
                }
            }
            if (status == "Missing") {
                for (const std::string &bp : gs.builtin_stock_paths) {
                    if (_stricmp(bp.c_str(), quoted.c_str()) == 0) {
                        status = "Stock: snap_gameresources";
                        break;
                    }
                }
            }
        }

        df_jbuf_t b;
        df_jbuf_init(&b);
        df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
        df_jbuf_str(&b, quoted.c_str());
        df_jbuf_raw(&b, ",\"subtitle\":");
        df_jbuf_str(&b, status.c_str());
        df_jbuf_raw(&b, ",\"realm\":\"\",\"body\":");
        std::string body = "Resolution: " + status;
        if (!resolved_rel.empty()) body += " (" + resolved_rel + ")";
        if (byte_size > 0) body += " | Size: " + std::to_string(byte_size) + " bytes";
        df_jbuf_str(&b, body.c_str());
        df_jbuf_raw(&b, ",\"assetMeta\":{\"status\":"); df_jbuf_str(&b, status.c_str());
        df_jbuf_raw(&b, ",\"relPath\":"); df_jbuf_str(&b, resolved_rel.c_str());
        df_jbuf_printf(&b, ",\"size\":%llu}}", (unsigned long long)byte_size);
        return b.p;
    }

    /* 2. Extract word / dotted-or-colon expression under `(line, col)` */
    if (ext == ".lua") {
        size_t ws = col0, we = col0;
        while (ws > 0 && dfci::is_lua_ident_ch(ln[ws - 1])) ws--;
        while (we < ln.size() && dfci::is_lua_ident_ch(ln[we])) we++;
        std::string word = ln.substr(ws, we - ws);
        if (word.empty()) return dfci::ci_strdup("{\"ok\":true,\"found\":false}");

        /* Expand left across `.` or `:` for `recv:method` / `ns.fn` / `on.hook` */
        size_t es = ws;
        if (es > 0 && (ln[es - 1] == '.' || ln[es - 1] == ':')) {
            es--;
            while (es > 0 && dfci::is_lua_ident_ch(ln[es - 1])) es--;
        }
        std::string full_expr = ln.substr(es, we - es);
        std::string bounded = dfci::make_bounded_prefix_slice(buf, cp.line_start + es);

        const dfci::CiLuaCallable *hit = dfci::resolve_lua_callable_expr(ctx, bounded, full_expr);
        if (!hit && word == full_expr) {
            hit = dfci::resolve_lua_callable_expr(ctx, bounded, word);
        }
        if (hit) {
            df_jbuf_t b;
            df_jbuf_init(&b);
            df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
            df_jbuf_str(&b, hit->signature_label.c_str());
            std::string sub = "Realm: " + hit->realm +
                              (hit->client_callable ? " (client_callable)" : "") +
                              (hit->teardown.empty() || hit->teardown == "none" ? "" : (" | Teardown: " + hit->teardown)) +
                              (hit->cheatkeep ? " | CHEATKEEP" : "");
            df_jbuf_raw(&b, ",\"subtitle\":"); df_jbuf_str(&b, sub.c_str());
            df_jbuf_raw(&b, ",\"realm\":"); df_jbuf_str(&b, hit->realm.c_str());
            df_jbuf_raw(&b, ",\"body\":"); df_jbuf_str(&b, hit->doc.c_str());
            df_jbuf_raw(&b, "}");
            return b.p;
        }

        /* Check namespace or handle kind hover */
        auto ns_it = gs.lua_ns_by_low.find(dfci::ci_lower(word));
        if (ns_it != gs.lua_ns_by_low.end()) {
            const auto &ns = gs.lua_namespaces[ns_it->second];
            df_jbuf_t b;
            df_jbuf_init(&b);
            df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
            df_jbuf_str(&b, ("Namespace: " + ns.name).c_str());
            df_jbuf_raw(&b, ",\"subtitle\":"); df_jbuf_str(&b, ("Module: " + ns.module).c_str());
            df_jbuf_raw(&b, ",\"realm\":\"SHARED\",\"body\":");
            df_jbuf_str(&b, ("Snapmap+ Lua engine namespace `" + ns.name + "`.").c_str());
            df_jbuf_raw(&b, "}");
            return b.p;
        }
        return dfci::ci_strdup("{\"ok\":true,\"found\":false}");
    }

    /* 3. `.decl` Hover (Archetype, Rule-46/Frontier field, Custom-Lexer renderParm, C++ RTTI struct field, or Enum) */
    size_t ws = col0, we = col0;
    while (ws > 0 && dfci::is_ident_ch(ln[ws - 1])) ws--;
    while (we < ln.size() && dfci::is_ident_ch(ln[we])) we++;
    std::string word = ln.substr(ws, we - ws);
    if (word.empty()) return dfci::ci_strdup("{\"ok\":true,\"found\":false}");

    /* Check archetype name */
    if (const dfci::CiArchetype *arch = dfci::find_archetype(word)) {
        df_jbuf_t b;
        df_jbuf_init(&b);
        df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
        df_jbuf_str(&b, ("type " + arch->name).c_str());
        df_jbuf_raw(&b, ",\"subtitle\":");
        df_jbuf_str(&b, (arch->lowered_class + " | " + arch->folder_hint + " (" + arch->tier + ")").c_str());
        df_jbuf_raw(&b, ",\"realm\":\"\",\"body\":");
        df_jbuf_str(&b, arch->doc.c_str());
        df_jbuf_raw(&b, "}");
        return b.p;
    }

    dfci::DeclContext dc = dfci::parse_decl_context(buf, cp);
    bool in_edit = false;
    for (const std::string &b : dc.block_stack) if (_stricmp(b.c_str(), "edit") == 0) in_edit = true;

    if (!dc.top_archetype.empty() && !in_edit) {
        if (const dfci::CiArchetype *arch = dfci::find_archetype(dc.top_archetype)) {
            /* Check stand-in value hover on `standin <key>` */
            if (_stricmp(dc.lhs_key.c_str(), "standin") == 0) {
                if (const dfci::CiEnemyStandinInfo *st = dfci::find_enemy_standin(word)) {
                    char body[384];
                    std::snprintf(body, sizeof(body),
                                  "Stock DOOM 2016 stand-in '%s': inherits `%s`, behavior `%s`, threat `%s` (%d mappings), default height %.1f u, FOV %.1f deg, chainsaw overheat %d ms.",
                                  st->key.c_str(), st->inherit_def.c_str(), st->behavior.c_str(), st->threat.c_str(),
                                  st->mappings, st->default_height, st->default_fov, st->chainsaw_overheat_ms);
                    df_jbuf_t b;
                    df_jbuf_init(&b);
                    df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
                    df_jbuf_str(&b, ("standin " + st->key).c_str());
                    df_jbuf_raw(&b, ",\"subtitle\":");
                    df_jbuf_str(&b, ("Inherits: " + st->inherit_def).c_str());
                    df_jbuf_raw(&b, ",\"realm\":\"\",\"body\":");
                    df_jbuf_str(&b, body);
                    df_jbuf_raw(&b, "}");
                    return b.p;
                }
            }

            const dfci::CiArchetypeField *hit_f = nullptr;
            if (dc.block_stack.size() >= 2) {
                std::string inner_b = dfci::ci_lower(dc.block_stack.back());
                for (const auto &sb : arch->sub_blocks) {
                    if (dfci::ci_lower(sb.name) == inner_b) {
                        for (const auto &sf : sb.fields) {
                            if (_stricmp(sf.name.c_str(), word.c_str()) == 0) { hit_f = &sf; break; }
                        }
                        break;
                    }
                }
            }
            if (!hit_f) {
                for (const auto &f : arch->fields) {
                    if (_stricmp(f.name.c_str(), word.c_str()) == 0) { hit_f = &f; break; }
                }
            }
            if (hit_f) {
                const auto &f = *hit_f;
                df_jbuf_t b;
                df_jbuf_init(&b);
                df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
                df_jbuf_str(&b, (arch->name + "." + f.name + " : " + f.val_type).c_str());
                std::string sub = f.default_val.empty() ? ("Archetype: " + arch->name)
                                                        : ("Default: " + f.default_val + " | Archetype: " + arch->name);
                if (!f.lowered_decl_path.empty()) {
                    sub += " | Lowers to: edit." + f.lowered_decl_path;
                }
                std::string body = f.doc;
                if (!f.lowered_decl_path.empty() && body.find("Lowers to:") == std::string::npos) {
                    body += " Lowers to: edit." + f.lowered_decl_path + ".";
                }
                df_jbuf_raw(&b, ",\"subtitle\":"); df_jbuf_str(&b, sub.c_str());
                df_jbuf_raw(&b, ",\"realm\":\"\",\"body\":"); df_jbuf_str(&b, body.c_str());
                df_jbuf_raw(&b, "}");
                return b.p;
            }
        }
    }

    /* Check C++ RTTI struct field */
    const dfci::CiDeclType *file_dt = nullptr;
    int root_sid = dfci::resolve_root_rtti_struct_for_decl(ctx, gs, rel, dc, &file_dt);
    dfci::RttiScopeInfo hover_scope = dfci::resolve_nested_rtti_scope(root_sid, dc.block_stack);
    int active_sid = hover_scope.struct_id;
    if (active_sid >= 0) {
        dfci::CiStructFieldView fv;
        if (dfci::rtti_lookup_struct_field(active_sid, word, fv)) {
            df_jbuf_t b;
            df_jbuf_init(&b);
            std::string title = std::string(fv.owner_struct) + "::" + fv.name;
            std::string sub = std::string(fv.raw_type) + (fv.is_array ? " (idList / array)" : "");
            if (file_dt) sub += " | Policy: " + std::string(file_dt->policy_str());
            std::string body = std::string("Reflected DOOM 2016 C++ field on `") + fv.owner_struct + "`.";
            dfci::CiListElemInfo le;
            if (dfci::rtti_resolve_list_element(fv, le) && le.is_list && !le.elem_type_name.empty()) {
                body += " Element type: `" + le.elem_type_name + "`.";
            }
            if (fv.kind == dfci::CI_FK_ENUM && fv.target_id >= 0) {
                body += std::string(" Enum type: `") + dfci::rtti_enum_name(fv.target_id) + "`.";
            }
            if (_stricmp(fv.owner_struct, "idEntity_entityFlags_t") == 0 &&
                dfci::ci_is_non_editable_entity_flag(fv.name)) {
                body += " Warning: runtime-only flag (not marked __edit/__def); ignored with a console warning on spawn.";
            }
            df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":"); df_jbuf_str(&b, title.c_str());
            df_jbuf_raw(&b, ",\"subtitle\":"); df_jbuf_str(&b, sub.c_str());
            df_jbuf_raw(&b, ",\"realm\":\"\",\"body\":"); df_jbuf_str(&b, body.c_str());
            df_jbuf_raw(&b, "}");
            return b.p;
        }
    }

    /* Check DOOM 2016 renderParm */
    auto rp_it = gs.render_parm_by_low.find(dfci::ci_lower(word));
    if (rp_it != gs.render_parm_by_low.end()) {
        const auto &rp = gs.render_parms[rp_it->second];
        df_jbuf_t b;
        df_jbuf_init(&b);
        df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
        df_jbuf_str(&b, ("renderParm " + rp.name).c_str());
        df_jbuf_raw(&b, ",\"subtitle\":");
        df_jbuf_str(&b, (rp.kind + " | Default: " + rp.def_val).c_str());
        df_jbuf_raw(&b, ",\"realm\":\"\",\"body\":\"DOOM 2016 idDeclRenderParm shader input.\"}");
        return b.p;
    }

    /* Check DOOM 2016 enum constant */
    auto ec_it = gs.enum_const_to_enum.find(word);
    if (ec_it != gs.enum_const_to_enum.end()) {
        const char *ename = dfci::rtti_enum_name(ec_it->second);
        df_jbuf_t b;
        df_jbuf_init(&b);
        df_jbuf_raw(&b, "{\"ok\":true,\"found\":true,\"title\":");
        df_jbuf_str(&b, word.c_str());
        df_jbuf_raw(&b, ",\"subtitle\":");
        df_jbuf_str(&b, (std::string("enum ") + ename).c_str());
        df_jbuf_raw(&b, ",\"realm\":\"\",\"body\":");
        df_jbuf_str(&b, (std::string("DOOM 2016 reflected enum member of `") + ename + "`.").c_str());
        df_jbuf_raw(&b, "}");
        return b.p;
    }

    return dfci::ci_strdup("{\"ok\":true,\"found\":false}");
}
