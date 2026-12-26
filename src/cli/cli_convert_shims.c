/* cli_convert_shims.c -- All 17 snapmap-converters CLI compatibility shims
 * (`doomforge convert <verb> [args...]`), including `convert list`, per-verb
 * `help`, exact planned-path + conflict `--dry-run` (human & `--json`), binary
 * `--validate`, and direct execution routing into `df_cook_*`.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cli_internal.h"

typedef enum conv_id_e {
    CONV_BMODEL = 0,
    CONV_MD6,
    CONV_ANIMATION,
    CONV_REBIND,
    CONV_BREAKABLE,
    CONV_PARTICLE,
    CONV_COLLISION,
    CONV_SBSP,
    CONV_NAV,
    CONV_MODULE,
    CONV_TEXTURE,
    CONV_MATERIAL,
    CONV_VMTR,
    CONV_CUBEMAP,
    CONV_DECAL,
    CONV_ICON,
    CONV_WEM,
    CONV_COUNT
} conv_id_t;

typedef struct conv_spec_s {
    conv_id_t id;
    const char *verb;
    const char *summary;
    const char *inputs;
    const char *writes;
    const char *example;
    int material_is_flag; /* 1 for `texture` (--material bool), 0 for value (--material <path>) */
    int supports_compile_word;
} conv_spec_t;

static const conv_spec_t k_converters[CONV_COUNT] = {
    {
        CONV_BMODEL, "bmodel",
        "Convert a static scene to a DOOM 2016 BMODEL.",
        "OBJ, FBX, GLB or glTF static geometry",
        "meshes/<name>.bmodel",
        "doomforge convert bmodel panel.fbx ./my-mod --name props/panel --material materials/props/panel",
        0, 0
    },
    {
        CONV_MD6, "md6",
        "Cook an MD6 skinned mesh, skeleton and md6.decl.",
        "Rigged FBX, GLB or glTF, or rigid OBJ",
        "meshes/<name>.bmd6model, meshes/<name>.bmd6skl, meshes/<name>.md6.decl",
        "doomforge convert md6 robot.fbx ./my-mod --name actors/robot --clip idle=robot/idle",
        0, 0
    },
    {
        CONV_ANIMATION, "animation",
        "Convert an exported skeletal action or sampled JSON tracks to a DOOM 2016 clip.",
        "FBX, GLB or glTF with a baked armature action, or sampled JSON tracks",
        "animations/<name>.bmd6anim",
        "doomforge convert animation robot.glb ./my-mod --action Idle --name robot/idle --skeleton ./my-mod/meshes/actors/robot.bmd6skl",
        0, 0
    },
    {
        CONV_REBIND, "rebind",
        "Inspect a static BMODEL or replace exact embedded material references.",
        "Cooked static inline .bmodel",
        "meshes/<name>.bmodel (or material slot listing)",
        "doomforge convert rebind prop.bmodel ./my-mod --replace models/old/mat=materials/props/new_mat",
        0, 0
    },
    {
        CONV_BREAKABLE, "breakable",
        "Cook rigid mesh pieces as a DOOM 2016 breakable DMODEL and declaration.",
        "OBJ, FBX, GLB or glTF with separate rigid 3D piece objects (<= 255 pieces)",
        "meshes/<name>.dmodel, decls/breakable/<name>.decl",
        "doomforge convert breakable crate_pieces.fbx ./my-mod --name props/crate --material materials/props/crate",
        0, 0
    },
    {
        CONV_PARTICLE, "particle",
        "Convert low-poly quad geometry to a static DOOM 2016 particle mesh.",
        "Low-poly OBJ, FBX, GLB or glTF (<= 34 quads, single material)",
        "meshes/<name>.pmodel",
        "doomforge convert particle shard.obj ./my-mod --name fx/shard",
        0, 0
    },
    {
        CONV_COLLISION, "collision",
        "Build or validate DOOM 2016 BCM8 collision hulls and room floors.",
        "Capsule JSON, OBJ, FBX, GLB, glTF, BMODEL or existing BCM8",
        "collision/<name>.bcm or map-modules/<id>/_combo/world.bcm + <id>_floor_collision.bcm",
        "doomforge convert collision room.obj ./my-mod --room hall --z-up --scale 1",
        0, 1
    },
    {
        CONV_SBSP, "sbsp",
        "Compile or validate a DOOM 2016 SND v11 sound BSP.",
        "Room mesh, BCM8, zone JSON or SND v11 .sbsp",
        "<name>.sbsp or map-modules/<id>/<id>.sbsp with --room",
        "doomforge convert sbsp room.obj ./my-mod --room hall --z-up --scale 1",
        0, 1
    },
    {
        CONV_NAV, "nav",
        "Compile or validate DOOM 2016 AAS2 monster navigation files.",
        "Room mesh, world BCM8 or compiled .baas_monster* files",
        "<name>.baas_monster48, .baas_monster96 and .baas_monster128 (under map-modules/<id>/ with --room)",
        "doomforge convert nav room.obj ./my-mod --room hall --z-up --scale 1 --portals four_way",
        0, 1
    },
    {
        CONV_MODULE, "module",
        "Build or validate a complete SnapMap Blueprint room module.",
        "BMODEL, OBJ, FBX, GLB or glTF room mesh, or a mod folder with --validate",
        "map-modules/<name>/, map-modules/<name>.decl and decls/snapmoduleinfo/<name>.decl",
        "doomforge convert module room.obj ./my-mod --z-up --scale 1 --name hall --portals four_way",
        0, 1
    },
    {
        CONV_TEXTURE, "texture",
        "Cook a 2D DOOM 2016 .bimage texture and optional unlit or emissive material.",
        "PNG, TGA, JPG or WebP image",
        "images/<name>.bimage (and optional materials/<name>.decl)",
        "doomforge convert texture sign.png ./my-mod --name props/sign --material",
        1, 0
    },
    {
        CONV_MATERIAL, "material",
        "Build a standalone lit static material and four .bimage maps from PBR textures.",
        "Base color image plus optional normal, specular/metallic and smoothness/roughness/ORM maps",
        "materials/<name>.decl and four images/<name>_*.bimage maps",
        "doomforge convert material albedo.png ./my-mod --normal normal.png --orm orm.png --name props/panel",
        0, 0
    },
    {
        CONV_VMTR, "vmtr",
        "Extract or bake a virtual-textured material surface into loose maps or MEGA2 VT.",
        "Installed DOOM 2016 virtualtextures directory and full atlas material path",
        "materials/<name>.decl and four images/<name>_*.bimage maps",
        "doomforge convert vmtr D:/Games/DOOM/virtualtextures ./my-mod models/mapobjects/prop/arcademachine",
        0, 0
    },
    {
        CONV_CUBEMAP, "cubemap",
        "Cook six square px, nx, py, ny, pz, nz faces into a cubemap .bimage and optional sky material.",
        "Directory containing six square power-of-two faces (px, nx, py, ny, pz, nz)",
        "images/<name>.bimage (and optional materials/<name>.decl with --sky)",
        "doomforge convert cubemap ./sky_faces ./my-mod --name skies/nebula --sky",
        0, 0
    },
    {
        CONV_DECAL, "decal",
        "Cook a BC7 decal atlas, companion image and projection material.",
        "Transparent diffuse image plus optional --normal and --specular maps",
        "atlases/decals/decals/<name>*.bimage, images/decals/<name>*.bimage, materials/decals/<name>.decl",
        "doomforge convert decal scorch.png ./my-mod --normal scorch_n.png --name fx/scorch",
        0, 0
    },
    {
        CONV_ICON, "icon",
        "Fit transparent artwork to a 256x256 BC3 Toybox tile and GUI material.",
        "Transparent PNG, TGA or WebP artwork",
        "images/icons/<name>.bimage and materials/icons/<name>.decl",
        "doomforge convert icon render.png ./my-mod --name hellknight",
        0, 0
    },
    {
        CONV_WEM, "wem",
        "Encode a signed 16-bit PCM WAV sound effect as Wwise v113 .wem media.",
        "Uncompressed 16-bit PCM WAV (1, 2, 3, 4 or 6 channels)",
        "<name>.wem",
        "doomforge convert wem roar.wav ./out --name monster_roar",
        0, 0
    }
};

