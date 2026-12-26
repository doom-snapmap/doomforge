/* wbaud_lipsync.cpp -- Zero-Cloud Phoneme Lip-Sync Facial .bmd6anim VO Baker.
 * Extracts 30 fps windowed RMS amplitude, zero-crossing rate, and low/high band
 * energy aligned with transcript phonemes (vowels, bilabials, fricatives) to drive
 * jaw_open, lip_wide, lip_funnel, and brow_accent on an 8-joint facial .bmd6skl
 * (or target skeleton) and cooks a valid R1 .bmd6anim + VO .wem/.bnk + recipe.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbaud_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace wbaud {

namespace {

static constexpr double kPi = 3.14159265358979323846;

enum class PhonemeKind {
    Silence = 0,
    OpenVowel,     /* a, e, ah, eh */
    WideVowel,     /* i, ee, y */
    FunnelVowel,   /* o, u, oo, w */
    Bilabial,      /* p, b, m */
    Fricative,     /* f, v, s, z, sh, th */
    Alveolar       /* r, t, d, n, l, k, g */
};

static const char *viseme_label(PhonemeKind k)
{
    switch (k) {
    case PhonemeKind::OpenVowel:   return "open_vowel";
    case PhonemeKind::WideVowel:   return "wide_vowel";
    case PhonemeKind::FunnelVowel: return "funnel_vowel";
    case PhonemeKind::Bilabial:    return "bilabial";
    case PhonemeKind::Fricative:   return "fricative";
    case PhonemeKind::Alveolar:    return "alveolar";
    default:                       return "sil";
    }
}

struct FrameViseme {
    uint32_t frame = 0;
    double time_s = 0.0;
    double rms_db = -120.0;
    double zcr = 0.0;
    double low_ratio = 0.5;
    bool voiced = false;
    float jaw_open = 0.0f;
    float lip_wide = 0.0f;
    float lip_funnel = 0.0f;
    float brow_accent = 0.0f;
    PhonemeKind kind = PhonemeKind::Silence;
};

struct WordPhonemes {
    std::string word;
    std::vector<PhonemeKind> steps;
};

static std::vector<WordPhonemes> parse_transcript_phonemes(const std::string &transcript)
{
    std::vector<WordPhonemes> out;
    std::string cur;
    auto flush_word = [&]() {
        if (cur.empty()) return;
        WordPhonemes wp;
        wp.word = cur;
        for (size_t i = 0; i < cur.size(); ++i) {
            char c = (char)std::tolower((unsigned char)cur[i]);
            char nx = (i + 1 < cur.size()) ? (char)std::tolower((unsigned char)cur[i + 1]) : '\0';
            if ((c == 't' && nx == 'h') || (c == 's' && nx == 'h')) {
                wp.steps.push_back(PhonemeKind::Fricative);
                i++;
                continue;
            }
            if (c == 'o' && nx == 'o') {
                wp.steps.push_back(PhonemeKind::FunnelVowel);
                i++;
                continue;
            }
            if (c == 'e' && (nx == 'e' || nx == 'a')) {
                wp.steps.push_back(PhonemeKind::WideVowel);
                i++;
                continue;
            }
            /* Silent trailing 'e' on >= 4-letter English words like "done" */
            if (c == 'e' && i + 1 == cur.size() && cur.size() >= 4) {
                continue;
            }
            switch (c) {
            case 'a': case 'e':
                wp.steps.push_back(PhonemeKind::OpenVowel);
                break;
            case 'i': case 'y':
                wp.steps.push_back(PhonemeKind::WideVowel);
                break;
            case 'o': case 'u': case 'w':
                wp.steps.push_back(PhonemeKind::FunnelVowel);
                break;
            case 'p': case 'b': case 'm':
                wp.steps.push_back(PhonemeKind::Bilabial);
                break;
            case 'f': case 'v': case 's': case 'z': case 'c': case 'x':
                wp.steps.push_back(PhonemeKind::Fricative);
                break;
            default:
                if (std::isalpha((unsigned char)c)) {
                    wp.steps.push_back(PhonemeKind::Alveolar);
                }
                break;
            }
        }
        if (wp.steps.empty()) wp.steps.push_back(PhonemeKind::OpenVowel);
        out.push_back(std::move(wp));
        cur.clear();
    };

    for (unsigned char ch : transcript) {
        if (std::isalpha(ch) || ch == '\'') cur.push_back((char)ch);
        else flush_word();
    }
    flush_word();
    return out;
}

/* Synthesize a multi-syllable speech-like demo WAV when requested from UI without an external file. */
static bool synthesize_demo_speech_pcm(df_audio_pcm_t &out_pcm)
{
    std::memset(&out_pcm, 0, sizeof(out_pcm));
    const uint32_t sr = 48000;
    const double dur_s = 1.80;
    const size_t frames = (size_t)(dur_s * (double)sr);
    int16_t *buf = (int16_t *)std::calloc(frames, sizeof(int16_t));
    if (!buf) return false;

    /* 4 distinct speech syllables separated by silent pauses */
    struct Burst { double t0; double t1; bool fric; double f0; };
    const Burst bursts[] = {
        { 0.15, 0.36, false, 145.0 },
        { 0.36, 0.44, true,  0.0   },
        { 0.62, 0.88, false, 165.0 },
        { 1.08, 1.20, true,  0.0   },
        { 1.20, 1.52, false, 130.0 }
    };
    uint32_t rng = 0x9E3779B9u;
    for (const auto &b : bursts) {
        size_t f0 = (size_t)(b.t0 * sr);
        size_t f1 = std::min(frames, (size_t)(b.t1 * sr));
        for (size_t f = f0; f < f1; ++f) {
            double u = (double)(f - f0) / (double)std::max<size_t>(1, f1 - f0);
            double win = std::sin(kPi * u);
            double s = 0.0;
            if (b.fric) {
                rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
                double white = ((double)(rng & 0xFFFFu) / 32768.0) - 1.0;
                static double prev = 0.0;
                s = (white - 0.85 * prev) * 0.38;
                prev = white;
            } else {
                double t = (double)f / (double)sr;
                s = 0.55 * std::sin(2.0 * kPi * b.f0 * t)
                  + 0.30 * std::sin(2.0 * kPi * (b.f0 * 2.0) * t)
                  + 0.15 * std::sin(2.0 * kPi * 720.0 * t);
            }
            int q = (int)std::llround(s * win * 24000.0);
            buf[f] = (int16_t)std::clamp(q, -32767, 32767);
        }
    }
    out_pcm.samples = buf;
    out_pcm.frame_count = frames;
    out_pcm.sample_rate = sr;
    out_pcm.channels = 1;
    return true;
}

