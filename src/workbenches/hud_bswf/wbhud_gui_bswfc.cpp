/* wbhud_gui_bswfc.cpp -- bswfc (BSW v23 / 0x42535717) Diegetic 3D idGuiEntity Terminal
 * & Interactive Arcade GUI Pipeline.
 * Implements:
 *  - list_guis, inspect_gui, save_gui_recipe (.studio/recipes/guis/<name>.gui.json)
 *  - cook_gui_terminal: declarative .ui.json (vector panels, dynamic EditText bindings,
 *    multi-frame sprite buttons, ActionScript 2 key/click/callback DoAction tags) ->
 *    df_cook_swf (BSW v23 .bswf + 128-aligned FMT_DXT5 .bimage) + placeable Toybox
 *    entities/<name>_terminal.decl (3-way CST merged + transactional undo) +
 *    host-authoritative co-op scripts/gui_<name>.lua (api = 1).
 *  - decompile_bswf: round-trip df_inspect_bswf_file + df_inspect_swf_bimage_file + df_decompile_swf.
 * Owned by Phase 4 Lane 3 (p4-wb-hud-bswfc). Pure 7-bit ASCII.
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

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>

namespace wbhud {

namespace {

std::string normalize_gui_kind(const std::string &raw)
{
    if (_stricmp(raw.c_str(), "keypad") == 0) return "keypad";
    if (_stricmp(raw.c_str(), "arcade_minigame") == 0 || _stricmp(raw.c_str(), "arcade") == 0) return "arcade_minigame";
    if (_stricmp(raw.c_str(), "objective_kiosk") == 0 || _stricmp(raw.c_str(), "kiosk") == 0) return "objective_kiosk";
    return "security_console";
}

JVal build_default_edit_texts(const std::string &kind, const std::string &title)
{
    JVal arr = JVal::make_arr();
    auto add_et = [&](const char *var_name, const std::string &init_txt,
                      double x0, double y0, double x1, double y1,
                      int fh, bool readonly_f, bool border_f, const int col[4]) {
        JVal e = JVal::make_obj();
        e.set("variable", JVal::make_cstr(var_name));
        e.set("initial_text", JVal::make_str(init_txt));
        JVal b = JVal::make_arr();
        b.push(JVal::make_num(x0));
        b.push(JVal::make_num(y0));
        b.push(JVal::make_num(x1));
        b.push(JVal::make_num(y1));
        e.set("bounds", std::move(b));
        e.set("font_height", JVal::make_int(fh));
        e.set("readonly", JVal::make_bool(readonly_f));
        e.set("border", JVal::make_bool(border_f));
        e.set("align", JVal::make_cstr("center"));
        JVal c = JVal::make_arr();
        for (int i = 0; i < 4; ++i) c.push(JVal::make_int(col[i]));
        e.set("color", std::move(c));
        arr.push(std::move(e));
    };

    const int c_hdr[4]  = { 120, 235, 255, 255 };
    const int c_stat[4] = { 110, 255, 170, 255 };
    const int c_sub[4]  = { 255, 195,  80, 255 };

    add_et("g_terminal_title", title, 96.0, 56.0, 1184.0, 128.0, 520, true, false, c_hdr);
    if (kind == "arcade_minigame") {
        add_et("g_arcade_score", "SCORE: 000000  //  COMBO X1", 120.0, 152.0, 1160.0, 224.0, 440, true, true, c_stat);
        add_et("g_arcade_prompt", "PRESS [USE] TO PUNCH TURKEY", 160.0, 248.0, 1120.0, 316.0, 380, true, false, c_sub);
    } else if (kind == "keypad") {
        add_et("g_keypad_pin", "[ _ _ _ _ ]", 320.0, 160.0, 960.0, 244.0, 560, false, true, c_stat);
        add_et("g_terminal_status", "ENTER 4-DIGIT CLEARANCE PIN", 160.0, 262.0, 1120.0, 322.0, 360, true, false, c_sub);
    } else {
        add_et("g_terminal_status", "CLEARANCE LEVEL 4 // LOCKDOWN ACTIVE", 120.0, 156.0, 1160.0, 224.0, 420, true, true, c_stat);
        add_et("g_terminal_prompt", "SELECT ACTION TO OVERRIDE BULKHEAD", 160.0, 244.0, 1120.0, 308.0, 360, true, false, c_sub);
    }
    return arr;
}

JVal build_default_buttons(const std::string &kind)
{
    JVal arr = JVal::make_arr();
    auto add_btn = [&](const char *inst_name, const char *label, const char *callback,
                       const char *cmd_arg, const char *sfx, double x, double y, double w, double h,
                       const int rgba[4]) {
        JVal b = JVal::make_obj();
        b.set("name", JVal::make_cstr(inst_name));
        b.set("label", JVal::make_cstr(label));
        b.set("callback", JVal::make_cstr(callback));
        b.set("command_arg", JVal::make_cstr(cmd_arg));
        b.set("sound_event", JVal::make_cstr(sfx));
        b.set("x", JVal::make_num(x));
        b.set("y", JVal::make_num(y));
        b.set("w", JVal::make_num(w));
        b.set("h", JVal::make_num(h));
        JVal c = JVal::make_arr();
        for (int i = 0; i < 4; ++i) c.push(JVal::make_int(rgba[i]));
        b.set("color", std::move(c));
        arr.push(std::move(b));
    };

    const int c_pri[4] = {  44, 198, 140, 235 };
    const int c_sec[4] = { 215,  96,  48, 235 };

    if (kind == "arcade_minigame") {
        add_btn("btn_punch", "SUPER PUNCH!", "ShowGui_AcceptCallback", "arcade_hit",
                "play_ui_arcade_hit", 240.0, 460.0, 360.0, 112.0, c_pri);
        add_btn("btn_cashout", "INSERT COIN / RESET", "ShowGui_CancelCallback", "arcade_reset",
                "play_ui_select", 680.0, 460.0, 360.0, 112.0, c_sec);
    } else {
        add_btn("btn_accept", "AUTHORIZE OVERRIDE", "ShowGui_AcceptCallback", "unlock_override",
                "play_ui_confirm", 220.0, 470.0, 380.0, 104.0, c_pri);
        add_btn("btn_cancel", "ENGAGE LOCKDOWN", "ShowGui_CancelCallback", "engage_lockdown",
                "play_ui_back", 680.0, 470.0, 380.0, 104.0, c_sec);
    }
    return arr;
}

void populate_gui_recipe(const std::string &slug, const JVal &existing, const JVal &incoming, JVal &out)
{
    auto pick_str = [&](const char *k, const char *def_v) -> std::string {
        if (incoming.has(k) && incoming.get(k)->is_str()) return incoming.str_or(k, def_v);
        if (existing.has(k) && existing.get(k)->is_str()) return existing.str_or(k, def_v);
        return def_v ? std::string(def_v) : std::string();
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

    std::string kind = normalize_gui_kind(pick_str("terminal_kind", "security_console"));
    std::string title = pick_str("title", "UAC Lazarus Security Console");

    out = JVal::make_obj();
    out.set("schema", JVal::make_cstr("doomforge.gui_recipe.v1"));
    out.set("name", JVal::make_str(slug));
    out.set("title", JVal::make_str(title));
    out.set("description", JVal::make_str(pick_str("description", "Interactive 3D BSW v23 diegetic terminal console.")));
    out.set("terminal_kind", JVal::make_str(kind));
    out.set("frame_width", JVal::make_num(std::clamp(pick_num("frame_width", 1280.0), 256.0, 3840.0)));
    out.set("frame_height", JVal::make_num(std::clamp(pick_num("frame_height", 720.0), 256.0, 2160.0)));
    out.set("frame_rate", JVal::make_num(std::clamp(pick_num("frame_rate", 60.0), 12.0, 120.0)));
    out.set("world_width", JVal::make_num(std::clamp(pick_num("world_width", 48.0), 4.0, 512.0)));
    out.set("world_height", JVal::make_num(std::clamp(pick_num("world_height", 27.0), 4.0, 512.0)));
    out.set("visor_z_depth", JVal::make_num(std::clamp(pick_num("visor_z_depth", 0.0), -256.0, 256.0)));
    out.set("health", JVal::make_int(static_cast<int64_t>(std::clamp(pick_num("health", 250.0), 1.0, 50000.0))));
    out.set("toybox", JVal::make_bool(pick_bool("toybox", true)));
    out.set("coop_host_authoritative", JVal::make_bool(pick_bool("coop_host_authoritative", true)));

    const JVal *et_in = incoming.get("edit_texts");
    const JVal *et_ex = existing.get("edit_texts");
    if (et_in && et_in->is_arr() && !et_in->arr.empty()) out.set("edit_texts", *et_in);
    else if (et_ex && et_ex->is_arr() && !et_ex->arr.empty()) out.set("edit_texts", *et_ex);
    else out.set("edit_texts", build_default_edit_texts(kind, title));

    const JVal *bt_in = incoming.get("buttons");
    const JVal *bt_ex = existing.get("buttons");
    if (bt_in && bt_in->is_arr() && !bt_in->arr.empty()) out.set("buttons", *bt_in);
    else if (bt_ex && bt_ex->is_arr() && !bt_ex->arr.empty()) out.set("buttons", *bt_ex);
    else out.set("buttons", build_default_buttons(kind));
}

/* Build declarative .ui.json for df_cook_swf -> BSW v23 (0x42535717) .bswf + 128-aligned FMT_DXT5 .bimage */
JVal build_terminal_ui_json(const JVal &recipe)
{
    const double fw = recipe.num_or("frame_width", 1280.0);
    const double fh = recipe.num_or("frame_height", 720.0);
    const double fps = recipe.num_or("frame_rate", 60.0);
    const double z_depth = recipe.num_or("visor_z_depth", 0.0);

    JVal root = JVal::make_obj();
    root.set("format", JVal::make_cstr("doom2016_bsw_v23"));
    root.set("timestamp", JVal::make_int(20160513));
    root.set("frame_width", JVal::make_num(fw));
    root.set("frame_height", JVal::make_num(fh));
    root.set("frame_rate", JVal::make_num(fps));

    /* 1. Embedded UAC scanline header emblem image (kind = 1 -> packed into 128-aligned FMT_DXT5 .bimage) */
    JVal images = JVal::make_arr();
    {
        JVal im = JVal::make_obj();
        im.set("id", JVal::make_int(1));
        im.set("material", JVal::make_cstr("."));
        im.set("width", JVal::make_int(32));
        im.set("height", JVal::make_int(16));
        JVal px = JVal::make_arr();
        for (int y = 0; y < 16; ++y) {
            for (int x = 0; x < 32; ++x) {
                bool scan = ((y & 1) == 0);
                bool bar = (x < 4 || x >= 28 || y < 2 || y >= 14);
                px.push(JVal::make_int(bar ? 72 : 24));
                px.push(JVal::make_int(bar ? 228 : (scan ? 150 : 105)));
                px.push(JVal::make_int(bar ? 255 : (scan ? 220 : 170)));
                px.push(JVal::make_int(255));
            }
        }
        im.set("pixels_rgba", std::move(px));
        images.push(std::move(im));
    }
    root.set("images", std::move(images));

    /* 2. Embedded BSW v23 vector font (kind = 5) so EditText & Static Text reference valid font_id = 2 */
    JVal fonts = JVal::make_arr();
    {
        JVal fn = JVal::make_obj();
        fn.set("id", JVal::make_int(2));
        fn.set("name", JVal::make_cstr("Eurostileconreg"));
        fn.set("ascent", JVal::make_int(800));
        fn.set("descent", JVal::make_int(200));
        fn.set("leading", JVal::make_int(100));
        JVal glyphs = JVal::make_arr();
        for (int cp = 32; cp <= 90; ++cp) {
            JVal gl = JVal::make_obj();
            gl.set("code", JVal::make_int(cp));
            gl.set("advance", JVal::make_int(cp == 32 ? 280 : 540));
            if (cp != 32) {
                JVal vs = JVal::make_arr();
                auto pt = [](double x, double y) {
                    JVal p = JVal::make_arr();
                    p.push(JVal::make_num(x));
                    p.push(JVal::make_num(y));
                    return p;
                };
                vs.push(pt(40.0, -720.0));
                vs.push(pt(460.0, -720.0));
                vs.push(pt(460.0, 0.0));
                vs.push(pt(40.0, 0.0));
                gl.set("verts", std::move(vs));
                JVal ix = JVal::make_arr();
                ix.push(JVal::make_int(0)); ix.push(JVal::make_int(2)); ix.push(JVal::make_int(1));
                ix.push(JVal::make_int(0)); ix.push(JVal::make_int(3)); ix.push(JVal::make_int(2));
                gl.set("indices", std::move(ix));
            }
            glyphs.push(std::move(gl));
        }
        fn.set("glyphs", std::move(glyphs));
        fonts.push(std::move(fn));
    }
    root.set("fonts", std::move(fonts));

    JVal shapes = JVal::make_arr();
    JVal edit_texts = JVal::make_arr();
    JVal sprites = JVal::make_arr();
    JVal main_cmds = JVal::make_arr();

    int next_id = 3;
    int next_depth = 1;

    /* 3. Main Bezel & Screen Background Shape (id = 3) with bitmap header quad */
    const int bezel_id = next_id++;
    {
        JVal sh = JVal::make_obj();
        sh.set("id", JVal::make_int(bezel_id));
        JVal rects = JVal::make_arr();
        auto make_rect = [](double x, double y, double w, double h, int r, int g, int b, int a) {
            JVal ro = JVal::make_obj();
            ro.set("x", JVal::make_num(x));
            ro.set("y", JVal::make_num(y));
            ro.set("w", JVal::make_num(w));
            ro.set("h", JVal::make_num(h));
            JVal c = JVal::make_arr();
            c.push(JVal::make_int(r)); c.push(JVal::make_int(g));
            c.push(JVal::make_int(b)); c.push(JVal::make_int(a));
            ro.set("color", std::move(c));
            return ro;
        };
        rects.push(make_rect(16.0, 16.0, fw - 32.0, fh - 32.0, 12, 22, 34, 240));
        rects.push(make_rect(36.0, 36.0, fw - 72.0, 100.0, 22, 54, 78, 235));
        rects.push(make_rect(36.0, 148.0, fw - 72.0, fh - 184.0, 16, 32, 48, 225));
        sh.set("rects", std::move(rects));

        JVal bqs = JVal::make_arr();
        JVal bq = JVal::make_obj();
        bq.set("bitmap_id", JVal::make_int(1));
        bq.set("x", JVal::make_num(48.0));
        bq.set("y", JVal::make_num(54.0));
        bq.set("w", JVal::make_num(128.0));
        bq.set("h", JVal::make_num(64.0));
        bqs.push(std::move(bq));
        sh.set("bitmap_quads", std::move(bqs));
        shapes.push(std::move(sh));

        JVal pc = JVal::make_obj();
        pc.set("tag", JVal::make_int(26)); /* PlaceObject2 */
        pc.set("depth", JVal::make_int(next_depth++));
        pc.set("character_id", JVal::make_int(bezel_id));
        pc.set("name", JVal::make_cstr("panel_bezel"));
        pc.set("x", JVal::make_num(0.0));
        pc.set("y", JVal::make_num(0.0));
        main_cmds.push(std::move(pc));
    }

    /* 4. Dynamic EditText Bindings (kind = 7) */
    const JVal *ets_in = recipe.get("edit_texts");
    if (ets_in && ets_in->is_arr()) {
        for (size_t i = 0; i < ets_in->arr.size(); ++i) {
            const JVal &src_et = ets_in->arr[i];
            if (!src_et.is_obj()) continue;
            int et_id = next_id++;
            JVal et = JVal::make_obj();
            et.set("id", JVal::make_int(et_id));
            et.set("font_id", JVal::make_int(2));
            et.set("font_height", JVal::make_int(src_et.int_or("font_height", 420)));
            et.set("variable", JVal::make_str(src_et.str_or("variable", ("g_field_" + std::to_string(i)).c_str())));
            et.set("initial_text", JVal::make_str(src_et.str_or("initial_text", "READY")));
            et.set("readonly", JVal::make_bool(src_et.bool_or("readonly", true)));
            et.set("border", JVal::make_bool(src_et.bool_or("border", false)));
            et.set("word_wrap", JVal::make_bool(src_et.bool_or("word_wrap", true)));
            et.set("align", JVal::make_str(src_et.str_or("align", "center")));
            if (const JVal *b = src_et.get("bounds"); b && b->is_arr() && b->arr.size() == 4u) {
                et.set("bounds", *b);
            } else {
                JVal def_b = JVal::make_arr();
                def_b.push(JVal::make_num(120.0));
                def_b.push(JVal::make_num(160.0 + static_cast<double>(i) * 84.0));
                def_b.push(JVal::make_num(fw - 120.0));
                def_b.push(JVal::make_num(224.0 + static_cast<double>(i) * 84.0));
                et.set("bounds", std::move(def_b));
            }
            if (const JVal *c = src_et.get("color"); c && c->is_arr() && c->arr.size() >= 3u) {
                et.set("color", *c);
            } else {
                JVal def_c = JVal::make_arr();
                def_c.push(JVal::make_int(120)); def_c.push(JVal::make_int(240));
                def_c.push(JVal::make_int(255)); def_c.push(JVal::make_int(255));
                et.set("color", std::move(def_c));
            }
            std::string inst_name = "txt_" + sanitize_slug(src_et.str_or("variable", ("field_" + std::to_string(i)).c_str()), "field");
            edit_texts.push(std::move(et));

            JVal pc = JVal::make_obj();
            pc.set("tag", JVal::make_int(26));
            pc.set("depth", JVal::make_int(next_depth++));
            pc.set("character_id", JVal::make_int(et_id));
            pc.set("name", JVal::make_str(inst_name));
            pc.set("x", JVal::make_num(0.0));
            pc.set("y", JVal::make_num(0.0));
            main_cmds.push(std::move(pc));
        }
    }

    /* 5. Multi-Frame Interactive Button Sprites (kind = 4: frames "up", "over", "down" + DoAction AS2 tags!) */
    const JVal *btns_in = recipe.get("buttons");
    if (btns_in && btns_in->is_arr()) {
        for (size_t i = 0; i < btns_in->arr.size(); ++i) {
            const JVal &b = btns_in->arr[i];
            if (!b.is_obj()) continue;

            double bw = std::max(32.0, b.num_or("w", 320.0));
            double bh = std::max(24.0, b.num_or("h", 96.0));
            double bx = b.num_or("x", 180.0 + static_cast<double>(i) * 420.0);
            double by = b.num_or("y", 470.0);

            int base_rgb[4] = { 44, 198, 140, 235 };
            if (const JVal *c = b.get("color"); c && c->is_arr() && c->arr.size() >= 3u) {
                base_rgb[0] = static_cast<int>(std::clamp<int64_t>(static_cast<int64_t>(c->arr[0].num), 0, 255));
                base_rgb[1] = static_cast<int>(std::clamp<int64_t>(static_cast<int64_t>(c->arr[1].num), 0, 255));
                base_rgb[2] = static_cast<int>(std::clamp<int64_t>(static_cast<int64_t>(c->arr[2].num), 0, 255));
                base_rgb[3] = (c->arr.size() >= 4u)
                    ? static_cast<int>(std::clamp<int64_t>(static_cast<int64_t>(c->arr[3].num), 0, 255))
                    : 235;
            }

            int state_shape_ids[3] = { 0, 0, 0 };
            const double mults[3] = { 0.85, 1.15, 0.60 };
            for (int st = 0; st < 3; ++st) {
                state_shape_ids[st] = next_id++;
                JVal sh = JVal::make_obj();
                sh.set("id", JVal::make_int(state_shape_ids[st]));
                JVal rects = JVal::make_arr();
                JVal ro = JVal::make_obj();
                ro.set("x", JVal::make_num(0.0));
                ro.set("y", JVal::make_num(0.0));
                ro.set("w", JVal::make_num(bw));
                ro.set("h", JVal::make_num(bh));
                JVal rc = JVal::make_arr();
                rc.push(JVal::make_int(std::clamp(static_cast<int>(base_rgb[0] * mults[st]), 0, 255)));
                rc.push(JVal::make_int(std::clamp(static_cast<int>(base_rgb[1] * mults[st]), 0, 255)));
                rc.push(JVal::make_int(std::clamp(static_cast<int>(base_rgb[2] * mults[st]), 0, 255)));
                rc.push(JVal::make_int(base_rgb[3]));
                ro.set("color", std::move(rc));
                rects.push(std::move(ro));
                sh.set("rects", std::move(rects));
                shapes.push(std::move(sh));
            }

            int sp_id = next_id++;
            JVal sp = JVal::make_obj();
            sp.set("id", JVal::make_int(sp_id));

            std::string cb_name = b.str_or("callback", "ShowGui_AcceptCallback");
            std::string cmd_arg = b.str_or("command_arg", "activate");
            std::string sfx_ev  = b.str_or("sound_event", "play_ui_confirm");

            JVal frames = JVal::make_arr();
            static const char *const kStateLabels[3] = { "up", "over", "down" };
            for (int st = 0; st < 3; ++st) {
                JVal fo = JVal::make_obj();
                fo.set("label", JVal::make_cstr(kStateLabels[st]));
                JVal fcmds = JVal::make_arr();
                if (st > 0) {
                    JVal rm = JVal::make_obj();
                    rm.set("tag", JVal::make_int(28)); /* RemoveObject2 */
                    rm.set("depth", JVal::make_int(1));
                    fcmds.push(std::move(rm));
                }
                {
                    JVal pl = JVal::make_obj();
                    pl.set("tag", JVal::make_int(26)); /* PlaceObject2 */
                    pl.set("depth", JVal::make_int(1));
                    pl.set("character_id", JVal::make_int(state_shape_ids[st]));
                    pl.set("x", JVal::make_num(0.0));
                    pl.set("y", JVal::make_num(0.0));
                    fcmds.push(std::move(pl));
                }
                {
                    /* Tag 12 DoAction AS2 state handler */
                    JVal da = JVal::make_obj();
                    da.set("tag", JVal::make_int(12));
                    JVal acts = JVal::make_arr();
                    if (st == 2) {
                        /* "down" click state plays UI SFX & fires idGuiEntity callback! */
                        JVal ps = JVal::make_obj();
                        ps.set("op", JVal::make_cstr("play_sound"));
                        ps.set("event", JVal::make_str(sfx_ev));
                        acts.push(std::move(ps));

                        JVal cb = JVal::make_obj();
                        cb.set("op", JVal::make_cstr("gui_callback"));
                        cb.set("callback", JVal::make_str(cb_name));
                        JVal args = JVal::make_arr();
                        args.push(JVal::make_str(cmd_arg));
                        cb.set("args", std::move(args));
                        acts.push(std::move(cb));
                    }
                    JVal st_op = JVal::make_obj();
                    st_op.set("op", JVal::make_cstr("stop"));
                    acts.push(std::move(st_op));
                    da.set("actions", std::move(acts));
                    fcmds.push(std::move(da));
                }
                fo.set("commands", std::move(fcmds));
                frames.push(std::move(fo));
            }
            sp.set("frames", std::move(frames));
            sprites.push(std::move(sp));

            std::string btn_inst = sanitize_slug(b.str_or("name", ("btn_" + std::to_string(i)).c_str()), "btn");
            JVal pc = JVal::make_obj();
            pc.set("tag", JVal::make_int(70)); /* PlaceObject3 for interactive button MovieClip */
            pc.set("depth", JVal::make_int(next_depth++));
            pc.set("character_id", JVal::make_int(sp_id));
            pc.set("name", JVal::make_str(btn_inst));
            pc.set("x", JVal::make_num(bx));
            pc.set("y", JVal::make_num(by));
            main_cmds.push(std::move(pc));
        }
    }

    /* 6. Root main_sprite Tag 12 DoAction (3D _z depth + key/click ready callback + stop) */
    {
        JVal da = JVal::make_obj();
        da.set("tag", JVal::make_int(12));
        JVal acts = JVal::make_arr();

        JVal sz = JVal::make_obj();
        sz.set("op", JVal::make_cstr("set_z"));
        sz.set("target", JVal::make_cstr("_root"));
        sz.set("z", JVal::make_num(z_depth));
        acts.push(std::move(sz));

        JVal rdy = JVal::make_obj();
        rdy.set("op", JVal::make_cstr("gui_callback"));
        rdy.set("callback", JVal::make_cstr("ShowGui_ReadyCallback"));
        JVal args = JVal::make_arr();
        args.push(JVal::make_str(recipe.str_or("name", "terminal")));
        rdy.set("args", std::move(args));
        acts.push(std::move(rdy));

        JVal st_op = JVal::make_obj();
        st_op.set("op", JVal::make_cstr("stop"));
        acts.push(std::move(st_op));

        da.set("actions", std::move(acts));
        main_cmds.push(std::move(da));
    }

    root.set("shapes", std::move(shapes));
    root.set("edit_texts", std::move(edit_texts));
    root.set("sprites", std::move(sprites));

    JVal main_sp = JVal::make_obj();
    main_sp.set("frame_count", JVal::make_int(1));
    JVal flbls = JVal::make_arr();
    {
        JVal fl = JVal::make_obj();
        fl.set("frame", JVal::make_int(1));
        fl.set("label", JVal::make_cstr("interactive_idle"));
        flbls.push(std::move(fl));
    }
    main_sp.set("frame_labels", std::move(flbls));
    main_sp.set("commands", std::move(main_cmds));

    JVal inits = JVal::make_arr();
    {
        JVal ia = JVal::make_obj();
        JVal acts = JVal::make_arr();
        JVal sp_prop = JVal::make_obj();
        sp_prop.set("op", JVal::make_cstr("set_prop"));
        sp_prop.set("target", JVal::make_cstr("_root"));
        sp_prop.set("member", JVal::make_cstr("focusEnabled"));
        sp_prop.set("value", JVal::make_bool(true));
        acts.push(std::move(sp_prop));
        ia.set("actions", std::move(acts));
        inits.push(std::move(ia));
    }
    main_sp.set("do_init_actions", std::move(inits));
    root.set("main_sprite", std::move(main_sp));
    return root;
}