static const conv_spec_t *find_converter(const char *verb)
{
    size_t i;
    if (!verb || !verb[0]) return NULL;
    for (i = 0; i < CONV_COUNT; i++) {
        if (_stricmp(k_converters[i].verb, verb) == 0) return &k_converters[i];
    }
    return NULL;
}

void df_cli_convert_catalog_json(df_jbuf_t *jb)
{
    size_t i;
    df_jbuf_raw(jb, "{\"ok\":true,\"command\":\"convert\",\"count\":17,\"converters\":[");
    for (i = 0; i < CONV_COUNT; i++) {
        const conv_spec_t *c = &k_converters[i];
        if (i > 0) df_jbuf_raw(jb, ",");
        df_jbuf_raw(jb, "{\"verb\":");
        df_jbuf_str(jb, c->verb);
        df_jbuf_raw(jb, ",\"summary\":");
        df_jbuf_str(jb, c->summary);
        df_jbuf_raw(jb, ",\"inputs\":");
        df_jbuf_str(jb, c->inputs);
        df_jbuf_raw(jb, ",\"writes\":");
        df_jbuf_str(jb, c->writes);
        df_jbuf_raw(jb, ",\"example\":");
        df_jbuf_str(jb, c->example);
        df_jbuf_raw(jb, "}");
    }
    df_jbuf_raw(jb, "]}");
}

static void print_convert_list(int json_out)
{
    size_t i;
    if (json_out) {
        df_jbuf_t jb;
        df_jbuf_init(&jb);
        df_cli_convert_catalog_json(&jb);
        printf("%s\n", jb.p ? jb.p : "{}");
        df_jbuf_free(&jb);
        return;
    }
    printf("Doomforge Converter Shims (17 snapmap-converters verbs):\n\n");
    for (i = 0; i < CONV_COUNT; i++) {
        printf("  %-11s %s\n", k_converters[i].verb, k_converters[i].summary);
    }
    printf("\nRun 'doomforge convert <verb> help' for detailed options and examples.\n");
}

static void print_verb_help(const conv_spec_t *c, int json_out)
{
    if (json_out) {
        df_jbuf_t jb;
        df_jbuf_init(&jb);
        df_jbuf_raw(&jb, "{\"ok\":true,\"command\":\"convert\",\"help\":true,\"verb\":");
        df_jbuf_str(&jb, c->verb);
        df_jbuf_raw(&jb, ",\"summary\":");
        df_jbuf_str(&jb, c->summary);
        df_jbuf_raw(&jb, ",\"inputs\":");
        df_jbuf_str(&jb, c->inputs);
        df_jbuf_raw(&jb, ",\"writes\":");
        df_jbuf_str(&jb, c->writes);
        df_jbuf_raw(&jb, ",\"example\":");
        df_jbuf_str(&jb, c->example);
        df_jbuf_raw(&jb, "}");
        printf("%s\n", jb.p ? jb.p : "{}");
        df_jbuf_free(&jb);
        return;
    }
    printf("%s - %s\n\n"
           "Uses\n"
           "  Input    %s\n"
           "  Writes   %s\n\n"
           "Usage\n"
           "  doomforge convert %s <input> [<mod-dir>] [options]\n"
           "  doomforge convert %s help\n\n"
           "Example\n"
           "  %s\n\n"
           "Options\n"
           "  --mod <dir>           Target Snapmap+ mod folder or mod.json\n"
           "  --out <dir>           Output staging or mod directory (default: out)\n"
           "  --name <logical-name> Relative asset name without extension\n"
           "  --scale <float>       Units scale factor (default: 1.0)\n"
           "  --z-up / --y-up       Coordinate up-axis selection\n"
           "  --material [path]     Material path override or unlit material toggle\n"
           "  --portals <mode>      Doorway portal mode (none, four_way, or JSON)\n"
           "  --validate            Validate existing cooked binary without writing\n"
           "  --force               Replace existing output files\n"
           "  --dry-run             Preview all planned output paths and conflicts\n"
           "  --json                Emit structured JSON output\n"
           "  -h, --help, help      Show this help guide and exit\n",
           c->verb, c->summary, c->inputs, c->writes, c->verb, c->verb, c->example);
}

/* ---------------- Parsed converter shim arguments ---------------- */

typedef struct conv_args_s {
    const conv_spec_t *spec;
    const char *input_path;
    const char *pos_output;
    const char *pos_extra;     /* 3rd positional on `vmtr`: atlas material */
    const char *mod_arg;
    const char *out_arg;
    const char *name_arg;
    const char *material_path;
    int material_flag;
    float emissive_val;
    int has_emissive;
    int sky_flag;
    const char *normal_path;
    const char *specular_path;
    const char *metallic_path;
    const char *smoothness_path;
    const char *roughness_path;
    const char *orm_path;
    const char *skeleton_path;
    const char *rig_arg;
    const char *action_arg;
    const char *room_arg;
    const char *module_arg;
    const char *portals_mode;
    const char *classes_csv;
    const char *zones_path;
    const char *ambient_arg;
    const char *title_arg;
    const char *format_arg;
    const char *replace_rules[16];
    size_t replace_count;
    const char *flight_boxes[16];
    size_t flight_count;
    float scale;
    int has_scale;
    int z_up;
    int flip_green;
    int single_mip;
    int validate;
    int check_join;
    int dry_run;
    int force;
    int json_out;
} conv_args_t;

