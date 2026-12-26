/* wb_md6_actors.cpp -- 9-Stage MD6Doc Skeletal Actor, 20-Sphere Living Gore Wounds +
 * Frontal Headshot Occlusion X-Ray, Zero-Havok Plain-Text idDeclAF Custom Ragdoll,
 * and 2-Actor Glory Kill Workbench (`workbench_id == "md6"` / `"actors"`).
 * Owned by p3-wb-md6doc-actors. Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbmd6_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>

namespace wbmd6 {

namespace {

bool is_eternal_dizzy_token(const std::string &s)
{
    return wbmd6_contains_ci(s, "FX_VEH_START_BOOST3") ||
           wbmd6_contains_ci(s, "play_tweety_bird_digital") ||
           wbmd6_contains_ci(s, "hammer_daze_stars");
}

std::string resolve_valid_socket_joint(const LoadedActorRig &rig, const std::string &requested, bool prefer_upper_body)
{
    if (!requested.empty() && wbmd6_stricmp(requested.c_str(), "(null)") != 0) {
        int idx = rig.find_joint_ci(requested);
        if (idx >= 0) return rig.joints[static_cast<size_t>(idx)].name;
    }
    if (prefer_upper_body && rig.joints.size() > 1u) {
        static const char *k_hi[] = {"head", "chest", "spine", "arm", "hand", "pelvis"};
        for (const char *c : k_hi) {
            int sub = rig.find_joint_substr_ci(c);
            if (sub >= 0) return rig.joints[static_cast<size_t>(sub)].name;
        }
        return rig.joints[1].name;
    }
    if (!rig.joints.empty()) return rig.joints[0].name;
    return "origin";
}

void seed_default_sockets(Md6DocRecipe &recipe, const LoadedActorRig &rig)
{
    if (!recipe.sockets.empty()) return;
    float h = std::max(32.0f, rig.aabb_max[2] - rig.aabb_min[2]);

    auto make_sock = [&](const char *name, const char *joint_hint, float ox, float oy, float oz_fallback) {
        SocketDef sk;
        sk.name = name;
        int j = rig.find_joint_substr_ci(joint_hint);
        if (j < 0 && rig.joints.size() > 1u) j = 1;
        if (j >= 0 && static_cast<size_t>(j) < rig.joints.size()) {
            sk.joint = rig.joints[static_cast<size_t>(j)].name;
            Vec3 wp = rig.joints[static_cast<size_t>(j)].world_pos();
            sk.origin[0] = ox;
            sk.origin[1] = oy;
            sk.origin[2] = (wp.z < 4.0f) ? oz_fallback : 1.5f;
        } else {
            sk.joint = rig.joints.empty() ? "origin" : rig.joints[0].name;
            sk.origin[0] = ox;
            sk.origin[1] = oy;
            sk.origin[2] = oz_fallback;
        }
        recipe.sockets.push_back(std::move(sk));
    };

    make_sock("tag_fx_eyes",  "head",  3.0f, 0.0f, h * 0.85f);
    make_sock("tag_chest_fx", "chest", 2.0f, 0.0f, h * 0.60f);
    make_sock("tag_hand_r",   "arm_r", 0.0f, 0.0f, h * 0.52f);
}

void sync_aliases_from_rig(Md6DocRecipe &recipe, const LoadedActorRig &rig)
{
    for (const auto &cl : rig.clips) {
        std::string md6anim_ref = cl.rel_path;
        size_t pos = md6anim_ref.find(".bmd6anim");
        if (pos != std::string::npos) {
            md6anim_ref.replace(pos, 9, ".md6anim");
        }
        bool found = false;
        for (auto &al : recipe.anim_aliases) {
            if (wbmd6_stricmp(al.name.c_str(), cl.alias.c_str()) == 0 ||
                wbmd6_stricmp(al.anim_path.c_str(), md6anim_ref.c_str()) == 0) {
                al.num_frames = cl.num_frames;
                if (al.anim_path.empty()) al.anim_path = md6anim_ref;
                found = true;
                break;
            }
        }
        if (!found) {
            AnimAliasDef al;
            al.name = cl.alias;
            al.anim_path = md6anim_ref;
            al.num_frames = cl.num_frames;
            recipe.anim_aliases.push_back(std::move(al));
        }
    }
}

int lookup_alias_num_frames(const Md6DocRecipe &recipe, const LoadedActorRig &rig, const std::string &alias_or_path)
{
    for (const auto &al : recipe.anim_aliases) {
        if (wbmd6_stricmp(al.name.c_str(), alias_or_path.c_str()) == 0 ||
            wbmd6_stricmp(al.anim_path.c_str(), alias_or_path.c_str()) == 0) {
            return al.num_frames;
        }
    }
    for (const auto &cl : rig.clips) {
        if (wbmd6_stricmp(cl.alias.c_str(), alias_or_path.c_str()) == 0 ||
            wbmd6_contains_ci(cl.rel_path, alias_or_path.c_str()) ||
            wbmd6_contains_ci(alias_or_path, cl.alias.c_str())) {
            return cl.num_frames;
        }
    }
    return 0;
}

std::string resolve_event_anim_ref(const Md6DocRecipe &recipe, const LoadedActorRig &rig, const std::string &alias_or_path)
{
    for (const auto &al : recipe.anim_aliases) {
        if (wbmd6_stricmp(al.name.c_str(), alias_or_path.c_str()) == 0 && !al.anim_path.empty()) {
            return al.anim_path;
        }
        if (wbmd6_stricmp(al.anim_path.c_str(), alias_or_path.c_str()) == 0) {
            return al.anim_path;
        }
    }
    for (const auto &cl : rig.clips) {
        if (wbmd6_stricmp(cl.alias.c_str(), alias_or_path.c_str()) == 0) {
            std::string ref = cl.rel_path;
            size_t pos = ref.find(".bmd6anim");
            if (pos != std::string::npos) ref.replace(pos, 9, ".md6anim");
            return ref;
        }
    }
    if (alias_or_path.find('/') != std::string::npos) return alias_or_path;
    return "animations/" + recipe.actor_name + "_" + wbmd6_sanitize_stem(alias_or_path) + ".md6anim";
}

std::string format_md6_decl_text(const Md6DocRecipe &recipe, const LoadedActorRig &rig, bool is_snapeditor)
{
    std::string stem = recipe.actor_name;
    std::ostringstream s;
    char fbuf[1024];

    s << "{\n"
      << "\tinit {\n"
      << "\t\tmesh \"meshes/" << stem << ".md6mesh\"\n"
      << "\t\toffset ( 0 0 0 )\n"
      << "\t\tcalcRefBoundsFromJoints 0\n"
      << "\t}\n";

    /* MeshKits (Gore and Melee_Highlight submeshes grouped cleanly so idTreeAnimator in SnapMap editor hides them!) */
    if (!recipe.mesh_kits.empty()) {
        s << "\tmeshKits {\n";
        for (const auto &mk : recipe.mesh_kits) {
            s << "\t\tmeshKit \"" << mk.name << "\" {\n";
            if (is_snapeditor && mk.hide_in_snapeditor) {
                s << "\t\t\thidden 1\n";
            }
            for (const auto &mn : mk.meshes) {
                s << "\t\t\tmesh \"" << mn << "\"\n";
            }
            s << "\t\t}\n";
        }
        s << "\t}\n";
    }

    /* Bone-attached _info tagData sockets (mirrored identically across gameplay .md6 and *_snapeditor.md6!) */
    s << "\tprops {\n"
      << "\t\tprop \"_info\" {\n";
    for (const auto &sk : recipe.sockets) {
        std::string pj = resolve_valid_socket_joint(rig, sk.joint, true);
        float ox = sk.origin[0], oy = sk.origin[1], oz = sk.origin[2];
        /* Prevent FX sockets on tall actors from sitting at exact (0,0,0) model origin between feet! */
        int jidx = rig.find_joint_ci(pj);
        Vec3 jpos = (jidx >= 0) ? rig.joints[static_cast<size_t>(jidx)].world_pos() : Vec3{0, 0, 0};
        float actor_h = rig.aabb_max[2] - rig.aabb_min[2];
        if (actor_h > 24.0f && std::fabs(jpos.x + ox) < 0.5f && std::fabs(jpos.y + oy) < 0.5f && (jpos.z + oz) < 2.0f) {
            oz = std::max(oz, actor_h * 0.55f - jpos.z);
        }
        std::snprintf(fbuf, sizeof(fbuf),
                      "\t\t\ttag \"%s\" {\n"
                      "\t\t\t\tparent \"%s\"\n"
                      "\t\t\t\toffset ( %.3f %.3f %.3f )\n"
                      "\t\t\t\tangles ( %.2f %.2f %.2f )\n"
                      "\t\t\t}\n",
                      sk.name.c_str(), pj.c_str(),
                      ox, oy, oz,
                      sk.angles[0], sk.angles[1], sk.angles[2]);
        s << fbuf;
    }
    s << "\t\t}\n"
      << "\t}\n";

    /* Animation aliases */
    s << "\taliases {\n";
    for (const auto &al : recipe.anim_aliases) {
        if (al.name.empty() || al.anim_path.empty()) continue;
        s << "\t\talias \"" << al.name << "\" {\n"
          << "\t\t\tanim \"" << al.anim_path << "\"\n"
          << "\t\t}\n";
    }
    s << "\t}\n";

    /* Frame events (strictly clamped to 0 <= frame < numFrames - 1 on gameplay md6Def) */
    s << "\tevents {\n";
    if (!is_snapeditor && !recipe.anim_events.empty()) {
        /* Group events by resolved anim path */
        std::vector<std::string> anim_order;
        std::map<std::string, std::vector<const AnimEventDef *>> grouped;
        for (const auto &ev : recipe.anim_events) {
            std::string aref = resolve_event_anim_ref(recipe, rig, ev.anim_alias);
            if (grouped.find(aref) == grouped.end()) anim_order.push_back(aref);
            grouped[aref].push_back(&ev);
        }
        for (const auto &aref : anim_order) {
            s << "\t\tanim \"" << aref << "\" {\n";
            int row_idx = 0;
            for (const AnimEventDef *ev : grouped[aref]) {
                s << "\t\t\tevent \"" << ev->command << "\" {\n"
                  << "\t\t\t\tframe " << ev->clamped_frame << "\n"
                  << "\t\t\t\trow " << row_idx++ << "\n";
                if (!ev->arg.empty()) {
                    s << "\t\t\t\tparam \"" << ev->arg << "\"\n";
                }
                s << "\t\t\t}\n";
            }
            s << "\t\t}\n";
        }
    }
    s << "\t}\n"
      << "}\n";

    return s.str();
}

} /* namespace */