std::string generate_gui_coop_lua(const std::string &slug, const JVal &recipe)
{
    std::string kind = recipe.str_or("terminal_kind", "security_console");
    std::string title = escape_decl_str(recipe.str_or("title", "UAC Security Console"));
    std::string var_state = "gui_" + slug + "_state";
    std::string var_score = "gui_" + slug + "_count";
    std::string msg_chan  = "gui_" + slug + "_cmd";

    std::string lua;
    lua.reserve(3072);
    lua += "api = 1\n";
    lua += "-- Host-authoritative Co-op 3D BSW v23 idGuiEntity interaction controller for '" + slug + "'\n";
    lua += "local TERMINAL_SLUG  = \"" + slug + "\"\n";
    lua += "local TERMINAL_TITLE = \"" + title + "\"\n";
    lua += "local TERMINAL_KIND  = \"" + kind + "\"\n";
    lua += "local VAR_STATE = \"" + var_state + "\"\n";
    lua += "local VAR_COUNT = \"" + var_score + "\"\n";
    lua += "local MSG_CHAN  = \"" + msg_chan + "\"\n\n";

    lua +=
        "local function host_apply_command(cmd)\n"
        "    if not (net and net.is_host and net.is_host()) then\n"
        "        return\n"
        "    end\n"
        "    local n = (net.var(VAR_COUNT) or 0) + 1\n"
        "    net.set_var(VAR_COUNT, n)\n"
        "    if cmd == \"engage_lockdown\" or cmd == \"arcade_reset\" then\n"
        "        net.set_var(VAR_STATE, \"LOCKED\")\n"
        "    else\n"
        "        net.set_var(VAR_STATE, \"UNLOCKED\")\n"
        "    end\n"
        "end\n\n"
        "on.map_start(function()\n"
        "    if net and net.is_host and net.is_host() then\n"
        "        net.set_var(VAR_STATE, \"READY\")\n"
        "        net.set_var(VAR_COUNT, 0)\n"
        "    end\n"
        "end)\n\n"
        "if net and net.on then\n"
        "    net.on(MSG_CHAN, function(_peer, cmd)\n"
        "        if net.is_host() then\n"
        "            host_apply_command(tostring(cmd or \"activate\"))\n"
        "        end\n"
        "    end)\n"
        "end\n\n"
        "local function request_terminal_action(cmd)\n"
        "    if net and net.is_host and net.is_host() then\n"
        "        host_apply_command(cmd)\n"
        "    elseif net and net.send_host then\n"
        "        net.send_host(MSG_CHAN, cmd)\n"
        "    end\n"
        "end\n\n"
        "local g_terminal_movie = nil\n\n"
        "on.map_start(function()\n"
        "    if ui and type(ui.movie) == \"function\" then\n"
        "        local ok, mv = pcall(ui.movie, TERMINAL_SLUG)\n"
        "        if ok and (type(mv) == \"table\" or type(mv) == \"userdata\") then g_terminal_movie = mv end\n"
        "    end\n"
        "end)\n\n"
        "on.tick(function()\n"
        "    local st = (net and net.var and net.var(VAR_STATE)) or \"READY\"\n"
        "    local cnt = (net and net.var and net.var(VAR_COUNT)) or 0\n"
        "    if (type(g_terminal_movie) == \"table\" or type(g_terminal_movie) == \"userdata\") and g_terminal_movie.set_value then\n"
        "        g_terminal_movie:set_value(\"terminal_state\", tostring(st))\n"
        "        g_terminal_movie:set_value(\"activation_count\", tonumber(cnt) or 0)\n"
        "    end\n"
        "end)\n\n"
        "return {\n"
        "    trigger = request_terminal_action,\n"
        "    kind = TERMINAL_KIND,\n"
        "}\n";
    return lua;
}

