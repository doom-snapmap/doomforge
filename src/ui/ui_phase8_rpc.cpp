/* ui_phase8_rpc.cpp -- WebView2 JSON RPC bridge for Phase 8 Smart Code Intelligence,
 * Frontier Studios (1..6), and Deep Engine Fine-Tuning Studios (7..9).
 * Owned and expanded by Lane 2 (p8-smart-editor-ui). Pure 7-bit ASCII.
 */
#include "ui_internal.h"
#include "../codeintel/df_code_intel.h"
#include "../frontier/df_frontier.h"
#include "../workbenches/df_deep_tune.h"
#include <cstdlib>
#include <cstring>

void df_ui_phase8_on_init(DfUiApp *app, df_diag_list_t *boot_diags)
{
    if (!app) return;
    df_code_intel_init(&app->code_intel, &app->core, boot_diags);
    if (app->code_intel && !app->active_mod_dir.empty()) {
        df_code_intel_set_mod_dir(app->code_intel, app->active_mod_dir.c_str(), boot_diags);
    }
}

void df_ui_phase8_on_mod_opened(DfUiApp *app, const std::string &mod_dir)
{
    if (!app) return;
    if (!app->code_intel) {
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        df_code_intel_init(&app->code_intel, &app->core, &dl);
        df_diag_list_free(&dl);
    }
    if (app->code_intel) {
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        df_code_intel_set_mod_dir(app->code_intel, mod_dir.c_str(), &dl);
        df_diag_list_free(&dl);
    }
}

void df_ui_phase8_on_shutdown(DfUiApp *app)
{
    if (!app) return;
    if (app->code_intel) {
        df_code_intel_shutdown(app->code_intel);
        app->code_intel = nullptr;
    }
}

bool df_ui_handle_phase8_message(DfUiApp *app, const std::string &cmd,
                                 const DfJVal &msg, const std::string &utf8_json)
{
    (void)utf8_json;
    if (!app) return false;

    if (cmd == "codeIntelBootstrap") {
        char *js = df_code_intel_bootstrap_json(app->code_intel);
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelBootstrapResult\",\"schema\":");
        jw.raw((js && js[0]) ? js : "{}");
        jw.ch('}');
        std::free(js);
        df_ui_post_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelComplete") {
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        int line = msg.integer("line", 1);
        int col = msg.integer("col", 1);
        std::string rig = msg.str("activeRig", "");
        int max_items = msg.integer("maxItems", 40);
        char *js = df_code_intel_complete_json(app->code_intel, rel.c_str(), txt.c_str(),
                                               line, col, rig.empty() ? nullptr : rig.c_str(), max_items);
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelCompleteResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"result\":"); jw.raw((js && js[0]) ? js : "{\"ok\":false,\"items\":[]}");
        jw.ch('}');
        std::free(js);
        df_ui_post_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelSigHelp") {
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        char *js = df_code_intel_signature_json(app->code_intel, rel.c_str(), txt.c_str(),
                                                msg.integer("line", 1), msg.integer("col", 1));
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelSigHelpResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"result\":"); jw.raw((js && js[0]) ? js : "{\"ok\":false,\"signatures\":[]}");
        jw.ch('}');
        std::free(js);
        df_ui_post_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelHover") {
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        char *js = df_code_intel_hover_json(app->code_intel, rel.c_str(), txt.c_str(),
                                            msg.integer("line", 1), msg.integer("col", 1));
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelHoverResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"result\":"); jw.raw((js && js[0]) ? js : "{\"ok\":false,\"found\":false}");
        jw.ch('}');
        std::free(js);
        df_ui_post_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelResolveDef") {
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        char *js = df_code_intel_resolve_def_json(app->code_intel, rel.c_str(), txt.c_str(),
                                                  msg.integer("line", 1), msg.integer("col", 1));
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelDefResolved\",\"result\":");
        jw.raw((js && js[0]) ? js : "{\"ok\":false}");
        jw.ch('}');
        std::free(js);
        df_ui_post_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelRigSymbols") {
        std::string rig = msg.str("rigPath", "");
        char *js = df_code_intel_rig_symbols_json(app->code_intel, rig.c_str());
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelRigSymbolsResult\",\"rigPath\":"); jw.str(rig);
        jw.raw(",\"result\":"); jw.raw((js && js[0]) ? js : "{\"ok\":false}");
        jw.ch('}');
        std::free(js);
        df_ui_post_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelLintFast") {
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        int ok = df_code_intel_lint_fast(app->code_intel, rel.c_str(), txt.c_str(), &dl);
        char *djs = df_diag_list_to_json(&dl, ok);
        df_diag_list_free(&dl);
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelFastDiags\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"report\":"); jw.raw((djs && djs[0]) ? djs : "{\"ok\":true,\"diagnostics\":[]}");
        jw.ch('}');
        std::free(djs);
        df_ui_post_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelApplyFix") {
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        std::string fix_json = msg.str("fixJson", "{}");
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        char *patched = df_code_intel_apply_fix_json(app->code_intel, rel.c_str(), txt.c_str(), fix_json.c_str(), &dl);
        df_diag_list_free(&dl);
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelFixApplied\",\"ok\":"); jw.boolean(patched != nullptr);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"newText\":"); jw.str_c(patched ? patched : txt.c_str());
        jw.ch('}');
        std::free(patched);
        df_ui_post_json(app, jw.buf);
        return true;
    }
    if (cmd == "frontierDispatch") {
        int req_id = msg.integer("reqId", 0);
        std::string studio = msg.str("studio", "");
        std::string action = msg.str("action", "list");
        std::string payload = msg.str("payloadJson", "{}");
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        char *res = df_frontier_dispatch_json(&app->core, app->active_mod_dir.c_str(),
                                              studio.c_str(), action.c_str(), payload.c_str(), &dl);
        df_diag_list_free(&dl);
        DfJWriter jw;
        jw.raw("{\"kind\":\"frontierResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"studio\":"); jw.str(studio);
        jw.raw(",\"action\":"); jw.str(action);
        jw.raw(",\"result\":"); jw.raw((res && res[0]) ? res : "{\"ok\":false}");
        jw.ch('}');
        std::free(res);
        df_ui_post_json(app, jw.buf);
        return true;
    }
    if (cmd == "deepTuneDispatch") {
        int req_id = msg.integer("reqId", 0);
        std::string domain = msg.str("domain", "");
        std::string action = msg.str("action", "inspect");
        std::string payload = msg.str("payloadJson", "{}");
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        char *res = nullptr;
        int ok = df_deep_tune_dispatch_json(&app->core, app->bus, app->active_mod_dir.c_str(),
                                            domain.c_str(), action.c_str(), payload.c_str(), &res, &dl);
        df_diag_list_free(&dl);
        DfJWriter jw;
        jw.raw("{\"kind\":\"deepTuneResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"ok\":"); jw.boolean(ok != 0);
        jw.raw(",\"domain\":"); jw.str(domain);
        jw.raw(",\"action\":"); jw.str(action);
        jw.raw(",\"result\":"); jw.raw((res && res[0]) ? res : "{\"ok\":false}");
        jw.ch('}');
        std::free(res);
        df_ui_post_json(app, jw.buf);
        return true;
    }
    return false;
}
