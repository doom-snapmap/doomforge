/* wbhud_routes.cpp -- Route 2 (DOOM 2016 Native Default HUD Bindings for Weapons, Playable
 * Demons, and Equipment) & Route 3 (Cross-Game Imported UI Element Browser & Importer feeding
 * Route 1 themes and Route 2 native widget icon slots).
 *
 * Product Rule:
 *   - Route 2 mods drive DOOM 2016's stock native HUD widgets on Default HUD via
 *     hud.publish_weapon / hud.publish_demon / hud.publish_equipment without requiring a
 *     Player HUD logic node and without painting scratch 2D HUD primitives.
 *   - Route 3 imports genuine UI elements from DOOM Eternal (Oodle + BIM v21 + cswf + idFont),
 *     DOOM 3 (.pk4), DOOM: The Dark Ages (IDCL v13), and raw SWF (.swf/.bswf) into Rule-46
 *     materials/hud/*.decl, images/hud/*.bimage, player/crosshairs/*.decl, fonts/*.json, and
 *     .studio/huds/*.ui.json.
 * Pure 7-bit ASCII.
 */
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif

#include <windows.h>
#include "wbhud_internal.h"
#include "../../importers/df_importers.h"
#include "../../importers/imp_idcl.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>

namespace wbhud {

namespace {

std::string normalize_native_target_kind(const std::string &raw)
{
    if (_stricmp(raw.c_str(), "demon") == 0 || _stricmp(raw.c_str(), "playable_demon") == 0) return "demon";
    if (_stricmp(raw.c_str(), "equipment") == 0 || _stricmp(raw.c_str(), "gadget") == 0) return "equipment";
    return "weapon";
}

std::string normalize_weapon_hud_mode(const std::string &raw)
{
    if (_stricmp(raw.c_str(), "pool") == 0) return "pool";
    if (_stricmp(raw.c_str(), "heat") == 0) return "heat";
    if (_stricmp(raw.c_str(), "charge") == 0) return "charge";
    if (_stricmp(raw.c_str(), "none") == 0) return "none";
    return "magazine";
}

std::string normalize_equip_slot(const std::string &raw)
{
    if (_stricmp(raw.c_str(), "shoulder") == 0) return "shoulder";
    if (_stricmp(raw.c_str(), "aux") == 0) return "aux";
    return "throwable";
}

std::string make_safe_hud_channel(const std::string &raw, const std::string &slug)
{
    std::string src = raw.empty() ? ("nh_" + slug) : raw;
    std::string out = sanitize_slug(src, "nh_hud");
    if (out.size() > 14u) out.resize(14u);
    while (!out.empty() && out.back() == '_') out.pop_back();
    if (out.empty()) out = "nh_hud";
    return out;
}

std::string escape_lua_str(const std::string &s)
{
    std::string out;
    out.reserve(s.size() + 8u);
    for (unsigned char c : s) {
        if (c == '\\') out += "\\\\";
        else if (c == '"') out += "\\\"";
        else if (c == '\n') out += "\\n";
        else if (c >= 0x20u && c <= 0x7Eu) out.push_back(static_cast<char>(c));
    }
    return out;
}

JVal build_default_demon_abilities()
{
    JVal arr = JVal::make_arr();
    {
        JVal a = JVal::make_obj();
        a.set("id", JVal::make_cstr("axe_wave"));
        a.set("label", JVal::make_cstr("ARGENT WAVE"));
        a.set("icon", JVal::make_cstr(""));
        a.set("slot", JVal::make_int(1));
        a.set("max_charges", JVal::make_int(1));
        a.set("bind_hint", JVal::make_cstr("M2"));
        arr.push(std::move(a));
    }
    {
        JVal a = JVal::make_obj();
        a.set("id", JVal::make_cstr("summon_wolf"));
        a.set("label", JVal::make_cstr("SPIRIT WOLF"));
        a.set("icon", JVal::make_cstr(""));
        a.set("slot", JVal::make_int(2));
        a.set("max_charges", JVal::make_int(1));
        a.set("bind_hint", JVal::make_cstr("G"));
        arr.push(std::move(a));
    }
    return arr;
}

void populate_native_binding_recipe(const std::string &slug, const JVal &existing,
                                    const JVal &incoming, JVal &out)
{
    auto pick_str = [&](const char *k, const char *def_v) -> std::string {
        if (incoming.has(k) && incoming.get(k)->is_str()) return incoming.str_or(k, def_v);
        if (existing.has(k) && existing.get(k)->is_str()) return existing.str_or(k, def_v);
        return def_v ? std::string(def_v) : std::string();
    };
    auto pick_int = [&](const char *k, int64_t def_v) -> int64_t {
        if (incoming.has(k) && incoming.get(k)->is_num()) return incoming.int_or(k, def_v);
        if (existing.has(k) && existing.get(k)->is_num()) return existing.int_or(k, def_v);
        return def_v;
    };
    auto pick_num = [&](const char *k, double def_v) -> double {
        if (incoming.has(k) && incoming.get(k)->is_num()) return incoming.num_or(k, def_v);
        if (existing.has(k) && existing.get(k)->is_num()) return existing.num_or(k, def_v);
        return def_v;
    };
    auto pick_bool = [&](const char *k, bool def_v) -> bool {
        if (incoming.has(k)) return incoming.bool_or(k, def_v);
        if (existing.has(k)) return existing.bool_or(k, def_v);
        return def_v;
    };

    std::string kind = normalize_native_target_kind(pick_str("target_kind", "weapon"));
    std::string def_title = (kind == "demon") ? "MARAUDER" : ((kind == "equipment") ? "FRAG GRENADE" : "HEAVY ASSAULT RIFLE");

    out = JVal::make_obj();
    out.set("schema", JVal::make_cstr("doomforge.native_hud_binding.v1"));
    out.set("name", JVal::make_str(slug));
    out.set("target_kind", JVal::make_str(kind));
    out.set("title", JVal::make_str(pick_str("title", def_title.c_str())));
    std::string ic = pick_str("icon", "");
    if (ic.empty()) ic = pick_str("icon_material", "");
    out.set("icon", JVal::make_str(ic));
    out.set("sync", JVal::make_bool(pick_bool("sync", true)));
    out.set("channel", JVal::make_str(make_safe_hud_channel(pick_str("channel", ""), slug)));

    /* Weapon fields */
    out.set("weapon_decl", JVal::make_str(pick_str("weapon_decl", "weapon/player/heavy_ar")));
    std::string wm = pick_str("weapon_mode", "");
    if (wm.empty()) wm = pick_str("readout_mode", "magazine");
    out.set("weapon_mode", JVal::make_str(normalize_weapon_hud_mode(wm)));
    out.set("clip_size", JVal::make_int(std::clamp<int64_t>(pick_int("clip_size", 30), 1, 999)));
    int64_t rmax = incoming.has("max_reserve") ? pick_int("max_reserve", 180) : pick_int("reserve_max", 180);
    out.set("reserve_max", JVal::make_int(std::clamp<int64_t>(rmax, 0, 9999)));
    out.set("max_charges", JVal::make_int(std::clamp<int64_t>(pick_int("max_charges", 2), 1, 24)));
    out.set("aux_kind", JVal::make_str(pick_str("aux_kind", "")));
    std::string albl = pick_str("aux_label", "");
    if (albl.empty()) albl = pick_str("alt_label", "");
    out.set("aux_label", JVal::make_str(albl));
    out.set("aux_icon", JVal::make_str(pick_str("aux_icon", "")));

    /* Playable demon fields */
    out.set("demon_id", JVal::make_str(sanitize_slug(pick_str("demon_id", slug.c_str()), "marauder")));
    out.set("active_net_var", JVal::make_str(pick_str("active_net_var", "sh_playable")));
    double tdur = incoming.has("rune_duration_s") ? pick_num("rune_duration_s", 45.0) : pick_num("timer_duration", 45.0);
    out.set("timer_duration", JVal::make_num(std::clamp(tdur, 0.0, 3600.0)));
    out.set("status_text", JVal::make_str(pick_str("status_text", "DEMON RUNE")));
    const JVal *ab_in = incoming.get("abilities");
    const JVal *ab_ex = existing.get("abilities");
    if (ab_in && ab_in->is_arr()) out.set("abilities", *ab_in);
    else if (ab_ex && ab_ex->is_arr()) out.set("abilities", *ab_ex);
    else out.set("abilities", build_default_demon_abilities());

    /* Equipment fields */
    out.set("equipment_id", JVal::make_str(sanitize_slug(pick_str("equipment_id", slug.c_str()), "custom_equip")));
    std::string esl = pick_str("equipment_slot", "");
    if (esl.empty()) esl = pick_str("slot", "throwable");
    out.set("equipment_slot", JVal::make_str(normalize_equip_slot(esl)));
    out.set("bind_hint", JVal::make_str(pick_str("bind_hint", "G")));
    double cds = incoming.has("cooldown_s") ? pick_num("cooldown_s", 12.0) : pick_num("cooldown_sec", 12.0);
    out.set("cooldown_sec", JVal::make_num(std::clamp(cds, 0.5, 300.0)));
}

std::string generate_native_binding_lua(const std::string &slug, const JVal &rec)
{
    std::string kind = normalize_native_target_kind(rec.str_or("target_kind", "weapon"));
    std::string title = escape_lua_str(rec.str_or("title", slug.c_str()));
    std::string icon = escape_lua_str(rec.str_or("icon", ""));
    std::string chan = make_safe_hud_channel(rec.str_or("channel", ""), slug);
    bool sync_on = rec.bool_or("sync", true);

    std::string lua;
    lua.reserve(3072);
    lua += "api = 1\n";
    lua += "-- Route 2: DOOM 2016 Native Default HUD binding ('" + slug + "', target = " + kind + ")\n";
    lua += "-- Drives DOOM 2016 native stock widgets on Default HUD; feeds Player HUD themes when selected.\n";
    lua += "local hud = require(\"hud\")\n\n";

    if (kind == "weapon") {
        std::string wdecl = escape_lua_str(rec.str_or("weapon_decl", "weapon/player/heavy_ar"));
        std::string wmode = normalize_weapon_hud_mode(rec.str_or("weapon_mode", "magazine"));
        int64_t clip_sz = rec.int_or("clip_size", 30);
        int64_t res_max = rec.int_or("reserve_max", 180);
        int64_t max_chg = rec.int_or("max_charges", 2);
        std::string aux_kind = escape_lua_str(rec.str_or("aux_kind", ""));
        std::string aux_lbl  = escape_lua_str(rec.str_or("aux_label", ""));
        std::string aux_ico  = escape_lua_str(rec.str_or("aux_icon", ""));

        lua += "local WEAPONS = { \"" + wdecl + "\" }\n\n";
        lua += "hud.publish_weapon(WEAPONS, {\n";
        lua += "    channel = \"" + chan + "\",\n";
        lua += std::string("    sync = ") + (sync_on ? "true" : "false") + ",\n";
        lua += "    state = function(p)\n";
        lua += "        if not p then return nil end\n";
        lua += "        local loaded, cap, reserve = p:weapon_magazine()\n";
        lua += "        local out = {\n";
        lua += "            mode = \"" + wmode + "\",\n";
        lua += "            title = \"" + title + "\",\n";
        if (!icon.empty()) {
            lua += "            icon = \"" + icon + "\",\n";
        }
        if (wmode == "magazine") {
            lua += "            clip = loaded or p:weapon_ammo() or 0,\n";
            lua += "            clip_size = (cap and cap > 0) and cap or " + std::to_string(clip_sz) + ",\n";
            lua += "            reserve = reserve or 0,\n";
            lua += "            reserve_max = " + std::to_string(res_max) + ",\n";
        } else if (wmode == "pool") {
            lua += "            count = loaded or p:weapon_ammo() or 0,\n";
            lua += "            max = " + std::to_string(res_max > 0 ? res_max : 100) + ",\n";
        } else if (wmode == "heat") {
            lua += "            heat = tonumber(p:net_var(\"wpn_heat\")) or 0.0,\n";
            lua += "            overheated = (p:net_var(\"wpn_overheat\") == true),\n";
            lua += "            cooldown_frac = tonumber(p:net_var(\"wpn_cool\")) or 0.0,\n";
        } else if (wmode == "charge") {
            lua += "            charges = tonumber(p:net_var(\"wpn_charges\")) or " + std::to_string(max_chg) + ",\n";
            lua += "            max_charges = " + std::to_string(max_chg) + ",\n";
            lua += "            progress = tonumber(p:net_var(\"wpn_progress\")) or 1.0,\n";
        }
        if (!aux_kind.empty()) {
            lua += "            aux = { kind = \"" + aux_kind + "\", label = \"" + aux_lbl + "\"";
            if (!aux_ico.empty()) lua += ", icon = \"" + aux_ico + "\"";
            lua += ", value = tonumber(p:net_var(\"wpn_aux\")) or 1.0 },\n";
        }
        lua += "        }\n";
        lua += "        return out\n";
        lua += "    end,\n";
        lua += "})\n";
    } else if (kind == "demon") {
        std::string did = escape_lua_str(rec.str_or("demon_id", slug.c_str()));
        std::string nvar = escape_lua_str(rec.str_or("active_net_var", "sh_playable"));
        double tdur = rec.num_or("timer_duration", 45.0);
        std::string stxt = escape_lua_str(rec.str_or("status_text", "DEMON RUNE"));

        lua += "local DEMON_ID = \"" + did + "\"\n\n";
        lua += "local function build_demon_state(p)\n";
        lua += "    if not p or not p:alive() then return nil end\n";
        lua += "    local active = p:net_var(\"" + nvar + "\")\n";
        lua += "    if active ~= DEMON_ID then return nil end\n";
        lua += "    local rem = tonumber(p:net_var(\"sh_playable_rem\")) or " + std::to_string((int)tdur) + "\n";
        lua += "    return {\n";
        lua += "        health = p:health() or 100,\n";
        lua += "        health_max = p:max_health() or 100,\n";
        lua += "        armor = tonumber(p:get(\"playerHealth.components[1].cur\")) or 0,\n";
        lua += "        armor_max = tonumber(p:get(\"playerHealth.components[1].max\")) or 100,\n";
        char tbuf[64];
        std::snprintf(tbuf, sizeof(tbuf), "%.1f", tdur);
        lua += std::string("        timer_remaining = rem,\n        timer_duration = ") + tbuf + ",\n";
        if (!stxt.empty()) lua += "        status_text = \"" + stxt + "\",\n";
        lua += "        abilities = {\n";
        const JVal *abs = rec.get("abilities");
        if (abs && abs->is_arr()) {
            for (size_t i = 0; i < abs->arr.size(); ++i) {
                const JVal &a = abs->arr[i];
                std::string aid = escape_lua_str(sanitize_slug(a.str_or("id", ("ab_" + std::to_string(i)).c_str()), "ability"));
                std::string albl = escape_lua_str(a.str_or("label", aid.c_str()));
                std::string aico = escape_lua_str(a.str_or("icon", ""));
                int64_t slot = a.int_or("slot", (int64_t)(i + 1u));
                int64_t mchg = std::max<int64_t>(1, a.int_or("max_charges", 1));
                std::string bhint = escape_lua_str(a.str_or("bind_hint", ""));
                lua += "            { id = \"" + aid + "\", label = \"" + albl + "\"";
                if (!aico.empty()) lua += ", icon = \"" + aico + "\"";
                lua += ", slot = " + std::to_string(slot) + ", charges = " + std::to_string(mchg) +
                       ", max_charges = " + std::to_string(mchg) + ", progress = 1.0, ready = true, active = false";
                if (!bhint.empty()) lua += ", bind_hint = \"" + bhint + "\"";
                lua += " },\n";
            }
        }
        lua += "        },\n";
        lua += "    }\n";
        lua += "end\n\n";
        lua += "if hud.publish_demon then\n";
        lua += "    hud.publish_demon(DEMON_ID, {\n";
        lua += "        title = \"" + title + "\",\n";
        if (!icon.empty()) lua += "        icon = \"" + icon + "\",\n";
        lua += std::string("        sync = ") + (sync_on ? "true" : "false") + ",\n";
        lua += "        channel = \"" + chan + "\",\n";
        lua += "        state = build_demon_state,\n";
        lua += "    })\n";
        lua += "elseif hud.register_ability then\n";
        lua += "    hud.register_ability(DEMON_ID, function(p)\n";
        lua += "        local st = build_demon_state(p)\n";
        lua += "        if not st then return nil end\n";
        lua += "        return { label = \"" + title + "\"";
        if (!icon.empty()) lua += ", icon = \"" + icon + "\"";
        lua += ", progress = 1.0, ready = true }\n";
        lua += "    end)\n";
        lua += "end\n";
    } else {
        std::string eid = escape_lua_str(rec.str_or("equipment_id", slug.c_str()));
        std::string eslot = normalize_equip_slot(rec.str_or("equipment_slot", "throwable"));
        int64_t mchg = std::max<int64_t>(1, rec.int_or("max_charges", 1));
        std::string bhint = escape_lua_str(rec.str_or("bind_hint", "G"));

        lua += "local EQUIP_ID = \"" + eid + "\"\n\n";
        lua += "local function build_equipment_state(p)\n";
        lua += "    if not p or not p:alive() then return nil end\n";
        lua += "    local chg = tonumber(p:net_var(\"eq_\" .. EQUIP_ID .. \"_chg\")) or " + std::to_string(mchg) + "\n";
        lua += "    local prog = tonumber(p:net_var(\"eq_\" .. EQUIP_ID .. \"_prog\")) or 1.0\n";
        lua += "    return {\n";
        lua += "        charges = chg,\n";
        lua += "        max_charges = " + std::to_string(mchg) + ",\n";
        lua += "        progress = prog,\n";
        lua += "        ready = (chg > 0),\n";
        lua += "        active = false,\n";
        if (!bhint.empty()) lua += "        bind_hint = \"" + bhint + "\",\n";
        lua += "    }\n";
        lua += "end\n\n";
        lua += "if hud.publish_equipment then\n";
        lua += "    hud.publish_equipment(EQUIP_ID, {\n";
        lua += "        label = \"" + title + "\",\n";
        if (!icon.empty()) lua += "        icon = \"" + icon + "\",\n";
        lua += "        slot = \"" + eslot + "\",\n";
        lua += std::string("        sync = ") + (sync_on ? "true" : "false") + ",\n";
        lua += "        channel = \"" + chan + "\",\n";
        lua += "        state = build_equipment_state,\n";
        lua += "    })\n";
        lua += "elseif hud.register_ability then\n";
        lua += "    hud.register_ability(EQUIP_ID, function(p)\n";
        lua += "        local st = build_equipment_state(p)\n";
        lua += "        if not st then return nil end\n";
        lua += "        st.label = \"" + title + "\"\n";
        if (!icon.empty()) lua += "        st.icon = \"" + icon + "\"\n";
        lua += "        return st\n";
        lua += "    end)\n";
        lua += "end\n";
    }
    return lua;
}

} /* namespace */

int action_list_native_bindings(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)params;
    (void)diags;
    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("list_native_bindings"));

    JVal arr = JVal::make_arr();
    if (mod_dir && mod_dir[0]) {
        std::vector<std::string> files;
        list_dir_files_rel(mod_dir, ".studio/recipes/huds", ".native_hud.json", files);
        for (const auto &rf : files) {
            std::string txt;
            JVal doc;
            if (!read_file_text_rel(mod_dir, rf, txt) || !json_parse(txt.c_str(), doc) || !doc.is_obj()) continue;
            std::string nm = doc.str_or("name", "native_binding");
            JVal row = JVal::make_obj();
            row.set("name", JVal::make_str(nm));
            row.set("target_kind", JVal::make_str(doc.str_or("target_kind", "weapon")));
            row.set("title", JVal::make_str(doc.str_or("title", nm.c_str())));
            row.set("icon", JVal::make_str(doc.str_or("icon", "")));
            row.set("recipe_path", JVal::make_str(rf));
            row.set("has_script", JVal::make_bool(file_exists_rel(mod_dir, "scripts/hud_native_" + nm + ".lua")));
            arr.push(std::move(row));
        }
    }
    out_res.set("count", JVal::make_int(static_cast<int64_t>(arr.arr.size())));
    out_res.set("bindings", std::move(arr));
    return 1;
}