JVal bswf_info_to_json(const df_bswf_info_t &info)
{
    JVal o = JVal::make_obj();
    char mhex[16];
    std::snprintf(mhex, sizeof(mhex), "0x%08X", info.magic);
    o.set("magic", JVal::make_int(info.magic));
    o.set("magic_hex", JVal::make_cstr(mhex));
    o.set("timestamp", JVal::make_int(info.timestamp));
    o.set("frame_width", JVal::make_num(info.frame_width));
    o.set("frame_height", JVal::make_num(info.frame_height));
    o.set("frame_rate_raw", JVal::make_int(info.frame_rate_raw));
    o.set("frame_rate", JVal::make_num(static_cast<double>(info.frame_rate_raw) / 256.0));
    o.set("pack_image_width", JVal::make_int(info.pack_image_width));
    o.set("pack_image_height", JVal::make_int(info.pack_image_height));
    o.set("main_frame_count", JVal::make_int(info.main_frame_count));
    o.set("main_label_count", JVal::make_int(info.main_label_count));
    o.set("main_command_count", JVal::make_int(info.main_command_count));
    o.set("main_init_action_count", JVal::make_int(info.main_init_action_count));
    o.set("dict_count", JVal::make_int(info.dict_count));
    o.set("count_images", JVal::make_int(info.count_images));
    o.set("count_shapes", JVal::make_int(info.count_shapes));
    o.set("count_morphs", JVal::make_int(info.count_morphs));
    o.set("count_sprites", JVal::make_int(info.count_sprites));
    o.set("count_fonts", JVal::make_int(info.count_fonts));
    o.set("count_texts", JVal::make_int(info.count_texts));
    o.set("count_edittexts", JVal::make_int(info.count_edittexts));
    return o;
}