static void extract_30fps_lipsync_envelope(const df_audio_pcm_t &pcm,
                                           const std::string &transcript,
                                           double silence_floor_db,
                                           std::vector<FrameViseme> &out_env)
{
    out_env.clear();
    const uint32_t fps = 30u;
    double duration_s = (pcm.sample_rate > 0)
                      ? ((double)pcm.frame_count / (double)pcm.sample_rate)
                      : 0.1;
    uint32_t num_frames = std::max<uint32_t>(4u, (uint32_t)std::ceil(duration_s * (double)fps) + 1u);
    if (num_frames > 4096u) num_frames = 4096u;
    out_env.resize(num_frames);

    /* Downmix PCM to normalized float mono */
    std::vector<float> mono(pcm.frame_count, 0.0f);
    for (size_t i = 0; i < pcm.frame_count; ++i) {
        float acc = 0.0f;
        for (uint16_t c = 0; c < pcm.channels; ++c) {
            acc += (float)pcm.samples[i * pcm.channels + c] / 32768.0f;
        }
        mono[i] = acc / (float)pcm.channels;
    }

    const size_t win_half = std::max<size_t>(64u, (size_t)(pcm.sample_rate / (fps * 2u)));
    const double dt_sr = 1.0 / (double)std::max<uint32_t>(1u, pcm.sample_rate);
    const double rc_lp = 1.0 / (2.0 * kPi * 1100.0);
    const double alpha_lp = dt_sr / (rc_lp + dt_sr);
    const double rc_hp = 1.0 / (2.0 * kPi * 1900.0);
    const double alpha_hp = rc_hp / (rc_hp + dt_sr);

    double peak_rms_db = -120.0;
    for (uint32_t f = 0; f < num_frames; ++f) {
        FrameViseme &fv = out_env[f];
        fv.frame = f;
        fv.time_s = (double)f / (double)fps;
        size_t center = (size_t)std::llround(fv.time_s * (double)pcm.sample_rate);
        size_t s0 = (center > win_half) ? (center - win_half) : 0;
        size_t s1 = std::min(pcm.frame_count, center + win_half);

        if (s1 <= s0 + 2) {
            fv.rms_db = -120.0;
            continue;
        }

        double sum_sq = 0.0;
        double e_low = 0.0;
        double e_high = 0.0;
        double lp = 0.0;
        double hp = 0.0;
        double prev_x = mono[s0];
        size_t zc = 0;
        size_t n = s1 - s0;

        for (size_t i = s0; i < s1; ++i) {
            double u = (double)(i - s0) / (double)(n - 1);
            double hann = 0.5 - 0.5 * std::cos(2.0 * kPi * u);
            double x = (double)mono[i];
            double xw = x * hann;
            sum_sq += xw * xw;

            lp = lp + alpha_lp * (x - lp);
            hp = alpha_hp * (hp + x - prev_x);
            e_low += (lp * hann) * (lp * hann);
            e_high += (hp * hann) * (hp * hann);

            if (i > s0 && ((x >= 0.0 && prev_x < 0.0) || (x < 0.0 && prev_x >= 0.0))) {
                zc++;
            }
            prev_x = x;
        }

        /* Hann window coherent RMS correction (sqrt(8/3) = 1.63299) */
        double rms = std::sqrt(sum_sq / (double)n) * 1.63299;
        fv.rms_db = (rms > 1e-6) ? (20.0 * std::log10(rms)) : -120.0;
        fv.zcr = (double)zc / (double)(n - 1);
        fv.low_ratio = e_low / (e_low + e_high + 1e-12);
        if (fv.rms_db > peak_rms_db) peak_rms_db = fv.rms_db;
    }

    /* Adaptive speech gate: silent pauses stay strictly unvoiced (0.0 jaw opening). */
    double gate_db = std::max(silence_floor_db, peak_rms_db - 26.0);
    for (auto &fv : out_env) {
        fv.voiced = (fv.rms_db >= gate_db);
    }

    /* Collect contiguous voiced speech islands */
    struct Island { uint32_t f0; uint32_t f1; };
    std::vector<Island> islands;
    for (uint32_t f = 0; f < num_frames; ) {
        if (!out_env[f].voiced) { f++; continue; }
        uint32_t f1 = f;
        while (f1 + 1 < num_frames && out_env[f1 + 1].voiced) f1++;
        islands.push_back({ f, f1 });
        f = f1 + 1;
    }

    /* Align optional transcript words across voiced speech islands */
    std::vector<WordPhonemes> words = parse_transcript_phonemes(transcript);
    std::vector<PhonemeKind> transcript_frame_hint(num_frames, PhonemeKind::Silence);

    if (!words.empty() && !islands.empty()) {
        size_t total_voiced = 0;
        for (const auto &isl : islands) total_voiced += (size_t)(isl.f1 - isl.f0 + 1u);

        /* Flatten all word phonemes weighted across islands */
        size_t word_cursor = 0;
        size_t seen_voiced = 0;
        for (size_t ii = 0; ii < islands.size(); ++ii) {
            uint32_t len_f = islands[ii].f1 - islands[ii].f0 + 1u;
            seen_voiced += len_f;
            size_t target_end_word = (ii + 1 == islands.size())
                                   ? words.size()
                                   : std::max(word_cursor + 1,
                                              (size_t)std::llround((double)words.size() * (double)seen_voiced / (double)total_voiced));
            if (target_end_word > words.size()) target_end_word = words.size();

            std::vector<PhonemeKind> seq;
            for (size_t w = word_cursor; w < target_end_word; ++w) {
                for (PhonemeKind pk : words[w].steps) seq.push_back(pk);
            }
            if (seq.empty()) {
                const auto &fallback_w = words[std::min(word_cursor, words.size() - 1)];
                seq = fallback_w.steps;
            }
            word_cursor = std::min(words.size(), target_end_word);

            for (uint32_t k = 0; k < len_f; ++k) {
                size_t si = (seq.size() * (size_t)k) / (size_t)len_f;
                if (si >= seq.size()) si = seq.size() - 1;
                transcript_frame_hint[islands[ii].f0 + k] = seq[si];
            }
        }
    }

    /* Drive per-frame jaw_open, lip_wide, lip_funnel, and brow_accent */
    std::vector<float> raw_jaw(num_frames, 0.0f);
    std::vector<float> raw_wide(num_frames, 0.0f);
    std::vector<float> raw_funnel(num_frames, 0.0f);
    std::vector<float> raw_brow(num_frames, 0.0f);

    double dyn_span = std::max(6.0, peak_rms_db - gate_db);
    for (uint32_t f = 0; f < num_frames; ++f) {
        FrameViseme &fv = out_env[f];
        if (!fv.voiced) {
            fv.kind = PhonemeKind::Silence;
            continue;
        }

        float amp = (float)std::clamp((fv.rms_db - gate_db) / dyn_span, 0.0, 1.0);
        amp = std::pow(amp, 0.72f); /* perceptual speech loudness curve */

        /* Acoustic classifier baseline */
        bool is_acoustic_fric = (fv.zcr > 0.19) || (fv.low_ratio < 0.35);
        PhonemeKind pk = transcript_frame_hint[f];
        if (pk == PhonemeKind::Silence) {
            if (is_acoustic_fric) pk = PhonemeKind::Fricative;
            else if (fv.low_ratio > 0.78) pk = PhonemeKind::OpenVowel;
            else if (fv.low_ratio > 0.58) pk = PhonemeKind::FunnelVowel;
            else pk = PhonemeKind::WideVowel;
        } else if (is_acoustic_fric && fv.zcr > 0.25) {
            /* High-ZCR sibilant burst overrides vowel tail accurately */
            pk = PhonemeKind::Fricative;
        }
        fv.kind = pk;

        float jaw_w = 0.75f, wide_w = 0.30f, fun_w = 0.20f;
        switch (pk) {
        case PhonemeKind::OpenVowel:
            jaw_w = 1.00f; wide_w = 0.35f; fun_w = 0.15f;
            break;
        case PhonemeKind::WideVowel:
            jaw_w = 0.62f; wide_w = 0.85f; fun_w = 0.10f;
            break;
        case PhonemeKind::FunnelVowel:
            jaw_w = 0.70f; wide_w = 0.10f; fun_w = 0.90f;
            break;
        case PhonemeKind::Bilabial:
            jaw_w = 0.22f; wide_w = 0.20f; fun_w = 0.35f;
            break;
        case PhonemeKind::Fricative:
            jaw_w = 0.30f; wide_w = 0.60f; fun_w = 0.15f;
            break;
        case PhonemeKind::Alveolar:
            jaw_w = 0.52f; wide_w = 0.35f; fun_w = 0.20f;
            break;
        default:
            jaw_w = 0.0f; wide_w = 0.0f; fun_w = 0.0f;
            break;
        }

        /* Blend acoustic band energy ratio so vowel formants open wider than sibilants */
        float acoustic_open = (float)std::clamp(0.35 + 0.65 * fv.low_ratio * (1.0 - std::min(0.8, fv.zcr * 2.0)), 0.25, 1.0);
        raw_jaw[f] = std::clamp(amp * (0.55f * jaw_w + 0.45f * acoustic_open), 0.0f, 1.0f);
        raw_wide[f] = std::clamp(amp * wide_w, 0.0f, 1.0f);
        raw_funnel[f] = std::clamp(amp * fun_w, 0.0f, 1.0f);
        raw_brow[f] = (amp > 0.65f) ? std::clamp((amp - 0.65f) * 2.4f, 0.0f, 1.0f) : 0.0f;
    }

    /* Smooth co-articulation across voiced frames while enforcing strict 0.0 rest in silent pauses! */
    for (uint32_t f = 0; f < num_frames; ++f) {
        FrameViseme &fv = out_env[f];
        if (!fv.voiced) {
            /* Single transition frame decay at speech offset, then exact 0.0 rest */
            bool prev_v = (f > 0 && out_env[f - 1].voiced);
            if (prev_v && fv.rms_db > gate_db - 6.0) {
                fv.jaw_open = raw_jaw[f - 1] * 0.18f;
                fv.lip_wide = raw_wide[f - 1] * 0.18f;
                fv.lip_funnel = raw_funnel[f - 1] * 0.18f;
                fv.brow_accent = raw_brow[f - 1] * 0.20f;
            } else {
                fv.jaw_open = 0.0f;
                fv.lip_wide = 0.0f;
                fv.lip_funnel = 0.0f;
                fv.brow_accent = 0.0f;
            }
            continue;
        }
        float j0 = (f > 0) ? raw_jaw[f - 1] : raw_jaw[f];
        float j1 = raw_jaw[f];
        float j2 = (f + 1 < num_frames) ? raw_jaw[f + 1] : raw_jaw[f];
        fv.jaw_open = std::clamp(0.22f * j0 + 0.58f * j1 + 0.20f * j2, 0.0f, 1.0f);
        fv.lip_wide = std::clamp(0.25f * ((f > 0) ? raw_wide[f - 1] : raw_wide[f]) + 0.75f * raw_wide[f], 0.0f, 1.0f);
        fv.lip_funnel = std::clamp(0.25f * ((f > 0) ? raw_funnel[f - 1] : raw_funnel[f]) + 0.75f * raw_funnel[f], 0.0f, 1.0f);
        fv.brow_accent = std::clamp(0.35f * ((f > 0) ? raw_brow[f - 1] : raw_brow[f]) + 0.65f * raw_brow[f], 0.0f, 1.0f);
    }
}

