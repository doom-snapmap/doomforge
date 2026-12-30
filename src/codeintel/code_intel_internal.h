/* code_intel_internal.h -- Shared internal structures and prototypes for Doomforge
 * Phase 8 Lane 1 schema-driven Code Intelligence Engine (263+ decl types, 12 custom
 * lexers, 46+ Rule-46/Graphics/Frontier archetypes, ~860 Lua engine callables,
 * 27 handle kinds, 18 SDK kits, .md6 rig symbol extractor, and < 8 ms fast linter).
 * Pure 7-bit ASCII.
 */
#ifndef DF_CODE_INTEL_INTERNAL_H
#define DF_CODE_INTEL_INTERNAL_H

#include "df_code_intel.h"
#include "../cli/cli_internal.h"
#include "../cook/model/df_model_ext.h"

#include <cstdint>
#include <map>
#include <mutex>
#include <set>
#include <shared_mutex>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace dfci {

/* ---------------- Enumerations ---------------- */

enum CiFieldKind : uint8_t {
    CI_FK_BOOL   = 0,
    CI_FK_NUMBER = 1,
    CI_FK_STRING = 2,
    CI_FK_REF    = 3,
    CI_FK_STRUCT = 4,
    CI_FK_ENUM   = 5,
    CI_FK_VEC    = 6,
    CI_FK_OTHER  = 7
};

enum CiDeclPolicy : uint8_t {
    CI_POL_READ   = 0,
    CI_POL_EDIT   = 1,
    CI_POL_CREATE = 2
};

enum CiCustomGrammarId : uint8_t {
    CI_CG_NONE               = 0,
    CI_CG_MATERIAL           = 1,
    CI_CG_MD6DEF             = 2,
    CI_CG_ARTICULATED_FIGURE = 3,
    CI_CG_ANIMWEB            = 4,
    CI_CG_BREAKABLE          = 5,
    CI_CG_TABLE              = 6,
    CI_CG_SOUND              = 7,
    CI_CG_SKINS              = 8,
    CI_CG_VISEMESET          = 9,
    CI_CG_RENDERPARM         = 10,
    CI_CG_RENDERPROG         = 11,
    CI_CG_FONT               = 12,
    CI_CG_CLOTH              = 13,
    CI_CG_PARTICLE           = 14,
    CI_CG_FX                 = 15,
    CI_CG_ENV                = 16
};

/* ---------------- Decl / RTTI / Archetype Schema ---------------- */

struct CiStructFieldView {
    const char *name = "";
    const char *raw_type = "";
    const char *owner_struct = "";
    int16_t target_id = -1;     /* struct_id for STRUCT/VEC, enum_id for ENUM, decl_type_id for REF */
    uint8_t kind = CI_FK_OTHER;
    bool is_array = false;
};

struct CiListElemInfo {
    bool is_list = false;
    bool is_dynamic_idlist = false;
    uint8_t elem_kind = CI_FK_OTHER;
    int16_t target_id = -1;     /* struct_id for STRUCT/VEC, enum_id for ENUM, decl_type_id for REF */
    std::string elem_type_name;
};

struct CiDeclType {
    std::string key;            /* lowercase folder / decl key */
    std::string canon;          /* canonical engine decl type spelling */
    std::string cpp_struct;     /* root idDecl* / idMaterial / idSoundShader C++ struct */
    int struct_id = -1;
    uint8_t policy = CI_POL_READ;
    uint8_t custom_grammar = CI_CG_NONE;
    bool in_shipped_263 = false;
    bool in_runtime_254 = false;

    const char *policy_str() const {
        return policy == CI_POL_CREATE ? "create" : (policy == CI_POL_EDIT ? "edit" : "read");
    }
    bool can_override() const {
        return policy == CI_POL_CREATE || policy == CI_POL_EDIT;
    }
};

struct CiRenderParm {
    std::string name;
    std::string kind;           /* Tex2D, TexCube, Tex3D, Vec4, Prog */
    std::string def_val;
};

struct CiArchetypeField {
    std::string name;
    std::string val_type;       /* string, number, int, bool, yes_no, vec2, vec3, vec4, color, asset, decl, enum, block */
    std::string asset_ns;       /* materials/, meshes/, sounds/, effects/, entities/, joint, clip, etc. */
    std::string default_val;
    std::string lowered_decl_path; /* DOOM 2016 edit.<path> or renderParm target */
    std::string doc;
    bool required = false;
    std::vector<std::string> enum_values;
};