bool wbmd6_emit_md6_pair(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                         Md6DocRecipe &recipe, const LoadedActorRig &rig,
                         int *out_conflicts, df_diag_list_t *diags)
{
    seed_default_sockets(recipe, rig);
    sync_aliases_from_rig(recipe, rig);

    for (auto &sk : recipe.sockets) {
        sk.joint = resolve_valid_socket_joint(rig, sk.joint, true);
    }

    int total_c = 0;
    int c1 = 0, c2 = 0;
    std::string play_rel = "meshes/" + recipe.actor_name + ".md6.decl";
    std::string snap_rel = "meshes/" + recipe.actor_name + "_snapeditor.md6.decl";

    std::string play_txt = format_md6_decl_text(recipe, rig, false);
    if (!wbmd6_write_cooked_decl(bus, mod_dir, play_rel.c_str(), play_txt, &c1, diags)) return false;
    total_c += c1;

    if (recipe.mirror_snapeditor_sockets) {
        std::string snap_txt = format_md6_decl_text(recipe, rig, true);
        if (!wbmd6_write_cooked_decl(bus, mod_dir, snap_rel.c_str(), snap_txt, &c2, diags)) return false;
        total_c += c2;
    }

    if (recipe.emit_eye_fx_decl && !recipe.sockets.empty()) {
        std::string fx_sock = recipe.eye_fx_socket;
        bool has_sock = false;
        for (const auto &sk : recipe.sockets) {
            if (wbmd6_stricmp(sk.name.c_str(), fx_sock.c_str()) == 0) { has_sock = true; break; }
        }
        if (!has_sock) fx_sock = recipe.sockets[0].name;

        std::ostringstream fx;
        fx << "{\n"
           << "\tedit = {\n"
           << "\t\teditEvents = {\n"
           << "\t\t\tnum = 1;\n"
           << "\t\t\titem[0] = {\n"
           << "\t\t\t\ttype = \"FX_PARTICLE\";\n"
           << "\t\t\t\ttagName = \"" << fx_sock << "\";\n"
           << "\t\t\t};\n"
           << "\t\t};\n"
           << "\t}\n"
           << "}\n";
        std::string fx_rel = "effects/" + recipe.actor_name + "_eyes.decl";
        int c3 = 0;
        if (!wbmd6_write_cooked_decl(bus, mod_dir, fx_rel.c_str(), fx.str(), &c3, diags)) return false;
        total_c += c3;
    }

    if (out_conflicts) *out_conflicts += total_c;
    return true;
}

/* ---------------- Stage 3: set_sockets ---------------- */

static bool stage_set_sockets(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                              Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal &params,
                              JsonVal &out_res, df_diag_list_t *diags)
{
    if (params.get("mirror_snapeditor")) {
        recipe.mirror_snapeditor_sockets = params.bool_or("mirror_snapeditor", true);
    } else {
        recipe.mirror_snapeditor_sockets = true;
    }
    if (params.get("emit_eye_fx_decl")) {
        recipe.emit_eye_fx_decl = params.bool_or("emit_eye_fx_decl", false);
    }
    if (params.get("eye_fx_socket")) {
        recipe.eye_fx_socket = params.str_or("eye_fx_socket", "tag_fx_eyes");
    }

    const JsonVal *sarr = params.get("sockets");
    if (!sarr) sarr = params.get("items");
    int repaired_null_joints = 0;
    if (sarr && sarr->is_arr()) {
        recipe.sockets.clear();
        for (const auto &it : sarr->arr) {
            SocketDef sk;
            sk.name = it.str_or("name");
            if (sk.name.empty()) continue;
            std::string raw_j = it.str_or("joint");
            sk.joint = resolve_valid_socket_joint(rig, raw_j, true);
            if (raw_j.empty() || wbmd6_stricmp(raw_j.c_str(), "(null)") == 0 ||
                wbmd6_stricmp(raw_j.c_str(), sk.joint.c_str()) != 0) {
                repaired_null_joints++;
            }
            it.vec3_or("origin", sk.origin);
            if (!it.vec3_or("origin", sk.origin)) it.vec3_or("offset", sk.origin);
            it.vec3_or("angles", sk.angles);
            recipe.sockets.push_back(std::move(sk));
        }
    }

    if (const JsonVal *mk_arr = params.get("mesh_kits"); mk_arr && mk_arr->is_arr()) {
        recipe.mesh_kits.clear();
        for (const auto &kt : mk_arr->arr) {
            MeshKitDef mk;
            mk.name = kt.str_or("name");
            mk.hide_in_snapeditor = kt.bool_or("hide_in_snapeditor", true);
            if (const JsonVal *ma = kt.get("meshes"); ma && ma->is_arr()) {
                for (const auto &m : ma->arr) if (m.is_str()) mk.meshes.push_back(m.s);
            }
            if (!mk.name.empty()) recipe.mesh_kits.push_back(std::move(mk));
        }
    }

    int conflicts = 0;
    if (!wbmd6_emit_md6_pair(bus, mod_dir, salt, recipe, rig, &conflicts, diags)) {
        return false;
    }

    out_res = JsonVal::make_obj();
    out_res.set("gameplay_md6_decl", JsonVal::make_str("meshes/" + recipe.actor_name + ".md6.decl"));
    out_res.set("snapeditor_md6_decl", JsonVal::make_str("meshes/" + recipe.actor_name + "_snapeditor.md6.decl"));
    out_res.set("mirrored_to_snapeditor", JsonVal::make_bool(recipe.mirror_snapeditor_sockets));
    out_res.set("socket_count", JsonVal::make_num(static_cast<double>(recipe.sockets.size())));
    out_res.set("repaired_parent_joints", JsonVal::make_num(repaired_null_joints));
    out_res.set("cst_conflicts", JsonVal::make_num(conflicts));
    return true;
}

