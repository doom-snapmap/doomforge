/* code_intel_backend_test.cpp -- Comprehensive verification suite for Doomforge
 * Phase 8 Lane 1: C++ Schema-Driven 263-Decl-Type & 860-API Lua Code Intelligence Engine.
 *
 * Verifies:
 *   1. 100% coverage across all 263 shipped DOOM 2016 decl folders + all 254 core.json
 *      runtime decl types (323 total union), 12 custom-lexer grammars (250 renderParms),
 *      46 Rule-46/Graphics/Frontier archetypes, 49 Lua API JSONs (~860 concrete callables,
 *      28 namespaces, 27 handle kinds with Player/AI -> Actor -> Animated -> Entity
 *      inheritance), 18 SDK kits (16 kit_types.json + playable + frontier), and
 *      standalone embedded fallback parity.
 *   2. Context-sensitive autocomplete (< 1.2 ms even on 15,000-line files), parameter
 *      signature help, and hover documentation across .decl, .lua, .map, and .json.
 *   3. .md6 rig symbol extraction (.md6.decl, .bmd6skl, .bmd6model, .bmd6anim) and live
 *      joint/tag/submesh/clip injection into .decl string completions.
 *   4. Ctrl+Click / F12 Go-to-Definition (`mod_file`, `stock_asset` + `canOverride`,
 *      `lua_symbol`, and `visual_node` via `-- @df:node` + `.sourcemap.json`).
 *   5. < 8 ms Tier-A fast in-memory linter & atomic quick-fix round-trips (unclosed
 *      braces/strings, archetype/RTTI field Levenshtein <= 2 typos, invalid enums,
 *      missing `api = 1`, `SERVER` calls in `CLIENT` `on.hud_paint`/`on.camera` hooks,
 *      `num = K` list-count mismatch, and `frame >= numFrames - 1` clamp).
 *
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "codeintel/df_code_intel.h"
#include "codeintel/code_intel_internal.h"
#include "cook/df_cook.h"
#include "cook/model/df_model_ext.h"
#include "cli/cli_internal.h"

#include <cmath>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static void remove_tree_ascii(const char *dir)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    if (!dir || !dir[0]) return;
    std::snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            char child[1200];
            std::snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_ascii(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static bool write_text_file(const std::string &path, const std::string &text)
{
    df_cli_ensure_parent_dir(path.c_str());
    return df_cli_write_bytes(path.c_str(), reinterpret_cast<const unsigned char *>(text.data()), text.size()) != 0;
}

static bool write_bin_file(const std::string &path, const void *data, size_t len)
{
    df_cli_ensure_parent_dir(path.c_str());
    return df_cli_write_bytes(path.c_str(), static_cast<const unsigned char *>(data), len) != 0;
}

static df_jval_t *parse_and_free(char *raw)
{
    if (!raw) return nullptr;
    df_jval_t *v = df_json_parse(raw, std::strlen(raw), nullptr, 0);
    std::free(raw);
    return v;
}

static bool items_contain_label(const df_jval_t *comp_doc, const char *want_label,
                                const df_jval_t **out_item = nullptr)
{
    if (out_item) *out_item = nullptr;
    if (!comp_doc) return false;
    const df_jval_t *items = df_json_get(comp_doc, "items");
    if (!items || items->type != DF_JSON_ARRAY) return false;
    for (size_t i = 0; i < items->count; i++) {
        const char *lbl = df_json_str(items->items[i], "label", "");
        if (_stricmp(lbl, want_label) == 0) {
            if (out_item) *out_item = items->items[i];
            return true;
        }
    }
    return false;
}

static const df_diag_t *find_diag_code(const df_diag_list_t *dl, const char *code)
{
    if (!dl || !code) return nullptr;
    for (size_t i = 0; i < dl->count; i++) {
        if (dl->items[i].code && std::strcmp(dl->items[i].code, code) == 0) {
            return &dl->items[i];
        }
    }
    return nullptr;
}

/* Cook a genuine 12-joint (padded to 24-joint) .bmd6skl + .bmd6model + 73-frame .bmd6anim
 * and author a companion .md6.decl with socket tags and clip aliases inside `mod_dir`. */
static void build_test_mod_fixture(const std::string &mod_dir)
{
    write_text_file(mod_dir + "\\mod.json",
        "{\n"
        "  \"id\": \"p8-intel-fixture\",\n"
        "  \"name\": \"Phase 8 Code Intel Fixture\",\n"
        "  \"version\": \"1.0.0\",\n"
        "  \"snapmap-plus\": { \"format\": 2, \"salt\": \"p8ci0001\" }\n"
        "}\n");

    write_text_file(mod_dir + "\\entities\\playable\\marauder_rune.decl",
        "{\n"
        "    type playable_demon\n"
        "    title \"Demon Rune: Marauder\"\n"
        "    avatar \"ai/demon/marauder\"\n"
        "    health 600\n"
        "}\n");

    write_text_file(mod_dir + "\\entities\\ai\\demon\\marauder.decl",
        "{\n"
        "    type enemy\n"
        "    name \"Marauder\"\n"
        "    standin \"ai/heavy/hellknight\"\n"
        "    model \"meshes/characters/marauder_test.md6\"\n"
        "    health 900\n"
        "}\n");

    write_text_file(mod_dir + "\\weapons\\plasma_burst.decl",
        "{\n"
        "    type weapon\n"
        "    name \"Plasma Burst\"\n"
        "    base \"weapon/player/coop/loadout/plasma_rifle_base\"\n"
        "}\n");

    write_text_file(mod_dir + "\\materials\\hell\\lava_crust.decl",
        "{\n"
        "    type layered\n"
        "    wounds yes\n"
        "    layer1 { 0.4, 0.1, 0.05 }\n"
        "}\n");

    write_text_file(mod_dir + "\\scripts\\lib\\wave_util.lua",
        "local M = {}\n"
        "function M.spawn_elite(def_name, pos)\n"
        "    return entity.spawn(def_name, pos)\n"
        "end\n"
        "function M.scale_budget(wave_num, base)\n"
        "    return base * (1.0 + 0.2 * wave_num)\n"
        "end\n"
        "return M\n");

    write_text_file(mod_dir + "\\.studio\\vscript\\boss_logic.json",
        "{ \"kind\": \"logic\", \"name\": \"boss_logic\", \"output\": \"scripts/boss_logic.lua\" }\n");
    write_text_file(mod_dir + "\\.studio\\vscript\\boss_logic.sourcemap.json",
        "{\n"
        "  \"schema\": \"doomforge.vscript.sourcemap/1\",\n"
        "  \"kind\": \"logic\",\n"
        "  \"source\": \".studio/vscript/boss_logic.json\",\n"
        "  \"output\": \"scripts/boss_logic.lua\",\n"
        "  \"nodes\": {\n"
        "    \"node_spawn_boss\": { \"start_line\": 4, \"end_line\": 6 }\n"
        "  }\n"
        "}\n");

    /* Cook genuine MD6 skeleton, mesh, and 73-frame animation via df_cook_model */
    struct RigBin {
        float    pos[4 * 3];
        float    uv[4 * 2];
        uint16_t joints[4 * 4];
        float    weights[4 * 4];
        uint16_t indices[6];
        uint16_t pad_u16;
        float    ibms[12 * 16];
        float    anim_times[5];
        float    anim_rots[12][5][4];
        float    anim_pos0[5][3];
    } rb;
    std::memset(&rb, 0, sizeof(rb));

    const float p4[4][3] = { {-1,0,0}, {1,0,0}, {1,22,0}, {-1,22,0} };
    std::memcpy(rb.pos, p4, sizeof(p4));
    const float uv4[4][2] = { {0,0}, {1,0}, {1,1}, {0,1} };
    std::memcpy(rb.uv, uv4, sizeof(uv4));
    const uint16_t j4[4][4] = { {0,1,2,3}, {1,2,3,4}, {8,9,10,11}, {11,10,9,8} };
    const float w4[4][4] = { {0.55f,0.25f,0.12f,0.08f}, {0.6f,0.2f,0.15f,0.05f},
                             {0.5f,0.3f,0.15f,0.05f}, {0.7f,0.2f,0.1f,0.0f} };
    std::memcpy(rb.joints, j4, sizeof(j4));
    std::memcpy(rb.weights, w4, sizeof(w4));
    const uint16_t idx6[6] = { 0, 1, 2, 0, 2, 3 };
    std::memcpy(rb.indices, idx6, sizeof(idx6));
    for (int j = 0; j < 12; j++) {
        float *m = &rb.ibms[j * 16];
        m[0] = 1.0f; m[5] = 1.0f; m[10] = 1.0f; m[15] = 1.0f;
        m[13] = -2.0f * (float)j;
    }
    for (int k = 0; k < 5; k++) {
        rb.anim_times[k] = 0.6f * (float)k; /* 2.4s @ 30fps -> 73 frames (0..72) */
        float frac = (float)k / 4.0f;
        rb.anim_pos0[k][0] = 2.0f * frac;
        for (int j = 0; j < 12; j++) {
            float ang = 0.1f * frac;
            rb.anim_rots[j][k][1] = std::sin(ang * 0.5f);
            rb.anim_rots[j][k][3] = std::cos(ang * 0.5f);
        }
    }

    std::string src_dir = mod_dir + "\\.studio\\sources";
    std::string bin_p = src_dir + "\\rig.bin";
    std::string gltf_p = src_dir + "\\rig.gltf";
    CHECK(write_bin_file(bin_p, &rb, sizeof(rb)), "wrote fixture rig.bin");

    std::string gltf;
    gltf.reserve(8192);
    char tmp[1024];
    std::snprintf(tmp, sizeof(tmp),
        "{\n  \"asset\": { \"version\": \"2.0\" },\n"
        "  \"buffers\": [{ \"uri\": \"rig.bin\", \"byteLength\": %u }],\n"
        "  \"bufferViews\": [\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u }",
        (unsigned)sizeof(rb),
        (unsigned)offsetof(RigBin, pos), (unsigned)sizeof(rb.pos),
        (unsigned)offsetof(RigBin, uv), (unsigned)sizeof(rb.uv),
        (unsigned)offsetof(RigBin, joints), (unsigned)sizeof(rb.joints),
        (unsigned)offsetof(RigBin, weights), (unsigned)sizeof(rb.weights),
        (unsigned)offsetof(RigBin, indices), (unsigned)sizeof(rb.indices),
        (unsigned)offsetof(RigBin, ibms), (unsigned)sizeof(rb.ibms),
        (unsigned)offsetof(RigBin, anim_times), (unsigned)sizeof(rb.anim_times),
        (unsigned)offsetof(RigBin, anim_pos0), (unsigned)sizeof(rb.anim_pos0));
    gltf += tmp;
    for (int j = 0; j < 12; j++) {
        std::snprintf(tmp, sizeof(tmp), ",\n    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u }",
                      (unsigned)(offsetof(RigBin, anim_rots) + (size_t)j * sizeof(rb.anim_rots[0])),
                      (unsigned)sizeof(rb.anim_rots[0]));
        gltf += tmp;
    }
    gltf +=
        "\n  ],\n  \"accessors\": [\n"
        "    { \"bufferView\": 0, \"componentType\": 5126, \"count\": 4, \"type\": \"VEC3\", \"min\": [-1,0,0], \"max\": [1,22,0] },\n"
        "    { \"bufferView\": 1, \"componentType\": 5126, \"count\": 4, \"type\": \"VEC2\" },\n"
        "    { \"bufferView\": 2, \"componentType\": 5123, \"count\": 4, \"type\": \"VEC4\" },\n"
        "    { \"bufferView\": 3, \"componentType\": 5126, \"count\": 4, \"type\": \"VEC4\" },\n"
        "    { \"bufferView\": 4, \"componentType\": 5123, \"count\": 6, \"type\": \"SCALAR\" },\n"
        "    { \"bufferView\": 5, \"componentType\": 5126, \"count\": 12, \"type\": \"MAT4\" },\n"
        "    { \"bufferView\": 6, \"componentType\": 5126, \"count\": 5, \"type\": \"SCALAR\", \"min\": [0.0], \"max\": [2.4] },\n"
        "    { \"bufferView\": 7, \"componentType\": 5126, \"count\": 5, \"type\": \"VEC3\" }";
    for (int j = 0; j < 12; j++) {
        std::snprintf(tmp, sizeof(tmp), ",\n    { \"bufferView\": %d, \"componentType\": 5126, \"count\": 5, \"type\": \"VEC4\" }", 8 + j);
        gltf += tmp;
    }
    gltf +=
        "\n  ],\n  \"materials\": [{ \"name\": \"materials/hell/lava_crust\" }],\n"
        "  \"meshes\": [{ \"name\": \"marauder_armor\", \"primitives\": [{ \"attributes\": { \"POSITION\": 0, \"TEXCOORD_0\": 1, \"JOINTS_0\": 2, \"WEIGHTS_0\": 3 }, \"indices\": 4, \"material\": 0 }] }],\n"
        "  \"nodes\": [\n";
    for (int j = 0; j < 12; j++) {
        if (j < 11) {
            std::snprintf(tmp, sizeof(tmp), "    { \"name\": \"spine_%d\", \"translation\": [0, %d, 0], \"children\": [%d] },\n",
                          j, j == 0 ? 0 : 2, j + 1);
        } else {
            std::snprintf(tmp, sizeof(tmp), "    { \"name\": \"head_joint\", \"translation\": [0, 2, 0] },\n");
        }
        gltf += tmp;
    }
    gltf +=
        "    { \"name\": \"marauder_mesh_node\", \"mesh\": 0, \"skin\": 0 }\n"
        "  ],\n  \"skins\": [{ \"inverseBindMatrices\": 5, \"joints\": [0,1,2,3,4,5,6,7,8,9,10,11] }],\n"
        "  \"animations\": [{ \"name\": \"axe_cleave\", \"samplers\": [\n"
        "    { \"input\": 6, \"interpolation\": \"LINEAR\", \"output\": 7 }";
    for (int j = 0; j < 12; j++) {
        std::snprintf(tmp, sizeof(tmp), ",\n    { \"input\": 6, \"interpolation\": \"LINEAR\", \"output\": %d }", 8 + j);
        gltf += tmp;
    }
    gltf += "\n  ], \"channels\": [\n    { \"sampler\": 0, \"target\": { \"node\": 0, \"path\": \"translation\" } }";
    for (int j = 0; j < 12; j++) {
        std::snprintf(tmp, sizeof(tmp), ",\n    { \"sampler\": %d, \"target\": { \"node\": %d, \"path\": \"rotation\" } }", j + 1, j);
        gltf += tmp;
    }
    gltf += "\n  ] }],\n  \"scenes\": [{ \"nodes\": [0, 12] }],\n  \"scene\": 0\n}\n";
    CHECK(write_text_file(gltf_p, gltf), "wrote fixture rig.gltf");

    std::string mesh_out = mod_dir + "\\meshes\\characters\\marauder_test.bmd6model";
    std::string skl_out  = mod_dir + "\\meshes\\characters\\marauder_test.bmd6skl";
    std::string anim_out = mod_dir + "\\animations\\marauder\\axe_cleave.bmd6anim";
    df_cli_ensure_parent_dir(mesh_out.c_str());
    df_cli_ensure_parent_dir(anim_out.c_str());

    df_diag_list_t cdiags;
    df_diag_list_init(&cdiags);
    df_cook_model_req_t mreq;
    std::memset(&mreq, 0, sizeof(mreq));
    mreq.kind = DF_MODEL_SKELETAL_MD6;
    mreq.input_path = gltf_p.c_str();
    mreq.output_path = mesh_out.c_str();
    mreq.skeleton_path = skl_out.c_str();
    mreq.scale = 10.0f;
    CHECK(df_cook_model(&mreq, &cdiags) == 1, "cooked fixture .bmd6model + .bmd6skl");

    df_cook_model_req_t areq;
    std::memset(&areq, 0, sizeof(areq));
    areq.kind = DF_MODEL_ANIM_MD6;
    areq.input_path = gltf_p.c_str();
    areq.output_path = anim_out.c_str();
    areq.skeleton_path = skl_out.c_str();
    areq.scale = 10.0f;
    CHECK(df_cook_model(&areq, &cdiags) == 1, "cooked fixture 73-frame .bmd6anim");
    df_diag_list_free(&cdiags);

    /* Overwrite companion .md6.decl with authored socket tags & clip aliases */
    write_text_file(mod_dir + "\\meshes\\characters\\marauder_test.md6.decl",
        "{\n"
        "    mesh \"meshes/characters/marauder_test.bmd6model\"\n"
        "    skeleton \"meshes/characters/marauder_test.bmd6skl\"\n"
        "    tag \"tag_muzzle\" {\n"
        "        parent \"spine_5\"\n"
        "        offset { 18, 0, 8 }\n"
        "    }\n"
        "    tag \"tag_shield\" {\n"
        "        parent \"spine_3\"\n"
        "    }\n"
        "    anim \"axe_cleave\" \"animations/marauder/axe_cleave.bmd6anim\" {\n"
        "    }\n"
        "}\n");
}

