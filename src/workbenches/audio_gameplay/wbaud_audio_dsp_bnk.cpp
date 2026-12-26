/* wbaud_audio_dsp_bnk.cpp -- Zero-Wwise Audio DSP (silence trim, peak/RMS loudness
 * normalizer, 48 kHz resampler), topological v113 HIRC .bnk recipe compiler, and
 * co-op-safe Dynamic Combat Music State Machine cooker.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbaud_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace wbaud {

namespace {

static constexpr double kPi = 3.14159265358979323846;

static inline void put_u16le(std::vector<uint8_t> &b, uint16_t v)
{
    b.push_back((uint8_t)(v & 0xFFu));
    b.push_back((uint8_t)((v >> 8) & 0xFFu));
}

static inline void put_i16le(std::vector<uint8_t> &b, int16_t v)
{
    put_u16le(b, (uint16_t)v);
}

static inline void put_u32le(std::vector<uint8_t> &b, uint32_t v)
{
    b.push_back((uint8_t)(v & 0xFFu));
    b.push_back((uint8_t)((v >> 8) & 0xFFu));
    b.push_back((uint8_t)((v >> 16) & 0xFFu));
    b.push_back((uint8_t)((v >> 24) & 0xFFu));
}

static inline void put_f32le(std::vector<uint8_t> &b, float f)
{
    uint32_t u = 0;
    std::memcpy(&u, &f, 4);
    put_u32le(b, u);
}

static inline void put_tag(std::vector<uint8_t> &b, const char tag[4])
{
    b.insert(b.end(), (const uint8_t *)tag, (const uint8_t *)tag + 4);
}

static double lin_to_db(double lin)
{
    if (lin <= 1e-6) return -120.0;
    return 20.0 * std::log10(lin);
}

static void measure_pcm_levels(const int16_t *samples, size_t frames, uint16_t channels,
                               double &out_peak_lin, double &out_rms_lin)
{
    out_peak_lin = 0.0;
    out_rms_lin = 0.0;
    if (!samples || frames == 0 || channels == 0) return;
    double sum_sq = 0.0;
    size_t total = frames * (size_t)channels;
    for (size_t i = 0; i < total; ++i) {
        double v = std::fabs((double)samples[i]) / 32768.0;
        if (v > out_peak_lin) out_peak_lin = v;
        sum_sq += v * v;
    }
    out_rms_lin = std::sqrt(sum_sq / (double)total);
}

/* Synthesize a clean musical loopable 48 kHz stem for combat music states when no source WAV is supplied. */
static void synthesize_music_stem_pcm(const std::string &state_name,
                                      double duration_s,
                                      uint32_t sample_rate,
                                      std::vector<int16_t> &out_samples)
{
    if (duration_s < 0.25) duration_s = 1.0;
    if (duration_s > 8.0) duration_s = 8.0;
    size_t frames = (size_t)std::llround(duration_s * (double)sample_rate);
    if (frames < 4800) frames = 4800;
    out_samples.resize(frames * 2);

    std::string st = to_lower_ascii(state_name);
    double f_base = 110.0; /* A2 ambient */
    double f_fifth = 165.0;
    double pulse_hz = 1.0;
    double drive = 0.35;
    if (st.find("suspense") != std::string::npos) {
        f_base = 123.47; /* B2 */
        f_fifth = 174.61; /* tritone tension */
        pulse_hz = 2.0;
        drive = 0.45;
    } else if (st.find("boss") != std::string::npos) {
        f_base = 73.42;  /* D2 heavy */
        f_fifth = 110.0;
        pulse_hz = 6.0;
        drive = 0.72;
    } else if (st.find("combat") != std::string::npos) {
        f_base = 82.41;  /* E2 riff */
        f_fifth = 123.47;
        pulse_hz = 4.0;
        drive = 0.65;
    }

    /* Snap frequencies to exact integer cycles over `frames` for click-free seamless looping! */
    double dur = (double)frames / (double)sample_rate;
    double c1 = std::max(1.0, std::round(f_base * dur)) / dur;
    double c2 = std::max(1.0, std::round(f_fifth * dur)) / dur;
    double cp = std::max(1.0, std::round(pulse_hz * dur)) / dur;

    for (size_t f = 0; f < frames; ++f) {
        double t = (double)f / (double)sample_rate;
        double env = 0.65 + 0.35 * std::sin(2.0 * kPi * cp * t);
        double sig_l = std::sin(2.0 * kPi * c1 * t) * 0.55
                     + std::sin(2.0 * kPi * (c1 * 2.0) * t) * 0.22
                     + std::sin(2.0 * kPi * c2 * t + 0.25) * 0.23;
        double sig_r = std::sin(2.0 * kPi * c1 * t) * 0.55
                     + std::sin(2.0 * kPi * (c1 * 2.0) * t - 0.20) * 0.22
                     + std::sin(2.0 * kPi * c2 * t - 0.25) * 0.23;
        sig_l = std::tanh(sig_l * (1.0 + drive)) * env * 0.70;
        sig_r = std::tanh(sig_r * (1.0 + drive)) * env * 0.70;
        int li = (int)std::llround(sig_l * 32767.0);
        int ri = (int)std::llround(sig_r * 32767.0);
        out_samples[f * 2 + 0] = (int16_t)std::clamp(li, -32767, 32767);
        out_samples[f * 2 + 1] = (int16_t)std::clamp(ri, -32767, 32767);
    }
}

static bool load_or_synth_pcm(const std::string &mod_dir,
                              const std::string &input_path_param,
                              bool allow_synth,
                              double synth_freq_hz,
                              df_audio_pcm_t &out_pcm,
                              df_diag_list_t *diags)
{
    std::memset(&out_pcm, 0, sizeof(out_pcm));
    if (!input_path_param.empty()) {
        std::string full = resolve_input_path(mod_dir, input_path_param);
        if (ends_with_ci(full, ".wem")) {
            std::vector<uint8_t> wbytes;
            if (!read_file_bytes_win(full, wbytes)) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "WB_AUDIO_INPUT_NOT_FOUND", full.c_str(), 0,
                            "Could not read input .wem audio file.");
                return false;
            }
            return df_decode_wem_bytes(wbytes.data(), wbytes.size(), &out_pcm, diags) != 0;
        }
        if (!df_audio_decode_file(full.c_str(), &out_pcm, diags)) {
            return false;
        }
        return true;
    }

    if (!allow_synth) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WB_AUDIO_MISSING_INPUT", "", 0,
                    "Audio action requires an input_path (.wav, .ogg, .flac, or .wem).");
        return false;
    }

    uint32_t sr = 48000;
    size_t frames = 24000; /* 0.5 s */
    int16_t *buf = (int16_t *)std::malloc(frames * sizeof(int16_t));
    if (!buf) return false;
    double hz = (synth_freq_hz > 20.0 && synth_freq_hz < 16000.0) ? synth_freq_hz : 440.0;
    for (size_t i = 0; i < frames; ++i) {
        double t = (double)i / (double)sr;
        double env = (i < 960) ? ((double)i / 960.0)
                   : (i + 2400 > frames) ? ((double)(frames - i) / 2400.0) : 1.0;
        double s = std::sin(2.0 * kPi * hz * t) * 0.45 * env;
        buf[i] = (int16_t)std::clamp((int)std::llround(s * 32767.0), -32767, 32767);
    }
    out_pcm.samples = buf;
    out_pcm.frame_count = frames;
    out_pcm.sample_rate = sr;
    out_pcm.channels = 1;
    return true;
}

} /* namespace */

/* -------------------------------------------------------------------------
 * PCM DSP Pipeline: Silence Trim + 48 kHz Resample + Peak/RMS Normalization
 * ------------------------------------------------------------------------- */

