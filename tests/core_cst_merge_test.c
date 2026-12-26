/* core_cst_merge_test.c -- Verifies lossless comment-preserving Decl/JSON CST
 * parsing & serialization, dotted key-path get/set/delete, and 3-way structural
 * CST merging (non-clobbering re-cook + DF_CST_MERGE_CONFLICT diagnostics).
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "core/df_core.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static void test_lossless_decl_roundtrip_and_patch(void)
{
    const char *decl_src =
        "// Header banner comment for custom Marauder entity\r\n"
        "/* Multi-line block comment\r\n"
        "   preserving exact tabs and CRLF */\r\n"
        "{\r\n"
        "\tinherit = \"ai/monster/heavy/hellknight\"; // base archetype\r\n"
        "\tedit = {\r\n"
        "\t\t// Author model override\r\n"
        "\t\trenderModel = \"mods/maraud01/marauder.md6\";\r\n"
        "\t\tstartingHealth = 1250; // boss HP\r\n"
        "\t\tclipBounds = ( -24 -24 0 24 24 88 );\r\n"
        "\t\t\"bool\" \"\" \"noFlood\" = true;\r\n"
        "\t\trenderParm = {\r\n"
        "\t\t\t// Emissive axe glow\r\n"
        "\t\t\tcolor2 = \"1.0 0.35 0.05 1.0\"; // warm orange\r\n"
        "\t\t}\r\n"
        "\t\titems = {\r\n"
        "\t\t\tnum = 1;\r\n"
        "\t\t\titem[0] = {\r\n"
        "\t\t\t\tdamageDecl = \"damage/axe_wave\";\r\n"
        "\t\t\t}\r\n"
        "\t\t}\r\n"
        "\t}\r\n"
        "\ttag \"fx_axe_blade\" {\r\n"
        "\t\tjoint = \"weapon_r\";\r\n"
        "\t\torigin = \"12.5 0.0 4.0\";\r\n"
        "\t}\r\n"
        "}\r\n"
        "// Trailing EOF note\r\n";

    df_diag_list_t diags;
    df_cst_doc_t *doc = NULL;
    char *serialized = NULL;
    size_t ser_len = 0;
    char *v = NULL;

    df_diag_list_init(&diags);
    CHECK(df_cst_parse(decl_src, &doc, &diags) == 1 && doc != NULL, "df_cst_parse succeeded on complex .decl");
    CHECK(df_cst_get_format(doc) == DF_CST_FMT_DECL, "auto-detected DF_CST_FMT_DECL");

    serialized = df_cst_serialize(doc, &ser_len);
    CHECK(serialized != NULL && ser_len == strlen(decl_src), "serialized length matches exact input byte count");
    CHECK(serialized != NULL && strcmp(serialized, decl_src) == 0, "untouched .decl serialized 100% byte-for-byte");
    free(serialized);

    /* Dotted key-path queries */
    v = df_cst_get_value(doc, "inherit");
    CHECK(v != NULL && strcmp(v, "ai/monster/heavy/hellknight") == 0, "get_value inherit unquoted");
    free(v);

    v = df_cst_get_raw_value(doc, "inherit");
    CHECK(v != NULL && strcmp(v, "\"ai/monster/heavy/hellknight\"") == 0, "get_raw_value inherit preserves quotes");
    free(v);

    v = df_cst_get_value(doc, "edit.startingHealth");
    CHECK(v != NULL && strcmp(v, "1250") == 0, "get_value edit.startingHealth");
    free(v);

    v = df_cst_get_value(doc, "edit.noFlood");
    CHECK(v != NULL && strcmp(v, "true") == 0, "get_value 3-token type-annotated field edit.noFlood");
    free(v);

    v = df_cst_get_value(doc, "edit.renderParm.color2");
    CHECK(v != NULL && strcmp(v, "1.0 0.35 0.05 1.0") == 0, "get_value edit.renderParm.color2");
    free(v);

    v = df_cst_get_value(doc, "edit.items.item[0].damageDecl");
    CHECK(v != NULL && strcmp(v, "damage/axe_wave") == 0, "get_value edit.items.item[0].damageDecl");
    free(v);

    v = df_cst_get_value(doc, "tag[fx_axe_blade].origin");
    CHECK(v != NULL && strcmp(v, "12.5 0.0 4.0") == 0, "get_value tag[fx_axe_blade].origin");
    free(v);

    v = df_cst_get_value(doc, "tag.fx_axe_blade.joint");
    CHECK(v != NULL && strcmp(v, "weapon_r") == 0, "get_value dotted named block tag.fx_axe_blade.joint");
    free(v);

    /* Patch existing scalar + insert new nested block key + delete key while preserving comments */
    CHECK(df_cst_set_value(doc, "edit.renderParm.color2", "0.2 0.9 1.0 1.0", &diags) == 1,
          "set_value edit.renderParm.color2");
    CHECK(df_cst_set_value(doc, "edit.startingHealth", "1800", &diags) == 1,
          "set_value edit.startingHealth");
    CHECK(df_cst_set_value(doc, "edit.extraTuning.staggerScale", "0.75", &diags) == 1,
          "set_value creates intermediate block edit.extraTuning");
    CHECK(df_cst_delete_key(doc, "edit.noFlood") == 1, "delete_key edit.noFlood");

    serialized = df_cst_serialize(doc, NULL);
    CHECK(serialized != NULL, "serialized patched .decl");
    if (serialized) {
        CHECK(strstr(serialized, "// Header banner comment for custom Marauder entity\r\n") != NULL,
              "header comment preserved");
        CHECK(strstr(serialized, "color2 = \"0.2 0.9 1.0 1.0\"; // warm orange\r\n") != NULL,
              "inline comment on patched color2 preserved byte-for-byte");
        CHECK(strstr(serialized, "startingHealth = 1800; // boss HP\r\n") != NULL,
              "inline comment on patched startingHealth preserved byte-for-byte");
        CHECK(strstr(serialized, "staggerScale = 0.75;") != NULL, "newly inserted nested key present");
        CHECK(strstr(serialized, "noFlood") == NULL, "deleted key removed");
        CHECK(strstr(serialized, "// Trailing EOF note\r\n") != NULL, "EOF comment preserved");
    }
    free(serialized);
    df_cst_free(doc);

    /* Braceless Graphics SDK .decl dialect */
    {
        const char *sdk_src =
            "// Graphics SDK layered material\n"
            "type layered\n"
            "albedo \"images/axe_albedo\"\n"
            "layers {\n"
            "    detail {\n"
            "        roughness 0.35 // brushed steel\n"
            "    }\n"
            "}\n";
        df_cst_doc_t *sdoc = NULL;
        char *sout = NULL;
        CHECK(df_cst_parse(sdk_src, &sdoc, &diags) == 1 && sdoc != NULL, "parsed braceless SDK decl");
        sout = df_cst_serialize(sdoc, NULL);
        CHECK(sout != NULL && strcmp(sout, sdk_src) == 0, "braceless SDK decl lossless round-trip");
        free(sout);

        CHECK(df_cst_set_value(sdoc, "layers.detail.roughness", "0.20", &diags) == 1, "patched SDK roughness");
        sout = df_cst_serialize(sdoc, NULL);
        CHECK(sout != NULL && strstr(sout, "roughness 0.20 // brushed steel\n") != NULL,
              "SDK space-assigned format and inline comment preserved");
        free(sout);
        df_cst_free(sdoc);
    }

    df_diag_list_free(&diags);
}

