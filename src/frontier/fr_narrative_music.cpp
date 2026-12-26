/* fr_narrative_music.cpp -- Doomforge Phase 8 Frontier Studio 4 ("narrative"):
 *   - Bar/Beat-Quantized Multi-Stem Dynamic Combat Music (sentinel_combat_stems)
 *   - Voiceover Transmissions & Collectable 3D Audio Logs across all 11 DOOM 2016
 *     languages (en, de, es, es-419, fr, it, ja, pl, pt, ru, zh-Hant)
 *   - 6-Page GUI 26 Datapad Modal Codex Composer (watchers_of_argent_codex) with
 *     pixel-accurate proportional line-wrap & hard 1..6 page cap enforcement.
 *
 * Pure 7-bit ASCII. Zero compiler warnings.
 */
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>

#include "df_frontier.h"
#include "../cook/df_cook.h"
#include "../cook/audio/df_audio_ext.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

namespace df_fr_b {

/* Shared Group B DOM & transactional CST helpers defined in fr_kiosk_prefab.cpp */
enum JKind {
    JK_NULL = 0,
    JK_BOOL = 1,
    JK_NUM  = 2,
    JK_STR  = 3,
    JK_ARR  = 4,
    JK_OBJ  = 5
};

struct JVal {
    JKind kind = JK_NULL;
    bool b = false;
    double num = 0.0;
    std::string str;
    std::vector<JVal> arr;
    std::vector<std::pair<std::string, JVal>> obj;

    static JVal make_null();
    static JVal make_bool(bool v);
    static JVal make_num(double v);
    static JVal make_int(int64_t v);
    static JVal make_str(const std::string &v);
    static JVal make_cstr(const char *v);
    static JVal make_arr();
    static JVal make_obj();

    bool is_obj() const { return kind == JK_OBJ; }
    bool is_arr() const { return kind == JK_ARR; }
    bool is_str() const { return kind == JK_STR; }
    bool is_num() const { return kind == JK_NUM; }
    bool is_bool() const { return kind == JK_BOOL; }