bool dsp_process_pcm(const df_audio_pcm_t &in_pcm, const DspNormOpts &opts,
                     std::vector<int16_t> &out_samples, DspNormMetrics &out_metrics)
{
    out_samples.clear();
    out_metrics = DspNormMetrics{};
    if (!in_pcm.samples || in_pcm.frame_count == 0 || in_pcm.channels == 0 || in_pcm.sample_rate == 0) {
        return false;
    }

    const uint16_t in_ch = in_pcm.channels;
    const size_t in_n = in_pcm.frame_count;
    out_metrics.in_sample_rate = in_pcm.sample_rate;
    out_metrics.in_channels = in_ch;
    out_metrics.in_frames = in_n;

    double before_peak = 0.0, before_rms = 0.0;
    measure_pcm_levels(in_pcm.samples, in_n, in_ch, before_peak, before_rms);
    out_metrics.before_peak_db = lin_to_db(before_peak);
    out_metrics.before_rms_db = lin_to_db(before_rms);

    /* 1. Leading & trailing silence trim below opts.silence_threshold_db */
    size_t start_f = 0;
    size_t end_f = in_n - 1;
    if (opts.trim_silence && in_n > 64) {
        double thr_db = std::clamp(opts.silence_threshold_db, -110.0, -3.0);
        double thr_amp = std::pow(10.0, thr_db / 20.0) * 32768.0;
        size_t first_act = in_n;
        size_t last_act = 0;
        for (size_t f = 0; f < in_n; ++f) {
            int max_c = 0;
            for (uint16_t c = 0; c < in_ch; ++c) {
                int a = std::abs((int)in_pcm.samples[f * in_ch + c]);
                if (a > max_c) max_c = a;
            }
            if ((double)max_c >= thr_amp) {
                if (first_act == in_n) first_act = f;
                last_act = f;
            }
        }
        if (first_act < in_n && first_act <= last_act) {
            /* Keep a tiny 1 ms pre/post guard so consonant transients are preserved cleanly. */
            size_t guard = (size_t)(in_pcm.sample_rate / 1000u);
            start_f = (first_act > guard) ? (first_act - guard) : 0;
            end_f = std::min(in_n - 1, last_act + guard);
        } else {
            /* All-silent clip: retain 64 frames minimum so Wwise IMA block align stays valid. */
            start_f = 0;
            end_f = std::min(in_n - 1, (size_t)63);
        }
    }

    if (end_f < start_f) end_f = start_f;
    size_t trimmed_n = end_f - start_f + 1;
    if (trimmed_n < 64 && in_n >= 64) {
        size_t need = 64 - trimmed_n;
        size_t add_r = std::min(need, (in_n - 1) - end_f);
        end_f += add_r;
        need -= add_r;
        if (need > 0) start_f = (start_f > need) ? (start_f - need) : 0;
        trimmed_n = end_f - start_f + 1;
    }

    out_metrics.trimmed_lead_frames = start_f;
    out_metrics.trimmed_tail_frames = (in_n - 1) - end_f;

    /* 2. Channel conversion (mono downmix or preserve 1..2 stereo) into float buffer */
    uint16_t out_ch = opts.force_mono ? 1u : (in_ch >= 2u ? 2u : 1u);
    std::vector<float> mid(trimmed_n * (size_t)out_ch);
    for (size_t f = 0; f < trimmed_n; ++f) {
        const int16_t *row = in_pcm.samples + (start_f + f) * in_ch;
        if (out_ch == 1u) {
            float sum = 0.0f;
            for (uint16_t c = 0; c < in_ch; ++c) sum += (float)row[c] / 32768.0f;
            mid[f] = sum / (float)in_ch;
        } else {
            mid[f * 2 + 0] = (float)row[0] / 32768.0f;
            mid[f * 2 + 1] = (float)row[in_ch > 1 ? 1 : 0] / 32768.0f;
        }
    }

    /* Micro-fade 1.5 ms at trimmed boundaries to prevent DC/step click */
    size_t fade_len = std::min<size_t>((size_t)(in_pcm.sample_rate * 15u / 10000u), trimmed_n / 4u);
    if (fade_len > 1) {
        if (out_metrics.trimmed_lead_frames > 0) {
            for (size_t f = 0; f < fade_len; ++f) {
                float w = (float)f / (float)fade_len;
                for (uint16_t c = 0; c < out_ch; ++c) mid[f * out_ch + c] *= w;
            }
        }
        if (out_metrics.trimmed_tail_frames > 0) {
            for (size_t f = 0; f < fade_len; ++f) {
                float w = (float)f / (float)fade_len;
                size_t idx = trimmed_n - 1 - f;
                for (uint16_t c = 0; c < out_ch; ++c) mid[idx * out_ch + c] *= w;
            }
        }
    }

    /* 3. Resample to target_sample_rate (default 48000 Hz) */
    uint32_t out_sr = (opts.target_sample_rate >= 8000u && opts.target_sample_rate <= 96000u)
                    ? opts.target_sample_rate : 48000u;
    std::vector<float> resampled;
    size_t out_n = trimmed_n;
    if (out_sr == in_pcm.sample_rate) {
        resampled = std::move(mid);
    } else {
        double ratio = (double)in_pcm.sample_rate / (double)out_sr;
        out_n = std::max<size_t>(64u, (size_t)std::llround((double)trimmed_n / ratio));
        resampled.resize(out_n * (size_t)out_ch);
        for (size_t f = 0; f < out_n; ++f) {
            double src_pos = (double)f * ratio;
            if (src_pos >= (double)(trimmed_n - 1)) src_pos = (double)(trimmed_n - 1);
            size_t i1 = (size_t)src_pos;
            double frac = src_pos - (double)i1;
            size_t i0 = (i1 > 0) ? (i1 - 1) : 0;
            size_t i2 = std::min(trimmed_n - 1, i1 + 1);
            size_t i3 = std::min(trimmed_n - 1, i1 + 2);
            float t = (float)frac;
            float t2 = t * t;
            float t3 = t2 * t;
            for (uint16_t c = 0; c < out_ch; ++c) {
                float p0 = mid[i0 * out_ch + c];
                float p1 = mid[i1 * out_ch + c];
                float p2 = mid[i2 * out_ch + c];
                float p3 = mid[i3 * out_ch + c];
                /* Catmull-Rom cubic interpolation */
                float val = 0.5f * ((2.0f * p1) +
                                    (-p0 + p2) * t +
                                    (2.0f * p0 - 5.0f * p1 + 4.0f * p2 - p3) * t2 +
                                    (-p0 + 3.0f * p1 - 3.0f * p2 + p3) * t3);
                resampled[f * out_ch + c] = val;
            }
        }
    }

    /* 4. Peak or RMS loudness normalization */
    if (opts.normalize) {
        double cur_peak = 0.0;
        double sum_sq = 0.0;
        for (float v : resampled) {
            double a = std::fabs((double)v);
            if (a > cur_peak) cur_peak = a;
            sum_sq += (double)v * (double)v;
        }
        double cur_rms = resampled.empty() ? 0.0 : std::sqrt(sum_sq / (double)resampled.size());
        double tgt_db = std::clamp(opts.target_db, -60.0, 0.0);
        double tgt_lin = std::pow(10.0, tgt_db / 20.0);
        double ref = opts.rms_mode ? cur_rms : cur_peak;
        if (ref > 1e-6) {
            double gain = tgt_lin / ref;
            if (gain > 100.0) gain = 100.0;
            for (float &v : resampled) {
                double s = (double)v * gain;
                if (opts.rms_mode && std::fabs(s) > 0.92) {
                    /* Smooth soft-knee ceiling at -0.15 dBFS for RMS mode */
                    double sign = (s >= 0.0) ? 1.0 : -1.0;
                    double over = std::fabs(s) - 0.92;
                    s = sign * (0.92 + 0.065 * std::tanh(over / 0.065));
                }
                v = (float)std::clamp(s, -0.999969, 0.999969);
            }
        }
    }

    out_samples.resize(out_n * (size_t)out_ch);
    for (size_t i = 0; i < resampled.size(); ++i) {
        int q = (int)std::llround((double)resampled[i] * 32767.0);
        out_samples[i] = (int16_t)std::clamp(q, -32767, 32767);
    }

    double after_peak = 0.0, after_rms = 0.0;
    measure_pcm_levels(out_samples.data(), out_n, out_ch, after_peak, after_rms);
    out_metrics.out_sample_rate = out_sr;
    out_metrics.out_channels = out_ch;
    out_metrics.out_frames = out_n;
    out_metrics.after_peak_db = lin_to_db(after_peak);
    out_metrics.after_rms_db = lin_to_db(after_rms);
    return true;
}

void serialize_wav_pcm16(const int16_t *samples, size_t frame_count,
                         uint32_t sample_rate, uint16_t channels,
                         bool has_loop, uint32_t loop_start, uint32_t loop_end,
                         std::vector<uint8_t> &out_wav)
{
    uint32_t data_bytes = (uint32_t)(frame_count * (size_t)channels * 2u);
    uint32_t smpl_total = has_loop ? (8u + 60u) : 0u;
    uint32_t riff_size = 4u + (8u + 16u) + (8u + data_bytes) + smpl_total;

    out_wav.clear();
    out_wav.reserve(8u + riff_size);
    put_tag(out_wav, "RIFF");
    put_u32le(out_wav, riff_size);
    put_tag(out_wav, "WAVE");

    put_tag(out_wav, "fmt ");
    put_u32le(out_wav, 16u);
    put_u16le(out_wav, 1u); /* WAVE_FORMAT_PCM */
    put_u16le(out_wav, channels);
    put_u32le(out_wav, sample_rate);
    put_u32le(out_wav, sample_rate * (uint32_t)channels * 2u);
    put_u16le(out_wav, (uint16_t)(channels * 2u));
    put_u16le(out_wav, 16u);

    put_tag(out_wav, "data");
    put_u32le(out_wav, data_bytes);
    for (size_t i = 0; i < frame_count * (size_t)channels; ++i) {
        put_i16le(out_wav, samples ? samples[i] : 0);
    }

    if (has_loop && frame_count > 1) {
        uint32_t ls = std::min<uint32_t>(loop_start, (uint32_t)(frame_count - 1));
        uint32_t le = (loop_end > ls && loop_end < frame_count)
                    ? loop_end : (uint32_t)(frame_count - 1);
        put_tag(out_wav, "smpl");
        put_u32le(out_wav, 60u);
        put_u32le(out_wav, 0u); /* manufacturer */
        put_u32le(out_wav, 0u); /* product */
        put_u32le(out_wav, sample_rate ? (uint32_t)(1000000000ull / sample_rate) : 20833u);
        put_u32le(out_wav, 60u); /* MIDI unity note */
        put_u32le(out_wav, 0u);
        put_u32le(out_wav, 0u);
        put_u32le(out_wav, 0u);
        put_u32le(out_wav, 1u);  /* num sample loops = 1 */
        put_u32le(out_wav, 0u);  /* sampler data */
        put_u32le(out_wav, 0u);  /* cue point id */
        put_u32le(out_wav, 0u);  /* loop type forward */
        put_u32le(out_wav, ls);
        put_u32le(out_wav, le);
        put_u32le(out_wav, 0u);  /* fraction */
        put_u32le(out_wav, 0u);  /* infinite play count */
    }
}