static void test_lossless_json_roundtrip_and_commas(void)
{
    const char *json_src =
        "{\n"
        "  \"name\": \"Cyber Arsenal\",\n"
        "  \"author\": \"Doomforge\",\n"
        "  \"tags\": [\"weapons\", \"coop\"],\n"
        "  \"snapmap-plus\": {\n"
        "    \"format\": 2,\n"
        "    \"salt\": \"cybars01\"\n"
        "  }\n"
        "}\n";

    df_diag_list_t diags;
    df_cst_doc_t *doc = NULL;
    df_cst_doc_t *reparsed = NULL;
    char *out = NULL;
    char *v = NULL;

    df_diag_list_init(&diags);
    CHECK(df_cst_parse(json_src, &doc, &diags) == 1 && doc != NULL, "parsed mod.json into CST");
    CHECK(df_cst_get_format(doc) == DF_CST_FMT_JSON, "auto-detected DF_CST_FMT_JSON");

    out = df_cst_serialize(doc, NULL);
    CHECK(out != NULL && strcmp(out, json_src) == 0, "untouched JSON serialized 100% byte-for-byte");
    free(out);

    v = df_cst_get_value(doc, "snapmap-plus.salt");
    CHECK(v != NULL && strcmp(v, "cybars01") == 0, "get_value snapmap-plus.salt");
    free(v);

    /* Append a new key at root (must add comma after "snapmap-plus" block) and delete last key inside block */
    CHECK(df_cst_set_value(doc, "version", "0.2.0", &diags) == 1, "set_value version auto-quotes string");
    CHECK(df_cst_delete_key(doc, "snapmap-plus.salt") == 1, "delete_key last member of snapmap-plus object");

    out = df_cst_serialize(doc, NULL);
    CHECK(out != NULL, "serialized mutated JSON");
    CHECK(out != NULL && df_cst_parse_as(out, DF_CST_FMT_JSON, &reparsed, &diags) == 1,
          "mutated JSON has valid commas (no trailing or missing commas) and re-parses cleanly");
    if (reparsed) {
        v = df_cst_get_value(reparsed, "version");
        CHECK(v != NULL && strcmp(v, "0.2.0") == 0, "reparsed version == 0.2.0");
        free(v);
        v = df_cst_get_value(reparsed, "snapmap-plus.format");
        CHECK(v != NULL && strcmp(v, "2") == 0, "reparsed snapmap-plus.format == 2");
        free(v);
        CHECK(df_cst_get_value(reparsed, "snapmap-plus.salt") == NULL, "deleted salt absent");
        df_cst_free(reparsed);
    }
    free(out);
    df_cst_free(doc);
    df_diag_list_free(&diags);
}