/* Append 4-byte aligned binary chunk to glTF .bin buffer and return byteOffset. */
static size_t bin_append_f32(std::vector<uint8_t> &bin, const float *vals, size_t count)
{
    while (bin.size() & 3u) bin.push_back(0u);
    size_t off = bin.size();
    size_t bytes = count * sizeof(float);
    bin.resize(off + bytes);
    std::memcpy(bin.data() + off, vals, bytes);
    return off;
}

static size_t bin_append_u16(std::vector<uint8_t> &bin, const uint16_t *vals, size_t count)
{
    while (bin.size() & 3u) bin.push_back(0u);
    size_t off = bin.size();
    size_t bytes = count * sizeof(uint16_t);
    bin.resize(off + bytes);
    std::memcpy(bin.data() + off, vals, bytes);
    return off;
}

static void axis_angle_x_quat(float deg, float out_q[4])
{
    float half = (deg * (float)kPi / 180.0f) * 0.5f;
    out_q[0] = std::sin(half);
    out_q[1] = 0.0f;
    out_q[2] = 0.0f;
    out_q[3] = std::cos(half);
}

static void quat_mul(const float a[4], const float b[4], float out[4])
{
    out[0] = a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1];
    out[1] = a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0];
    out[2] = a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3];
    out[3] = a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2];
}