/* -------------------------------------------------------------------------
 * Topological Wwise v113 SoundBank Builder (Play + Stop + Random/Sequence)
 * ------------------------------------------------------------------------- */

namespace {

struct MediaBlob {
    uint32_t id = 0;
    uint32_t aligned_offset = 0;
    uint32_t codec_plugin_id = 0x00020001u;
    std::vector<uint8_t> bytes;
};

static uint32_t derive_v113_id(uint32_t bank_id, const char *role, const std::string &name, size_t idx)
{
    char key[512];
    std::snprintf(key, sizeof(key), "__df_wb113_%08x_%s_%s_%zu", bank_id, role, name.c_str(), idx);
    uint32_t h = df_audio_fnv1_32(key);
    return h ? h : 1u;
}

static void write_hirc_rec(std::vector<uint8_t> &hirc, uint8_t type, const std::vector<uint8_t> &body)
{
    hirc.push_back(type);
    put_u32le(hirc, (uint32_t)body.size());
    hirc.insert(hirc.end(), body.begin(), body.end());
}

static void write_v113_node_base_vec(std::vector<uint8_t> &b, uint32_t output_bus_id, uint32_t parent_id,
                                     bool has_gain, float gain_db, uint32_t attenuation_id)
{
    b.push_back(0u); /* override_parent_fx = 0 */
    b.push_back(0u); /* num_fx = 0 */
    b.push_back(0u); /* override_attachment = 0 */
    put_u32le(b, output_bus_id);
    put_u32le(b, parent_id);
    b.push_back(0u); /* priority_bits = 0 */
    if (has_gain && std::fabs(gain_db) > 1e-5f) {
        b.push_back(1u);
        b.push_back(0u); /* AkPropID_Volume = 0 */
        put_f32le(b, gain_db);
    } else {
        b.push_back(0u);
    }
    b.push_back(0u); /* ranged_count = 0 */
    if (attenuation_id != 0u) {
        b.push_back(0xD9u);
        b.push_back(0x01u);
        put_u32le(b, attenuation_id);
    } else {
        b.push_back(0xC0u);
    }
    b.push_back(0u); /* aux_bits = 0 */
    for (int i = 0; i < 6; ++i) b.push_back(0u); /* AdvSettingsParams */
    put_u32le(b, 0u); /* state_groups = 0 */
    put_u16le(b, 0u); /* rtpcs = 0 */
}

static void emit_attenuation_rec(std::vector<uint8_t> &hirc, uint32_t att_id, float max_dist)
{
    std::vector<uint8_t> body;
    put_u32le(body, att_id);
    body.push_back(0u);
    body.push_back(0u); body.push_back(0u); body.push_back(0u);
    body.push_back(255u); body.push_back(255u); body.push_back(255u); body.push_back(255u);
    body.push_back(1u);
    body.push_back(2u);
    put_u16le(body, 2u);
    put_f32le(body, 0.0f);     put_f32le(body, 0.0f);    put_u32le(body, 5u);
    put_f32le(body, max_dist); put_f32le(body, -200.0f); put_u32le(body, 4u);
    put_u16le(body, 0u);
    write_hirc_rec(hirc, (uint8_t)DF_HIRC_ATTENUATION, body);
}

static void emit_sound_rec(std::vector<uint8_t> &hirc, uint32_t sound_id, uint32_t plugin_id,
                           uint32_t media_id, uint32_t media_size, uint32_t parent_id,
                           float volume_db, uint32_t att_id)
{
    std::vector<uint8_t> body;
    put_u32le(body, sound_id);
    put_u32le(body, plugin_id);
    body.push_back(0u); /* embedded DIDX */
    put_u32le(body, media_id);
    put_u32le(body, media_size);
    body.push_back(0u);
    write_v113_node_base_vec(body, 0u, parent_id, true, volume_db, att_id);
    write_hirc_rec(hirc, (uint8_t)DF_HIRC_SOUND, body);
}

static void emit_ranseq_rec(std::vector<uint8_t> &hirc, uint32_t ranseq_id, uint32_t parent_mixer_id,
                            bool sequence_mode, const std::vector<uint32_t> &children)
{
    std::vector<uint8_t> body;
    put_u32le(body, ranseq_id);
    write_v113_node_base_vec(body, 0u, parent_mixer_id, false, 0.0f, 0u);
    put_i16le(body, 1);
    put_i16le(body, 0);
    put_i16le(body, 0);
    put_f32le(body, 0.0f);
    put_f32le(body, 0.0f);
    put_f32le(body, 0.0f);
    put_u16le(body, (uint16_t)(children.size() > 1 ? 1 : 0));
    body.push_back(0u); /* transition_mode */
    body.push_back(0u); /* random_mode */
    body.push_back(sequence_mode ? 1u : 0u); /* 0 = Random, 1 = Sequence */
    body.push_back(0x12u);
    put_u32le(body, (uint32_t)children.size());
    for (uint32_t cid : children) put_u32le(body, cid);
    put_u16le(body, (uint16_t)children.size());
    for (uint32_t cid : children) {
        put_u32le(body, cid);
        put_u32le(body, 50000u);
    }
    write_hirc_rec(hirc, (uint8_t)DF_HIRC_RANSEQ_CNTR, body);
}

static void emit_actor_mixer_rec(std::vector<uint8_t> &hirc, uint32_t mixer_id,
                                 const std::vector<uint32_t> &children)
{
    std::vector<uint8_t> body;
    put_u32le(body, mixer_id);
    write_v113_node_base_vec(body, DF_WWISE_BUS_WORLD_SFX, 0u, false, 0.0f, 0u);
    put_u32le(body, (uint32_t)children.size());
    for (uint32_t cid : children) put_u32le(body, cid);
    write_hirc_rec(hirc, (uint8_t)DF_HIRC_ACTOR_MIXER, body);
}

static void emit_play_action_rec(std::vector<uint8_t> &hirc, uint32_t action_id,
                                 uint32_t target_ranseq_id, uint32_t bank_id)
{
    std::vector<uint8_t> body;
    put_u32le(body, action_id);
    put_u16le(body, 0x0403u); /* Play (Game Object) */
    put_u32le(body, target_ranseq_id);
    body.push_back(0u);
    body.push_back(0u);
    body.push_back(0u);
    body.push_back(4u); /* Linear fade */
    put_u32le(body, bank_id);
    write_hirc_rec(hirc, (uint8_t)DF_HIRC_ACTION, body);
}

static void emit_stop_action_rec(std::vector<uint8_t> &hirc, uint32_t action_id, uint32_t target_ranseq_id)
{
    std::vector<uint8_t> body;
    put_u32le(body, action_id);
    put_u16le(body, 0x0103u); /* Stop_E_O (target node on Game Object) */
    put_u32le(body, target_ranseq_id);
    body.push_back(0u); /* is_bus = 0 */
    body.push_back(0u); /* prop_count = 0 */
    body.push_back(0u); /* ranged_prop_count = 0 */
    body.push_back(4u); /* fade_curve = Linear */
    body.push_back(0u); /* stop flags */
    put_u32le(body, 0u);/* exception list count = 0 */
    write_hirc_rec(hirc, (uint8_t)DF_HIRC_ACTION, body);
}

static void emit_event_rec(std::vector<uint8_t> &hirc, uint32_t event_id,
                           const std::vector<uint32_t> &action_ids)
{
    std::vector<uint8_t> body;
    put_u32le(body, event_id);
    put_u32le(body, (uint32_t)action_ids.size());
    for (uint32_t aid : action_ids) put_u32le(body, aid);
    write_hirc_rec(hirc, (uint8_t)DF_HIRC_EVENT, body);
}

} /* namespace */

