/* vscript_internal.h -- Shared internals for the Doomforge Phase 6 visual authoring
 * layer: the schema-driven node catalog, path and JSON helpers, the tracked
 * write / 3-way decl merge path, Lua emission with node source maps, and the
 * per-kind compilers (logic graphs, state machines, frame timelines).
 * Pure 7-bit ASCII.
 */
#ifndef DF_VSCRIPT_INTERNAL_H
#define DF_VSCRIPT_INTERNAL_H

#include "df_vscript.h"
#include "../cli/cli_internal.h"

#include <map>
#include <set>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace dfvs {

/* ---------------- Catalog ---------------- */

struct PinDef {
    std::string name;
    std::string type;      /* exec, entity, player, vec3, number, boolean, string, asset, table, any */
    bool optional = false;
    std::string doc;
};

struct CallArg {
    std::string name;
    std::string type;      /* pin type, or "callback" for function arguments */
    bool optional = false;
    std::vector<PinDef> callback_params; /* handler parameters exposed as <arg>_<param> outputs */
};

struct NodeDef {
    std::string id;
    std::string title;
    std::string category;  /* ai, anim, audio, core, entity, ..., event, flow, math, vec3, net, snapmap, lua, kit:<name> */
    std::string kind;      /* event, flow, action, pure, kit, lua */
    std::string realm = "shared";
    bool client_callable = false;
    std::string tone;
    std::string icon;
    std::string doc;
    std::string form;      /* field, method, global, hook, kit, structural */
    std::string call;      /* field/global: dotted path; method: method name; hook: hook name; kit: function */
    std::string on;        /* method receiver kind */
    std::string kit;       /* kit name for kit nodes */
    std::string kit_local; /* Lua local alias for the kit module */
    bool kit_method = false;
    std::string teardown;
    bool exec_in = false;
    std::vector<std::string> exec_outs;
    std::vector<PinDef> inputs;
    std::vector<PinDef> outputs;
    std::vector<CallArg> args;           /* API / kit call arguments in call order */
    std::vector<PinDef> hook_reg_args;   /* registration arguments for engine hooks (literal params) */
    bool cheatkeep = false;
    std::string json;                    /* cached serialized catalog entry */

    bool server_only() const { return realm == "server" && !client_callable; }
    bool client_only() const { return realm == "client"; }
    const PinDef *find_input(const std::string &n) const;
    const PinDef *find_output(const std::string &n) const;
    bool has_exec_out(const std::string &n) const;
};

struct KitDef {
    std::string name;
    std::string module;
    std::string alias_of;
    std::string local;
    std::string realm;
    int functions = 0;
};

struct CategoryDef {
    std::string id;
    std::string label;
    std::string tone;
    std::string icon;
    int count = 0;
};

struct Catalog {
    std::vector<NodeDef> nodes;
    std::unordered_map<std::string, size_t> by_id;
    std::vector<KitDef> kits;
    std::vector<CategoryDef> categories;
    std::set<std::string> namespaces;
    int api_rows = 0;
    int api_files = 0;
    int hook_nodes = 0;
    int kit_nodes = 0;
    int structural_nodes = 0;
    std::string source;     /* "third_party" or "embedded" */
    std::string api_root;
    double build_ms = 0.0;
    std::string full_json_nodes; /* cached "[...]" of every node */
};

const Catalog &catalog();
const NodeDef *find_node(const std::string &id);
const KitDef *find_kit(const std::string &name);
std::string map_api_type(const std::string &raw, const std::string &arg_name);
bool types_compatible(const std::string &from, const std::string &to);

/* ---------------- Generic helpers ---------------- */

double now_ms();
std::string lower(const std::string &s);
bool ends_with_ci(const std::string &s, const std::string &suffix);
bool starts_with(const std::string &s, const std::string &prefix);
std::string trim(const std::string &s);
std::string ident(const std::string &s);
std::string lua_quote(const std::string &s);
std::string fmt_num(double v);
std::string humanize(const std::string &s);
std::vector<std::string> split_lines(const std::string &s);

std::string to_backslash(std::string s);
std::string to_forward(std::string s);
std::string path_join(const std::string &a, const std::string &b);
std::string mod_dir_from_doc(const std::string &doc_path);
std::string rel_from_mod(const std::string &mod_dir, const std::string &full);
std::string file_stem(const std::string &path);
bool read_text(const std::string &path, std::string &out);
bool file_exists(const std::string &path);
bool dir_exists(const std::string &path);
std::vector<std::string> list_files(const std::string &dir, const std::string &suffix);

void diag(df_diag_list_t *d, df_severity_t sev, const char *code, const std::string &file, int line,
          const std::string &msg);

/* JSON DOM convenience over the shared df_json parser. */
struct JDoc {
    df_jval_t *root = nullptr;
    std::string error;
    JDoc() = default;
    JDoc(const JDoc &) = delete;
    JDoc &operator=(const JDoc &) = delete;
    ~JDoc() { if (root) df_json_free(root); }
    bool parse(const std::string &text);
};
const df_jval_t *jget(const df_jval_t *o, const char *k);
std::string jstr(const df_jval_t *o, const char *k, const std::string &def = std::string());
double jnum(const df_jval_t *o, const char *k, double def = 0.0);
bool jbool(const df_jval_t *o, const char *k, bool def = false);
bool jhas(const df_jval_t *o, const char *k);
size_t jcount(const df_jval_t *a);
const df_jval_t *jitem(const df_jval_t *a, size_t i);
std::string jscalar_text(const df_jval_t *v);