struct CiArchetypeSubBlock {
    std::string name;
    bool takes_name_arg = false;
    std::string doc;
    std::vector<CiArchetypeField> fields;
};

struct CiArchetype {
    std::string name;
    std::string tier;           /* level1, level2, graphics, frontier */
    std::string folder_hint;    /* entities/, materials/, weapons/, sounds/, environments/, decls/... */
    std::string lowered_class;  /* C++ entity/decl class */
    std::string base_decl;      /* Default inherited DOOM 2016 stock decl */
    std::string tone;           /* rust, violet, teal, gold, blue, green, module */
    std::string icon;           /* Lucide icon id */
    std::string doc;
    std::string snippet;
    std::vector<CiArchetypeField> fields;
    std::vector<CiArchetypeSubBlock> sub_blocks;
};

struct CiEnemyStandinInfo {
    std::string key;
    std::string inherit_def;
    std::string behavior;
    std::string threat;
    int mappings = 0;
    int chainsaw_overheat_ms = 1000;
    double default_height = 76.0;
    double default_fov = 120.0;
};

struct CiSuperScriptClass {
    std::string name;
    uint16_t size_bytes = 0;
    bool has_fields = false;
    bool has_events = false;
    std::string category;
    std::string doc;
};

struct CiLangStringEntry {
    std::string key;            /* full "#str_..." key */
    std::string value;          /* English / primary localized text */
    std::string rel_path;       /* "builtin" or mod-relative file */
    int line = 1;
};

struct CiCustomGrammar {
    uint8_t id = CI_CG_NONE;
    std::string name;
    std::string folder_hint;
    std::string doc;
    std::vector<CiArchetypeField> keywords;
    std::vector<CiArchetypeSubBlock> sub_blocks;
};

/* ---------------- Lua Engine API & SDK Kits ---------------- */

struct CiLuaParam {
    std::string name;
    std::string type;
    bool optional = false;
    std::string doc;
};

struct CiLuaCallable {
    std::string id;
    std::string name;           /* short member/hook/global name */
    std::string full_expr;      /* e.g. "entity.spawn", "Player:set_health", "on.damage", "playable.transform" */
    std::string signature_label;/* e.g. "playable.transform(ply: Player, id: string, opts?: table) -> PlayableSession|nil" */
    std::string module;
    std::string form;           /* field, method, global, hook, property, member_property, kit */
    std::string on_kind;        /* lowercase handle kind or "*" or "" */
    std::string kit_name;       /* non-empty for SDK kit members */
    std::string owner_type;     /* for kit class methods (e.g. PlayableSession, EnemyClass) */
    std::string realm;          /* "SERVER", "CLIENT", "SHARED" */
    bool client_callable = false;
    bool cheatkeep = false;
    std::string teardown;
    std::string tone;
    std::string icon;
    std::string doc;
    std::vector<CiLuaParam> params;
    std::vector<std::string> returns;
    std::vector<CiLuaParam> hook_handler_params;
    std::string primary_return_kind; /* resolved handle/kit type name if constructor/factory */

    bool is_server_only() const { return realm == "SERVER" && !client_callable; }
    bool is_client_only() const { return realm == "CLIENT"; }
};

struct CiLuaKind {
    std::string name;           /* lowercase canonical kind: "player", "actor", "ai", "entity", ... */
    std::string parent;         /* lowercase parent kind: "actor", "animated", "entity", "" */
    std::string cpp_class;      /* "idPlayer", "idActor", "idAI2", "idEntity", ... */
    std::string lua_name;       /* "Player", "Actor", "AI", "Entity", ... */
    std::string var_hint;       /* "ply", "act", "ai", "e", ... */
    bool is_entity = true;
    std::string doc;
    std::vector<std::string> chain; /* [self, parent, ..., root] */
};

struct CiLuaNamespace {
    std::string name;
    std::string module;
    bool is_global = true;
    std::string call_sep = ".";
    std::string doc;
};

struct CiLuaKit {
    std::string name;
    std::string module_cls;
    std::string alias_of;
    std::string realm;          /* "SERVER", "CLIENT", "SHARED" */
    std::string tone;
    std::string icon;
    std::string doc;
    std::vector<size_t> root_callables;
};