/* Build an 8-joint glTF 2.0 scene + 30 fps facial animation (Y-up glTF coordinates)
 * and cook both meshes/<name>_face.bmd6skl (when auto-rigged) and animations/<name>.bmd6anim
 * through df_cook_model so R1 framesets, R-004 invariants, and skeleton CRCs match 100%.
 */
static bool cook_lipsync_rig_and_anim(df_coedit_bus_t *bus,
                                      const char *mod_dir,
                                      const std::string &vo_name,
                                      const std::string &caller_skel_param,
                                      const std::vector<FrameViseme> &env,
                                      std::string &out_skel_rel,
                                      std::string &out_anim_rel,
                                      df_md6anim_info_t &out_anim_info,
                                      df_diag_list_t *diags)
{
    const uint32_t nf = (uint32_t)env.size();
    std::string stage_dir_rel = ".studio/local/lipsync";
    std::string stage_dir_win = join_path_win(mod_dir, stage_dir_rel);

    struct JointDef {
        std::string name;
        int parent = -1;
        float t[3] = { 0.0f, 0.0f, 0.0f };
        float q[4] = { 0.0f, 0.0f, 0.0f, 1.0f };
    };

    std::vector<JointDef> joints;
    int idx_jaw = -1, idx_lip_l = -1, idx_lip_r = -1, idx_lip_up = -1, idx_brow = -1, idx_head = -1;
    std::string target_skel_abs;

    if (!caller_skel_param.empty()) {
        target_skel_abs = resolve_input_path(mod_dir, caller_skel_param);
        std::vector<uint8_t> skl_raw;
        if (!read_file_bytes_win(target_skel_abs, skl_raw)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "WB_LIPSYNC_SKEL_READ", target_skel_abs.c_str(), 0,
                        "Could not read supplied facial .bmd6skl.");
            return false;
        }
        df_md6skl_parsed_t parsed{};
        if (!df_md6skl_parse(skl_raw.data(), skl_raw.size(), &parsed, diags)) {
            return false;
        }
        /* For non-root child joints, local transforms under parent are basis-invariant when parent is represented;
         * keep exact joint names so df_md6_build_rig_from_scene maps them 1:1 to target_skl!
         */
        for (uint16_t j = 0; j < parsed.num_joints; ++j) {
            JointDef jd;
            jd.name = parsed.joints[j].name;
            jd.parent = parsed.joints[j].parent;
            std::memcpy(jd.t, parsed.joints[j].local_trans, 12);
            std::memcpy(jd.q, parsed.joints[j].local_quat, 16);
            std::string low = to_lower_ascii(jd.name);
            if (idx_jaw < 0 && low.find("jaw") != std::string::npos) idx_jaw = (int)j;
            else if (idx_lip_up < 0 && (low.find("lip_up") != std::string::npos || low.find("upperlip") != std::string::npos)) idx_lip_up = (int)j;
            else if (idx_lip_l < 0 && low.find("lip") != std::string::npos && low.find("l") != std::string::npos) idx_lip_l = (int)j;
            else if (idx_lip_r < 0 && low.find("lip") != std::string::npos && low.find("r") != std::string::npos) idx_lip_r = (int)j;
            else if (idx_brow < 0 && low.find("brow") != std::string::npos) idx_brow = (int)j;
            else if (idx_head < 0 && low.find("head") != std::string::npos) idx_head = (int)j;
            joints.push_back(jd);
        }
        if (idx_jaw < 0 && parsed.num_joints > 1) idx_jaw = (idx_head >= 0) ? idx_head : 1;
        df_md6skl_free(&parsed);
        out_skel_rel = is_abs_path(caller_skel_param) ? caller_skel_param : norm_rel_fwd(caller_skel_param);
    } else {
        /* Auto-generate clean 8-joint facial skeleton (nj = 8, safely <= 8 outside R-004 8 < nj < 24 window!).
         * Coordinates in glTF Y-up (+Y up, +Z forward):
         *   0: origin, 1: root, 2: head, 3: jaw, 4: lip_l, 5: lip_r, 6: lip_upper, 7: brow
         */
        joints = {
            { "origin",    -1, { 0.0f,  0.0f, 0.0f }, { 0, 0, 0, 1 } },
            { "root",       0, { 0.0f,  0.0f, 0.0f }, { 0, 0, 0, 1 } },
            { "head",       1, { 0.0f, 64.0f, 0.0f }, { 0, 0, 0, 1 } },
            { "jaw",        2, { 0.0f, -4.0f, 2.0f }, { 0, 0, 0, 1 } },
            { "lip_l",      2, { 2.5f, -2.0f, 4.0f }, { 0, 0, 0, 1 } },
            { "lip_r",      2, {-2.5f, -2.0f, 4.0f }, { 0, 0, 0, 1 } },
            { "lip_upper",  2, { 0.0f, -1.0f, 4.5f }, { 0, 0, 0, 1 } },
            { "brow",       2, { 0.0f,  5.0f, 4.0f }, { 0, 0, 0, 1 } }
        };
        idx_head = 2; idx_jaw = 3; idx_lip_l = 4; idx_lip_r = 5; idx_lip_up = 6; idx_brow = 7;
        out_skel_rel = "meshes/" + vo_name + "_face.bmd6skl";
        target_skel_abs = join_path_win(mod_dir, out_skel_rel);
    }

    /* Build binary buffer (.bin):
     * - minimal 3-vertex skinned triangle so DF_MODEL_SKELETAL_MD6 can emit .bmd6skl cleanly
     * - shared time track (nf floats at 30 fps)
     * - animated TRS tracks for jaw, lip_l, lip_r, lip_upper, brow, head
     */
    std::vector<uint8_t> bin;
    const float tri_pos[9] = { 0.0f, 60.0f, 0.0f,  2.0f, 60.0f, 0.0f,  0.0f, 64.0f, 2.0f };
    const float tri_nrm[9] = { 0.0f, 0.0f, 1.0f,   0.0f, 0.0f, 1.0f,   0.0f, 0.0f, 1.0f };
    const float tri_uv[6]  = { 0.0f, 0.0f,  1.0f, 0.0f,  0.0f, 1.0f };
    const uint16_t tri_jnt[12] = { 2, 3, 0, 0,  3, 4, 0, 0,  6, 7, 0, 0 };
    const float tri_wgt[12] = { 0.5f, 0.5f, 0, 0,  0.5f, 0.5f, 0, 0,  0.5f, 0.5f, 0, 0 };
    const uint16_t tri_idx[3] = { 0, 1, 2 };

    size_t off_pos = bin_append_f32(bin, tri_pos, 9);
    size_t off_nrm = bin_append_f32(bin, tri_nrm, 9);
    size_t off_uv  = bin_append_f32(bin, tri_uv, 6);
    size_t off_jnt = bin_append_u16(bin, tri_jnt, 12);
    size_t off_wgt = bin_append_f32(bin, tri_wgt, 12);
    size_t off_idx = bin_append_u16(bin, tri_idx, 3);

    std::vector<float> times(nf);
    for (uint32_t f = 0; f < nf; ++f) times[f] = (float)f / 30.0f;
    size_t off_times = bin_append_f32(bin, times.data(), nf);

    struct AnimTrackData {
        int joint_idx = -1;
        size_t off_rot = 0;
        size_t off_pos = 0;
    };
    std::vector<AnimTrackData> tracks;

    auto add_joint_track = [&](int jidx, int role) {
        if (jidx < 0 || (size_t)jidx >= joints.size()) return;
        const JointDef &jd = joints[(size_t)jidx];
        std::vector<float> rots((size_t)nf * 4u);
        std::vector<float> pos((size_t)nf * 3u);
        for (uint32_t f = 0; f < nf; ++f) {
            const FrameViseme &fv = env[f];
            float dq[4] = { 0.0f, 0.0f, 0.0f, 1.0f };
            float dt[3] = { 0.0f, 0.0f, 0.0f };
            if (role == 0) { /* jaw */
                axis_angle_x_quat(fv.jaw_open * 24.0f, dq);
                dt[1] = -1.25f * fv.jaw_open;
            } else if (role == 1) { /* lip_l */
                axis_angle_x_quat(fv.lip_funnel * 8.0f - fv.lip_wide * 5.0f, dq);
                dt[0] = 0.65f * fv.lip_wide - 0.35f * fv.lip_funnel;
                dt[2] = 0.45f * fv.lip_funnel;
            } else if (role == 2) { /* lip_r */
                axis_angle_x_quat(fv.lip_funnel * 8.0f - fv.lip_wide * 5.0f, dq);
                dt[0] = -0.65f * fv.lip_wide + 0.35f * fv.lip_funnel;
                dt[2] = 0.45f * fv.lip_funnel;
            } else if (role == 3) { /* lip_upper */
                axis_angle_x_quat(-6.0f * (0.4f * fv.jaw_open + 0.6f * fv.lip_funnel), dq);
                dt[1] = 0.35f * fv.jaw_open;
                dt[2] = 0.35f * fv.lip_funnel;
            } else if (role == 4) { /* brow */
                axis_angle_x_quat(-7.5f * fv.brow_accent, dq);
                dt[1] = 0.70f * fv.brow_accent;
            } else if (role == 5) { /* head subtle prosodic nod */
                axis_angle_x_quat(2.5f * fv.brow_accent, dq);
            }
            float q_out[4];
            quat_mul(jd.q, dq, q_out);
            std::memcpy(&rots[(size_t)f * 4u], q_out, 16);
            pos[(size_t)f * 3u + 0] = jd.t[0] + dt[0];
            pos[(size_t)f * 3u + 1] = jd.t[1] + dt[1];
            pos[(size_t)f * 3u + 2] = jd.t[2] + dt[2];
        }
        AnimTrackData td;
        td.joint_idx = jidx;
        td.off_rot = bin_append_f32(bin, rots.data(), rots.size());
        td.off_pos = bin_append_f32(bin, pos.data(), pos.size());
        tracks.push_back(td);
    };

    add_joint_track(idx_jaw, 0);
    add_joint_track(idx_lip_l, 1);
    add_joint_track(idx_lip_r, 2);
    add_joint_track(idx_lip_up, 3);
    add_joint_track(idx_brow, 4);
    if (idx_head >= 0 && idx_head != idx_jaw) add_joint_track(idx_head, 5);

    std::string bin_name = vo_name + "_lipsync.bin";
    std::string gltf_win = join_path_win(stage_dir_win, vo_name + "_lipsync.gltf");
    std::string bin_win  = join_path_win(stage_dir_win, bin_name);
    if (!write_raw_file_win(bin_win, bin.data(), bin.size())) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WB_LIPSYNC_STAGE_IO", bin_win.c_str(), 0,
                    "Could not write staging glTF .bin buffer.");
        return false;
    }

    /* Emit glTF 2.0 JSON: node 0 is mesh container, nodes 1..N are the facial skeleton joints */
    std::vector<std::vector<int>> children_of(joints.size());
    std::vector<int> root_joints;
    for (size_t j = 0; j < joints.size(); ++j) {
        int p = joints[j].parent;
        if (p >= 0 && (size_t)p < joints.size()) children_of[(size_t)p].push_back((int)j + 1);
        else root_joints.push_back((int)j + 1);
    }

    JOut g;
    g.begin_obj();
    g.key("asset"); g.begin_obj(); g.kv_cstr("version", "2.0"); g.end_obj();
    g.kv_int("scene", 0);
    g.key("scenes"); g.begin_arr();
    g.begin_obj();
    g.key("nodes"); g.begin_arr();
    g.val_int(0);
    for (int rn : root_joints) g.val_int(rn);
    g.end_arr();
    g.end_obj();
    g.end_arr();

    g.key("nodes"); g.begin_arr();
    /* Node 0: helper skinned mesh node */
    g.begin_obj();
    g.kv_cstr("name", "face_helper_mesh");
    g.kv_int("mesh", 0);
    g.kv_int("skin", 0);
    g.end_obj();
    for (size_t j = 0; j < joints.size(); ++j) {
        g.begin_obj();
        g.kv_str("name", joints[j].name);
        g.key("translation"); g.begin_arr();
        g.val_num(joints[j].t[0]); g.val_num(joints[j].t[1]); g.val_num(joints[j].t[2]);
        g.end_arr();
        g.key("rotation"); g.begin_arr();
        g.val_num(joints[j].q[0]); g.val_num(joints[j].q[1]);
        g.val_num(joints[j].q[2]); g.val_num(joints[j].q[3]);
        g.end_arr();
        if (!children_of[j].empty()) {
            g.key("children"); g.begin_arr();
            for (int cn : children_of[j]) g.val_int(cn);
            g.end_arr();
        }
        g.end_obj();
    }
    g.end_arr();

    g.key("skins"); g.begin_arr();
    g.begin_obj();
    g.key("joints"); g.begin_arr();
    for (size_t j = 0; j < joints.size(); ++j) g.val_int((int64_t)j + 1);
    g.end_arr();
    g.end_obj();
    g.end_arr();

    g.key("materials"); g.begin_arr();
    g.begin_obj(); g.kv_cstr("name", "materials/face_rig"); g.end_obj();
    g.end_arr();

    g.key("meshes"); g.begin_arr();
    g.begin_obj();
    g.kv_cstr("name", "face_mesh");
    g.key("primitives"); g.begin_arr();
    g.begin_obj();
    g.key("attributes"); g.begin_obj();
    g.kv_int("POSITION", 0);
    g.kv_int("NORMAL", 1);
    g.kv_int("TEXCOORD_0", 2);
    g.kv_int("JOINTS_0", 3);
    g.kv_int("WEIGHTS_0", 4);
    g.end_obj();
    g.kv_int("indices", 5);
    g.kv_int("material", 0);
    g.end_obj();
    g.end_arr();
    g.end_obj();
    g.end_arr();

    /* BufferViews & Accessors */
    struct BV { size_t off; size_t len; const char *type; int comp; size_t cnt; bool has_minmax; float mn; float mx; };
    std::vector<BV> views = {
        { off_pos,   9 * 4,  "VEC3",   5126, 3, false, 0, 0 },
        { off_nrm,   9 * 4,  "VEC3",   5126, 3, false, 0, 0 },
        { off_uv,    6 * 4,  "VEC2",   5126, 3, false, 0, 0 },
        { off_jnt,   12 * 2, "VEC4",   5123, 3, false, 0, 0 },
        { off_wgt,   12 * 4, "VEC4",   5126, 3, false, 0, 0 },
        { off_idx,   3 * 2,  "SCALAR", 5123, 3, false, 0, 0 },
        { off_times, (size_t)nf * 4, "SCALAR", 5126, nf, true, 0.0f, times.back() }
    };
    for (const auto &tr : tracks) {
        views.push_back({ tr.off_rot, (size_t)nf * 16, "VEC4", 5126, nf, false, 0, 0 });
        views.push_back({ tr.off_pos, (size_t)nf * 12, "VEC3", 5126, nf, false, 0, 0 });
    }

    g.key("buffers"); g.begin_arr();
    g.begin_obj();
    g.kv_str("uri", bin_name);
    g.kv_int("byteLength", (int64_t)bin.size());
    g.end_obj();
    g.end_arr();

    g.key("bufferViews"); g.begin_arr();
    for (const auto &bv : views) {
        g.begin_obj();
        g.kv_int("buffer", 0);
        g.kv_int("byteOffset", (int64_t)bv.off);
        g.kv_int("byteLength", (int64_t)bv.len);
        g.end_obj();
    }
    g.end_arr();

    g.key("accessors"); g.begin_arr();
    for (size_t i = 0; i < views.size(); ++i) {
        const auto &bv = views[i];
        g.begin_obj();
        g.kv_int("bufferView", (int64_t)i);
        g.kv_int("componentType", bv.comp);
        g.kv_int("count", (int64_t)bv.cnt);
        g.kv_cstr("type", bv.type);
        if (bv.has_minmax) {
            g.key("min"); g.begin_arr(); g.val_num(bv.mn); g.end_arr();
            g.key("max"); g.begin_arr(); g.val_num(bv.mx); g.end_arr();
        }
        g.end_obj();
    }
    g.end_arr();

    g.key("animations"); g.begin_arr();
    g.begin_obj();
    g.kv_str("name", vo_name + "_lipsync");
    g.key("samplers"); g.begin_arr();
    for (size_t ti = 0; ti < tracks.size(); ++ti) {
        int acc_rot = 7 + (int)ti * 2;
        int acc_pos = 7 + (int)ti * 2 + 1;
        g.begin_obj(); g.kv_int("input", 6); g.kv_int("output", acc_rot); g.kv_cstr("interpolation", "LINEAR"); g.end_obj();
        g.begin_obj(); g.kv_int("input", 6); g.kv_int("output", acc_pos); g.kv_cstr("interpolation", "LINEAR"); g.end_obj();
    }
    g.end_arr();
    g.key("channels"); g.begin_arr();
    for (size_t ti = 0; ti < tracks.size(); ++ti) {
        int node_id = tracks[ti].joint_idx + 1;
        g.begin_obj();
        g.kv_int("sampler", (int64_t)ti * 2);
        g.key("target"); g.begin_obj(); g.kv_int("node", node_id); g.kv_cstr("path", "rotation"); g.end_obj();
        g.end_obj();

        g.begin_obj();
        g.kv_int("sampler", (int64_t)ti * 2 + 1);
        g.key("target"); g.begin_obj(); g.kv_int("node", node_id); g.kv_cstr("path", "translation"); g.end_obj();
        g.end_obj();
    }
    g.end_arr();
    g.end_obj();
    g.end_arr();
    g.end_obj();

    if (!write_raw_file_win(gltf_win, g.str().data(), g.str().size())) {
        return false;
    }

    /* Step A: If no external skeleton was supplied, cook the 8-joint .bmd6skl via DF_MODEL_SKELETAL_MD6
     * in staging and commit meshes/<vo_name>_face.bmd6skl transactionally!
     */
    if (caller_skel_param.empty()) {
        std::string stage_md6_win = join_path_win(stage_dir_win, vo_name + "_face.bmd6model");
        std::string stage_skl_win = join_path_win(stage_dir_win, vo_name + "_face.bmd6skl");
        df_cook_model_req_t sreq{};
        sreq.kind = DF_MODEL_SKELETAL_MD6;
        sreq.input_path = gltf_win.c_str();
        sreq.output_path = stage_md6_win.c_str();
        sreq.skeleton_path = stage_skl_win.c_str();
        sreq.material_path = "materials/face_rig";
        sreq.scale = 1.0f;
        if (!df_cook_model(&sreq, diags)) {
            return false;
        }
        std::vector<uint8_t> skl_bytes;
        if (!read_file_bytes_win(stage_skl_win, skl_bytes) || skl_bytes.empty()) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "WB_LIPSYNC_SKEL_COOK_READ", stage_skl_win.c_str(), 0,
                        "Cooked facial .bmd6skl could not be read back.");
            return false;
        }
        df_md6skl_parsed_t check_skl{};
        if (!df_md6skl_parse(skl_bytes.data(), skl_bytes.size(), &check_skl, diags)) {
            return false;
        }
        df_md6skl_free(&check_skl);
        if (!write_bytes_tx(bus, mod_dir, out_skel_rel, skl_bytes.data(), skl_bytes.size(),
                            "wb_audio:bake_lipsync_vo", diags)) {
            return false;
        }
    }

    /* Step B: Cook R1 .bmd6anim against target_skel_abs and commit animations/<vo_name>.bmd6anim! */
    out_anim_rel = "animations/" + vo_name + ".bmd6anim";
    std::string stage_anim_win = join_path_win(stage_dir_win, vo_name + ".bmd6anim");
    df_cook_model_req_t areq{};
    areq.kind = DF_MODEL_ANIM_MD6;
    areq.input_path = gltf_win.c_str();
    areq.output_path = stage_anim_win.c_str();
    areq.skeleton_path = target_skel_abs.c_str();
    areq.scale = 1.0f;
    if (!df_cook_model(&areq, diags)) {
        return false;
    }

    std::vector<uint8_t> anim_bytes;
    if (!read_file_bytes_win(stage_anim_win, anim_bytes) || anim_bytes.empty()) {
        return false;
    }
    if (!df_md6anim_inspect(anim_bytes.data(), anim_bytes.size(), &out_anim_info, diags)) {
        return false;
    }
    if (!write_bytes_tx(bus, mod_dir, out_anim_rel, anim_bytes.data(), anim_bytes.size(),
                        "wb_audio:bake_lipsync_vo", diags)) {
        return false;
    }
    return true;
}

} /* namespace */