bool compile_v113_soundbank_ex(const std::string &bank_name,
                               const std::vector<V113EventGroupSpec> &groups,
                               const std::string &global_stop_event_name,
                               std::vector<uint8_t> &out_bnk_bytes,
                               df_bnk_info_t *out_info,
                               df_diag_list_t *diags)
{
    out_bnk_bytes.clear();
    if (bank_name.empty() || groups.empty()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WB_AUDIO_EMPTY_BANK", "", 0,
                    "Soundbank compilation requires bank_name and at least 1 event.");
        return false;
    }

    /* Fast standard path: delegate directly to df_cook_soundbank when all containers
     * are standard Random pools without custom Stop events.
     */
    bool needs_extended = !global_stop_event_name.empty();
    for (const auto &g : groups) {
        if (g.sequence_mode || !g.stop_event_name.empty()) {
            needs_extended = true;
            break;
        }
    }

    if (!needs_extended) {
        std::vector<df_cook_bnk_event_t> flat;
        for (const auto &g : groups) {
            for (size_t k = 0; k < g.wem_abs_paths.size(); ++k) {
                df_cook_bnk_event_t ev{};
                ev.event_name = g.play_event_name.c_str();
                ev.wem_path = g.wem_abs_paths[k].c_str();
                ev.wem_short_id = (k < g.wem_short_ids.size()) ? g.wem_short_ids[k] : 0u;
                ev.volume_db = g.volume_db;
                ev.attenuation_max_dist = g.attenuation_max_dist;
                flat.push_back(ev);
            }
        }
        char tmp_dir[MAX_PATH] = {0};
        GetTempPathA(MAX_PATH, tmp_dir);
        char tmp_bnk[MAX_PATH + 64];
        std::snprintf(tmp_bnk, sizeof(tmp_bnk), "%sdf_wb_%s_%lu.bnk",
                      tmp_dir, bank_name.c_str(), (unsigned long)GetCurrentProcessId());

        df_cook_bnk_req_t req{};
        req.bank_name = bank_name.c_str();
        req.out_bnk_path = tmp_bnk;
        req.events = flat.data();
        req.event_count = flat.size();
        req.embed_media_didx = 1;

        int ok = df_cook_soundbank(&req, diags);
        if (!ok) {
            DeleteFileA(tmp_bnk);
            return false;
        }
        bool rd_ok = read_file_bytes_win(tmp_bnk, out_bnk_bytes);
        DeleteFileA(tmp_bnk);
        if (!rd_ok) return false;
        df_bnk_info_t info{};
        if (!df_inspect_soundbank_bytes(out_bnk_bytes.data(), out_bnk_bytes.size(), &info, diags)) {
            return false;
        }
        if (out_info) *out_info = info;
        return true;
    }

    /* Extended v113 path: Sequence containers + Play & Stop CAkActions in strict post-order HIRC. */
    const uint32_t bank_id = df_audio_fnv1_32(bank_name.c_str());

    struct BuiltSound {
        uint32_t sound_id = 0;
        uint32_t media_id = 0;
        uint32_t media_sz = 0;
        uint32_t plugin_id = 0;
        uint32_t att_id = 0;
        float volume_db = 0.0f;
        float att_max_dist = 0.0f;
        size_t group_idx = 0;
    };

    std::vector<MediaBlob> media;
    std::vector<BuiltSound> sounds;
    std::vector<uint32_t> group_ranseq_ids(groups.size(), 0u);
    std::vector<std::vector<uint32_t>> group_sound_ids(groups.size());

    size_t flat_idx = 0;
    for (size_t gi = 0; gi < groups.size(); ++gi) {
        const auto &g = groups[gi];
        group_ranseq_ids[gi] = derive_v113_id(bank_id, "ranseq", g.play_event_name, gi);
        for (size_t k = 0; k < g.wem_abs_paths.size(); ++k, ++flat_idx) {
            std::vector<uint8_t> wbytes;
            if (!read_file_bytes_win(g.wem_abs_paths[k], wbytes) || wbytes.empty()) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_WEM_READ_FAILED",
                            g.wem_abs_paths[k].c_str(), 0, "Failed to read .wem stream for soundbank.");
                return false;
            }
            df_wem_info_t winfo{};
            if (!df_inspect_wem_bytes(wbytes.data(), wbytes.size(), &winfo, diags)) {
                return false;
            }
            uint32_t mid = (k < g.wem_short_ids.size() && g.wem_short_ids[k] != 0u)
                         ? g.wem_short_ids[k]
                         : derive_v113_id(bank_id, "wem", g.play_event_name, flat_idx);
            uint32_t plugin = (winfo.format_tag == DF_WEM_FMT_WWISE_IMA) ? 0x00020001u : 0x00010001u;

            bool dup = false;
            for (const auto &m : media) {
                if (m.id == mid) { dup = true; break; }
            }
            if (!dup) {
                MediaBlob mb;
                mb.id = mid;
                mb.codec_plugin_id = plugin;
                mb.bytes = std::move(wbytes);
                media.push_back(std::move(mb));
            }

            BuiltSound bs;
            bs.sound_id = derive_v113_id(bank_id, "snd", g.play_event_name, flat_idx);
            bs.media_id = mid;
            for (const auto &m : media) {
                if (m.id == mid) { bs.media_sz = (uint32_t)m.bytes.size(); break; }
            }
            bs.plugin_id = plugin;
            bs.volume_db = g.volume_db;
            bs.att_max_dist = g.attenuation_max_dist;
            if (g.attenuation_max_dist > 0.0f && std::isfinite(g.attenuation_max_dist)) {
                bs.att_id = derive_v113_id(bank_id, "att", g.play_event_name, flat_idx);
            }
            bs.group_idx = gi;
            sounds.push_back(bs);
            group_sound_ids[gi].push_back(bs.sound_id);
        }
    }

    std::sort(media.begin(), media.end(), [](const MediaBlob &a, const MediaBlob &b) {
        return a.id < b.id;
    });

    std::vector<uint8_t> hirc_objs;
    uint32_t hirc_count = 0;
    uint32_t mixer_id = derive_v113_id(bank_id, "actor_mixer_root", bank_name, 0);

    /* 1. CAkAttenuation */
    for (const auto &bs : sounds) {
        if (bs.att_id != 0u) {
            emit_attenuation_rec(hirc_objs, bs.att_id, bs.att_max_dist);
            hirc_count++;
        }
    }
    /* 2. CAkSound */
    for (const auto &bs : sounds) {
        emit_sound_rec(hirc_objs, bs.sound_id, bs.plugin_id, bs.media_id, bs.media_sz,
                       group_ranseq_ids[bs.group_idx], bs.volume_db, bs.att_id);
        hirc_count++;
    }
    /* 3. CAkRanSeqCntr */
    for (size_t gi = 0; gi < groups.size(); ++gi) {
        emit_ranseq_rec(hirc_objs, group_ranseq_ids[gi], mixer_id,
                        groups[gi].sequence_mode, group_sound_ids[gi]);
        hirc_count++;
    }
    /* 4. CAkActorMixer */
    emit_actor_mixer_rec(hirc_objs, mixer_id, group_ranseq_ids);
    hirc_count++;

    /* 5. CAkAction (Play 0x0403 and Stop 0x0103 targeting CAkRanSeqCntr -- NEVER CAkActorMixer) */
    std::vector<uint32_t> play_act_ids(groups.size(), 0u);
    std::vector<uint32_t> stop_act_ids(groups.size(), 0u);
    for (size_t gi = 0; gi < groups.size(); ++gi) {
        play_act_ids[gi] = derive_v113_id(bank_id, "act_play", groups[gi].play_event_name, gi);
        emit_play_action_rec(hirc_objs, play_act_ids[gi], group_ranseq_ids[gi], bank_id);
        hirc_count++;
        if (!groups[gi].stop_event_name.empty() || !global_stop_event_name.empty()) {
            stop_act_ids[gi] = derive_v113_id(bank_id, "act_stop", groups[gi].play_event_name, gi);
            emit_stop_action_rec(hirc_objs, stop_act_ids[gi], group_ranseq_ids[gi]);
            hirc_count++;
        }
    }

    /* 6. CAkEvent */
    for (size_t gi = 0; gi < groups.size(); ++gi) {
        uint32_t play_ev_id = df_audio_fnv1_32(groups[gi].play_event_name.c_str());
        emit_event_rec(hirc_objs, play_ev_id, { play_act_ids[gi] });
        hirc_count++;
        if (!groups[gi].stop_event_name.empty()) {
            uint32_t stop_ev_id = df_audio_fnv1_32(groups[gi].stop_event_name.c_str());
            emit_event_rec(hirc_objs, stop_ev_id, { stop_act_ids[gi] });
            hirc_count++;
        }
    }
    if (!global_stop_event_name.empty()) {
        uint32_t gstop_id = df_audio_fnv1_32(global_stop_event_name.c_str());
        emit_event_rec(hirc_objs, gstop_id, stop_act_ids);
        hirc_count++;
    }

    /* Assemble BKHD -> DIDX -> DATA (16-byte aligned) -> HIRC -> STID */
    size_t bkhd_pad = 0;
    if (!media.empty()) {
        size_t data_start_no_pad = 8u + 32u + 8u + 12u * media.size() + 8u;
        bkhd_pad = (16u - (data_start_no_pad & 15u)) & 15u;
    }

    put_tag(out_bnk_bytes, "BKHD");
    put_u32le(out_bnk_bytes, (uint32_t)(32u + bkhd_pad));
    put_u32le(out_bnk_bytes, DF_WWISE_BANK_VERSION_2016);
    put_u32le(out_bnk_bytes, bank_id);
    put_u32le(out_bnk_bytes, 0u);
    put_u32le(out_bnk_bytes, 0u);
    put_u32le(out_bnk_bytes, DF_WWISE_PROJECT_ID_2016);
    put_u32le(out_bnk_bytes, 0u);
    put_u32le(out_bnk_bytes, 0u);
    put_u32le(out_bnk_bytes, 0u);
    out_bnk_bytes.insert(out_bnk_bytes.end(), bkhd_pad, 0u);

    if (!media.empty()) {
        size_t cur_off = 0;
        for (auto &m : media) {
            cur_off = (cur_off + 15u) & ~15u;
            m.aligned_offset = (uint32_t)cur_off;
            cur_off += m.bytes.size();
        }
        put_tag(out_bnk_bytes, "DIDX");
        put_u32le(out_bnk_bytes, (uint32_t)(12u * media.size()));
        for (const auto &m : media) {
            put_u32le(out_bnk_bytes, m.id);
            put_u32le(out_bnk_bytes, m.aligned_offset);
            put_u32le(out_bnk_bytes, (uint32_t)m.bytes.size());
        }
        put_tag(out_bnk_bytes, "DATA");
        put_u32le(out_bnk_bytes, (uint32_t)cur_off);
        size_t written = 0;
        for (const auto &m : media) {
            if ((size_t)m.aligned_offset > written) {
                out_bnk_bytes.insert(out_bnk_bytes.end(), (size_t)m.aligned_offset - written, 0u);
                written = (size_t)m.aligned_offset;
            }
            out_bnk_bytes.insert(out_bnk_bytes.end(), m.bytes.begin(), m.bytes.end());
            written += m.bytes.size();
        }
    }

    put_tag(out_bnk_bytes, "HIRC");
    put_u32le(out_bnk_bytes, (uint32_t)(4u + hirc_objs.size()));
    put_u32le(out_bnk_bytes, hirc_count);
    out_bnk_bytes.insert(out_bnk_bytes.end(), hirc_objs.begin(), hirc_objs.end());

    std::string low_bank = to_lower_ascii(bank_name);
    if (low_bank.size() > 255) low_bank.resize(255);
    put_tag(out_bnk_bytes, "STID");
    put_u32le(out_bnk_bytes, (uint32_t)(8u + 5u + low_bank.size()));
    put_u32le(out_bnk_bytes, 1u);
    put_u32le(out_bnk_bytes, 1u);
    put_u32le(out_bnk_bytes, bank_id);
    out_bnk_bytes.push_back((uint8_t)low_bank.size());
    out_bnk_bytes.insert(out_bnk_bytes.end(), low_bank.begin(), low_bank.end());

    df_bnk_info_t check_info{};
    if (!df_inspect_soundbank_bytes(out_bnk_bytes.data(), out_bnk_bytes.size(), &check_info, diags)) {
        return false;
    }
    if (out_info) *out_info = check_info;
    return true;
}