/* ---------------- Stage 6: fit_editor_bounds ---------------- */

static bool stage_fit_editor_bounds(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                                    Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal *params,
                                    bool write_decls, JsonVal &out_res, df_diag_list_t *diags)
{
    if (params && params->is_obj()) {
        if (params->get("padding")) {
            recipe.bounds_padding = std::clamp(static_cast<float>(params->num_or("padding", 0.5)), 0.0f, 16.0f);
        } else if (!recipe.bounds_configured) {
            recipe.bounds_padding = 0.5f;
        }
        if (params->get("display_name")) recipe.display_name = params->str_or("display_name");
        if (params->get("editor_category")) recipe.editor_category = params->str_or("editor_category", "Demons/Custom");
        if (params->get("preview_sfx")) recipe.preview_sfx = params->str_or("preview_sfx");
        if (params->get("inherit_entity")) recipe.inherit_entity = params->str_or("inherit_entity");
    } else if (!recipe.bounds_configured) {
        recipe.bounds_padding = 0.5f;
    }

    if (recipe.display_name.empty()) {
        recipe.display_name = recipe.actor_name;
        if (!recipe.display_name.empty()) {
            recipe.display_name[0] = static_cast<char>(std::toupper(static_cast<unsigned char>(recipe.display_name[0])));
        }
    }
    /* Ensure genuine DOOM 2016 demon preview SFX (never Tweety dizzy chirps or fire gasline SFX) */
    if (recipe.preview_sfx.empty() || is_eternal_dizzy_token(recipe.preview_sfx) ||
        wbmd6_contains_ci(recipe.preview_sfx, "gasline")) {
        recipe.preview_sfx = "play_hellknight_alert";
    }

    float pad = recipe.bounds_padding;
    for (int a = 0; a < 3; ++a) {
        recipe.editor_bmin[a] = rig.aabb_min[a] - pad;
        recipe.editor_bmax[a] = rig.aabb_max[a] + pad;
        if (recipe.editor_bmax[a] - recipe.editor_bmin[a] < 4.0f) {
            float mid = 0.5f * (recipe.editor_bmin[a] + recipe.editor_bmax[a]);
            recipe.editor_bmin[a] = mid - 2.0f;
            recipe.editor_bmax[a] = mid + 2.0f;
        }
        recipe.editor_size[a] = recipe.editor_bmax[a] - recipe.editor_bmin[a];
    }
    recipe.editor_offset[0] = 0.5f * (recipe.editor_bmin[0] + recipe.editor_bmax[0]);
    recipe.editor_offset[1] = 0.5f * (recipe.editor_bmin[1] + recipe.editor_bmax[1]);
    recipe.editor_offset[2] = recipe.editor_bmin[2];
    recipe.bounds_configured = true;

    int conflicts = 0;
    if (write_decls) {
        std::string stem = recipe.actor_name;
        char fbuf[1024];

        /* 1. Gameplay entityDef: entities/<actor>.decl */
        {
            std::ostringstream ent;
            ent << "{\n";
            if (!recipe.inherit_entity.empty()) {
                ent << "\tinherit = \"" << recipe.inherit_entity << "\";\n";
            }
            ent << "\tclass = \"idAI2\";\n"
                << "\tedit = {\n"
                << "\t\trenderModelInfo = {\n"
                << "\t\t\tmodel = \"mods/" << salt << "/" << stem << ".md6\";\n"
                << "\t\t};\n";
            std::snprintf(fbuf, sizeof(fbuf),
                          "\t\teditorBounds = {\n"
                          "\t\t\tmin = { x = %.3f; y = %.3f; z = %.3f; };\n"
                          "\t\t\tmax = { x = %.3f; y = %.3f; z = %.3f; };\n"
                          "\t\t};\n",
                          recipe.editor_bmin[0], recipe.editor_bmin[1], recipe.editor_bmin[2],
                          recipe.editor_bmax[0], recipe.editor_bmax[1], recipe.editor_bmax[2]);
            ent << fbuf;
            std::snprintf(fbuf, sizeof(fbuf),
                          "\t\tclipModelInfo = {\n"
                          "\t\t\tsize = { x = %.3f; y = %.3f; z = %.3f; };\n"
                          "\t\t};\n",
                          recipe.editor_size[0], recipe.editor_size[1], recipe.editor_size[2]);
            ent << fbuf;
            if (recipe.wounds_configured) {
                ent << "\t\tgoreGraph = \"mods/" << salt << "/" << stem << "\";\n"
                    << "\t\tentityDamage = \"mods/" << salt << "/" << stem << "\";\n";
            }
            if (recipe.ragdoll_configured) {
                ent << "\t\tarticulatedFigure = \"mods/" << salt << "/" << stem << "\";\n";
            }
            if (recipe.animweb_configured) {
                ent << "\t\tanimWeb = \"mods/" << salt << "/" << stem << "\";\n";
            }
            if (recipe.emit_eye_fx_decl) {
                ent << "\t\tfxDecl = \"mods/" << salt << "/" << stem << "_eyes\";\n";
            }
            std::snprintf(fbuf, sizeof(fbuf),
                          "\t\tsyncDeathHealthRatio = %.3f;\n",
                          recipe.sync_death_health_ratio);
            ent << fbuf;
            ent << "\t\tpreviewSound = \"" << recipe.preview_sfx << "\";\n";

            if (!recipe.af_attachments.empty()) {
                ent << "\t\tafAttachments = {\n"
                    << "\t\t\tnum = " << recipe.af_attachments.size() << ";\n";
                for (size_t i = 0; i < recipe.af_attachments.size(); ++i) {
                    const auto &a = recipe.af_attachments[i];
                    ent << "\t\t\titem[" << i << "] = {\n"
                        << "\t\t\t\tname = \"" << a.name << "\";\n"
                        << "\t\t\t\tjoint = \"" << a.joint << "\";\n"
                        << "\t\t\t\tspawnOnDeathOnly = " << (a.spawn_on_death_only ? "true" : "false") << ";\n"
                        << "\t\t\t};\n";
                }
                ent << "\t\t};\n";
            }
            ent << "\t}\n"
                << "}\n";

            std::string rel = "entities/" + stem + ".decl";
            int c1 = 0;
            if (!wbmd6_write_cooked_decl(bus, mod_dir, rel.c_str(), ent.str(), &c1, diags)) return false;
            conflicts += c1;
        }

        /* 2. SnapMap Editor template tile: decls/snapeditorentitydef/<actor>.decl */
        {
            std::ostringstream sed;
            sed << "{\n"
                << "\tedit = {\n"
                << "\t\tdisplayName = \"" << recipe.display_name << "\";\n"
                << "\t\tcategory = \"" << recipe.editor_category << "\";\n"
                << "\t\tspawnEntityDef = \"mods/" << salt << "/" << stem << "\";\n"
                << "\t\tpreviewSound = \"" << recipe.preview_sfx << "\";\n"
                << "\t\trenderInfo = {\n"
                << "\t\t\tmodel = \"mods/" << salt << "/" << stem << "_snapeditor.md6\";\n";
            std::snprintf(fbuf, sizeof(fbuf),
                          "\t\t\tsize = { x = %.3f; y = %.3f; z = %.3f; };\n"
                          "\t\t\toffset = { x = %.3f; y = %.3f; z = %.3f; };\n",
                          recipe.editor_size[0], recipe.editor_size[1], recipe.editor_size[2],
                          recipe.editor_offset[0], recipe.editor_offset[1], recipe.editor_offset[2]);
            sed << fbuf
                << "\t\t};\n";
            if (recipe.emit_eye_fx_decl) {
                sed << "\t\tfxDecl = \"mods/" << salt << "/" << stem << "_eyes\";\n";
            }
            sed << "\t}\n"
                << "}\n";

            std::string rel = "decls/snapeditorentitydef/" + stem + ".decl";
            int c2 = 0;
            if (!wbmd6_write_cooked_decl(bus, mod_dir, rel.c_str(), sed.str(), &c2, diags)) return false;
            conflicts += c2;
        }
    }

    out_res = JsonVal::make_obj();
    out_res.set("entity_decl", JsonVal::make_str("entities/" + recipe.actor_name + ".decl"));
    out_res.set("snapeditor_entity_decl", JsonVal::make_str("decls/snapeditorentitydef/" + recipe.actor_name + ".decl"));
    out_res.set("preview_sfx", JsonVal::make_str(recipe.preview_sfx));
    JsonVal bmin = JsonVal::make_arr(), bmax = JsonVal::make_arr(), sz = JsonVal::make_arr(), off = JsonVal::make_arr();
    for (int i = 0; i < 3; ++i) {
        bmin.push(JsonVal::make_num(recipe.editor_bmin[i]));
        bmax.push(JsonVal::make_num(recipe.editor_bmax[i]));
        sz.push(JsonVal::make_num(recipe.editor_size[i]));
        off.push(JsonVal::make_num(recipe.editor_offset[i]));
    }
    out_res.set("bmin", std::move(bmin));
    out_res.set("bmax", std::move(bmax));
    out_res.set("size", std::move(sz));
    out_res.set("offset", std::move(off));
    out_res.set("cst_conflicts", JsonVal::make_num(conflicts));
    return true;
}