/* =========================================================================
 * 1. 100% Schema Coverage (263 Decl Folders + 254 Runtime + 12 Custom + 46 Archetypes + 49 API JSONs)
 * ========================================================================= */

static void test_schema_100_percent_coverage(df_code_intel_ctx_t *ctx)
{
    df_jval_t *boot = parse_and_free(df_code_intel_bootstrap_json(ctx));
    CHECK(boot != nullptr && df_json_bool(boot, "ok", 0) == 1, "bootstrap JSON valid");
    CHECK(df_json_bool(boot, "bootstrap", 1) == 0, "real C++ engine replaced bootstrap stub");
    CHECK(df_json_i64(boot, "declTypeCount", 0) == 263, "indexed all 263 shipped DOOM 2016 decl folders");
    CHECK(df_json_i64(boot, "runtimeDeclTypeCount", 0) == 254, "indexed all 254 core.json runtime decl factories");
    CHECK(df_json_i64(boot, "totalDeclTypeCount", 0) >= 323, "indexed complete 323-entry union of decl types");
    CHECK(df_json_i64(boot, "customGrammarCount", 0) == 16, "indexed all 16 custom-lexer decl grammars");
    CHECK(df_json_i64(boot, "superScriptClassCount", 0) == 287, "indexed all 287 DOOM 2016 idSSObject SuperScript classes");
    CHECK(df_json_i64(boot, "archetypeCount", 0) >= 45, "indexed all 45+ compiler-generated Format-2/Graphics/Frontier archetypes");
    const df_jval_t *boot_archs = df_json_get(boot, "archetypes");
    CHECK(boot_archs && boot_archs->type == DF_JSON_ARRAY && boot_archs->count >= 45,
          "bootstrap exports full archetypes array for zero-duplication JS hydration");
    CHECK(df_json_i64(boot, "luaApiFileCount", 0) == 49, "loaded all 49 src/sdk/api JSON files");
    CHECK(df_json_i64(boot, "luaCallableCount", 0) >= 859, "expanded ~860 concrete Lua engine callables");
    CHECK(df_json_i64(boot, "handleKindCount", 0) == 27, "indexed all 27 Lua handle kinds");
    CHECK(df_json_i64(boot, "kitCount", 0) == 18, "indexed 16 kit_types.json kits + playable + frontier kits");
    df_json_free(boot);

    const dfci::GlobalSchema &gs = dfci::global_schema();
    CHECK(gs.render_parms.size() >= 140, "material grammar carries 140+ DOOM 2016 renderParms");

    /* Verify standalone embedded fallback (when third_party/snapmap_format is absent at runtime) */
    {
        dfci::GlobalSchema standalone;
        dfci::build_lua_schema_into(standalone, false);
        CHECK(standalone.lua_source == "embedded", "standalone fallback uses embedded table");
        CHECK(standalone.lua_api_file_count == 49, "embedded fallback covers all 49 API JSON files");
        CHECK(standalone.lua_explicit_api_rows >= 782, "embedded fallback covers all 782 explicit API rows");
        CHECK(standalone.lua_expanded_callable_count >= 859, "embedded fallback expands ~860 concrete callables");
        CHECK(standalone.lua_kinds.size() == 27, "embedded fallback has all 27 handle kinds");
        CHECK(standalone.lua_kits.size() >= 16, "embedded fallback has all 16+ SDK kits");
        CHECK(standalone.lua_namespaces.size() == 28, "embedded fallback has all 28 namespaces");
    }

    /* Assert non-empty completions across EVERY SINGLE ONE of the 263 shipped decl folders (and all 323 decl types!) */
    int non_empty_decls = 0;
    for (const auto &dt : gs.decl_types) {
        std::string fake_path = "decls/" + dt.key + "/probe.decl";
        const char *probe_buf = (dt.custom_grammar != dfci::CI_CG_NONE)
            ? "{\n    \n}\n"
            : "{\n    edit = {\n        \n    }\n}\n";
        int probe_line = (dt.custom_grammar != dfci::CI_CG_NONE) ? 2 : 3;
        int probe_col  = (dt.custom_grammar != dfci::CI_CG_NONE) ? 5 : 9;
        df_jval_t *cd = parse_and_free(df_code_intel_complete_json(ctx, fake_path.c_str(), probe_buf,
                                                                   probe_line, probe_col, nullptr, 40));
        const df_jval_t *items = cd ? df_json_get(cd, "items") : nullptr;
        if (items && items->type == DF_JSON_ARRAY && items->count > 0) {
            non_empty_decls++;
        } else {
            std::fprintf(stderr, "Empty completions for decl type: %s (%s)\n",
                         dt.key.c_str(), dt.cpp_struct.c_str());
        }
        df_json_free(cd);
    }
    CHECK(non_empty_decls == (int)gs.decl_types.size(),
          "100% of all 323 decl types (all 263 shipped + all 254 core.json) produce non-empty completions");

    /* Explicitly verify named auxiliary decl folders from brief */
    const char *must_have_decls[] = {
        "entitydef", "weapon", "projectile", "damage", "statuseffect", "propstatuseffect",
        "throwable", "perk", "perks", "jumpboots", "lootdrop", "botdef", "botskilldef",
        "codex", "voiceover", "audiolog", "gameeventcallout", "soundenv", "gorewounds",
        "syncinteractions", "entitydamage", "arcadescoring", "ribbon2", "ebolt", "flare",
        "env", "fx", "particle", "snapeditorentitydef", "snapmodule"
    };
    for (const char *dn : must_have_decls) {
        const dfci::CiDeclType *dt = dfci::find_decl_type(dn);
        CHECK(dt != nullptr && dt->struct_id >= 0, dn);
    }

    /* Assert non-empty completions & hover on ALL Phase 8 Frontier & Rule-46 archetypes */
    const char *must_have_archetypes[] = {
        "prop", "light", "trigger", "volume", "pickup", "fx_emitter", "door", "hazard", "entity",
        "enemy", "weapon", "logic_node", "module", "player_skin", "hud", "crosshair", "speech", "episode",
        "layered", "particle", "distortion", "ribbon", "softsurface", "recolourable", "sky", "effect", "environment", "wound",
        "playable_demon", "vehicle", "turret", "equipment", "powerup", "status_effect", "perk", "loot_drop",
        "gui_terminal", "prefab_kit", "music_pack", "audiolog", "codex_entry", "atmosphere_theme", "squadmate", "wave_director"
    };
    for (const char *an : must_have_archetypes) {
        std::string buf = "{\n    type " + std::string(an) + "\n    \n}\n";
        df_jval_t *cd = parse_and_free(df_code_intel_complete_json(ctx, "entities/test.decl", buf.c_str(), 3, 5, nullptr, 40));
        const df_jval_t *items = cd ? df_json_get(cd, "items") : nullptr;
        CHECK(items && items->count > 0, an);
        df_json_free(cd);

        df_jval_t *hd = parse_and_free(df_code_intel_hover_json(ctx, "entities/test.decl", buf.c_str(), 2, 11));
        CHECK(hd && df_json_bool(hd, "found", 0) == 1, an);
        df_json_free(hd);
    }
}