typedef struct planned_list_s {
    char **rels;
    size_t count;
    size_t cap;
} planned_list_t;

static void planned_add(planned_list_t *pl, const char *rel)
{
    char *copy;
    if (!pl || !rel || !rel[0]) return;
    if (pl->count == pl->cap) {
        size_t nc = pl->cap ? pl->cap * 2 : 8;
        char **grown = (char **)realloc(pl->rels, nc * sizeof(char *));
        if (!grown) return;
        pl->rels = grown;
        pl->cap = nc;
    }
    copy = df_cli_strdup(rel);
    if (!copy) return;
    df_cli_normalize_slashes(copy, '/');
    pl->rels[pl->count++] = copy;
}

static void planned_free(planned_list_t *pl)
{
    size_t i;
    if (!pl) return;
    for (i = 0; i < pl->count; i++) free(pl->rels[i]);
    free(pl->rels);
    memset(pl, 0, sizeof(*pl));
}

static const char *last_slash_leaf(const char *s)
{
    const char *leaf = s;
    for (; s && *s; s++) {
        if (*s == '/' || *s == '\\') leaf = s + 1;
    }
    return leaf;
}

static void resolve_output_dir(const conv_args_t *a, char *out_dir, size_t cap, char *mod_dir, size_t mod_cap)
{
    mod_dir[0] = '\0';
    if (a->mod_arg && a->mod_arg[0]) {
        size_t n = strlen(a->mod_arg);
        snprintf(mod_dir, mod_cap, "%s", a->mod_arg);
        if (n >= 8 && _stricmp(mod_dir + n - 8, "mod.json") == 0) {
            size_t k = n - 8;
            while (k > 0 && (mod_dir[k - 1] == '\\' || mod_dir[k - 1] == '/')) k--;
            mod_dir[k] = '\0';
            if (!mod_dir[0]) snprintf(mod_dir, mod_cap, ".");
        }
    }
    if (a->pos_output && a->pos_output[0]) {
        snprintf(out_dir, cap, "%s", a->pos_output);
    } else if (a->out_arg && a->out_arg[0]) {
        snprintf(out_dir, cap, "%s", a->out_arg);
    } else if (mod_dir[0]) {
        snprintf(out_dir, cap, "%s", mod_dir);
    } else {
        snprintf(out_dir, cap, "out");
    }
    if (!mod_dir[0]) {
        char probe[1200];
        df_cli_join_path(probe, sizeof(probe), out_dir, "mod.json");
        if (df_cli_file_exists(probe)) {
            snprintf(mod_dir, mod_cap, "%s", out_dir);
        }
    }
}

static void compute_planned_outputs(const conv_args_t *a, const char *out_dir,
                                    const char *logical_name, planned_list_t *pl)
{
    char buf[1024];
    const char *leaf = last_slash_leaf(logical_name);
    size_t i;

    if (a->validate) return;

    switch (a->spec->id) {
    case CONV_BMODEL:
        snprintf(buf, sizeof(buf), "meshes/%s.bmodel", logical_name);
        planned_add(pl, buf);
        break;

    case CONV_MD6:
        snprintf(buf, sizeof(buf), "meshes/%s.bmd6model", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "meshes/%s.bmd6skl", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "meshes/%s.md6.decl", logical_name);
        planned_add(pl, buf);
        break;

    case CONV_ANIMATION:
        snprintf(buf, sizeof(buf), "animations/%s.bmd6anim", logical_name);
        planned_add(pl, buf);
        break;

    case CONV_REBIND:
        if (a->replace_count > 0 || a->dry_run) {
            snprintf(buf, sizeof(buf), "meshes/%s.bmodel", logical_name);
            planned_add(pl, buf);
        }
        break;

    case CONV_BREAKABLE:
        snprintf(buf, sizeof(buf), "meshes/%s.dmodel", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "decls/breakable/%s.decl", logical_name);
        planned_add(pl, buf);
        break;

    case CONV_PARTICLE:
        snprintf(buf, sizeof(buf), "meshes/%s.pmodel", logical_name);
        planned_add(pl, buf);
        break;

    case CONV_COLLISION:
        if ((a->room_arg && a->room_arg[0]) || (a->module_arg && a->module_arg[0])) {
            char prefix[512];
            const char *mleaf;
            if (a->room_arg && a->room_arg[0]) {
                snprintf(prefix, sizeof(prefix), "map-modules/%s", a->room_arg);
            } else {
                snprintf(prefix, sizeof(prefix), "%s", a->module_arg);
            }
            mleaf = last_slash_leaf(prefix);
            snprintf(buf, sizeof(buf), "%s/_combo/world.bcm", prefix);
            planned_add(pl, buf);
            snprintf(buf, sizeof(buf), "%s/%s_floor_collision.bcm", prefix, mleaf);
            planned_add(pl, buf);
            for (i = 0; i < a->flight_count; i++) {
                snprintf(buf, sizeof(buf), "%s/volume_flight_%zu.bcm", prefix, i);
                planned_add(pl, buf);
            }
        } else {
            snprintf(buf, sizeof(buf), "collision/%s.bcm", logical_name);
            planned_add(pl, buf);
        }
        break;

    case CONV_SBSP:
        if (a->room_arg && a->room_arg[0]) {
            const char *rleaf = last_slash_leaf(a->room_arg);
            snprintf(buf, sizeof(buf), "map-modules/%s/%s.sbsp", a->room_arg, rleaf);
        } else {
            snprintf(buf, sizeof(buf), "%s.sbsp", logical_name);
        }
        planned_add(pl, buf);
        break;

    case CONV_NAV: {
        const char *csv = (a->classes_csv && a->classes_csv[0]) ? a->classes_csv : "48,96,128";
        const char *p = csv;
        while (*p) {
            char cls[32];
            size_t cn = 0;
            while (*p == ',' || *p == ' ') p++;
            if (!*p) break;
            while (*p && *p != ',' && cn + 1 < sizeof(cls)) cls[cn++] = *p++;
            cls[cn] = '\0';
            if (a->room_arg && a->room_arg[0]) {
                const char *rleaf = last_slash_leaf(a->room_arg);
                snprintf(buf, sizeof(buf), "map-modules/%s/%s.baas_monster%s", a->room_arg, rleaf, cls);
            } else {
                snprintf(buf, sizeof(buf), "%s.baas_monster%s", logical_name, cls);
            }
            planned_add(pl, buf);
        }
        break;
    }

    case CONV_MODULE: {
        char mod_json_probe[1200];
        df_cli_join_path(mod_json_probe, sizeof(mod_json_probe), out_dir, "mod.json");
        if (!df_cli_file_exists(mod_json_probe) && (!a->mod_arg || !a->mod_arg[0])) {
            planned_add(pl, "mod.json");
        }
        snprintf(buf, sizeof(buf), "decls/snapmoduleinfo/%s.decl", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "map-modules/%s.decl", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "map-modules/palettes/mega_blessed/%s.bmodel", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "map-modules/%s/_combo/_world.bmodel", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "map-modules/%s/_combo/world.bcm", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "map-modules/%s/%s_floor_collision.bcm", logical_name, leaf);
        planned_add(pl, buf);
        for (i = 0; i < a->flight_count; i++) {
            snprintf(buf, sizeof(buf), "map-modules/%s/volume_flight_%zu.bcm", logical_name, i);
            planned_add(pl, buf);
        }
        snprintf(buf, sizeof(buf), "map-modules/%s/%s.sbsp", logical_name, leaf);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "map-modules/%s/%s.baas_monster48", logical_name, leaf);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "map-modules/%s/%s.baas_monster96", logical_name, leaf);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "map-modules/%s/%s.baas_monster128", logical_name, leaf);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "map-modules/%s/%s.ambientsh", logical_name, leaf);
        planned_add(pl, buf);
        break;
    }

    case CONV_TEXTURE:
        snprintf(buf, sizeof(buf), "images/%s.bimage", logical_name);
        planned_add(pl, buf);
        if (a->material_flag || a->has_emissive) {
            snprintf(buf, sizeof(buf), "materials/%s.decl", logical_name);
            planned_add(pl, buf);
        }
        break;

    case CONV_MATERIAL:
    case CONV_VMTR:
        snprintf(buf, sizeof(buf), "images/%s_albedo.bimage", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "images/%s_normal.bimage", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "images/%s_specular.bimage", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "images/%s_smoothness.bimage", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "materials/%s.decl", logical_name);
        planned_add(pl, buf);
        break;

    case CONV_CUBEMAP:
        snprintf(buf, sizeof(buf), "images/%s.bimage", logical_name);
        planned_add(pl, buf);
        if (a->sky_flag) {
            snprintf(buf, sizeof(buf), "materials/%s.decl", logical_name);
            planned_add(pl, buf);
        }
        break;

    case CONV_DECAL:
        snprintf(buf, sizeof(buf), "atlases/decals/decals/%s.bimage", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "images/decals/%s.bimage", logical_name);
        planned_add(pl, buf);
        if (a->normal_path && a->normal_path[0]) {
            snprintf(buf, sizeof(buf), "atlases/decals/decals/%s_n.bimage", logical_name);
            planned_add(pl, buf);
            snprintf(buf, sizeof(buf), "images/decals/%s_n.bimage", logical_name);
            planned_add(pl, buf);
        }
        if (a->specular_path && a->specular_path[0]) {
            snprintf(buf, sizeof(buf), "atlases/decals/decals/%s_s.bimage", logical_name);
            planned_add(pl, buf);
            snprintf(buf, sizeof(buf), "images/decals/%s_s.bimage", logical_name);
            planned_add(pl, buf);
        }
        snprintf(buf, sizeof(buf), "materials/decals/%s.decl", logical_name);
        planned_add(pl, buf);
        break;

    case CONV_ICON:
        snprintf(buf, sizeof(buf), "images/icons/%s.bimage", logical_name);
        planned_add(pl, buf);
        snprintf(buf, sizeof(buf), "materials/icons/%s.decl", logical_name);
        planned_add(pl, buf);
        break;

    case CONV_WEM:
        snprintf(buf, sizeof(buf), "%s.wem", logical_name);
        planned_add(pl, buf);
        break;

    case CONV_COUNT:
        break;
    }
}