std::string format_sound_decl_text(const std::string &bank_name,
                                   const std::string &play_event_name,
                                   float volume_db,
                                   float min_dist,
                                   float max_dist)
{
    char buf[1024];
    float eff_min = (min_dist > 0.0f) ? min_dist : 1.5f;
    float eff_max = (max_dist > eff_min) ? max_dist : 45.0f;
    std::snprintf(buf, sizeof(buf),
                  "// Doomforge Audio Workbench: bank '%s' event '%s'\n"
                  "{\n"
                  "\tedit = {\n"
                  "\t\tvolume = %.2f;\n"
                  "\t\tminDistance = %.2f;\n"
                  "\t\tmaxDistance = %.2f;\n"
                  "\t}\n"
                  "}\n",
                  bank_name.c_str(), play_event_name.c_str(),
                  volume_db, eff_min, eff_max);
    return std::string(buf);
}

/* -------------------------------------------------------------------------
 * Action 1: audio / normalize_clip
 * ------------------------------------------------------------------------- */

int action_audio_normalize_clip(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                const JVal &params, char **out_json, df_diag_list_t *diags)
{
    (void)core;
    std::string salt;
    if (!ensure_mod_workspace_and_salt(mod_dir, salt, diags)) return 0;

    std::string in_path = params.str("input_path", "");
    if (in_path.empty()) in_path = params.str("clip_path", "");
    bool allow_synth = params.boolean("allow_synth", false) || params.boolean("synthesize_tone", false);
    double synth_hz = params.num("synth_freq_hz", 440.0);

    df_audio_pcm_t pcm{};
    if (!load_or_synth_pcm(mod_dir, in_path, allow_synth, synth_hz, pcm, diags)) {
        return 0;
    }

    std::string raw_stem = params.str("stem", "");
    if (raw_stem.empty() && !in_path.empty()) {
        size_t sl = in_path.find_last_of("/\\");
        raw_stem = (sl == std::string::npos) ? in_path : in_path.substr(sl + 1);
        size_t dot = raw_stem.find_last_of('.');
        if (dot != std::string::npos) raw_stem.resize(dot);
    }
    std::string stem = sanitize_ident(raw_stem, "clip");

    DspNormOpts opts;
    opts.trim_silence = params.boolean("trim_silence", true);
    opts.silence_threshold_db = params.num("silence_threshold_db", -45.0);
    opts.normalize = params.boolean("normalize", true);
    std::string mode = to_lower_ascii(params.str("loudness_mode", "peak"));
    opts.rms_mode = (mode == "rms");
    opts.target_db = params.num("target_db", opts.rms_mode ? -14.0 : -1.0);
    opts.target_sample_rate = (uint32_t)params.integer("target_sample_rate", 48000);
    opts.force_mono = params.boolean("force_mono", false);

    std::vector<int16_t> norm_samples;
    DspNormMetrics metrics;
    bool dsp_ok = dsp_process_pcm(pcm, opts, norm_samples, metrics);
    bool loop_on = params.boolean("loop", pcm.has_loop != 0);
    df_audio_pcm_free(&pcm);
    if (!dsp_ok) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WB_AUDIO_DSP_FAILED", in_path.c_str(), 0,
                    "Failed to trim/normalize PCM buffer.");
        return 0;
    }

    std::string wav_rel = norm_rel_fwd(params.str("out_wav_rel", ""));
    if (wav_rel.empty()) wav_rel = ".studio/sources/audio/" + stem + ".wav";
    std::string wem_rel = norm_rel_fwd(params.str("out_wem_rel", ""));
    if (wem_rel.empty()) wem_rel = ".studio/local/audio/" + stem + ".wem";

    std::vector<uint8_t> wav_bytes;
    serialize_wav_pcm16(norm_samples.data(), metrics.out_frames,
                        metrics.out_sample_rate, metrics.out_channels,
                        loop_on, 0u, (uint32_t)(metrics.out_frames - 1), wav_bytes);
    if (!write_bytes_tx(bus, mod_dir, wav_rel, wav_bytes.data(), wav_bytes.size(),
                        "wb_audio:normalize_clip", diags)) {
        return 0;
    }

    df_audio_pcm_t out_pcm{};
    out_pcm.samples = norm_samples.data();
    out_pcm.frame_count = metrics.out_frames;
    out_pcm.sample_rate = metrics.out_sample_rate;
    out_pcm.channels = metrics.out_channels;
    out_pcm.has_loop = loop_on ? 1 : 0;
    out_pcm.loop_start = 0;
    out_pcm.loop_end = (uint32_t)(metrics.out_frames - 1);

    df_cook_wem_ext_req_t wreq{};
    wreq.use_pcm16 = params.boolean("use_pcm16", false) ? 1 : 0;
    wreq.pcm16_format_tag = DF_WEM_FMT_EXTENSIBLE;
    wreq.force_mono = opts.force_mono ? 1 : 0;
    wreq.loop_enabled = loop_on ? 1 : 0;
    wreq.loop_start_frame = 0;
    wreq.loop_end_frame = (uint32_t)(metrics.out_frames - 1);

    uint8_t *wem_bytes = nullptr;
    size_t wem_len = 0;
    if (!df_cook_wem_from_pcm(&out_pcm, &wreq, &wem_bytes, &wem_len, diags)) {
        return 0;
    }
    bool wem_saved = write_bytes_tx(bus, mod_dir, wem_rel, wem_bytes, wem_len,
                                    "wb_audio:normalize_clip", diags);
    std::free(wem_bytes);
    if (!wem_saved) return 0;

    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.kv_str("stem", stem);
    j.kv_str("wav_rel", wav_rel);
    j.kv_str("wem_rel", wem_rel);
    j.kv_int("in_sample_rate", metrics.in_sample_rate);
    j.kv_int("in_channels", metrics.in_channels);
    j.kv_int("in_frames", (int64_t)metrics.in_frames);
    j.kv_int("trimmed_lead_frames", (int64_t)metrics.trimmed_lead_frames);
    j.kv_int("trimmed_tail_frames", (int64_t)metrics.trimmed_tail_frames);
    j.kv_int("sample_rate", metrics.out_sample_rate);
    j.kv_int("channels", metrics.out_channels);
    j.kv_int("frame_count", (int64_t)metrics.out_frames);
    j.kv_num("before_peak_db", metrics.before_peak_db);
    j.kv_num("before_rms_db", metrics.before_rms_db);
    j.kv_num("after_peak_db", metrics.after_peak_db);
    j.kv_num("after_rms_db", metrics.after_rms_db);
    j.kv_int("wem_bytes", (int64_t)wem_len);
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