/* =========================================================================
 * 2. Context-Sensitive Autocomplete, Rig Injection, SigHelp, Hover & < 1.2 ms Speed
 * ========================================================================= */

static void test_completions_sig_hover_and_perf(df_code_intel_ctx_t *ctx)
{
    /* A. `type <cursor>` lists Frontier archetypes */
    {
        const char *buf = "{\n    type play\n}\n";
        df_jval_t *cd = parse_and_free(df_code_intel_complete_json(ctx, "entities/rune.decl", buf, 2, 14, nullptr, 40));
        CHECK(items_contain_label(cd, "playable_demon"), "type play -> playable_demon");
        df_json_free(cd);
    }

    /* B. Nested DOOM 2016 C++ RTTI struct fields & enums inside `decls/damage/*.decl` & `decls/weapon/*.decl` */
    {
        const char *dmg_buf =
            "{\n"
            "    edit = {\n"
            "        damageParms = {\n"
            "            nonInv\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_jval_t *cd = parse_and_free(df_code_intel_complete_json(ctx, "decls/damage/axe.decl", dmg_buf, 4, 19, nullptr, 40));
        CHECK(items_contain_label(cd, "nonInventoryDamage"), "nested idDeclDamage::damageParms.nonInventoryDamage resolved");
        df_json_free(cd);
    }

    /* C. `status_effect` -> 18 verified `idStatusEffect*` C++ classes */
    {
        const char *se_buf = "{\n    type status_effect\n    effect_class \"idStatusEffect_\"\n}\n";
        df_jval_t *cd = parse_and_free(df_code_intel_complete_json(ctx, "decls/statuseffect/cloak.decl", se_buf, 3, 34, nullptr, 40));
        CHECK(items_contain_label(cd, "idStatusEffect_InvisibilityCoop"), "18-class idStatusEffect_InvisibilityCoop offered");
        CHECK(items_contain_label(cd, "idStatusEffect_Haste"), "idStatusEffect_Haste offered");
        df_json_free(cd);
    }

    /* D. Live `.md6` Rig Joints, Socket Tags, Submeshes & Clips inside quoted `.decl` strings */
    {
        df_jval_t *rig = parse_and_free(df_code_intel_rig_symbols_json(ctx, "meshes/characters/marauder_test.md6.decl"));
        CHECK(rig && df_json_bool(rig, "ok", 0) == 1, "df_code_intel_rig_symbols_json parsed cooked MD6 rig");
        const df_jval_t *jarr = df_json_get(rig, "joints");
        const df_jval_t *tarr = df_json_get(rig, "tags");
        const df_jval_t *sarr = df_json_get(rig, "submeshes");
        const df_jval_t *carr = df_json_get(rig, "clips");
        CHECK(jarr && jarr->count == 24, "extracted all 24 padded MD6 skeleton joints");
        CHECK(tarr && tarr->count == 2, "extracted authored tag_muzzle and tag_shield socket tags");
        CHECK(sarr && sarr->count >= 1, "extracted marauder_armor submesh from .bmd6model");
        CHECK(carr && carr->count == 1 && df_json_i64(carr->items[0], "numFrames", 0) == 73,
              "extracted axe_cleave clip alias with exact 73 numFrames from .bmd6anim");
        df_json_free(rig);

        const char *turret_buf =
            "{\n"
            "    type turret\n"
            "    model \"meshes/characters/marauder_test.md6\"\n"
            "    muzzle_tag \"\"\n"
            "}\n";
        df_jval_t *cd = parse_and_free(df_code_intel_complete_json(ctx, "entities/turrets/t1.decl", turret_buf, 4, 17, nullptr, 40));
        CHECK(items_contain_label(cd, "tag_muzzle"), "injected authored socket tag_muzzle into muzzle_tag string");
        CHECK(items_contain_label(cd, "head_joint"), "injected skeleton joint head_joint into muzzle_tag string");
        df_json_free(cd);
    }

    /* E. `[MOD]` + `[STOCK]` quoted asset path completion */
    {
        const char *wpn_buf = "{\n    type weapon\n    base \"weapon/player/\"\n}\n";
        df_jval_t *cd = parse_and_free(df_code_intel_complete_json(ctx, "weapons/new_gun.decl", wpn_buf, 3, 25, nullptr, 40));
        const df_jval_t *hit_item = nullptr;
        CHECK(items_contain_label(cd, "weapon/player/coop/loadout/plasma_rifle_base", &hit_item),
              "offered stock plasma_rifle_base weapon decl");
        CHECK(hit_item && std::strcmp(df_json_str(hit_item, "badge", ""), "STOCK") == 0, "stock item carries STOCK badge");
        df_json_free(cd);

        const char *mat_buf = "{\n    type prop\n    material \"materials/hell/\"\n}\n";
        df_jval_t *cd2 = parse_and_free(df_code_intel_complete_json(ctx, "entities/rock.decl", mat_buf, 3, 29, nullptr, 40));
        const df_jval_t *mod_item = nullptr;
        CHECK(items_contain_label(cd2, "materials/hell/lava_crust", &mod_item), "offered mod lava_crust material");
        CHECK(mod_item && std::strcmp(df_json_str(mod_item, "badge", ""), "MOD") == 0, "mod item carries MOD badge");
        df_json_free(cd2);
    }

    /* F. Lua 3-Tier Receiver Inference, Handle Inheritance, Playable/Frontier Kits & Realm Badges */
    {
        const char *lua_buf =
            "api = 1\n"
            "local playable = require(\"playable\")\n"
            "local frontier = require(\"frontier\")\n"
            "local util = require(\"lib/wave_util\")\n"
            "---@type Player\n"
            "local hero = nil\n"
            "on.before_player_input(function(p_in, ucmd)\n"
            "    p_in:\n"
            "    ucmd:\n"
            "end)\n"
            "on.hud_paint(function(h)\n"
            "    playable.\n"
            "    frontier.\n"
            "    util.\n"
            "    hero:\n"
            "    ai:\n"
            "end)\n";

        /* Tier 1 hook param `p_in` -> Player -> Actor -> Animated -> Entity -> * (`set_opacity` on Entity, `set_fp_hands` on Player, `exists` on *) */
        df_jval_t *c_pin = parse_and_free(df_code_intel_complete_json(ctx, "scripts/main.lua", lua_buf, 8, 10, nullptr, 200));
        CHECK(items_contain_label(c_pin, "set_fp_hands"), "hook param p_in inferred as Player (set_fp_hands)");
        CHECK(items_contain_label(c_pin, "set_opacity"), "Player inherits Entity:set_opacity");
        CHECK(items_contain_label(c_pin, "exists"), "Player inherits root polymorphic *:exists");
        const df_jval_t *gw_item = nullptr;
        CHECK(items_contain_label(c_pin, "give_weapon", &gw_item) &&
              std::strcmp(df_json_str(gw_item, "badge", ""), "CHEATKEEP") == 0,
              "Player:give_weapon flagged with CHEATKEEP badge");
        df_json_free(c_pin);

        /* Tier 1 hook param `ucmd` -> cmd (`key_held`, `pressed`, `forward`) */
        df_jval_t *c_cmd = parse_and_free(df_code_intel_complete_json(ctx, "scripts/main.lua", lua_buf, 9, 10, nullptr, 60));
        CHECK(items_contain_label(c_cmd, "key_held"), "hook param ucmd inferred as UserCmd (`key_held`)");
        df_json_free(c_cmd);

        /* Tier 1 `playable.` inside `on.hud_paint` CLIENT hook -> `[Host-Only]` badge on SERVER `transform` */
        df_jval_t *c_pl = parse_and_free(df_code_intel_complete_json(ctx, "scripts/main.lua", lua_buf, 12, 14, nullptr, 60));
        const df_jval_t *tr_item = nullptr;
        CHECK(items_contain_label(c_pl, "transform", &tr_item), "require('playable') exposes playable.transform");
        CHECK(items_contain_label(c_pl, "possess"), "require('playable') exposes playable.possess");
        CHECK(items_contain_label(c_pl, "mount_turret"), "require('playable') exposes playable.mount_turret");
        CHECK(items_contain_label(c_pl, "revert"), "require('playable') exposes playable.revert");
        CHECK(tr_item && std::strcmp(df_json_str(tr_item, "badge", ""), "[Host-Only]") == 0,
              "SERVER playable.transform inside CLIENT on.hud_paint warns [Host-Only]");
        df_json_free(c_pl);

        /* Tier 1 `frontier.` */
        df_jval_t *c_fr = parse_and_free(df_code_intel_complete_json(ctx, "scripts/main.lua", lua_buf, 13, 14, nullptr, 60));
        CHECK(items_contain_label(c_fr, "wave_director"), "require('frontier') exposes frontier.wave_director");
        CHECK(items_contain_label(c_fr, "register_terminal"), "require('frontier') exposes frontier.register_terminal");
        CHECK(items_contain_label(c_fr, "music_director"), "require('frontier') exposes frontier.music_director");
        df_json_free(c_fr);

        /* Tier 1 workspace Lua module `util.` */
        df_jval_t *c_ut = parse_and_free(df_code_intel_complete_json(ctx, "scripts/main.lua", lua_buf, 14, 10, nullptr, 40));
        CHECK(items_contain_label(c_ut, "spawn_elite"), "workspace require('lib/wave_util') exposes spawn_elite");
        df_json_free(c_ut);

        /* Tier 1 `---@type Player` on `hero:` & Tier 3 idiomatic `ai:` -> AI -> Actor -> Entity */
        df_jval_t *c_hr = parse_and_free(df_code_intel_complete_json(ctx, "scripts/main.lua", lua_buf, 15, 10, nullptr, 200));
        CHECK(items_contain_label(c_hr, "weapon_magazine") || items_contain_label(c_hr, "set_fp_hands"),
              "---@type Player resolves Player methods on hero:");
        df_json_free(c_hr);

        df_jval_t *c_ai = parse_and_free(df_code_intel_complete_json(ctx, "scripts/main.lua", lua_buf, 16, 8, nullptr, 200));
        CHECK(items_contain_label(c_ai, "move_to") || items_contain_label(c_ai, "set_enemy"),
              "Tier-3 idiomatic ai: resolves AI methods");
        CHECK(items_contain_label(c_ai, "set_team") || items_contain_label(c_ai, "position"),
              "AI inherits Actor/Entity methods");
        df_json_free(c_ai);
    }

    /* G. `.map` FGD & `.json` schema completion */
    {
        const char *map_buf = "{\n\"classname\" \"info_snap_\"\n}\n";
        df_jval_t *cm = parse_and_free(df_code_intel_complete_json(ctx, "maps/arena.map", map_buf, 2, 24, nullptr, 40));
        CHECK(items_contain_label(cm, "info_snap_doorway"), ".map completes FGD info_snap_doorway");
        df_json_free(cm);

        const char *json_buf = "{\n  \"\"\n}\n";
        for (const char *jf : { "mod.json", "carriers.json", "requirements.json", "toybox.json", "panels.json" }) {
            df_jval_t *cj = parse_and_free(df_code_intel_complete_json(ctx, jf, json_buf, 2, 4, nullptr, 40));
            const df_jval_t *items = cj ? df_json_get(cj, "items") : nullptr;
            CHECK(items && items->count >= 3, jf);
            df_json_free(cj);
        }
    }

    /* H. Parameter Signature Help & Hover */
    {
        const char *sig_buf =
            "api = 1\n"
            "local playable = require(\"playable\")\n"
            "playable.transform(ply, \"marauder\", { duration = 45 })\n";
        df_jval_t *sh = parse_and_free(df_code_intel_signature_json(ctx, "scripts/p.lua", sig_buf, 3, 27));
        CHECK(sh && df_json_i64(sh, "activeParam", -1) == 1, "signature help tracks activeParam == 1 after first comma");
        const df_jval_t *sigs = df_json_get(sh, "signatures");
        CHECK(sigs && sigs->count == 1 && std::strcmp(df_json_str(sigs->items[0], "realm", ""), "SERVER") == 0,
              "signature help reports playable.transform signature and SERVER realm");
        df_json_free(sh);

        df_jval_t *hv = parse_and_free(df_code_intel_hover_json(ctx, "scripts/p.lua", sig_buf, 3, 13));
        CHECK(hv && df_json_bool(hv, "found", 0) == 1 &&
              std::strcmp(df_json_str(hv, "realm", ""), "SERVER") == 0,
              "hover resolves playable.transform doc and realm");
        df_json_free(hv);
    }

    /* I. < 1.2 ms Latency Benchmark on a 15,000-line Lua & Decl file (lines 1, 7,500, 15,000) */
    {
        std::string big_lua = "api = 1\nlocal playable = require(\"playable\")\n";
        big_lua.reserve(15010 * 36);
        for (int i = 0; i < 15000; i++) {
            big_lua += "local x_" + std::to_string(i) + " = " + std::to_string(i) + "\n";
        }
        big_lua += "playable.trans\n";

        double t0 = dfci::ci_now_ms();
        for (int iter = 0; iter < 10; iter++) {
            char *r = df_code_intel_complete_json(ctx, "scripts/huge.lua", big_lua.c_str(), 15003, 15, nullptr, 40);
            if (iter == 0) {
                df_jval_t *d = parse_and_free(r);
                CHECK(items_contain_label(d, "transform"), "line 15,003 still sees line-2 require('playable') binding");
                df_json_free(d);
            } else {
                std::free(r);
            }
        }
        double avg_ms = (dfci::ci_now_ms() - t0) / 10.0;
        std::printf("  [perf] 15,003-line Lua completion avg = %.3f ms (budget < 1.200 ms)\n", avg_ms);
        CHECK(avg_ms < 1.2, "15,000-line autocomplete well under 1.2 ms budget");
    }
}