JVal swf_bimage_info_to_json(const df_swf_bimage_info_t &bi)
{
    JVal o = JVal::make_obj();
    o.set("magic", JVal::make_int(bi.magic));
    o.set("width", JVal::make_int(bi.width));
    o.set("height", JVal::make_int(bi.height));
    o.set("mip_count", JVal::make_int(bi.mip_count));
    o.set("format", JVal::make_int(bi.format));
    o.set("is_dxt5", JVal::make_bool(bi.format == DF_BIM_FMT_DXT5));
    o.set("width_128_aligned", JVal::make_bool(bi.width > 0u && (bi.width % 128u) == 0u));
    o.set("mip0_data_size", JVal::make_int(bi.mip0_data_size));
    return o;
}

} /* namespace */

int action_list_guis(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)params;
    (void)diags;
    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("list_guis"));

    std::map<std::string, JVal> items;
    if (mod_dir && mod_dir[0]) {
        std::vector<std::string> rec_files;
        list_dir_files_rel(mod_dir, ".studio/recipes/guis", ".gui.json", rec_files);
        for (const auto &rf : rec_files) {
            std::string txt;
            JVal rec;
            if (read_file_text_rel(mod_dir, rf, txt) && json_parse(txt.c_str(), rec)) {
                std::string nm = sanitize_slug(rec.str_or("name", "uac_console"), "uac_console");
                JVal row = JVal::make_obj();
                row.set("name", JVal::make_str(nm));
                row.set("title", JVal::make_str(rec.str_or("title", nm.c_str())));
                row.set("terminal_kind", JVal::make_str(rec.str_or("terminal_kind", "security_console")));
                row.set("recipe_path", JVal::make_str(rf));
                row.set("has_bswf", JVal::make_bool(file_exists_rel(mod_dir, "movies/" + nm + ".bswf")));
                row.set("has_entity_decl", JVal::make_bool(file_exists_rel(mod_dir, "entities/" + nm + "_terminal.decl")));
                items[nm] = std::move(row);
            }
        }

        std::vector<std::string> bswf_files;
        list_dir_files_rel(mod_dir, "movies", ".bswf", bswf_files);
        for (const auto &bf : bswf_files) {
            size_t sl = bf.find_last_of('/');
            std::string base = (sl == std::string::npos) ? bf : bf.substr(sl + 1u);
            std::string nm = base.substr(0, base.size() - 5u);
            if (items.find(nm) == items.end()) {
                JVal row = JVal::make_obj();
                row.set("name", JVal::make_str(nm));
                row.set("title", JVal::make_str(nm));
                row.set("terminal_kind", JVal::make_cstr("bswf_movie"));
                row.set("bswf_path", JVal::make_str(bf));
                row.set("has_bswf", JVal::make_bool(true));
                row.set("has_entity_decl", JVal::make_bool(file_exists_rel(mod_dir, "entities/" + nm + "_terminal.decl")));
                items[nm] = std::move(row);
            }
        }
    }

    JVal arr = JVal::make_arr();
    for (auto &kv : items) arr.push(std::move(kv.second));
    out_res.set("count", JVal::make_int(static_cast<int64_t>(arr.arr.size())));
    out_res.set("guis", std::move(arr));
    return 1;
}