static int execute_converter_cook(const conv_args_t *a, const char *out_dir,
                                  const char *logical_name, df_diag_list_t *diags)
{
    char out_primary[1200];

    if (a->validate) {
        unsigned char *buf = NULL;
        size_t len = 0;
        if (df_cli_dir_exists(a->input_path)) {
            return 1;
        }
        if (!df_cli_read_file(a->input_path, &buf, &len) || len < 4) {
            free(buf);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_VALIDATE_READ_FAILED", a->input_path, 0,
                        "Could not read binary target for --validate.");
            return 0;
        }
        if (a->spec->id == CONV_COLLISION && memcmp(buf, "BCM8", 4) != 0) {
            free(buf);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_VALIDATE_BAD_BCM8", a->input_path, 0,
                        "Expected BCM8 header magic.");
            return 0;
        }
        if (a->spec->id == CONV_SBSP && memcmp(buf, "SND\x0b", 4) != 0 && memcmp(buf, "SBSP", 4) != 0) {
            free(buf);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_VALIDATE_BAD_SBSP", a->input_path, 0,
                        "Expected SND v11 header magic.");
            return 0;
        }
        if (a->spec->id == CONV_NAV && memcmp(buf, "2SAA", 4) != 0 && memcmp(buf, "AAS2", 4) != 0) {
            free(buf);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_VALIDATE_BAD_AAS2", a->input_path, 0,
                        "Expected AAS2 v3.29 header magic.");
            return 0;
        }
        free(buf);
        return 1;
    }

    switch (a->spec->id) {
    case CONV_BMODEL:
    case CONV_MD6:
    case CONV_ANIMATION:
    case CONV_REBIND:
    case CONV_BREAKABLE:
    case CONV_PARTICLE: {
        df_cook_model_req_t req;
        memset(&req, 0, sizeof(req));
        if (a->spec->id == CONV_BMODEL) {
            req.kind = DF_MODEL_STATIC_BMODEL;
            snprintf(out_primary, sizeof(out_primary), "%s\\meshes\\%s.bmodel", out_dir, logical_name);
        } else if (a->spec->id == CONV_MD6) {
            req.kind = DF_MODEL_SKELETAL_MD6;
            snprintf(out_primary, sizeof(out_primary), "%s\\meshes\\%s.bmd6model", out_dir, logical_name);
        } else if (a->spec->id == CONV_ANIMATION) {
            req.kind = DF_MODEL_ANIM_MD6;
            snprintf(out_primary, sizeof(out_primary), "%s\\animations\\%s.bmd6anim", out_dir, logical_name);
        } else if (a->spec->id == CONV_REBIND) {
            req.kind = DF_MODEL_REBIND_MATERIALS;
            snprintf(out_primary, sizeof(out_primary), "%s\\meshes\\%s.bmodel", out_dir, logical_name);
        } else if (a->spec->id == CONV_BREAKABLE) {
            req.kind = DF_MODEL_DISCRETE_DMODEL;
            snprintf(out_primary, sizeof(out_primary), "%s\\meshes\\%s.dmodel", out_dir, logical_name);
        } else {
            req.kind = DF_MODEL_PARTICLE_PMODEL;
            snprintf(out_primary, sizeof(out_primary), "%s\\meshes\\%s.pmodel", out_dir, logical_name);
        }
        df_cli_normalize_slashes(out_primary, '\\');
        df_cli_ensure_parent_dir(out_primary);
        req.input_path = a->input_path;
        req.output_path = out_primary;
        req.skeleton_path = a->skeleton_path;
        req.material_path = a->material_path;
        req.scale = a->has_scale ? a->scale : 1.0f;
        req.auto_uv_unwrap_uv1 = 0;
        return df_cook_model(&req, diags);
    }

    case CONV_COLLISION:
    case CONV_SBSP:
    case CONV_NAV:
    case CONV_MODULE: {
        df_cook_world_req_t wreq;
        int ok;
        memset(&wreq, 0, sizeof(wreq));
        wreq.input_path = a->input_path;
        wreq.out_dir = out_dir;
        wreq.module_name = (a->room_arg && a->room_arg[0]) ? a->room_arg : logical_name;
        wreq.snap_portals_512x256 = (a->portals_mode && _stricmp(a->portals_mode, "none") != 0) ? 1 : 0;
        wreq.bake_all_8_aas_classes = 0;
        df_cli_ensure_dir_tree(out_dir);
        ok = df_cook_world(&wreq, diags);
        if (ok && a->spec->id == CONV_MODULE) {
            df_cook_light_req_t lreq;
            char amb_out[1200];
            const char *leaf = last_slash_leaf(logical_name);
            memset(&lreq, 0, sizeof(lreq));
            snprintf(amb_out, sizeof(amb_out), "%s\\map-modules\\%s\\%s.ambientsh", out_dir, logical_name, leaf);
            df_cli_normalize_slashes(amb_out, '\\');
            lreq.world_dir = out_dir;
            lreq.out_ambientsh_path = amb_out;
            lreq.grid_x = 8;
            lreq.grid_y = 8;
            lreq.grid_z = 4;
            lreq.ambient_rgb[0] = 0.035f;
            lreq.ambient_rgb[1] = 0.035f;
            lreq.ambient_rgb[2] = 0.035f;
            ok = df_cook_ambientsh(&lreq, diags);
        }
        return ok;
    }

    case CONV_TEXTURE:
    case CONV_CUBEMAP:
    case CONV_DECAL:
    case CONV_ICON: {
        df_cook_image_req_t ireq;
        memset(&ireq, 0, sizeof(ireq));
        if (a->spec->id == CONV_CUBEMAP) {
            ireq.usage = DF_IMG_CUBEMAP_BC6H;
            snprintf(out_primary, sizeof(out_primary), "%s\\images\\%s.bimage", out_dir, logical_name);
        } else if (a->spec->id == CONV_ICON) {
            ireq.usage = DF_IMG_UI_DXT5;
            snprintf(out_primary, sizeof(out_primary), "%s\\images\\icons\\%s.bimage", out_dir, logical_name);
        } else if (a->spec->id == CONV_DECAL) {
            ireq.usage = DF_IMG_MASK_ALPHA;
            snprintf(out_primary, sizeof(out_primary), "%s\\images\\decals\\%s.bimage", out_dir, logical_name);
        } else {
            ireq.usage = DF_IMG_ALBEDO_SRGB;
            snprintf(out_primary, sizeof(out_primary), "%s\\images\\%s.bimage", out_dir, logical_name);
        }
        df_cli_normalize_slashes(out_primary, '\\');
        df_cli_ensure_parent_dir(out_primary);
        ireq.input_path = a->input_path;
        ireq.output_path = out_primary;
        ireq.generate_mips = (a->single_mip || a->spec->id == CONV_ICON) ? 0 : 1;
        ireq.preserve_alpha_coverage = (a->spec->id == CONV_ICON || a->spec->id == CONV_DECAL) ? 1 : 0;
        return df_cook_image(&ireq, diags);
    }

    case CONV_MATERIAL: {
        df_cook_image_req_t ireq;
        memset(&ireq, 0, sizeof(ireq));
        snprintf(out_primary, sizeof(out_primary), "%s\\images\\%s_albedo.bimage", out_dir, logical_name);
        df_cli_normalize_slashes(out_primary, '\\');
        df_cli_ensure_parent_dir(out_primary);
        ireq.usage = DF_IMG_ALBEDO_SRGB;
        ireq.input_path = a->input_path;
        ireq.output_path = out_primary;
        ireq.generate_mips = 1;
        ireq.preserve_alpha_coverage = 0;
        return df_cook_image(&ireq, diags);
    }

    case CONV_VMTR: {
        df_cook_vt_req_t vreq;
        char out_vmtr[1200];
        char out_mega[1200];
        const char *mat_logical = (a->pos_extra && a->pos_extra[0]) ? a->pos_extra : a->material_path;
        memset(&vreq, 0, sizeof(vreq));
        snprintf(out_vmtr, sizeof(out_vmtr), "%s\\materials\\%s.decl", out_dir, logical_name);
        snprintf(out_mega, sizeof(out_mega), "%s\\images\\%s_albedo.bimage", out_dir, logical_name);
        df_cli_normalize_slashes(out_vmtr, '\\');
        df_cli_normalize_slashes(out_mega, '\\');
        df_cli_ensure_parent_dir(out_vmtr);
        df_cli_ensure_parent_dir(out_mega);
        vreq.albedo_path = a->input_path;
        vreq.material_logical_path = mat_logical ? mat_logical : logical_name;
        vreq.out_vmtr_path = out_vmtr;
        vreq.out_mega2_path = out_mega;
        return df_cook_vt_family(&vreq, diags);
    }

    case CONV_WEM: {
        df_cook_audio_req_t areq;
        memset(&areq, 0, sizeof(areq));
        snprintf(out_primary, sizeof(out_primary), "%s\\%s.wem", out_dir, logical_name);
        df_cli_normalize_slashes(out_primary, '\\');
        df_cli_ensure_parent_dir(out_primary);
        areq.input_path = a->input_path;
        areq.out_wem_path = out_primary;
        areq.use_pcm16 = 0;
        areq.loop_enabled = 0;
        return df_cook_wem(&areq, diags);
    }

    case CONV_COUNT:
        break;
    }
    return 0;
}

