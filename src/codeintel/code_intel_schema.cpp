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

namespace dfci {

#include "decl_schema_263.inc"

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

static std::vector<std::string> status_effect_18_classes()
{
    return {
        "idStatusEffect",
        "idStatusEffect_Haste",
        "idStatusEffect_BonusDamage",
        "idStatusEffect_Regeneration",
        "idStatusEffect_Invulnerability",
        "idStatusEffect_InvisibilityCoop",
        "idStatusEffect_InvisibilityMP",
        "idStatusEffect_Invisibility",
        "idStatusEffect_Berzerk",
        "idStatusEffect_Juggernaut",
        "idStatusEffect_EnvironmentSuit",
        "idStatusEffect_MagneticShield",
        "idStatusEffect_SlowMotion",
        "idStatusEffect_ChargeAttack",
        "idStatusEffect_GroundPound",
        "idStatusEffect_SpecialWeapon",
        "idStatusEffect_CarryingObject",
        "idStatusEffect_GameChallengeEvent"
    };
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

    /* 3. articulatedFigure */
    add_cg(CI_CG_ARTICULATED_FIGURE, "articulatedFigure", "decls/articulatedfigure/",
           "DOOM 2016 idDeclAF ragdoll bodies and physics joint constraints.",
           {
               fld("settings", "block", "", "Global ragdoll simulation settings."),
               fld("body", "block", "", "Rigid physics body bound to a skeleton joint."),
               fld("constraint", "block", "", "Joint constraint (ballAndSocket, universal, hinge, slider).")
           },
           {
               { "settings", false, "Global AF ragdoll settings.", {
                   fld("model", "asset", "", "Target md6Def path.", true, "meshes/"),
                   fld("skin", "asset", "", "Optional skin remap.", false, "decls/skins/"),
                   fld("totalMass", "number", "80", "Total ragdoll mass in kg."),
                   fld("selfCollision", "bool", "true", "Enable inter-body collision.")
               }},
               { "body", true, "Ragdoll physics body.", {
                   fld("joint", "string", "origin", "Bound skeleton joint.", true, "joint"),
                   fld("mod", "enum", "orientation", "Joint transform coupling.", false, "", {"orientation", "both"}),
                   fld("density", "number", "0.2", "Body density."),
                   fld("friction", "number", "0.8", "Contact friction."),
                   fld("contactMotorDirection", "vec3", "0 0 0", "Contact motor vector.")
               }},
               { "constraint", true, "Ragdoll physics constraint.", {
                   fld("type", "enum", "ballAndSocketJoint", "Constraint kind.", false, "",
                       {"ballAndSocketJoint", "universalJoint", "hinge", "slider", "spring"}),
                   fld("body1", "string", "", "First AF body name."),
                   fld("body2", "string", "", "Second AF body name."),
                   fld("anchor", "string", "", "Anchor skeleton joint.", false, "joint"),
                   fld("shaft", "vec3", "0 0 1", "Primary constraint axis."),
                   fld("limit", "string", "cone", "Angular limit cone or pyramid.")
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
}

static void populate_archetypes(GlobalSchema &gs)
{
    auto add_arch = [&](const char *name, const char *tier, const char *folder, const char *cls,
                        const char *tone, const char *icon, const char *doc, const char *snippet,
                        std::vector<CiArchetypeField> fields,
                        std::vector<CiArchetypeSubBlock> subs = {}) {
        /* Every entity/Rule-46 archetype also permits an `edit { ... }` C++ escape-hatch block */
        bool has_edit = false;
        for (const auto &f : fields) if (f.name == "edit") has_edit = true;
        if (!has_edit && std::string(tier) != "graphics") {
            fields.push_back(fld("edit", "block", "", "Raw DOOM 2016 C++ RTTI edit { ... } override block."));
        }
        CiArchetype a;
        a.name = name;
        a.tier = tier;
        a.folder_hint = folder;
        a.lowered_class = cls;
        a.tone = tone;
        a.icon = icon;
        a.doc = doc;
        a.snippet = snippet;
        a.fields = std::move(fields);
        a.sub_blocks = std::move(subs);
        size_t idx = gs.archetypes.size();
        gs.archetypes.push_back(std::move(a));
        gs.archetype_by_low[ci_lower(name)] = idx;
    };

    auto meta_fields = []() -> std::vector<CiArchetypeField> {
        return {
            fld("name", "string", "", "Display title in SnapMap Toybox."),
            fld("title", "string", "", "Display title in SnapMap Toybox."),
            fld("description", "string", "", "In-world SnapMap Toybox description."),
            fld("category", "string", "", "Toybox category heading."),
            fld("icon", "asset", "", "Toybox icon material or texture.", false, "materials/"),
            fld("toybox", "bool", "true", "Expose as a placeable SnapMap Toybox tile.")
        };
    };

    auto with_meta = [&](std::vector<CiArchetypeField> own) {
        auto m = meta_fields();
        std::unordered_set<std::string> seen;
        for (const auto &f : own) seen.insert(f.name);
        for (auto &mf : m) if (!seen.count(mf.name)) own.push_back(std::move(mf));
        return own;
    };

    /* ---- Level 1 Placeables (9) ---- */
    add_arch("prop", "level1", "entities/", "idProp_Coop", "gold", "box",
             "Placeable 3D world prop with optional collision, health, FX, and sound.",
             "type prop\nname \"Custom Prop\"\nmodel \"meshes/props/custom.bmodel\"\ncollision true\n",
             with_meta({
                 fld("base", "decl", "snapmaps/props/new/barrel01", "Parent entityDef to inherit.", false, "entities/"),
                 fld("model", "asset", "", "Static .bmodel/.lwo or skeletal .md6.decl.", true, "meshes/"),
                 fld("material", "asset", "", "Custom material override.", false, "materials/"),
                 fld("scale", "vec3", "1 1 1", "XYZ render scale."),
                 fld("collision", "bool", "true", "Solid collision enabled."),
                 fld("physics", "enum", "CLIPMODEL_AUTO", "Clip model type.", false, "",
                     {"CLIPMODEL_AUTO", "CLIPMODEL_BOX", "CLIPMODEL_CYLINDER", "CLIPMODEL_NONE"}),
                 fld("health", "number", "0", "Destructible hit points (0 = indestructible)."),
                 fld("fx", "asset", "", "Attached FX decl.", false, "effects/"),
                 fld("sound", "asset", "", "Looping or impact sound shader.", false, "sounds/")
             }));

    add_arch("light", "level1", "entities/", "idSnapMapGameEntity_Light", "gold", "sun",
             "Dynamic SnapMap point or projected light tile.",
             "type light\nname \"Argent Lamp\"\ncolor { 1.0, 0.4, 0.2, 1.0 }\nintensity 2.5\nradius { 256, 256, 256 }\n",
             with_meta({
                 fld("base", "decl", "snapmaps/light/user_dynamic_point", "Base light entityDef.", false, "entities/"),
                 fld("color", "color", "1 1 1 1", "RGBA light color."),
                 fld("colour", "color", "1 1 1 1", "RGBA light colour."),
                 fld("intensity", "number", "1.0", "Light brightness multiplier."),
                 fld("radius", "vec3", "256 256 256", "XYZ light volume extents."),
                 fld("cast_shadows", "bool", "false", "Enable shadow atlas casting."),
                 fld("shadows", "bool", "false", "Enable shadow atlas casting."),
                 fld("material", "asset", "", "Projected light gobo/falloff material.", false, "materials/"),
                 fld("light_type", "string", "", "Point or projected light mode."),
                 fld("start_on", "bool", "true", "Lit when map starts.")
             }));

    add_arch("trigger", "level1", "entities/", "idVolume_Trigger_Editable", "teal", "scan",
             "Editable box trigger volume firing enter/exit/use logic events.",
             "type trigger\nname \"Zone Trigger\"\nbounds { 128, 128, 128 }\nsync true\n",
             with_meta({
                 fld("base", "decl", "snapmaps/triggers/box/box", "Base trigger entityDef.", false, "entities/"),
                 fld("bounds", "vec3", "128 128 128", "Trigger box dimensions."),
                 fld("filter", "string", "", "Activator team/actor filter."),
                 fld("visible", "bool", "true", "Visible in editor/game."),
                 fld("message", "string", "", "On-screen interaction prompt."),
                 fld("model", "asset", "", "Optional visual proxy model.", false, "meshes/"),
                 fld("material", "asset", "", "Optional surface material.", false, "materials/"),
                 fld("sync", "bool", "true", "Synchronize co-op activation.")
             }));

    add_arch("volume", "level1", "entities/", "idVolume_Blocking", "teal", "box-select",
             "Blocking, gravity, water, or navmesh modifier volume.",
             "type volume\nname \"Gravity Volume\"\nbounds { 256, 256, 192 }\ngravity 0.35\n",
             with_meta({
                 fld("base", "decl", "snapmaps/volume/blocking", "Base volume entityDef.", false, "entities/"),
                 fld("bounds", "vec3", "128 128 128", "Volume XYZ dimensions."),
                 fld("filter", "string", "", "Entity filter."),
                 fld("gravity", "number", "1.0", "Gravity scale inside volume."),
                 fld("water", "bool", "false", "Enable swimming/water physics."),
                 fld("material", "asset", "", "Volume boundary material.", false, "materials/"),
                 fld("visible", "bool", "true", "Draw volume mesh."),
                 fld("solid", "bool", "true", "Block physics entities."),
                 fld("navmesh", "bool", "false", "Cut AAS AI navmesh.")
             }));

    add_arch("pickup", "level1", "entities/", "idSnapMapGameEntity_Spawner", "green", "package",
             "Respawning item, health, armor, or custom pickup spawner.",
             "type pickup\nname \"Argent Shard\"\nitem \"prop/coop/health_medium\"\nrespawn_time 15\n",
             with_meta({
                 fld("base", "decl", "snapmaps/pickups/coop_pickup_spawner_ammo_box", "Base spawner.", false, "entities/"),
                 fld("item", "decl", "", "Static pickup entityDef.", true, "entities/"),
                 fld("drop_item", "decl", "", "Pinata drop entityDef.", false, "entities/"),
                 fld("model", "asset", "", "Preview model.", false, "meshes/"),
                 fld("spawn_on_start", "bool", "true", "Spawn item on map start."),
                 fld("respawn_time", "number", "15", "Seconds before respawn."),
                 fld("fx", "asset", "", "Idle aura FX.", false, "effects/"),
                 fld("sound", "asset", "", "Pickup sound shader.", false, "sounds/")
             }));

    add_arch("fx_emitter", "level1", "entities/", "idEntityFx", "violet", "sparkles",
             "World FX emitter tile playing an effects/*.decl loop or burst.",
             "type fx_emitter\nname \"Hell Embers\"\nfx \"effects/hell/embers\"\nstart_on true\n",
             with_meta({
                 fld("base", "decl", "func/fx", "Base FX entityDef.", false, "entities/"),
                 fld("fx", "asset", "", "FX decl path.", true, "effects/"),
                 fld("start_on", "bool", "true", "Begin emitting on spawn."),
                 fld("color", "color", "1 1 1 1", "Tint color."),
                 fld("colour", "color", "1 1 1 1", "Tint colour."),
                 fld("scale", "vec3", "1 1 1", "Emitter scale."),
                 fld("sound", "asset", "", "Companion ambient sound.", false, "sounds/")
             }));

    add_arch("door", "level1", "entities/", "idInteractable_Obstacle_SnapDoor", "module", "door-open",
             "Animated interactable SnapMap door obstacle with lock state.",
             "type door\nname \"Blast Door\"\nmodel \"meshes/doors/blast.md6\"\nlocked false\n",
             with_meta({
                 fld("base", "decl", "snapmaps/doors/hell_door_hell_basic", "Base door entityDef.", false, "entities/"),
                 fld("model", "asset", "", "Door MD6 or static model.", true, "meshes/"),
                 fld("animweb", "asset", "", "Door open/close animWeb.", false, "decls/animweb/"),
                 fld("initial_state", "string", "closed", "Initial animWeb state."),
                 fld("locked", "bool", "false", "Start locked."),
                 fld("sound", "asset", "", "Open/close sound shader.", false, "sounds/"),
                 fld("scale", "vec3", "1 1 1", "Door scale.")
             }));

    add_arch("hazard", "level1", "entities/", "idVolume_ToggleableDamageOverTime", "rust", "flame",
             "Toggleable damage-over-time hazard volume (lava, acid, radiation, electricity).",
             "type hazard\nname \"Argent Plasma Pool\"\nbounds { 192, 192, 48 }\ndamage_scale 15\ninterval 500\n",
             with_meta({
                 fld("base", "decl", "snapmaps/hazards/invisible_hazard", "Base hazard entityDef.", false, "entities/"),
                 fld("bounds", "vec3", "128 128 128", "Hazard AABB dimensions."),
                 fld("damage", "asset", "", "Damage decl.", false, "decls/damage/"),
                 fld("damage_scale", "number", "10", "Damage multiplier."),
                 fld("interval", "int", "960", "Milliseconds between damage ticks."),
                 fld("fx", "asset", "", "Hazard surface FX.", false, "effects/"),
                 fld("sound", "asset", "", "Hazard loop sound.", false, "sounds/"),
                 fld("start_on", "bool", "true", "Active on map start.")
             }));

    add_arch("entity", "level1", "entities/", "idEntity", "blue", "cube",
             "Generic Rule-46 entityDef wrapper lowering directly to DOOM 2016 entityDef.",
             "type entity\nbase \"prop/static\"\nmodel \"meshes/props/pillar.bmodel\"\n",
             with_meta({
                 fld("base", "decl", "prop/static", "Parent entityDef.", false, "entities/"),
                 fld("model", "asset", "", "Render model.", false, "meshes/"),
                 fld("material", "asset", "", "Custom material.", false, "materials/"),
                 fld("health", "number", "0", "Hit points."),
                 fld("fx", "asset", "", "FX decl.", false, "effects/"),
                 fld("sound", "asset", "", "Sound shader.", false, "sounds/"),
                 fld("scale", "vec3", "1 1 1", "XYZ scale.")
             }));

    /* ---- Level 2 Domain Archetypes (9) ---- */
    add_arch("enemy", "level2", "entities/", "idAI2", "rust", "skull",
             "Custom or ported idAI2 demon actor with animWeb, gore, stagger, and Toybox encounter tile.",
             "type enemy\nname \"Custom Demon\"\nstandin \"ai/heavy/hellknight\"\nmodel \"meshes/characters/demon.md6\"\nhealth 850\n",
             with_meta({
                 fld("standin", "decl", "ai/fodder/imp", "Donor stock AI entityDef stand-in.", true, "entities/"),
                 fld("base", "decl", "", "Base actor entityDef.", false, "entities/"),
                 fld("model", "asset", "", "Actor .md6.decl rig.", true, "meshes/"),
                 fld("animweb", "asset", "", "Actor animWeb state graph.", false, "decls/animweb/"),
                 fld("health", "number", "500", "Base hit points."),
                 fld("stagger", "number", "0.25", "Glory-kill stagger health threshold."),
                 fld("chainsaw_fuel", "int", "3", "Chainsaw pip cost (1=fodder, 3=heavy, 5=superheavy, 0=immune)."),
                 fld("fov", "number", "160", "Perception field-of-view in degrees."),
                 fld("height", "number", "96", "Collision capsule height in game units."),
                 fld("scale", "vec3", "1 1 1", "Render & hitbox scale."),
                 fld("gore", "asset", "", "Gore container / wound decl.", false, "decls/gorewounds/"),
                 fld("damage", "asset", "", "EntityDamage hit-group decl.", false, "decls/entitydamage/"),
                 fld("behavior", "asset", "", "AI behavior decl.", false, "decls/aibehavior/"),
                 fld("targeting", "asset", "", "AI targeting decl.", false, "decls/targeting/"),
                 fld("fx", "asset", "", "Actor FX table decl.", false, "effects/"),
                 fld("drops", "asset", "", "LootDrop decl.", false, "decls/lootdrop/"),
                 fld("burnaway", "bool", "true", "Enable corpse burn-away shader."),
                 fld("teleport_in", "bool", "true", "Play hell-portal spawn FX."),
                 fld("scripted_combat", "bool", "true", "Drive combat brain from Enemy SDK Lua.")
             }));

    add_arch("weapon", "level2", "weapons/", "idDeclWeapon", "rust", "crosshair",
             "Custom 1P/3P DOOM 2016 weapon family with viewmodel rig, fire feel, mods, and Toybox pickup.",
             "type weapon\nname \"Argent Caster\"\nbase \"weapon/player/coop/loadout/plasma_rifle_base\"\nviewmodel {\n    model \"meshes/weapons/caster_1p.md6\"\n}\n",
             with_meta({
                 fld("base", "decl", "weapon/player/coop/loadout/pistol_mp_base", "Donor stock weapon decl.", false, "decls/weapon/"),
                 fld("worldmodel", "asset", "", "3P pickup/co-op model.", false, "meshes/"),
                 fld("ammo", "decl", "", "Ammo decl.", false, "decls/ammo/"),
                 fld("slot", "string", "primary", "Loadout slot."),
                 fld("damage", "asset", "", "Primary damage decl.", false, "decls/damage/"),
                 fld("projectile", "asset", "", "Fired projectile decl.", false, "decls/projectile/"),
                 fld("fx", "asset", "", "Muzzle & impact FX decl.", false, "effects/"),
                 fld("sound", "asset", "", "Fire sound shader.", false, "sounds/"),
                 fld("rate", "number", "6.0", "Rounds per second."),
                 fld("spread", "number", "1.5", "Cone spread in degrees."),
                 fld("clip_size", "int", "30", "Magazine capacity."),
                 fld("viewmodel", "block", "", "1P hands/weapon MD6 rig and clip bindings."),
                 fld("mod", "block", "", "Weapon mod variant block (`mod <id> { ... }`).")
             }),
             {
                 { "viewmodel", false, "1P viewmodel rig and clip bindings.", {
                     fld("model", "asset", "", "1P weapon .md6.decl.", true, "meshes/"),
                     fld("hands", "asset", "", "1P hands subweb override.", false, "decls/animweb/"),
                     fld("muzzle", "string", "tag_muzzle", "Muzzle socket tag.", false, "joint"),
                     fld("clip", "string", "", "Clip binding (`clip fire \"...\"`).", false, "clip"),
                     fld("fov", "number", "80", "Viewmodel FOV.")
                 }},
                 { "mod", true, "Weapon mod variant (`mod <id> { ... }`).", {
                     fld("name", "string", "", "Mod display title."),
                     fld("description", "string", "", "Mod Toybox description."),
                     fld("projectile", "asset", "", "Mod projectile override.", false, "decls/projectile/"),
                     fld("damage", "asset", "", "Mod damage override.", false, "decls/damage/"),
                     fld("rate", "number", "4.0", "Mod fire rate."),
                     fld("edit", "block", "", "Raw idDeclWeapon edit overrides.")
                 }}
             });

    add_arch("logic_node", "level2", "entities/logic/", "idSnapMapLogicEntity", "teal", "git-branch",
             "Custom SnapMap Toybox logic node with typed input pins, output pins, and inspector properties.",
             "type logic_node\nname \"Custom Logic Relay\"\ninputs {\n    Trigger \"Fire the relay\"\n}\noutputs {\n    OnTriggered \"Fired when triggered\"\n}\n",
             with_meta({
                 fld("node_type", "string", "", "Unique runtime logic node identifier for `on.node_input`."),
                 fld("model", "asset", "", "Editor 3D tile badge model.", false, "meshes/"),
                 fld("inputs", "block", "", "Input pins callable by SnapMap conductors."),
                 fld("outputs", "block", "", "Output pins fired via `node:fire_output(...)`."),
                 fld("properties", "block", "", "Author-editable SnapMap property inspector fields.")
             }),
             {
                 { "inputs", false, "SnapMap logic input pins.", {} },
                 { "outputs", false, "SnapMap logic output pins.", {} },
                 { "properties", false, "SnapMap inspector properties.", {
                     fld("type", "enum", "float", "Property value type.", false, "",
                         {"float", "int", "bool", "string", "enum", "vec3", "color", "decl"}),
                     fld("default", "string", "", "Default property value."),
                     fld("min", "number", "0", "Minimum numeric value."),
                     fld("max", "number", "100", "Maximum numeric value."),
                     fld("options", "block", "", "Enum choice strings.")
                 }}
             });

    add_arch("module", "level2", "map-modules/", "idDeclSnapModule", "module", "layers",
             "Custom SnapMap 3D room/arena module with BCM8 collision, 8-hull AAS2 navmesh, and portals.",
             "type module\nname \"Argent Chamber\"\nsource room\n",
             with_meta({
                 fld("source", "enum", "room", "Module geometry source.", true, "", {"room", "scene", "stock"}),
                 fld("model", "asset", "", "Visual room .bmodel.", false, "meshes/"),
                 fld("collision", "asset", "", "Cooked .bcm collision model.", false, "meshes/"),
                 fld("bounds", "vec3", "1024 1024 512", "Module extents."),
                 fld("portals", "block", "", "Doorway connection portals."),
                 fld("environment", "asset", "", "Default module atmosphere decl.", false, "environments/")
             }));

    add_arch("player_skin", "level2", "player/skins/", "idPlayer", "gold", "user",
             "Custom 1P hands + 3P 91-joint Slayer/Marine skin selectable in SnapMap.",
             "type player_skin\nname \" Praetor Sentinel\"\nfirst_person \"meshes/player/fp_hands.md6\"\nthird_person \"meshes/player/tp_body.md6\"\n",
             {
                 fld("name", "string", "", "Player skin picker title.", true),
                 fld("description", "string", "", "Skin description."),
                 fld("first_person", "asset", "", "1P arms/hands MD6 decl.", false, "meshes/"),
                 fld("third_person", "asset", "", "3P 91-joint body MD6 decl.", true, "meshes/"),
                 fld("fallback", "string", "default", "Stock fallback armor set.")
             });

    add_arch("hud", "level2", "player/huds/", "idPlayerHud", "blue", "layout-dashboard",
             "Custom player visor HUD theme driven by client `on.hud_paint` Lua.",
             "type hud\nname \"Sentinel Visor\"\nscript \"scripts/sentinel_hud.lua\"\n",
             {
                 fld("name", "string", "", "HUD theme picker title.", true),
                 fld("description", "string", "", "HUD theme description."),
                 fld("script", "asset", "", "Client HUD Lua script path.", true, "scripts/")
             });

    add_arch("crosshair", "level2", "player/crosshairs/", "idPlayerHud", "blue", "crosshair",
             "Custom procedural Lua or material crosshair reticle.",
             "type crosshair\nname \"Argent Chevron\"\nmaterial \"materials/ui/reticle_chevron\"\nsize 48\n",
             {
                 fld("name", "string", "", "Crosshair picker title.", true),
                 fld("description", "string", "", "Crosshair description."),
                 fld("script", "asset", "", "Procedural reticle Lua script.", false, "scripts/"),
                 fld("material", "asset", "", "Reticle GUI material.", false, "materials/"),
                 fld("size", "int", "48", "Pixel size (1..65535).")
             });

    add_arch("speech", "level2", "sounds/", "idSoundShader", "teal", "mic",
             "Deterministic offline SAPI/PCM voice synthesis declaration baked at Refresh/build time.",
             "type speech\ntext \"Warning: Argent containment breach detected.\"\npitch -2\nrate 0\nvolume 100\n",
             {
                 fld("text", "string", "", "Spoken dialogue line to bake into 16-bit PCM WAV.", true),
                 fld("voice", "string", "", "Voice profile name."),
                 fld("rate", "int", "0", "Speech rate (-10 to 10)."),
                 fld("pitch", "int", "0", "Pitch shift (-10 to 10)."),
                 fld("volume", "int", "100", "Output gain percentage (0 to 100)."),
                 fld("sample_rate", "int", "24000", "PCM sample rate in Hz (8000 to 48000).")
             });

    add_arch("episode", "level2", "gameplay/", "idDeclSnapMapList", "gold", "map",
             "Multi-map campaign episode manifest with checkpoint slots and validated loadout handoff.",
             "type episode\nname \"Shadows of Argent D'Nur\"\nchapters {\n    \"ch01_breach\"\n}\n",
             with_meta({
                 fld("author", "string", "", "Episode author."),
                 fld("chapters", "block", "", "Ordered chapter map list."),
                 fld("progression", "block", "", "Allowed carryover weapons and perks.")
             }));

    /* ---- Graphics SDK Looks & Decls (10) ---- */
    std::vector<CiArchetypeField> layered_fields = {
        fld("wounds", "enum", "yes", "Support gore wound clipping on skinned characters.", false, "", {"yes", "no"}),
        fld("layermask", "asset", "", "RGBA mask blending layers 1..4.", false, "textures/"),
        fld("baseheight", "asset", "0.5", "Base height image or scalar 0..1.", false, "textures/"),
        fld("baseheightblend", "number", "1.0", "Base height blend contrast."),
        fld("basetiling", "vec2", "{ 2, 2 }", "Base UV tiling."),
        fld("basescroll", "vec2", "{ 0, 0 }", "Base UV scroll speed."),
        fld("baseglow", "vec3", "{ 0, 0, 0 }", "Base RGB emissive glow."),
        fld("burn", "asset", "", "Corpse burn-away mask texture.", false, "textures/"),
        fld("burnglow", "asset", "", "Burn-away edge glow texture.", false, "textures/"),
        fld("burnblood", "asset", "", "Burn-away blood reveal texture.", false, "textures/"),
        fld("burntiling", "vec2", "{ 4, 4 }", "Burn mask UV tiling."),
        fld("burnnoise", "vec4", "{ 1, 4, 0.7, 0.4 }", "Burn noise parameters."),
        fld("burnheat", "vec3", "{ 1, 0.07, 0 }", "Burn ember RGB color.")
    };
    const char *layer_sufs[] = { "", "normal", "smoothness", "height", "specular", "glow", "repeat", "tiling", "scroll", "coverage", "heightblend", "softness", "weights" };
    for (int li = 1; li <= 4; li++) {
        for (const char *sf : layer_sufs) {
            std::string kn = "layer" + std::to_string(li) + sf;
            bool is_img = (std::strcmp(sf, "") == 0 || std::strcmp(sf, "normal") == 0 || std::strcmp(sf, "smoothness") == 0 ||
                           std::strcmp(sf, "height") == 0 || std::strcmp(sf, "specular") == 0 || std::strcmp(sf, "glow") == 0);
            layered_fields.push_back(fld(kn.c_str(), is_img ? "asset" : "number", "",
                                         ("Layer " + std::to_string(li) + " " + (*sf ? sf : "albedo") + " input.").c_str(),
                                         false, is_img ? "textures/" : ""));
        }
    }
    add_arch("layered", "graphics", "materials/", "idMaterial2", "violet", "layers",
             "4-layer height-blended PBR surface look with optional wound clip and corpse burn-away.",
             "type layered\nwounds yes\nlayermask \"textures/custom/mask.tga\"\nlayer1 { 0.45, 0.12, 0.08 }\nlayer1smoothness 0.65\n",
             std::move(layered_fields));

    add_arch("particle", "graphics", "materials/", "idMaterial2", "violet", "sparkles",
             "Lit, unlit, or explosion uberparticle shader look with soft depth fade, erosion, and colour ramp.",
             "type particle\nlighting unlit\nglow 4.0\nsoftdistance 8.0\n",
             {
                 fld("lighting", "enum", "unlit", "Particle lighting mode.", false, "", {"unlit", "lit", "explosion"}),
                 fld("glow", "number", "1.0", "Emissive brightness multiplier."),
                 fld("glowmask", "asset", "", "Emissive mask sheet.", false, "textures/"),
                 fld("glowmaskcolour", "vec3", "{ 1, 0.4, 0.1 }", "Primary glow mask RGB."),
                 fld("glowmaskcolour2", "vec3", "{ 1, 0.8, 0.3 }", "Secondary lit glow mask RGB."),
                 fld("glowmaskstrength", "number", "1.0", "Glow mask strength."),
                 fld("gradient", "vec4", "{ 1, 0.5, 0, 1, 0.1, 0 }", "6-float explosion heat gradient."),
                 fld("nearfade", "vec2", "{ 40, 8 }", "Camera near-plane fade start/end."),
                 fld("farfade", "vec2", "{ 128, 256 }", "Distance fade start/end."),
                 fld("softdistance", "number", "5.0", "Soft depth intersection fade in units."),
                 fld("depthoffset", "number", "0.0", "View-space depth bias."),
                 fld("litscale", "number", "1.0", "Scene light contribution scale."),
                 fld("erosion", "enum", "no", "Alpha erosion dissolve.", false, "", {"yes", "no"}),
                 fld("colourramp", "asset", "", "1D colour ramp LUT texture.", false, "textures/"),
                 fld("colourrampspace", "enum", "srgb", "Colour ramp decoding space.", false, "", {"srgb", "linear"}),
                 fld("coverage", "vec2", "{ 1, 1 }", "Alpha coverage scale."),
                 fld("viewanglefade", "number", "0.0", "Grazing angle fade threshold 0..1.")
             });

    add_arch("distortion", "graphics", "materials/", "idMaterial2", "violet", "waves",
             "Screen-space heat-haze / shockwave refraction material look.",
             "type distortion\nstrength 0.35\n",
             { fld("strength", "number", "1.0", "Refraction UV offset gain (>= 0).") });

    add_arch("ribbon", "graphics", "materials/", "idMaterial2", "violet", "activity",
             "Trail / arc ribbon material look with length fade, age fade, colour, and flipbook atlas.",
             "type ribbon\nlengthfade { 0.1, 0.85 }\ncolour { 1.0, 0.25, 0.1, 1.0 }\nsoftdistance 6.0\n",
             {
                 fld("lengthfade", "vec2", "{ 0.1, 0.9 }", "Head/tail fade fractions 0..1."),
                 fld("lifefade", "vec2", "{ 0.0, 0.8 }", "Birth/death fade fractions 0..1."),
                 fld("colour", "vec4", "{ 1, 1, 1, 1 }", "Birth RGBA colour."),
                 fld("deathcolour", "vec4", "{ 1, 0.2, 0, 0 }", "Death RGBA colour."),
                 fld("softdistance", "number", "4.0", "Soft depth intersection distance."),
                 fld("flipbook", "vec2", "{ 4, 4 }", "Atlas columns and rows."),
                 fld("colourramp", "asset", "", "Flipbook colour ramp.", false, "textures/"),
                 fld("motionmap", "asset", "", "Optical-flow motion vector atlas.", false, "textures/"),
                 fld("motionscale", "vec2", "{ 0.02, 0.02 }", "Optical-flow UV blend scale.")
             });

    add_arch("softsurface", "graphics", "materials/", "idMaterial2", "violet", "cloud",
             "Two-sided depth-softened mesh card / energy shield surface look with optional flipbook.",
             "type softsurface\nsoftdistance 12.0\n",
             {
                 fld("softdistance", "number", "10.0", "Soft depth intersection fade in game units."),
                 fld("flipbook", "vec2", "{ 4, 4 }", "Optional flipbook grid columns and rows."),
                 fld("colourramp", "asset", "", "Optional flipbook colour ramp.", false, "textures/"),
                 fld("motionmap", "asset", "", "Optional optical-flow motion map.", false, "textures/"),
                 fld("motionscale", "vec2", "{ 0.02, 0.02 }", "Motion vector UV offset.")
             });

    add_arch("recolourable", "graphics", "materials/", "idMaterial2", "violet", "palette",
             "5-channel RGBA mask-driven armor/weapon tinting, camo pattern, battle scratches, dirt, and glow look.",
             "type recolourable\nregions \"textures/armor/mask.tga\"\nprimary { 0.24, 0.34, 0.22 }\nsecondary { 0.78, 0.52, 0.14 }\nshine 0.65\n",
             {
                 fld("regions", "asset", "", "5-channel RGBA recolour mask texture.", true, "textures/"),
                 fld("primary", "vec3", "{ 0.3, 0.35, 0.3 }", "Primary armor tint RGB (R > 130)."),
                 fld("secondary", "vec3", "{ 0.7, 0.5, 0.15 }", "Secondary accent tint RGB (B > 130)."),
                 fld("pattern", "asset", "", "Tiling camo/carbon pattern texture (B < 125).", false, "textures/"),
                 fld("patterncolours", "vec4", "{ 0.2, 0.2, 0.2, 0.4, 0.4, 0.4 }", "Two RGB pattern colours in braces."),
                 fld("scratches", "vec3", "{ 0.75, 0.75, 0.78 }", "Edge metal scratch reveal RGB (G channel)."),
                 fld("dirt", "vec3", "{ 0.12, 0.10, 0.08 }", "Cavity grime/dirt RGB."),
                 fld("glow", "vec3", "{ 1.0, 0.25, 0.05 }", "Emissive glow RGB (R < 125)."),
                 fld("detail", "asset", "", "Micro-detail tiling normal map.", false, "textures/"),
                 fld("shine", "number", "0.5", "Specular smoothness 0..1.")
             });

    add_arch("sky", "graphics", "materials/", "idMaterial2", "teal", "cloud-sun",
             "Linear-RGBA8 (srgb=0 DeGamma) cubemap skybox portal material look.",
             "type sky\nimage \"textures/sky/argent_nebula.tga\"\n",
             { fld("image", "asset", "", "Linear RGBA8 (srgb=0) cubemap image path.", true, "textures/") });

    std::vector<CiArchetypeField> fx_item_common = {
        fld("starts", "number", "0", "Start delay in seconds."),
        fld("lasts", "number", "0.5", "Active duration in seconds."),
        fld("fadein", "number", "0.05", "Fade-in seconds."),
        fld("fadeout", "number", "0.15", "Fade-out seconds."),
        fld("repeats", "number", "0", "Repeat interval in seconds."),
        fld("offset", "vec3", "0 0 0", "Local XYZ offset."),
        fld("at", "string", "", "Socket tag or bone attachment.", false, "joint"),
        fld("when", "string", "", "FX condition event name."),
        fld("follows", "enum", "parent", "Attachment follow mode.", false, "", {"fixed", "parent"}),
        fld("colour", "vec3", "{ 1, 0.5, 0.2 }", "RGB colour."),
        fld("brightness", "number", "2.0", "Intensity / brightness."),
        fld("size", "number", "32", "Radius or billboard size."),
        fld("reach", "number", "192", "Light/shake attenuation radius."),
        fld("material", "asset", "", "Stage material.", false, "materials/"),
        fld("image", "asset", "", "Texture image.", false, "textures/"),
        fld("model", "asset", "", "Mesh model.", false, "meshes/"),
        fld("sound", "asset", "", "Sound shader.", false, "sounds/"),
        fld("count", "int", "24", "Particle count."),
        fld("burst", "enum", "yes", "Single burst vs continuous.", false, "", {"yes", "no"}),
        fld("life", "number", "0.8", "Particle lifetime (s)."),
        fld("from", "enum", "point", "Emitter shape.", false, "", {"point", "sphere", "ring", "box", "disc", "surface"}),
        fld("direction", "enum", "outward", "Emission direction.", false, "", {"up", "outward", "camera", "motion", "free"}),
        fld("speed", "number", "180", "Initial particle speed (u/s)."),
        fld("spread", "number", "35", "Cone spread (deg)."),
        fld("fall", "number", "0.5", "Gravity fall factor."),
        fld("drag", "number", "0.2", "Air drag."),
        fld("lighting", "enum", "unlit", "Lighting mode.", false, "", {"unlit", "lit"}),
        fld("bounce", "number", "0.3", "Surface restitution.")
    };
    const char *fx_items_15[] = {
        "light", "decal", "shake", "flash", "screen", "blur", "focus", "flare",
        "trail", "model", "sound", "glow", "environment", "wind", "particles"
    };
    std::vector<CiArchetypeField> fx_root_fields = {
        fld("lasts", "number", "1.5", "Total effect duration in seconds.")
    };
    std::vector<CiArchetypeSubBlock> fx_subs;
    for (const char *it_name : fx_items_15) {
        fx_root_fields.push_back(fld(it_name, "block", "", ("Effect " + std::string(it_name) + " stage block.").c_str()));
        fx_subs.push_back({ it_name, true, ("Effect " + std::string(it_name) + " item.").c_str(), fx_item_common });
    }
    add_arch("effect", "graphics", "effects/", "idDeclFX", "violet", "zap",
             "Multi-stage Graphics SDK FX declaration (15 item kinds + pulse/flicker/fade/curve evaluators).",
             "type effect\nlasts 1.2\nlight muzzle {\n    colour { 1.0, 0.45, 0.15 }\n    brightness 4.0\n    reach 220\n    lasts 0.12\n}\nparticles sparks {\n    material \"materials/fx/spark\"\n    count 18\n    speed 320\n}\n",
             std::move(fx_root_fields), std::move(fx_subs));

    add_arch("environment", "graphics", "environments/", "idDeclEnv", "teal", "sun-snow",
             "Post-process color grading, exposure, bloom, vignette, film grain, and distance/height fog decl.",
             "type environment\nfog { 0.18, 0.06, 0.04 }\nfogdensity 0.0005\nbloom 0.35\nexposure 0.1\n",
             {
                 fld("fog", "vec3", "{ 0.15, 0.08, 0.06 }", "Fog RGB color."),
                 fld("fogdensity", "number", "0.0004", "Exponential fog density."),
                 fld("fogstart", "number", "128", "Fog start distance (u)."),
                 fld("fogend", "number", "4096", "Fog full-opacity distance (u)."),
                 fld("bloom", "number", "0.35", "Bloom intensity."),
                 fld("exposure", "number", "0.0", "Exposure compensation (EV)."),
                 fld("saturation", "number", "1.0", "Color saturation multiplier."),
                 fld("tint", "vec3", "{ 1, 1, 1 }", "Linear RGB color grade tint."),
                 fld("vignette", "number", "0.2", "Screen edge vignette strength."),
                 fld("vignettecolour", "vec3", "{ 0, 0, 0 }", "Vignette RGB tint."),
                 fld("grain", "number", "0.05", "Film grain intensity."),
                 fld("fringe", "number", "0.02", "Chromatic aberration fringe."),
                 fld("blend", "number", "0.5", "Zone transition blend time (s).")
             });

    add_arch("wound", "graphics", "wounds/", "idDeclGoreWound", "rust", "scissors",
             "Declarative gore wound sphere, dismemberment submesh swap, gib throw, and blood spray decl.",
             "type wound\nkind limb\nparts { \"arm_left\" }\nblood spray\n",
             {
                 fld("kind", "enum", "limb", "Wound severity class.", true, "", {"small", "big", "headshot", "limb"}),
                 fld("parts", "block", "", "Skeleton bones / hit-groups covered by this wound."),
                 fld("opens", "string", "", "Wound mask channel or radius."),
                 fld("inonehit", "number", "120", "Single-hit damage threshold."),
                 fld("shows", "block", "", "Gore cap submeshes revealed on open."),
                 fld("cuts", "block", "", "Intact limb submeshes hidden on open."),
                 fld("blood", "enum", "spray", "Blood FX preset.", false, "", {"spray", "pool", "both", "none"}),
                 fld("throws", "asset", "", "Severed gib projectile/breakable.", false, "entities/"),
                 fld("whilealive", "enum", "yes", "Allow triggering before death.", false, "", {"yes", "no"}),
                 fld("ragdoll", "string", "", "AF body separation target.")
             });

    /* ---- Phase 8 Frontier Archetypes (17 + aliases = 18) ---- */
    add_arch("playable_demon", "frontier", "entities/playable/", "idProp_Coop", "rust", "flame",
             "Phase 8 Frontier 1: Co-op replicated playable custom MD6 demon transformation rune (`playable.lua` 11-point lossless Marine revert).",
             "type playable_demon\ntitle \"Demon Rune: Marauder\"\navatar \"ai/demon/marauder\"\nhealth 600\narmor 200\nduration 45.0\nspeed_scale 1.22\ncamera_distance 145\ncamera_right 26\ncamera_up 74\nfov 96\nhud_theme \"playable_marauder\"\n",
             with_meta({
                 fld("model", "asset", "meshes/props/hell/demon_rune_01.lwo", "World Demon Rune pad model.", false, "meshes/"),
                 fld("avatar", "decl", "", " Networked idAI2 / MD6 + animWeb puppet actor decl.", true, "entities/"),
                 fld("health", "number", "600", "Demon health pool."),
                 fld("armor", "number", "200", "Demon armor pool."),
                 fld("duration", "number", "45.0", "Transform duration in seconds (0 = until revert/death)."),
                 fld("speed_scale", "number", "1.2", "Ground movement speed multiplier."),
                 fld("gravity_scale", "number", "1.0", "Physics gravity multiplier."),
                 fld("flight", "bool", "false", "Enable 3D airborne noclip flight locomotion."),
                 fld("camera_distance", "number", "145", "3P spring-arm camera distance (u)."),
                 fld("camera_right", "number", "26", "3P over-shoulder horizontal offset (u)."),
                 fld("camera_up", "number", "74", "3P vertical pivot height (u)."),
                 fld("fov", "number", "96", "Transformed camera field of view (deg)."),
                 fld("hud_theme", "string", "", "Registered client `hud.register_theme` id."),
                 fld("abilities", "block", "", "Declarative ability cooldown & anim bindings."),
                 fld("sound_enter", "asset", "", "Sound shader played on transformation.", false, "sounds/"),
                 fld("sound_exit", "asset", "", "Sound shader played on revert.", false, "sounds/"),
                 fld("fx_enter", "asset", "", "FX spawned on transformation.", false, "effects/"),
                 fld("fx_exit", "asset", "", "FX spawned on revert.", false, "effects/")
             }));

    add_arch("vehicle", "frontier", "entities/vehicles/", "idProp_Coop", "gold", "car",
             "Phase 8 Frontier 1: Pilotable ground or flying vehicle chassis with 3P/cockpit camera and mounted weapons.",
             "type vehicle\ntitle \"UAC Hover Tank\"\nmodel \"meshes/vehicles/hover_tank.md6\"\nhealth 1200\nflight false\ncamera_distance 220\nprojectile \"projectile/player/gauss_siege\"\nmuzzle_tag \"tag_cannon\"\n",
             with_meta({
                 fld("model", "asset", "", "Vehicle chassis MD6 or static model.", true, "meshes/"),
                 fld("avatar", "decl", "", "Optional animated chassis actor decl.", false, "entities/"),
                 fld("seat_offset", "vec3", "0 0 24", "Pilot carrier offset."),
                 fld("health", "number", "1000", "Vehicle hull hit points."),
                 fld("armor", "number", "300", "Vehicle shield hit points."),
                 fld("duration", "number", "0", "Max pilot duration (0 = unlimited)."),
                 fld("speed_scale", "number", "1.45", "Movement speed scale."),
                 fld("gravity_scale", "number", "1.0", "Gravity scale."),
                 fld("flight", "bool", "false", "Full 6-DOF hover/drone flight."),
                 fld("camera_distance", "number", "210", "3P chase camera boom distance."),
                 fld("camera_right", "number", "0", "3P camera right offset."),
                 fld("camera_up", "number", "88", "3P camera vertical offset."),
                 fld("fov", "number", "98", "Pilot camera FOV."),
                 fld("projectile", "asset", "", "Primary cannon projectile decl.", false, "decls/projectile/"),
                 fld("muzzle_tag", "string", "tag_muzzle", "Weapon muzzle socket tag.", false, "joint"),
                 fld("hud_theme", "string", "", "Vehicle cockpit HUD theme."),
                 fld("abilities", "block", "", "Vehicle weapon/boost ability slots."),
                 fld("sound_enter", "asset", "", "Mount engine start sound.", false, "sounds/"),
                 fld("sound_exit", "asset", "", "Dismount engine shutdown sound.", false, "sounds/")
             }));

    add_arch("turret", "frontier", "entities/turrets/", "idProp_Coop", "rust", "locate-fixed",
             "Phase 8 Frontier 1: Mountable, autonomous AI, or hybrid stationary weapon emplacement with clamped yaw/pitch cone and heat meter.",
             "type turret\ntitle \"Sentinel Autocannon\"\nmode \"hybrid\"\nmodel \"meshes/turrets/autocannon.md6\"\nyaw_limit 75\npitch_limit 45\nmuzzle_tag \"tag_muzzle\"\nprojectile \"projectile/player/heavy_assault_rifle\"\n",
             with_meta({
                 fld("mode", "enum", "hybrid", "Turret control mode.", false, "", {"mountable", "autonomous", "hybrid"}),
                 fld("model", "asset", "", "Turret MD6 or static model.", true, "meshes/"),
                 fld("avatar", "decl", "", "Autonomous AI actor base.", false, "entities/"),
                 fld("team", "enum", "TEAM_ONE", "Default autonomous allegiance.", false, "", {"TEAM_ONE", "TEAM_DEMON", "TEAM_TWO", "TEAM_NEUTRAL"}),
                 fld("yaw_limit", "number", "75", "Half-angle horizontal traverse limit (deg)."),
                 fld("pitch_limit", "number", "45", "Vertical elevation clamp (deg)."),
                 fld("turn_rate", "number", "140", "Slew rate in deg/sec."),
                 fld("muzzle_tag", "string", "tag_muzzle", "Barrel muzzle joint/tag.", false, "joint"),
                 fld("camera_tag", "string", "tag_camera", "Gunner optic joint/tag.", false, "joint"),
                 fld("seat_offset", "vec3", "-56 0 0", "Gunner seat offset."),
                 fld("cockpit", "bool", "false", "Hide gunner body inside enclosed cupola."),
                 fld("projectile", "asset", "", "Fired projectile decl.", true, "decls/projectile/"),
                 fld("cooldown", "number", "0.12", "Seconds between shots."),
                 fld("heat_per_shot", "number", "0.04", "Heat added per shot (0..1)."),
                 fld("overheat_cooldown", "number", "2.5", "Vent lockout duration on overheat (s)."),
                 fld("health", "number", "500", "Turret hit points.")
             }));

    add_arch("equipment", "frontier", "entities/equipment/", "idThrowableItem", "rust", "bomb",
             "Phase 8 Frontier 2: Custom inventory throwable grenade OR zero-conflict Eternal-style shoulder launcher.",
             "type equipment\ntitle \"Flame Belch\"\nslot \"shoulder\"\nprojectile \"projectile/equipment/flame_stream\"\ncooldown 12.0\n",
             with_meta({
                 fld("slot", "enum", "shoulder", "Inventory throwable or instant shoulder ability.", false, "", {"throwable", "shoulder", "aux"}),
                 fld("model", "asset", "", "Pickup or grenade mesh.", false, "meshes/"),
                 fld("projectile", "asset", "", "Launched projectile decl.", true, "decls/projectile/"),
                 fld("damage", "asset", "", "Explosion/spray damage decl (nonInventoryDamage=true).", false, "decls/damage/"),
                 fld("cooldown", "number", "14.0", "Recharge time in seconds."),
                 fld("charges", "int", "1", "Maximum stored charges."),
                 fld("speed", "number", "980", "Launch speed in u/s."),
                 fld("fuse", "number", "2.2", "Fuse time in seconds."),
                 fld("fx", "asset", "", "Cast / detonation FX.", false, "effects/"),
                 fld("sound", "asset", "", "Throw / fire sound shader.", false, "sounds/")
             }));

    add_arch("powerup", "frontier", "entities/powerups/", "idProp_Coop", "gold", "zap",
             "Phase 8 Frontier 2: Placeable powerup orb granting one of DOOM 2016's 18 idStatusEffect classes with explicit mutual-exclusion rules.",
             "type powerup\ntitle \"Onslaught Orb\"\neffect_class \"idStatusEffect_BonusDamage\"\nduration 20.0\nrestrict { \"idStatusEffect_Berzerk\" }\n",
             with_meta({
                 fld("model", "asset", "", "Powerup orb model.", false, "meshes/"),
                 fld("status_effect", "asset", "", "Target statusEffect decl.", false, "decls/statuseffect/"),
                 fld("effect_class", "enum", "idStatusEffect_BonusDamage", "C++ idStatusEffect class (18 verified classes).",
                     false, "", status_effect_18_classes()),
                 fld("duration", "number", "20.0", "Buff duration in seconds."),
                 fld("restrict", "block", "", "Mutually-excluded statusEffect list (`restrictedStatusEffects`)."),
                 fld("respawn_time", "number", "60.0", "Orb respawn delay in seconds."),
                 fld("fx", "asset", "", "Orb idle/pickup FX.", false, "effects/"),
                 fld("sound", "asset", "", "Pickup sting sound shader.", false, "sounds/")
             }));

    add_arch("status_effect", "frontier", "decls/statuseffect/", "idDeclStatusEffect", "violet", "shield-plus",
             "Phase 8 Frontier 2: Custom buff/debuff binding any of the 18 C++ idStatusEffect classes with screen FX and Lua callbacks.",
             "type status_effect\neffect_class \"idStatusEffect_Haste\"\nduration 15.0\nspeed_scale 1.35\ndamage_scale 1.25\n",
             {
                 fld("effect_class", "enum", "idStatusEffect", "C++ idStatusEffect runtime class.", true, "", status_effect_18_classes()),
                 fld("duration", "number", "15.0", "Effect duration in seconds."),
                 fld("damage_scale", "number", "1.0", "Outgoing damage multiplier."),
                 fld("speed_scale", "number", "1.0", "Movement/fire rate multiplier."),
                 fld("armor_scale", "number", "1.0", "Incoming damage mitigation factor."),
                 fld("regen_rate", "number", "0.0", "Health/armor regenerated per second."),
                 fld("restrict", "block", "", "Explicit `restrictedStatusEffects` mutual-exclusion list."),
                 fld("screen_fx", "asset", "", "Visor screen FX decl.", false, "effects/"),
                 fld("env_override", "asset", "", "Temporary post-process color grade.", false, "environments/"),
                 fld("sound_start", "asset", "", "Apply sound shader.", false, "sounds/"),
                 fld("sound_loop", "asset", "", "Active loop sound shader.", false, "sounds/"),
                 fld("sound_end", "asset", "", "Expire warning/end sound shader.", false, "sounds/")
             });

    add_arch("perk", "frontier", "decls/perk/", "idDeclPerk", "gold", "award",
             "Phase 8 Frontier 2: Slayer rune, suit perk, or idDeclJumpBoots double/triple-jump mobility upgrade.",
             "type perk\ntitle \"Air Control Rune\"\nslot \"rune\"\nair_control 1.75\ndouble_jump 185\n",
             with_meta({
                 fld("slot", "enum", "rune", "Upgrade slot category.", false, "", {"rune", "suit_upgrade", "jumpboots"}),
                 fld("double_jump", "number", "180", "Double/multi-jump Z impulse."),
                 fld("air_control", "number", "1.65", "Airborne lateral acceleration multiplier."),
                 fld("speed_scale", "number", "1.0", "Base movement speed scale."),
                 fld("cooldown_scale", "number", "0.8", "Equipment recharge multiplier."),
                 fld("glory_kill_range", "number", "1.35", "Glory-kill lunge range multiplier."),
                 fld("jumpboots", "asset", "", "Companion jumpBoots decl.", false, "decls/jumpboots/"),
                 fld("script", "asset", "", "Optional passive Lua listener script.", false, "scripts/")
             }));

    auto loot_fields = std::vector<CiArchetypeField>{
        fld("trigger", "enum", "glory_kill", "Drop trigger condition.", false, "", {"glory_kill", "chainsaw", "normal_kill", "burning", "frozen"}),
        fld("min_drops", "int", "4", "Minimum pinata items ejected."),
        fld("max_drops", "int", "8", "Maximum pinata items ejected."),
        fld("cone_angle", "number", "38", "Fountain ejection cone angle (deg)."),
        fld("speed", "number", "360", "Ejection impulse speed (u/s)."),
        fld("items", "block", "", "Weighted droppable item entries."),
        fld("when_burning", "decl", "", "Bonus drop item when victim is burning (Flame Belch).", false, "entities/"),
        fld("when_chainsaw", "decl", "", "Bonus ammo drop on chainsaw kill.", false, "entities/"),
        fld("when_glory_kill", "decl", "", "Bonus health drop on glory kill.", false, "entities/"),
        fld("when_frozen", "decl", "", "Bonus drop when frozen.", false, "entities/")
    };
    add_arch("loot_drop", "frontier", "decls/lootdrop/", "idDeclLootDrop", "green", "sparkles",
             "Phase 8 Frontier 2: Conditional pinata fountain loot table (`decls/lootdrop/` + `on.before_loot_drop`).",
             "type loot_drop\ntrigger \"glory_kill\"\nmin_drops 4\nmax_drops 8\n",
             loot_fields);
    add_arch("loot_pool", "frontier", "decls/lootdrop/", "idDeclLootPool", "green", "sparkles",
             "Phase 8 Frontier 2: Weighted loot pool alias lowering to lootDrop / lootPool.",
             "type loot_pool\ntrigger \"glory_kill\"\nmin_drops 4\nmax_drops 8\n",
             loot_fields);

    add_arch("gui_terminal", "frontier", "entities/terminals/", "idProp_Coop", "blue", "monitor",
             "Phase 8 Frontier 3: Diegetic 3D interactive touchscreen, Zero-Flash cursor kiosk, BSWF idSnapGuiEntity, or Bink2 video monitor.",
             "type gui_terminal\ntitle \"Sentinel Upgrade Kiosk\"\nbackend \"zero_flash_lua\"\nmodel \"meshes/props/uac_kiosk.bmodel\"\nscreen_anchor { 42, 0, 62 }\nfov 55\noutputs {\n    OnPurchased \"Upgrade purchased\"\n}\n",
             with_meta({
                 fld("backend", "enum", "zero_flash_lua", "Interactive display backend.", false, "",
                     {"zero_flash_lua", "bswf_v23", "bink2_video"}),
                 fld("model", "asset", "", "Terminal prop mesh (non-zero renderModelInfo bounds enforced).", true, "meshes/"),
                 fld("material", "asset", "", "Screen surface material.", false, "materials/"),
                 fld("screen_anchor", "vec3", "44 0 62", "Camera lock anchor offset relative to terminal."),
                 fld("fov", "number", "55", "Locked inspection camera FOV."),
                 fld("video", "asset", "", "Bink2 .bk2 movie path for videoMap screen.", false, "movies/"),
                 fld("swf", "asset", "", "Compiled .bswf movie for idSnapGuiEntity.", false, "swf/"),
                 fld("cursor_theme", "enum", "uac_amber", "Zero-flash cursor palette.", false, "",
                     {"uac_amber", "argent_red", "sentinel_teal"}),
                 fld("pages", "block", "", "Interactive kiosk page & hotspot button definitions."),
                 fld("inputs", "block", "", "SnapMap Toybox input pins."),
                 fld("outputs", "block", "", "SnapMap Toybox output pins (OnPurchase, OnUnlock, ...)."),
                 fld("properties", "block", "", "Author-configurable kiosk costs & labels.")
             }));

    add_arch("prefab_kit", "frontier", "prefabs/", "idProp_Coop", "module", "package-check",
             "Phase 8 Frontier 3: Self-contained multi-entity gameplay station packaged into a SHA-256 pinned `.sh_prefab.zip` bundle.",
             "type prefab_kit\ntitle \"Argent Weapon Vendor\"\nkit_id \"argent_vendor_mk1\"\nentities {\n}\n",
             with_meta({
                 fld("kit_id", "string", "", "Unique prefab kit slug.", true),
                 fld("entities", "block", "", "Relative entity placements and roles."),
                 fld("wiring", "block", "", "Internal output-to-input conductor links."),
                 fld("properties", "block", "", "Exposed top-level kit properties."),
                 fld("requires", "block", "", "Required mod unit root paths.")
             }));

    add_arch("music_pack", "frontier", "sounds/music/", "idSoundShader", "teal", "music",
             "Phase 8 Frontier 4: Threat-driven multi-stem Wwise `.bnk` or 16-bit PCM `.wav` combat music crossfader.",
             "type music_pack\ntitle \"Argent Arena Suite\"\nbpm 136\ncrossfade 650\nstems {\n    ambient \"sounds/music/amb.wav\"\n    heavy_combat \"sounds/music/heavy.wav\"\n}\n",
             with_meta({
                 fld("bpm", "number", "136", "Tempo in beats per minute for bar/beat quantization."),
                 fld("crossfade", "int", "650", "Stem crossfade duration in milliseconds."),
                 fld("reverb_bus", "string", "", "Optional companion soundEnv reverb bus."),
                 fld("override_stock", "bool", "true", "Intercept stock SnapMap Play Music actions."),
                 fld("stems", "block", "", "Multi-stem audio tracks (ambient, light_combat, heavy_combat, boss, victory).")
             }),
             {
                 { "stems", false, "Music stem audio paths.", {
                     fld("ambient", "asset", "", "Exploration / idle stem.", false, "sounds/"),
                     fld("suspense", "asset", "", "Pre-combat tension stem.", false, "sounds/"),
                     fld("light_combat", "asset", "", "Fodder skirmish stem.", false, "sounds/"),
                     fld("heavy_combat", "asset", "", "Heavy demon arena stem.", false, "sounds/"),
                     fld("boss", "asset", "", "Boss encounter stem.", false, "sounds/"),
                     fld("victory", "asset", "", "Arena clear outro sting.", false, "sounds/")
                 }}
             });

    add_arch("audiolog", "frontier", "entities/narrative/", "idProp_Coop", "teal", "disc",
             "Phase 8 Frontier 4: Collectable 3D audio log prop with persistent player unlock, voiceover/speech bake, 11-lang subtitles, and Codex link.",
             "type audiolog\ntitle \"Log 04: The Night Sentinels\"\nmodel \"meshes/props/datapad.bmodel\"\nspeaker \"Dr. Samuel Hayden\"\nsubtitle \"The Argent accumulator is unstable.\"\n",
             with_meta({
                 fld("model", "asset", "", "Collectable datapad/holotape prop.", false, "meshes/"),
                 fld("speaker", "string", "", "Lower-third speaker header."),
                 fld("sound", "asset", "", "Voiceover sound shader or WAV.", false, "sounds/"),
                 fld("speech_text", "string", "", "Inline text for deterministic `type speech` WAV bake."),
                 fld("voice", "string", "", "TTS voice profile."),
                 fld("subtitle", "string", "", "Default subtitle caption or `#str_*` localization key."),
                 fld("codex", "decl", "", "Companion `codex_entry` unlocked on pickup.", false, "entities/"),
                 fld("duration", "number", "5.0", "Playback caption duration (s).")
             }));

    add_arch("dialogue", "frontier", "sounds/dialogue/", "idDeclVoiceOver", "teal", "message-square",
             "Phase 8 Frontier 4: Co-op synchronized transmission dialogue line with live amplitude portrait envelope and 11-language subtitles.",
             "type dialogue\nspeaker \"VEGA\"\nsound \"sounds/vo/vega_alert\"\nsubtitle \"Demonic presence at unsafe levels.\"\n",
             with_meta({
                 fld("speaker", "string", "VEGA", "Transmission speaker name.", true),
                 fld("portrait", "asset", "", "Speaker HUD portrait image/material.", false, "materials/"),
                 fld("style", "enum", "comms_lower_third", "HUD presentation layout.", false, "",
                     {"vega_top_right", "comms_lower_third", "world_3d_audiolog"}),
                 fld("sound", "asset", "", "Voiceover sound shader.", false, "sounds/"),
                 fld("subtitle", "string", "", "Primary subtitle string."),
                 fld("languages", "block", "", "11-language localized caption strings.")
             }));

    add_arch("subtitle_pack", "frontier", "strings/", "idDeclVoiceOver", "teal", "languages",
             "Phase 8 Frontier 4: 11-language DOOM 2016 localization & timed subtitle table (`english`..`tchinese`).",
             "type subtitle_pack\ntitle \"Episode Subtitles\"\n",
             with_meta({
                 fld("english", "string", "", "English (`en`) caption."),
                 fld("french", "string", "", "French (`fr`) caption."),
                 fld("italian", "string", "", "Italian (`it`) caption."),
                 fld("german", "string", "", "German (`de`) caption."),
                 fld("spanish", "string", "", "Spanish (`es`) caption."),
                 fld("latam", "string", "", "Latin American Spanish (`es-419`) caption."),
                 fld("portuguese", "string", "", "Portuguese (`pt`) caption."),
                 fld("polish", "string", "", "Polish (`pl`) caption."),
                 fld("russian", "string", "", "Russian (`ru`) caption."),
                 fld("japanese", "string", "", "Japanese (`ja`) caption."),
                 fld("tchinese", "string", "", "Traditional Chinese (`zh-Hant`) caption.")
             }));

    add_arch("codex_entry", "frontier", "entities/codex/", "idSnapMapGameEntity_CodexMessage", "gold", "book-open",
             "Phase 8 Frontier 4: Native GUI-26 6-page modal Datapad Codex entry (`net.send_codex` 0x7F reliable replication, max 6 pages).",
             "type codex_entry\ntitle \"Watchers of Argent D'Nur\"\npages {\n    \"Page 1 lore text...\"\n}\n",
             with_meta({
                 fld("model", "asset", "", "Optional world pickup tablet model.", false, "meshes/"),
                 fld("header_image", "asset", "", "Datapad banner image.", false, "materials/"),
                 fld("pages", "block", "", "1..6 Datapad lore pages (hard engine ceiling: 6 pages).")
             }));

    add_arch("atmosphere_theme", "frontier", "environments/", "idDeclEnv", "teal", "cloud-fog",
             "Phase 8 Frontier 5: Unified color grade, height/distance fog, `srgb=0` skybox, weather particles, and reversible `soundEnv` acoustic reverb.",
             "type atmosphere_theme\ntitle \"Blood Keep Storm\"\nfog { 0.22, 0.06, 0.04 }\nfogdensity 0.00055\nbloom 0.4\nreverb_bus \"hell_cavern\"\nweather_fx \"effects/weather/hell_embers\"\n",
             with_meta({
                 fld("fog", "vec3", "{ 0.18, 0.07, 0.05 }", "Distance fog RGB."),
                 fld("fogdensity", "number", "0.00045", "Distance fog density."),
                 fld("fogstart", "number", "128", "Fog start distance."),
                 fld("fogend", "number", "4096", "Fog end distance."),
                 fld("bloom", "number", "0.35", "Bloom strength."),
                 fld("exposure", "number", "0.1", "Exposure EV offset."),
                 fld("saturation", "number", "1.05", "Color saturation."),
                 fld("tint", "vec3", "{ 1, 0.96, 0.92 }", "Color-grading RGB tint."),
                 fld("vignette", "number", "0.22", "Vignette intensity."),
                 fld("vignettecolour", "vec3", "{ 0, 0, 0 }", "Vignette RGB."),
                 fld("grain", "number", "0.06", "Film grain."),
                 fld("fringe", "number", "0.03", "Chromatic aberration."),
                 fld("blend", "number", "0.75", "Spatial zone blend time (s)."),
                 fld("reverb_bus", "string", "hell_cavern", "Acoustic `soundEnv` reverb preset."),
                 fld("gun_environment", "string", "", "Weapon reflection tail environment."),
                 fld("skybox", "asset", "", "Linear RGBA8 (`srgb=0`) skybox material.", false, "materials/"),
                 fld("weather_fx", "asset", "", "Room-bounded ambient weather particle FX.", false, "effects/")
             }));

    add_arch("squadmate", "frontier", "entities/allies/", "idAI2", "gold", "users",
             "Phase 8 Frontier 6: Friendly `TEAM_ONE` AI companion (`idAI2` universal solo+co-op baseline with optional MP `botDef` mode).",
             "type squadmate\ntitle \"Sentinel Vanguard\"\navatar \"ai/heavy/sentinel_guard\"\nteam \"TEAM_ONE\"\nhealth 750\nfollow_radius 220\n",
             with_meta({
                 fld("kind", "enum", "actor", "Universal idAI2 actor or multi-slot MP bot.", false, "", {"actor", "player_bot"}),
                 fld("avatar", "decl", "", "Allied actor entityDef.", true, "entities/"),
                 fld("bot_def", "asset", "", "Optional MP botDef decl.", false, "decls/botdef/"),
                 fld("team", "enum", "TEAM_ONE", "Squad allegiance team.", false, "", {"TEAM_ONE", "TEAM_TWO", "TEAM_DEMON"}),
                 fld("health", "number", "650", "Companion hit points."),
                 fld("weapon", "asset", "", "Equipped weapon decl.", false, "decls/weapon/"),
                 fld("follow_radius", "number", "220", "Leader formation leash radius (u)."),
                 fld("revive_cover", "bool", "true", "Rush to cover downed co-op teammates."),
                 fld("primary", "vec3", "{ 0.22, 0.34, 0.24 }", "Recolourable armor primary RGB."),
                 fld("secondary", "vec3", "{ 0.78, 0.52, 0.14 }", "Recolourable armor secondary RGB."),
                 fld("scratches", "number", "0.35", "Battle wear intensity 0..1.")
             }));

    add_arch("wave_director", "frontier", "entities/logic/", "idSnapMapLogicEntity", "rust", "swords",
             "Phase 8 Frontier 6: Roguelike / Horde encounter wave director enforcing SnapMap's 12-concurrent-AI cap, elite status mutators, and shop drafts.",
             "type wave_director\ntitle \"Horde Arena Director\"\nmode \"roguelike_run\"\nmax_alive 11\nwaves {\n}\n",
             with_meta({
                 fld("mode", "enum", "roguelike_run", "Director pacing mode.", false, "",
                     {"endless_horde", "roguelike_run", "fixed_campaign_waves"}),
                 fld("max_alive", "int", "11", "Active concurrent AI cap (<= 12 SnapMap limit)."),
                 fld("waves", "block", "", "Wave budget, tier weights, and boss guarantees."),
                 fld("mutators", "block", "", "Elite wave statusEffect mutators (Haste, BonusDamage, ...)."),
                 fld("shop_terminal", "decl", "", "Intermission `gui_terminal` vendor.", false, "entities/"),
                 fld("inputs", "block", "", "Director control pins (Start, Pause, NextWave, Reset)."),
                 fld("outputs", "block", "", "Director event pins (OnWaveStart, OnWaveCleared, OnAllWavesComplete)."),
                 fld("properties", "block", "", "SnapMap inspector tuning properties.")
             }));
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
        "decls/projectile/projectile/player/plasma_rifle.decl"
    };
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

    /* 4. 250 renderParms & 12 custom-lexer grammars */
    gs->render_parms.reserve(kNumRenderParms);
    for (int i = 0; i < kNumRenderParms; i++) {
        CiRenderParm rp;
        rp.name = k_ci_render_parms[i].name;
        rp.kind = k_ci_render_parms[i].kind;
        rp.def_val = k_ci_render_parms[i].def_val;
        gs->render_parm_by_low[ci_lower(rp.name)] = gs->render_parms.size();
        gs->render_parms.push_back(std::move(rp));
    }
    populate_custom_grammars(*gs);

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
    if (ci_ends_with_ci(p, ".md6.decl")) return find_decl_type("md6def");
    if (ci_starts_with(p, "decls/")) {
        std::string rest = p.substr(6);
        size_t sl = rest.find('/');
        if (sl != std::string::npos) {
            return find_decl_type(rest.substr(0, sl));
        }
    }
    size_t sl = p.find('/');
    if (sl != std::string::npos) {
        std::string top = p.substr(0, sl);
        if (top == "player" || top == "map-modules") return nullptr;
        return find_decl_type(top);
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
    if (ci_ends_with_ci(rel_fwd, ".md6.decl")) {
        std::string no_decl = rel_fwd.substr(0, rel_fwd.size() - 5);
        out_assets.push_back({ no_decl, rel_fwd });
        out_assets.push_back({ rel_fwd.substr(0, rel_fwd.size() - 9), rel_fwd });
    } else if (ci_ends_with_ci(rel_fwd, ".decl")) {
        std::string stem_rel = rel_fwd.substr(0, rel_fwd.size() - 5);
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