static void test_3way_structural_cst_merge(void)
{
    const char *base_decl =
        "{\n"
        "\tinherit = \"ai/monster/wolf\";\n"
        "\tedit = {\n"
        "\t\trenderModel = \"mods/wolf0001/wolf_v1.md6\";\n"
        "\t\tstartingHealth = 200;\n"
        "\t\tobsoleteCookField = \"drop_me\";\n"
        "\t\tauthorRemovedField = \"gone\";\n"
        "\t\trenderParm = {\n"
        "\t\t\tcolor2 = \"1 1 1 1\";\n"
        "\t\t\troughnessScale = 1.0;\n"
        "\t\t}\n"
        "\t}\n"
        "\ttag \"fx_mouth\" {\n"
        "\t\tjoint = \"jaw\";\n"
        "\t\torigin = \"8 0 2\";\n"
        "\t}\n"
        "}\n";

    /* Author/agent hand-edited file on disk: added comments, tuned health, color2, socket origin,
     * added customLootTable, and deleted authorRemovedField. */
    const char *ours_decl =
        "// Hand-tuned Cyber Wolf declaration\n"
        "{\n"
        "\tinherit = \"ai/monster/wolf\";\n"
        "\tedit = {\n"
        "\t\t// Cooked model path (managed by MD6Doc)\n"
        "\t\trenderModel = \"mods/wolf0001/wolf_v1.md6\"; // auto-updated\n"
        "\t\tstartingHealth = 650; // tuned for co-op balance\n"
        "\t\tobsoleteCookField = \"drop_me\";\n"
        "\t\tcustomLootTable = \"loot/ammo_heavy\"; // author-only field\n"
        "\t\trenderParm = {\n"
        "\t\t\t// Author cyan glow override\n"
        "\t\t\tcolor2 = \"0.1 0.8 1.0 1.0\";\n"
        "\t\t\troughnessScale = 1.0;\n"
        "\t\t}\n"
        "\t}\n"
        "\ttag \"fx_mouth\" {\n"
        "\t\tjoint = \"jaw\";\n"
        "\t\torigin = \"14.5 0 4.25\"; // nudged forward in 3D gizmo\n"
        "\t}\n"
        "}\n";

    /* New re-cook from Blender: updated renderModel -> v2, updated roughnessScale -> 0.65,
     * deleted obsoleteCookField, added new anim "howl" block, left health/color2/tag at base defaults. */
    const char *theirs_decl =
        "{\n"
        "\tinherit = \"ai/monster/wolf\";\n"
        "\tedit = {\n"
        "\t\trenderModel = \"mods/wolf0001/wolf_v2.md6\";\n"
        "\t\tstartingHealth = 200;\n"
        "\t\tauthorRemovedField = \"gone\";\n"
        "\t\trenderParm = {\n"
        "\t\t\tcolor2 = \"1 1 1 1\";\n"
        "\t\t\troughnessScale = 0.65;\n"
        "\t\t}\n"
        "\t}\n"
        "\ttag \"fx_mouth\" {\n"
        "\t\tjoint = \"jaw\";\n"
        "\t\torigin = \"8 0 2\";\n"
        "\t}\n"
        "\tanim \"howl\" {\n"
        "\t\tclip = \"animations/wolf/howl.bmd6anim\";\n"
        "\t}\n"
        "}\n";

    df_diag_list_t diags;
    char *merged = NULL;
    int conflicts = -1;
    df_cst_doc_t *mdoc = NULL;
    char *v = NULL;

    df_diag_list_init(&diags);
    CHECK(df_cst_merge_3way(base_decl, theirs_decl, ours_decl, &merged, &conflicts, &diags) == 1 && merged != NULL,
          "clean 3-way structural merge succeeded");
    CHECK(conflicts == 0, "clean disjoint 3-way merge reported 0 conflicts");
    CHECK(diags.warning_count == 0 && diags.error_count == 0, "clean 3-way merge emitted 0 warnings/errors");

    if (merged) {
        CHECK(strstr(merged, "// Hand-tuned Cyber Wolf declaration\n") != NULL, "author header comment preserved");
        CHECK(strstr(merged, "renderModel = \"mods/wolf0001/wolf_v2.md6\"; // auto-updated\n") != NULL,
              "theirs renderModel adopted while keeping ours inline comment");
        CHECK(strstr(merged, "startingHealth = 650; // tuned for co-op balance\n") != NULL,
              "ours startingHealth and inline comment preserved");
        CHECK(strstr(merged, "// Author cyan glow override\n") != NULL, "nested comment preserved");

        CHECK(df_cst_parse(merged, &mdoc, &diags) == 1 && mdoc != NULL, "merged decl parses cleanly");
        if (mdoc) {
            v = df_cst_get_value(mdoc, "edit.renderModel");
            CHECK(v != NULL && strcmp(v, "mods/wolf0001/wolf_v2.md6") == 0, "merged renderModel == v2");
            free(v);

            v = df_cst_get_value(mdoc, "edit.startingHealth");
            CHECK(v != NULL && strcmp(v, "650") == 0, "merged startingHealth == 650 (ours)");
            free(v);

            v = df_cst_get_value(mdoc, "edit.renderParm.color2");
            CHECK(v != NULL && strcmp(v, "0.1 0.8 1.0 1.0") == 0, "merged color2 == ours cyan");
            free(v);

            v = df_cst_get_value(mdoc, "edit.renderParm.roughnessScale");
            CHECK(v != NULL && strcmp(v, "0.65") == 0, "merged roughnessScale == 0.65 (theirs)");
            free(v);

            v = df_cst_get_value(mdoc, "edit.customLootTable");
            CHECK(v != NULL && strcmp(v, "loot/ammo_heavy") == 0, "ours added key preserved");
            free(v);

            CHECK(df_cst_get_value(mdoc, "edit.obsoleteCookField") == NULL, "theirs deleted key removed");
            CHECK(df_cst_get_value(mdoc, "edit.authorRemovedField") == NULL, "ours deleted key stayed removed");

            v = df_cst_get_value(mdoc, "tag[fx_mouth].origin");
            CHECK(v != NULL && strcmp(v, "14.5 0 4.25") == 0, "ours gizmo socket offset preserved");
            free(v);

            v = df_cst_get_value(mdoc, "anim[howl].clip");
            CHECK(v != NULL && strcmp(v, "animations/wolf/howl.bmd6anim") == 0, "theirs added named block inserted");
            free(v);

            df_cst_free(mdoc);
        }
    }
    free(merged);

    /* Conflict case: BOTH ours and theirs modified edit.renderParm.color2 to different values relative to base */
    {
        const char *theirs_conflict =
            "{\n"
            "\tinherit = \"ai/monster/wolf\";\n"
            "\tedit = {\n"
            "\t\trenderModel = \"mods/wolf0001/wolf_v3.md6\";\n"
            "\t\tstartingHealth = 200;\n"
            "\t\trenderParm = {\n"
            "\t\t\tcolor2 = \"0.9 0.0 0.0 1.0\";\n"
            "\t\t\troughnessScale = 1.0;\n"
            "\t\t}\n"
            "\t}\n"
            "\ttag \"fx_mouth\" {\n"
            "\t\tjoint = \"jaw\";\n"
            "\t\torigin = \"8 0 2\";\n"
            "\t}\n"
            "}\n";

        df_diag_list_free(&diags);
        df_diag_list_init(&diags);
        merged = NULL;
        conflicts = 0;

        CHECK(df_cst_merge_3way(base_decl, theirs_conflict, ours_decl, &merged, &conflicts, &diags) == 1 && merged != NULL,
              "conflicting 3-way merge succeeded without clobbering");
        CHECK(conflicts == 1, "conflict count == 1 on same-key divergent modification");
        CHECK(diags.warning_count == 1 && diags.error_count == 0, "emitted 1 DF_SEV_WARNING diagnostic");
        if (diags.count >= 1) {
            CHECK(strcmp(diags.items[0].code, "DF_CST_MERGE_CONFLICT") == 0,
                  "diagnostic code is DF_CST_MERGE_CONFLICT");
            CHECK(strstr(diags.items[0].message, "edit.renderParm.color2") != NULL,
                  "conflict diagnostic names exact dotted key path edit.renderParm.color2");
            CHECK(strstr(diags.items[0].message, "0.1 0.8 1.0 1.0") != NULL &&
                  strstr(diags.items[0].message, "0.9 0.0 0.0 1.0") != NULL,
                  "conflict diagnostic names both ours and theirs values");
        }
        if (merged && df_cst_parse(merged, &mdoc, &diags) == 1 && mdoc) {
            v = df_cst_get_value(mdoc, "edit.renderParm.color2");
            CHECK(v != NULL && strcmp(v, "0.1 0.8 1.0 1.0") == 0, "conflict kept ours value (never clobbered author)");
            free(v);
            v = df_cst_get_value(mdoc, "edit.renderModel");
            CHECK(v != NULL && strcmp(v, "mods/wolf0001/wolf_v3.md6") == 0, "non-conflicting sibling still adopted theirs");
            free(v);
            df_cst_free(mdoc);
        }
        free(merged);
    }

    df_diag_list_free(&diags);
}