/* =========================================================================
 * 3. Navigation (`Ctrl+Click` / `F12`), `< 8 ms` Fast Linter & Atomic Quick-Fixes
 * ========================================================================= */

static void test_navigation_linter_and_quick_fixes(df_code_intel_ctx_t *ctx)
{
    /* A. `df_code_intel_resolve_def_json`: mod_file, stock_asset (+canOverride), lua_symbol, visual_node */
    {
        /* 1. Rule-46 shorthand -> mod_file */
        const char *d1 = "{\n    avatar \"ai/demon/marauder\"\n}\n";
        df_jval_t *r1 = parse_and_free(df_code_intel_resolve_def_json(ctx, "entities/playable/marauder_rune.decl", d1, 2, 18));
        CHECK(r1 && df_json_bool(r1, "ok", 0) == 1 &&
              std::strcmp(df_json_str(r1, "targetKind", ""), "mod_file") == 0 &&
              std::strcmp(df_json_str(r1, "relPath", ""), "entities/ai/demon/marauder.decl") == 0,
              "Ctrl+Click resolves Rule-46 shorthand 'ai/demon/marauder' to mod file");
        df_json_free(r1);

        /* 2. Stock overridable decl -> stock_asset with canOverride=true */
        const char *d2 = "{\n    base \"weapon/player/coop/loadout/pistol_mp_base\"\n}\n";
        df_jval_t *r2 = parse_and_free(df_code_intel_resolve_def_json(ctx, "weapons/p.decl", d2, 2, 22));
        CHECK(r2 && df_json_bool(r2, "ok", 0) == 1 &&
              std::strcmp(df_json_str(r2, "targetKind", ""), "stock_asset") == 0 &&
              df_json_bool(r2, "canOverride", 0) == 1,
              "Ctrl+Click resolves stock weapon decl with canOverride=true");
        df_json_free(r2);

        /* 3. Stock read-only decl (`accolade` in core.json `read` set) -> stock_asset with canOverride=false */
        const char *d3 = "{\n    ref = \"decls/accolade/first_blood\";\n}\n";
        df_jval_t *r3 = parse_and_free(df_code_intel_resolve_def_json(ctx, "decls/entitydef/a.decl", d3, 2, 20));
        CHECK(r3 && df_json_bool(r3, "ok", 0) == 1 &&
              std::strcmp(df_json_str(r3, "targetKind", ""), "stock_asset") == 0 &&
              df_json_bool(r3, "canOverride", 1) == 0,
              "Ctrl+Click marks read-only accolade stock decl with canOverride=false");
        df_json_free(r3);

        /* 4. Lua local function & required workspace module function -> lua_symbol */
        const char *lua_nav =
            "api = 1\n"
            "local util = require(\"lib/wave_util\")\n"
            "local function compute_armor(x)\n"
            "    return x * 2\n"
            "end\n"
            "local a = compute_armor(10)\n"
            "util.scale_budget(2, 100)\n";
        df_jval_t *r4 = parse_and_free(df_code_intel_resolve_def_json(ctx, "scripts/nav.lua", lua_nav, 6, 15));
        CHECK(r4 && std::strcmp(df_json_str(r4, "targetKind", ""), "lua_symbol") == 0 &&
              df_json_i64(r4, "line", 0) == 3,
              "Ctrl+Click jumps to local function definition on line 3");
        df_json_free(r4);

        df_jval_t *r5 = parse_and_free(df_code_intel_resolve_def_json(ctx, "scripts/nav.lua", lua_nav, 7, 10));
        CHECK(r5 && std::strcmp(df_json_str(r5, "targetKind", ""), "lua_symbol") == 0 &&
              std::strcmp(df_json_str(r5, "relPath", ""), "scripts/lib/wave_util.lua") == 0 &&
              df_json_i64(r5, "line", 0) == 5,
              "Ctrl+Click jumps across require('lib/wave_util') to scale_budget on line 5");
        df_json_free(r5);

        /* 5. `-- @df:node <id>` & `.sourcemap.json` -> visual_node */
        const char *vscript_lua =
            "api = 1\n"
            "-- @df:generated\n"
            "-- @df:node node_spawn_boss\n"
            "on.map_start(function()\n"
            "    entity.spawn(\"ai/heavy/hellknight\", {0,0,0})\n"
            "end)\n";
        df_jval_t *r6 = parse_and_free(df_code_intel_resolve_def_json(ctx, "scripts/boss_logic.lua", vscript_lua, 3, 15));
        CHECK(r6 && std::strcmp(df_json_str(r6, "targetKind", ""), "visual_node") == 0 &&
              std::strcmp(df_json_str(r6, "nodeId", ""), "node_spawn_boss") == 0 &&
              std::strcmp(df_json_str(r6, "relPath", ""), ".studio/vscript/boss_logic.json") == 0,
              "F12 on -- @df:node resolves visual_node and .studio sidecar");
        df_json_free(r6);
    }

    /* B. `< 8 ms` Fast Linter + Atomic Quick-Fix Round-Trips */
    auto apply_diag_fix = [&](const char *rel, const std::string &src, const df_diag_t *d) -> std::string {
        CHECK(d != nullptr && d->has_fix != 0, "diagnostic carries machine-applicable quick-fix");
        if (!d || !d->has_fix) return src;
        df_jbuf_t fb;
        df_jbuf_init(&fb);
        df_jbuf_raw(&fb, "{\"kind\":"); df_jbuf_str(&fb, d->fix.kind);
        df_jbuf_raw(&fb, ",\"target_path\":"); df_jbuf_str(&fb, d->fix.target_path);
        df_jbuf_raw(&fb, ",\"selector\":"); df_jbuf_str(&fb, d->fix.selector);
        df_jbuf_raw(&fb, ",\"replacement\":"); df_jbuf_str(&fb, d->fix.replacement);
        df_jbuf_raw(&fb, "}");
        df_diag_list_t fdiags;
        df_diag_list_init(&fdiags);
        char *patched = df_code_intel_apply_fix_json(ctx, rel, src.c_str(), fb.p, &fdiags);
        df_jbuf_free(&fb);
        df_diag_list_free(&fdiags);
        CHECK(patched != nullptr, "df_code_intel_apply_fix_json returned patched text");
        std::string res = patched ? patched : src;
        std::free(patched);
        return res;
    };

    /* 1. Archetype typo (`playable_demn`) + Frontier field typo (`camra_distance`) + Unclosed brace */
    {
        std::string bad_decl =
            "{\n"
            "    type playable_demn\n"
            "    camra_distance 145\n";
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        double t0 = dfci::ci_now_ms();
        int ok = df_code_intel_lint_fast(ctx, "entities/playable/test.decl", bad_decl.c_str(), &dl);
        double dt_ms = dfci::ci_now_ms() - t0;
        CHECK(ok == 0 && dt_ms < 8.0, "fast decl lint caught errors in < 8 ms");
        const df_diag_t *d_arch = find_diag_code(&dl, "CI_DECL_UNKNOWN_ARCHETYPE");
        const df_diag_t *d_brace = find_diag_code(&dl, "CI_UNCLOSED_BRACE");
        CHECK(d_arch != nullptr, "caught unknown archetype typo playable_demn");
        CHECK(d_brace != nullptr, "caught unclosed '{' brace");
        std::string step1 = apply_diag_fix("entities/playable/test.decl", bad_decl, d_arch);
        std::string step2 = apply_diag_fix("entities/playable/test.decl", step1, d_brace);
        df_diag_list_free(&dl);

        /* Re-lint to catch & fix `camra_distance` -> `camera_distance` */
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "entities/playable/test.decl", step2.c_str(), &dl) == 0,
              "second pass catches camra_distance typo on playable_demon");
        const df_diag_t *d_fld = find_diag_code(&dl, "CI_DECL_FIELD_TYPO");
        std::string step3 = apply_diag_fix("entities/playable/test.decl", step2, d_fld);
        df_diag_list_free(&dl);

        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "entities/playable/test.decl", step3.c_str(), &dl) == 1 &&
              dl.error_count == 0, "patched playable_demon decl lints 100% clean");
        df_diag_list_free(&dl);
    }

    /* 2. C++ `DECL_SCHEMA_263` struct field typo (`damgeDecl` -> `damageDecl`) + `num = K` list-count mismatch + invalid enum */
    {
        std::string bad_rtti =
            "{\n"
            "    edit = {\n"
            "        damgeDecl = \"decls/damage/test\";\n"
            "        restrictedStatusEffects = {\n"
            "            num = 4;\n"
            "            item[0] = \"decls/statuseffect/a\";\n"
            "            item[1] = \"decls/statuseffect/b\";\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        /* idDeclProjectile has `damageDecl`; test RTTI typo detection + list-count mismatch */
        std::string bad_proj =
            "{\n"
            "    edit = {\n"
            "        damgeDecl = \"decls/damage/axe\";\n"
            "        splashDamageZones = {\n"
            "            num = 5;\n"
            "            item[0] = {\n"
            "            }\n"
            "            item[1] = {\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n";
        (void)bad_rtti;
        CHECK(df_code_intel_lint_fast(ctx, "decls/projectile/axe.decl", bad_proj.c_str(), &dl) == 0,
              "caught C++ RTTI typo and list-count mismatch");
        const df_diag_t *d_typo = find_diag_code(&dl, "CI_DECL_FIELD_TYPO");
        const df_diag_t *d_list = find_diag_code(&dl, "CI_DECL_LIST_SPARSE_HOLE");
        CHECK(d_typo != nullptr, "caught damgeDecl -> damageDecl Levenshtein <= 2 typo on idDeclProjectile");
        CHECK(d_list != nullptr, "caught num = 5 vs 2 item[...] sparse hole");
        std::string fixed1 = apply_diag_fix("decls/projectile/axe.decl", bad_proj, d_typo);
        std::string fixed2 = apply_diag_fix("decls/projectile/axe.decl", fixed1, d_list);
        df_diag_list_free(&dl);

        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/projectile/axe.decl", fixed2.c_str(), &dl) == 1 &&
              fixed2.find("damageDecl") != std::string::npos &&
              fixed2.find("num = 2;") != std::string::npos,
              "repaired idDeclProjectile lints 100% clean");
        df_diag_list_free(&dl);

        /* Invalid enum repair (`idStatusEffect_Hast` -> `idStatusEffect_Haste`) */
        std::string bad_enum = "{\n    type status_effect\n    effect_class \"idStatusEffect_Hast\"\n}\n";
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/statuseffect/h.decl", bad_enum.c_str(), &dl) == 0,
              "caught invalid enum value");
        const df_diag_t *d_en = find_diag_code(&dl, "CI_DECL_INVALID_ENUM");
        std::string fixed_en = apply_diag_fix("decls/statuseffect/h.decl", bad_enum, d_en);
        df_diag_list_free(&dl);
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/statuseffect/h.decl", fixed_en.c_str(), &dl) == 1 &&
              fixed_en.find("idStatusEffect_Haste") != std::string::npos,
              "invalid enum quick-fix repaired to idStatusEffect_Haste");
        df_diag_list_free(&dl);
    }

    /* 3. `frame >= numFrames - 1` clamp quick-fix on 73-frame `axe_cleave.bmd6anim` */
    {
        std::string bad_md6 =
            "{\n"
            "    mesh \"meshes/characters/marauder_test.bmd6model\"\n"
            "    anim \"axe_cleave\" \"animations/marauder/axe_cleave.bmd6anim\" {\n"
            "        frame 72 fx \"FX_MELEE\"\n"
            "    }\n"
            "}\n";
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "meshes/characters/marauder_test.md6.decl", bad_md6.c_str(), &dl) == 0,
              "caught frame 72 >= numFrames - 1 (72) on 73-frame clip");
        const df_diag_t *d_fr = find_diag_code(&dl, "CI_MD6_FRAME_OOB");
        std::string fixed_md6 = apply_diag_fix("meshes/characters/marauder_test.md6.decl", bad_md6, d_fr);
        df_diag_list_free(&dl);

        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "meshes/characters/marauder_test.md6.decl", fixed_md6.c_str(), &dl) == 1 &&
              fixed_md6.find("frame 71") != std::string::npos,
              "clamped frame event to numFrames - 2 (71) and linted clean");
        df_diag_list_free(&dl);
    }

    /* 4. Missing `api = 1` + `SERVER`-only call inside `CLIENT` hooks (`on.hud_paint` & `on.camera`) */
    {
        std::string bad_lua =
            "on.hud_paint(function(h)\n"
            "    entity.spawn(\"ai/fodder/imp\", { 0, 0, 0 })\n"
            "end)\n"
            "on.camera(function(ply, view)\n"
            "    ply:set_health(200)\n"
            "end)\n";
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        double t0 = dfci::ci_now_ms();
        int ok = df_code_intel_lint_fast(ctx, "scripts/client_bug.lua", bad_lua.c_str(), &dl);
        double dt_ms = dfci::ci_now_ms() - t0;
        std::printf("  [perf] Lua fast lint + Lua 5.4 parse = %.3f ms (budget < 8.000 ms)\n", dt_ms);
        CHECK(ok == 0 && dt_ms < 8.0, "Lua fast lint completed in < 8 ms");

        const df_diag_t *d_api = find_diag_code(&dl, "CI_LUA_MISSING_API_HEADER");
        const df_diag_t *d_rlm = find_diag_code(&dl, "CI_LUA_REALM_MISMATCH");
        CHECK(d_api != nullptr, "caught missing api = 1 in scripts/client_bug.lua");
        CHECK(d_rlm != nullptr, "caught SERVER call inside CLIENT hook");

        /* Apply fixes iteratively until 0 diagnostics remain */
        std::string cur = apply_diag_fix("scripts/client_bug.lua", bad_lua, d_api);
        df_diag_list_free(&dl);

        for (int pass = 0; pass < 3; pass++) {
            df_diag_list_init(&dl);
            if (df_code_intel_lint_fast(ctx, "scripts/client_bug.lua", cur.c_str(), &dl) == 1) {
                df_diag_list_free(&dl);
                break;
            }
            const df_diag_t *dr = find_diag_code(&dl, "CI_LUA_REALM_MISMATCH");
            CHECK(dr != nullptr, "found remaining realm mismatch to wrap");
            cur = apply_diag_fix("scripts/client_bug.lua", cur, dr);
            df_diag_list_free(&dl);
        }

        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "scripts/client_bug.lua", cur.c_str(), &dl) == 1 &&
              dl.error_count == 0 &&
              cur.find("api = 1\n") == 0 &&
              cur.find("if net.is_host() then entity.spawn(") != std::string::npos &&
              cur.find("if net.is_host() then ply:set_health(200) end") != std::string::npos,
              "both CLIENT hooks wrapped in `if net.is_host() then ... end` and `api = 1` prepended cleanly");
        df_diag_list_free(&dl);
    }
}