/* ---------------- Stage 7: build_animweb ---------------- */

static bool stage_build_animweb(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                                Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal *params,
                                bool write_decls, JsonVal &out_res, df_diag_list_t *diags)
{
    (void)salt;
    sync_aliases_from_rig(recipe, rig);

    if (params && params->is_obj()) {
        if (params->get("default_state")) recipe.default_state = params->str_or("default_state", "idle");
        if (params->get("pain_policy")) recipe.pain_policy = params->str_or("pain_policy", "PAIN_STAGGER_VULNERABLE");
        if (params->get("strip_eternal_dizzy_fx")) recipe.strip_eternal_dizzy_fx = params->bool_or("strip_eternal_dizzy_fx", true);
        if (params->get("sync_death_health_ratio")) {
            recipe.sync_death_health_ratio = std::clamp(static_cast<float>(params->num_or("sync_death_health_ratio", 0.28)), 0.05f, 0.75f);
        }
        if (params->get("require_stagger_for_gk")) {
            recipe.require_stagger_for_gk = params->bool_or("require_stagger_for_gk", true);
        }
        if (const JsonVal *sa = params->get("states"); sa && sa->is_arr() && !sa->arr.empty()) {
            recipe.animweb_states.clear();
            for (const auto &it : sa->arr) {
                AnimWebStateDef st;
                st.name = it.str_or("name");
                st.anim_alias = it.str_or("anim_alias", st.name);
                st.looping = it.bool_or("looping", st.name == "idle" || st.name == "walk");
                if (!st.name.empty()) recipe.animweb_states.push_back(std::move(st));
            }
        }
        if (const JsonVal *ea = params->get("edges"); ea && ea->is_arr() && !ea->arr.empty()) {
            recipe.animweb_edges.clear();
            for (const auto &it : ea->arr) {
                AnimWebEdgeDef ed;
                ed.from_state = it.str_or("from_state", it.str_or("from"));
                ed.to_state = it.str_or("to_state", it.str_or("to"));
                ed.blend_ms = std::clamp(it.int_or("blend_ms", 120), 0, 2000);
                if (!ed.from_state.empty() && !ed.to_state.empty()) recipe.animweb_edges.push_back(std::move(ed));
            }
        }
    }

    if (recipe.animweb_states.empty()) {
        std::string primary_alias = !recipe.anim_aliases.empty() ? recipe.anim_aliases[0].name : "idle";
        auto add_st = [&](const char *name, const std::string &alias, bool loop) {
            AnimWebStateDef st;
            st.name = name;
            st.anim_alias = alias;
            st.looping = loop;
            recipe.animweb_states.push_back(std::move(st));
        };
        add_st("idle",         primary_alias, true);
        add_st("combat_move",  primary_alias, true);
        add_st("attack_melee", primary_alias, false);
        add_st("pain_falter",  primary_alias, false);
        add_st("pain_stagger", primary_alias, false);
        add_st("sync_victim",  primary_alias, false);
    }
    if (recipe.animweb_edges.empty() && recipe.animweb_states.size() >= 2u) {
        auto add_ed = [&](const char *f, const char *t, int ms) {
            AnimWebEdgeDef e; e.from_state = f; e.to_state = t; e.blend_ms = ms;
            recipe.animweb_edges.push_back(std::move(e));
        };
        add_ed("idle",         "combat_move",  150);
        add_ed("combat_move",  "attack_melee", 100);
        add_ed("attack_melee", "idle",         150);
        add_ed("combat_move",  "pain_falter",   60);
        add_ed("pain_falter",  "combat_move",  140);
        add_ed("pain_falter",  "pain_stagger",  80);
        add_ed("pain_stagger", "sync_victim",   40);
        add_ed("pain_stagger", "idle",         220);
    }

    /* Strip Eternal hammer-daze dizzy FX/SFX (FX_VEH_START_BOOST3 / play_tweety_bird_digital)
     * from shared normal-gunfire pain/falter anim events! */
    int stripped = 0;
    if (recipe.strip_eternal_dizzy_fx && !recipe.anim_events.empty()) {
        std::vector<AnimEventDef> kept;
        kept.reserve(recipe.anim_events.size());
        for (const auto &ev : recipe.anim_events) {
            if (is_eternal_dizzy_token(ev.command) || is_eternal_dizzy_token(ev.arg)) {
                stripped++;
                continue;
            }
            kept.push_back(ev);
        }
        recipe.anim_events = std::move(kept);
    }
    recipe.stripped_dizzy_count += stripped;
    recipe.animweb_configured = true;

    int conflicts = 0;
    if (write_decls) {
        std::ostringstream aw;
        char fbuf[1024];
        aw << "{\n"
           << "\tedit = {\n"
           << "\t\tdefaultState = \"" << recipe.default_state << "\";\n"
           << "\t\tpainPolicy = \"" << recipe.pain_policy << "\";\n"
           << "\t\tsyncFilter = \"" << (recipe.require_stagger_for_gk ? "SYNC_FILTER_STAGGERED_ONLY" : "SYNC_FILTER_HEALTH_GATE") << "\";\n";
        std::snprintf(fbuf, sizeof(fbuf), "\t\tsyncDeathHealthRatio = %.3f;\n", recipe.sync_death_health_ratio);
        aw << fbuf
           << "\t\tsuppressDizzyOnGunfireFalter = " << (recipe.strip_eternal_dizzy_fx ? "true" : "false") << ";\n"
           << "\t\tstates = {\n"
           << "\t\t\tnum = " << recipe.animweb_states.size() << ";\n";
        for (size_t i = 0; i < recipe.animweb_states.size(); ++i) {
            const auto &st = recipe.animweb_states[i];
            aw << "\t\t\titem[" << i << "] = {\n"
               << "\t\t\t\tname = \"" << st.name << "\";\n"
               << "\t\t\t\tanimAlias = \"" << st.anim_alias << "\";\n"
               << "\t\t\t\tloop = " << (st.looping ? "true" : "false") << ";\n"
               << "\t\t\t};\n";
        }
        aw << "\t\t};\n"
           << "\t\ttransitions = {\n"
           << "\t\t\tnum = " << recipe.animweb_edges.size() << ";\n";
        for (size_t i = 0; i < recipe.animweb_edges.size(); ++i) {
            const auto &ed = recipe.animweb_edges[i];
            aw << "\t\t\titem[" << i << "] = {\n"
               << "\t\t\t\tfromState = \"" << ed.from_state << "\";\n"
               << "\t\t\t\ttoState = \"" << ed.to_state << "\";\n"
               << "\t\t\t\tblendMs = " << ed.blend_ms << ";\n"
               << "\t\t\t};\n";
        }
        aw << "\t\t};\n"
           << "\t}\n"
           << "}\n";

        std::string rel = "decls/animweb/" + recipe.actor_name + ".decl";
        if (!wbmd6_write_cooked_decl(bus, mod_dir, rel.c_str(), aw.str(), &conflicts, diags)) {
            return false;
        }
    }

    out_res = JsonVal::make_obj();
    out_res.set("decl_path", JsonVal::make_str("decls/animweb/" + recipe.actor_name + ".decl"));
    out_res.set("state_count", JsonVal::make_num(static_cast<double>(recipe.animweb_states.size())));
    out_res.set("edge_count", JsonVal::make_num(static_cast<double>(recipe.animweb_edges.size())));
    out_res.set("pain_policy", JsonVal::make_str(recipe.pain_policy));
    out_res.set("stripped_dizzy_fx_events", JsonVal::make_num(stripped));
    out_res.set("sync_death_health_ratio", JsonVal::make_num(recipe.sync_death_health_ratio));
    out_res.set("cst_conflicts", JsonVal::make_num(conflicts));
    return true;
}