int action_inspect_native_binding(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)diags;
    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string slug = sanitize_slug(src.str_or("name", params.str_or("name", "heavy_ar_hud").c_str()), "heavy_ar_hud");
    std::string recipe_rel = ".studio/recipes/huds/" + slug + ".native_hud.json";
    std::string lua_rel = "scripts/hud_native_" + slug + ".lua";

    JVal existing = JVal::make_obj();
    bool has_recipe = false;
    if (mod_dir && mod_dir[0]) {
        std::string txt;
        if (read_file_text_rel(mod_dir, recipe_rel, txt) && json_parse(txt.c_str(), existing)) {
            has_recipe = true;
        }
    }

    JVal recipe;
    populate_native_binding_recipe(slug, existing, src, recipe);
    std::string lua_code = generate_native_binding_lua(slug, recipe);

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("inspect_native_binding"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("has_recipe", JVal::make_bool(has_recipe));
    out_res.set("requires_player_hud_node", JVal::make_bool(false));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("lua_script_path", JVal::make_str(lua_rel));
    out_res.set("generated_lua", JVal::make_str(lua_code));
    out_res.set("recipe", std::move(recipe));
    return 1;
}

int action_save_native_binding(df_coedit_bus_t *bus, const char *mod_dir,
                               const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_NO_MOD_DIR", "", 0,
                    "save_native_binding requires a valid mod_dir.");
        return 0;
    }
    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string slug = sanitize_slug(src.str_or("name", params.str_or("name", "heavy_ar_hud").c_str()), "heavy_ar_hud");
    std::string recipe_rel = ".studio/recipes/huds/" + slug + ".native_hud.json";

    JVal existing = JVal::make_obj();
    std::string txt;
    if (read_file_text_rel(mod_dir, recipe_rel, txt)) json_parse(txt.c_str(), existing);

    JVal recipe;
    populate_native_binding_recipe(slug, existing, src, recipe);
    if (!write_recipe_transactional(bus, mod_dir, recipe_rel, recipe, "wb_hud:save_native_binding", diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("save_native_binding"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("recipe", std::move(recipe));
    return 1;
}

int action_cook_native_hud(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                           const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)core;
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_NO_MOD_DIR", "", 0,
                    "cook_native_hud requires a valid mod_dir.");
        return 0;
    }

    std::string salt = ensure_mod_and_studio(mod_dir, diags);
    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string slug = sanitize_slug(src.str_or("name", params.str_or("name", "heavy_ar_hud").c_str()), "heavy_ar_hud");
    std::string recipe_rel = ".studio/recipes/huds/" + slug + ".native_hud.json";
    std::string lua_rel = "scripts/hud_native_" + slug + ".lua";

    JVal existing = JVal::make_obj();
    std::string txt;
    if (read_file_text_rel(mod_dir, recipe_rel, txt)) json_parse(txt.c_str(), existing);

    JVal recipe;
    populate_native_binding_recipe(slug, existing, src, recipe);
    if (!write_recipe_transactional(bus, mod_dir, recipe_rel, recipe, "wb_hud:cook_native_recipe", diags)) {
        return 0;
    }

    std::string lua_src = generate_native_binding_lua(slug, recipe);
    if (!write_text_transactional(bus, mod_dir, lua_rel, lua_src, "wb_hud:cook_native_lua", diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("cook_native_hud"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("salt", JVal::make_str(salt));
    out_res.set("target_kind", JVal::make_str(recipe.str_or("target_kind", "weapon")));
    out_res.set("requires_player_hud_node", JVal::make_bool(false));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("lua_script_path", JVal::make_str(lua_rel));
    out_res.set("generated_lua", JVal::make_str(lua_src));
    return 1;
}

int action_detect_ui_sources(const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)params;
    (void)diags;
    df_detected_games_t det;
    memset(&det, 0, sizeof(det));
    df_import_detect_installs(&det);

    imp_oodle_info_t oinfo;
    bool oodle_ok = (det.eternal_root[0] != '\0') && imp_oodle_acquire(det.eternal_root, &oinfo, nullptr);

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("detect_ui_sources"));
    out_res.set("eternal_root", JVal::make_cstr(det.eternal_root));
    out_res.set("doom3_root", JVal::make_cstr(det.doom3_root));
    out_res.set("darkages_root", JVal::make_cstr(det.darkages_root));
    out_res.set("doom2016_root", JVal::make_cstr(det.doom2016_root));
    out_res.set("has_eternal", JVal::make_bool(det.eternal_root[0] != '\0'));
    out_res.set("has_doom3", JVal::make_bool(det.doom3_root[0] != '\0'));
    out_res.set("has_darkages", JVal::make_bool(det.darkages_root[0] != '\0'));
    out_res.set("has_doom2016", JVal::make_bool(det.doom2016_root[0] != '\0'));
    out_res.set("eternal_oodle_ready", JVal::make_bool(oodle_ok));

    JVal sources = JVal::make_arr();
    auto push_src = [&](const char *g, const char *rp, bool oodle) {
        JVal row = JVal::make_obj();
        row.set("game", JVal::make_cstr(g));
        row.set("detected", JVal::make_bool(rp && rp[0] != '\0'));
        row.set("root_path", JVal::make_cstr(rp ? rp : ""));
        row.set("oodle_available", JVal::make_bool(oodle));
        sources.push(std::move(row));
    };
    push_src("eternal", det.eternal_root, oodle_ok);
    push_src("doom3", det.doom3_root, false);
    push_src("darkages", det.darkages_root, oodle_ok);
    push_src("stock2016", det.doom2016_root, false);
    out_res.set("sources", std::move(sources));
    return 1;
}