/* JSON text builder helpers. */
std::string json_str(const std::string &s);
std::string diags_json_fields(const df_diag_list_t *d);

/* Tracked writes: every generated file goes through the undo journal. */
bool write_tracked(const std::string &mod_dir, const std::string &rel, const std::string &text,
                   const char *actor, df_diag_list_t *diags);

/* Comment-preserving 3-way decl merge: `make_theirs(base)` derives the newly generated
 * text from the last cooked baseline (or the current disk text on first cook); the result
 * is merged against the author's disk copy with df_cst_merge_3way, written through the
 * undo journal, and recorded as the next ledger baseline. */
struct MergeResult {
    bool ok = false;
    int conflicts = 0;
    bool used_fallback = false;
    bool created = false;
    std::string merged;
};
template <typename F>
MergeResult merge_decl(const std::string &mod_dir, const std::string &rel, F make_theirs,
                       const char *actor, df_diag_list_t *diags);
MergeResult merge_decl_text(const std::string &mod_dir, const std::string &rel,
                            const std::string &base_or_disk, const std::string &theirs,
                            const std::string &disk, bool disk_exists, bool have_base,
                            const std::string &theirs_from_disk, const char *actor, df_diag_list_t *diags);

/* Lua syntax check through the embedded Lua 5.4 parser. Returns 1 when the chunk compiles. */
bool lua_syntax_ok(const std::string &text, const std::string &chunk, std::string &err, int &err_line);

/* Run the 2-peer Host/Client co-op simulator; diagnostics land in a private list. */
bool run_coop_sim(df_core_ctx_t *core, const std::string &mod_dir, std::string &first_error);

/* ---------------- Lua writer with node source maps ---------------- */

struct NodeRange {
    std::string id;
    int start_line = 0;
    int end_line = 0;
};

class LuaWriter {
public:
    void line(const std::string &s);
    void blank();
    void indent() { depth_++; }
    void dedent() { if (depth_ > 0) depth_--; }
    int next_line() const { return (int)lines_.size() + 1; }
    size_t begin_node(const std::string &id);
    void end_node(size_t token);
    std::string text() const;
    const std::vector<NodeRange> &ranges() const { return ranges_; }
    int line_count() const { return (int)lines_.size(); }
private:
    std::vector<std::string> lines_;
    std::vector<NodeRange> ranges_;
    int depth_ = 0;
};

std::string sourcemap_json(const std::string &source_rel, const std::string &output_rel,
                           const std::string &kind, const std::vector<NodeRange> &ranges);

/* Guard against clobbering hand-authored Lua: returns false (with VS_OUTPUT_HAND_AUTHORED)
 * when `rel` exists and lacks the `-- @df:generated` marker. */
bool output_is_ours(const std::string &mod_dir, const std::string &rel, df_diag_list_t *diags);

/* ---------------- Per-kind entry points ---------------- */

bool init_logic(const std::string &name, const std::string &tpl, std::string &out_json, df_diag_list_t *diags);
bool init_fsm(const std::string &name, const std::string &tpl, std::string &out_json, df_diag_list_t *diags);
bool init_timeline(const std::string &name, const std::string &tpl, const std::string &target_decl,
                   std::string &out_json, df_diag_list_t *diags);

bool compile_logic(df_core_ctx_t *core, const std::string &mod_dir, const std::string &doc_rel,
                   const df_jval_t *doc, df_vscript_compile_report_t *rep, df_diag_list_t *diags);
bool compile_fsm(df_core_ctx_t *core, const std::string &mod_dir, const std::string &doc_rel,
                 const df_jval_t *doc, df_vscript_compile_report_t *rep, df_diag_list_t *diags);
bool compile_timeline(df_core_ctx_t *core, const std::string &mod_dir, const std::string &doc_rel,
                      const df_jval_t *doc, df_vscript_compile_report_t *rep, df_diag_list_t *diags);

void copy_cstr(char *dst, size_t cap, const std::string &src);

/* ---------------- Template implementation ---------------- */

template <typename F>
MergeResult merge_decl(const std::string &mod_dir, const std::string &rel, F make_theirs,
                       const char *actor, df_diag_list_t *diags)
{
    std::string full = path_join(mod_dir, rel);
    std::string disk;
    bool disk_exists = read_text(full, disk);
    char *base_c = nullptr;
    char sha[65] = {0};
    df_diag_list_t quiet;
    df_diag_list_init(&quiet);
    bool have_base = df_ledger_get_base_text(mod_dir.c_str(), to_backslash(rel).c_str(), &base_c, sha, &quiet) && base_c;
    df_diag_list_free(&quiet);
    std::string base = have_base ? std::string(base_c) : disk;
    free(base_c);
    std::string theirs = make_theirs(base);
    std::string theirs_from_disk = (have_base && disk_exists && disk != base) ? make_theirs(disk) : theirs;
    return merge_decl_text(mod_dir, rel, base, theirs, disk, disk_exists, have_base, theirs_from_disk, actor, diags);
}

} /* namespace dfvs */

#endif /* DF_VSCRIPT_INTERNAL_H */