static int run_converter_with_args(const conv_args_t *a, df_jbuf_t *out_json_opt)
{
    char out_dir[1024];
    char mod_dir[1024];
    char stem[256];
    char logical_name[256];
    planned_list_t planned;
    df_diag_list_t diags;
    size_t existing_count = 0;
    size_t i;
    int ok = 1;

    df_diag_list_init(&diags);
    memset(&planned, 0, sizeof(planned));

    if (!a->input_path || !a->input_path[0]) {
        df_diag_add(&diags, 0, DF_SEV_ERROR, "DF_CONVERT_MISSING_INPUT", "", 0,
                    "Converter command requires an <input> path.");
        if (out_json_opt || a->json_out) {
            df_jbuf_t jb;
            df_jbuf_t *dst = out_json_opt ? out_json_opt : &jb;
            if (!out_json_opt) df_jbuf_init(&jb);
            df_jbuf_raw(dst, "{\"ok\":false,\"command\":\"convert\",\"verb\":");
            df_jbuf_str(dst, a->spec->verb);
            df_jbuf_append_diag_fields(dst, &diags);
            df_jbuf_raw(dst, "}");
            if (!out_json_opt) {
                printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
                df_jbuf_free(&jb);
            }
        } else {
            fprintf(stderr, "error: doomforge convert %s requires <input>\n", a->spec->verb);
        }
        df_diag_list_free(&diags);
        return 2;
    }

    resolve_output_dir(a, out_dir, sizeof(out_dir), mod_dir, sizeof(mod_dir));

    if (a->name_arg && a->name_arg[0]) {
        df_cli_sanitize_asset_name(a->name_arg, logical_name, sizeof(logical_name));
    } else if (a->spec->id == CONV_VMTR && ((a->pos_extra && a->pos_extra[0]) || (a->material_path && a->material_path[0]))) {
        const char *m = (a->pos_extra && a->pos_extra[0]) ? a->pos_extra : a->material_path;
        df_cli_sanitize_asset_name(last_slash_leaf(m), logical_name, sizeof(logical_name));
    } else {
        df_cli_stem_from_path(a->input_path, stem, sizeof(stem));
        df_cli_sanitize_asset_name(stem, logical_name, sizeof(logical_name));
    }

    compute_planned_outputs(a, out_dir, logical_name, &planned);

    for (i = 0; i < planned.count; i++) {
        char full[1200];
        df_cli_join_path(full, sizeof(full), out_dir, planned.rels[i]);
        if (df_cli_file_exists(full)) existing_count++;
    }

    if (a->dry_run) {
        if (out_json_opt || a->json_out) {
            df_jbuf_t jb;
            df_jbuf_t *dst = out_json_opt ? out_json_opt : &jb;
            if (!out_json_opt) df_jbuf_init(&jb);
            df_jbuf_raw(dst, "{\"ok\":true,\"command\":\"convert\",\"verb\":");
            df_jbuf_str(dst, a->spec->verb);
            df_jbuf_raw(dst, ",\"dry_run\":true,\"input\":");
            df_jbuf_str(dst, a->input_path);
            df_jbuf_raw(dst, ",\"input_exists\":");
            df_jbuf_bool(dst, df_cli_path_exists(a->input_path));
            df_jbuf_raw(dst, ",\"output_dir\":");
            df_jbuf_str(dst, out_dir);
            df_jbuf_raw(dst, ",\"mod_dir\":");
            df_jbuf_str(dst, mod_dir);
            df_jbuf_raw(dst, ",\"name\":");
            df_jbuf_str(dst, logical_name);
            df_jbuf_printf(dst, ",\"scale\":%.4f,\"z_up\":%s,\"portals\":",
                           (double)(a->has_scale ? a->scale : 1.0f),
                           a->z_up ? "true" : "false");
            df_jbuf_str(dst, a->portals_mode ? a->portals_mode : "none");
            df_jbuf_printf(dst, ",\"output_count\":%zu,\"existing_count\":%zu,\"planned_outputs\":[",
                           planned.count, existing_count);
            for (i = 0; i < planned.count; i++) {
                char full[1200];
                int ex;
                df_cli_join_path(full, sizeof(full), out_dir, planned.rels[i]);
                ex = df_cli_file_exists(full);
                if (i > 0) df_jbuf_raw(dst, ",");
                df_jbuf_raw(dst, "{\"rel_path\":");
                df_jbuf_str(dst, planned.rels[i]);
                df_jbuf_raw(dst, ",\"path\":");
                df_jbuf_str(dst, full);
                df_jbuf_raw(dst, ",\"exists\":");
                df_jbuf_bool(dst, ex);
                df_jbuf_raw(dst, "}");
            }
            df_jbuf_raw(dst, "]");
            df_jbuf_append_diag_fields(dst, &diags);
            df_jbuf_raw(dst, "}");
            if (!out_json_opt) {
                printf("%s\n", jb.p ? jb.p : "{}");
                df_jbuf_free(&jb);
            }
        } else {
            for (i = 0; i < planned.count; i++) {
                char full[1200];
                int ex;
                df_cli_join_path(full, sizeof(full), out_dir, planned.rels[i]);
                ex = df_cli_file_exists(full);
                printf("%s %s\n", ex ? "Would replace" : "Would write", full);
            }
            printf("Dry run (%s): %zu output(s), %zu existing. No files written.\n",
                   a->spec->verb, planned.count, existing_count);
        }
        planned_free(&planned);
        df_diag_list_free(&diags);
        return 0;
    }

    if (!df_cli_path_exists(a->input_path)) {
        df_diag_add(&diags, 0, DF_SEV_ERROR, "DF_CONVERT_INPUT_NOT_FOUND", a->input_path, 0,
                    "Input source path does not exist.");
        ok = 0;
    } else if (existing_count > 0 && !a->force && !a->validate) {
        df_diag_add(&diags, 0, DF_SEV_ERROR, "DF_CONVERT_OUTPUT_EXISTS", out_dir, 0,
                    "One or more planned output files already exist; pass --force to replace or --dry-run to preview.");
        ok = 0;
    } else {
        ok = execute_converter_cook(a, out_dir, logical_name, &diags);
    }

    if (out_json_opt || a->json_out) {
        df_jbuf_t jb;
        df_jbuf_t *dst = out_json_opt ? out_json_opt : &jb;
        if (!out_json_opt) df_jbuf_init(&jb);
        df_jbuf_raw(dst, "{\"ok\":");
        df_jbuf_bool(dst, ok);
        df_jbuf_raw(dst, ",\"command\":\"convert\",\"verb\":");
        df_jbuf_str(dst, a->spec->verb);
        df_jbuf_raw(dst, ",\"dry_run\":false,\"validate\":");
        df_jbuf_bool(dst, a->validate);
        df_jbuf_raw(dst, ",\"input\":");
        df_jbuf_str(dst, a->input_path);
        df_jbuf_raw(dst, ",\"output_dir\":");
        df_jbuf_str(dst, out_dir);
        df_jbuf_raw(dst, ",\"name\":");
        df_jbuf_str(dst, logical_name);
        df_jbuf_printf(dst, ",\"output_count\":%zu,\"planned_outputs\":[", planned.count);
        for (i = 0; i < planned.count; i++) {
            if (i > 0) df_jbuf_raw(dst, ",");
            df_jbuf_str(dst, planned.rels[i]);
        }
        df_jbuf_raw(dst, "]");
        df_jbuf_append_diag_fields(dst, &diags);
        df_jbuf_raw(dst, "}");
        if (!out_json_opt) {
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
            df_jbuf_free(&jb);
        }
    } else if (!ok) {
        for (i = 0; i < diags.count; i++) {
            fprintf(stderr, "error [%s]: %s (%s)\n",
                    diags.items[i].code, diags.items[i].message, diags.items[i].file);
        }
    } else {
        printf("converted %s -> %s (%zu output(s))\n", a->input_path, out_dir, planned.count);
    }

    planned_free(&planned);
    df_diag_list_free(&diags);
    return ok ? 0 : 1;
}