static void test_3way_json_merge(void)
{
    const char *base_json =
        "{\n"
        "  \"name\": \"Starter Mod\",\n"
        "  \"version\": \"0.1.0\",\n"
        "  \"ui\": {\n"
        "    \"width\": 1280,\n"
        "    \"height\": 720,\n"
        "    \"tint\": \"#ffffff\"\n"
        "  }\n"
        "}\n";

    const char *ours_json =
        "{\n"
        "  \"name\": \"Custom Visor HUD\",\n"
        "  \"version\": \"0.1.0\",\n"
        "  \"author\": \"ModAuthor\",\n"
        "  \"ui\": {\n"
        "    \"width\": 1280,\n"
        "    \"height\": 720,\n"
        "    \"tint\": \"#00ffcc\"\n"
        "  }\n"
        "}\n";

    const char *theirs_json =
        "{\n"
        "  \"name\": \"Starter Mod\",\n"
        "  \"version\": \"0.2.0\",\n"
        "  \"ui\": {\n"
        "    \"width\": 1920,\n"
        "    \"height\": 720,\n"
        "    \"tint\": \"#ff0000\",\n"
        "    \"visorDepth\": 12.5\n"
        "  }\n"
        "}\n";

    df_diag_list_t diags;
    char *merged = NULL;
    int conflicts = 0;
    df_cst_doc_t *doc = NULL;
    char *v = NULL;

    df_diag_list_init(&diags);
    CHECK(df_cst_merge_3way(base_json, theirs_json, ours_json, &merged, &conflicts, &diags) == 1 && merged != NULL,
          "3-way JSON merge succeeded");
    CHECK(conflicts == 1 && diags.warning_count == 1, "JSON merge detected 1 conflict on ui.tint");
    CHECK(merged != NULL && df_cst_parse_as(merged, DF_CST_FMT_JSON, &doc, &diags) == 1 && doc != NULL,
          "3-way merged JSON is valid RFC-8259 JSON");
    if (doc) {
        v = df_cst_get_value(doc, "name");
        CHECK(v != NULL && strcmp(v, "Custom Visor HUD") == 0, "kept ours name");
        free(v);
        v = df_cst_get_value(doc, "version");
        CHECK(v != NULL && strcmp(v, "0.2.0") == 0, "adopted theirs version");
        free(v);
        v = df_cst_get_value(doc, "author");
        CHECK(v != NULL && strcmp(v, "ModAuthor") == 0, "kept ours added author");
        free(v);
        v = df_cst_get_value(doc, "ui.width");
        CHECK(v != NULL && strcmp(v, "1920") == 0, "adopted theirs ui.width");
        free(v);
        v = df_cst_get_value(doc, "ui.tint");
        CHECK(v != NULL && strcmp(v, "#00ffcc") == 0, "conflict kept ours ui.tint");
        free(v);
        v = df_cst_get_value(doc, "ui.visorDepth");
        CHECK(v != NULL && strcmp(v, "12.5") == 0, "inserted theirs added ui.visorDepth");
        free(v);
        df_cst_free(doc);
    }
    free(merged);
    df_diag_list_free(&diags);
}

int main(void)
{
    test_lossless_decl_roundtrip_and_patch();
    test_lossless_json_roundtrip_and_commas();
    test_3way_structural_cst_merge();
    test_3way_json_merge();

    printf("core_cst_merge_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
