/* wb_audio_gameplay.js -- WebView2 Frontend for the Zero-Wwise Audio, Dynamic Combat
 * Music & Phoneme Lip-Sync VO Workbench ("audio") and the Stock 263-Decl Minimal Diff,
 * Friendly AI Companion / Scene Choreographer & .dfkit.json Prefab-Mod Kit Workbench
 * ("gameplay"). Pure 7-bit ASCII. Zero hardcoded theme colors.
 */
(function () {
  'use strict';

  window.DfWorkbenches = window.DfWorkbenches || {};

  function ensureStyles() {
    if (document.getElementById('df-wb-ag-styles')) return;
    var st = document.createElement('style');
    st.id = 'df-wb-ag-styles';
    st.textContent = [
      '.df-ag-wrap { display:flex; flex-direction:column; height:100%; overflow:hidden; background:var(--bg); color:var(--text); }',
      '.df-ag-nav { display:flex; align-items:center; gap:6px; padding:8px 12px; background:var(--panel); border-bottom:1px solid var(--border); flex-wrap:wrap; }',
      '.df-ag-tab { padding:5px 10px; border-radius:5px; border:1px solid var(--border); background:var(--panel2); color:var(--muted); cursor:pointer; font-size:11.5px; font-weight:600; }',
      '.df-ag-tab.active { background:var(--accentBg); color:var(--accentStrongText); border-color:var(--accent); }',
      '.df-ag-body { flex:1 1 auto; overflow:auto; padding:12px; display:flex; flex-direction:column; gap:12px; }',
      '.df-ag-card { background:var(--panel); border:1px solid var(--border); border-radius:7px; padding:12px; display:flex; flex-direction:column; gap:10px; }',
      '.df-ag-card-hdr { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }',
      '.df-ag-title { font-size:13px; font-weight:700; color:var(--text); margin:0; }',
      '.df-ag-sub { font-size:11px; color:var(--muted); margin:0; }',
      '.df-ag-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(190px, 1fr)); gap:8px; }',
      '.df-ag-field { display:flex; flex-direction:column; gap:4px; font-size:11px; color:var(--muted); }',
      '.df-ag-field input, .df-ag-field select, .df-ag-field textarea { background:var(--panel2); color:var(--text); border:1px solid var(--border); border-radius:5px; padding:6px 8px; font-size:11.5px; font-family:inherit; }',
      '.df-ag-field textarea.mono, .df-ag-pre { font-family:Consolas, monospace; font-size:11px; line-height:1.45; }',
      '.df-ag-table { width:100%; border-collapse:collapse; font-size:11.5px; }',
      '.df-ag-table th, .df-ag-table td { border-bottom:1px solid var(--border); padding:6px 6px; text-align:left; vertical-align:middle; }',
      '.df-ag-table th { color:var(--muted); font-weight:600; font-size:10.5px; text-transform:uppercase; }',
      '.df-ag-table input, .df-ag-table select { width:100%; box-sizing:border-box; background:var(--panel2); color:var(--text); border:1px solid var(--border); border-radius:4px; padding:4px 6px; font-size:11px; }',
      '.df-ag-row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }',
      '.df-ag-split { display:grid; grid-template-columns:1fr 1fr; gap:10px; }',
      '.df-ag-pre { background:var(--panel2); border:1px solid var(--border); border-radius:5px; padding:8px; margin:0; white-space:pre-wrap; max-height:220px; overflow:auto; color:var(--text); }',
      '.df-ag-badge { display:inline-flex; align-items:center; padding:2px 7px; border-radius:999px; font-size:10.5px; font-weight:600; background:var(--panel2); border:1px solid var(--border); color:var(--text); }',
      '.df-ag-env-box { background:var(--panel2); border:1px solid var(--border); border-radius:6px; padding:8px; display:flex; flex-direction:column; gap:6px; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function renderVisemeSvg(envelope) {
    if (!Array.isArray(envelope) || envelope.length === 0) {
      return '<div class="df-ag-sub">Bake a voice clip to inspect its 30 fps jaw_open, lip_wide, and lip_funnel curves.</div>';
    }
    var w = 680;
    var h = 128;
    var pad = 10;
    var n = envelope.length;
    function poly(field) {
      var pts = [];
      for (var i = 0; i < n; i++) {
        var x = pad + ((w - pad * 2) * (n > 1 ? (i / (n - 1)) : 0));
        var v = Math.max(0, Math.min(1, Number(envelope[i][field] || 0)));
        var y = (h - pad) - v * (h - pad * 2);
        pts.push(x.toFixed(1) + ',' + y.toFixed(1));
      }
      return pts.join(' ');
    }
    var voicedBars = [];
    var bw = Math.max(1.5, (w - pad * 2) / Math.max(1, n));
    for (var k = 0; k < n; k++) {
      if (envelope[k].voiced) {
        var bx = pad + ((w - pad * 2) * (n > 1 ? (k / (n - 1)) : 0));
        voicedBars.push('<rect x="' + bx.toFixed(1) + '" y="' + pad + '" width="' + bw.toFixed(1) +
          '" height="' + (h - pad * 2) + '" fill="var(--accentBg)" opacity="0.38" />');
      }
    }
    return [
      '<svg viewBox="0 0 ' + w + ' ' + h + '" style="width:100%;height:132px;display:block;">',
      '<rect x="0" y="0" width="' + w + '" height="' + h + '" rx="5" fill="var(--panel2)" stroke="var(--border)" />',
      voicedBars.join(''),
      '<polyline fill="none" stroke="var(--accent)" stroke-width="2.2" points="' + poly('jaw_open') + '" />',
      '<polyline fill="none" stroke="var(--ok)" stroke-width="1.5" points="' + poly('lip_wide') + '" />',
      '<polyline fill="none" stroke="var(--warnText)" stroke-width="1.5" stroke-dasharray="4,2" points="' + poly('lip_funnel') + '" />',
      '</svg>',
      '<div class="df-ag-row">',
      '<span class="df-ag-badge">Solid Accent: jaw_open (' + n + ' frames @ 30 fps)</span>',
      '<span class="df-ag-badge">Solid Ok: lip_wide</span>',
      '<span class="df-ag-badge">Dashed Warn: lip_funnel</span>',
      '</div>'
    ].join('');
  }

  /* =========================================================================
   * WORKBENCH 4: AUDIO (Zero-Wwise Soundbanks, DSP, Combat Music & Lip-Sync VO)
   * ========================================================================= */
  function mountAudio(el, api) {
    if (!el) return;
    ensureStyles();

    var state = {
      tab: 'bnk',
      bankName: 'wpn_custom_sfx',
      events: [
        { stem: 'plasma_fire', clip: '', mode: 'random', vol: '0.0', dist: '45.0', loop: false },
        { stem: 'plasma_impact', clip: '', mode: 'sequence', vol: '-1.5', dist: '35.0', loop: false }
      ],
      normClip: '',
      normThr: '-45.0',
      normMode: 'peak',
      normTarget: '-1.0',
      normMono: false,
      normOut: null,
      musName: 'arena_encounter',
      musAmbient: '',
      musSuspense: '',
      musCombat: '',
      musBoss: '',
      musOut: null,
      voName: 'commander_intro',
      voInput: '',
      voSkel: '',
      voTranscript: 'rip and tear until it is done',
      voOut: null,
      bnkOut: null
    };

    function render() {
      var tabsHtml = [
        ['bnk', 'Soundbank & HIRC Events'],
        ['dsp', 'Silence Trim & Loudness Normalizer'],
        ['music', 'Dynamic Combat Music'],
        ['lipsync', 'Phoneme Lip-Sync VO Baker']
      ].map(function (t) {
        return '<button type="button" class="df-ag-tab' + (state.tab === t[0] ? ' active' : '') +
          '" data-ag-tab="' + t[0] + '">' + esc(t[1]) + '</button>';
      }).join('');

      var panel = '';
      if (state.tab === 'bnk') {
        var rowsHtml = state.events.map(function (ev, idx) {
          return '<tr data-idx="' + idx + '">' +
            '<td><input type="text" data-f="stem" value="' + esc(ev.stem) + '" placeholder="event_stem" /></td>' +
            '<td><input type="text" data-f="clip" value="' + esc(ev.clip) + '" placeholder=".wav/.ogg/.flac (blank = synth preview)" /></td>' +
            '<td><select data-f="mode">' +
              '<option value="random"' + (ev.mode === 'random' ? ' selected' : '') + '>Random Pool</option>' +
              '<option value="sequence"' + (ev.mode === 'sequence' ? ' selected' : '') + '>Sequence Pool</option>' +
            '</select></td>' +
            '<td><input type="text" data-f="vol" value="' + esc(ev.vol) + '" /></td>' +
            '<td><input type="text" data-f="dist" value="' + esc(ev.dist) + '" /></td>' +
            '<td><button type="button" class="btn st-btn" data-del-ev="' + idx + '">Remove</button></td>' +
          '</tr>';
        }).join('');

        panel = [
          '<div class="df-ag-card">',
          '  <div class="df-ag-card-hdr">',
          '    <div>',
          '      <h3 class="df-ag-title">Zero-Wwise v113 Soundbank & Post-Order Topological HIRC Compiler</h3>',
          '      <p class="df-ag-sub">Decodes .wav/.ogg/.flac, normalizes 48 kHz streams, embeds 16-byte aligned DIDX/DATA, and emits sounds/&lt;bank&gt;.bnk + 3-way CST sound decls.</p>',
          '    </div>',
          '    <div class="df-ag-row">',
          '      <button type="button" class="btn st-btn" id="df-ag-add-ev">+ Add Event</button>',
          '      <button type="button" class="btn st-btn primary" id="df-ag-cook-bnk">Cook v113 .bnk & Decls</button>',
          '    </div>',
          '  </div>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Bank Stem (sounds/&lt;stem&gt;.bnk)',
          '      <input type="text" id="df-ag-bank-name" value="' + esc(state.bankName) + '" />',
          '    </label>',
          '  </div>',
          '  <table class="df-ag-table">',
          '    <thead><tr><th>Event Stem (play_*)</th><th>Source Clip(s) (; separated)</th><th>Container</th><th>Vol (dB)</th><th>3D Max Dist</th><th></th></tr></thead>',
          '    <tbody id="df-ag-ev-tbody">' + rowsHtml + '</tbody>',
          '  </table>',
          state.bnkOut ? ('<pre class="df-ag-pre">' + esc(JSON.stringify(state.bnkOut, null, 2)) + '</pre>') : '',
          '</div>'
        ].join('\n');
      } else if (state.tab === 'dsp') {
        panel = [
          '<div class="df-ag-card">',
          '  <div class="df-ag-card-hdr">',
          '    <div>',
          '      <h3 class="df-ag-title">Silence Trimmer, 48 kHz Resampler & Peak/RMS Loudness Normalizer</h3>',
          '      <p class="df-ag-sub">Trims leading/trailing silence below threshold dBFS, normalizes Peak or RMS loudness, and cooks Wwise v113 .wem.</p>',
          '    </div>',
          '    <button type="button" class="btn st-btn primary" id="df-ag-run-norm">Normalize & Cook .WEM</button>',
          '  </div>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Input Audio (.wav / .ogg / .flac)',
          '      <input type="text" id="df-ag-norm-clip" value="' + esc(state.normClip) + '" placeholder="Leave blank for 440 Hz test tone" />',
          '    </label>',
          '    <label class="df-ag-field">Silence Threshold (dBFS)',
          '      <input type="text" id="df-ag-norm-thr" value="' + esc(state.normThr) + '" />',
          '    </label>',
          '    <label class="df-ag-field">Loudness Mode',
          '      <select id="df-ag-norm-mode">',
          '        <option value="peak"' + (state.normMode === 'peak' ? ' selected' : '') + '>Peak dBFS</option>',
          '        <option value="rms"' + (state.normMode === 'rms' ? ' selected' : '') + '>RMS Loudness dBFS</option>',
          '      </select>',
          '    </label>',
          '    <label class="df-ag-field">Target Loudness (dBFS)',
          '      <input type="text" id="df-ag-norm-target" value="' + esc(state.normTarget) + '" />',
          '    </label>',
          '  </div>',
          state.normOut ? ('<pre class="df-ag-pre">' + esc(JSON.stringify(state.normOut, null, 2)) + '</pre>') : '',
          '</div>'
        ].join('\n');
      } else if (state.tab === 'music') {
        panel = [
          '<div class="df-ag-card">',
          '  <div class="df-ag-card-hdr">',
          '    <div>',
          '      <h3 class="df-ag-title">Dynamic Combat Music State Machine Builder</h3>',
          '      <p class="df-ag-sub">Compiles seamless looping stems (ambient, suspense, combat, boss) + Play/Stop v113 .bnk + 2-peer Co-op-safe Lua threat state machine.</p>',
          '    </div>',
          '    <div class="df-ag-row">',
          state.musOut && state.musOut.lua_lib_rel ? ('<button type="button" class="btn st-btn" id="df-ag-open-mus-lua">Open Lua Driver</button>') : '',
          '      <button type="button" class="btn st-btn primary" id="df-ag-cook-mus">Compile Music Bank & Co-op Lua</button>',
          '    </div>',
          '  </div>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Music Set Name',
          '      <input type="text" id="df-ag-mus-name" value="' + esc(state.musName) + '" />',
          '    </label>',
          '    <label class="df-ag-field">Ambient Loop Stem (optional path)',
          '      <input type="text" id="df-ag-mus-amb" value="' + esc(state.musAmbient) + '" placeholder="Auto-synth harmonic ambient stem" />',
          '    </label>',
          '    <label class="df-ag-field">Suspense Loop Stem (optional path)',
          '      <input type="text" id="df-ag-mus-sus" value="' + esc(state.musSuspense) + '" placeholder="Auto-synth suspense pulse stem" />',
          '    </label>',
          '    <label class="df-ag-field">Combat Loop Stem (optional path)',
          '      <input type="text" id="df-ag-mus-cmb" value="' + esc(state.musCombat) + '" placeholder="Auto-synth combat riff stem" />',
          '    </label>',
          '    <label class="df-ag-field">Boss Loop Stem (optional path)',
          '      <input type="text" id="df-ag-mus-bos" value="' + esc(state.musBoss) + '" placeholder="Auto-synth boss ostinato stem" />',
          '    </label>',
          '  </div>',
          state.musOut ? ('<pre class="df-ag-pre">' + esc(JSON.stringify(state.musOut, null, 2)) + '</pre>') : '',
          '</div>'
        ].join('\n');
      } else {
        panel = [
          '<div class="df-ag-card">',
          '  <div class="df-ag-card-hdr">',
          '    <div>',
          '      <h3 class="df-ag-title">Zero-Cloud Phoneme Lip-Sync Facial .bmd6anim VO Baker</h3>',
          '      <p class="df-ag-sub">Extracts 30 fps RMS + ZCR + formant band energy aligned with transcript vowels/bilabials/fricatives into R1 .bmd6anim + VO .bnk.</p>',
          '    </div>',
          '    <button type="button" class="btn st-btn primary" id="df-ag-bake-vo">Bake Facial .bmd6anim & VO Bank</button>',
          '  </div>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">VO Clip Name',
          '      <input type="text" id="df-ag-vo-name" value="' + esc(state.voName) + '" />',
          '    </label>',
          '    <label class="df-ag-field">Voice Audio (.wav / .ogg / .flac)',
          '      <input type="text" id="df-ag-vo-in" value="' + esc(state.voInput) + '" placeholder="Blank = multi-syllable synthetic VO" />',
          '    </label>',
          '    <label class="df-ag-field">Target Facial .bmd6skl (optional)',
          '      <input type="text" id="df-ag-vo-skl" value="' + esc(state.voSkel) + '" placeholder="Blank = auto 8-joint facial .bmd6skl" />',
          '    </label>',
          '  </div>',
          '  <label class="df-ag-field">Dialogue Transcript (Phoneme Viseme Alignment)',
          '    <textarea id="df-ag-vo-txt" rows="2">' + esc(state.voTranscript) + '</textarea>',
          '  </label>',
          '  <div class="df-ag-env-box">',
          renderVisemeSvg(state.voOut && state.voOut.envelope),
          '  </div>',
          state.voOut ? ('<pre class="df-ag-pre">' + esc(JSON.stringify({
            anim_rel: state.voOut.anim_rel,
            skeleton_rel: state.voOut.skeleton_rel,
            bnk_rel: state.voOut.bnk_rel,
            play_event: state.voOut.play_event,
            num_frames: state.voOut.num_frames,
            voiced_frames: state.voOut.voiced_frames,
            silent_frames: state.voOut.silent_frames,
            vo_trigger_frame: state.voOut.vo_trigger_frame
          }, null, 2)) + '</pre>') : '',
          '</div>'
        ].join('\n');
      }

      el.innerHTML = '<div class="df-ag-wrap"><div class="df-ag-nav">' + tabsHtml +
        '</div><div class="df-ag-body">' + panel + '</div></div>';
      bindEvents();
    }

    function syncEventTable() {
      var tbody = el.querySelector('#df-ag-ev-tbody');
      if (!tbody) return;
      var trs = tbody.querySelectorAll('tr[data-idx]');
      trs.forEach(function (tr) {
        var idx = Number(tr.getAttribute('data-idx'));
        if (!state.events[idx]) return;
        state.events[idx].stem = tr.querySelector('[data-f="stem"]').value;
        state.events[idx].clip = tr.querySelector('[data-f="clip"]').value;
        state.events[idx].mode = tr.querySelector('[data-f="mode"]').value;
        state.events[idx].vol = tr.querySelector('[data-f="vol"]').value;
        state.events[idx].dist = tr.querySelector('[data-f="dist"]').value;
      });
      var bn = el.querySelector('#df-ag-bank-name');
      if (bn) state.bankName = bn.value;
    }

    function bindEvents() {
      el.querySelectorAll('[data-ag-tab]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncEventTable();
          state.tab = btn.getAttribute('data-ag-tab');
          render();
        });
      });

      var addEv = el.querySelector('#df-ag-add-ev');
      if (addEv) {
        addEv.addEventListener('click', function () {
          syncEventTable();
          state.events.push({ stem: 'sfx_' + (state.events.length + 1), clip: '', mode: 'random', vol: '0.0', dist: '40.0', loop: false });
          render();
        });
      }

      el.querySelectorAll('[data-del-ev]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncEventTable();
          var i = Number(btn.getAttribute('data-del-ev'));
          if (state.events.length > 1) state.events.splice(i, 1);
          render();
        });
      });

      var cookBnk = el.querySelector('#df-ag-cook-bnk');
      if (cookBnk) {
        cookBnk.addEventListener('click', function () {
          syncEventTable();
          var evPayload = state.events.map(function (ev) {
            var clips = ev.clip.split(';').map(function (s) { return s.trim(); }).filter(Boolean);
            return {
              stem: ev.stem,
              variations: clips,
              container_mode: ev.mode,
              volume_db: parseFloat(ev.vol) || 0.0,
              attenuation_max_dist: parseFloat(ev.dist) || 0.0,
              allow_synth: clips.length === 0
            };
          });
          api.callWorkbench('audio', 'cook_soundbank_recipe', {
            bank_name: state.bankName,
            events: evPayload,
            allow_synth: true
          }).then(function (res) {
            if (res && res.ok) {
              state.bnkOut = res.data;
              api.toast('Cooked Wwise v113 soundbank ' + (res.data && res.data.bnk_rel || ''), 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Soundbank cook failed', 'err');
            }
          });
        });
      }

      var runNorm = el.querySelector('#df-ag-run-norm');
      if (runNorm) {
        runNorm.addEventListener('click', function () {
          state.normClip = el.querySelector('#df-ag-norm-clip').value.trim();
          state.normThr = el.querySelector('#df-ag-norm-thr').value.trim();
          state.normMode = el.querySelector('#df-ag-norm-mode').value;
          state.normTarget = el.querySelector('#df-ag-norm-target').value.trim();
          api.callWorkbench('audio', 'normalize_clip', {
            input_path: state.normClip,
            allow_synth: state.normClip.length === 0,
            silence_threshold_db: parseFloat(state.normThr) || -45.0,
            loudness_mode: state.normMode,
            target_db: parseFloat(state.normTarget) || -1.0
          }).then(function (res) {
            if (res && res.ok) {
              state.normOut = res.data;
              api.toast('Normalized clip to 48 kHz + Wwise .wem', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Normalize failed', 'err');
            }
          });
        });
      }

      var cookMus = el.querySelector('#df-ag-cook-mus');
      if (cookMus) {
        cookMus.addEventListener('click', function () {
          state.musName = el.querySelector('#df-ag-mus-name').value.trim();
          state.musAmbient = el.querySelector('#df-ag-mus-amb').value.trim();
          state.musSuspense = el.querySelector('#df-ag-mus-sus').value.trim();
          state.musCombat = el.querySelector('#df-ag-mus-cmb').value.trim();
          state.musBoss = el.querySelector('#df-ag-mus-bos').value.trim();
          api.callWorkbench('audio', 'cook_combat_music', {
            name: state.musName,
            ambient_path: state.musAmbient,
            suspense_path: state.musSuspense,
            combat_path: state.musCombat,
            boss_path: state.musBoss
          }).then(function (res) {
            if (res && res.ok) {
              state.musOut = res.data;
              api.toast('Compiled Dynamic Combat Music bank + Co-op Lua driver', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Combat music compile failed', 'err');
            }
          });
        });
      }

      var openMusLua = el.querySelector('#df-ag-open-mus-lua');
      if (openMusLua) {
        openMusLua.addEventListener('click', function () {
          if (state.musOut && state.musOut.lua_lib_rel && api.openFile) {
            api.openFile(state.musOut.lua_lib_rel);
          }
        });
      }

      var bakeVo = el.querySelector('#df-ag-bake-vo');
      if (bakeVo) {
        bakeVo.addEventListener('click', function () {
          state.voName = el.querySelector('#df-ag-vo-name').value.trim();
          state.voInput = el.querySelector('#df-ag-vo-in').value.trim();
          state.voSkel = el.querySelector('#df-ag-vo-skl').value.trim();
          state.voTranscript = el.querySelector('#df-ag-vo-txt').value;
          api.callWorkbench('audio', 'bake_lipsync_vo', {
            name: state.voName,
            input_path: state.voInput,
            skeleton_path: state.voSkel,
            transcript: state.voTranscript,
            synthesize_demo_vo: state.voInput.length === 0
          }).then(function (res) {
            if (res && res.ok) {
              state.voOut = res.data;
              api.toast('Baked 30 fps facial .bmd6anim + VO bank', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Lip-sync bake failed', 'err');
            }
          });
        });
      }
    }

    render();
  }

  /* =========================================================================
   * WORKBENCH 6: GAMEPLAY (Stock 263-Decl Diff, Companion/Scene & .dfkit.json)
   * ========================================================================= */
  function mountGameplay(el, api) {
    if (!el) return;
    ensureStyles();

    var defaultBase = [
      '{',
      '\tedit = {',
      '\t\thealth = 150;',
      '\t\tmass = 120;',
      '\t\twalkSpeed = 240;',
      '\t\tfov = 110;',
      '\t\tisSolid = true;',
      '\t\tallowFriendlyFireDamage = false;',
      '\t}',
      '}'
    ].join('\n');

    var defaultEdited = [
      '{',
      '\tedit = {',
      '\t\thealth = 320;',
      '\t\tmass = 120;',
      '\t\twalkSpeed = 300;',
      '\t\tfov = 110;',
      '\t\tisSolid = true;',
      '\t\tallowFriendlyFireDamage = false;',
      '\t}',
      '}'
    ].join('\n');

    var state = {
      tab: 'diff',
      presets: [],
      stockName: 'snapmaps/props/new/barrel01',
      stockResPath: '',
      targetRel: 'entities/custom_imp.decl',
      baseText: defaultBase,
      editedText: defaultEdited,
      diffOut: null,
      sceneName: 'breach_intro',
      compName: 'vega_guard',
      compBase: 'snapmaps/props/new/barrel01',
      compHp: '850',
      compFollow: '180',
      beats: [
        { actor: 'vega_guard', anim: 'idle', vo_event: '', subtitle: 'Squad linked on host authority.', duration_s: '0.7', x: '410', y: '80', z: '0' },
        { actor: 'vega_guard', anim: 'talk', vo_event: '', subtitle: 'Advancing to breach position.', duration_s: '0.9', x: '490', y: '110', z: '0' }
      ],
      sceneOut: null,
      kitName: 'mystery_box_kit',
      kitDesc: 'Portable self-contained gameplay prefab kit (decls + co-op Lua + Wwise .bnk)',
      kitOutPath: '.studio/kits/mystery_box_kit.dfkit.json',
      kitInPath: '.studio/kits/mystery_box_kit.dfkit.json',
      kitOverrides: '{"health": 1200}',
      kitResult: null
    };

    function render() {
      var navHtml = [
        ['diff', 'Stock 263-Decl Minimal Diff'],
        ['scene', 'Friendly Companion & Scene Choreographer'],
        ['kit', 'Prefab-Mod Kits (.dfkit.json)']
      ].map(function (t) {
        return '<button type="button" class="df-ag-tab' + (state.tab === t[0] ? ' active' : '') +
          '" data-gp-tab="' + t[0] + '">' + esc(t[1]) + '</button>';
      }).join('');

      var body = '';
      if (state.tab === 'diff') {
        var presetOpts = '<option value="">-- Quick Stock Preset --</option>' +
          state.presets.map(function (p) {
            return '<option value="' + esc(p.id) + '">' + esc(p.label) + '</option>';
          }).join('');
        var changedBadges = '';
        if (state.diffOut && Array.isArray(state.diffOut.changed_keys)) {
          changedBadges = '<div class="df-ag-row">' +
            '<span class="df-ag-badge">Changed: ' + state.diffOut.changed_count + '</span>' +
            '<span class="df-ag-badge">Pruned Unchanged: ' + state.diffOut.unchanged_count + '</span>' +
            state.diffOut.changed_keys.map(function (ck) {
              var kp = typeof ck === 'string' ? ck : ck.key_path;
              return '<span class="df-ag-badge">' + esc(kp) + '</span>';
            }).join('') +
          '</div>';
        }
        body = [
          '<div class="df-ag-card">',
          '  <div class="df-ag-card-hdr">',
          '    <div>',
          '      <h3 class="df-ag-title">Stock 263-Decl Minimal CST Override Generator</h3>',
          '      <p class="df-ag-sub">Diffs edited decl trees against DOOM 2016 stock bases and writes minimal inherit + delta keys via comment-preserving 3-way CST merge.</p>',
          '    </div>',
          '    <div class="df-ag-row">',
          '      <button type="button" class="btn st-btn" id="df-gp-run-diff">Preview Minimal Diff</button>',
          '      <button type="button" class="btn st-btn primary" id="df-gp-save-diff">Save Override (3-Way CST)</button>',
          '    </div>',
          '  </div>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Load Template Preset',
          '      <select id="df-gp-preset">' + presetOpts + '</select>',
          '    </label>',
          '    <label class="df-ag-field">Inherit Stock Parent Decl',
          '      <input type="text" id="df-gp-stock-name" value="' + esc(state.stockName) + '" />',
          '    </label>',
          '    <label class="df-ag-field">Target Mod Output Path',
          '      <input type="text" id="df-gp-target-rel" value="' + esc(state.targetRel) + '" />',
          '    </label>',
          '  </div>',
          '  <div class="df-ag-split">',
          '    <label class="df-ag-field">Base Stock Decl',
          '      <textarea class="mono" id="df-gp-base-txt" rows="9">' + esc(state.baseText) + '</textarea>',
          '    </label>',
          '    <label class="df-ag-field">Edited Decl Values',
          '      <textarea class="mono" id="df-gp-edit-txt" rows="9">' + esc(state.editedText) + '</textarea>',
          '    </label>',
          '  </div>',
          changedBadges,
          state.diffOut && state.diffOut.minimal_decl_text
            ? ('<pre class="df-ag-pre">' + esc(state.diffOut.minimal_decl_text) + '</pre>') : '',
          '</div>'
        ].join('\n');
      } else if (state.tab === 'scene') {
        var beatRows = state.beats.map(function (b, idx) {
          return '<tr data-bidx="' + idx + '">' +
            '<td><input type="text" data-bf="actor" value="' + esc(b.actor) + '" /></td>' +
            '<td><input type="text" data-bf="anim" value="' + esc(b.anim) + '" /></td>' +
            '<td><input type="text" data-bf="vo_event" value="' + esc(b.vo_event) + '" placeholder="play_vo_line" /></td>' +
            '<td><input type="text" data-bf="subtitle" value="' + esc(b.subtitle) + '" /></td>' +
            '<td><input type="text" data-bf="duration_s" value="' + esc(b.duration_s) + '" /></td>' +
            '<td><button type="button" class="btn st-btn" data-del-beat="' + idx + '">Remove</button></td>' +
          '</tr>';
        }).join('');
        body = [
          '<div class="df-ag-card">',
          '  <div class="df-ag-card-hdr">',
          '    <div>',
          '      <h3 class="df-ag-title">Friendly AI Companion & Multi-Actor Co-op Scene Choreographer</h3>',
          '      <p class="df-ag-sub">Emits TEAM_ONE companion entityDef + Host-authoritative 2-peer co-op follow/combat AI and synchronized multi-actor beat cues.</p>',
          '    </div>',
          '    <div class="df-ag-row">',
          '      <button type="button" class="btn st-btn" id="df-gp-add-beat">+ Add Beat</button>',
          '      <button type="button" class="btn st-btn primary" id="df-gp-cook-scene">Cook Companion & Scene Lua</button>',
          '    </div>',
          '  </div>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Scene Name',
          '      <input type="text" id="df-gp-scene-name" value="' + esc(state.sceneName) + '" />',
          '    </label>',
          '    <label class="df-ag-field">Companion Entity Name',
          '      <input type="text" id="df-gp-comp-name" value="' + esc(state.compName) + '" />',
          '    </label>',
          '    <label class="df-ag-field">Companion Health',
          '      <input type="text" id="df-gp-comp-hp" value="' + esc(state.compHp) + '" />',
          '    </label>',
          '    <label class="df-ag-field">Follow Radius (units)',
          '      <input type="text" id="df-gp-comp-follow" value="' + esc(state.compFollow) + '" />',
          '    </label>',
          '  </div>',
          '  <table class="df-ag-table">',
          '    <thead><tr><th>Actor</th><th>Anim</th><th>VO Event</th><th>HUD Subtitle</th><th>Dur (s)</th><th></th></tr></thead>',
          '    <tbody id="df-gp-beat-tbody">' + beatRows + '</tbody>',
          '  </table>',
          state.sceneOut ? ('<pre class="df-ag-pre">' + esc(JSON.stringify(state.sceneOut, null, 2)) + '</pre>') : '',
          '</div>'
        ].join('\n');
      } else {
        body = [
          '<div class="df-ag-split">',
          '  <div class="df-ag-card">',
          '    <h3 class="df-ag-title">Export Self-Contained .dfkit.json</h3>',
          '    <p class="df-ag-sub">Bundles decls, co-op Lua scripts, and Base64 binary .bnk/.bmd6 assets into one portable file.</p>',
          '    <label class="df-ag-field">Kit Identifier',
          '      <input type="text" id="df-gp-kit-name" value="' + esc(state.kitName) + '" />',
          '    </label>',
          '    <label class="df-ag-field">Description',
          '      <input type="text" id="df-gp-kit-desc" value="' + esc(state.kitDesc) + '" />',
          '    </label>',
          '    <label class="df-ag-field">Output .dfkit.json Path',
          '      <input type="text" id="df-gp-kit-out" value="' + esc(state.kitOutPath) + '" />',
          '    </label>',
          '    <div><button type="button" class="btn st-btn primary" id="df-gp-export-kit">Export .dfkit.json</button></div>',
          '  </div>',
          '  <div class="df-ag-card">',
          '    <h3 class="df-ag-title">1-Click Import & Salt Rebind .dfkit.json</h3>',
          '    <p class="df-ag-sub">Instantiates any .dfkit.json into the active mod with automatic 8-char salt rebinding and 3-way CST merge.</p>',
          '    <label class="df-ag-field">Source .dfkit.json Path',
          '      <input type="text" id="df-gp-kit-in" value="' + esc(state.kitInPath) + '" />',
          '    </label>',
          '    <label class="df-ag-field">Parameter Overrides (JSON)',
          '      <textarea class="mono" id="df-gp-kit-ovr" rows="3">' + esc(state.kitOverrides) + '</textarea>',
          '    </label>',
          '    <div><button type="button" class="btn st-btn primary" id="df-gp-import-kit">Import & Rebind into Mod</button></div>',
          '  </div>',
          '</div>',
          state.kitResult ? ('<div class="df-ag-card"><pre class="df-ag-pre">' + esc(JSON.stringify(state.kitResult, null, 2)) + '</pre></div>') : ''
        ].join('\n');
      }

      el.innerHTML = '<div class="df-ag-wrap"><div class="df-ag-nav">' + navHtml +
        '</div><div class="df-ag-body">' + body + '</div></div>';
      bindGameplayEvents();
    }

    function syncBeats() {
      var tbody = el.querySelector('#df-gp-beat-tbody');
      if (!tbody) return;
      tbody.querySelectorAll('tr[data-bidx]').forEach(function (tr) {
        var i = Number(tr.getAttribute('data-bidx'));
        if (!state.beats[i]) return;
        state.beats[i].actor = tr.querySelector('[data-bf="actor"]').value;
        state.beats[i].anim = tr.querySelector('[data-bf="anim"]').value;
        state.beats[i].vo_event = tr.querySelector('[data-bf="vo_event"]').value;
        state.beats[i].subtitle = tr.querySelector('[data-bf="subtitle"]').value;
        state.beats[i].duration_s = tr.querySelector('[data-bf="duration_s"]').value;
      });
    }

    function bindGameplayEvents() {
      el.querySelectorAll('[data-gp-tab]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncBeats();
          state.tab = btn.getAttribute('data-gp-tab');
          render();
        });
      });

      var presetSel = el.querySelector('#df-gp-preset');
      if (presetSel) {
        presetSel.addEventListener('change', function () {
          var pid = presetSel.value;
          var found = state.presets.find(function (p) { return p.id === pid; });
          if (found) {
            state.stockName = found.stock_name;
            state.targetRel = found.target_rel;
            state.baseText = found.base_text;
            state.editedText = found.base_text;
            render();
          }
        });
      }

      function readDiffInputs() {
        var sn = el.querySelector('#df-gp-stock-name');
        var tr = el.querySelector('#df-gp-target-rel');
        var bt = el.querySelector('#df-gp-base-txt');
        var et = el.querySelector('#df-gp-edit-txt');
        if (sn) state.stockName = sn.value.trim();
        if (tr) state.targetRel = tr.value.trim();
        if (bt) state.baseText = bt.value;
        if (et) state.editedText = et.value;
      }

      var runDiff = el.querySelector('#df-gp-run-diff');
      if (runDiff) {
        runDiff.addEventListener('click', function () {
          readDiffInputs();
          api.callWorkbench('gameplay', 'diff_stock_decl', {
            stock_decl_name: state.stockName,
            base_decl_text: state.baseText,
            edited_decl_text: state.editedText,
            include_inherit: state.stockName.length > 0
          }).then(function (res) {
            if (res && res.ok) {
              state.diffOut = res.data;
              render();
            } else {
              api.toast((res && res.error) || 'Decl CST diff failed', 'err');
            }
          });
        });
      }

      var saveDiff = el.querySelector('#df-gp-save-diff');
      if (saveDiff) {
        saveDiff.addEventListener('click', function () {
          readDiffInputs();
          api.callWorkbench('gameplay', 'save_decl_override', {
            stock_decl_name: state.stockName,
            target_rel_path: state.targetRel,
            base_decl_text: state.baseText,
            edited_decl_text: state.editedText,
            include_inherit: state.stockName.length > 0
          }).then(function (res) {
            if (res && res.ok) {
              state.diffOut = res.data;
              api.toast('Saved minimal override ' + state.targetRel, 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Save override failed', 'err');
            }
          });
        });
      }

      var addBeat = el.querySelector('#df-gp-add-beat');
      if (addBeat) {
        addBeat.addEventListener('click', function () {
          syncBeats();
          state.beats.push({ actor: state.compName, anim: 'idle', vo_event: '', subtitle: 'Next beat mark.', duration_s: '0.8', x: '520', y: '80', z: '0' });
          render();
        });
      }

      el.querySelectorAll('[data-del-beat]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncBeats();
          var i = Number(btn.getAttribute('data-del-beat'));
          if (state.beats.length > 1) state.beats.splice(i, 1);
          render();
        });
      });

      var cookScene = el.querySelector('#df-gp-cook-scene');
      if (cookScene) {
        cookScene.addEventListener('click', function () {
          syncBeats();
          state.sceneName = el.querySelector('#df-gp-scene-name').value.trim();
          state.compName = el.querySelector('#df-gp-comp-name').value.trim();
          state.compHp = el.querySelector('#df-gp-comp-hp').value.trim();
          state.compFollow = el.querySelector('#df-gp-comp-follow').value.trim();
          api.callWorkbench('gameplay', 'cook_companion_scene', {
            name: state.sceneName,
            companion_name: state.compName,
            health: parseInt(state.compHp, 10) || 850,
            follow_distance: parseFloat(state.compFollow) || 180.0,
            beats: state.beats.map(function (b) {
              return {
                actor: b.actor,
                anim: b.anim,
                vo_event: b.vo_event,
                subtitle: b.subtitle,
                duration_s: parseFloat(b.duration_s) || 0.75
              };
            })
          }).then(function (res) {
            if (res && res.ok) {
              state.sceneOut = res.data;
              api.toast('Cooked Companion & Co-op Scene Choreography', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Cook companion scene failed', 'err');
            }
          });
        });
      }

      var expKit = el.querySelector('#df-gp-export-kit');
      if (expKit) {
        expKit.addEventListener('click', function () {
          state.kitName = el.querySelector('#df-gp-kit-name').value.trim();
          state.kitDesc = el.querySelector('#df-gp-kit-desc').value.trim();
          state.kitOutPath = el.querySelector('#df-gp-kit-out').value.trim();
          api.callWorkbench('gameplay', 'export_prefab_kit', {
            kit_name: state.kitName,
            description: state.kitDesc,
            out_kit_path: state.kitOutPath
          }).then(function (res) {
            if (res && res.ok) {
              state.kitResult = res.data;
              state.kitInPath = state.kitOutPath;
              api.toast('Exported self-contained .dfkit.json', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Kit export failed', 'err');
            }
          });
        });
      }

      var impKit = el.querySelector('#df-gp-import-kit');
      if (impKit) {
        impKit.addEventListener('click', function () {
          state.kitInPath = el.querySelector('#df-gp-kit-in').value.trim();
          state.kitOverrides = el.querySelector('#df-gp-kit-ovr').value.trim();
          var ovr = {};
          if (state.kitOverrides) {
            try { ovr = JSON.parse(state.kitOverrides); } catch (_e) {
              api.toast('Parameter Overrides must be valid JSON', 'warn');
              return;
            }
          }
          api.callWorkbench('gameplay', 'import_prefab_kit', {
            kit_path: state.kitInPath,
            param_overrides: ovr
          }).then(function (res) {
            if (res && res.ok) {
              state.kitResult = res.data;
              api.toast('Imported & salt-rebound .dfkit.json into active mod', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Kit import failed', 'err');
            }
          });
        });
      }
    }

    render();
    if (api && api.callWorkbench) {
      api.callWorkbench('gameplay', 'list_stock_presets', {}).then(function (res) {
        if (res && res.ok && res.data && Array.isArray(res.data.presets)) {
          state.presets = res.data.presets;
          render();
        }
      });
    }
  }

  window.DfWorkbenches.audio = { mount: mountAudio };
  window.DfWorkbenches.gameplay = { mount: mountGameplay };
})();