/* Entry point: argv[0] is "convert", argv[1] is <verb> (or "list" / "help") */
int df_cli_run_convert_shim(int argc, char **argv)
{
    int json_out = 0;
    int i;
    const conv_spec_t *spec;
    conv_args_t a;
    int pos_idx = 0;

    for (i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--json") == 0) json_out = 1;
    }

    if (argc <= 1 ||
        _stricmp(argv[1], "list") == 0 ||
        _stricmp(argv[1], "help") == 0 ||
        strcmp(argv[1], "--help") == 0 ||
        strcmp(argv[1], "-h") == 0 ||
        (argc == 2 && strcmp(argv[1], "--json") == 0)) {
        print_convert_list(json_out);
        return 0;
    }

    spec = find_converter(argv[1]);
    if (!spec) {
        if (json_out) {
            df_jbuf_t jb;
            df_jbuf_init(&jb);
            df_jbuf_raw(&jb, "{\"ok\":false,\"command\":\"convert\",\"errors\":1,\"warnings\":0,"
                             "\"diagnostics\":[{\"layer\":0,\"severity\":\"error\","
                             "\"code\":\"DF_UNKNOWN_CONVERTER\",\"file\":\"\",\"line\":0,\"message\":");
            df_jbuf_str(&jb, argv[1]);
            df_jbuf_raw(&jb, "}]}");
            printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
            df_jbuf_free(&jb);
        } else {
            fprintf(stderr, "error: unknown converter '%s' (run 'doomforge convert list' to see all 17 verbs)\n", argv[1]);
        }
        return 2;
    }

    for (i = 2; i < argc; i++) {
        if (_stricmp(argv[i], "help") == 0 ||
            strcmp(argv[i], "--help") == 0 ||
            strcmp(argv[i], "-h") == 0 ||
            strcmp(argv[i], "/?") == 0) {
            print_verb_help(spec, json_out);
            return 0;
        }
    }

    if (argc <= 2) {
        print_verb_help(spec, json_out);
        return 0;
    }

    memset(&a, 0, sizeof(a));
    a.spec = spec;
    a.scale = 1.0f;
    a.portals_mode = "none";
    a.classes_csv = "48,96,128";

    i = 2;
    if (spec->supports_compile_word && i < argc && _stricmp(argv[i], "compile") == 0) {
        i++;
    }

    for (; i < argc; i++) {
        const char *arg = argv[i];
        if (strcmp(arg, "--json") == 0) { a.json_out = 1; }
        else if (strcmp(arg, "--dry-run") == 0) { a.dry_run = 1; }
        else if (strcmp(arg, "--force") == 0) { a.force = 1; }
        else if (strcmp(arg, "--validate") == 0) { a.validate = 1; }
        else if (strcmp(arg, "--check-join") == 0) { a.check_join = 1; }
        else if (strcmp(arg, "--z-up") == 0) { a.z_up = 1; }
        else if (strcmp(arg, "--y-up") == 0 || strcmp(arg, "--yup") == 0) { a.z_up = 0; }
        else if (strcmp(arg, "--flip") == 0 || strcmp(arg, "--limit-weights") == 0 || strcmp(arg, "--canvas") == 0) { /* accepted */ }
        else if (strcmp(arg, "--flip-green") == 0) { a.flip_green = 1; }
        else if (strcmp(arg, "--single") == 0) { a.single_mip = 1; }
        else if (strcmp(arg, "--sky") == 0) {
            a.sky_flag = 1;
            if (spec->id == CONV_MODULE && i + 1 < argc && argv[i + 1][0] != '-') i++;
        }
        else if (strcmp(arg, "--mod") == 0 && i + 1 < argc) { a.mod_arg = argv[++i]; }
        else if (strcmp(arg, "--out") == 0 && i + 1 < argc) { a.out_arg = argv[++i]; }
        else if (strcmp(arg, "--name") == 0 && i + 1 < argc) { a.name_arg = argv[++i]; }
        else if (strcmp(arg, "--scale") == 0 && i + 1 < argc) {
            a.scale = (float)atof(argv[++i]);
            a.has_scale = 1;
        }
        else if (strcmp(arg, "--material") == 0) {
            if (spec->material_is_flag) {
                a.material_flag = 1;
            } else if (i + 1 < argc) {
                a.material_path = argv[++i];
            }
        }
        else if (strcmp(arg, "--emissive") == 0 && i + 1 < argc) {
            a.emissive_val = (float)atof(argv[++i]);
            a.has_emissive = 1;
        }
        else if (strcmp(arg, "--normal") == 0 && i + 1 < argc) { a.normal_path = argv[++i]; }
        else if (strcmp(arg, "--specular") == 0 && i + 1 < argc) { a.specular_path = argv[++i]; }
        else if (strcmp(arg, "--metallic") == 0 && i + 1 < argc) { a.metallic_path = argv[++i]; }
        else if (strcmp(arg, "--smoothness") == 0 && i + 1 < argc) { a.smoothness_path = argv[++i]; }
        else if (strcmp(arg, "--roughness") == 0 && i + 1 < argc) { a.roughness_path = argv[++i]; }
        else if (strcmp(arg, "--orm") == 0 && i + 1 < argc) { a.orm_path = argv[++i]; }
        else if (strcmp(arg, "--skeleton") == 0 && i + 1 < argc) { a.skeleton_path = argv[++i]; }
        else if (strcmp(arg, "--rig") == 0 && i + 1 < argc) { a.rig_arg = argv[++i]; }
        else if (strcmp(arg, "--action") == 0 && i + 1 < argc) { a.action_arg = argv[++i]; }
        else if (strcmp(arg, "--room") == 0 && i + 1 < argc) { a.room_arg = argv[++i]; }
        else if (strcmp(arg, "--module") == 0 && i + 1 < argc) { a.module_arg = argv[++i]; }
        else if (strcmp(arg, "--portals") == 0 && i + 1 < argc) { a.portals_mode = argv[++i]; }
        else if (strcmp(arg, "--portal") == 0 && i + 1 < argc) { a.portals_mode = argv[++i]; }
        else if (strcmp(arg, "--classes") == 0 && i + 1 < argc) { a.classes_csv = argv[++i]; }
        else if (strcmp(arg, "--zones") == 0 && i + 1 < argc) { a.zones_path = argv[++i]; }
        else if (strcmp(arg, "--ambient") == 0 && i + 1 < argc) { a.ambient_arg = argv[++i]; }
        else if (strcmp(arg, "--title") == 0 && i + 1 < argc) { a.title_arg = argv[++i]; }
        else if (strcmp(arg, "--format") == 0 && i + 1 < argc) { a.format_arg = argv[++i]; }
        else if (strcmp(arg, "--replace") == 0 && i + 1 < argc) {
            const char *rep = argv[++i];
            if (a.replace_count < 16) a.replace_rules[a.replace_count++] = rep;
        }
        else if (strcmp(arg, "--flight") == 0 && i + 1 < argc) {
            const char *fl = argv[++i];
            if (a.flight_count < 16) a.flight_boxes[a.flight_count++] = fl;
        }
        else if (strncmp(arg, "--flight=", 9) == 0) {
            if (a.flight_count < 16) a.flight_boxes[a.flight_count++] = arg + 9;
        }
        else if ((strcmp(arg, "--slot") == 0 || strcmp(arg, "--clip") == 0 ||
                  strcmp(arg, "--start") == 0 || strcmp(arg, "--end") == 0 ||
                  strcmp(arg, "--fps") == 0 || strcmp(arg, "--collision-material") == 0 ||
                  strcmp(arg, "--contents") == 0 || strcmp(arg, "--surface-flags") == 0 ||
                  strcmp(arg, "--surface-type") == 0 || strcmp(arg, "--surfaces") == 0 ||
                  strcmp(arg, "--bounds") == 0 || strcmp(arg, "--floor-slot") == 0 ||
                  strcmp(arg, "--theme") == 0 || strcmp(arg, "--environment") == 0 ||
                  strcmp(arg, "--surface") == 0 || strcmp(arg, "--mip") == 0 ||
                  strcmp(arg, "--fraction") == 0 || strcmp(arg, "--units") == 0) && i + 1 < argc) {
            i++;
        }
        else if (arg[0] == '-') {
            if (json_out || a.json_out) {
                df_jbuf_t jb;
                df_jbuf_init(&jb);
                df_jbuf_raw(&jb, "{\"ok\":false,\"command\":\"convert\",\"verb\":");
                df_jbuf_str(&jb, spec->verb);
                df_jbuf_raw(&jb, ",\"errors\":1,\"warnings\":0,\"diagnostics\":[{\"layer\":0,\"severity\":\"error\","
                                 "\"code\":\"DF_CONVERT_BAD_OPTION\",\"file\":\"\",\"line\":0,\"message\":");
                df_jbuf_str(&jb, arg);
                df_jbuf_raw(&jb, "}]}");
                printf("%s\n", jb.p ? jb.p : "{\"ok\":false}");
                df_jbuf_free(&jb);
            } else {
                fprintf(stderr, "error: unrecognized option '%s' for 'doomforge convert %s'\n", arg, spec->verb);
            }
            return 2;
        }
        else {
            if (pos_idx == 0) a.input_path = arg;
            else if (pos_idx == 1) a.pos_output = arg;
            else if (pos_idx == 2) a.pos_extra = arg;
            pos_idx++;
        }
    }

    /* On `vmtr <vtfolder> <material>` (2 positionals without explicit output), 2nd positional is material if it contains '/' and isn't an existing folder */
    if (spec->id == CONV_VMTR && pos_idx == 2 && a.pos_output && !a.pos_extra && !a.material_path) {
        if (strchr(a.pos_output, '/') != NULL && !df_cli_dir_exists(a.pos_output)) {
            a.pos_extra = a.pos_output;
            a.pos_output = NULL;
        }
    }

    return run_converter_with_args(&a, NULL);
}