int action_browse_imported_ui(df_core_ctx_t *core, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    std::string game = params.str_or("game", "eternal");
    std::string src_root = params.str_or("source_root", params.str_or("source_path", "").c_str());
    std::string ui_cat = params.str_or("ui_category", params.str_or("category", "").c_str());
    if (_stricmp(ui_cat.c_str(), "all") == 0) ui_cat.clear();
    std::string filter = params.str_or("filter", params.str_or("query", "").c_str());

    char *cat_json = nullptr;
    if (!df_import_list_ui_catalog(core, game.c_str(),
                                   src_root.empty() ? nullptr : src_root.c_str(),
                                   ui_cat.empty() ? nullptr : ui_cat.c_str(),
                                   filter.empty() ? nullptr : filter.c_str(),
                                   &cat_json, diags) || !cat_json) {
        if (cat_json) free(cat_json);
        return 0;
    }

    bool parsed = json_parse(cat_json, out_res);
    free(cat_json);
    if (!parsed) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_CATALOG_PARSE_FAILED", game.c_str(), 0,
                    "Failed to parse UI catalog JSON.");
        return 0;
    }
    out_res.set("action", JVal::make_cstr("browse_imported_ui"));
    return 1;
}

int action_import_ui_element(df_core_ctx_t *core, const char *mod_dir,
                             const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    std::string eff_mod = params.str_or("into_mod_dir", mod_dir ? mod_dir : "");
    if (eff_mod.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_NO_MOD_DIR", "", 0,
                    "import_ui_element requires a valid mod_dir.");
        return 0;
    }
    std::string game = params.str_or("game", "eternal");
    std::string src_root = params.str_or("source_root", params.str_or("source_path", "").c_str());
    std::string asset_id = params.str_or("asset_id", params.str_or("resource_path", params.str_or("id", "").c_str()).c_str());
    std::string as_name = params.str_or("as_name", params.str_or("out_slug", "").c_str());
    int emit_ch = params.bool_or("emit_crosshair_decl", false) ? 1 : 0;

    df_import_ui_req_t req{};
    req.game_kind = game.c_str();
    req.source_root = src_root.empty() ? nullptr : src_root.c_str();
    req.asset_id = asset_id.c_str();
    req.into_mod_dir = eff_mod.c_str();
    req.as_name = as_name.empty() ? nullptr : as_name.c_str();
    req.emit_crosshair_decl = emit_ch;

    df_import_ui_report_t rep{};
    if (!df_import_ui_element(core, &req, &rep, diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("import_ui_element"));
    out_res.set("game", JVal::make_str(game));
    out_res.set("asset_id", JVal::make_str(asset_id));
    out_res.set("ui_category", JVal::make_cstr(rep.ui_category));
    out_res.set("files_written", JVal::make_int(rep.files_written));
    out_res.set("width", JVal::make_int(rep.width));
    out_res.set("height", JVal::make_int(rep.height));
    out_res.set("glyph_count", JVal::make_int(rep.glyph_count));
    out_res.set("dict_count", JVal::make_int(rep.dict_count));
    out_res.set("material_path", JVal::make_cstr(rep.material_path));
    out_res.set("image_rel", JVal::make_cstr(rep.image_rel));
    out_res.set("font_id", JVal::make_cstr(rep.font_id));
    out_res.set("crosshair_rel", JVal::make_cstr(rep.crosshair_rel));
    out_res.set("ui_recipe_rel", JVal::make_cstr(rep.ui_recipe_rel));
    out_res.set("staged_manifest_rel", JVal::make_cstr(rep.staged_manifest_rel));
    return 1;
}