/* ---------------- .map FGD & .json Schemas ---------------- */

struct CiFgdClass {
    std::string classname;
    std::string doc;
    std::vector<CiArchetypeField> keys;
};

struct CiJsonSchema {
    std::string name;
    std::string doc;
    std::vector<CiArchetypeField> root_keys;
    std::unordered_map<std::string, std::vector<CiArchetypeField>> nested_keys;
};

/* ---------------- Immutable Process-Wide Schema Index ---------------- */

struct GlobalSchema {
    /* Decl & RTTI */
    std::vector<CiDeclType> decl_types;
    int shipped_263_count = 0;
    int runtime_254_count = 0;
    std::unordered_map<std::string, size_t> decl_type_by_key; /* includes plural/Rule-46 folder aliases */
    std::unordered_map<std::string, int> struct_by_name;
    std::unordered_map<std::string, int> struct_by_lower;
    std::vector<int> entity_struct_ids;
    std::unordered_map<std::string, int> enum_by_name;
    std::unordered_map<std::string, int> enum_by_lower;
    std::unordered_map<std::string, int> enum_const_to_enum;  /* CONSTANT -> enum_id */
    std::unordered_set<std::string> decl_alias_keys_low;

    /* 12 Custom-lexer decl grammars & 250 renderParms */
    std::vector<CiCustomGrammar> custom_grammars;
    std::unordered_map<uint8_t, size_t> custom_grammar_by_id;
    std::unordered_map<std::string, size_t> custom_grammar_by_name;
    std::vector<CiRenderParm> render_parms;
    std::unordered_map<std::string, size_t> render_parm_by_low;
    std::unordered_map<std::string, CiListElemInfo> list_elem_by_type;
    std::unordered_map<std::string, int> stock_base_list_counts;

    /* 47+ Rule-46, Graphics SDK & Phase 8 Frontier archetypes + 12 enemy standins + 287 SuperScript classes */
    std::vector<CiArchetype> archetypes;
    std::unordered_map<std::string, size_t> archetype_by_low;
    std::vector<CiEnemyStandinInfo> enemy_standins;
    std::unordered_map<std::string, size_t> enemy_standin_by_low;
    std::vector<CiSuperScriptClass> superscript_classes;
    std::unordered_map<std::string, size_t> superscript_by_low;

    /* Lua Engine API (49 files -> ~860 concrete callables) + 27 handle kinds + 18 SDK kits */
    std::string lua_source;     /* "third_party" or "embedded" */
    int lua_api_file_count = 0;
    int lua_explicit_api_rows = 0;
    int lua_expanded_callable_count = 0;
    std::vector<CiLuaKind> lua_kinds;
    std::unordered_map<std::string, size_t> lua_kind_by_low;  /* maps name, lua_name, cpp_class */
    std::vector<CiLuaNamespace> lua_namespaces;
    std::unordered_map<std::string, size_t> lua_ns_by_low;
    std::vector<CiLuaKit> lua_kits;
    std::unordered_map<std::string, size_t> lua_kit_by_low;
    std::vector<CiLuaCallable> lua_callables;
    std::unordered_map<std::string, std::vector<size_t>> lua_ns_members;    /* lower(ns) -> callables */
    std::unordered_map<std::string, std::vector<size_t>> lua_kind_members;  /* lower(kind) -> inherited + '*' callables */
    std::unordered_map<std::string, std::vector<size_t>> lua_kit_type_members; /* lower(owner_type) -> methods */
    std::vector<size_t> lua_hooks;
    std::unordered_map<std::string, size_t> lua_hook_by_low;
    std::vector<size_t> lua_globals;
    std::unordered_map<std::string, size_t> lua_callable_by_expr_low;

    /* .map & .json schemas */
    std::vector<CiFgdClass> fgd_classes;
    std::unordered_map<std::string, size_t> fgd_by_low;
    std::vector<CiJsonSchema> json_schemas;

    /* Curated built-in stock DOOM 2016 paths (always available even without 70 GB game mounted) */
    std::vector<std::string> builtin_stock_paths;
    std::unordered_set<std::string> builtin_stock_by_low;

    /* Built-in SnapMap #str_snap* category / theme / metacategory localization keys */
    std::vector<CiLangStringEntry> builtin_snap_strings;
    std::unordered_map<std::string, size_t> builtin_snap_string_by_low;
};