    const JVal *get(const char *key) const;
    JVal *get_mut(const char *key);
    bool has(const char *key) const { return get(key) != nullptr; }
    std::string str_or(const char *key, const char *def_v = "") const;
    double num_or(const char *key, double def_v = 0.0) const;
    int64_t int_or(const char *key, int64_t def_v = 0) const;
    bool bool_or(const char *key, bool def_v = false) const;
    void set(const std::string &key, JVal val);
    void push(JVal val);
};

bool json_parse(const char *src, JVal &out);
std::string json_stringify(const JVal &v, bool pretty);
char *dup_cstr(const std::string &s);
double now_ms();
std::string to_lower_ascii(const std::string &s);
std::string sanitize_slug(const std::string &raw, const char *fallback);
std::string escape_decl_str(const std::string &s);
std::string norm_rel_fwd(const std::string &rel);
std::string join_win_path(const std::string &base, const std::string &rel);
void ensure_parent_dirs_abs(const std::string &abs_file);
bool file_exists_abs(const std::string &abs_path);
bool read_bytes_abs(const std::string &abs_path, std::vector<uint8_t> &out);
bool write_bytes_abs(const std::string &abs_path, const void *data, size_t len);
void parse_double_arr(const JVal *arr, double *dst, size_t n, const double *defaults);
JVal make_double_arr(const double *src, size_t n);
bool ensure_mod_workspace(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags);
bool write_bytes_tx(const char *mod_dir, const std::string &rel_path,
                    const void *data, size_t len, const char *actor_label,
                    df_diag_list_t *diags);
bool write_text_tx(const char *mod_dir, const std::string &rel_path,
                   const std::string &text, const char *actor_label,
                   df_diag_list_t *diags);
bool write_cooked_decl_merged(const char *mod_dir, const std::string &rel_path,
                              const std::string &decl_text, const char *actor_label,
                              int *out_conflicts, df_diag_list_t *diags);
bool write_lua_with_sourcemap(const char *mod_dir, const std::string &sidecar_rel,
                              const std::string &lua_rel, const std::string &lua_text,
                              const char *actor_label, int &io_files_written,
                              df_diag_list_t *diags);

namespace {

static constexpr double kPi = 3.14159265358979323846;

/* Canonical 11 DOOM 2016 shipping locales (BCP-47 sidecar code <-> engine strings/<lang>.lang) */
struct LocaleSpec {
    const char *bcp47;
    const char *doom_lang;
};

static const LocaleSpec kDoom11Locales[11] = {
    { "en",      "english"    },
    { "de",      "german"     },
    { "es",      "spanish"    },
    { "es-419",  "latam"      },
    { "fr",      "french"     },
    { "it",      "italian"    },
    { "ja",      "japanese"   },
    { "pl",      "polish"     },
    { "pt",      "portuguese" },
    { "ru",      "russian"    },
    { "zh-Hant", "tchinese"   }
};

/* GUI 26 Datapad layout constants (idSnapMapGameEntity_CodexMessage modal slot 26) */
static constexpr int kGui26MaxPages      = 6;
static constexpr int kGui26ViewportWidth = 540;
static constexpr int kGui26LineHeightPx  = 24;
static constexpr int kGui26MaxLinesPage  = 18;

int glyph_advance_gui26_px(char c)
{
    if (c == ' ') return 5;
    if (c == 'i' || c == 'l' || c == '!' || c == '.' || c == ',' || c == ':' || c == ';' || c == '\'') return 4;
    if (c == 'I' || c == 'j' || c == 't' || c == 'f' || c == 'r' || c == '-' || c == '(' || c == ')') return 6;
    if (c == 'm' || c == 'w' || c == 'M' || c == 'W' || c == '@' || c == '%') return 12;
    if (c >= 'A' && c <= 'Z') return 10;
    if (c >= '0' && c <= '9') return 9;
    return 8;
}

void wrap_gui26_page_text(const std::string &body, std::vector<std::string> &out_lines, int &out_max_px)
{
    out_lines.clear();
    out_max_px = 0;
    size_t pos = 0;
    while (pos <= body.size()) {
        size_t nl = body.find('\n', pos);
        std::string para = (nl == std::string::npos) ? body.substr(pos) : body.substr(pos, nl - pos);
        if (!para.empty() && para.back() == '\r') para.pop_back();

        if (para.empty()) {
            out_lines.emplace_back("");
        } else {
            std::string cur_line;
            int cur_px = 0;
            size_t i = 0;
            while (i < para.size()) {
                while (i < para.size() && para[i] == ' ') ++i;
                if (i >= para.size()) break;
                size_t j = i;
                while (j < para.size() && para[j] != ' ') ++j;
                std::string word = para.substr(i, j - i);
                int word_px = 0;
                for (char wc : word) word_px += glyph_advance_gui26_px(wc);

                int space_px = cur_line.empty() ? 0 : glyph_advance_gui26_px(' ');
                if (!cur_line.empty() && (cur_px + space_px + word_px > kGui26ViewportWidth)) {
                    out_max_px = std::max(out_max_px, cur_px);
                    out_lines.push_back(cur_line);
                    cur_line.clear();
                    cur_px = 0;
                }

                /* Hard-break ultra-long unbroken tokens exceeding column width */
                while (word_px > kGui26ViewportWidth && word.size() > 1u) {
                    std::string chunk;
                    int cpx = 0;
                    size_t k = 0;
                    while (k < word.size()) {
                        int g = glyph_advance_gui26_px(word[k]);
                        if (cpx + g > kGui26ViewportWidth && k > 0) break;
                        chunk.push_back(word[k]);
                        cpx += g;
                        ++k;
                    }
                    out_max_px = std::max(out_max_px, cpx);
                    out_lines.push_back(chunk);
                    word.erase(0, k);
                    word_px = 0;
                    for (char wc : word) word_px += glyph_advance_gui26_px(wc);
                }

                if (!cur_line.empty()) {
                    cur_line.push_back(' ');
                    cur_px += space_px;
                }
                cur_line += word;
                cur_px += word_px;
                i = j;
            }
            if (!cur_line.empty()) {
                out_max_px = std::max(out_max_px, cur_px);
                out_lines.push_back(cur_line);
            }
        }

        if (nl == std::string::npos) break;
        pos = nl + 1u;
    }
}

std::string infer_narrative_subkind(const std::string &subkind_in, const std::string &tpl_in)
{
    std::string sk = to_lower_ascii(subkind_in);
    std::string tp = to_lower_ascii(tpl_in);
    if (sk == "music" || sk == "music_pack") return "music";
    if (sk == "codex" || sk == "codex_entry") return "codex";
    if (sk == "dialogue" || sk == "audiolog" || sk == "transmission") return "dialogue";
    if (tp == "sentinel_combat_stems") return "music";
    if (tp == "watchers_of_argent_codex") return "codex";
    if (tp == "dr_hayden_transmission" || tp == "sentinel_3d_audiolog") return "dialogue";
    return "dialogue";
}

JVal make_11lang_map(const char *en, const char *de, const char *es, const char *es419,
                     const char *fr, const char *it, const char *ja, const char *pl,
                     const char *pt, const char *ru, const char *zht)
{
    JVal m = JVal::make_obj();
    m.set("en",      JVal::make_cstr(en));
    m.set("de",      JVal::make_cstr(de));
    m.set("es",      JVal::make_cstr(es));
    m.set("es-419",  JVal::make_cstr(es419));
    m.set("fr",      JVal::make_cstr(fr));
    m.set("it",      JVal::make_cstr(it));
    m.set("ja",      JVal::make_cstr(ja));
    m.set("pl",      JVal::make_cstr(pl));
    m.set("pt",      JVal::make_cstr(pt));
    m.set("ru",      JVal::make_cstr(ru));
    m.set("zh-Hant", JVal::make_cstr(zht));
    return m;
}

void build_narrative_template_doc(const std::string &slug, const std::string &subkind_in,
                                  const std::string &tpl_in, JVal &doc)
{
    std::string subkind = infer_narrative_subkind(subkind_in, tpl_in);
    std::string tpl = to_lower_ascii(tpl_in);
    if (tpl.empty()) {
        if (subkind == "music") tpl = "sentinel_combat_stems";
        else if (subkind == "codex") tpl = "watchers_of_argent_codex";
        else tpl = "dr_hayden_transmission";
    }

    doc = JVal::make_obj();
    doc.set("schemaVersion", JVal::make_int(1));
    doc.set("studio", JVal::make_cstr("narrative"));
    doc.set("subkind", JVal::make_str(subkind));
    doc.set("packId", JVal::make_str(slug));
    doc.set("template", JVal::make_str(tpl));

    /* Always populate baseline music, dialogue, and codex sections so unified preview & compile
     * inspect a complete narrative pack while subkind drives primary decl targeting. */
    JVal music = JVal::make_obj();
    music.set("bpm", JVal::make_num(136.0));
    double ts[2] = { 4.0, 4.0 };
    music.set("timeSignature", make_double_arr(ts, 2));
    music.set("quantizeTransition", JVal::make_cstr("next_bar"));
    music.set("crossfadeMs", JVal::make_int(650));

    JVal hyst = JVal::make_obj();
    hyst.set("combatEnterDelaySec", JVal::make_num(0.25));
    hyst.set("combatExitDelaySec", JVal::make_num(4.50));
    music.set("hysteresis", std::move(hyst));

    struct StemDef { const char *id; double gain_db; bool loop; int min_int; };
    static const StemDef kStems[6] = {
        { "ambient",       -4.0, true,  0  },
        { "suspense",      -3.0, true,  1  },
        { "combat_light",  -2.0, true,  3  },
        { "combat_heavy",  -1.2, true,  6  },
        { "boss_phase1",   -0.6, true,  8  },
        { "victory_outro", -1.5, false, 10 }
    };
    JVal stems = JVal::make_arr();
    for (int i = 0; i < 6; ++i) {
        JVal st = JVal::make_obj();
        st.set("id", JVal::make_cstr(kStems[i].id));
        st.set("wavPath", JVal::make_cstr(""));
        st.set("gainDb", JVal::make_num(kStems[i].gain_db));
        st.set("loop", JVal::make_bool(kStems[i].loop));
        st.set("minIntensity", JVal::make_int(kStems[i].min_int));
        stems.push(std::move(st));
    }
    music.set("stems", std::move(stems));

    JVal thr = JVal::make_obj();
    thr.set("suspense", JVal::make_int(1));
    thr.set("combat_light", JVal::make_int(3));
    thr.set("combat_heavy", JVal::make_int(6));
    thr.set("boss_phase1", JVal::make_int(8));
    music.set("intensityThresholds", std::move(thr));
    doc.set("music", std::move(music));

    /* 11-Language Dialogue Lines */
    bool is_audiolog = (tpl == "sentinel_3d_audiolog");
    JVal dialogue = JVal::make_arr();
    {
        JVal line = JVal::make_obj();
        line.set("lineId", JVal::make_cstr(is_audiolog ? "sentinel_log_01" : "hayden_comms_01"));
        line.set("speaker", JVal::make_cstr(is_audiolog ? "Night Sentinel Scribe" : "Dr. Samuel Hayden"));
        line.set("portraitMaterial", JVal::make_cstr("_white"));
        line.set("wavPath", JVal::make_cstr(""));
        line.set("durationMs", JVal::make_int(4400));
        line.set("transmissionStyle", JVal::make_cstr(is_audiolog ? "world_3d_audiolog" : "vega_top_right"));
        if (is_audiolog) {
            line.set("subtitles", make_11lang_map(
                "The Wraith fire fades beneath the Citadel vault.",
                "Das Wraith-Feuer schwindet unter dem Zitadellengewoelbe.",
                "El fuego Wraith se apaga bajo la boveda de la Ciudadela.",
                "El fuego Wraith cae bajo la boveda de la Ciudadela.",
                "Le feu des Spectres faiblit sous la voute de la Citadelle.",
                "Il fuoco Wraith svanisce sotto la volta della Cittadella.",
                "Reisu no honoo ga shitaderu no chika de kiete yuku.",
                "Ogien Upiorow gasnie pod sklepieniem Cytadeli.",
                "O fogo Espectral enfraquece sob a abobada da Cidadela.",
                "Ogon Prizyrakov gasnet pod svodom Tsitadeli.",
                "Youling zhi huo zai baolei Qiongding xia xiao tui."));
        } else {
            line.set("subtitles", make_11lang_map(
                "Argent pressure is stabilizing across Sector Four.",
                "Der Argent-Druck stabilisiert sich in Sektor Vier.",
                "La presion Argent se estabiliza en el Sector Cuatro.",
                "La presion Argent queda estable en el Sector Cuatro.",
                "La pression Argent se stabilise dans le Secteur Quatre.",
                "La pressione Argent si stabilizza nel Settore Quattro.",
                "Arujento atsuryoku wa dai yon sekuta de antei chuu.",
                "Cisnienie Argentu stabilizuje sie w Sektorze Czwartym.",
                "A pressao Argent estabiliza no Setor Quatro.",
                "Davlenie Argenta stabiliziruetsya v chetvertom sektore.",
                "Yajing yali zhengzai disi fanqu huifu wending."));
        }
        dialogue.push(std::move(line));
    }
    doc.set("dialogue", std::move(dialogue));

    /* 6-Page GUI 26 Datapad Codex Entries */
    JVal codex_arr = JVal::make_arr();
    {
        JVal cx = JVal::make_obj();
        cx.set("codexId", JVal::make_str(slug));
        cx.set("title", make_11lang_map(
            "Watchers of the Argent Fracture",
            "Waechter des Argent-Bruchs",
            "Vigilantes de la Fractura Argent",
            "Guardianes de la Fractura Argent",
            "Veilleurs de la Fracture Argent",
            "Custodi della Frattura Argent",
            "Arujento Dansou no Kanshisya",
            "Straznicy Szczeliny Argentu",
            "Vigilantes da Fratura Argent",
            "Strazhi Argentovogo Razloma",
            "Yajing Liehen Shouwangzhe"));
        cx.set("category", JVal::make_cstr("Lore"));
        cx.set("pickupModel", JVal::make_cstr("snapmaps/props/new/datapad_01"));
        cx.set("unlockSound", JVal::make_str("play_" + slug));

        JVal pages = JVal::make_arr();
        const char *p_heads[3] = {
            "I. The Fracture Survey",
            "II. Containment Relays",
            "III. Sentinel Warning"
        };
        const char *p_bodies[3] = {
            "Deep beneath the Lazarus transfer array, UAC augurs recorded harmonic tremors aligned with ancient Sentinel monoliths. Every pulse carried refined Argent plasma across dormant conduits.",
            "Samuel Hayden ordered three auxiliary siphon towers anchored directly into the basalt shelf. Automated lockouts isolate any surge exceeding ninety megakelvins before breach alarms sound.",
            "Inscribed plates recovered beside the threshold bear one warning: what sleeps behind the red seal answers neither steel nor scripture, only the Slayer's mark."
        };
        for (int p = 0; p < 3; ++p) {
            JVal pg = JVal::make_obj();
            pg.set("heading", JVal::make_cstr(p_heads[p]));
            pg.set("body", JVal::make_cstr(p_bodies[p]));
            pg.set("illustrationBimage", JVal::make_cstr(""));
            pages.push(std::move(pg));
        }
        cx.set("pages", std::move(pages));
        codex_arr.push(std::move(cx));
    }
    doc.set("codex", std::move(codex_arr));
}

static bool is_abs_path_ascii(const std::string &p)
{
    if (p.size() >= 3u && std::isalpha(static_cast<unsigned char>(p[0])) && p[1] == ':' &&
        (p[2] == '\\' || p[2] == '/')) return true;
    return (!p.empty() && (p[0] == '\\' || p[0] == '/'));
}

JVal evaluate_narrative_preview_dom(const char *mod_dir_opt, const JVal &doc, df_diag_list_t *diags)
{
    (void)mod_dir_opt;
    JVal out = JVal::make_obj();
    out.set("ok", JVal::make_bool(true));
    out.set("studio", JVal::make_cstr("narrative"));

    std::string subkind = infer_narrative_subkind(doc.str_or("subkind", ""), doc.str_or("template", ""));
    std::string slug = sanitize_slug(doc.str_or("packId", doc.str_or("slug", "narrative").c_str()), "narrative");
    out.set("subkind", JVal::make_str(subkind));
    out.set("slug", JVal::make_str(slug));

    /* 1. Bar/Beat Grid (60000 / bpm) & Combat-Intensity Stem Crossfade Curve */
    const JVal *mobj = doc.get("music");
    double bpm = std::clamp(mobj ? mobj->num_or("bpm", 136.0) : 136.0, 20.0, 320.0);
    double ts_def[2] = { 4.0, 4.0 };
    double ts[2];
    parse_double_arr(mobj ? mobj->get("timeSignature") : nullptr, ts, 2, ts_def);
    int beats_per_bar = std::clamp(static_cast<int>(std::llround(ts[0])), 1, 16);
    int beat_unit     = std::clamp(static_cast<int>(std::llround(ts[1])), 1, 16);
    double beat_ms = 60000.0 / bpm;
    double bar_ms  = beat_ms * static_cast<double>(beats_per_bar);
    int64_t xfade_ms = std::clamp<int64_t>(mobj ? mobj->int_or("crossfadeMs", 650) : 650, 20, 10000);

    const JVal *hyst = mobj ? mobj->get("hysteresis") : nullptr;
    double enter_delay = std::max(0.0, hyst ? hyst->num_or("combatEnterDelaySec", 0.25) : 0.25);
    double exit_delay  = std::max(0.0, hyst ? hyst->num_or("combatExitDelaySec", 4.50) : 4.50);

    JVal bars = JVal::make_arr();
    for (int b = 0; b < 8; ++b) {
        JVal jb = JVal::make_obj();
        double b_start = static_cast<double>(b) * bar_ms;
        jb.set("bar", JVal::make_int(b + 1));
        jb.set("start_ms", JVal::make_num(b_start));
        jb.set("end_ms", JVal::make_num(b_start + bar_ms));
        JVal bts = JVal::make_arr();
        for (int k = 0; k < beats_per_bar; ++k) {
            bts.push(JVal::make_num(b_start + static_cast<double>(k) * beat_ms));
        }
        jb.set("beats_ms", std::move(bts));
        bars.push(std::move(jb));
    }

    struct StemPoint { std::string id; double min_i; double lin_gain; };
    std::vector<StemPoint> stem_pts;
    const JVal *stems = mobj ? mobj->get("stems") : nullptr;
    if (stems && stems->is_arr() && !stems->arr.empty()) {
        for (size_t i = 0; i < stems->arr.size(); ++i) {
            const JVal &s = stems->arr[i];
            StemPoint sp;
            sp.id = s.str_or("id", ("stem_" + std::to_string(i)).c_str());
            sp.min_i = s.has("minIntensity") ? s.num_or("minIntensity", static_cast<double>(i * 2)) : static_cast<double>(i * 2);
            sp.lin_gain = std::pow(10.0, s.num_or("gainDb", -2.0) / 20.0);
            stem_pts.push_back(sp);
        }
    } else {
        stem_pts = {
            { "ambient", 0.0, 0.63 }, { "suspense", 1.0, 0.71 },
            { "combat_light", 3.0, 0.79 }, { "combat_heavy", 6.0, 0.87 },
            { "boss_phase1", 8.0, 0.93 }
        };
    }

    JVal xfade_curve = JVal::make_arr();
    for (int lvl = 0; lvl <= 10; ++lvl) {
        double x = static_cast<double>(lvl);
        JVal pt = JVal::make_obj();
        pt.set("combat_intensity", JVal::make_int(lvl));
        JVal weights = JVal::make_obj();
        double wsum = 0.0;
        std::vector<double> raw_w(stem_pts.size(), 0.0);
        for (size_t si = 0; si < stem_pts.size(); ++si) {
            double dist = std::fabs(x - stem_pts[si].min_i);
            double w = std::max(0.0, 1.0 - dist / 2.75) * stem_pts[si].lin_gain;
            raw_w[si] = w;
            wsum += w;
        }
        if (wsum <= 1e-6 && !raw_w.empty()) { raw_w.back() = 1.0; wsum = 1.0; }
        for (size_t si = 0; si < stem_pts.size(); ++si) {
            weights.set(stem_pts[si].id, JVal::make_num(raw_w[si] / wsum));
        }
        pt.set("stem_weights", std::move(weights));
        xfade_curve.push(std::move(pt));
    }

    JVal jmusic = JVal::make_obj();
    jmusic.set("bpm", JVal::make_num(bpm));
    jmusic.set("beats_per_bar", JVal::make_int(beats_per_bar));
    jmusic.set("beat_unit", JVal::make_int(beat_unit));
    jmusic.set("beat_ms", JVal::make_num(beat_ms));
    jmusic.set("bar_ms", JVal::make_num(bar_ms));
    jmusic.set("quantize_transition", JVal::make_str(mobj ? mobj->str_or("quantizeTransition", "next_bar") : "next_bar"));
    jmusic.set("crossfade_ms", JVal::make_int(xfade_ms));
    jmusic.set("combat_enter_delay_sec", JVal::make_num(enter_delay));
    jmusic.set("combat_exit_delay_sec", JVal::make_num(exit_delay));
    jmusic.set("bar_beat_grid", std::move(bars));
    jmusic.set("stem_crossfade_curve", std::move(xfade_curve));
    out.set("music_grid", std::move(jmusic));

    /* 2. 60 Hz RMS Voice amplitude() Envelope + 3. 11-Language Subtitle Coverage & >21 cps Matrix */
    const JVal *dlg = doc.get("dialogue");
    std::string primary_en_line = "Argent pressure is stabilizing across Sector Four.";
    int64_t primary_dur_ms = 4200;

    JVal sub_rows = JVal::make_arr();
    std::vector<std::string> missing_locales;
    int covered_locales = 0;
    int speed_warnings = 0;
    double max_cps = 0.0;

    if (dlg && dlg->is_arr() && !dlg->arr.empty()) {
        const JVal &first_l = dlg->arr[0];
        primary_dur_ms = std::max<int64_t>(250, first_l.int_or("durationMs", 4200));
        const JVal *subs0 = first_l.get("subtitles");
        if (subs0 && subs0->is_obj()) {
            std::string en_s = subs0->str_or("en", "");
            if (!en_s.empty()) primary_en_line = en_s;
        }

        /* Evaluate coverage across all 11 canonical DOOM 2016 locales */
        for (int li = 0; li < 11; ++li) {
            const char *loc = kDoom11Locales[li].bcp47;
            const char *dlang = kDoom11Locales[li].doom_lang;
            bool all_lines_have_loc = true;
            double worst_loc_cps = 0.0;
            int64_t total_loc_chars = 0;

            for (size_t di = 0; di < dlg->arr.size(); ++di) {
                const JVal &ln = dlg->arr[di];
                std::string lid = ln.str_or("lineId", ("line_" + std::to_string(di)).c_str());
                double dur_s = std::max(0.10, static_cast<double>(ln.int_or("durationMs", 4000)) / 1000.0);
                const JVal *subs = ln.get("subtitles");
                std::string txt = (subs && subs->is_obj()) ? subs->str_or(loc, "") : "";
                bool present = !txt.empty();
                if (!present) all_lines_have_loc = false;
                double cps = static_cast<double>(txt.size()) / dur_s;
                if (cps > worst_loc_cps) worst_loc_cps = cps;
                if (cps > max_cps) max_cps = cps;
                total_loc_chars += static_cast<int64_t>(txt.size());

                bool too_fast = (cps > 21.0);
                if (too_fast) {
                    ++speed_warnings;
                    char wmsg[256];
                    std::snprintf(wmsg, sizeof(wmsg),
                                  "Subtitle '%s' [%s] reading speed is %.1f chars/sec (> 21.0 chars/sec readability threshold).",
                                  lid.c_str(), loc, cps);
                    df_diag_add(diags, 2, DF_SEV_WARNING, "DF_FRONTIER_SUBTITLE_CPS_HIGH", lid.c_str(), 0, wmsg);
                }

                JVal row = JVal::make_obj();
                row.set("line_id", JVal::make_str(lid));
                row.set("locale", JVal::make_cstr(loc));
                row.set("doom_lang", JVal::make_cstr(dlang));
                row.set("present", JVal::make_bool(present));
                row.set("char_count", JVal::make_int(static_cast<int64_t>(txt.size())));
                row.set("duration_sec", JVal::make_num(dur_s));
                row.set("chars_per_sec", JVal::make_num(cps));
                row.set("reading_speed_warning", JVal::make_bool(too_fast));
                sub_rows.push(std::move(row));
            }

            if (all_lines_have_loc) {
                ++covered_locales;
            } else {
                missing_locales.emplace_back(loc);
                if (subkind == "dialogue") {
                    char mmsg[192];
                    std::snprintf(mmsg, sizeof(mmsg),
                                  "Dialogue pack is missing localized subtitle text for DOOM 2016 locale '%s' (%s).",
                                  loc, dlang);
                    df_diag_add(diags, 2, DF_SEV_WARNING, "DF_FRONTIER_SUBTITLE_LOCALE_MISSING", slug.c_str(), 0, mmsg);
                }
            }
            (void)total_loc_chars;
        }
    }

    JVal jmiss = JVal::make_arr();
    for (const auto &m : missing_locales) jmiss.push(JVal::make_str(m));

    JVal sub_matrix = JVal::make_obj();
    sub_matrix.set("total_locales", JVal::make_int(11));
    sub_matrix.set("covered_locales", JVal::make_int(covered_locales));
    sub_matrix.set("all_11_covered", JVal::make_bool(covered_locales == 11));
    sub_matrix.set("coverage_pct", JVal::make_num((static_cast<double>(covered_locales) / 11.0) * 100.0));
    sub_matrix.set("cps_threshold", JVal::make_num(21.0));
    sub_matrix.set("max_chars_per_sec", JVal::make_num(max_cps));
    sub_matrix.set("reading_speed_warning_count", JVal::make_int(speed_warnings));
    sub_matrix.set("missing_locales", std::move(jmiss));
    sub_matrix.set("rows", std::move(sub_rows));
    out.set("subtitle_matrix", std::move(sub_matrix));

    /* Synthesize 60 Hz RMS voice amplitude() envelope from speech syllable cadence */
    int env_frames = std::clamp(static_cast<int>((primary_dur_ms * 60) / 1000), 12, 600);
    JVal env_samples = JVal::make_arr();
    double peak_rms = 0.0;
    for (int f = 0; f < env_frames; ++f) {
        double u = static_cast<double>(f) / static_cast<double>(std::max(1, env_frames - 1));
        size_t ch_idx = std::min(primary_en_line.size() - 1u,
                                 static_cast<size_t>(u * static_cast<double>(primary_en_line.size())));
        char ch = primary_en_line.empty() ? 'a' : primary_en_line[ch_idx];
        bool is_pause = (ch == ' ' || ch == ',' || ch == '.' || ch == ';');
        double syll = 0.55 + 0.40 * std::sin(2.0 * kPi * 4.8 * u * (static_cast<double>(primary_dur_ms) / 1000.0));
        double fade = (u < 0.06) ? (u / 0.06) : (u > 0.92 ? ((1.0 - u) / 0.08) : 1.0);
        double amp = std::clamp((is_pause ? 0.08 : std::max(0.18, syll * 0.85)) * fade, 0.0, 1.0);
        if (amp > peak_rms) peak_rms = amp;
        env_samples.push(JVal::make_num(amp));
    }
    JVal jvoice = JVal::make_obj();
    jvoice.set("sample_rate_hz", JVal::make_int(60));
    jvoice.set("duration_ms", JVal::make_int(primary_dur_ms));
    jvoice.set("frame_count", JVal::make_int(env_frames));
    jvoice.set("peak_rms", JVal::make_num(peak_rms));
    jvoice.set("amplitude_60hz", std::move(env_samples));
    out.set("voice_envelope", std::move(jvoice));

    /* 4. Pixel-Accurate 6-Page GUI 26 Datapad Line-Wrap & Overflow Calculator */
    const JVal *codex_arr = doc.get("codex");
    int page_count = 0;
    bool any_text_overflow = false;
    JVal page_metrics = JVal::make_arr();

    if (codex_arr && codex_arr->is_arr() && !codex_arr->arr.empty()) {
        const JVal &cx0 = codex_arr->arr[0];
        const JVal *pages = cx0.get("pages");
        if (pages && pages->is_arr()) {
            page_count = static_cast<int>(pages->arr.size());
            for (size_t pi = 0; pi < pages->arr.size(); ++pi) {
                const JVal &pg = pages->arr[pi];
                std::string heading = pg.str_or("heading", "");
                std::string body    = pg.str_or("body", "");
                std::vector<std::string> wrapped;
                int max_px = 0;
                wrap_gui26_page_text(body, wrapped, max_px);
                int total_lines = static_cast<int>(wrapped.size()) + (heading.empty() ? 0 : 2);
                int overflow_ln = std::max(0, total_lines - kGui26MaxLinesPage);
                if (overflow_ln > 0) {
                    any_text_overflow = true;
                    char omsg[256];
                    std::snprintf(omsg, sizeof(omsg),
                                  "GUI 26 Datapad page %zu wraps to %d lines (exceeds %d-line viewport by %d lines).",
                                  pi + 1u, total_lines, kGui26MaxLinesPage, overflow_ln);
                    df_diag_add(diags, 2, DF_SEV_WARNING, "DF_FRONTIER_CODEX_TEXT_OVERFLOW", slug.c_str(), 0, omsg);
                }

                JVal jlines = JVal::make_arr();
                for (const auto &wl : wrapped) jlines.push(JVal::make_str(wl));

                JVal pm = JVal::make_obj();
                pm.set("page_index", JVal::make_int(static_cast<int64_t>(pi)));
                pm.set("heading", JVal::make_str(heading));
                pm.set("line_count", JVal::make_int(total_lines));
                pm.set("max_line_width_px", JVal::make_int(max_px));
                pm.set("text_height_px", JVal::make_int(total_lines * kGui26LineHeightPx));
                pm.set("overflow_lines", JVal::make_int(overflow_ln));
                pm.set("fits_gui26_viewport", JVal::make_bool(overflow_ln == 0));
                pm.set("wrapped_lines", std::move(jlines));
                page_metrics.push(std::move(pm));
            }
        }
    }

    bool page_cap_valid = (page_count >= 1 && page_count <= kGui26MaxPages);
    if (subkind == "codex" && !page_cap_valid) {
        char emsg[256];
        std::snprintf(emsg, sizeof(emsg),
                      "Codex entry '%s' has %d pages; DOOM 2016 GUI 26 Datapad (idSnapMapGameEntity_CodexMessage) enforces a hard 1..6 page cap.",
                      slug.c_str(), page_count);
        df_diag_add(diags, 2, DF_SEV_ERROR, "DF_FRONTIER_CODEX_PAGE_CAP", slug.c_str(), 0, emsg);
    }

    JVal jcodex = JVal::make_obj();
    jcodex.set("gui_slot", JVal::make_int(26));
    jcodex.set("entity_class", JVal::make_cstr("idSnapMapGameEntity_CodexMessage"));
    jcodex.set("max_pages_cap", JVal::make_int(kGui26MaxPages));
    jcodex.set("viewport_width_px", JVal::make_int(kGui26ViewportWidth));
    jcodex.set("viewport_height_px", JVal::make_int(kGui26MaxLinesPage * kGui26LineHeightPx));
    jcodex.set("line_height_px", JVal::make_int(kGui26LineHeightPx));
    jcodex.set("max_lines_per_page", JVal::make_int(kGui26MaxLinesPage));
    jcodex.set("page_count", JVal::make_int(page_count));
    jcodex.set("page_cap_valid", JVal::make_bool(page_cap_valid));
    jcodex.set("page_cap_overflow", JVal::make_bool(page_count > kGui26MaxPages));
    jcodex.set("any_text_overflow", JVal::make_bool(any_text_overflow));
    jcodex.set("pages", std::move(page_metrics));
    out.set("codex_layout", std::move(jcodex));

    return out;
}

std::string build_narrative_lua_script(const std::string &slug, const std::string &subkind,
                                       const JVal &doc, const std::vector<std::string> &stem_events)
{
    const JVal *mobj = doc.get("music");
    double bpm = std::clamp(mobj ? mobj->num_or("bpm", 136.0) : 136.0, 20.0, 320.0);
    const JVal *hyst = mobj ? mobj->get("hysteresis") : nullptr;
    double enter_delay = std::max(0.05, hyst ? hyst->num_or("combatEnterDelaySec", 0.25) : 0.25);
    double exit_delay  = std::max(0.10, hyst ? hyst->num_or("combatExitDelaySec", 4.50) : 4.50);

    std::string speaker = "Dr. Samuel Hayden";
    int64_t dur_ms = 4200;
    const JVal *dlg = doc.get("dialogue");
    const JVal *subs0 = nullptr;
    if (dlg && dlg->is_arr() && !dlg->arr.empty()) {
        speaker = dlg->arr[0].str_or("speaker", speaker.c_str());
        dur_ms = std::max<int64_t>(500, dlg->arr[0].int_or("durationMs", 4200));
        subs0 = dlg->arr[0].get("subtitles");
    }

    std::string lua;
    lua.reserve(5400u);
    lua += "api = 1\n";
    lua += "-- Doomforge Phase 8 Studio 4 Narrative, 11-Lang Subtitles, Codex & Music Director ('" + slug + "')\n";
    lua += "-- Co-op safe: host runs hysteresis threat music director & transmission/codex triggers;\n";
    lua += "-- every peer resolves local 11-language subtitles via platform().language.\n\n";
    lua += "-- @df:node narrative_header\n";
    lua += "local PACK_ID = \"" + escape_decl_str(slug) + "\"\n";
    lua += "local SUBKIND = \"" + escape_decl_str(subkind) + "\"\n";
    lua += "local MUSIC_STATE_VAR = \"sh_music_state_" + escape_decl_str(slug) + "\"\n";
    lua += "local COMMS_STATE_VAR = \"sh_comms_line_" + escape_decl_str(slug) + "\"\n";
    char tbuf[256];
    std::snprintf(tbuf, sizeof(tbuf),
                  "local BPM = %.2f\nlocal BAR_SEC = %.4f\nlocal COMBAT_ENTER_DELAY = %.3f\nlocal COMBAT_EXIT_DELAY = %.3f\n\n",
                  bpm, (60.0 / bpm) * 4.0, enter_delay, exit_delay);
    lua += tbuf;

    lua += "-- @df:node music_stems\n";
    lua += "local STEM_EVENTS = {\n";
    for (size_t i = 0; i < stem_events.size(); ++i) {
        lua += "    [" + std::to_string(i + 1u) + "] = \"" + escape_decl_str(stem_events[i]) + "\",\n";
    }
    lua += "}\n\n";

    lua += "-- @df:node subtitles_11lang\n";
    lua += "local SUBTITLES_11 = {\n";
    for (int li = 0; li < 11; ++li) {
        const char *bcp = kDoom11Locales[li].bcp47;
        const char *dl  = kDoom11Locales[li].doom_lang;
        std::string txt = (subs0 && subs0->is_obj()) ? subs0->str_or(bcp, "") : "";
        if (txt.empty() && subs0 && subs0->is_obj()) txt = subs0->str_or("en", "Transmission active.");
        if (txt.empty()) txt = "Transmission active.";
        lua += "    [\"" + std::string(dl) + "\"] = \"" + escape_decl_str(txt) + "\",\n";
    }
    lua += "}\n\n";

    char cbuf[256];
    std::snprintf(cbuf, sizeof(cbuf),
                  "local SPEAKER_NAME = \"%s\"\nlocal SUBTITLE_DURATION_S = %.2f\nlocal CODEX_DECL = \"entities/%s\"\n\n",
                  escape_decl_str(speaker).c_str(),
                  static_cast<double>(dur_ms) / 1000.0,
                  escape_decl_str(slug).c_str());
    lua += cbuf;

    lua +=
        "local g_local_stem_idx = 0\n"
        "local g_combat_enter_acc = 0.0\n"
        "local g_combat_exit_acc = 0.0\n"
        "local g_in_combat = false\n"
        "local g_comms_until = -1.0\n"
        "local g_comms_shown_for = nil\n\n"
        "local function resolve_local_subtitle()\n"
        "    local lang = \"english\"\n"
        "    if type(platform) == \"function\" then\n"
        "        local info = platform()\n"
        "        if type(info) == \"table\" and type(info.language) == \"string\" then\n"
        "            lang = info.language\n"
        "        end\n"
        "    end\n"
        "    return SUBTITLES_11[lang] or SUBTITLES_11[\"english\"] or \"\"\n"
        "end\n\n"
        "local function apply_local_music(idx)\n"
        "    local n = tonumber(idx) or 1\n"
        "    if n == g_local_stem_idx then return end\n"
        "    local ev = STEM_EVENTS[n] or STEM_EVENTS[1]\n"
        "    if ev and audio and type(audio.post_event) == \"function\" then\n"
        "        audio.post_event(ev)\n"
        "        g_local_stem_idx = n\n"
        "    end\n"
        "end\n\n"
        "-- @df:node music_hysteresis_director\n"
        "local function host_step_music_director(dt)\n"
        "    if not (net and type(net.is_host) == \"function\" and net.is_host()) then return end\n"
        "    local hostiles = 0\n"
        "    local has_boss = false\n"
        "    for _, e in ipairs(entity.all()) do\n"
        "        if e:alive() and not e:is_player() and e:class() == \"idAI2\" then\n"
        "            hostiles = hostiles + 1\n"
        "            if e:max_health() >= 2500 then has_boss = true end\n"
        "        end\n"
        "    end\n"
        "    if hostiles > 0 then\n"
        "        g_combat_enter_acc = g_combat_enter_acc + dt\n"
        "        g_combat_exit_acc = 0.0\n"
        "        if g_combat_enter_acc >= COMBAT_ENTER_DELAY then g_in_combat = true end\n"
        "    else\n"
        "        g_combat_exit_acc = g_combat_exit_acc + dt\n"
        "        g_combat_enter_acc = 0.0\n"
        "        if g_combat_exit_acc >= COMBAT_EXIT_DELAY then g_in_combat = false end\n"
        "    end\n"
        "    local desired = 1\n"
        "    if g_in_combat then\n"
        "        if has_boss and #STEM_EVENTS >= 5 then desired = 5\n"
        "        elseif hostiles >= 4 and #STEM_EVENTS >= 4 then desired = 4\n"
        "        elseif #STEM_EVENTS >= 3 then desired = 3\n"
        "        else desired = 1 end\n"
        "    end\n"
        "    if tonumber(net.var(MUSIC_STATE_VAR)) ~= desired then\n"
        "        net.set_var(MUSIC_STATE_VAR, desired)\n"
        "        apply_local_music(desired)\n"
        "    end\n"
        "end\n\n"
        "-- @df:node transmission_and_codex_rpc\n"
        "local function send_transmission_all()\n"
        "    if not (net and type(net.is_host) == \"function\" and net.is_host()) then return false end\n"
        "    local t = game.real_time()\n"
        "    net.set_var(COMMS_STATE_VAR, t + SUBTITLE_DURATION_S)\n"
        "    if type(net.send_transmission) == \"function\" then\n"
        "        net.send_transmission(\"all\", { speaker = SPEAKER_NAME, subtitle = resolve_local_subtitle(), duration = SUBTITLE_DURATION_S })\n"
        "    elseif type(net.send_all) == \"function\" then\n"
        "        net.send_all(\"sh_transmission\", PACK_ID, SPEAKER_NAME)\n"
        "    end\n"
        "    return true\n"
        "end\n\n"
        "local function send_codex_all()\n"
        "    if not (net and type(net.is_host) == \"function\" and net.is_host()) then return false end\n"
        "    if type(net.send_codex) == \"function\" then\n"
        "        net.send_codex(\"all\", CODEX_DECL)\n"
        "    elseif type(net.send_all) == \"function\" then\n"
        "        net.send_all(\"sh_codex\", PACK_ID, CODEX_DECL)\n"
        "    end\n"
        "    return true\n"
        "end\n\n"
        "if net and type(net.on) == \"function\" then\n"
        "    net.on(\"sh_transmission\", function(_from, pack_id)\n"
        "        if pack_id == PACK_ID then\n"
        "            g_comms_until = game.real_time() + SUBTITLE_DURATION_S\n"
        "        end\n"
        "    end)\n"
        "    net.on(\"sh_codex\", function(_from, _pack_id, _decl)\n"
        "    end)\n"
        "end\n\n"
        "if net and type(net.on_var) == \"function\" then\n"
        "    net.on_var(MUSIC_STATE_VAR, function(val)\n"
        "        apply_local_music(val)\n"
        "    end)\n"
        "    net.on_var(COMMS_STATE_VAR, function(val)\n"
        "        g_comms_until = tonumber(val) or -1.0\n"
        "    end)\n"
        "end\n\n"
        "on.map_start(function()\n"
        "    if net and type(net.is_host) == \"function\" and net.is_host() then\n"
        "        net.set_var(MUSIC_STATE_VAR, 1)\n"
        "        apply_local_music(1)\n"
        "        if SUBKIND == \"dialogue\" then send_transmission_all() end\n"
        "    else\n"
        "        local cur = net.var(MUSIC_STATE_VAR)\n"
        "        if cur ~= nil then apply_local_music(cur) end\n"
        "    end\n"
        "end)\n\n"
        "on.tick(function()\n"
        "    local dt = (game and type(game.frame_time) == \"function\") and game.frame_time() or (1.0 / 60.0)\n"
        "    if net and type(net.is_host) == \"function\" and net.is_host() then\n"
        "        host_step_music_director(dt)\n"
        "    else\n"
        "        local cur = net.var(MUSIC_STATE_VAR)\n"
        "        if cur ~= nil then apply_local_music(cur) end\n"
        "    end\n"
        "    local now_t = (game and type(game.real_time) == \"function\") and game.real_time() or 0.0\n"
        "    local deadline = tonumber(net.var(COMMS_STATE_VAR)) or g_comms_until\n"
        "    if deadline and now_t <= deadline and g_comms_shown_for ~= deadline then\n"
        "        g_comms_shown_for = deadline\n"
        "        if ui and type(ui.hud_notify) == \"function\" then\n"
        "            ui.hud_notify(SPEAKER_NAME .. \": \" .. resolve_local_subtitle())\n"
        "        end\n"
        "    end\n"
        "end)\n\n"
        "return {\n"
        "    pack_id = PACK_ID,\n"
        "    subkind = SUBKIND,\n"
        "    bpm = BPM,\n"
        "    bar_sec = BAR_SEC,\n"
        "    trigger_transmission = send_transmission_all,\n"
        "    trigger_codex = send_codex_all,\n"
        "}\n";
    return lua;
}

} /* namespace */

int narrative_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
                       const std::string &slug, const char *template_id,
                       char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt;
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    std::string sk  = (subkind && subkind[0]) ? subkind : "";
    std::string tpl = (template_id && template_id[0]) ? template_id : "";
    std::string eff_sk = infer_narrative_subkind(sk, tpl);