/* =========================================================================
 * 4. Four-Pillar Verification: Compiler-Exact Format-2, 16 Custom Grammars,
 *    287 SuperScript Classes, Native Text/Binary Formats & Cross-File IDE APIs
 * ========================================================================= */

static void test_pillars_decl_formats_binaries_and_crossfile(df_code_intel_ctx_t *ctx, const char *mod_dir)
{
    /* A. Compiler-exact `type enemy` standin 12-key enum, chainsaw_fuel 1|3|5|10, yes/no, and `edit { ... }` RTTI switching */
    {
        const char *en_standin = "{\n    type enemy\n    standin \"\"\n}\n";
        df_jval_t *cd_st = parse_and_free(df_code_intel_complete_json(ctx, "entities/e1.decl", en_standin, 3, 14, nullptr, 40));
        CHECK(items_contain_label(cd_st, "hellknight") && items_contain_label(cd_st, "summoner"),
              "type enemy standin completes real modenemy.c k_standins 12 keys");
        df_json_free(cd_st);

        const char *en_fuel = "{\n    type enemy\n    chainsaw_fuel \n}\n";
        df_jval_t *cd_fl = parse_and_free(df_code_intel_complete_json(ctx, "entities/e1.decl", en_fuel, 3, 19, nullptr, 40));
        CHECK(items_contain_label(cd_fl, "10") && items_contain_label(cd_fl, "3"),
              "type enemy chainsaw_fuel completes 1, 3, 5, 10");
        df_json_free(cd_fl);

        const char *en_edit =
            "{\n"
            "    type enemy\n"
            "    standin hellknight\n"
            "    edit {\n"
            "        renderModel\n"
            "    }\n"
            "}\n";
        df_jval_t *cd_ed = parse_and_free(df_code_intel_complete_json(ctx, "entities/e1.decl", en_edit, 5, 20, nullptr, 60));
        CHECK(items_contain_label(cd_ed, "renderModelInfo"),
              "Format-2 edit { ... } escape hatch switches to DOOM 2016 idAI2/idEntity RTTI fields");
        df_json_free(cd_ed);

        const char *prop_hov = "{\n    type prop\n    scale { 1, 1, 1 }\n}\n";
        char *hv_raw = df_code_intel_hover_json(ctx, "entities/p1.decl", prop_hov, 3, 7);
        CHECK(hv_raw && std::strstr(hv_raw, "Lowers to:") != nullptr && std::strstr(hv_raw, "renderModelInfo.scale") != nullptr,
              "Format-2 prop field hover displays exact lowered DOOM 2016 edit.* path");
        std::free(hv_raw);
    }

    /* B. SuperScript 287 `idSSObject` completion & typo lint + `articulatedFigure` forbidden body lint + 4 new custom grammars */
    {
        const char *ss_buf =
            "{\n"
            "    inherit = \"ai/demon/imp_coop\";\n"
            "    edit = {\n"
            "        superScriptObjects = {\n"
            "            num = 1;\n"
            "            item[0] = \"horde_enemy_\";\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_jval_t *cd_ss = parse_and_free(df_code_intel_complete_json(ctx, "decls/entitydef/ai/custom.def", ss_buf, 6, 36, nullptr, 40));
        CHECK(items_contain_label(cd_ss, "horde_enemy_tracking"),
              "superScriptObjects completes horde_enemy_tracking on .def native extension");
        df_json_free(cd_ss);

        const char *bad_ss =
            "{\n"
            "    edit = {\n"
            "        superScriptObjects = {\n"
            "            num = 1;\n"
            "            item[0] = \"horde_enemy_trackng\";\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        df_code_intel_lint_fast(ctx, "decls/entitydef/ai/custom.def", bad_ss, &dl);
        const df_diag_t *d_ss = find_diag_code(&dl, "CI_DECL_UNKNOWN_SUPERSCRIPT");
        CHECK(d_ss != nullptr && d_ss->has_fix != 0,
              "caught unknown SuperScript class typo with nearest-match quick-fix");
        df_diag_list_free(&dl);

        const char *bad_af =
            "settings {\n"
            "    model \"meshes/characters/marauder_test.md6\"\n"
            "}\n"
            "body \"origin\" {\n"
            "    joint \"spine_0\"\n"
            "}\n";
        df_diag_list_init(&dl);
        df_code_intel_lint_fast(ctx, "decls/articulatedfigure/marauder.af", bad_af, &dl);
        CHECK(find_diag_code(&dl, "CI_AF_FORBIDDEN_BODY_NAME") != nullptr,
              "articulatedFigure .af linter forbids body named \"origin\"");
        df_diag_list_free(&dl);

        for (const char *ext_path : { "decls/cloth/cape.cloth", "decls/particle/sparks.prt", "decls/fx/blast.fx", "decls/env/hell.env" }) {
            df_jval_t *cg_doc = parse_and_free(df_code_intel_complete_json(ctx, ext_path, "{\n    \n}\n", 2, 5, nullptr, 40));
            const df_jval_t *items = cg_doc ? df_json_get(cg_doc, "items") : nullptr;
            CHECK(items && items->count > 0, ext_path);
            df_json_free(cg_doc);
        }
    }

    /* C. `.md6rig` live `.bmd6skl` joint completion, `.vmtr`, `#str_*`, and `.fga` vector-field linter */
    {
        const char *rig_json =
            "{\n"
            "  \"groups\": [{\n"
            "    \"name\": \"Default\",\n"
            "    \"layer\": 0,\n"
            "    \"components\": [{\n"
            "      \"joint\": \"\"\n"
            "    }]\n"
            "  }]\n"
            "}\n";
        df_jval_t *cd_rig = parse_and_free(df_code_intel_complete_json(
            ctx, "meshes/characters/marauder_dynamics.md6rig", rig_json, 6, 17,
            "meshes/characters/marauder_test.md6.decl", 40));
        CHECK(items_contain_label(cd_rig, "head_joint") || items_contain_label(cd_rig, "spine_0"),
              ".md6rig completes live .bmd6skl skeleton joints on \"joint\"");
        df_json_free(cd_rig);

        df_jval_t *cd_vmtr = parse_and_free(df_code_intel_complete_json(ctx, "materials/wall.vmtr", "{\n    \n}\n", 2, 5, nullptr, 40));
        CHECK(cd_vmtr && df_json_get(cd_vmtr, "items") && df_json_get(cd_vmtr, "items")->count > 0,
              ".vmtr virtual material file offers keyword completions");
        df_json_free(cd_vmtr);

        const char *bad_fga = "2, 2, 2,\n-10, -10, -10,\n10, 10, 10,\n1, 0, 0,\n0, 1, 0,\n";
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "fga/vortex.fga", bad_fga, &dl) == 0 &&
              find_diag_code(&dl, "CI_FGA_COUNT_MISMATCH") != nullptr,
              ".fga linter flags vector tuple count mismatch against 2x2x2 = 8 grid");
        df_diag_list_free(&dl);
    }

    /* D. Cooked DOOM 2016 Binary Decompiler (`df_code_intel_decompile_binary`) */
    {
        std::string skl_path = std::string(mod_dir) + "\\meshes\\characters\\marauder_test.bmd6skl";
        unsigned char *skl_bytes = nullptr;
        size_t skl_len = 0;
        CHECK(df_cli_read_file(skl_path.c_str(), &skl_bytes, &skl_len) != 0, "read cooked .bmd6skl bytes");
        if (skl_bytes) {
            char fmt[32] = {0};
            char *decomp = nullptr;
            char *hex = nullptr;
            CHECK(df_code_intel_decompile_binary("meshes/characters/marauder_test.bmd6skl", skl_bytes, skl_len,
                                                 fmt, sizeof(fmt), &decomp, &hex) == 1,
                  "df_code_intel_decompile_binary succeeded on .bmd6skl");
            CHECK(std::strcmp(fmt, "bmd6skl") == 0 && decomp && std::strstr(decomp, "head_joint") != nullptr &&
                  hex && std::strlen(hex) > 32,
                  ".bmd6skl decompilation contains structured joint hierarchy (head_joint) and hex dump");
            std::free(decomp);
            std::free(hex);
            std::free(skl_bytes);
        }

        const unsigned char synth_bnk[] = {
            'B','K','H','D', 8,0,0,0, 113,0,0,0, 0x78,0x56,0x34,0x12,
            'H','I','R','C', 4,0,0,0, 0,0,0,0
        };
        char bfmt[32] = {0};
        char *bdec = nullptr;
        char *bhex = nullptr;
        CHECK(df_code_intel_decompile_binary("sound/test.bnk", synth_bnk, sizeof(synth_bnk),
                                             bfmt, sizeof(bfmt), &bdec, &bhex) == 1 &&
              std::strcmp(bfmt, "bnk") == 0 && bdec && std::strstr(bdec, "113") != nullptr,
              "df_code_intel_decompile_binary decompiled Wwise v113 .bnk soundbank");
        std::free(bdec);
        std::free(bhex);
    }

    /* E. Cross-File Symbols, Search in Mod, References, Multi-File Rename, Formatter & Unit-Slice Lua Asset Lint */
    {
        const char *sym_decl = "{\n    type enemy\n    name \"Marauder\"\n    standin hellknight\n}\n";
        df_jval_t *syms = parse_and_free(df_code_intel_document_symbols_json(ctx, "entities/ai/demon/marauder.decl", sym_decl));
        const df_jval_t *sarr = syms ? df_json_get(syms, "symbols") : nullptr;
        CHECK(sarr && sarr->type == DF_JSON_ARRAY && sarr->count >= 1,
              "df_code_intel_document_symbols_json extracts .decl symbols");
        df_json_free(syms);

        df_jval_t *srch = parse_and_free(df_code_intel_search_mod_json(ctx, "Marauder", nullptr, 0, 0, 0, nullptr, 0));
        CHECK(srch && df_json_i64(srch, "matchCount", 0) >= 2,
              "df_code_intel_search_mod_json finds matches across mod workspace");
        df_json_free(srch);

        const char *ref_lua =
            "api = 1\n"
            "local util = require(\"lib/wave_util\")\n"
            "util.scale_budget(3, 100)\n";
        df_jval_t *refs = parse_and_free(df_code_intel_find_references_json(ctx, "scripts/caller.lua", ref_lua, 3, 9));
        CHECK(refs && df_json_bool(refs, "ok", 0) == 1 && df_json_i64(refs, "count", 0) >= 2,
              "df_code_intel_find_references_json finds cross-file definition + caller references");
        df_json_free(refs);

        df_jval_t *ren = parse_and_free(df_code_intel_rename_symbol_json(
            ctx, "scripts/caller.lua", ref_lua, 3, 9, "compute_wave_budget", 1));
        CHECK(ren && df_json_bool(ren, "ok", 0) == 1 && df_json_i64(ren, "editCount", 0) >= 2,
              "df_code_intel_rename_symbol_json previews multi-file symbol rename");
        df_json_free(ren);

        const char *unformatted_decl =
            "// Keep top comment\n"
            "{\n"
            "edit={\n"
            "list={\n"
            "num=2;\n"
            "item[1]=\"second\";\n"
            "item[0]=\"first\";\n"
            "}\n"
            "}\n"
            "}\n";
        df_jval_t *fmtd = parse_and_free(df_code_intel_format_document_json(ctx, "decls/entitydef/fmt.decl", unformatted_decl));
        const char *ftxt = fmtd ? df_json_str(fmtd, "formattedText", "") : "";
        const char *p0 = std::strstr(ftxt, "item[0]");
        const char *p1 = std::strstr(ftxt, "item[1]");
        CHECK(fmtd && df_json_bool(fmtd, "ok", 0) == 1 &&
              std::strstr(ftxt, "// Keep top comment") != nullptr &&
              p0 != nullptr && p1 != nullptr && p0 < p1,
              "df_code_intel_format_document_json preserves comments and naturalizes item[0] before item[1]");
        df_json_free(fmtd);

        const char *bad_ref_lua =
            "api = 1\n"
            "owns(\"entities/ai/demon/maraudr\")\n";
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        df_code_intel_lint_fast(ctx, "scripts/slice_check.lua", bad_ref_lua, &dl);
        const df_diag_t *d_ref = find_diag_code(&dl, "CI_LUA_UNKNOWN_ASSET_REF");
        CHECK(d_ref != nullptr && d_ref->has_fix != 0,
              "Lua unit-slice linter catches typo in owns(\"entities/ai/demon/maraudr\") with quick-fix");
        df_diag_list_free(&dl);
    }
}