const GlobalSchema &global_schema();

/* Test helper: build Lua catalog explicitly from embedded fallback (allow_disk = false) to verify standalone parity. */
void build_lua_schema_into(GlobalSchema &out, bool allow_disk);

/* RTTI struct / enum accessors over decl_schema_263.inc */
int rtti_struct_count();
int rtti_field_count();
int rtti_enum_count();
int rtti_enum_value_count();
const char *rtti_struct_name(int struct_id);
int rtti_struct_parent(int struct_id);
bool rtti_struct_is_entity(int struct_id);
bool rtti_struct_is_decl(int struct_id);
void rtti_collect_struct_fields(int struct_id, std::vector<CiStructFieldView> &out_fields);
bool rtti_lookup_struct_field(int struct_id, const std::string &field_name, CiStructFieldView &out_field);
bool rtti_resolve_list_element(const CiStructFieldView &fv, CiListElemInfo &out_elem);
bool ci_is_non_editable_entity_flag(const std::string &field_name, const char **out_canon = nullptr);
const char *rtti_enum_name(int enum_id);
void rtti_collect_enum_values(int enum_id, std::vector<const char *> &out_vals);
bool rtti_enum_has_value(int enum_id, const std::string &val);

/* Resolve decl type from file path (e.g. "decls/weapon/foo.decl", "weapons/foo.decl", "entities/bar.decl"). */
const CiDeclType *resolve_decl_type_for_path(const std::string &rel_path);
const CiDeclType *find_decl_type(const std::string &type_or_folder);
const CiArchetype *find_archetype(const std::string &name);
const CiCustomGrammar *find_custom_grammar(uint8_t id);
const CiSuperScriptClass *find_superscript_class(const std::string &name);
const CiEnemyStandinInfo *find_enemy_standin(const std::string &key);

/* ---------------- Per-Context Workspace & Rig Index ---------------- */

struct ModLuaExport {
    std::string name;
    std::vector<std::string> params;
    int line = 1;
    std::string doc;
};

struct ModLuaModule {
    std::string rel_path;
    std::string req_key;        /* e.g. "lib/wave_util" and "wave_util" */
    std::vector<ModLuaExport> exports;
};

struct ModSourceMap {
    std::string sidecar_rel;
    std::string output_rel;     /* lowercase forward-slash */
    std::string kind;           /* logic, fsm, timeline, frontier */
    std::unordered_map<std::string, std::pair<int, int>> node_ranges;
    std::unordered_map<int, std::string> line_to_node;
};

struct RigJointInfo {
    std::string name;
    int index = 0;
    int parent = -1;
    std::string parent_name;
};

struct RigTagInfo {
    std::string name;
    std::string parent;
    int line = 1;
};

struct RigSubmeshInfo {
    std::string name;
    std::string material;
    uint32_t verts = 0;
    uint32_t tris = 0;
};

struct RigClipInfo {
    std::string alias;
    std::string path;
    int num_frames = 0;
    int fps = 30;
};

struct RigSymbolSet {
    bool ok = false;
    std::string rig_path;
    std::string mesh_path;
    std::string skel_path;
    uint16_t crc = 0;
    std::vector<RigJointInfo> joints;
    std::vector<RigTagInfo> tags;
    std::vector<RigSubmeshInfo> submeshes;
    std::vector<RigClipInfo> clips;
};

} /* namespace dfci */

struct df_code_intel_ctx_s {
    mutable std::shared_mutex mu;
    df_core_ctx_t *core = nullptr;
    std::string mod_dir;

    std::vector<std::string> mod_files;                       /* sorted forward-slash rel paths */
    std::unordered_map<std::string, std::string> mod_file_by_low;
    std::vector<std::pair<std::string, std::string>> mod_logical_assets; /* (logical_path, rel_path) */

    std::unordered_map<std::string, dfci::ModLuaModule> lua_modules_by_req;
    std::vector<dfci::ModSourceMap> sourcemaps;

    mutable std::unordered_map<std::string, dfci::RigSymbolSet> rig_cache;
    std::unordered_map<std::string, int> anim_frames_by_key;  /* stem or normalized subpath -> num_frames */

    mutable std::unordered_map<std::string, std::vector<std::string>> stock_prefix_cache;

