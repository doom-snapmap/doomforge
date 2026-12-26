/* wb_hud_bswf.js -- HUD & UI Workbench: Visor HUD & Reticle Layout, Custom Distance-Field
 * Font Baker, and Interactive 3D World Screens.
 * Pure 7-bit ASCII. Styled strictly with studio.css tokens and flat hairline .st-section rows.
 */
(function () {
  'use strict';

  window.DfWorkbenches = window.DfWorkbenches || {};

  var ANCHORS = [
    'top_left', 'top_center', 'top_right',
    'center_left', 'center', 'center_right',
    'bottom_left', 'bottom_center', 'bottom_right'
  ];

  var TELEMETRY_MODES = [
    { id: 'combat_nominal',       label: 'Nominal Combat (100 HP / 75 Armor)' },
    { id: 'low_health_critical',  label: 'Low Health Alert (14 HP)' },
    { id: 'glory_kill_ready',     label: 'Glory Kill Ready' },
    { id: 'chainsaw_low_fuel',    label: 'Low Chainsaw Fuel' },
    { id: 'coop_teammate_downed', label: 'Co-op Teammate Downed' }
  ];

  var RETICLE_STYLES = [
    { id: 'praetor_chevron', label: 'Praetor Tri-Chevron' },
    { id: 'precision_dot',   label: 'Center Precision Dot' },
    { id: 'tactical_cross',  label: 'Tactical Crosshair' },
    { id: 'shotgun_circle',  label: 'Scatter Circle' },
    { id: 'gauss_diamond',   label: 'Siege Diamond' },
    { id: 'hidden',          label: 'Hidden' }
  ];

  var TERMINAL_KINDS = [
    { id: 'security_console', label: 'Security Override Console' },
    { id: 'keypad',           label: '4-Digit Access Keypad' },
    { id: 'arcade_minigame',  label: 'Arcade Cabinet Screen' },
    { id: 'objective_kiosk',  label: 'Objective Status Kiosk' }
  ];

  var rpcChain = Promise.resolve();
  function callWbSerial(api, wbId, action, params) {
    var run = function () {
      return api.callWorkbench(wbId, action, params || {});
    };
    var next = rpcChain.then(run, run);
    rpcChain = next.then(function () {}, function () {});
    return next;
  }

  function unwrapResp(resp) {
    if (!resp) return null;
    if (resp.data && typeof resp.data === 'object') return resp.data;
    if (resp.result && typeof resp.result === 'object') return resp.result;
    return resp;
  }

  function escHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function numVal(el, fallback) {
    if (!el) return fallback;
    var n = parseFloat(el.value);
    return isFinite(n) ? n : fallback;
  }

  function ensureStyles() {
    if (document.getElementById('df-wbhud-styles')) return;
    var st = document.createElement('style');
    st.id = 'df-wbhud-styles';
    st.textContent = [
      '.wbhud-root { display:flex; flex-direction:column; min-width:0; color:var(--text); }',
      '.wbhud-bar { display:flex; align-items:center; gap:6px; flex-wrap:wrap; }',
      '.wbhud-bar select { min-width:130px; flex:1 1 130px; height:26px; }',
      '.wbhud-grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; }',
      '.wbhud-grid-3 { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:8px; }',
      '.wbhud-field { display:flex; flex-direction:column; gap:3px; min-width:0; }',
      '.wbhud-field label { font-size:11px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.wbhud-field input[type=text], .wbhud-field input[type=number], .wbhud-field select { width:100%; height:26px; }',
      '.wbhud-svg { width:100%; height:136px; display:block; background:var(--field); border:1px solid var(--border); border-radius:5px; }',
      '.wbhud-wlist { display:flex; flex-direction:column; gap:4px; max-height:150px; overflow-y:auto; padding:4px 0; border-top:1px solid var(--border); border-bottom:1px solid var(--border); }',
      '.wbhud-wrow { display:grid; grid-template-columns:116px 108px 54px 54px 54px 54px auto; gap:4px; align-items:center; }',
      '.wbhud-wrow input, .wbhud-wrow select { height:24px; font-size:10.5px; padding:1px 5px; min-width:0; }',
      '.wbhud-actions { display:flex; align-items:center; justify-content:flex-end; gap:8px; flex-wrap:wrap; padding-top:6px; }',
      '.wbhud-readout { font-family:Consolas, "Courier New", monospace; font-size:10.5px; padding:6px 8px; border-left:2px solid var(--border2); background:var(--panel2); color:var(--text); white-space:pre-wrap; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function defaultWidgets() {
    return [
      { id: 'objective_tracker', label: 'Mission Directive',      anchor: 'top_left',      binding: 'objective',        offset_x: 10,  offset_y: 10,  w: 276, h: 62,  visor_tilt: true },
      { id: 'compass_strip',     label: 'Visor Compass',          anchor: 'top_center',    binding: 'compass',          offset_x: 0,   offset_y: 8,   w: 420, h: 40,  visor_tilt: true },
      { id: 'coop_roster',       label: 'Squad Status',           anchor: 'top_right',     binding: 'coop_status',      offset_x: -10, offset_y: 10,  w: 268, h: 62,  visor_tilt: true },
      { id: 'weapon_reticle',    label: 'Combat Reticle',         anchor: 'center',        binding: 'reticle',          offset_x: 0,   offset_y: 0,   w: 76,  h: 76,  visor_tilt: false, layer: 1 },
      { id: 'vitals_cluster',    label: 'Health & Armor',         anchor: 'bottom_left',   binding: 'health_armor',     offset_x: 14,  offset_y: -12, w: 344, h: 92,  visor_tilt: true },
      { id: 'ammo_fuel_cluster', label: 'Ammo & Equipment',       anchor: 'bottom_right',  binding: 'ammo_fuel',        offset_x: -14, offset_y: -12, w: 344, h: 92,  visor_tilt: true }
    ];
  }

  function mountHudBswfWorkbench(el, api, defaultTab) {
    if (!el) return;
    ensureStyles();

    if (!api || !api.getModDir || !api.getModDir()) {
      el.innerHTML = '<div class="list-empty">Open or create a mod workspace to author HUDs, custom fonts, and 3D screens.</div>';
      return;
    }

    var uiState = {
      tab: defaultTab || 'hud',
      aspect: '16:9',
      telemetryMode: 'combat_nominal',
      widgets: defaultWidgets(),
      lastLayout: null
    };

    var reticleOpts = RETICLE_STYLES.map(function (r) {
      return '<option value="' + escHtml(r.id) + '">' + escHtml(r.label) + '</option>';
    }).join('');

    var telemOpts = TELEMETRY_MODES.map(function (m) {
      return '<option value="' + escHtml(m.id) + '">' + escHtml(m.label) + '</option>';
    }).join('');

    var termKindOpts = TERMINAL_KINDS.map(function (k) {
      return '<option value="' + escHtml(k.id) + '">' + escHtml(k.label) + '</option>';
    }).join('');

    el.innerHTML =
      '<div class="wbhud-root" data-wb="hud">' +
        '<div class="st-tabs" style="margin-bottom:10px;">' +
          '<button type="button" class="tab active" data-tab="hud">Visor HUD</button>' +
          '<button type="button" class="tab" data-tab="font">Custom Fonts</button>' +
          '<button type="button" class="tab" data-tab="gui">3D Terminals</button>' +
        '</div>' +

        /* ---- Panel 1: Visor HUD & Reticle ---- */
        '<div id="wbhudPaneHud">' +
          '<div class="st-section">' +
            '<div class="wbhud-bar">' +
              '<select id="wbhudSelect" title="HUDs in mod"><option value="">New Visor HUD</option></select>' +
              '<button type="button" class="btn st-btn" id="wbhudOpenDeclBtn">Open Declaration</button>' +
              '<select id="wbhudAspectSel" style="max-width:136px;" title="Preview aspect ratio">' +
                '<option value="16:9">16:9 Widescreen</option>' +
                '<option value="16:10">16:10 Display</option>' +
                '<option value="21:9">21:9 Ultrawide</option>' +
              '</select>' +
            '</div>' +
            '<div class="wbhud-grid">' +
              '<div class="wbhud-field"><label for="wbhudName">HUD Name</label><input type="text" class="mono" id="wbhudName" value="praetor_visor"></div>' +
              '<div class="wbhud-field"><label for="wbhudTitle">Display Title</label><input type="text" id="wbhudTitle" value="Praetor Tactical Visor"></div>' +
              '<div class="wbhud-field"><label for="wbhudReticle">Reticle Style</label><select id="wbhudReticle">' + reticleOpts + '</select></div>' +
              '<div class="wbhud-field"><label for="wbhudTelemSel">Preview Player State</label><select id="wbhudTelemSel">' + telemOpts + '</select></div>' +
            '</div>' +
            '<input type="hidden" id="wbhudYaw" value="11.5"><input type="hidden" id="wbhudCurve" value="0.055">' +
          '</div>' +

          '<div class="st-section">' +
            '<div class="st-section-head">' +
              '<h3 class="st-section-title">Safe-Zone Preview</h3>' +
              '<span class="st-note" id="wbhudHazardBadge">0 clipping issues</span>' +
            '</div>' +
            '<svg class="wbhud-svg" id="wbhudSvg" viewBox="0 0 1920 1080" preserveAspectRatio="xMidYMid meet"></svg>' +
          '</div>' +

          '<div class="st-section">' +
            '<div class="st-section-head">' +
              '<h3 class="st-section-title">Anchored Widgets</h3>' +
              '<button type="button" class="btn st-btn small" id="wbhudAddWidgetBtn">Add Widget</button>' +
            '</div>' +
            '<div class="wbhud-wlist" id="wbhudWidgetList"></div>' +
            '<div class="wbhud-actions">' +
              '<span class="st-note" id="wbhudStatus" style="margin-right:auto;">Ready.</span>' +
              '<button type="button" class="btn st-btn" id="wbhudEvalBtn">Check Layout</button>' +
              '<button type="button" class="btn st-btn" id="wbhudSaveBtn">Save Recipe</button>' +
              '<button type="button" class="btn st-btn primary" id="wbhudCookBtn">Cook HUD</button>' +
            '</div>' +
          '</div>' +
        '</div>' +

        /* ---- Panel 2: Distance-Field Font Baker ---- */
        '<div id="wbhudPaneFont" hidden>' +
          '<div class="st-section">' +
            '<div class="st-section-head"><h3 class="st-section-title">Signed Distance-Field Font Baker</h3></div>' +
            '<p class="st-note">Converts any TrueType or OpenType font into a crisp scalable HUD and terminal font atlas.</p>' +
            '<div class="wbhud-grid-3">' +
              '<div class="wbhud-field"><label for="wbhudFontTtf">Source Font (.ttf, .otf)</label><input type="text" class="mono" id="wbhudFontTtf" value="C:\\Windows\\Fonts\\consola.ttf"></div>' +
              '<div class="wbhud-field"><label for="wbhudFontName">Font Name</label><input type="text" class="mono" id="wbhudFontName" value="uac_mono"></div>' +
              '<div class="wbhud-field"><label for="wbhudFontSize">Point Size &amp; Padding</label>' +
                '<div style="display:flex;gap:4px;">' +
                  '<input type="number" id="wbhudFontSize" value="48" min="8" max="160">' +
                  '<input type="number" id="wbhudFontPad" value="4" min="1" max="16">' +
                '</div>' +
              '</div>' +
            '</div>' +
            '<div class="wbhud-grid">' +
              '<div class="wbhud-field"><label>Character Range</label>' +
                '<div style="display:flex;gap:4px;">' +
                  '<input type="number" id="wbhudFontLo" value="32" min="1">' +
                  '<input type="number" id="wbhudFontHi" value="126" min="32">' +
                '</div>' +
              '</div>' +
              '<div class="wbhud-field"><label for="wbhudFontExtra">Extra Characters</label><input type="text" id="wbhudFontExtra" placeholder="Optional extra glyphs"></div>' +
            '</div>' +
            '<div class="wbhud-readout" id="wbhudFontReadout">Ready to bake distance-field font atlas.</div>' +
            '<div class="wbhud-actions">' +
              '<button type="button" class="btn st-btn" id="wbhudFontInspectBtn">Inspect Font</button>' +
              '<button type="button" class="btn st-btn primary" id="wbhudFontBakeBtn">Bake Font</button>' +
            '</div>' +
          '</div>' +
        '</div>' +

        /* ---- Panel 3: 3D World Terminals ---- */
        '<div id="wbhudPaneGui" hidden>' +
          '<div class="st-section">' +
            '<div class="wbhud-bar">' +
              '<select id="wbhudGuiSelect" title="3D Terminals in mod"><option value="">New 3D Terminal</option></select>' +
              '<button type="button" class="btn st-btn" id="wbhudGuiOpenDeclBtn">Open Entity</button>' +
            '</div>' +
            '<div class="wbhud-grid-3">' +
              '<div class="wbhud-field"><label for="wbhudGuiName">Terminal Name</label><input type="text" class="mono" id="wbhudGuiName" value="uac_console"></div>' +
              '<div class="wbhud-field"><label for="wbhudGuiTitle">Screen Header</label><input type="text" id="wbhudGuiTitle" value="UAC Security Console"></div>' +
              '<div class="wbhud-field"><label for="wbhudGuiKind">Screen Type</label><select id="wbhudGuiKind">' + termKindOpts + '</select></div>' +
            '</div>' +
            '<div class="wbhud-grid-3">' +
              '<div class="wbhud-field"><label>Screen Resolution (px)</label>' +
                '<div style="display:flex;gap:4px;">' +
                  '<input type="number" id="wbhudGuiFw" value="1280">' +
                  '<input type="number" id="wbhudGuiFh" value="720">' +
                '</div>' +
              '</div>' +
              '<div class="wbhud-field"><label>World Size (units)</label>' +
                '<div style="display:flex;gap:4px;">' +
                  '<input type="number" id="wbhudGuiWw" value="48">' +
                  '<input type="number" id="wbhudGuiWh" value="27">' +
                '</div>' +
              '</div>' +
              '<div class="wbhud-field"><label for="wbhudDecompPath">Inspect Compiled Movie</label><input type="text" class="mono" id="wbhudDecompPath" placeholder="movies/uac_console.bswf"></div>' +
            '</div>' +
            '<div class="wbhud-readout" id="wbhudGuiReadout">Compiles an interactive 3D world terminal prop and co-op script.</div>' +
            '<div class="wbhud-actions">' +
              '<button type="button" class="btn st-btn" id="wbhudGuiDecompBtn">Decompile</button>' +
              '<button type="button" class="btn st-btn" id="wbhudGuiSaveBtn">Save Recipe</button>' +
              '<button type="button" class="btn st-btn primary" id="wbhudGuiCookBtn">Cook Terminal</button>' +
            '</div>' +
          '</div>' +
        '</div>' +
      '</div>';

    var q = function (sel) { return el.querySelector(sel); };

    function setTab(tabId) {
      uiState.tab = tabId;
      var tabs = el.querySelectorAll('[data-tab]');
      for (var i = 0; i < tabs.length; ++i) {
        tabs[i].classList.toggle('active', tabs[i].getAttribute('data-tab') === tabId);
      }
      q('#wbhudPaneHud').hidden = (tabId !== 'hud');
      q('#wbhudPaneFont').hidden = (tabId !== 'font');
      q('#wbhudPaneGui').hidden = (tabId !== 'gui');
    }

    var tabBtns = el.querySelectorAll('[data-tab]');
    for (var ti = 0; ti < tabBtns.length; ++ti) {
      tabBtns[ti].addEventListener('click', function () {
        setTab(this.getAttribute('data-tab'));
      });
    }

    function renderWidgetRows() {
      var host = q('#wbhudWidgetList');
      if (!host) return;
      var anchorOptsHtml = function (cur) {
        var s = '';
        for (var i = 0; i < ANCHORS.length; ++i) {
          var a = ANCHORS[i];
          s += '<option value="' + a + '"' + (a === cur ? ' selected' : '') + '>' + a + '</option>';
        }
        return s;
      };
      host.innerHTML = '';
      for (var i = 0; i < uiState.widgets.length; ++i) {
        (function (idx) {
          var w = uiState.widgets[idx];
          var row = document.createElement('div');
          row.className = 'wbhud-wrow';
          row.innerHTML =
            '<input type="text" class="w-id mono" value="' + escHtml(w.id) + '" title="Widget ID">' +
            '<select class="w-anc" title="Anchor">' + anchorOptsHtml(w.anchor) + '</select>' +
            '<input type="number" class="w-ox" value="' + Number(w.offset_x || 0) + '" title="Offset X">' +
            '<input type="number" class="w-oy" value="' + Number(w.offset_y || 0) + '" title="Offset Y">' +
            '<input type="number" class="w-w" value="' + Number(w.w || 160) + '" title="Width">' +
            '<input type="number" class="w-h" value="' + Number(w.h || 48) + '" title="Height">' +
            '<button type="button" class="btn st-btn small danger w-del" title="Remove widget">Remove</button>';

          var syncRow = function () {
            w.id = (row.querySelector('.w-id').value || ('widget_' + idx)).trim();
            w.anchor = row.querySelector('.w-anc').value;
            w.offset_x = numVal(row.querySelector('.w-ox'), 0);
            w.offset_y = numVal(row.querySelector('.w-oy'), 0);
            w.w = Math.max(8, numVal(row.querySelector('.w-w'), 160));
            w.h = Math.max(8, numVal(row.querySelector('.w-h'), 48));
            refreshHudPreview();
          };
          row.querySelector('.w-id').addEventListener('change', syncRow);
          row.querySelector('.w-anc').addEventListener('change', syncRow);
          row.querySelector('.w-ox').addEventListener('change', syncRow);
          row.querySelector('.w-oy').addEventListener('change', syncRow);
          row.querySelector('.w-w').addEventListener('change', syncRow);
          row.querySelector('.w-h').addEventListener('change', syncRow);
          row.querySelector('.w-del').addEventListener('click', function () {
            uiState.widgets.splice(idx, 1);
            renderWidgetRows();
            refreshHudPreview();
          });
          host.appendChild(row);
        })(i);
      }
    }

    function collectHudRecipe() {
      return {
        name: (q('#wbhudName').value || 'praetor_visor').trim(),
        title: (q('#wbhudTitle').value || 'Praetor Tactical Visor').trim(),
        reticle_style: q('#wbhudReticle').value,
        visor_tilt_enabled: true,
        visor_yaw_deg: numVal(q('#wbhudYaw'), 11.5),
        visor_curvature: numVal(q('#wbhudCurve'), 0.055),
        telemetry_mode: q('#wbhudTelemSel').value,
        widgets: uiState.widgets
      };
    }

    function renderSvgPreview(evalData) {
      var svg = q('#wbhudSvg');
      if (!svg || !evalData || !evalData.aspects) return;
      var asp = evalData.aspects[uiState.aspect] || evalData.aspects['16:9'];
      if (!asp) return;

      var vw = asp.width || 1920;
      var vh = asp.height || 1080;
      svg.setAttribute('viewBox', '0 0 ' + vw + ' ' + vh);

      var parts = [];
      parts.push('<rect x="' + asp.safe_x0.toFixed(1) + '" y="' + asp.safe_y0.toFixed(1) +
        '" width="' + Math.max(0, asp.safe_x1 - asp.safe_x0).toFixed(1) +
        '" height="' + Math.max(0, asp.safe_y1 - asp.safe_y0).toFixed(1) +
        '" fill="none" stroke="var(--border2)" stroke-width="2" stroke-dasharray="10,8" />');

      var ws = asp.widgets || [];
      for (var i = 0; i < ws.length; ++i) {
        var w = ws[i];
        if (!w.visible || !Array.isArray(w.quad_px) || w.quad_px.length !== 4) continue;
        var pts = w.quad_px.map(function (p) { return p[0].toFixed(1) + ',' + p[1].toFixed(1); }).join(' ');
        var bad = (!w.in_bounds || !w.is_convex);
        var fillCol = bad ? 'var(--dangerBg)' : 'var(--accentBg)';
        var strokeCol = bad ? 'var(--dangerText)' : 'var(--accent)';
        parts.push('<polygon points="' + pts + '" fill="' + fillCol + '" stroke="' + strokeCol + '" stroke-width="3" />');
        var tx = (w.quad_px[0][0] + w.quad_px[2][0]) * 0.5;
        var ty = (w.quad_px[0][1] + w.quad_px[2][1]) * 0.5 + 8;
        parts.push('<text x="' + tx.toFixed(1) + '" y="' + ty.toFixed(1) +
          '" fill="var(--text)" font-size="22" font-family="Consolas, monospace" text-anchor="middle">' +
          escHtml(w.display_text || w.id) + '</text>');
      }

      svg.innerHTML = parts.join('');
      var hzEl = q('#wbhudHazardBadge');
      if (hzEl) {
        var hc = asp.hazard_count || 0;
        hzEl.textContent = hc === 0
          ? (asp.aspect + ' safe (0 clipping issues)')
          : (asp.aspect + ': ' + hc + ' clipping or overlap warning(s)');
      }
    }

    function refreshHudPreview() {
      var rec = collectHudRecipe();
      uiState.aspect = q('#wbhudAspectSel').value;
      uiState.telemetryMode = q('#wbhudTelemSel').value;
      callWbSerial(api, 'hud', 'evaluate_hud_layout', {
        recipe: rec,
        telemetry_mode: uiState.telemetryMode
      }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          uiState.lastLayout = d;
          renderSvgPreview(d);
        }
      }).catch(function () {});
    }

    function refreshCatalogs() {
      callWbSerial(api, 'hud', 'list_huds', {}).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (!d || !Array.isArray(d.huds)) return;
        var sel = q('#wbhudSelect');
        var cur = sel.value;
        var html = '<option value="">New Visor HUD</option>';
        for (var i = 0; i < d.huds.length; ++i) {
          var h = d.huds[i];
          html += '<option value="' + escHtml(h.name) + '"' + (h.name === cur ? ' selected' : '') + '>' + escHtml(h.name) + '</option>';
        }
        sel.innerHTML = html;
      }).catch(function () {});

      callWbSerial(api, 'bswf', 'list_guis', {}).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (!d || !Array.isArray(d.guis)) return;
        var sel = q('#wbhudGuiSelect');
        var cur = sel.value;
        var html = '<option value="">New 3D Terminal</option>';
        for (var i = 0; i < d.guis.length; ++i) {
          var g = d.guis[i];
          html += '<option value="' + escHtml(g.name) + '"' + (g.name === cur ? ' selected' : '') + '>' + escHtml(g.name) + '</option>';
        }
        sel.innerHTML = html;
      }).catch(function () {});
    }

    q('#wbhudAspectSel').addEventListener('change', refreshHudPreview);
    q('#wbhudTelemSel').addEventListener('change', refreshHudPreview);
    q('#wbhudReticle').addEventListener('change', refreshHudPreview);

    q('#wbhudSelect').addEventListener('change', function () {
      var nm = this.value;
      if (!nm) return;
      callWbSerial(api, 'hud', 'inspect_hud', { name: nm }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok && d.recipe) {
          q('#wbhudName').value = d.recipe.name || nm;
          q('#wbhudTitle').value = d.recipe.title || nm;
          q('#wbhudReticle').value = d.recipe.reticle_style || 'praetor_chevron';
          if (Array.isArray(d.recipe.widgets) && d.recipe.widgets.length) {
            uiState.widgets = d.recipe.widgets;
            renderWidgetRows();
          }
          if (d.layout) renderSvgPreview(d.layout);
        }
      }).catch(function () {});
    });

    q('#wbhudAddWidgetBtn').addEventListener('click', function () {
      uiState.widgets.push({
        id: 'custom_panel_' + (uiState.widgets.length + 1),
        label: 'Custom Panel',
        anchor: 'top_left',
        binding: 'custom',
        offset_x: 16,
        offset_y: 84,
        w: 220,
        h: 48,
        visor_tilt: true
      });
      renderWidgetRows();
      refreshHudPreview();
    });

    q('#wbhudOpenDeclBtn').addEventListener('click', function () {
      var nm = (q('#wbhudName').value || 'praetor_visor').trim();
      if (nm && api.openFile) api.openFile('player/huds/' + nm + '.decl');
    });

    q('#wbhudEvalBtn').addEventListener('click', refreshHudPreview);

    q('#wbhudSaveBtn').addEventListener('click', function () {
      var rec = collectHudRecipe();
      q('#wbhudStatus').textContent = 'Saving recipe...';
      callWbSerial(api, 'hud', 'save_hud_recipe', { recipe: rec }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          q('#wbhudStatus').textContent = 'Saved ' + d.recipe_path;
          if (api.toast) api.toast('Saved HUD recipe.', 'ok');
          refreshCatalogs();
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudStatus').textContent = String(e);
      });
    });

    q('#wbhudCookBtn').addEventListener('click', function () {
      var rec = collectHudRecipe();
      q('#wbhudStatus').textContent = 'Cooking HUD...';
      callWbSerial(api, 'hud', 'cook_hud', { recipe: rec }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          q('#wbhudStatus').textContent = 'Cooked ' + d.decl_path;
          if (api.toast) api.toast('Cooked HUD ' + d.decl_path, 'ok');
          if (api.requestViewportRefresh) api.requestViewportRefresh();
          refreshCatalogs();
        } else {
          q('#wbhudStatus').textContent = 'HUD cook failed.';
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudStatus').textContent = String(e);
      });
    });

    q('#wbhudFontBakeBtn').addEventListener('click', function () {
      var req = {
        ttf_path: (q('#wbhudFontTtf').value || '').trim(),
        name: (q('#wbhudFontName').value || 'uac_mono').trim(),
        point_size: numVal(q('#wbhudFontSize'), 48),
        padding: numVal(q('#wbhudFontPad'), 4),
        range_start: numVal(q('#wbhudFontLo'), 32),
        range_end: numVal(q('#wbhudFontHi'), 126),
        extra_chars: q('#wbhudFontExtra').value || ''
      };
      q('#wbhudFontReadout').textContent = 'Baking font atlas...';
      callWbSerial(api, 'hud', 'bake_idf_font', req).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          q('#wbhudFontReadout').textContent =
            'Baked ' + d.dat_path + ' (' + d.glyph_count + ' glyphs, ' + d.atlas_width + 'x' + d.atlas_height + ')';
          if (api.toast) api.toast('Baked font ' + d.dat_path, 'ok');
        } else {
          q('#wbhudFontReadout').textContent = 'Font bake failed (verify .ttf/.otf path exists).';
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudFontReadout').textContent = String(e);
      });
    });

    q('#wbhudFontInspectBtn').addEventListener('click', function () {
      var req = {
        name: (q('#wbhudFontName').value || 'uac_mono').trim(),
        point_size: numVal(q('#wbhudFontSize'), 48)
      };
      callWbSerial(api, 'hud', 'inspect_idf_font', req).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          q('#wbhudFontReadout').textContent =
            'Inspected ' + d.path + ': ' + d.glyph_count + ' glyphs (' + d.atlas_width + 'x' + d.atlas_height + ')';
        } else {
          q('#wbhudFontReadout').textContent = 'No baked font found for ' + req.name + ' at ' + req.point_size + 'pt.';
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudFontReadout').textContent = String(e);
      });
    });

    function collectGuiRecipe() {
      return {
        name: (q('#wbhudGuiName').value || 'uac_console').trim(),
        title: (q('#wbhudGuiTitle').value || 'UAC Security Console').trim(),
        terminal_kind: q('#wbhudGuiKind').value,
        frame_width: numVal(q('#wbhudGuiFw'), 1280),
        frame_height: numVal(q('#wbhudGuiFh'), 720),
        world_width: numVal(q('#wbhudGuiWw'), 48),
        world_height: numVal(q('#wbhudGuiWh'), 27)
      };
    }

    q('#wbhudGuiSelect').addEventListener('change', function () {
      var nm = this.value;
      if (!nm) return;
      callWbSerial(api, 'bswf', 'inspect_gui', { name: nm }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok && d.recipe) {
          q('#wbhudGuiName').value = d.recipe.name || nm;
          q('#wbhudGuiTitle').value = d.recipe.title || nm;
          q('#wbhudGuiKind').value = d.recipe.terminal_kind || 'security_console';
          q('#wbhudGuiFw').value = d.recipe.frame_width || 1280;
          q('#wbhudGuiFh').value = d.recipe.frame_height || 720;
          q('#wbhudGuiWw').value = d.recipe.world_width || 48;
          q('#wbhudGuiWh').value = d.recipe.world_height || 27;
          q('#wbhudDecompPath').value = d.bswf_path || ('movies/' + nm + '.bswf');
        }
      }).catch(function () {});
    });

    q('#wbhudGuiOpenDeclBtn').addEventListener('click', function () {
      var nm = (q('#wbhudGuiName').value || 'uac_console').trim();
      if (nm && api.openFile) api.openFile('entities/' + nm + '_terminal.decl');
    });

    q('#wbhudGuiSaveBtn').addEventListener('click', function () {
      var rec = collectGuiRecipe();
      callWbSerial(api, 'bswf', 'save_gui_recipe', { recipe: rec }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          q('#wbhudGuiReadout').textContent = 'Saved recipe: ' + d.recipe_path;
          if (api.toast) api.toast('Saved 3D terminal recipe.', 'ok');
          refreshCatalogs();
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudGuiReadout').textContent = String(e);
      });
    });

    q('#wbhudGuiCookBtn').addEventListener('click', function () {
      var rec = collectGuiRecipe();
      q('#wbhudGuiReadout').textContent = 'Cooking 3D terminal...';
      callWbSerial(api, 'bswf', 'cook_gui_terminal', { recipe: rec }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          q('#wbhudDecompPath').value = d.bswf_path || '';
          q('#wbhudGuiReadout').textContent = 'Cooked ' + d.entity_decl_path + ' and ' + d.lua_script_path;
          if (api.toast) api.toast('Cooked 3D terminal ' + d.entity_decl_path, 'ok');
          if (api.requestViewportRefresh) api.requestViewportRefresh();
          refreshCatalogs();
        } else {
          q('#wbhudGuiReadout').textContent = '3D terminal cook failed.';
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudGuiReadout').textContent = String(e);
      });
    });

    q('#wbhudGuiDecompBtn').addEventListener('click', function () {
      var bp = (q('#wbhudDecompPath').value || '').trim();
      var nm = (q('#wbhudGuiName').value || 'uac_console').trim();
      callWbSerial(api, 'bswf', 'decompile_bswf', bp ? { bswf_path: bp } : { name: nm }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          q('#wbhudGuiReadout').textContent = 'Decompiled ' + d.bswf_path + ' -> ' + d.out_ui_json_path;
          if (api.toast) api.toast('Decompiled to ' + d.out_ui_json_path, 'ok');
        } else {
          q('#wbhudGuiReadout').textContent = 'Decompile failed (cook or select a movie file first).';
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudGuiReadout').textContent = String(e);
      });
    });

    setTab(uiState.tab);
    renderWidgetRows();
    refreshCatalogs();
    refreshHudPreview();
  }

  window.DfWorkbenches.hud = {
    mount: function (el, api) { mountHudBswfWorkbench(el, api, 'hud'); }
  };
  window.DfWorkbenches.bswf = {
    mount: function (el, api) { mountHudBswfWorkbench(el, api, 'gui'); }
  };
})();