    JVal doc;
    build_narrative_template_doc(slug, eff_sk, tpl, doc);

    std::string rel = ".studio/frontier/narrative/" + slug + "." + eff_sk + ".json";
    if (!write_text_tx(mod_dir, rel, json_stringify(doc, true), "frontier.narrative.init", diags)) {
        return 0;
    }
    if (out_sidecar_rel && out_cap > 0) {
        strncpy_s(out_sidecar_rel, out_cap, rel.c_str(), _TRUNCATE);
    }
    return 1;
}

char *narrative_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                             const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt;
    JVal doc;
    if (!doc_json_text || !doc_json_text[0] || !json_parse(doc_json_text, doc) || !doc.is_obj()) {
        build_narrative_template_doc("preview_narrative", "dialogue", "dr_hayden_transmission", doc);
    }
    JVal prev = evaluate_narrative_preview_dom(mod_dir_opt, doc, diags);
    return dup_cstr(json_stringify(prev, false));
}

int narrative_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir,
                          const std::string &sidecar_rel, const std::string &doc_txt,
                          df_frontier_report_t *out_rep, df_diag_list_t *diags)
{
    (void)core_opt;
    const double t0 = now_ms();
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!json_parse(doc_txt.c_str(), doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_NARRATIVE_PARSE_FAILED", sidecar_rel.c_str(), 0,
                    "Could not parse Studio 4 narrative JSON sidecar.");
        return 0;
    }

    std::string inferred_sk = doc.str_or("subkind", "");
    if (inferred_sk.empty()) {
        if (sidecar_rel.find(".music.json") != std::string::npos) inferred_sk = "music";
        else if (sidecar_rel.find(".codex.json") != std::string::npos) inferred_sk = "codex";
        else inferred_sk = "dialogue";
    }
    std::string subkind = infer_narrative_subkind(inferred_sk, doc.str_or("template", ""));
    std::string slug = sanitize_slug(doc.str_or("packId", doc.str_or("slug", "narrative").c_str()), "narrative");

    /* Seed missing sub-blocks from canonical template while preserving authored fields */
    if (!doc.has("music") || !doc.has("dialogue") || !doc.has("codex")) {
        JVal seeded;
        build_narrative_template_doc(slug, subkind, doc.str_or("template", ""), seeded);
        for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
        doc = std::move(seeded);
    }

    /* Hard 1..6 page cap gate on Codex before writing any files! */
    const JVal *codex_arr = doc.get("codex");
    int codex_pages_n = 0;
    if (codex_arr && codex_arr->is_arr() && !codex_arr->arr.empty()) {
        const JVal *pgs = codex_arr->arr[0].get("pages");
        if (pgs && pgs->is_arr()) codex_pages_n = static_cast<int>(pgs->arr.size());
    }
    if (subkind == "codex" && (codex_pages_n < 1 || codex_pages_n > kGui26MaxPages)) {
        char emsg[256];
        std::snprintf(emsg, sizeof(emsg),
                      "Refusing Codex compile for '%s': page count is %d (hard DOOM 2016 GUI 26 Datapad limit is 1..6 pages).",
                      slug.c_str(), codex_pages_n);
        df_diag_add(diags, 2, DF_SEV_ERROR, "DF_FRONTIER_CODEX_PAGE_CAP", sidecar_rel.c_str(), 0, emsg);
        return 0;
    }

    int files_written = 0;

    /* 1. Cook Wwise v113 .wem streams + topological HIRC sounds/<slug>.bnk via df_cook_soundbank */
    struct PendingEvent {
        std::string event_name;
        std::string wem_abs;
        uint32_t short_id;
        float gain_db;
        float max_dist;
    };
    std::vector<PendingEvent> bnk_events;
    std::vector<std::string> lua_stem_events;

    auto cook_wav_file_to_wem = [&](const std::string &ev_name, const std::string &wav_rel_in,
                                  bool stereo_loop, float gain_db, float max_dist) -> bool {
        std::string wav_rel = norm_rel_fwd(wav_rel_in);
        std::string wav_abs = is_abs_path_ascii(wav_rel) ? wav_rel : join_win_path(mod_dir, wav_rel);
        if (wav_rel.empty() || !file_exists_abs(wav_abs)) {
            char emsg[512];
            std::snprintf(emsg, sizeof(emsg),
                          "Audio source file '%s' for event '%s' does not exist on disk. "
                          "Supply a real .wav file or a stock DOOM 2016 soundEvent name.",
                          wav_rel.c_str(), ev_name.c_str());
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_AUDIO_SOURCE_MISSING",
                        wav_rel.empty() ? sidecar_rel.c_str() : wav_rel.c_str(), 0, emsg);
            return false;
        }

        df_audio_pcm_t pcm{};
        if (!df_audio_decode_file(wav_abs.c_str(), &pcm, diags)) return false;
        pcm.has_loop = stereo_loop ? 1 : 0;
        pcm.loop_start = 0u;
        pcm.loop_end = static_cast<uint32_t>(pcm.frame_count > 0 ? pcm.frame_count - 1u : 0u);

        df_cook_wem_ext_req_t wreq{};
        wreq.use_pcm16 = 0; /* Wwise 0x0002 4-bit IMA ADPCM (cbSize=6) */
        wreq.loop_enabled = stereo_loop ? 1 : 0;
        wreq.loop_start_frame = 0u;
        wreq.loop_end_frame = pcm.loop_end;

        uint8_t *wem_bytes = nullptr;
        size_t wem_len = 0u;
        int cok = df_cook_wem_from_pcm(&pcm, &wreq, &wem_bytes, &wem_len, diags);
        df_audio_pcm_free(&pcm);
        if (!cok) return false;

        std::string wem_rel = ".studio/local/audio/" + ev_name + ".wem";
        bool ok_w = write_bytes_tx(mod_dir, wem_rel, wem_bytes, wem_len, "frontier.narrative.wem", diags);
        std::free(wem_bytes);
        if (!ok_w) return false;
        ++files_written;

        PendingEvent pe;
        pe.event_name = ev_name;
        pe.wem_abs = join_win_path(mod_dir, wem_rel);
        pe.short_id = df_audio_fnv1_32((ev_name + "_media").c_str()) & 0x7FFFFFFFu;
        if (pe.short_id == 0u) pe.short_id = 1001u + static_cast<uint32_t>(bnk_events.size());
        pe.gain_db = gain_db;
        pe.max_dist = max_dist;
        bnk_events.push_back(std::move(pe));
        return true;
    };

    std::string primary_event_name = "play_" + slug;
    std::string first_cooked_wav;

    const JVal *mobj = doc.get("music");
    const JVal *stems = mobj ? mobj->get("stems") : nullptr;
    if (stems && stems->is_arr() && !stems->arr.empty()) {
        for (size_t i = 0; i < stems->arr.size(); ++i) {
            const JVal &st = stems->arr[i];
            std::string sid = sanitize_slug(st.str_or("id", ("s" + std::to_string(i)).c_str()), "stem");
            std::string ev = "play_" + slug + "_" + sid;
            std::string wav_p = st.str_or("wavPath", "");
            std::string stock_ev = st.str_or("soundEvent", "");
            bool lp = st.bool_or("loop", true);
            float gdb = static_cast<float>(st.num_or("gainDb", -2.0));
            if (!wav_p.empty()) {
                if (!cook_wav_file_to_wem(ev, wav_p, lp, gdb, 0.0f)) return 0;
                if (first_cooked_wav.empty()) first_cooked_wav = wav_p;
                lua_stem_events.push_back(ev);
            } else if (!stock_ev.empty()) {
                lua_stem_events.push_back(stock_ev);
            } else if (subkind == "music") {
                char emsg[512];
                std::snprintf(emsg, sizeof(emsg),
                              "Music stem '%s' has no wavPath or stock soundEvent specified.",
                              sid.c_str());
                df_diag_add(diags, 3, DF_SEV_ERROR, "DF_AUDIO_SOURCE_MISSING",
                            sidecar_rel.c_str(), 0, emsg);
                return 0;
            }
        }
    }

    const JVal *dlg_arr = doc.get("dialogue");
    if (dlg_arr && dlg_arr->is_arr() && !dlg_arr->arr.empty()) {
        for (size_t i = 0; i < dlg_arr->arr.size(); ++i) {
            const JVal &ln = dlg_arr->arr[i];
            std::string lid = sanitize_slug(ln.str_or("lineId", ("l" + std::to_string(i)).c_str()), "line");
            std::string ev = "play_" + slug + "_" + lid;
            std::string wav_p = ln.str_or("wavPath", "");
            std::string stock_ev = ln.str_or("soundEvent", "");
            if (!wav_p.empty()) {
                if (!cook_wav_file_to_wem(ev, wav_p, false, -1.5f, 45.0f)) return 0;
                if (first_cooked_wav.empty()) first_cooked_wav = wav_p;
            } else if (!stock_ev.empty()) {
                if (primary_event_name == "play_" + slug) primary_event_name = stock_ev;
            } else if (subkind == "dialogue") {
                char emsg[512];
                std::snprintf(emsg, sizeof(emsg),
                              "Dialogue line '%s' has no wavPath or stock soundEvent specified.",
                              lid.c_str());
                df_diag_add(diags, 3, DF_SEV_ERROR, "DF_AUDIO_SOURCE_MISSING",
                            sidecar_rel.c_str(), 0, emsg);
                return 0;
            }
        }
    }

    /* Register primary event play_<slug> from the first real cooked .wav when custom audio exists. */
    if (!first_cooked_wav.empty()) {
        if (!cook_wav_file_to_wem("play_" + slug, first_cooked_wav, subkind == "music", -1.5f,
                                  subkind == "dialogue" ? 45.0f : 0.0f)) {
            return 0;
        }
    } else if (subkind == "music" || subkind == "dialogue") {
        if (lua_stem_events.empty() && primary_event_name == "play_" + slug) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_AUDIO_SOURCE_MISSING", sidecar_rel.c_str(), 0,
                        "Narrative pack requires at least one real .wav file or stock DOOM 2016 soundEvent.");
            return 0;
        }
    }
    if (lua_stem_events.empty()) {
        lua_stem_events.push_back(primary_event_name);
    }

    std::vector<df_cook_bnk_event_t> raw_evs;
    raw_evs.reserve(bnk_events.size());
    for (const auto &pe : bnk_events) {
        df_cook_bnk_event_t e{};
        e.event_name = pe.event_name.c_str();
        e.wem_path = pe.wem_abs.c_str();
        e.wem_short_id = pe.short_id;
        e.volume_db = pe.gain_db;
        e.attenuation_max_dist = pe.max_dist;
        raw_evs.push_back(e);
    }

    /* Ensure bank_name satisfies Rule-46 sounds/<bank>.bnk rules (no _sp, _snapmaps, or initial) */
    std::string bank_stem = slug;
    if (bank_stem == "initial" || bank_stem.find("_sp") != std::string::npos ||
        bank_stem.find("_snapmaps") != std::string::npos) {
        bank_stem = "nar_" + bank_stem;
        for (size_t p = 0; (p = bank_stem.find("_sp", p)) != std::string::npos; ) bank_stem.replace(p, 3u, "_s");
    }

    std::string bnk_rel;
    std::string snd_decl_rel = "sounds/" + slug + ".decl";
    if (!bnk_events.empty()) {
        bnk_rel = "sounds/" + bank_stem + ".bnk";
        std::string bnk_abs = join_win_path(mod_dir, bnk_rel);
        ensure_parent_dirs_abs(bnk_abs);

        std::vector<uint8_t> prior_bnk;
        bool had_bnk = file_exists_abs(bnk_abs) && read_bytes_abs(bnk_abs, prior_bnk);

        df_cook_bnk_req_t breq{};
        breq.bank_name = bank_stem.c_str();
        breq.out_bnk_path = bnk_abs.c_str();
        breq.events = raw_evs.data();
        breq.event_count = raw_evs.size();
        breq.embed_media_didx = 1;
        if (!df_cook_soundbank(&breq, diags)) return 0;

        std::vector<uint8_t> cooked_bnk;
        if (!read_bytes_abs(bnk_abs, cooked_bnk)) return 0;
        if (had_bnk) write_bytes_abs(bnk_abs, prior_bnk.data(), prior_bnk.size());
        else DeleteFileA(bnk_abs.c_str());

        if (!write_bytes_tx(mod_dir, bnk_rel, cooked_bnk.data(), cooked_bnk.size(),
                            "frontier.narrative.bnk", diags)) {
            return 0;
        }
        ++files_written;

        /* 2. Primary Sound Declaration: sounds/<slug>.decl (3-way CST merged) */
        char snd_buf[512];
        std::snprintf(snd_buf, sizeof(snd_buf),
            "// Doomforge Studio 4 Wwise v113 Sound Event ('play_%s' in bank '%s')\n"
            "{\n"
            "\tedit = {\n"
            "\t\tvolume = -1.50;\n"
            "\t\tminDistance = 2.00;\n"
            "\t\tmaxDistance = 48.00;\n"
            "\t}\n"
            "}\n",
            slug.c_str(), bank_stem.c_str());
        if (!write_cooked_decl_merged(mod_dir, snd_decl_rel, snd_buf, "frontier.narrative.sound_decl", nullptr, diags)) {
            return 0;
        }
        ++files_written;
    }

    /* 3. 11-Language Localization Tables:
     *    - Flat string catalog in editor/strings/<slug>.json (Rule-46 strcatalog.h requires flat string->string!)
     *    - All 11 .studio/sources/strings/<doom_lang>.lang tables */
    JVal flat_strings = JVal::make_obj();
    std::vector<std::pair<std::string, std::string>> lang_tables[11];

    auto register_11lang_key = [&](const std::string &str_key, const JVal *lang_map, const std::string &fallback_en) {
        std::string en_val = (lang_map && lang_map->is_obj()) ? lang_map->str_or("en", fallback_en.c_str()) : fallback_en;
        if (en_val.empty()) en_val = fallback_en;
        flat_strings.set(str_key, JVal::make_str(en_val));

        for (int li = 0; li < 11; ++li) {
            std::string v = (lang_map && lang_map->is_obj())
                          ? lang_map->str_or(kDoom11Locales[li].bcp47, en_val.c_str())
                          : en_val;
            if (v.empty()) v = en_val;
            lang_tables[li].emplace_back(str_key, v);
        }
    };

    const JVal *dlg = doc.get("dialogue");
    if (dlg && dlg->is_arr()) {
        for (size_t di = 0; di < dlg->arr.size(); ++di) {
            std::string lid = sanitize_slug(dlg->arr[di].str_or("lineId", ("line_" + std::to_string(di)).c_str()), "line");
            std::string skey = "#str_" + slug + "_" + lid;
            register_11lang_key(skey, dlg->arr[di].get("subtitles"), "Transmission active.");
        }
    }

    int actual_codex_pages = std::clamp(codex_pages_n, 1, kGui26MaxPages);
    std::string codex_hdr_key = "#str_" + slug + "_codex_title";
    if (codex_arr && codex_arr->is_arr() && !codex_arr->arr.empty()) {
        const JVal &cx0 = codex_arr->arr[0];
        register_11lang_key(codex_hdr_key, cx0.get("title"), "Codex Entry");
        const JVal *pgs = cx0.get("pages");
        if (pgs && pgs->is_arr()) {
            int lim = std::min(static_cast<int>(pgs->arr.size()), kGui26MaxPages);
            for (int pi = 0; pi < lim; ++pi) {
                std::string pkey = "#str_" + slug + "_codex_p" + std::to_string(pi);
                std::string h = pgs->arr[static_cast<size_t>(pi)].str_or("heading", "");
                std::string b = pgs->arr[static_cast<size_t>(pi)].str_or("body", "");
                std::string combined = h.empty() ? b : (h + "\n" + b);
                register_11lang_key(pkey, nullptr, combined);
            }
        }
    } else {
        register_11lang_key(codex_hdr_key, nullptr, slug);
        register_11lang_key("#str_" + slug + "_codex_p0", nullptr, "Sentinel archive entry.");
    }

    std::string str_json_rel = "editor/strings/" + slug + ".json";
    if (!write_text_tx(mod_dir, str_json_rel, json_stringify(flat_strings, true),
                       "frontier.narrative.strings_json", diags)) {
        return 0;
    }
    ++files_written;

    for (int li = 0; li < 11; ++li) {
        std::string ltxt = "// DOOM 2016 Localization Table (" + std::string(kDoom11Locales[li].doom_lang) +
                           " / " + std::string(kDoom11Locales[li].bcp47) + ")\n{\n";
        for (const auto &kv : lang_tables[li]) {
            ltxt += "\t\"" + escape_decl_str(kv.first) + "\"\t\"" + escape_decl_str(kv.second) + "\"\n";
        }
        ltxt += "}\n";
        std::string lrel = ".studio/sources/strings/" + std::string(kDoom11Locales[li].doom_lang) + ".lang";
        if (!write_text_tx(mod_dir, lrel, ltxt, "frontier.narrative.lang", diags)) return 0;
        ++files_written;
    }

    /* 4. Voiceover & AudioLog declarations (only when custom audio bank was cooked), plus Codex decl */
    if (!bnk_events.empty()) {
        std::string vo_decl_txt =
            "// Doomforge Studio 4 Voiceover Declaration ('" + slug + "')\n"
            "{\n"
            "\tedit = {\n"
            "\t\tsound = \"sounds/" + slug + "\";\n"
            "\t}\n"
            "}\n";
        /* Native DOOM 2016 decl type folder is decls/aivoiceover/; also mirror sidecar .studio/decls/voiceover/ */
        if (!write_cooked_decl_merged(mod_dir, "decls/aivoiceover/" + slug + ".decl", vo_decl_txt,
                                      "frontier.narrative.aivoiceover", nullptr, diags)) return 0;
        ++files_written;
        if (!write_cooked_decl_merged(mod_dir, ".studio/decls/voiceover/" + slug + ".decl", vo_decl_txt,
                                      "frontier.narrative.voiceover_sidecar", nullptr, diags)) return 0;
        ++files_written;

        std::string al_decl_rel = "decls/audiolog/" + slug + ".decl";
        std::string al_decl_txt =
            "// Doomforge Studio 4 Collectable 3D AudioLog Declaration ('" + slug + "')\n"
            "{\n"
            "\tedit = {\n"
            "\t\tsound = \"sounds/" + slug + "\";\n"
            "\t\theader = \"" + codex_hdr_key + "\";\n"
            "\t}\n"
            "}\n";
        if (!write_cooked_decl_merged(mod_dir, al_decl_rel, al_decl_txt,
                                      "frontier.narrative.audiolog", nullptr, diags)) return 0;
        ++files_written;
    }

    std::string cx_decl_rel = "decls/codex/" + slug + ".decl";
    std::string cx_decl_txt =
        "// Doomforge Studio 4 Codex Lore Declaration ('" + slug + "')\n"
        "{\n"
        "\tedit = {\n"
        "\t\tdisplayName = \"" + codex_hdr_key + "\";\n"
        "\t\tdescription = \"#str_" + slug + "_codex_p0\";\n"
        "\t}\n"
        "}\n";
    if (!write_cooked_decl_merged(mod_dir, cx_decl_rel, cx_decl_txt,
                                  "frontier.narrative.codex", nullptr, diags)) return 0;
    ++files_written;

    /* 5. Co-op safe Lua Narrative & Music Director + .sourcemap.json */
    std::string lua_rel = "scripts/" + slug + "_narrative.lua";
    std::string lua_txt = build_narrative_lua_script(slug, subkind, doc, lua_stem_events);
    if (!write_lua_with_sourcemap(mod_dir, sidecar_rel, lua_rel, lua_txt,
                                  "frontier.narrative.lua", files_written, diags)) {
        return 0;
    }

    /* 6. Placeable Entity Declaration: entities/<slug>.decl (3-way CST merged LAST for Ctrl+Z!) */
    std::string ent_rel = "entities/" + slug + ".decl";
    std::string ent_txt;
    if (subkind == "codex") {
        ent_txt =
            "// Doomforge Studio 4 GUI 26 Datapad Modal Codex Entity ('" + slug + "')\n"
            "{\n"
            "\tedit = {\n"
            "\t\tclass = \"idSnapMapGameEntity_CodexMessage\";\n"
            "\t\trenderModelInfo = {\n"
            "\t\t\tsize = { x = 24.0000; y = 24.0000; z = 36.0000; }\n"
            "\t\t\tmin = { x = -12.0000; y = -12.0000; z = 0.0000; }\n"
            "\t\t\tmax = { x = 12.0000; y = 12.0000; z = 36.0000; }\n"
            "\t\t}\n"
            "\t\tcodexHeader = \"" + codex_hdr_key + "\";\n"
            "\t\tpages = {\n"
            "\t\t\tnum = " + std::to_string(actual_codex_pages) + ";\n";
        for (int pi = 0; pi < actual_codex_pages; ++pi) {
            ent_txt += "\t\t\titem[" + std::to_string(pi) + "] = \"#str_" + slug + "_codex_p" + std::to_string(pi) + "\";\n";
        }
        ent_txt +=
            "\t\t}\n"
            "\t}\n"
            "}\n";
    } else {
        ent_txt =
            "// Doomforge Studio 4 Collectable 3D AudioLog / Music Trigger Entity ('" + slug + "')\n"
            "{\n"
            "\tedit = {\n"
            "\t\tclass = \"idProp_Coop\";\n"
            "\t\trenderModelInfo = {\n"
            "\t\t\tsize = { x = 28.0000; y = 28.0000; z = 44.0000; }\n"
            "\t\t\tmin = { x = -14.0000; y = -14.0000; z = 0.0000; }\n"
            "\t\t\tmax = { x = 14.0000; y = 14.0000; z = 44.0000; }\n"
            "\t\t}\n"
            "\t}\n"
            "}\n";
    }
    if (!write_cooked_decl_merged(mod_dir, ent_rel, ent_txt, "frontier.narrative.entity", nullptr, diags)) {
        return 0;
    }
    ++files_written;

    std::string primary_decl = (subkind == "music" && !bnk_rel.empty()) ? snd_decl_rel : ent_rel;
    if (out_rep) {
        std::memset(out_rep, 0, sizeof(*out_rep));
        out_rep->ok = 1;
        strncpy_s(out_rep->studio, sizeof(out_rep->studio), "narrative", _TRUNCATE);
        strncpy_s(out_rep->subkind, sizeof(out_rep->subkind), subkind.c_str(), _TRUNCATE);
        strncpy_s(out_rep->slug, sizeof(out_rep->slug), slug.c_str(), _TRUNCATE);
        strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->primary_decl_path, sizeof(out_rep->primary_decl_path), primary_decl.c_str(), _TRUNCATE);
        strncpy_s(out_rep->script_path, sizeof(out_rep->script_path), lua_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->artifact_path, sizeof(out_rep->artifact_path), bnk_rel.c_str(), _TRUNCATE);
        out_rep->files_written = files_written;
        out_rep->elapsed_ms = now_ms() - t0;
    }
    return 1;
}

} /* namespace df_fr_b */