/* ---------------- Stage 8: author_sync_interaction (2-Actor Glory Kill) ---------------- */

static float wrap_angle_180(float deg)
{
    while (deg > 180.0f) deg -= 360.0f;
    while (deg < -180.0f) deg += 360.0f;
    return deg;
}

static float expected_victim_yaw_for_approach(const std::string &approach)
{
    if (wbmd6_stricmp(approach.c_str(), "back") == 0 || wbmd6_stricmp(approach.c_str(), "rear") == 0) return 0.0f;
    if (wbmd6_stricmp(approach.c_str(), "left") == 0) return -90.0f;
    if (wbmd6_stricmp(approach.c_str(), "right") == 0) return 90.0f;
    return 180.0f; /* front glory kill: victim faces attacker (180 deg opposition) */
}

static bool stage_author_sync_interaction(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                                          Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal *params,
                                          bool write_decls, JsonVal &out_res, df_diag_list_t *diags)
{
    bool auto_fix = params ? params->bool_or("auto_align", true) : true;

    if (params && params->is_obj() && params->get("interactions") && params->get("interactions")->is_arr()) {
        recipe.sync_interactions.clear();
        for (const auto &it : params->get("interactions")->arr) {
            SyncInteractionDef sy;
            sy.name = it.str_or("name", recipe.actor_name + "_gk_front");
            sy.approach = it.str_or("approach", "front");
            sy.attacker_anim = it.str_or("attacker_anim", "glory_kill_front_att");
            sy.victim_anim = it.str_or("victim_anim", "glory_kill_front_vic");
            sy.sync_distance = static_cast<float>(it.num_or("sync_distance", 72.0));
            float def_off[3] = {sy.sync_distance, 0.0f, 0.0f};
            it.vec3_or("attacker_offset", sy.attacker_offset, def_off);
            sy.victim_yaw_deg = static_cast<float>(it.num_or("victim_yaw_deg", expected_victim_yaw_for_approach(sy.approach)));
            sy.window_start_frame = it.int_or("window_start_frame", 4);
            sy.window_end_frame = it.int_or("window_end_frame", 18);
            sy.kill_frame = it.int_or("kill_frame", 12);
            sy.num_frames = it.int_or("num_frames", 30);
            recipe.sync_interactions.push_back(std::move(sy));
        }
    } else if (recipe.sync_interactions.empty()) {
        SyncInteractionDef front;
        front.name = recipe.actor_name + "_gk_front";
        front.approach = "front";
        front.attacker_anim = "sync_gk_front_attacker";
        front.victim_anim = !rig.clips.empty() ? rig.clips[0].alias : "sync_gk_front_victim";
        front.sync_distance = 72.0f;
        front.attacker_offset[0] = 72.0f; front.attacker_offset[1] = 0.0f; front.attacker_offset[2] = 0.0f;
        front.victim_yaw_deg = 180.0f;
        front.num_frames = !rig.clips.empty() ? std::max(10, rig.clips[0].num_frames) : 30;
        int max_f = df_md6_last_row_frame(front.num_frames);
        front.window_start_frame = std::min(2, std::max(0, max_f - 4));
        front.window_end_frame = std::max(front.window_start_frame + 2, max_f);
        front.kill_frame = (front.window_start_frame + front.window_end_frame) / 2;
        recipe.sync_interactions.push_back(std::move(front));
    }

    int valid_count = 0;
    int invalid_count = 0;
    for (auto &sy : recipe.sync_interactions) {
        int clip_nf = lookup_alias_num_frames(recipe, rig, sy.victim_anim);
        if (clip_nf > 0) sy.num_frames = clip_nf;
        if (sy.num_frames < 4) sy.num_frames = 20;

        float horiz_dist = std::sqrt(sy.attacker_offset[0] * sy.attacker_offset[0] +
                                     sy.attacker_offset[1] * sy.attacker_offset[1]);
        float z_delta = std::fabs(sy.attacker_offset[2]);
        float exp_yaw = expected_victim_yaw_for_approach(sy.approach);
        float yaw_err = std::fabs(wrap_angle_180(sy.victim_yaw_deg - exp_yaw));
        int max_safe_frame = df_md6_last_row_frame(sy.num_frames);

        std::string issues;
        if (horiz_dist < 24.0f || horiz_dist > 160.0f || z_delta > 24.0f) {
            if (auto_fix) {
                float clamped_d = std::clamp(horiz_dist > 1e-3f ? horiz_dist : sy.sync_distance, 48.0f, 110.0f);
                sy.sync_distance = clamped_d;
                sy.attacker_offset[0] = clamped_d;
                sy.attacker_offset[1] = 0.0f;
                sy.attacker_offset[2] = std::clamp(sy.attacker_offset[2], -12.0f, 12.0f);
                horiz_dist = clamped_d;
                z_delta = std::fabs(sy.attacker_offset[2]);
            } else {
                issues += "attacker_offset out of [24..160]u sync envelope; ";
            }
        } else {
            sy.sync_distance = horiz_dist;
        }

        if (yaw_err > 35.0f) {
            if (auto_fix) {
                sy.victim_yaw_deg = exp_yaw;
                yaw_err = 0.0f;
            } else {
                issues += "victim_yaw_deg misaligned with approach direction; ";
            }
        }

        if (sy.window_start_frame < 0 || sy.window_end_frame > max_safe_frame ||
            sy.window_start_frame >= sy.window_end_frame ||
            sy.kill_frame < sy.window_start_frame || sy.kill_frame > sy.window_end_frame) {
            if (auto_fix) {
                sy.window_start_frame = df_md6_clamp_event_frame(std::max(0, sy.window_start_frame), sy.num_frames);
                sy.window_end_frame = df_md6_clamp_event_frame(std::max(sy.window_start_frame + 1, sy.window_end_frame), sy.num_frames);
                if (sy.window_start_frame >= sy.window_end_frame && max_safe_frame >= 1) {
                    sy.window_start_frame = 0;
                    sy.window_end_frame = max_safe_frame;
                }
                sy.kill_frame = std::clamp(sy.kill_frame, sy.window_start_frame, sy.window_end_frame);
            } else {
                issues += "ae_sync* frame window invalid or >= numFrames - 1; ";
            }
        }

        sy.valid = issues.empty();
        sy.validation_note = sy.valid ? "ok" : issues;
        if (sy.valid) valid_count++; else invalid_count++;
    }

    recipe.sync_configured = true;
    int conflicts = 0;
    if (write_decls) {
        std::ostringstream si;
        char fbuf[1024];
        si << "{\n"
           << "\tedit = {\n"
           << "\t\tvictimEntityDef = \"mods/" << salt << "/" << recipe.actor_name << "\";\n"
           << "\t\trequireStaggeredState = " << (recipe.require_stagger_for_gk ? "true" : "false") << ";\n"
           << "\t\tinteractions = {\n"
           << "\t\t\tnum = " << recipe.sync_interactions.size() << ";\n";
        for (size_t i = 0; i < recipe.sync_interactions.size(); ++i) {
            const auto &sy = recipe.sync_interactions[i];
            std::snprintf(fbuf, sizeof(fbuf),
                          "\t\t\titem[%zu] = {\n"
                          "\t\t\t\tname = \"%s\";\n"
                          "\t\t\t\tapproach = \"%s\";\n"
                          "\t\t\t\tattackerAnim = \"%s\";\n"
                          "\t\t\t\tvictimAnim = \"%s\";\n"
                          "\t\t\t\tsyncDistance = %.3f;\n"
                          "\t\t\t\tattackerOffset = { x = %.3f; y = %.3f; z = %.3f; };\n"
                          "\t\t\t\tvictimYawDeg = %.2f;\n"
                          "\t\t\t\taeSyncStartFrame = %d;\n"
                          "\t\t\t\taeSyncKillFrame = %d;\n"
                          "\t\t\t\taeSyncEndFrame = %d;\n"
                          "\t\t\t};\n",
                          i, sy.name.c_str(), sy.approach.c_str(),
                          sy.attacker_anim.c_str(), sy.victim_anim.c_str(),
                          sy.sync_distance,
                          sy.attacker_offset[0], sy.attacker_offset[1], sy.attacker_offset[2],
                          sy.victim_yaw_deg,
                          sy.window_start_frame, sy.kill_frame, sy.window_end_frame);
            si << fbuf;
        }
        si << "\t\t};\n"
           << "\t}\n"
           << "}\n";

        std::string rel = "decls/syncinteractions/" + recipe.actor_name + "_gk.decl";
        if (!wbmd6_write_cooked_decl(bus, mod_dir, rel.c_str(), si.str(), &conflicts, diags)) {
            return false;
        }
    }

    out_res = JsonVal::make_obj();
    out_res.set("decl_path", JsonVal::make_str("decls/syncinteractions/" + recipe.actor_name + "_gk.decl"));
    out_res.set("interaction_count", JsonVal::make_num(static_cast<double>(recipe.sync_interactions.size())));
    out_res.set("valid_count", JsonVal::make_num(valid_count));
    out_res.set("invalid_count", JsonVal::make_num(invalid_count));
    out_res.set("cst_conflicts", JsonVal::make_num(conflicts));
    return (invalid_count == 0);
}