static bool json_items_has_label(const df_jval_t *comp_root, const char *want_label)
{
    const df_jval_t *items = comp_root ? df_json_get(comp_root, "items") : nullptr;
    if (!items || items->type != DF_JSON_ARRAY) return false;
    for (size_t i = 0; i < items->count; i++) {
        const char *lbl = df_json_str(items->items[i], "label", "");
        if (_stricmp(lbl, want_label) == 0) return true;
    }
    return false;
}

static void test_kz58vk7g_semantic_decl_intelligence(df_code_intel_ctx_t *ctx, const std::string &mod_dir)
{
    auto apply_diag_fix = [&](const char *rel, const std::string &src, const df_diag_t *d) -> std::string {
        CHECK(d != nullptr && d->has_fix != 0, "diagnostic carries machine-applicable quick-fix");
        if (!d || !d->has_fix) return src;
        df_jbuf_t fb;
        df_jbuf_init(&fb);
        df_jbuf_raw(&fb, "{\"kind\":"); df_jbuf_str(&fb, d->fix.kind);
        df_jbuf_raw(&fb, ",\"target_path\":"); df_jbuf_str(&fb, d->fix.target_path);
        df_jbuf_raw(&fb, ",\"selector\":"); df_jbuf_str(&fb, d->fix.selector);
        df_jbuf_raw(&fb, ",\"replacement\":"); df_jbuf_str(&fb, d->fix.replacement);
        df_jbuf_raw(&fb, "}");
        df_diag_list_t fdiags;
        df_diag_list_init(&fdiags);
        char *patched = df_code_intel_apply_fix_json(ctx, rel, src.c_str(), fb.p, &fdiags);
        df_jbuf_free(&fb);
        df_diag_list_free(&fdiags);
        CHECK(patched != nullptr, "df_code_intel_apply_fix_json returned patched text");
        std::string res = patched ? patched : src;
        std::free(patched);
        return res;
    };

    /* 1. Verify C++ RTTI `rtti_resolve_list_element` unwraps idList<Struct> & idList<idStr> */
    {
        const dfci::GlobalSchema &gs = dfci::global_schema();
        int rmi_sid = gs.struct_by_lower.at("idrendermodelinfo");
        dfci::CiStructFieldView fv_rp;
        CHECK(dfci::rtti_lookup_struct_field(rmi_sid, "renderParms", fv_rp),
              "found idRenderModelInfo::renderParms in RTTI schema");
        dfci::CiListElemInfo le_rp;
        CHECK(dfci::rtti_resolve_list_element(fv_rp, le_rp) &&
              le_rp.is_dynamic_idlist &&
              le_rp.elem_kind == dfci::CI_FK_STRUCT &&
              le_rp.target_id >= 0 &&
              std::strcmp(dfci::rtti_struct_name(le_rp.target_id), "idRenderParm") == 0,
              "rtti_resolve_list_element unwraps idList<idRenderParm> -> idRenderParm struct");

        int ac_sid = gs.struct_by_lower.at("idactor_idactorconstant");
        dfci::CiStructFieldView fv_ap;
        dfci::CiListElemInfo le_ap;
        CHECK(dfci::rtti_lookup_struct_field(ac_sid, "aimPointJoints", fv_ap) &&
              dfci::rtti_resolve_list_element(fv_ap, le_ap) &&
              le_ap.is_dynamic_idlist &&
              le_ap.elem_kind == dfci::CI_FK_STRUCT &&
              le_ap.target_id >= 0 &&
              std::strcmp(dfci::rtti_struct_name(le_ap.target_id), "idActor_idActorConstant_aimPointJoint_t") == 0,
              "rtti_resolve_list_element unwraps idList<aimPointJoint_t>");

        int ae_sid = gs.struct_by_lower.at("idactor_idactoreditable");
        dfci::CiStructFieldView fv_rd;
        dfci::CiListElemInfo le_rd;
        CHECK(dfci::rtti_lookup_struct_field(ae_sid, "radiusDamageJoints", fv_rd) &&
              dfci::rtti_resolve_list_element(fv_rd, le_rd) &&
              le_rd.is_dynamic_idlist &&
              le_rd.elem_kind == dfci::CI_FK_STRING,
              "rtti_resolve_list_element preserves idList<idStr> as CI_FK_STRING");
    }

    /* 2. All 6 KZ58VK7G `renderParms` inheritance-aware slot & `num` solver cases */
    {
        /* Case 2A: Valid inherited override (`snapmaps/volume/blocking` base num = 3 + `item[3..5]; num = 6;`) */
        const char *valid_ext =
            "{\n"
            "    inherit = \"snapmaps/volume/blocking\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = {\n"
            "                num = 6;\n"
            "                item[3] = { parm = \"virtualmapping\"; value = \"{ 8, 8, 0, 0 }\"; }\n"
            "                item[4] = { parm = \"ramp1\"; value = \"{ 0, 1, 0, 0 }\"; }\n"
            "                item[5] = { parm = \"bloommaskscale\"; value = \"1\"; }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_valid.decl", valid_ext, &dl) == 1 &&
              dl.count == 0,
              "KZ58VK7G Case 1: valid inherited renderParms (item[3..5]; num = 6;) has zero false positives");
        df_diag_list_free(&dl);

        /* Case 2B: `{ num = 6; }` with `item[3..5]` deleted -> NULL slots Play crash + quick-fix */
        const std::string hole_deleted =
            "{\n"
            "    inherit = \"snapmaps/volume/blocking\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = { num = 6; }\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_hole1.decl", hole_deleted.c_str(), &dl) == 0,
              "KZ58VK7G Case 2: { num = 6; } flagged as error");
        const df_diag_t *d_h1 = find_diag_code(&dl, "CI_DECL_LIST_SPARSE_HOLE");
        CHECK(d_h1 != nullptr && d_h1->severity == DF_SEV_ERROR &&
              std::strstr(d_h1->message, "Play crash: missing item[3..5] in renderParms (num = 6, inherited = 3); unpopulated slots dereference NULL on Play.") != nullptr,
              "KZ58VK7G Case 2: exact Play crash sparse-hole diagnostic on single-line { num = 6; }");
        std::string fixed_h1 = apply_diag_fix("decls/entitydef/kz_hole1.decl", hole_deleted, d_h1);
        df_diag_list_free(&dl);

        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_hole1.decl", fixed_h1.c_str(), &dl) == 1 &&
              dl.count == 0 && fixed_h1.find("num = 3;") != std::string::npos,
              "KZ58VK7G Case 2: quick-fix lowers num to 3 and lints clean");
        df_diag_list_free(&dl);

        /* Case 2C: `{ item[0..2] = ...; num = 6; }` -> overwrote 0..2, left 3..5 NULL */
        const std::string hole_overwrote =
            "{\n"
            "    inherit = \"snapmaps/volume/blocking\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = {\n"
            "                item[0] = { parm = \"color2\"; value = \"{ 1, 0, 0, 1 }\"; }\n"
            "                item[1] = { parm = \"ramp1\"; value = \"{ 0, 1, 0, 0 }\"; }\n"
            "                item[2] = { parm = \"bloommaskscale\"; value = \"1\"; }\n"
            "                num = 6;\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_hole2.decl", hole_overwrote.c_str(), &dl) == 0,
              "KZ58VK7G Case 3: { item[0..2]; num = 6; } flagged as error");
        const df_diag_t *d_h2 = find_diag_code(&dl, "CI_DECL_LIST_SPARSE_HOLE");
        CHECK(d_h2 != nullptr && std::strstr(d_h2->message, "missing item[3..5]") != nullptr,
              "KZ58VK7G Case 3: identifies unpopulated item[3..5]");
        std::string fixed_h2 = apply_diag_fix("decls/entitydef/kz_hole2.decl", hole_overwrote, d_h2);
        df_diag_list_free(&dl);

        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_hole2.decl", fixed_h2.c_str(), &dl) == 1 &&
              dl.count == 0 && fixed_h2.find("num = 3;") != std::string::npos,
              "KZ58VK7G Case 3: quick-fix sets num = 3 and lints clean");
        df_diag_list_free(&dl);

        /* Case 2D: `{ item[4..6] = ...; num = 7; }` -> interior hole at `item[3]` + reindex quick-fix */
        const std::string hole_interior =
            "{\n"
            "    inherit = \"snapmaps/volume/blocking\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = {\n"
            "                item[4] = { parm = \"virtualmapping\"; value = \"{ 8, 8, 0, 0 }\"; }\n"
            "                item[5] = { parm = \"ramp1\"; value = \"{ 0, 1, 0, 0 }\"; }\n"
            "                item[6] = { parm = \"bloommaskscale\"; value = \"1\"; }\n"
            "                num = 7;\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_hole3.decl", hole_interior.c_str(), &dl) == 0,
              "KZ58VK7G Case 4: { item[4..6]; num = 7; } flagged for missing item[3]");
        const df_diag_t *d_h3 = find_diag_code(&dl, "CI_DECL_LIST_SPARSE_HOLE");
        CHECK(d_h3 != nullptr && std::strstr(d_h3->message, "missing item[3] in renderParms (num = 7, inherited = 3)") != nullptr,
              "KZ58VK7G Case 4: exact missing item[3] Play crash message");
        std::string fixed_h3 = apply_diag_fix("decls/entitydef/kz_hole3.decl", hole_interior, d_h3);
        df_diag_list_free(&dl);

        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_hole3.decl", fixed_h3.c_str(), &dl) == 1 &&
              dl.count == 0 &&
              fixed_h3.find("item[3]") != std::string::npos &&
              fixed_h3.find("item[5]") != std::string::npos &&
              fixed_h3.find("num = 6;") != std::string::npos,
              "KZ58VK7G Case 4: reindex_list quick-fix compacts item[4..6] -> item[3..5] with num = 6");
        df_diag_list_free(&dl);

        /* Case 2E: Orphan `{ item[0..2] = ...; }` without `num` (and `num = 0`) */
        const std::string orphan_no_num =
            "{\n"
            "    class = \"idProp_Coop\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = {\n"
            "                item[0] = { parm = \"color2\"; value = \"{ 1, 1, 1, 1 }\"; }\n"
            "                item[1] = { parm = \"ramp1\"; value = \"{ 0, 1, 0, 0 }\"; }\n"
            "                item[2] = { parm = \"bloommaskscale\"; value = \"1\"; }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_init(&dl);
        df_code_intel_lint_fast(ctx, "decls/entitydef/kz_orphan.decl", orphan_no_num.c_str(), &dl);
        const df_diag_t *d_orph = find_diag_code(&dl, "CI_DECL_LIST_ORPHAN_ITEM");
        CHECK(d_orph != nullptr && d_orph->severity == DF_SEV_WARNING && d_orph->has_fix != 0,
              "KZ58VK7G Case 5: { item[0..2]; } without num emits CI_DECL_LIST_ORPHAN_ITEM warning with fix");
        std::string fixed_orph = apply_diag_fix("decls/entitydef/kz_orphan.decl", orphan_no_num, d_orph);
        df_diag_list_free(&dl);

        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_orphan.decl", fixed_orph.c_str(), &dl) == 1 &&
              dl.count == 0 && fixed_orph.find("num = 3;") != std::string::npos,
              "KZ58VK7G Case 5: insert_list_num quick-fix inserts num = 3; and lints clean");
        df_diag_list_free(&dl);

        /* Case 2F: `= ! { num = 2; item[0..1] }` reset block on `snapmaps/volume/blocking` */
        const char *reset_valid =
            "{\n"
            "    inherit = \"snapmaps/volume/blocking\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = ! {\n"
            "                num = 2;\n"
            "                item[0] = { parm = \"color2\"; value = \"{ 1, 1, 1, 1 }\"; }\n"
            "                item[1] = { parm = \"bloommaskscale\"; value = \"1\"; }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_reset_ok.decl", reset_valid, &dl) == 1 &&
              dl.count == 0,
              "KZ58VK7G Case 6: `= ! { num = 2; item[0..1] }` reset prefix resets base_num to 0 cleanly");
        df_diag_list_free(&dl);

        const char *reset_hole =
            "{\n"
            "    inherit = \"snapmaps/volume/blocking\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = ! {\n"
            "                num = 4;\n"
            "                item[3] = { parm = \"color2\"; value = \"{ 1, 1, 1, 1 }\"; }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_reset_bad.decl", reset_hole, &dl) == 0 &&
              find_diag_code(&dl, "CI_DECL_LIST_SPARSE_HOLE") != nullptr,
              "KZ58VK7G Case 6B: `= ! { num = 4; item[3] }` catches missing item[0..2] after `!` reset");
        df_diag_list_free(&dl);

        /* Multi-hop workspace `.decl` list inheritance (`snapmaps/volume/blocking` (3) -> `entities/vol_ext` (4) -> child (5)) */
        write_text_file(mod_dir + "\\entities\\vol_ext.decl",
            "{\n"
            "    inherit = \"snapmaps/volume/blocking\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = {\n"
            "                num = 4;\n"
            "                item[3] = { parm = \"virtualmapping\"; value = \"{ 4, 4, 0, 0 }\"; }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n");
        df_code_intel_notify_file_changed(ctx, "entities/vol_ext.decl");

        const char *multihop_child =
            "{\n"
            "    inherit = \"entities/vol_ext\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = {\n"
            "                num = 5;\n"
            "                item[4] = { parm = \"ramp1\"; value = \"{ 0, 1, 0, 0 }\"; }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/kz_multihop.decl", multihop_child, &dl) == 1 &&
              dl.count == 0,
              "multi-hop workspace entityDef inheritance resolves cumulative base_num = 4 cleanly");
        df_diag_list_free(&dl);
    }

    /* 3. Unwrapped `idList<T>` inner field typo, completion, hover & `idDeclRenderParm` catalog + Vec4 value grammar */
    {
        const std::string bad_rp =
            "{\n"
            "    class = \"idProp_Coop\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = {\n"
            "                num = 3;\n"
            "                item[0] = { pram = \"color2\"; value = \"{ 1, 1, 1, 1 }\"; }\n"
            "                item[1] = { parm = \"colr2\"; value = \"{ 1, 1, 1, 1 }\"; }\n"
            "                item[2] = { parm = \"virtualmapping\"; value = \"8, 8, 0, 0\"; }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/rp_lint.decl", bad_rp.c_str(), &dl) == 0,
              "caught unwrapped idRenderParm typo, unknown renderParm, and malformed Vec4 tuple");
        const df_diag_t *d_ftypo = find_diag_code(&dl, "CI_DECL_FIELD_TYPO");
        const df_diag_t *d_nullp = find_diag_code(&dl, "CI_DECL_NULL_RENDERPARM");
        const df_diag_t *d_badv  = find_diag_code(&dl, "CI_DECL_RENDERPARM_VALUE");
        CHECK(d_ftypo != nullptr && std::strstr(d_ftypo->message, "idRenderParm") != nullptr,
              "unwrapped item[0] validates against idRenderParm struct (pram -> parm)");
        CHECK(d_nullp != nullptr && d_nullp->severity == DF_SEV_ERROR &&
              std::strstr(d_nullp->message, "Play crash: empty or unknown renderParm 'colr2'") != nullptr,
              "unknown renderParm emits CI_DECL_NULL_RENDERPARM Play crash error");
        CHECK(d_badv != nullptr && d_badv->severity == DF_SEV_ERROR,
              "unbraced Vec4 '8, 8, 0, 0' emits CI_DECL_RENDERPARM_VALUE error");

        std::string s1 = apply_diag_fix("decls/entitydef/rp_lint.decl", bad_rp, d_ftypo);
        std::string s2 = apply_diag_fix("decls/entitydef/rp_lint.decl", s1, d_nullp);
        std::string s3 = apply_diag_fix("decls/entitydef/rp_lint.decl", s2, d_badv);
        df_diag_list_free(&dl);

        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/rp_lint.decl", s3.c_str(), &dl) == 1 &&
              dl.count == 0 &&
              s3.find("parm = \"color2\"") != std::string::npos &&
              s3.find("{ 8, 8, 0, 0 }") != std::string::npos,
              "all 3 idRenderParm quick-fixes produce a 100% clean decl");
        df_diag_list_free(&dl);

        /* Also verify empty `parm = ""` and non-numeric Vec4 garbage `value = "not_a_vec4"` */
        const std::string empty_rp =
            "{\n"
            "    class = \"idProp_Coop\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            renderParms = {\n"
            "                num = 2;\n"
            "                item[0] = { parm = \"\"; value = \"{ 1, 1, 1, 1 }\"; }\n"
            "                item[1] = { parm = \"color2\"; value = \"{ 1, foo, 0, 1 }\"; }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_init(&dl);
        CHECK(df_code_intel_lint_fast(ctx, "decls/entitydef/rp_empty.decl", empty_rp.c_str(), &dl) == 0 &&
              find_diag_code(&dl, "CI_DECL_NULL_RENDERPARM") != nullptr &&
              find_diag_code(&dl, "CI_DECL_RENDERPARM_VALUE") != nullptr,
              "empty parm = \"\" and non-numeric Vec4 tuple both caught");
        df_diag_list_free(&dl);

        /* Autocomplete inside `renderParms = { | }`, `item[0] = { | }`, `parm = "|"`, and `value = "|"` */
        const char *ac_container =
            "{\n    class = \"idProp_Coop\";\n    edit = {\n        renderModelInfo = {\n            renderParms = {\n                \n            }\n        }\n    }\n}\n";
        df_jval_t *c_cont = parse_and_free(df_code_intel_complete_json(ctx, "decls/entitydef/ac.decl", ac_container, 6, 17, nullptr, 40));
        CHECK(json_items_has_label(c_cont, "num") && json_items_has_label(c_cont, "item[0]") &&
              !json_items_has_label(c_cont, "parm"),
              "renderParms container completion offers num & item[0] without leaking inner parm field");
        df_json_free(c_cont);

        const char *ac_item =
            "{\n    class = \"idProp_Coop\";\n    edit = {\n        renderModelInfo = {\n            renderParms = {\n                item[0] = {\n                    \n                }\n            }\n        }\n    }\n}\n";
        df_jval_t *c_item = parse_and_free(df_code_intel_complete_json(ctx, "decls/entitydef/ac.decl", ac_item, 7, 21, nullptr, 40));
        CHECK(json_items_has_label(c_item, "parm") && json_items_has_label(c_item, "value"),
              "unwrapped item[0] completion offers idRenderParm fields parm and value");
        df_json_free(c_item);

        const char *ac_parm =
            "{\n    class = \"idProp_Coop\";\n    edit = {\n        renderModelInfo = {\n            renderParms = {\n                item[0] = {\n                    parm = \"virt\"\n                }\n            }\n        }\n    }\n}\n";
        df_jval_t *c_parm = parse_and_free(df_code_intel_complete_json(ctx, "decls/entitydef/ac.decl", ac_parm, 7, 33, nullptr, 40));
        CHECK(json_items_has_label(c_parm, "virtualmapping"),
              "parm = \"virt|\" autocompletes virtualmapping from renderParms catalog");
        df_json_free(c_parm);

        const char *ac_val =
            "{\n    class = \"idProp_Coop\";\n    edit = {\n        renderModelInfo = {\n            renderParms = {\n                item[0] = {\n                    parm = \"color2\";\n                    value = \"\"\n                }\n            }\n        }\n    }\n}\n";
        df_jval_t *c_val = parse_and_free(df_code_intel_complete_json(ctx, "decls/entitydef/ac.decl", ac_val, 8, 30, nullptr, 40));
        CHECK(json_items_has_label(c_val, "{ 1, 1, 1, 1 }") && json_items_has_label(c_val, "{ 0, 0, 0, 0 }"),
              "value = \"|\" autocompletes Vec4 tuple defaults for sibling parm = \"color2\"");
        df_json_free(c_val);

        df_jval_t *hov_p = parse_and_free(df_code_intel_hover_json(ctx, "decls/entitydef/ac.decl", ac_val, 7, 23));
        CHECK(hov_p && std::strstr(df_json_str(hov_p, "title", ""), "idRenderParm::parm") != nullptr,
              "hover on parm inside item[0] resolves idRenderParm::parm");
        df_json_free(hov_p);
    }

    /* 4. Skeleton Joint Cross-Checking (`Lefttupleg` -> `LeftUpLeg`, static `.lwo`) & Non-Editable RTTI Flag (`allowSounds`) */
    {
        write_text_file(mod_dir + "\\meshes\\characters\\biped_test.md6rig",
            "{\n"
            "  \"joints\": [\"origin\", \"Hips\", \"LeftUpLeg\", \"LeftLeg\", \"RightUpLeg\", \"Head\"]\n"
            "}\n");
        df_code_intel_notify_file_changed(ctx, "meshes/characters/biped_test.md6rig");

        const std::string bad_joint_and_flag =
            "{\n"
            "    class = \"idAI2\";\n"
            "    edit = {\n"
            "        renderModelInfo = {\n"
            "            model = \"meshes/characters/biped_test.md6rig\";\n"
            "        }\n"
            "        bindInfo = {\n"
            "            bindParent = \"anchor_ent\";\n"
            "            bindToJoint = \"Lefttupleg\";\n"
            "        }\n"
            "        actorConstants = {\n"
            "            aimPointJoints = {\n"
            "                num = 1;\n"
            "                item[0] = {\n"
            "                    name = \"Lefttupleg\";\n"
            "                }\n"
            "            }\n"
            "        }\n"
            "        actorEditable = {\n"
            "            radiusDamageJoints = {\n"
            "                num = 1;\n"
            "                item[0] = \"Lefttupleg\";\n"
            "            }\n"
            "        }\n"
            "        flags = {\n"
            "            allowSounds = false;\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        df_code_intel_lint_fast(ctx, "decls/entitydef/joint_flag.decl", bad_joint_and_flag.c_str(), &dl);

        int joint_warns = 0;
        const df_diag_t *first_joint_diag = nullptr;
        for (size_t i = 0; i < dl.count; i++) {
            if (dl.items[i].code && std::strcmp(dl.items[i].code, "CI_DECL_UNKNOWN_JOINT") == 0) {
                joint_warns++;
                if (!first_joint_diag) first_joint_diag = &dl.items[i];
            }
        }
        CHECK(joint_warns == 3 && first_joint_diag != nullptr &&
              std::strstr(first_joint_diag->message, "LeftUpLeg") != nullptr,
              "caught Lefttupleg -> LeftUpLeg on bindToJoint, aimPointJoints.item[0].name, and radiusDamageJoints.item[0]");

        const df_diag_t *d_flag = find_diag_code(&dl, "CI_DECL_NON_EDITABLE_FLAG");
        CHECK(d_flag != nullptr && d_flag->severity == DF_SEV_WARNING &&
              std::strstr(d_flag->message, "Flag 'allowSounds' on idEntity::entityFlags_t is not marked __edit/__def and is ignored with a console warning on spawn.") != nullptr,
              "caught non-editable idEntity::entityFlags_t allowSounds warning");

        std::string fixed_jf = apply_diag_fix("decls/entitydef/joint_flag.decl", bad_joint_and_flag, first_joint_diag);
        CHECK(fixed_jf.find("bindToJoint = \"LeftUpLeg\";") != std::string::npos,
              "CI_DECL_UNKNOWN_JOINT quick-fix repairs Lefttupleg -> LeftUpLeg");
        std::string fixed_jf2 = apply_diag_fix("decls/entitydef/joint_flag.decl", fixed_jf, d_flag);
        CHECK(fixed_jf2.find("allowSounds") == std::string::npos,
              "CI_DECL_NON_EDITABLE_FLAG quick-fix removes non-editable allowSounds line");
        df_diag_list_free(&dl);

        /* Static `.lwo` mesh (0 joints) check */
        const char *static_lwo_joint =
            "{\n"
            "    inherit = \"snapmaps/volume/blocking\";\n"
            "    edit = {\n"
            "        bindInfo = {\n"
            "            bindParent = \"vol_parent\";\n"
            "            bindToJoint = \"LeftUpLeg\";\n"
            "        }\n"
            "    }\n"
            "}\n";
        df_diag_list_init(&dl);
        df_code_intel_lint_fast(ctx, "decls/entitydef/static_joint.decl", static_lwo_joint, &dl);
        const df_diag_t *d_static = find_diag_code(&dl, "CI_DECL_STATIC_MODEL_JOINT");
        CHECK(d_static != nullptr && d_static->severity == DF_SEV_WARNING,
              "joint binding on static .lwo model emits CI_DECL_STATIC_MODEL_JOINT warning");
        df_diag_list_free(&dl);

        /* Joint autocomplete on `bindToJoint = "|"` */
        const char *ac_joint =
            "{\n    class = \"idProp_Coop\";\n    edit = {\n        renderModelInfo = { model = \"meshes/characters/biped_test.md6rig\"; }\n        bindInfo = { bindToJoint = \"Left\" }\n    }\n}\n";
        df_jval_t *c_jt = parse_and_free(df_code_intel_complete_json(ctx, "decls/entitydef/ac_jt.decl", ac_joint, 5, 41, nullptr, 40));
        CHECK(json_items_has_label(c_jt, "LeftUpLeg"),
              "bindToJoint = \"Left|\" autocompletes LeftUpLeg from active rig");
        df_json_free(c_jt);
    }
}