/* -------------------------------------------------------------------------
 * Action 2: audio / cook_soundbank_recipe
 * ------------------------------------------------------------------------- */

int action_audio_cook_soundbank_recipe(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                       const JVal &params, char **out_json, df_diag_list_t *diags)
{
    (void)core;
    std::string salt;
    if (!ensure_mod_workspace_and_salt(mod_dir, salt, diags)) return 0;

    std::string bank_stem = sanitize_bank_stem(params.str("bank_name", "sfx_bank"), "sfx_bank");
    const JVal *ev_arr = params.find("events");
    if (!ev_arr || !ev_arr->is_arr() || ev_arr->arr.empty()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WB_AUDIO_NO_EVENTS", "", 0,
                    "cook_soundbank_recipe requires a non-empty 'events' array.");
        return 0;
    }

    bool def_trim = params.boolean("trim_silence", true);
    double def_thr_db = params.num("silence_threshold_db", -45.0);
    bool def_norm = params.boolean("normalize", true);
    std::string def_mode = to_lower_ascii(params.str("loudness_mode", "peak"));
    double def_tgt_db = params.num("target_db", (def_mode == "rms") ? -14.0 : -1.0);
    bool def_pcm16 = params.boolean("use_pcm16", false);

    struct RecipeRowRecord {
        std::string decl_stem;
        std::string play_event;
        std::string stop_event;
        std::string container_mode;
        float volume_db = 0.0f;
        float attenuation_max_dist = 0.0f;
        bool loop = false;
        std::vector<std::string> staged_wavs;
        std::vector<std::string> staged_wems;
    };

    std::vector<V113EventGroupSpec> groups;
    std::vector<RecipeRowRecord> recipe_rows;
    std::vector<std::string> decl_paths;

    for (size_t ei = 0; ei < ev_arr->arr.size(); ++ei) {
        const JVal &ev = ev_arr->arr[ei];
        if (!ev.is_obj()) continue;

        std::string raw_ev = ev.str("event_name", "");
        if (raw_ev.empty()) raw_ev = ev.str("stem", "");
        if (raw_ev.empty()) raw_ev = "sfx_" + std::to_string(ei + 1);

        std::string decl_stem = strip_play_prefix(raw_ev);
        std::string play_event = "play_" + decl_stem;
        std::string stop_event = ev.boolean("include_stop_event", false) ? ("stop_" + decl_stem) : "";
        std::string cmode = to_lower_ascii(ev.str("container_mode", ev.str("mode", "random")));
        bool seq_mode = (cmode == "sequence" || cmode == "seq");
        float vol_db = (float)ev.num("volume_db", 0.0);
        float max_dist = (float)ev.num("attenuation_max_dist", 0.0);
        bool loop_ev = ev.boolean("loop", false);
        bool use_pcm16 = ev.boolean("use_pcm16", def_pcm16);

        std::vector<std::string> clip_inputs;
        const JVal *vars = ev.find("variations");
        if (!vars) vars = ev.find("clips");
        if (vars && vars->is_arr()) {
            for (const auto & item : vars->arr) {
                if (item.is_str() && !item.sval.empty()) clip_inputs.push_back(item.sval);
                else if (item.is_obj()) {
                    std::string cp = item.str("input_path", item.str("path", "").c_str());
                    if (!cp.empty()) clip_inputs.push_back(cp);
                }
            }
        }
        if (clip_inputs.empty()) {
            std::string single = ev.str("clip_path", ev.str("input_path", ev.str("wem_path", "").c_str()).c_str());
            if (!single.empty()) clip_inputs.push_back(single);
        }

        bool allow_synth = ev.boolean("allow_synth", params.boolean("allow_synth", false));
        if (clip_inputs.empty() && allow_synth) {
            clip_inputs.push_back(""); /* trigger synthetic fallback */
        }
        if (clip_inputs.empty()) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "WB_AUDIO_EVENT_NO_CLIPS", play_event.c_str(), 0,
                        "Soundbank event has zero input clips/variations.");
            return 0;
        }

        V113EventGroupSpec gspec;
        gspec.play_event_name = play_event;
        gspec.stop_event_name = stop_event;
        gspec.sequence_mode = seq_mode;
        gspec.volume_db = vol_db;
        gspec.attenuation_max_dist = max_dist;

        RecipeRowRecord rrec;
        rrec.decl_stem = decl_stem;
        rrec.play_event = play_event;
        rrec.stop_event = stop_event;
        rrec.container_mode = seq_mode ? "sequence" : "random";
        rrec.volume_db = vol_db;
        rrec.attenuation_max_dist = max_dist;
        rrec.loop = loop_ev;

        for (size_t vi = 0; vi < clip_inputs.size(); ++vi) {
            std::string var_stem = (clip_inputs.size() == 1)
                                 ? (bank_stem + "_" + decl_stem)
                                 : (bank_stem + "_" + decl_stem + "_v" + std::to_string(vi + 1));

            df_audio_pcm_t pcm{};
            if (!load_or_synth_pcm(mod_dir, clip_inputs[vi], allow_synth,
                                   330.0 + (double)(ei * 110 + vi * 55), pcm, diags)) {
                return 0;
            }

            DspNormOpts opts;
            opts.trim_silence = ev.boolean("trim_silence", def_trim);
            opts.silence_threshold_db = ev.num("silence_threshold_db", def_thr_db);
            opts.normalize = ev.boolean("normalize", def_norm);
            std::string lmode = to_lower_ascii(ev.str("loudness_mode", def_mode.c_str()));
            opts.rms_mode = (lmode == "rms");
            opts.target_db = ev.num("target_db", def_tgt_db);
            opts.target_sample_rate = 48000;
            opts.force_mono = ev.boolean("force_mono", max_dist > 0.0f);

            std::vector<int16_t> norm_samples;
            DspNormMetrics metrics;
            bool ok_dsp = dsp_process_pcm(pcm, opts, norm_samples, metrics);
            df_audio_pcm_free(&pcm);
            if (!ok_dsp) return 0;

            std::string wav_rel = ".studio/sources/audio/" + var_stem + ".wav";
            std::string wem_rel = ".studio/local/audio/" + var_stem + ".wem";

            std::vector<uint8_t> wav_bytes;
            serialize_wav_pcm16(norm_samples.data(), metrics.out_frames,
                                metrics.out_sample_rate, metrics.out_channels,
                                loop_ev, 0u, (uint32_t)(metrics.out_frames - 1), wav_bytes);
            if (!write_bytes_tx(bus, mod_dir, wav_rel, wav_bytes.data(), wav_bytes.size(),
                                "wb_audio:cook_soundbank", diags)) {
                return 0;
            }

            df_audio_pcm_t out_pcm{};
            out_pcm.samples = norm_samples.data();
            out_pcm.frame_count = metrics.out_frames;
            out_pcm.sample_rate = metrics.out_sample_rate;
            out_pcm.channels = metrics.out_channels;
            out_pcm.has_loop = loop_ev ? 1 : 0;
            out_pcm.loop_start = 0;
            out_pcm.loop_end = (uint32_t)(metrics.out_frames - 1);

            df_cook_wem_ext_req_t wreq{};
            wreq.use_pcm16 = use_pcm16 ? 1 : 0;
            wreq.pcm16_format_tag = DF_WEM_FMT_EXTENSIBLE;
            wreq.force_mono = opts.force_mono ? 1 : 0;
            wreq.loop_enabled = loop_ev ? 1 : 0;
            wreq.loop_start_frame = 0;
            wreq.loop_end_frame = (uint32_t)(metrics.out_frames - 1);

            uint8_t *wem_bytes = nullptr;
            size_t wem_len = 0;
            if (!df_cook_wem_from_pcm(&out_pcm, &wreq, &wem_bytes, &wem_len, diags)) {
                return 0;
            }
            bool wem_ok = write_bytes_tx(bus, mod_dir, wem_rel, wem_bytes, wem_len,
                                         "wb_audio:cook_soundbank", diags);
            std::free(wem_bytes);
            if (!wem_ok) return 0;

            gspec.wem_abs_paths.push_back(join_path_win(mod_dir, wem_rel));
            rrec.staged_wavs.push_back(wav_rel);
            rrec.staged_wems.push_back(wem_rel);
        }

        groups.push_back(std::move(gspec));
        recipe_rows.push_back(std::move(rrec));
    }

    std::vector<uint8_t> bnk_bytes;
    df_bnk_info_t bnk_info{};
    if (!compile_v113_soundbank_ex(bank_stem, groups, "", bnk_bytes, &bnk_info, diags)) {
        return 0;
    }

    std::string bnk_rel = "sounds/" + bank_stem + ".bnk";
    if (!write_bytes_tx(bus, mod_dir, bnk_rel, bnk_bytes.data(), bnk_bytes.size(),
                        "wb_audio:cook_soundbank", diags)) {
        return 0;
    }

    /* Emit Rule-46 sounds/<stem>.decl via 3-way CST + transactional undo */
    for (const auto &rr : recipe_rows) {
        std::string decl_rel = "sounds/" + rr.decl_stem + ".decl";
        std::string decl_txt = format_sound_decl_text(bank_stem, rr.play_event, rr.volume_db,
                                                      1.5f, rr.attenuation_max_dist);
        if (!write_cooked_cst_tx(bus, mod_dir, decl_rel, decl_txt,
                                 "wb_audio:cook_soundbank", nullptr, diags)) {
            return 0;
        }
        decl_paths.push_back(decl_rel);
    }

    /* Persist .studio/recipes/audio/<bank>.bnk.json */
    std::string recipe_rel = ".studio/recipes/audio/" + bank_stem + ".bnk.json";
    {
        std::string rec = "{\n";
        rec += "  \"schema\": 1,\n";
        rec += "  \"bank_name\": \"" + json_escape(bank_stem) + "\",\n";
        rec += "  \"bnk_rel\": \"" + json_escape(bnk_rel) + "\",\n";
        rec += "  \"events\": [\n";
        for (size_t i = 0; i < recipe_rows.size(); ++i) {
            const auto &rr = recipe_rows[i];
            char num_buf[128];
            std::snprintf(num_buf, sizeof(num_buf),
                          "      \"volume_db\": %.2f,\n      \"attenuation_max_dist\": %.2f,\n",
                          rr.volume_db, rr.attenuation_max_dist);
            rec += "    {\n";
            rec += "      \"stem\": \"" + json_escape(rr.decl_stem) + "\",\n";
            rec += "      \"play_event\": \"" + json_escape(rr.play_event) + "\",\n";
            rec += "      \"container_mode\": \"" + json_escape(rr.container_mode) + "\",\n";
            rec += num_buf;
            rec += std::string("      \"loop\": ") + (rr.loop ? "true" : "false") + ",\n";
            rec += "      \"staged_wavs\": [";
            for (size_t k = 0; k < rr.staged_wavs.size(); ++k) {
                if (k > 0) rec += ", ";
                rec += "\"" + json_escape(rr.staged_wavs[k]) + "\"";
            }
            rec += "]\n";
            rec += (i + 1 < recipe_rows.size()) ? "    },\n" : "    }\n";
        }
        rec += "  ]\n}\n";
        if (!write_cooked_cst_tx(bus, mod_dir, recipe_rel, rec,
                                 "wb_audio:cook_soundbank", nullptr, diags)) {
            return 0;
        }
    }

    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.kv_str("bank_name", bank_stem);
    j.kv_str("bnk_rel", bnk_rel);
    j.kv_str("recipe_rel", recipe_rel);
    j.kv_int("bank_id", (int64_t)bnk_info.bank_id);
    j.kv_int("bnk_bytes", (int64_t)bnk_bytes.size());
    j.kv_int("didx_count", (int64_t)bnk_info.didx_count);
    j.kv_int("hirc_count", (int64_t)bnk_info.hirc_count);
    j.kv_int("event_count", (int64_t)bnk_info.count_event);
    j.key("decl_paths");
    j.begin_arr();
    for (const auto &dp : decl_paths) j.val_str(dp);
    j.end_arr();
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