/* ---------------- Stage 9: author_anim_events (0 <= frame < numFrames - 1) ---------------- */

static bool stage_author_anim_events(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                                     Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal *params,
                                     bool write_decls, JsonVal &out_res, df_diag_list_t *diags)
{
    sync_aliases_from_rig(recipe, rig);

    if (params && params->is_obj()) {
        if (const JsonVal *aa = params->get("aliases"); aa && aa->is_arr()) {
            for (const auto &it : aa->arr) {
                std::string aname = it.str_or("name");
                std::string apath = it.str_or("anim_path");
                int nf = it.int_or("num_frames", 0);
                if (aname.empty()) continue;
                bool updated = false;
                for (auto &ex : recipe.anim_aliases) {
                    if (wbmd6_stricmp(ex.name.c_str(), aname.c_str()) == 0) {
                        if (!apath.empty()) ex.anim_path = apath;
                        if (nf > 0) ex.num_frames = nf;
                        updated = true;
                        break;
                    }
                }
                if (!updated) {
                    AnimAliasDef al;
                    al.name = aname;
                    al.anim_path = apath.empty() ? ("animations/" + recipe.actor_name + "_" + aname + ".md6anim") : apath;
                    al.num_frames = (nf > 0) ? nf : 20;
                    recipe.anim_aliases.push_back(std::move(al));
                }
            }
        }

        if (const JsonVal *ea = params->get("events"); ea && ea->is_arr()) {
            recipe.anim_events.clear();
            for (const auto &it : ea->arr) {
                AnimEventDef ev;
                ev.anim_alias = it.str_or("anim_alias", it.str_or("anim", !recipe.anim_aliases.empty() ? recipe.anim_aliases[0].name : "idle"));
                ev.requested_frame = it.int_or("frame", it.int_or("requested_frame", 0));
                ev.command = it.str_or("command", it.str_or("cmd", "ae_sound"));
                ev.arg = it.str_or("arg", it.str_or("param", ""));
                if (recipe.strip_eternal_dizzy_fx && (is_eternal_dizzy_token(ev.command) || is_eternal_dizzy_token(ev.arg))) {
                    recipe.stripped_dizzy_count++;
                    continue;
                }
                recipe.anim_events.push_back(std::move(ev));
            }
        }
    }

    /* Enforce DOOM 2016 blend-out / crash invariant: 0 <= frame < numFrames - 1 (df_md6_clamp_event_frame) */
    int clamped_count = 0;
    JsonVal ev_out = JsonVal::make_arr();
    for (auto &ev : recipe.anim_events) {
        int nf = lookup_alias_num_frames(recipe, rig, ev.anim_alias);
        if (nf <= 0 && params && params->int_or("default_num_frames", 0) > 0) {
            nf = params->int_or("default_num_frames", 20);
        }
        /* Note: audit_layer3_rig_img.c requires frame < numFrames - 1 whenever numFrames >= 2! */
        int safe_f = ev.requested_frame;
        if (safe_f < 0) safe_f = 0;
        if (nf >= 2) {
            int max_allowed = nf - 2; /* strictly < numFrames - 1 */
            if (safe_f > max_allowed) safe_f = max_allowed;
        } else if (nf == 1) {
            safe_f = 0;
        }
        if (safe_f != ev.requested_frame) clamped_count++;
        ev.clamped_frame = safe_f;

        JsonVal ej = JsonVal::make_obj();
        ej.set("anim_alias", JsonVal::make_str(ev.anim_alias));
        ej.set("num_frames", JsonVal::make_num(nf));
        ej.set("requested_frame", JsonVal::make_num(ev.requested_frame));
        ej.set("clamped_frame", JsonVal::make_num(ev.clamped_frame));
        ej.set("was_clamped", JsonVal::make_bool(ev.clamped_frame != ev.requested_frame));
        ej.set("command", JsonVal::make_str(ev.command));
        ej.set("arg", JsonVal::make_str(ev.arg));
        ev_out.push(std::move(ej));
    }

    recipe.events_configured = true;
    recipe.last_clamped_events = clamped_count;

    int conflicts = 0;
    if (write_decls) {
        if (!wbmd6_emit_md6_pair(bus, mod_dir, salt, recipe, rig, &conflicts, diags)) {
            return false;
        }
    }

    out_res = JsonVal::make_obj();
    out_res.set("event_count", JsonVal::make_num(static_cast<double>(recipe.anim_events.size())));
    out_res.set("clamped_event_count", JsonVal::make_num(clamped_count));
    out_res.set("events", std::move(ev_out));
    out_res.set("cst_conflicts", JsonVal::make_num(conflicts));
    return true;
}

