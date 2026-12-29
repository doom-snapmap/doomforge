/* wb_audio_gameplay.js -- Audio Workbench ("audio") and Gameplay & Overrides Workbench ("gameplay").
 * Pure 7-bit ASCII. Zero hardcoded theme colors. Flat hairline .st-section layout.
 */
(function () {
  'use strict';

  window.DfWorkbenches = window.DfWorkbenches || {};

  function ensureStyles() {
    if (document.getElementById('df-wb-ag-styles')) return;
    var st = document.createElement('style');
    st.id = 'df-wb-ag-styles';
    st.textContent = [
      '.df-ag-wrap { display:flex; flex-direction:column; min-width:0; color:var(--text); }',
      '.df-ag-grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; }',
      '.df-ag-field { display:flex; flex-direction:column; gap:3px; font-size:11px; color:var(--muted); min-width:0; }',
      '.df-ag-field input, .df-ag-field select, .df-ag-field textarea { width:100%; min-width:0; }',
      '.df-ag-field input, .df-ag-field select { height:26px; }',
      '.df-ag-field textarea.mono, .df-ag-pre { font-family:Consolas, "Courier New", monospace; font-size:11px; line-height:1.45; }',
      '.df-ag-row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }',
      '.df-ag-split { display:grid; grid-template-columns:1fr 1fr; gap:10px; }',
      '.df-ag-pre { background:var(--panel2); border-left:2px solid var(--border2); padding:8px; margin:0; white-space:pre-wrap; max-height:200px; overflow:auto; color:var(--text); }',
      '.df-ag-actions { display:flex; align-items:center; justify-content:flex-end; gap:8px; flex-wrap:wrap; padding-top:4px; }',
      '.df-ag-wrap .p7-modetab { padding:0 7px; gap:4px; font-size:11px; }'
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
      return '<div class="st-note">Bake a voice line to preview 30 fps jaw and lip motion curves.</div>';
    }
    var w = 640;
    var h = 112;
    var pad = 8;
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
    return [
      '<svg viewBox="0 0 ' + w + ' ' + h + '" style="width:100%;height:112px;display:block;">',
      '<rect x="0" y="0" width="' + w + '" height="' + h + '" rx="5" fill="var(--field)" stroke="var(--border)" />',
      '<polyline fill="none" stroke="var(--accent)" stroke-width="2" points="' + poly('jaw_open') + '" />',
      '<polyline fill="none" stroke="var(--ok)" stroke-width="1.4" points="' + poly('lip_wide') + '" />',
      '<polyline fill="none" stroke="var(--warnText)" stroke-width="1.4" stroke-dasharray="4,2" points="' + poly('lip_funnel') + '" />',
      '</svg>'
    ].join('');
  }

  /* =========================================================================
   * AUDIO WORKBENCH
   * ========================================================================= */
  function mountAudio(el, api) {
    if (!el) return;
    ensureStyles();

    var aiv = (api && api.initialView) ? String(api.initialView) : '';
    var startAudioTab = 'bnk';
    if (aiv === 'music') startAudioTab = 'music';
    else if (aiv === 'narrative' || aiv === 'dialogue' || aiv === 'codex') startAudioTab = 'narrative';
    else if (aiv === 'dsp' || aiv === 'lipsync') startAudioTab = aiv;

    var openRel = (api && typeof api.getOpenFile === 'function') ? String(api.getOpenFile() || '') : '';
    var openStem = /^(sounds|audio)\//i.test(openRel) ? openRel.slice(openRel.lastIndexOf('/') + 1).replace(/\.[a-z0-9.]+$/i, '') : '';

    var state = {
      tab: startAudioTab,
      bankName: openStem || '',
      events: openStem ? [
        { stem: openStem, clip: '', mode: 'random', vol: '0.0', dist: '40.0' }
      ] : [],
      normClip: '',
      normThr: '-45.0',
      normMode: 'peak',
      normTarget: '-1.0',
      normOut: null,
      musName: openStem || '',
      musAmbient: '',
      musSuspense: '',
      musCombat: '',
      musBoss: '',
      musOut: null,
      voName: openStem || '',
      voInput: '',
      voSkel: '',
      voTranscript: '',
      voOut: null,
      bnkOut: null
    };

    function render() {
      var tabsHtml = [
        ['bnk',       'Soundbanks',       'volume-2'],
        ['dsp',       'Cleanup',          'sliders'],
        ['music',     'Combat Music',     'activity'],
        ['narrative', 'Dialogue & Codex', 'megaphone'],
        ['lipsync',   'Lip-Sync',         'circle-play']
      ].map(function (t) {
        return '<button type="button" class="p7-modetab' + (state.tab === t[0] ? ' active' : '') +
          '" data-ag-tab="' + t[0] + '"><svg class="ui-icon" aria-hidden="true"><use href="#icon-' + t[2] + '"></use></svg><span>' + esc(t[1]) + '</span></button>';
      }).join('');

      var panel = '';
      if (state.tab === 'bnk') {
        var rowsHtml = state.events.map(function (ev, idx) {
          return '<tr data-idx="' + idx + '">' +
            '<td><input type="text" class="mono" data-f="stem" value="' + esc(ev.stem) + '" placeholder="event_name"></td>' +
            '<td><input type="text" class="mono" data-f="clip" value="' + esc(ev.clip) + '" placeholder=".wav / .ogg / .flac"></td>' +
            '<td><select data-f="mode">' +
              '<option value="random"' + (ev.mode === 'random' ? ' selected' : '') + '>Random</option>' +
              '<option value="sequence"' + (ev.mode === 'sequence' ? ' selected' : '') + '>Sequence</option>' +
            '</select></td>' +
            '<td><input type="text" class="mono" data-f="vol" value="' + esc(ev.vol) + '" style="width:54px;"></td>' +
            '<td><input type="text" class="mono" data-f="dist" value="' + esc(ev.dist) + '" style="width:58px;"></td>' +
            '<td><button type="button" class="btn st-btn small danger" data-del-ev="' + idx + '">Remove</button></td>' +
          '</tr>';
        }).join('');

        panel = [
          '<div class="st-section">',
          '  <div class="st-section-head">',
          '    <h3 class="st-section-title">Soundbank &amp; Playback Events</h3>',
          '    <button type="button" class="btn st-btn small" id="df-ag-add-ev">Add Event</button>',
          '  </div>',
          '  <div class="df-ag-field" style="max-width:260px;">',
          '    <label for="df-ag-bank-name">Soundbank Name</label>',
          '    <input type="text" class="mono" id="df-ag-bank-name" value="' + esc(state.bankName) + '">',
          '  </div>',
          '  <table class="df-flat-table">',
          '    <thead><tr><th>Event</th><th>Audio Files (; separated)</th><th>Order</th><th>dB</th><th>Range</th><th></th></tr></thead>',
          '    <tbody id="df-ag-ev-tbody">' + rowsHtml + '</tbody>',
          '  </table>',
          state.bnkOut ? ('<pre class="df-ag-pre">' + esc(JSON.stringify(state.bnkOut, null, 2)) + '</pre>') : '',
          '  <div class="df-ag-actions">',
          '    <button type="button" class="btn st-btn primary" id="df-ag-cook-bnk">Cook Soundbank</button>',
          '  </div>',
          '</div>'
        ].join('\n');
      } else if (state.tab === 'dsp') {
        panel = [
          '<div class="st-section">',
          '  <div class="st-section-head"><h3 class="st-section-title">Silence Trim &amp; Loudness Normalization</h3></div>',
          '  <p class="st-note">Trims leading and trailing silence, resamples to 48 kHz, and normalizes loudness.</p>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Input Audio (.wav, .ogg, .flac)',
          '      <input type="text" class="mono" id="df-ag-norm-clip" value="' + esc(state.normClip) + '" placeholder="Leave blank for test tone">',
          '    </label>',
          '    <label class="df-ag-field">Silence Threshold (dBFS)',
          '      <input type="text" class="mono" id="df-ag-norm-thr" value="' + esc(state.normThr) + '">',
          '    </label>',
          '    <label class="df-ag-field">Loudness Mode',
          '      <select id="df-ag-norm-mode">',
          '        <option value="peak"' + (state.normMode === 'peak' ? ' selected' : '') + '>Peak Level</option>',
          '        <option value="rms"' + (state.normMode === 'rms' ? ' selected' : '') + '>Average RMS</option>',
          '      </select>',
          '    </label>',
          '    <label class="df-ag-field">Target Level (dBFS)',
          '      <input type="text" class="mono" id="df-ag-norm-target" value="' + esc(state.normTarget) + '">',
          '    </label>',
          '  </div>',
          state.normOut ? ('<pre class="df-ag-pre">' + esc(JSON.stringify(state.normOut, null, 2)) + '</pre>') : '',
          '  <div class="df-ag-actions">',
          '    <button type="button" class="btn st-btn primary" id="df-ag-run-norm">Normalize Clip</button>',
          '  </div>',
          '</div>'
        ].join('\n');
      } else if (state.tab === 'music' && window.DoomforgeFrontierStudios) {
        panel = '<div id="df-ag-p8-music-host"></div>';
      } else if (state.tab === 'narrative' && window.DoomforgeFrontierStudios) {
        panel = '<div id="df-ag-p8-narrative-host"></div>';
      } else if (state.tab === 'music') {
        panel = [
          '<div class="st-section">',
          '  <div class="st-section-head"><h3 class="st-section-title">Dynamic Combat Music</h3></div>',
          '  <p class="st-note">Builds looping music stems (ambient, suspense, combat, boss) and a co-op threat controller script.</p>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Music Set Name<input type="text" class="mono" id="df-ag-mus-name" value="' + esc(state.musName) + '"></label>',
          '    <label class="df-ag-field">Ambient Loop<input type="text" class="mono" id="df-ag-mus-amb" value="' + esc(state.musAmbient) + '" placeholder="Optional audio path"></label>',
          '    <label class="df-ag-field">Suspense Loop<input type="text" class="mono" id="df-ag-mus-sus" value="' + esc(state.musSuspense) + '" placeholder="Optional audio path"></label>',
          '    <label class="df-ag-field">Combat Loop<input type="text" class="mono" id="df-ag-mus-cmb" value="' + esc(state.musCombat) + '" placeholder="Optional audio path"></label>',
          '    <label class="df-ag-field">Boss Loop<input type="text" class="mono" id="df-ag-mus-bos" value="' + esc(state.musBoss) + '" placeholder="Optional audio path"></label>',
          '  </div>',
          state.musOut ? ('<pre class="df-ag-pre">' + esc(JSON.stringify(state.musOut, null, 2)) + '</pre>') : '',
          '  <div class="df-ag-actions">',
          state.musOut && state.musOut.lua_lib_rel ? ('<button type="button" class="btn st-btn" id="df-ag-open-mus-lua">Open Script</button>') : '',
          '    <button type="button" class="btn st-btn primary" id="df-ag-cook-mus">Compile Music</button>',
          '  </div>',
          '</div>'
        ].join('\n');
      } else {
        panel = [
          '<div class="st-section">',
          '  <div class="st-section-head"><h3 class="st-section-title">Voice Line &amp; Facial Lip-Sync</h3></div>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Voice Clip Name<input type="text" class="mono" id="df-ag-vo-name" value="' + esc(state.voName) + '"></label>',
          '    <label class="df-ag-field">Audio File<input type="text" class="mono" id="df-ag-vo-in" value="' + esc(state.voInput) + '" placeholder="Optional .wav / .ogg"></label>',
          '    <label class="df-ag-field">Target Facial Skeleton<input type="text" class="mono" id="df-ag-vo-skl" value="' + esc(state.voSkel) + '" placeholder="Optional .bmd6skl"></label>',
          '  </div>',
          '  <label class="df-ag-field">Spoken Dialogue Transcript',
          '    <textarea id="df-ag-vo-txt" rows="2">' + esc(state.voTranscript) + '</textarea>',
          '  </label>',
          renderVisemeSvg(state.voOut && state.voOut.envelope),
          '  <div class="df-ag-actions">',
          '    <button type="button" class="btn st-btn primary" id="df-ag-bake-vo">Bake Lip-Sync</button>',
          '  </div>',
          '</div>'
        ].join('\n');
      }

      el.innerHTML = '<div class="df-ag-wrap"><div class="p7-modebar" role="tablist">' + tabsHtml +
        '</div>' + panel + '</div>';
      if (window.DoomforgeFrontierStudios) {
        var mh = el.querySelector('#df-ag-p8-music-host');
        if (mh) window.DoomforgeFrontierStudios.mountStudio4Music(mh, api);
        var nh = el.querySelector('#df-ag-p8-narrative-host');
        if (nh) window.DoomforgeFrontierStudios.mountStudio4Narrative(nh, api);
      }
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
          state.events.push({ stem: 'sfx_' + (state.events.length + 1), clip: '', mode: 'random', vol: '0.0', dist: '40.0' });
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
              api.toast('Cooked soundbank ' + ((res.data && res.data.bnk_rel) || state.bankName), 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Soundbank cook failed.', 'err');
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
              api.toast('Normalized audio clip.', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Normalize failed.', 'err');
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
              api.toast('Compiled combat music set.', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Music compile failed.', 'err');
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
              api.toast('Baked facial lip-sync animation and voice bank.', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Lip-sync bake failed.', 'err');
            }
          });
        });
      }
    }

    render();
  }

  /* =========================================================================
   * GAMEPLAY WORKBENCH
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
      '\t\tisSolid = true;',
      '\t}',
      '}'
    ].join('\n');

    var defaultEdited = [
      '{',
      '\tedit = {',
      '\t\thealth = 320;',
      '\t\tmass = 120;',
      '\t\twalkSpeed = 300;',
      '\t\tisSolid = true;',
      '\t}',
      '}'
    ].join('\n');

    var giv = (api && api.initialView) ? String(api.initialView) : '';
    var startGpTab = 'diff';
    if (giv === 'vehicles' || giv === 'turret' || giv === 'playable') startGpTab = 'vehicles';
    else if (giv === 'director' || giv === 'squadmate' || giv === 'wave') startGpTab = 'director';
    else if (giv === 'kit' || giv === 'prefab_kit') startGpTab = 'kit';
    else if (giv === 'scene') startGpTab = 'scene';

    var state = {
      tab: startGpTab,
      presets: [],
      stockName: 'snapmaps/props/new/barrel01',
      targetRel: 'entities/custom_imp.decl',
      baseText: defaultBase,
      editedText: defaultEdited,
      diffOut: null,
      sceneName: 'breach_intro',
      compName: 'vega_guard',
      compHp: '850',
      compFollow: '180',
      beats: [
        { actor: 'vega_guard', anim: 'idle', vo_event: '', subtitle: 'Squad linked.', duration_s: '0.7' },
        { actor: 'vega_guard', anim: 'talk', vo_event: '', subtitle: 'Advancing to breach.', duration_s: '0.9' }
      ],
      sceneOut: null,
      kitName: 'mystery_box_kit',
      kitDesc: 'Portable gameplay kit (declarations, co-op script, and audio)',
      kitOutPath: '.studio/kits/mystery_box_kit.dfkit.json',
      kitInPath: '.studio/kits/mystery_box_kit.dfkit.json',
      kitOverrides: '{"health": 1200}',
      kitResult: null
    };

    function render() {
      var navHtml = [
        ['diff',     'Overrides',          'sliders'],
        ['vehicles', 'Vehicles & Turrets', 'gamepad-2'],
        ['director', 'Wave Director',      'swords'],
        ['kit',      'Prefab Kits',        'package'],
        ['scene',    'Scenes',             'users']
      ].map(function (t) {
        return '<button type="button" class="p7-modetab' + (state.tab === t[0] ? ' active' : '') +
          '" data-gp-tab="' + t[0] + '"><svg class="ui-icon" aria-hidden="true"><use href="#icon-' + t[2] + '"></use></svg><span>' + esc(t[1]) + '</span></button>';
      }).join('');

      var body = '';
      if (state.tab === 'vehicles' && window.DoomforgeFrontierStudios) {
        body = '<div id="df-gp-p8-veh-host"></div>';
      } else if (state.tab === 'director' && window.DoomforgeFrontierStudios) {
        body = '<div id="df-gp-p8-dir-host"></div>';
      } else if (state.tab === 'kit' && window.DoomforgeFrontierStudios) {
        body = '<div id="df-gp-p8-kit-host"></div>';
      } else if (state.tab === 'diff') {
        var presetOpts = '<option value="">Select Stock Preset...</option>' +
          state.presets.map(function (p) {
            return '<option value="' + esc(p.id) + '">' + esc(p.label) + '</option>';
          }).join('');

        body = [
          '<div class="st-section">',
          '  <div class="st-section-head"><h3 class="st-section-title">Minimal Stock Declaration Override</h3></div>',
          '  <p class="st-note">Compares edited values against a stock declaration and writes only changed keys while preserving comments.</p>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Preset<select id="df-gp-preset">' + presetOpts + '</select></label>',
          '    <label class="df-ag-field">Base Stock Declaration<input type="text" class="mono" id="df-gp-stock-name" value="' + esc(state.stockName) + '"></label>',
          '    <label class="df-ag-field" style="grid-column:span 2;">Output File in Mod<input type="text" class="mono" id="df-gp-target-rel" value="' + esc(state.targetRel) + '"></label>',
          '  </div>',
          '  <div class="df-ag-split">',
          '    <label class="df-ag-field">Base Values<textarea class="mono" id="df-gp-base-txt" rows="7">' + esc(state.baseText) + '</textarea></label>',
          '    <label class="df-ag-field">Edited Values<textarea class="mono" id="df-gp-edit-txt" rows="7">' + esc(state.editedText) + '</textarea></label>',
          '  </div>',
          state.diffOut && state.diffOut.minimal_decl_text
            ? ('<pre class="df-ag-pre">' + esc(state.diffOut.minimal_decl_text) + '</pre>') : '',
          '  <div class="df-ag-actions">',
          '    <button type="button" class="btn st-btn" id="df-gp-run-diff">Preview Changes</button>',
          '    <button type="button" class="btn st-btn primary" id="df-gp-save-diff">Save Override</button>',
          '  </div>',
          '</div>'
        ].join('\n');
      } else if (state.tab === 'scene') {
        var beatRows = state.beats.map(function (b, idx) {
          return '<tr data-bidx="' + idx + '">' +
            '<td><input type="text" class="mono" data-bf="actor" value="' + esc(b.actor) + '"></td>' +
            '<td><input type="text" class="mono" data-bf="anim" value="' + esc(b.anim) + '"></td>' +
            '<td><input type="text" class="mono" data-bf="vo_event" value="' + esc(b.vo_event) + '" placeholder="play_vo"></td>' +
            '<td><input type="text" data-bf="subtitle" value="' + esc(b.subtitle) + '"></td>' +
            '<td><input type="text" class="mono" data-bf="duration_s" value="' + esc(b.duration_s) + '" style="width:52px;"></td>' +
            '<td><button type="button" class="btn st-btn small danger" data-del-beat="' + idx + '">Remove</button></td>' +
          '</tr>';
        }).join('');
        body = [
          '<div class="st-section">',
          '  <div class="st-section-head">',
          '    <h3 class="st-section-title">Friendly Companion &amp; Scene Beats</h3>',
          '    <button type="button" class="btn st-btn small" id="df-gp-add-beat">Add Beat</button>',
          '  </div>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Scene Name<input type="text" class="mono" id="df-gp-scene-name" value="' + esc(state.sceneName) + '"></label>',
          '    <label class="df-ag-field">Companion Name<input type="text" class="mono" id="df-gp-comp-name" value="' + esc(state.compName) + '"></label>',
          '    <label class="df-ag-field">Health<input type="text" class="mono" id="df-gp-comp-hp" value="' + esc(state.compHp) + '"></label>',
          '    <label class="df-ag-field">Follow Distance<input type="text" class="mono" id="df-gp-comp-follow" value="' + esc(state.compFollow) + '"></label>',
          '  </div>',
          '  <table class="df-flat-table">',
          '    <thead><tr><th>Actor</th><th>Clip</th><th>Voice</th><th>Subtitle</th><th>Sec</th><th></th></tr></thead>',
          '    <tbody id="df-gp-beat-tbody">' + beatRows + '</tbody>',
          '  </table>',
          state.sceneOut ? ('<pre class="df-ag-pre">' + esc(JSON.stringify(state.sceneOut, null, 2)) + '</pre>') : '',
          '  <div class="df-ag-actions">',
          '    <button type="button" class="btn st-btn primary" id="df-gp-cook-scene">Cook Companion &amp; Scene</button>',
          '  </div>',
          '</div>'
        ].join('\n');
      } else {
        body = [
          '<div class="st-section">',
          '  <div class="st-section-head"><h3 class="st-section-title">Export Reusable Kit</h3></div>',
          '  <div class="df-ag-grid">',
          '    <label class="df-ag-field">Kit Name<input type="text" class="mono" id="df-gp-kit-name" value="' + esc(state.kitName) + '"></label>',
          '    <label class="df-ag-field">Output Path<input type="text" class="mono" id="df-gp-kit-out" value="' + esc(state.kitOutPath) + '"></label>',
          '  </div>',
          '  <label class="df-ag-field">Description<input type="text" id="df-gp-kit-desc" value="' + esc(state.kitDesc) + '"></label>',
          '  <div class="df-ag-actions">',
          '    <button type="button" class="btn st-btn" id="df-gp-export-kit">Export Kit</button>',
          '  </div>',
          '</div>',

          '<div class="st-section">',
          '  <div class="st-section-head"><h3 class="st-section-title">Import Kit into Active Mod</h3></div>',
          '  <label class="df-ag-field">Kit File Path<input type="text" class="mono" id="df-gp-kit-in" value="' + esc(state.kitInPath) + '"></label>',
          '  <label class="df-ag-field">Property Overrides (JSON)<textarea class="mono" id="df-gp-kit-ovr" rows="2">' + esc(state.kitOverrides) + '</textarea></label>',
          state.kitResult ? ('<pre class="df-ag-pre">' + esc(JSON.stringify(state.kitResult, null, 2)) + '</pre>') : '',
          '  <div class="df-ag-actions">',
          '    <button type="button" class="btn st-btn primary" id="df-gp-import-kit">Import Kit</button>',
          '  </div>',
          '</div>'
        ].join('\n');
      }

      el.innerHTML = '<div class="df-ag-wrap"><div class="p7-modebar" role="tablist">' + navHtml +
        '</div>' + body + '</div>';
      if (window.DoomforgeFrontierStudios) {
        var vh = el.querySelector('#df-gp-p8-veh-host');
        if (vh) window.DoomforgeFrontierStudios.mountStudio1VehicleTurret(vh, api);
        var dh = el.querySelector('#df-gp-p8-dir-host');
        if (dh) window.DoomforgeFrontierStudios.mountStudio6Director(dh, api);
        var kh = el.querySelector('#df-gp-p8-kit-host');
        if (kh) window.DoomforgeFrontierStudios.mountStudio3PrefabKit(kh, api);
      }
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
            if (res && res.ok) { state.diffOut = res.data; render(); }
            else api.toast((res && res.error) || 'Diff failed.', 'err');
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
              api.toast('Saved override ' + state.targetRel, 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Save override failed.', 'err');
            }
          });
        });
      }

      var addBeat = el.querySelector('#df-gp-add-beat');
      if (addBeat) {
        addBeat.addEventListener('click', function () {
          syncBeats();
          state.beats.push({ actor: state.compName, anim: 'idle', vo_event: '', subtitle: 'Next cue.', duration_s: '0.8' });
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
              api.toast('Cooked companion and scene script.', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Scene cook failed.', 'err');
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
              api.toast('Exported prefab kit.', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Kit export failed.', 'err');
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
              api.toast('Property Overrides must be valid JSON.', 'warn');
              return;
            }
          }
          api.callWorkbench('gameplay', 'import_prefab_kit', {
            kit_path: state.kitInPath,
            param_overrides: ovr
          }).then(function (res) {
            if (res && res.ok) {
              state.kitResult = res.data;
              api.toast('Imported kit into active mod.', 'ok');
              render();
            } else {
              api.toast((res && res.error) || 'Kit import failed.', 'err');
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