/* -------------------------------------------------------------------------
 * Action 3: audio / cook_combat_music
 * ------------------------------------------------------------------------- */

int action_audio_cook_combat_music(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                   const JVal &params, char **out_json, df_diag_list_t *diags)
{
    (void)core;
    std::string salt;
    if (!ensure_mod_workspace_and_salt(mod_dir, salt, diags)) return 0;

    std::string set_name = sanitize_ident(params.str("name", params.str("music_name", "arena").c_str()), "arena");
    std::string bank_stem = sanitize_bank_stem(set_name + "_music", "arena_music");

    struct MusicStateCfg {
        std::string id;
        std::string clip_path;
        float volume_db = -3.0f;
        int min_enemies = 0;
    };

    std::vector<MusicStateCfg> states;
    const JVal *st_arr = params.find("states");
    if (st_arr && st_arr->is_arr() && !st_arr->arr.empty()) {
        for (const auto &item : st_arr->arr) {
            if (item.is_str()) {
                MusicStateCfg sc;
                sc.id = sanitize_ident(item.sval, "state");
                states.push_back(sc);
            } else if (item.is_obj()) {
                MusicStateCfg sc;
                sc.id = sanitize_ident(item.str("state", item.str("name", "ambient").c_str()), "ambient");
                sc.clip_path = item.str("clip_path", item.str("input_path", "").c_str());
                sc.volume_db = (float)item.num("volume_db", -3.0);
                sc.min_enemies = item.integer("min_enemies", 0);
                states.push_back(sc);
            }
        }
    }
    if (states.empty()) {
        states = {
            { "ambient",  params.str("ambient_path", ""),  -6.0f, 0 },
            { "suspense", params.str("suspense_path", ""), -4.5f, 1 },
            { "combat",   params.str("combat_path", ""),   -2.0f, 3 },
            { "boss",     params.str("boss_path", ""),     -1.0f, 8 }
        };
    }

    double stem_dur_s = params.num("stem_duration_s", 1.0);
    std::vector<V113EventGroupSpec> groups;
    std::vector<std::string> decl_paths;

    for (const auto &sc : states) {
        std::string ev_stem = set_name + "_mus_" + sc.id;
        std::string wav_rel = ".studio/sources/audio/" + ev_stem + ".wav";
        std::string wem_rel = ".studio/local/audio/" + ev_stem + ".wem";

        std::vector<int16_t> samples;
        uint32_t sr = 48000;
        uint16_t ch = 2;
        size_t frames = 0;

        if (!sc.clip_path.empty()) {
            df_audio_pcm_t pcm{};
            if (!load_or_synth_pcm(mod_dir, sc.clip_path, false, 220.0, pcm, diags)) {
                return 0;
            }
            DspNormOpts opts;
            opts.trim_silence = true;
            opts.silence_threshold_db = -48.0;
            opts.normalize = true;
            opts.rms_mode = false;
            opts.target_db = -1.5;
            opts.target_sample_rate = 48000;
            opts.force_mono = false;
            DspNormMetrics met;
            bool ok_dsp = dsp_process_pcm(pcm, opts, samples, met);
            df_audio_pcm_free(&pcm);
            if (!ok_dsp) return 0;
            sr = met.out_sample_rate;
            ch = met.out_channels;
            frames = met.out_frames;
        } else {
            synthesize_music_stem_pcm(sc.id, stem_dur_s, sr, samples);
            ch = 2;
            frames = samples.size() / 2u;
        }

        std::vector<uint8_t> wav_bytes;
        serialize_wav_pcm16(samples.data(), frames, sr, ch, true, 0u, (uint32_t)(frames - 1), wav_bytes);
        if (!write_bytes_tx(bus, mod_dir, wav_rel, wav_bytes.data(), wav_bytes.size(),
                            "wb_audio:cook_combat_music", diags)) {
            return 0;
        }

        df_audio_pcm_t loop_pcm{};
        loop_pcm.samples = samples.data();
        loop_pcm.frame_count = frames;
        loop_pcm.sample_rate = sr;
        loop_pcm.channels = ch;
        loop_pcm.has_loop = 1;
        loop_pcm.loop_start = 0;
        loop_pcm.loop_end = (uint32_t)(frames - 1);

        df_cook_wem_ext_req_t wreq{};
        wreq.use_pcm16 = params.boolean("use_pcm16", false) ? 1 : 0;
        wreq.pcm16_format_tag = DF_WEM_FMT_EXTENSIBLE;
        wreq.loop_enabled = 1;
        wreq.loop_start_frame = 0;
        wreq.loop_end_frame = (uint32_t)(frames - 1);

        uint8_t *wem_bytes = nullptr;
        size_t wem_len = 0;
        if (!df_cook_wem_from_pcm(&loop_pcm, &wreq, &wem_bytes, &wem_len, diags)) {
            return 0;
        }
        bool wem_ok = write_bytes_tx(bus, mod_dir, wem_rel, wem_bytes, wem_len,
                                     "wb_audio:cook_combat_music", diags);
        std::free(wem_bytes);
        if (!wem_ok) return 0;

        V113EventGroupSpec g;
        g.play_event_name = "play_" + ev_stem;
        g.stop_event_name = "stop_" + ev_stem;
        g.sequence_mode = false;
        g.volume_db = sc.volume_db;
        g.attenuation_max_dist = 0.0f; /* 2D music bus/stem */
        g.wem_abs_paths.push_back(join_path_win(mod_dir, wem_rel));
        groups.push_back(std::move(g));

        std::string decl_rel = "sounds/" + ev_stem + ".decl";
        std::string decl_txt = format_sound_decl_text(bank_stem, "play_" + ev_stem, sc.volume_db, 1.0f, 100.0f);
        if (!write_cooked_cst_tx(bus, mod_dir, decl_rel, decl_txt,
                                 "wb_audio:cook_combat_music", nullptr, diags)) {
            return 0;
        }
        decl_paths.push_back(decl_rel);
    }

    std::string global_stop = "stop_" + set_name + "_mus_all";
    std::vector<uint8_t> bnk_bytes;
    df_bnk_info_t bnk_info{};
    if (!compile_v113_soundbank_ex(bank_stem, groups, global_stop, bnk_bytes, &bnk_info, diags)) {
        return 0;
    }

    std::string bnk_rel = "sounds/" + bank_stem + ".bnk";
    if (!write_bytes_tx(bus, mod_dir, bnk_rel, bnk_bytes.data(), bnk_bytes.size(),
                        "wb_audio:cook_combat_music", diags)) {
        return 0;
    }

    /* Emit co-op-safe Lua Dynamic Combat Music State Machine library: scripts/lib/<name>_music.lua */
    std::string lib_mod_name = set_name + "_music";
    std::string lib_rel = "scripts/lib/" + lib_mod_name + ".lua";
    std::string net_var_key = set_name + "_music_state";

    std::string lua_lib;
    lua_lib.reserve(2400);
    lua_lib += "-- Doomforge Dynamic Combat Music State Machine (" + set_name + ")\n";
    lua_lib += "-- Host evaluates threat level and replicates state via net.set_var;\n";
    lua_lib += "-- both Host and Client post local Wwise Play/Stop events cleanly.\n";
    lua_lib += "local M = {}\n\n";
    lua_lib += "M.bank = \"" + bank_stem + "\"\n";
    lua_lib += "M.net_key = \"" + net_var_key + "\"\n";
    lua_lib += "M.stop_all_event = \"" + global_stop + "\"\n";
    lua_lib += "M.current_local = nil\n";
    lua_lib += "M.last_eval_t = -10.0\n";
    lua_lib += "M.hold_seconds = 1.25\n\n";
    lua_lib += "M.play_events = {\n";
    for (const auto &sc : states) {
        lua_lib += "  [\"" + sc.id + "\"] = \"play_" + set_name + "_mus_" + sc.id + "\",\n";
    }
    lua_lib += "}\n\n";
    lua_lib += "M.stop_events = {\n";
    for (const auto &sc : states) {
        lua_lib += "  [\"" + sc.id + "\"] = \"stop_" + set_name + "_mus_" + sc.id + "\",\n";
    }
    lua_lib += "}\n\n";
    lua_lib +=
        "function M.apply_local_state(next_state)\n"
        "  if type(next_state) ~= 'string' or next_state == M.current_local then\n"
        "    return false\n"
        "  end\n"
        "  local prev = M.current_local\n"
        "  if prev and M.stop_events[prev] then\n"
        "    audio.post_event(M.stop_events[prev])\n"
        "  end\n"
        "  local pev = M.play_events[next_state]\n"
        "  if pev then\n"
        "    audio.post_event(pev)\n"
        "    M.current_local = next_state\n"
        "    return true\n"
        "  end\n"
        "  return false\n"
        "end\n\n"
        "function M.set_state(next_state)\n"
        "  if not M.play_events[next_state] then return false end\n"
        "  if net.is_host() then\n"
        "    net.set_var(M.net_key, next_state)\n"
        "  end\n"
        "  return M.apply_local_state(next_state)\n"
        "end\n\n"
        "function M.stop_all()\n"
        "  audio.post_event(M.stop_all_event)\n"
        "  M.current_local = nil\n"
        "end\n\n"
        "function M.evaluate_threat()\n"
        "  if not net.is_host() then return end\n"
        "  local t = game.real_time()\n"
        "  if (t - M.last_eval_t) < M.hold_seconds then return end\n"
        "  M.last_eval_t = t\n"
        "  local hostile_count = 0\n"
        "  local has_boss = false\n"
        "  for _, e in ipairs(entity.all()) do\n"
        "    if e:alive() and not e:is_player() then\n"
        "      local cls = e:class()\n"
        "      if cls == 'idAI2' then\n"
        "        hostile_count = hostile_count + 1\n"
        "        if e:max_health() >= 2500 then has_boss = true end\n"
        "      end\n"
        "    end\n"
        "  end\n";
    std::string def_first = states[0].id;
    lua_lib += "  local target = \"" + def_first + "\"\n";
    lua_lib += "  if has_boss and M.play_events[\"boss\"] then\n";
    lua_lib += "    target = \"boss\"\n";
    lua_lib += "  elseif hostile_count >= 3 and M.play_events[\"combat\"] then\n";
    lua_lib += "    target = \"combat\"\n";
    lua_lib += "  elseif hostile_count >= 1 and M.play_events[\"suspense\"] then\n";
    lua_lib += "    target = \"suspense\"\n";
    lua_lib += "  end\n";
    lua_lib +=
        "  if net.var(M.net_key) ~= target then\n"
        "    M.set_state(target)\n"
        "  end\n"
        "end\n\n"
        "function M.bind()\n"
        "  net.on_var(M.net_key, function(val)\n"
        "    M.apply_local_state(val)\n"
        "  end)\n"
        "  on.map_start(function()\n"
        "    if net.is_host() then\n"
        "      M.set_state(\"" + def_first + "\")\n"
        "    else\n"
        "      local cur = net.var(M.net_key)\n"
        "      if type(cur) == 'string' then M.apply_local_state(cur) end\n"
        "    end\n"
        "  end)\n"
        "  on.tick(function()\n"
        "    if net.is_host() then\n"
        "      M.evaluate_threat()\n"
        "    else\n"
        "      local cur = net.var(M.net_key)\n"
        "      if type(cur) == 'string' then M.apply_local_state(cur) end\n"
        "    end\n"
        "  end)\n"
        "  on.map_end(function()\n"
        "    M.stop_all()\n"
        "  end)\n"
        "end\n\n"
        "return M\n";

    if (!write_text_tx(bus, mod_dir, lib_rel, lua_lib, "wb_audio:cook_combat_music", diags)) {
        return 0;
    }

    std::string entry_rel;
    if (params.boolean("emit_entry_script", true)) {
        entry_rel = "scripts/" + set_name + "_music_driver.lua";
        std::string entry_lua =
            "api = 1\n"
            "local music = require(\"" + lib_mod_name + "\")\n"
            "music.bind()\n";
        if (!write_text_tx(bus, mod_dir, entry_rel, entry_lua, "wb_audio:cook_combat_music", diags)) {
            return 0;
        }
    }

    std::string recipe_rel = ".studio/recipes/audio/" + set_name + "_music.json";
    {
        std::string rec = "{\n";
        rec += "  \"schema\": 1,\n";
        rec += "  \"kind\": \"combat_music\",\n";
        rec += "  \"name\": \"" + json_escape(set_name) + "\",\n";
        rec += "  \"bank_name\": \"" + json_escape(bank_stem) + "\",\n";
        rec += "  \"bnk_rel\": \"" + json_escape(bnk_rel) + "\",\n";
        rec += "  \"lua_lib_rel\": \"" + json_escape(lib_rel) + "\",\n";
        rec += "  \"states\": [";
        for (size_t i = 0; i < states.size(); ++i) {
            if (i > 0) rec += ", ";
            rec += "\"" + json_escape(states[i].id) + "\"";
        }
        rec += "]\n}\n";
        if (!write_cooked_cst_tx(bus, mod_dir, recipe_rel, rec,
                                 "wb_audio:cook_combat_music", nullptr, diags)) {
            return 0;
        }
    }

    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.kv_str("name", set_name);
    j.kv_str("bank_name", bank_stem);
    j.kv_str("bnk_rel", bnk_rel);
    j.kv_str("lua_lib_rel", lib_rel);
    j.kv_str("lua_entry_rel", entry_rel);
    j.kv_str("recipe_rel", recipe_rel);
    j.kv_int("state_count", (int64_t)states.size());
    j.kv_int("hirc_count", (int64_t)bnk_info.hirc_count);
    j.kv_int("event_count", (int64_t)bnk_info.count_event);
    j.key("states");
    j.begin_arr();
    for (const auto &sc : states) j.val_str(sc.id);
    j.end_arr();
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

/* -------------------------------------------------------------------------
 * Action 5: audio / list_recipes
 * ------------------------------------------------------------------------- */

int action_audio_list_recipes(df_core_ctx_t *core, const char *mod_dir,
                              const JVal &params, char **out_json, df_diag_list_t *diags)
{
    (void)core;
    (void)params;
    (void)diags;
    std::vector<std::string> files;
    if (mod_dir && mod_dir[0]) {
        list_workspace_files_rel(mod_dir, true, files);
    }
    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.key("recipes");
    j.begin_arr();
    for (const auto &f : files) {
        if (starts_with_ci(f, ".studio/recipes/audio/")) j.val_str(f);
    }
    j.end_arr();
    j.key("banks");
    j.begin_arr();
    for (const auto &f : files) {
        if (starts_with_ci(f, "sounds/") && ends_with_ci(f, ".bnk")) j.val_str(f);
    }
    j.end_arr();
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

} /* namespace wbaud */