/* ---------------- 1-Click Non-Destructive Full 9-Stage Cook (`cook_actor`) ---------------- */

static bool stage_cook_actor(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                             Md6DocRecipe &recipe, const JsonVal &params,
                             JsonVal &out_res, df_diag_list_t *diags)
{
    LoadedActorRig rig;
    JsonVal s1_res, s2_res, s3_res, s4_res, s5_res, s6_res, s7_res, s8_res, s9_res;

    /* Stage 1: Ingest or load rig */
    bool has_existing_rig = wbmd6_file_exists(wbmd6_join_path(mod_dir, "meshes/" + recipe.actor_name + ".bmd6skl"));
    if (params.get("input_path") || params.get("source_path") || (!has_existing_rig && !recipe.source_path.empty())) {
        if (!wbmd6_stage_ingest_rig(bus, mod_dir, salt, recipe, params, rig, s1_res, diags)) return false;
    } else {
        if (!wbmd6_load_actor_rig(mod_dir, recipe.actor_name, rig, diags)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "WBMD6_COOK_NO_RIG", recipe.actor_name.c_str(), 0,
                        "cook_actor requires an ingested .bmd6skl/.bmd6model or input_path.");
            return false;
        }
        wbmd6_stage_inspect_actor(mod_dir, recipe, rig, s1_res, diags);
    }

    /* Stage 2: Joint budget folding & 8 < nj < 24 -> 24 SIMD padding */
    if (rig.has_skl) {
        if (!wbmd6_stage_fold_joint_budget(bus, mod_dir, salt, recipe, params, rig, s2_res, diags)) return false;
    }

    /* Stage 4: 20-Sphere Living Gore Wounds + Frontal Headshot X-Ray */
    const JsonVal *w_params = params.get("wounds");
    if (!wbmd6_stage_author_wounds(bus, mod_dir, salt, recipe, rig, w_params, true, s4_res, diags)) return false;

    /* Stage 5: Zero-Havok Plain-Text idDeclAF Custom Ragdoll */
    const JsonVal *af_params = params.get("ragdoll_af");
    if (!wbmd6_stage_build_ragdoll_af(bus, mod_dir, salt, recipe, rig, af_params, true, s5_res, diags)) return false;

    /* Stage 7: AnimWeb & Pain/Stagger policy (runs before Stage 9/3 so dizzy-star stripping applies to md6Def!) */
    const JsonVal *aw_params = params.get("animweb");
    if (!stage_build_animweb(bus, mod_dir, salt, recipe, rig, aw_params, true, s7_res, diags)) return false;

    /* Stage 8: 2-Actor Glory Kill / Sync Interaction */
    const JsonVal *sy_params = params.get("sync_interactions");
    if (!stage_author_sync_interaction(bus, mod_dir, salt, recipe, rig, sy_params, true, s8_res, diags)) return false;

    /* Stage 9 & Stage 3: Frame events (clamped < numFrames - 1) + Sockets (+ *_snapeditor.md6 mirror) */
    const JsonVal *ev_params = params.get("anim_events");
    if (!stage_author_anim_events(bus, mod_dir, salt, recipe, rig, ev_params, false, s9_res, diags)) return false;

    JsonVal sock_params = params.get("sockets") ? *params.get("sockets") : JsonVal::make_obj();
    if (params.get("emit_eye_fx_decl")) sock_params.set("emit_eye_fx_decl", *params.get("emit_eye_fx_decl"));
    if (!stage_set_sockets(bus, mod_dir, salt, recipe, rig, sock_params, s3_res, diags)) return false;

    /* Stage 6: Tight SnapMap Editor Bounds & Entity Decls */
    const JsonVal *eb_params = params.get("editor_bounds");
    if (!stage_fit_editor_bounds(bus, mod_dir, salt, recipe, rig, eb_params, true, s6_res, diags)) return false;

    /* Ensure a clean co-op safe Rule-46 scripts/main.lua exists if the mod does not yet have one */
    std::string lua_abs = wbmd6_join_path(mod_dir, "scripts/main.lua");
    if (!wbmd6_file_exists(lua_abs)) {
        std::string lua_txt =
            "api = 1\n"
            "on.map_start(function()\n"
            "    if net.is_host() then\n"
            "        net.set_var(\"actor_ready_" + recipe.actor_name + "\", true)\n"
            "    end\n"
            "end)\n";
        int lc = 0;
        if (!wbmd6_write_cooked_decl(bus, mod_dir, "scripts/main.lua", lua_txt, &lc, diags)) return false;
    }

    out_res = JsonVal::make_obj();
    out_res.set("actor_name", JsonVal::make_str(recipe.actor_name));
    out_res.set("salt", JsonVal::make_str(salt));
    out_res.set("recipe_path", JsonVal::make_str(wbmd6_recipe_rel_path(recipe.actor_name)));
    JsonVal stages = JsonVal::make_obj();
    stages.set("1_ingest_rig", std::move(s1_res));
    stages.set("2_fold_joint_budget", std::move(s2_res));
    stages.set("3_sockets_snapeditor", std::move(s3_res));
    stages.set("4_wounds_headshot_xray", std::move(s4_res));
    stages.set("5_ragdoll_declaf", std::move(s5_res));
    stages.set("6_editor_bounds", std::move(s6_res));
    stages.set("7_animweb_stagger", std::move(s7_res));
    stages.set("8_sync_glory_kill", std::move(s8_res));
    stages.set("9_anim_events", std::move(s9_res));
    out_res.set("stages", std::move(stages));
    return true;
}