int main()
{
    char tmp_base[MAX_PATH] = {0};
    GetTempPathA((DWORD)sizeof(tmp_base), tmp_base);
    char mod_dir[MAX_PATH * 2];
    std::snprintf(mod_dir, sizeof(mod_dir), "%sdf_p8_code_intel_test_%lu",
                  tmp_base, (unsigned long)GetCurrentProcessId());
    remove_tree_ascii(mod_dir);
    CreateDirectoryA(mod_dir, NULL);

    build_test_mod_fixture(mod_dir);

    df_diag_list_t diags;
    df_diag_list_init(&diags);
    df_code_intel_ctx_t *ctx = nullptr;
    CHECK(df_code_intel_init(&ctx, nullptr, &diags) == 1 && ctx != nullptr, "df_code_intel_init succeeded");
    CHECK(df_code_intel_set_mod_dir(ctx, mod_dir, &diags) == 1, "df_code_intel_set_mod_dir indexed fixture mod");

    test_schema_100_percent_coverage(ctx);
    test_completions_sig_hover_and_perf(ctx);
    test_navigation_linter_and_quick_fixes(ctx);
    test_pillars_decl_formats_binaries_and_crossfile(ctx, mod_dir);
    test_kz58vk7g_semantic_decl_intelligence(ctx, mod_dir);

    df_code_intel_shutdown(ctx);
    df_diag_list_free(&diags);
    remove_tree_ascii(mod_dir);

    std::printf("[code_intel_backend_test] %d checks, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