int action_inspect_gui(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    std::string slug = sanitize_slug(params.str_or("name", params.str_or("gui_name", "uac_console")), "uac_console");
    std::string recipe_rel = ".studio/recipes/guis/" + slug + ".gui.json";
    std::string bswf_rel = "movies/" + slug + ".bswf";
    std::string bimage_rel = "movies/" + slug + ".bimage";
    std::string decl_rel = "entities/" + slug + "_terminal.decl";

    JVal existing = JVal::make_obj();
    bool has_recipe = false;
    if (mod_dir && mod_dir[0]) {
        std::string rtxt;
        if (read_file_text_rel(mod_dir, recipe_rel, rtxt) && json_parse(rtxt.c_str(), existing)) {
            has_recipe = true;
        }
    }

    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    JVal recipe;
    populate_gui_recipe(slug, existing, src, recipe);

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("inspect_gui"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("has_recipe", JVal::make_bool(has_recipe));
    out_res.set("has_bswf", JVal::make_bool(file_exists_rel(mod_dir, bswf_rel)));
    out_res.set("has_entity_decl", JVal::make_bool(file_exists_rel(mod_dir, decl_rel)));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("bswf_path", JVal::make_str(bswf_rel));
    out_res.set("bimage_path", JVal::make_str(bimage_rel));
    out_res.set("entity_decl_path", JVal::make_str(decl_rel));
    out_res.set("recipe", std::move(recipe));

    if (mod_dir && mod_dir[0] && file_exists_rel(mod_dir, bswf_rel)) {
        df_bswf_info_t bi{};
        if (df_inspect_bswf_file(join_win_path(mod_dir, bswf_rel).c_str(), &bi, diags)) {
            out_res.set("bswf_info", bswf_info_to_json(bi));
        }
        if (file_exists_rel(mod_dir, bimage_rel)) {
            df_swf_bimage_info_t sbi{};
            if (df_inspect_swf_bimage_file(join_win_path(mod_dir, bimage_rel).c_str(), &sbi, nullptr, diags)) {
                out_res.set("bimage_info", swf_bimage_info_to_json(sbi));
            }
        }
    }
    return 1;
}

int action_save_gui_recipe(df_coedit_bus_t *bus, const char *mod_dir,
                           const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBGUI_NO_MOD_DIR", "", 0,
                    "save_gui_recipe requires a valid mod_dir.");
        return 0;
    }

    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string slug = sanitize_slug(
        src.str_or("name", params.str_or("name", "uac_console").c_str()), "uac_console");
    std::string recipe_rel = ".studio/recipes/guis/" + slug + ".gui.json";

    JVal existing = JVal::make_obj();
    std::string rtxt;
    if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
        json_parse(rtxt.c_str(), existing);
    }

    JVal recipe;
    populate_gui_recipe(slug, existing, src, recipe);

    if (!write_recipe_transactional(bus, mod_dir, recipe_rel, recipe, "wb_bswf:save_gui_recipe", diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("save_gui_recipe"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("recipe", std::move(recipe));
    return 1;
}

int action_cook_gui_terminal(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                             const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)core;
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBGUI_COOK_NO_MOD_DIR", "", 0,
                    "cook_gui_terminal requires a valid mod_dir.");
        return 0;
    }

    std::string salt = ensure_mod_and_studio(mod_dir, diags);

    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string slug = sanitize_slug(
        src.str_or("name", params.str_or("name", "uac_console").c_str()), "uac_console");

    std::string recipe_rel = ".studio/recipes/guis/" + slug + ".gui.json";
    std::string ui_json_rel = ".studio/sources/ui/" + slug + ".ui.json";
    /* Rule-46 modauthor.c maps movies/<slug>.bswf & movies/<slug>.bimage ->
     * engine resource path generated/swf/mods/<salt>/<slug>.bswf & .bimage! */
    std::string bswf_rel = "movies/" + slug + ".bswf";
    std::string bimage_rel = "movies/" + slug + ".bimage";
    std::string lua_rel = "scripts/gui_" + slug + ".lua";
    std::string decl_rel = "entities/" + slug + "_terminal.decl";

    JVal existing = JVal::make_obj();
    std::string rtxt;
    if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
        json_parse(rtxt.c_str(), existing);
    }

    JVal recipe;
    populate_gui_recipe(slug, existing, src, recipe);

    /* 1. Persist .studio/recipes/guis/<slug>.gui.json */
    if (!write_recipe_transactional(bus, mod_dir, recipe_rel, recipe, "wb_bswf:cook_gui_recipe", diags)) {
        return 0;
    }

    /* 2. Emit declarative .studio/sources/ui/<slug>.ui.json */
    JVal ui_doc = build_terminal_ui_json(recipe);
    if (!write_recipe_transactional(bus, mod_dir, ui_json_rel, ui_doc, "wb_bswf:cook_gui_ui_json", diags)) {
        return 0;
    }

    /* 3. Compile DOOM 2016 BSW v23 (0x42535717) .bswf + 128-aligned FMT_DXT5 .bimage via df_cook_swf */
    std::string abs_ui = join_win_path(mod_dir, ui_json_rel);
    std::string abs_bswf = join_win_path(mod_dir, bswf_rel);
    std::string abs_bim = join_win_path(mod_dir, bimage_rel);

    std::vector<uint8_t> prior_bswf, prior_bim;
    bool had_bswf = read_file_bytes_abs(abs_bswf, prior_bswf);
    bool had_bim  = read_file_bytes_abs(abs_bim, prior_bim);
    ensure_parent_dirs_abs(abs_bswf);

    df_cook_swf_req_t sreq{ abs_ui.c_str(), abs_bswf.c_str(), abs_bim.c_str() };
    if (!df_cook_swf(&sreq, diags)) {
        return 0;
    }

    df_bswf_info_t binfo{};
    if (!df_inspect_bswf_file(abs_bswf.c_str(), &binfo, diags)) {
        return 0;
    }
    df_swf_bimage_info_t sbi{};
    if (!df_inspect_swf_bimage_file(abs_bim.c_str(), &sbi, nullptr, diags)) {
        return 0;
    }

    std::vector<uint8_t> bswf_bytes, bim_bytes;
    if (!read_file_bytes_abs(abs_bswf, bswf_bytes) || !read_file_bytes_abs(abs_bim, bim_bytes)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBGUI_SWF_READBACK_FAILED", bswf_rel.c_str(), 0,
                    "Failed to read back cooked terminal .bswf / .bimage binaries.");
        return 0;
    }
    if (had_bswf) write_raw_bytes_abs(abs_bswf, prior_bswf.data(), prior_bswf.size());
    else DeleteFileA(abs_bswf.c_str());
    if (had_bim) write_raw_bytes_abs(abs_bim, prior_bim.data(), prior_bim.size());
    else DeleteFileA(abs_bim.c_str());

    if (!write_bytes_transactional(bus, mod_dir, bswf_rel, bswf_bytes.data(), bswf_bytes.size(),
                                   "wb_bswf:cook_gui_bswf", diags)) {
        return 0;
    }
    if (!write_bytes_transactional(bus, mod_dir, bimage_rel, bim_bytes.data(), bim_bytes.size(),
                                   "wb_bswf:cook_gui_bimage", diags)) {
        return 0;
    }

    /* 4. Emit host-authoritative Co-op Lua interaction script scripts/gui_<slug>.lua (api = 1) */
    std::string lua_src = generate_gui_coop_lua(slug, recipe);
    if (!write_text_transactional(bus, mod_dir, lua_rel, lua_src, "wb_bswf:cook_gui_lua", diags)) {
        return 0;
    }

    /* 5. Emit placeable Toybox entities/<slug>_terminal.decl LAST via 3-way CST merger + transactional undo! */
    std::string title_esc = escape_decl_str(recipe.str_or("title", "UAC Security Console"));
    std::string desc_esc  = escape_decl_str(recipe.str_or("description", "Interactive 3D BSW v23 terminal console."));
    if (title_esc.empty()) title_esc = slug;
    int64_t hp = std::max<int64_t>(1, recipe.int_or("health", 250));
    bool toybox = recipe.bool_or("toybox", true);
    double ww = recipe.num_or("world_width", 48.0);
    double wh = recipe.num_or("world_height", 27.0);

    char edit_buf[512];
    std::snprintf(edit_buf, sizeof(edit_buf),
        "\tedit {\n"
        "\t\tguiComponent = {\n"
        "\t\t\tgui = \"movies/%s.swf\";\n"
        "\t\t\tinteractive = true;\n"
        "\t\t\tworldWidth = %.2f;\n"
        "\t\t\tworldHeight = %.2f;\n"
        "\t\t}\n"
        "\t}\n",
        slug.c_str(), ww, wh);

    std::string ent_decl;
    ent_decl.reserve(640);
    ent_decl += "{\n";
    ent_decl += "\ttype prop\n";
    ent_decl += "\tname \"" + title_esc + "\"\n";
    if (!desc_esc.empty()) {
        ent_decl += "\tdescription \"" + desc_esc + "\"\n";
    }
    ent_decl += "\tcollision yes\n";
    ent_decl += "\thealth " + std::to_string(hp) + "\n";
    ent_decl += std::string("\ttoybox ") + (toybox ? "yes\n" : "no\n");
    ent_decl += edit_buf;
    ent_decl += "}\n";

    int cst_conflicts = 0;
    if (!write_cooked_merged_transactional(bus, mod_dir, decl_rel, ent_decl,
                                           "wb_bswf:cook_gui_entity_decl", &cst_conflicts, diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("cook_gui_terminal"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("salt", JVal::make_str(salt));
    out_res.set("terminal_kind", JVal::make_str(recipe.str_or("terminal_kind", "security_console")));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("ui_json_path", JVal::make_str(ui_json_rel));
    out_res.set("bswf_path", JVal::make_str(bswf_rel));
    out_res.set("bimage_path", JVal::make_str(bimage_rel));
    out_res.set("bswf_abs_path", JVal::make_str(abs_bswf));
    out_res.set("bimage_abs_path", JVal::make_str(abs_bim));
    out_res.set("engine_bswf_path", JVal::make_str("generated/swf/mods/" + salt + "/" + slug + ".bswf"));
    out_res.set("engine_bimage_path", JVal::make_str("generated/swf/mods/" + salt + "/" + slug + ".bimage"));
    out_res.set("entity_decl_path", JVal::make_str(decl_rel));
    out_res.set("lua_script_path", JVal::make_str(lua_rel));
    out_res.set("cst_conflicts", JVal::make_int(cst_conflicts));
    out_res.set("bswf_info", bswf_info_to_json(binfo));
    out_res.set("bimage_info", swf_bimage_info_to_json(sbi));
    return 1;
}

int action_decompile_bswf(df_coedit_bus_t *bus, const char *mod_dir,
                          const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    std::string bswf_in = params.str_or("bswf_path", params.str_or("path", ""));
    if (bswf_in.empty()) {
        std::string slug = sanitize_slug(params.str_or("name", "uac_console"), "uac_console");
        bswf_in = "movies/" + slug + ".bswf";
    }

    std::string abs_bswf = is_abs_win_path(bswf_in)
        ? bswf_in
        : ((mod_dir && mod_dir[0]) ? join_win_path(mod_dir, bswf_in) : bswf_in);

    df_bswf_info_t binfo{};
    if (!df_inspect_bswf_file(abs_bswf.c_str(), &binfo, diags)) {
        return 0;
    }

    std::string out_ui_in = params.str_or("out_ui_json_path", "");
    if (out_ui_in.empty()) {
        size_t sl = bswf_in.find_last_of("\\/");
        std::string base = (sl == std::string::npos) ? bswf_in : bswf_in.substr(sl + 1u);
        size_t dot = base.find_last_of('.');
        if (dot != std::string::npos) base.resize(dot);
        out_ui_in = ".studio/sources/ui/" + sanitize_slug(base, "decompiled") + ".decompiled.ui.json";
    }

    bool out_is_abs = is_abs_win_path(out_ui_in);
    std::string abs_out_ui = out_is_abs
        ? out_ui_in
        : ((mod_dir && mod_dir[0]) ? join_win_path(mod_dir, out_ui_in) : out_ui_in);

    std::vector<uint8_t> prior_ui;
    bool had_prior = read_file_bytes_abs(abs_out_ui, prior_ui);
    ensure_parent_dirs_abs(abs_out_ui);

    if (!df_decompile_swf(abs_bswf.c_str(), abs_out_ui.c_str(), diags)) {
        return 0;
    }

    std::string decomp_txt;
    if (!read_file_text_abs(abs_out_ui, decomp_txt)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBGUI_DECOMP_READ_FAILED", abs_out_ui.c_str(), 0,
                    "Failed to read decompiled .ui.json output.");
        return 0;
    }

    if (!out_is_abs && mod_dir && mod_dir[0]) {
        if (had_prior) write_raw_bytes_abs(abs_out_ui, prior_ui.data(), prior_ui.size());
        else DeleteFileA(abs_out_ui.c_str());
        if (!write_text_transactional(bus, mod_dir, out_ui_in, decomp_txt, "wb_bswf:decompile_bswf", diags)) {
            return 0;
        }
    }

    JVal ui_parsed;
    json_parse(decomp_txt.c_str(), ui_parsed);

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("decompile_bswf"));
    out_res.set("bswf_path", JVal::make_str(normalize_rel_path(bswf_in)));
    out_res.set("out_ui_json_path", JVal::make_str(normalize_rel_path(out_ui_in)));
    out_res.set("bswf_info", bswf_info_to_json(binfo));

    /* Inspect companion .bimage if present next to .bswf */
    std::string abs_bim = abs_bswf;
    size_t dot = abs_bim.find_last_of('.');
    if (dot != std::string::npos) {
        abs_bim.replace(dot, abs_bim.size() - dot, ".bimage");
        if (file_exists_abs(abs_bim)) {
            df_swf_bimage_info_t sbi{};
            df_diag_list_t ign{};
            df_diag_list_init(&ign);
            if (df_inspect_swf_bimage_file(abs_bim.c_str(), &sbi, nullptr, &ign)) {
                out_res.set("bimage_info", swf_bimage_info_to_json(sbi));
            }
            df_diag_list_free(&ign);
        }
    }

    out_res.set("ui_json", std::move(ui_parsed));
    return 1;
}

} /* namespace wbhud */