/* Discover existing actor stems in .studio/recipes/actors/ or meshes/*.bmd6skl */
static JsonVal list_mod_actors(const char *mod_dir)
{
    std::vector<std::string> names;
    auto add_unique = [&](const std::string &stem) {
        if (stem.empty()) return;
        for (const auto &n : names) if (wbmd6_stricmp(n.c_str(), stem.c_str()) == 0) return;
        names.push_back(stem);
    };

    WIN32_FIND_DATAA fd;
    std::string rec_glob = wbmd6_join_path(mod_dir, ".studio\\recipes\\actors\\*.md6doc.json");
    HANDLE h = FindFirstFileA(rec_glob.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) {
                add_unique(wbmd6_sanitize_stem(fd.cFileName));
            }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }

    std::string skl_glob = wbmd6_join_path(mod_dir, "meshes\\*.bmd6skl");
    h = FindFirstFileA(skl_glob.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) {
                add_unique(wbmd6_sanitize_stem(fd.cFileName));
            }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }

    JsonVal arr = JsonVal::make_arr();
    for (const auto &n : names) arr.push(JsonVal::make_str(n));
    return arr;
}

} /* namespace wbmd6 */

/* ---------------- Public C Entrypoint ---------------- */

extern "C" int df_wb_md6_actors_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                         const char *workbench_id, const char *action, const char *params_json,
                                         char **out_result_json, df_diag_list_t *diags)
{
    (void)core;
    (void)workbench_id;
    if (out_result_json) *out_result_json = nullptr;

    auto emit_json = [&](bool ok, wbmd6::JsonVal payload, const char *err_msg = nullptr) -> int {
        wbmd6::JsonVal env = wbmd6::JsonVal::make_obj();
        env.set("ok", wbmd6::JsonVal::make_bool(ok));
        env.set("workbench", wbmd6::JsonVal::make_str("md6"));
        env.set("action", wbmd6::JsonVal::make_str(action ? action : ""));
        if (err_msg && err_msg[0]) env.set("error", wbmd6::JsonVal::make_str(err_msg));
        env.set("result", std::move(payload));
        std::string s = wbmd6::json_stringify(env, false);
        if (out_result_json) {
            *out_result_json = static_cast<char *>(std::malloc(s.size() + 1u));
            if (*out_result_json) std::memcpy(*out_result_json, s.c_str(), s.size() + 1u);
        }
        return ok ? 1 : 0;
    };

    if (!action || !action[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBMD6_NO_ACTION", "", 0, "Missing action for MD6 Actors workbench.");
        return emit_json(false, wbmd6::JsonVal::make_obj(), "Missing action");
    }

    wbmd6::JsonVal params;
    if (!wbmd6::json_parse(params_json, params) || !params.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBMD6_BAD_JSON", "", 0, "Invalid params_json for MD6 Actors workbench.");
        return emit_json(false, wbmd6::JsonVal::make_obj(), "Invalid params_json");
    }

    std::string salt;
    if (!wbmd6::wbmd6_ensure_mod_scaffold(mod_dir, salt, diags)) {
        return emit_json(false, wbmd6::JsonVal::make_obj(), "Failed to ensure mod.json / .studio scaffold");
    }

    if (wbmd6::wbmd6_stricmp(action, "list_actors") == 0) {
        wbmd6::JsonVal res = wbmd6::JsonVal::make_obj();
        res.set("actors", wbmd6::list_mod_actors(mod_dir));
        res.set("salt", wbmd6::JsonVal::make_str(salt));
        return emit_json(true, std::move(res));
    }

    /* Resolve target actor_name */
    std::string raw_actor = params.str_or("actor_name", params.str_or("name", params.str_or("actor")));
    if (raw_actor.empty()) {
        std::string inp = params.str_or("input_path", params.str_or("source_path"));
        if (!inp.empty()) {
            raw_actor = wbmd6::wbmd6_sanitize_stem(inp);
        } else {
            wbmd6::JsonVal existing = wbmd6::list_mod_actors(mod_dir);
            if (!existing.arr.empty()) raw_actor = existing.arr[0].s;
            else raw_actor = "custom_demon";
        }
    }
    std::string actor_name = wbmd6::wbmd6_sanitize_stem(raw_actor);

    wbmd6::Md6DocRecipe recipe;
    wbmd6::wbmd6_recipe_load(mod_dir, actor_name, recipe);
    recipe.actor_name = actor_name;

    if (wbmd6::wbmd6_stricmp(action, "get_recipe") == 0) {
        wbmd6::JsonVal res = wbmd6::wbmd6_recipe_to_json(recipe);
        res.set("actors", wbmd6::list_mod_actors(mod_dir));
        return emit_json(true, std::move(res));
    }

    wbmd6::LoadedActorRig rig;
    wbmd6::JsonVal stage_res = wbmd6::JsonVal::make_obj();
    bool ok = false;
    bool persist_recipe = true;

    if (wbmd6::wbmd6_stricmp(action, "ingest_rig") == 0) {
        ok = wbmd6::wbmd6_stage_ingest_rig(bus, mod_dir, salt, recipe, params, rig, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "inspect_actor") == 0) {
        persist_recipe = false;
        ok = wbmd6::wbmd6_stage_inspect_actor(mod_dir, recipe, rig, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "fold_joint_budget") == 0) {
        ok = wbmd6::wbmd6_stage_fold_joint_budget(bus, mod_dir, salt, recipe, params, rig, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "set_sockets") == 0) {
        wbmd6::wbmd6_load_actor_rig(mod_dir, actor_name, rig, diags);
        ok = wbmd6::stage_set_sockets(bus, mod_dir, salt, recipe, rig, params, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "author_wounds") == 0) {
        wbmd6::wbmd6_load_actor_rig(mod_dir, actor_name, rig, diags);
        ok = wbmd6::wbmd6_stage_author_wounds(bus, mod_dir, salt, recipe, rig, &params, true, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "check_headshot_occlusion") == 0) {
        wbmd6::wbmd6_load_actor_rig(mod_dir, actor_name, rig, diags);
        ok = wbmd6::wbmd6_stage_check_headshot_occlusion(bus, mod_dir, salt, recipe, rig, params, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "build_ragdoll_af") == 0) {
        wbmd6::wbmd6_load_actor_rig(mod_dir, actor_name, rig, diags);
        ok = wbmd6::wbmd6_stage_build_ragdoll_af(bus, mod_dir, salt, recipe, rig, &params, true, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "fit_editor_bounds") == 0) {
        wbmd6::wbmd6_load_actor_rig(mod_dir, actor_name, rig, diags);
        ok = wbmd6::stage_fit_editor_bounds(bus, mod_dir, salt, recipe, rig, &params, true, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "build_animweb") == 0) {
        wbmd6::wbmd6_load_actor_rig(mod_dir, actor_name, rig, diags);
        ok = wbmd6::stage_build_animweb(bus, mod_dir, salt, recipe, rig, &params, true, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "author_sync_interaction") == 0) {
        wbmd6::wbmd6_load_actor_rig(mod_dir, actor_name, rig, diags);
        ok = wbmd6::stage_author_sync_interaction(bus, mod_dir, salt, recipe, rig, &params, true, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "author_anim_events") == 0) {
        wbmd6::wbmd6_load_actor_rig(mod_dir, actor_name, rig, diags);
        ok = wbmd6::stage_author_anim_events(bus, mod_dir, salt, recipe, rig, &params, true, stage_res, diags);
    } else if (wbmd6::wbmd6_stricmp(action, "cook_actor") == 0) {
        ok = wbmd6::stage_cook_actor(bus, mod_dir, salt, recipe, params, stage_res, diags);
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBMD6_UNKNOWN_ACTION", action, 0,
                    "Unknown MD6Doc Actors workbench action.");
        return emit_json(false, wbmd6::JsonVal::make_obj(), "Unknown MD6Doc Actors action");
    }

    if (ok && persist_recipe) {
        wbmd6::wbmd6_recipe_save(bus, mod_dir, recipe, diags);
    }

    return emit_json(ok, std::move(stage_res), ok ? nullptr : "MD6Doc stage failed");
}