/* MCP bridge entry point for `asset_convert` tool */
int df_cli_convert_from_json(const df_jval_t *args, df_jbuf_t *out_json)
{
    const char *verb = df_json_str(args, "verb", "");
    const conv_spec_t *spec = find_converter(verb);
    conv_args_t a;
    int rc;

    if (!spec) {
        df_jbuf_raw(out_json, "{\"ok\":false,\"command\":\"convert\",\"errors\":1,\"warnings\":0,"
                              "\"diagnostics\":[{\"layer\":0,\"severity\":\"error\","
                              "\"code\":\"DF_UNKNOWN_CONVERTER\",\"file\":\"\",\"line\":0,\"message\":");
        df_jbuf_str(out_json, verb);
        df_jbuf_raw(out_json, "}]}");
        return 0;
    }

    memset(&a, 0, sizeof(a));
    a.spec = spec;
    a.input_path = df_json_str(args, "input_path", df_json_str(args, "input", ""));
    a.pos_output = df_json_str(args, "output_dir", NULL);
    a.mod_arg = df_json_str(args, "mod_dir", NULL);
    a.name_arg = df_json_str(args, "name", NULL);
    a.scale = (float)df_json_f64(args, "scale", 1.0);
    a.has_scale = df_json_get(args, "scale") != NULL;
    a.z_up = df_json_bool(args, "z_up", 0);
    if (spec->material_is_flag) {
        a.material_flag = df_json_bool(args, "material", 0);
    } else {
        a.material_path = df_json_str(args, "material", NULL);
    }
    a.portals_mode = df_json_str(args, "portals", "none");
    a.room_arg = df_json_str(args, "room", NULL);
    a.normal_path = df_json_str(args, "normal_path", NULL);
    a.specular_path = df_json_str(args, "specular_path", NULL);
    a.skeleton_path = df_json_str(args, "skeleton_path", NULL);
    a.sky_flag = df_json_bool(args, "sky", 0);
    a.validate = df_json_bool(args, "validate", 0);
    a.dry_run = df_json_bool(args, "dry_run", 0);
    a.force = df_json_bool(args, "force", 0);
    a.json_out = 1;

    rc = run_converter_with_args(&a, out_json);
    return rc == 0 ? 1 : 0;
}