int action_list_mod_ui_elements(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)params;
    (void)diags;
    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("list_mod_ui_elements"));

    JVal mats = JVal::make_arr();
    JVal cross = JVal::make_arr();
    JVal fonts = JVal::make_arr();
    JVal swfs = JVal::make_arr();

    if (mod_dir && mod_dir[0]) {
        std::vector<std::string> mfiles;
        list_dir_files_rel(mod_dir, "materials/hud", ".decl", mfiles);
        for (const auto &mf : mfiles) {
            if (mf.size() > 5u) mats.push(JVal::make_str(mf.substr(0, mf.size() - 5u)));
        }
        std::vector<std::string> cfiles;
        list_dir_files_rel(mod_dir, "player/crosshairs", ".decl", cfiles);
        for (const auto &cf : cfiles) {
            size_t sl = cf.find_last_of('/');
            std::string base = (sl == std::string::npos) ? cf : cf.substr(sl + 1u);
            if (base.size() > 5u) cross.push(JVal::make_str(base.substr(0, base.size() - 5u)));
        }
        std::vector<std::string> ffiles;
        list_dir_files_rel(mod_dir, "fonts", ".json", ffiles);
        for (const auto &ff : ffiles) {
            size_t sl = ff.find_last_of('/');
            std::string base = (sl == std::string::npos) ? ff : ff.substr(sl + 1u);
            if (base.size() > 5u) fonts.push(JVal::make_str(base.substr(0, base.size() - 5u)));
        }
        std::vector<std::string> ufiles;
        list_dir_files_rel(mod_dir, ".studio/huds", ".ui.json", ufiles);
        for (const auto &uf : ufiles) swfs.push(JVal::make_str(uf));
    }

    out_res.set("materials", std::move(mats));
    out_res.set("crosshairs", std::move(cross));
    out_res.set("fonts", std::move(fonts));
    out_res.set("ui_recipes", std::move(swfs));
    return 1;
}

} /* namespace wbhud */