/* -------------------------------------------------------------------------
 * Action 4: audio / bake_lipsync_vo
 * ------------------------------------------------------------------------- */

int action_audio_bake_lipsync_vo(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                 const JVal &params, char **out_json, df_diag_list_t *diags)
{
    (void)core;
    std::string salt;
    if (!ensure_mod_workspace_and_salt(mod_dir, salt, diags)) return 0;

    std::string in_path = params.str("input_path", params.str("voice_path", "").c_str());
    std::string transcript = params.str("transcript", "");
    std::string skel_param = params.str("skeleton_path", "");

    std::string raw_name = params.str("name", params.str("vo_name", "").c_str());
    if (raw_name.empty() && !in_path.empty()) {
        size_t sl = in_path.find_last_of("/\\");
        raw_name = (sl == std::string::npos) ? in_path : in_path.substr(sl + 1);
        size_t dot = raw_name.find_last_of('.');
        if (dot != std::string::npos) raw_name.resize(dot);
    }
    std::string vo_name = sanitize_ident(raw_name, "vo_line");

    df_audio_pcm_t pcm{};
    if (!in_path.empty()) {
        std::string full = resolve_input_path(mod_dir, in_path);
        if (!df_audio_decode_file(full.c_str(), &pcm, diags)) {
            return 0;
        }
    } else if (params.boolean("synthesize_demo_vo", false) || params.boolean("allow_synth", false)) {
        if (!synthesize_demo_speech_pcm(pcm)) return 0;
    } else {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WB_LIPSYNC_MISSING_AUDIO", "", 0,
                    "bake_lipsync_vo requires 'input_path' (.wav, .ogg, or .flac).");
        return 0;
    }

    double silence_floor_db = params.num("silence_floor_db", -40.0);
    std::vector<FrameViseme> env;
    extract_30fps_lipsync_envelope(pcm, transcript, silence_floor_db, env);

    /* Normalize VO audio WITHOUT trimming leading/trailing silence so .wem timing stays
     * frame-accurate 1:1 with the 30 fps .bmd6anim!
     */
    DspNormOpts dsp_opts;
    dsp_opts.trim_silence = params.boolean("trim_silence", false);
    dsp_opts.normalize = params.boolean("normalize", true);
    dsp_opts.rms_mode = false;
    dsp_opts.target_db = -1.0;
    dsp_opts.target_sample_rate = 48000;
    dsp_opts.force_mono = true;

    std::vector<int16_t> norm_vo;
    DspNormMetrics vo_metrics;
    bool dsp_ok = dsp_process_pcm(pcm, dsp_opts, norm_vo, vo_metrics);
    df_audio_pcm_free(&pcm);
    if (!dsp_ok) return 0;

    /* 1. Cook facial .bmd6skl (if auto) + R1 .bmd6anim */
    std::string skel_rel, anim_rel;
    df_md6anim_info_t anim_info{};
    if (!cook_lipsync_rig_and_anim(bus, mod_dir, vo_name, skel_param, env,
                                   skel_rel, anim_rel, anim_info, diags)) {
        return 0;
    }

    /* 2. Cook matching VO .wav + .wem + Wwise v113 .bnk + sound .decl */
    std::string vo_stem = vo_name + "_vo";
    std::string bank_stem = sanitize_bank_stem(vo_stem, "vo_bank");
    std::string wav_rel = ".studio/sources/audio/" + vo_stem + ".wav";
    std::string wem_rel = ".studio/local/audio/" + vo_stem + ".wem";

    std::vector<uint8_t> wav_bytes;
    serialize_wav_pcm16(norm_vo.data(), vo_metrics.out_frames,
                        vo_metrics.out_sample_rate, vo_metrics.out_channels,
                        false, 0, 0, wav_bytes);
    if (!write_bytes_tx(bus, mod_dir, wav_rel, wav_bytes.data(), wav_bytes.size(),
                        "wb_audio:bake_lipsync_vo", diags)) {
        return 0;
    }

    df_audio_pcm_t vo_out_pcm{};
    vo_out_pcm.samples = norm_vo.data();
    vo_out_pcm.frame_count = vo_metrics.out_frames;
    vo_out_pcm.sample_rate = vo_metrics.out_sample_rate;
    vo_out_pcm.channels = vo_metrics.out_channels;

    df_cook_wem_ext_req_t wreq{};
    wreq.use_pcm16 = 0;
    wreq.force_mono = 1;
    wreq.loop_enabled = 0;
    uint8_t *wem_bytes = nullptr;
    size_t wem_len = 0;
    if (!df_cook_wem_from_pcm(&vo_out_pcm, &wreq, &wem_bytes, &wem_len, diags)) {
        return 0;
    }
    bool wem_ok = write_bytes_tx(bus, mod_dir, wem_rel, wem_bytes, wem_len,
                                 "wb_audio:bake_lipsync_vo", diags);
    std::free(wem_bytes);
    if (!wem_ok) return 0;

    V113EventGroupSpec gspec;
    gspec.play_event_name = "play_" + vo_stem;
    gspec.volume_db = 0.0f;
    gspec.attenuation_max_dist = (float)params.num("attenuation_max_dist", 35.0);
    gspec.wem_abs_paths.push_back(join_path_win(mod_dir, wem_rel));

    std::vector<uint8_t> bnk_bytes;
    df_bnk_info_t bnk_info{};
    if (!compile_v113_soundbank_ex(bank_stem, { gspec }, "", bnk_bytes, &bnk_info, diags)) {
        return 0;
    }
    std::string bnk_rel = "sounds/" + bank_stem + ".bnk";
    if (!write_bytes_tx(bus, mod_dir, bnk_rel, bnk_bytes.data(), bnk_bytes.size(),
                        "wb_audio:bake_lipsync_vo", diags)) {
        return 0;
    }

    std::string sdecl_rel = "sounds/" + vo_stem + ".decl";
    std::string sdecl_txt = format_sound_decl_text(bank_stem, gspec.play_event_name, 0.0f, 2.0f, gspec.attenuation_max_dist);
    if (!write_cooked_cst_tx(bus, mod_dir, sdecl_rel, sdecl_txt,
                             "wb_audio:bake_lipsync_vo", nullptr, diags)) {
        return 0;
    }

    /* 3. Compute clamped R-004 frame events (0 <= frame < num_frames - 1) & persist .lipsync.json */
    int num_f = (int)anim_info.num_frames;
    int first_voiced_f = 0;
    for (const auto &fv : env) {
        if (fv.voiced) { first_voiced_f = (int)fv.frame; break; }
    }
    int clamped_vo_frame = df_md6_clamp_event_frame(first_voiced_f, num_f);

    std::string recipe_rel = ".studio/recipes/audio/" + vo_name + ".lipsync.json";
    {
        JOut rj;
        rj.begin_obj();
        rj.kv_int("schema", 1);
        rj.kv_str("name", vo_name);
        rj.kv_str("transcript", transcript);
        rj.kv_str("skeleton_rel", skel_rel);
        rj.kv_str("anim_rel", anim_rel);
        rj.kv_str("bnk_rel", bnk_rel);
        rj.kv_str("sound_decl_rel", sdecl_rel);
        rj.kv_str("play_event", gspec.play_event_name);
        rj.kv_int("num_frames", num_f);
        rj.kv_int("fps", anim_info.frame_rate);
        rj.kv_int("vo_trigger_frame", clamped_vo_frame);
        rj.key("envelope");
        rj.begin_arr();
        for (const auto &fv : env) {
            rj.begin_obj();
            rj.kv_int("frame", fv.frame);
            rj.kv_num("t", fv.time_s);
            rj.kv_bool("voiced", fv.voiced);
            rj.kv_cstr("viseme", viseme_label(fv.kind));
            rj.kv_num("jaw_open", fv.jaw_open);
            rj.kv_num("lip_wide", fv.lip_wide);
            rj.kv_num("lip_funnel", fv.lip_funnel);
            rj.kv_num("brow_accent", fv.brow_accent);
            rj.end_obj();
        }
        rj.end_arr();
        rj.end_obj();

        std::string pretty = "{\n  \"schema\": 1,\n  \"payload\": " + rj.str() + "\n}\n";
        if (!write_cooked_cst_tx(bus, mod_dir, recipe_rel, pretty,
                                 "wb_audio:bake_lipsync_vo", nullptr, diags)) {
            return 0;
        }
    }

    float max_jaw = 0.0f;
    int voiced_count = 0;
    int silent_count = 0;
    for (const auto &fv : env) {
        if (fv.jaw_open > max_jaw) max_jaw = fv.jaw_open;
        if (fv.voiced) voiced_count++;
        else silent_count++;
    }

    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.kv_str("name", vo_name);
    j.kv_str("transcript", transcript);
    j.kv_str("skeleton_rel", skel_rel);
    j.kv_str("anim_rel", anim_rel);
    j.kv_str("bnk_rel", bnk_rel);
    j.kv_str("sound_decl_rel", sdecl_rel);
    j.kv_str("recipe_rel", recipe_rel);
    j.kv_str("play_event", gspec.play_event_name);
    j.kv_int("num_frames", num_f);
    j.kv_int("fps", anim_info.frame_rate);
    j.kv_int("vo_trigger_frame", clamped_vo_frame);
    j.kv_int("voiced_frames", voiced_count);
    j.kv_int("silent_frames", silent_count);
    j.kv_num("max_jaw_open", max_jaw);
    j.key("envelope");
    j.begin_arr();
    for (const auto &fv : env) {
        j.begin_obj();
        j.kv_int("frame", fv.frame);
        j.kv_bool("voiced", fv.voiced);
        j.kv_cstr("viseme", viseme_label(fv.kind));
        j.kv_num("jaw_open", fv.jaw_open);
        j.kv_num("lip_wide", fv.lip_wide);
        j.kv_num("lip_funnel", fv.lip_funnel);
        j.kv_num("brow_accent", fv.brow_accent);
        j.end_obj();
    }
    j.end_arr();
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

} /* namespace wbaud */