    /* Mod-defined #str_* localized strings (strings/*.lang + mod.json) */
    std::vector<dfci::CiLangStringEntry> mod_strings;
    std::unordered_map<std::string, size_t> mod_string_by_low;

    /* Workspace entityDef class / inherit / model index & workspace renderParm decls */
    std::unordered_map<std::string, std::string> mod_entity_class_by_id;
    std::unordered_map<std::string, std::string> mod_entity_inherit_by_id;
    std::unordered_map<std::string, std::string> mod_entity_model_by_id;
    std::unordered_map<std::string, dfci::CiRenderParm> mod_render_parms;
    mutable std::unordered_map<std::string, dfci::CiRenderParm> stock_render_parm_cache;
    mutable std::unordered_set<std::string> stock_render_parm_miss;
    mutable std::unordered_map<std::string, int> inherited_list_count_cache;
};

namespace dfci {

/* Shared string, path, fuzzy, Levenshtein & JSON utilities (code_intel_schema.cpp) */
double ci_now_ms();
char *ci_strdup(const std::string &s);
std::string ci_lower(const std::string &s);
std::string ci_trim(const std::string &s);
std::string ci_to_forward(std::string s);
std::string ci_to_backslash(std::string s);
std::string ci_path_join(const std::string &a, const std::string &b);
std::string ci_file_ext_low(const std::string &path);
std::string ci_file_name_low(const std::string &path);
std::string ci_strip_ext(const std::string &path);
bool ci_starts_with(const std::string &s, const std::string &prefix);
bool ci_starts_with_ci(const std::string &s, const std::string &prefix);
bool ci_ends_with_ci(const std::string &s, const std::string &suffix);
bool ci_is_lua_ident_ch(char c);
bool ci_is_decl_like_ext(const std::string &ext_low);
const char *ci_native_decl_type_for_ext(const std::string &ext_low);
int ci_resolve_inherited_entity_struct(const df_code_intel_ctx_t *ctx_opt,
                                       const std::string &inherit_path,
                                       int depth = 0);
int ci_resolve_inherited_list_base_num(const df_code_intel_ctx_t *ctx_opt,
                                       const std::string &decl_type_key,
                                       const std::string &inherit_path,
                                       const std::string &edit_dot_path_low,
                                       int depth = 0);
std::string ci_resolve_inherited_entity_model(const df_code_intel_ctx_t *ctx_opt,
                                              const std::string &inherit_path,
                                              int depth = 0);
bool ci_lookup_render_parm(const df_code_intel_ctx_t *ctx_opt,
                           const std::string &parm_name,
                           CiRenderParm &out_rp);
std::string ci_suggest_render_parm(const df_code_intel_ctx_t *ctx_opt,
                                   const std::string &bad_name,
                                   int max_dist = 4);
bool ci_is_known_stock_or_mod_asset(const df_code_intel_ctx_t *ctx_opt,
                                    const std::string &asset_ref,
                                    std::string *out_nearest_mod = nullptr);
void ci_tone_icon_for_module(const std::string &mod, std::string &tone, std::string &icon);
bool ci_read_file_bytes(const std::string &abs_path, std::vector<uint8_t> &out);
bool ci_read_file_text(const std::string &abs_path, std::string &out);
int ci_levenshtein(const std::string &a, const std::string &b, int max_dist = 3);
int ci_fuzzy_score(const std::string &candidate, const std::string &query);

/* Query stock paths cached by prefix (locked or unlocked helper) */
void ci_collect_stock_paths_locked(const df_code_intel_ctx_t *ctx,
                                   const std::string &ns_prefix,
                                   std::vector<std::string> &out_paths);

/* Rig extraction helper usable while holding shared/exclusive lock or via public API */
bool ci_extract_rig_symbols(df_code_intel_ctx_t *ctx,
                            const std::string &rig_or_decl_rel_path,
                            RigSymbolSet &out_set);

/* Lua local receiver type inference shared across autocomplete, signature help, hover & linter */
std::string ci_infer_lua_receiver_type(const df_code_intel_ctx_t *ctx_opt,
                                       const std::string &buffer_text,
                                       size_t cursor_offset,
                                       const std::string &ident,
                                       std::string *out_req_module = nullptr,
                                       char call_sep = '\0');

} /* namespace dfci */

#endif /* DF_CODE_INTEL_INTERNAL_H */
