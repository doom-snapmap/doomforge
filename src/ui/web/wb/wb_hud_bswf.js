/* wb_hud_bswf.js -- WYSIWYG 16:9 / 16:10 / 21:9 Praetor Visor HUD, Reticle,
 * stb_truetype idf+ Distance-Field Font Baker, and bswfc (BSW v23) 3D Terminal GUI Workbench.
 * Owned by Phase 4 Lane 3 (p4-wb-hud-bswfc). Pure 7-bit ASCII. Styled with studio.css tokens.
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
    { id: 'combat_nominal',       label: 'combat_nominal (100 HP / 75 Armor)' },
    { id: 'low_health_critical',  label: 'low_health_critical (14 HP Critical Alert)' },
    { id: 'glory_kill_ready',     label: 'glory_kill_ready (Stagger Lock Active)' },
    { id: 'chainsaw_low_fuel',    label: 'chainsaw_low_fuel (0 Fuel Warning)' },
    { id: 'coop_teammate_downed', label: 'coop_teammate_downed (Peer Revive Beacon)' }
  ];

  var RETICLE_STYLES = [
    { id: 'praetor_chevron', label: 'praetor_chevron (Praetor Tri-Chevron)' },
    { id: 'precision_dot',   label: 'precision_dot (Center Precision Dot)' },
    { id: 'tactical_cross',  label: 'tactical_cross (4-Arm Tactical Cross)' },
    { id: 'shotgun_circle',  label: 'shotgun_circle (Scatter Circle)' },
    { id: 'gauss_diamond',   label: 'gauss_diamond (Siege Diamond)' },
    { id: 'hidden',          label: 'hidden (No Custom Reticle)' }
  ];

  var TERMINAL_KINDS = [
    { id: 'security_console', label: 'security_console (UAC Bulkhead Override)' },
    { id: 'keypad',           label: 'keypad (4-Digit Clearance PIN Pad)' },
    { id: 'arcade_minigame',  label: 'arcade_minigame (UAC Arcade Cabinet)' },
    { id: 'objective_kiosk',  label: 'objective_kiosk (Facility Telemetry Kiosk)' }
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
      '.wbhud-root { display:flex; flex-direction:column; gap:6px; max-height:310px; overflow-y:auto; padding:6px 8px; border:1px solid var(--border); border-radius:6px; background:var(--panel2); }',
      '.wbhud-tabs { display:flex; align-items:center; gap:4px; flex-wrap:wrap; border-bottom:1px solid var(--border); padding-bottom:5px; }',
      '.wbhud-tab { font-size:10.5px; padding:3px 8px; border-radius:4px; border:1px solid var(--border); background:var(--panel); color:var(--muted); cursor:pointer; }',
      '.wbhud-tab.active { background:var(--accent, #2b7de9); color:#fff; border-color:var(--accent, #2b7de9); font-weight:600; }',
      '.wbhud-bar { display:flex; align-items:center; gap:6px; flex-wrap:wrap; }',
      '.wbhud-bar select { min-width:130px; flex:1 1 130px; height:23px; font-size:11px; }',
      '.wbhud-grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:5px 8px; }',
      '.wbhud-grid-3 { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:5px 6px; }',
      '.wbhud-grid-4 { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:4px 6px; }',
      '.wbhud-field { display:flex; flex-direction:column; gap:2px; min-width:0; }',
      '.wbhud-field label { font-size:10px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.wbhud-field input[type=text], .wbhud-field input[type=number], .wbhud-field select { width:100%; height:23px; font-size:11px; padding:1px 6px; }',
      '.wbhud-preview-wrap { border:1px solid var(--border); border-radius:5px; background:#0b1017; padding:4px; display:flex; flex-direction:column; gap:4px; }',
      '.wbhud-svg { width:100%; height:118px; display:block; background:radial-gradient(circle at 50% 50%, #142232 0%, #090e14 85%); border-radius:3px; }',
      '.wbhud-wlist { display:flex; flex-direction:column; gap:3px; max-height:92px; overflow-y:auto; border:1px solid var(--border); border-radius:4px; padding:4px; background:var(--panel); }',
      '.wbhud-wrow { display:grid; grid-template-columns:108px 104px 52px 52px 52px 52px auto; gap:4px; align-items:center; }',
      '.wbhud-wrow input, .wbhud-wrow select { height:21px; font-size:10px; padding:1px 4px; min-width:0; }',
      '.wbhud-muted { font-size:10px; color:var(--muted); }',
      '.wbhud-actions { display:flex; align-items:center; justify-content:flex-end; gap:6px; flex-wrap:wrap; padding-top:2px; }',
      '.wbhud-readout { font-family:monospace; font-size:10px; padding:4px 6px; border:1px solid var(--border); border-radius:4px; background:var(--panel); color:var(--text); white-space:pre-wrap; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function defaultWidgets() {
    return [
      { id: 'objective_tracker', label: 'Mission Directive',      anchor: 'top_left',      binding: 'objective',        offset_x: 10,  offset_y: 10,  w: 276, h: 62,  visor_tilt: true },
      { id: 'compass_strip',     label: 'Visor Tactical Compass', anchor: 'top_center',    binding: 'compass',          offset_x: 0,   offset_y: 8,   w: 420, h: 40,  visor_tilt: true },
      { id: 'coop_roster',       label: 'Squad & Wave Status',    anchor: 'top_right',     binding: 'coop_status',      offset_x: -10, offset_y: 10,  w: 268, h: 62,  visor_tilt: true },
      { id: 'left_shield_arc',   label: 'Praetor Left Rim',       anchor: 'center_left',   binding: 'shield_pip',       offset_x: 8,   offset_y: 0,   w: 68,  h: 210, visor_tilt: true },
      { id: 'weapon_reticle',    label: 'Combat Reticle',         anchor: 'center',        binding: 'reticle',          offset_x: 0,   offset_y: 0,   w: 76,  h: 76,  visor_tilt: false, layer: 1 },
      { id: 'right_equip_arc',   label: 'Praetor Right Rim',      anchor: 'center_right',  binding: 'equipment_charge', offset_x: -8,  offset_y: 0,   w: 68,  h: 210, visor_tilt: true },
      { id: 'vitals_cluster',    label: 'Health & Praetor Armor', anchor: 'bottom_left',   binding: 'health_armor',     offset_x: 14,  offset_y: -12, w: 344, h: 92,  visor_tilt: true },
      { id: 'tactical_banner',   label: 'Telemetry Alert Strip',  anchor: 'bottom_center', binding: 'tactical_alert',   offset_x: 0,   offset_y: -14, w: 368, h: 52,  visor_tilt: true },
      { id: 'ammo_fuel_cluster', label: 'Ammo & Chainsaw Fuel',   anchor: 'bottom_right',  binding: 'ammo_fuel',        offset_x: -14, offset_y: -12, w: 344, h: 92,  visor_tilt: true }
    ];
  }

  function mountHudBswfWorkbench(el, api, defaultTab) {
    if (!el) return;
    ensureStyles();

    if (!api || !api.getModDir || !api.getModDir()) {
      el.innerHTML =
        '<div class="wbhud-root">' +
          '<div class="wbhud-bar">' +
            '<strong>Visor HUD, idf+ Font Baker &amp; BSW v23 3D GUI</strong>' +
            '<span class="wbhud-muted">Open or create a mod workspace to author Praetor visor HUDs, SDF fonts, and 3D terminals.</span>' +
          '</div>' +
        '</div>';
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
        '<div class="wbhud-tabs">' +
          '<button type="button" class="wbhud-tab active" data-tab="hud">Visor HUD &amp; Reticle</button>' +
          '<button type="button" class="wbhud-tab" data-tab="font">idf+ Font Baker</button>' +
          '<button type="button" class="wbhud-tab" data-tab="gui">3D BSW v23 Terminal GUI</button>' +
          '<span class="st-pill" id="wbhudModeBadge" style="margin-left:auto;">16:9 | Praetor Tilt</span>' +
        '</div>' +

        /* ---- Panel 1: Visor HUD & Reticle ---- */
        '<div id="wbhudPaneHud">' +
          '<div class="wbhud-bar">' +
            '<select id="wbhudSelect" title="HUDs in workspace"><option value="">(New Visor HUD)</option></select>' +
            '<button type="button" class="btn st-btn small" id="wbhudOpenDeclBtn">Open .decl</button>' +
            '<select id="wbhudAspectSel" style="max-width:128px;" title="Viewport Aspect Ratio">' +
              '<option value="16:9">16:9 (1920x1080)</option>' +
              '<option value="16:10">16:10 (1920x1200)</option>' +
              '<option value="21:9">21:9 (2560x1080)</option>' +
            '</select>' +
            '<select id="wbhudTelemSel" title="5-Mode Telemetry State Scrubber">' + telemOpts + '</select>' +
          '</div>' +

          '<div class="wbhud-grid-4" style="margin-top:4px;">' +
            '<div class="wbhud-field">' +
              '<label for="wbhudName">HUD Slug</label>' +
              '<input type="text" id="wbhudName" value="praetor_visor" />' +
            '</div>' +
            '<div class="wbhud-field">' +
              '<label for="wbhudTitle">Display Title</label>' +
              '<input type="text" id="wbhudTitle" value="Praetor Tactical Visor" />' +
            '</div>' +
            '<div class="wbhud-field">' +
              '<label for="wbhudReticle">Reticle Style</label>' +
              '<select id="wbhudReticle">' + reticleOpts + '</select>' +
            '</div>' +
            '<div class="wbhud-field">' +
              '<label for="wbhudYaw">Visor Yaw / Curvature</label>' +
              '<div style="display:flex;gap:3px;">' +
                '<input type="number" id="wbhudYaw" step="0.5" value="11.5" title="Peripheral Visor Yaw (deg)" />' +
                '<input type="number" id="wbhudCurve" step="0.01" value="0.055" title="Visor Barrel Curvature" />' +
              '</div>' +
            '</div>' +
          '</div>' +

          '<div class="wbhud-preview-wrap" style="margin-top:5px;">' +
            '<div style="display:flex;justify-content:space-between;align-items:center;">' +
              '<span class="wbhud-muted" id="wbhudPreviewCaption">WYSIWYG 4-Corner hud.quad Praetor Perspective Preview</span>' +
              '<span class="wbhud-muted" id="wbhudHazardBadge">0 clipping hazards</span>' +
            '</div>' +
            '<svg class="wbhud-svg" id="wbhudSvg" viewBox="0 0 1920 1080" preserveAspectRatio="xMidYMid meet"></svg>' +
          '</div>' +

          '<div style="margin-top:5px;">' +
            '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:2px;">' +
              '<span class="wbhud-muted">9-Anchor Safe-Zone Widgets (id, anchor, ox, oy, w, h)</span>' +
              '<button type="button" class="btn st-btn small" id="wbhudAddWidgetBtn">+ Widget</button>' +
            '</div>' +
            '<div class="wbhud-wlist" id="wbhudWidgetList"></div>' +
          '</div>' +

          '<div class="wbhud-actions">' +
            '<span class="wbhud-muted" id="wbhudStatus" style="margin-right:auto;">3-way CST comments preserved on re-cook.</span>' +
            '<button type="button" class="btn st-btn small" id="wbhudEvalBtn">Evaluate Layout</button>' +
            '<button type="button" class="btn st-btn small" id="wbhudSaveBtn">Save Recipe</button>' +
            '<button type="button" class="btn st-btn primary small" id="wbhudCookBtn">1-Click Cook HUD</button>' +
          '</div>' +
        '</div>' +

        /* ---- Panel 2: stb_truetype idf+ Distance-Field Font Baker ---- */
        '<div id="wbhudPaneFont" hidden>' +
          '<div class="wbhud-grid-3">' +
            '<div class="wbhud-field">' +
              '<label for="wbhudFontTtf">Source .ttf / .otf Path</label>' +
              '<input type="text" id="wbhudFontTtf" value="C:\\Windows\\Fonts\\consola.ttf" />' +
            '</div>' +
            '<div class="wbhud-field">' +
              '<label for="wbhudFontName">DOOM Font Stem</label>' +
              '<input type="text" id="wbhudFontName" value="uac_mono" />' +
            '</div>' +
            '<div class="wbhud-field">' +
              '<label for="wbhudFontSize">Point Size &amp; SDF Pad</label>' +
              '<div style="display:flex;gap:4px;">' +
                '<input type="number" id="wbhudFontSize" value="48" min="8" max="160" title="Point Size" />' +
                '<input type="number" id="wbhudFontPad" value="4" min="1" max="16" title="SDF Padding (px)" />' +
              '</div>' +
            '</div>' +
          '</div>' +
          '<div class="wbhud-grid" style="margin-top:4px;">' +
            '<div class="wbhud-field">' +
              '<label for="wbhudFontRange">Unicode Range (ASCII 32..126 default)</label>' +
              '<div style="display:flex;gap:4px;">' +
                '<input type="number" id="wbhudFontLo" value="32" min="1" />' +
                '<input type="number" id="wbhudFontHi" value="126" min="32" />' +
              '</div>' +
            '</div>' +
            '<div class="wbhud-field">' +
              '<label for="wbhudFontExtra">Extra Characters (Optional UTF-8)</label>' +
              '<input type="text" id="wbhudFontExtra" placeholder="e.g. +-*/" />' +
            '</div>' +
          '</div>' +
          '<div class="wbhud-readout" id="wbhudFontReadout" style="margin-top:5px;">Ready to bake DOOM 2016 13954591 "idf+" 14-byte header + SDF .tga + FMT_DXT5 .bimage.</div>' +
          '<div class="wbhud-actions">' +
            '<button type="button" class="btn st-btn small" id="wbhudFontInspectBtn">Inspect idf+</button>' +
            '<button type="button" class="btn st-btn primary small" id="wbhudFontBakeBtn">Bake idf+ Distance-Field Font</button>' +
          '</div>' +
        '</div>' +

        /* ---- Panel 3: 3D BSW v23 Diegetic Terminal & Arcade GUI ---- */
        '<div id="wbhudPaneGui" hidden>' +
          '<div class="wbhud-bar">' +
            '<select id="wbhudGuiSelect" title="3D Terminal GUIs in workspace"><option value="">(New 3D Terminal GUI)</option></select>' +
            '<button type="button" class="btn st-btn small" id="wbhudGuiOpenDeclBtn">Open Entity .decl</button>' +
          '</div>' +
          '<div class="wbhud-grid-3" style="margin-top:4px;">' +
            '<div class="wbhud-field">' +
              '<label for="wbhudGuiName">Terminal Slug</label>' +
              '<input type="text" id="wbhudGuiName" value="uac_console" />' +
            '</div>' +
            '<div class="wbhud-field">' +
              '<label for="wbhudGuiTitle">In-World Screen Header</label>' +
              '<input type="text" id="wbhudGuiTitle" value="UAC Lazarus Security Console" />' +
            '</div>' +
            '<div class="wbhud-field">' +
              '<label for="wbhudGuiKind">Diegetic Archetype</label>' +
              '<select id="wbhudGuiKind">' + termKindOpts + '</select>' +
            '</div>' +
          '</div>' +
          '<div class="wbhud-grid-3" style="margin-top:4px;">' +
            '<div class="wbhud-field">' +
              '<label>BSW v23 Canvas (W x H)</label>' +
              '<div style="display:flex;gap:4px;">' +
                '<input type="number" id="wbhudGuiFw" value="1280" />' +
                '<input type="number" id="wbhudGuiFh" value="720" />' +
              '</div>' +
            '</div>' +
            '<div class="wbhud-field">' +
              '<label>3D World Quad (W x H u)</label>' +
              '<div style="display:flex;gap:4px;">' +
                '<input type="number" id="wbhudGuiWw" value="48" />' +
                '<input type="number" id="wbhudGuiWh" value="27" />' +
              '</div>' +
            '</div>' +
            '<div class="wbhud-field">' +
              '<label for="wbhudDecompPath">Decompile .bswf Path</label>' +
              '<input type="text" id="wbhudDecompPath" placeholder="movies/uac_console.bswf" />' +
            '</div>' +
          '</div>' +
          '<div class="wbhud-readout" id="wbhudGuiReadout" style="margin-top:5px;">Compiles BSW v23 (0x42535717) movies/&lt;name&gt;.bswf + 128-aligned FMT_DXT5 .bimage + Toybox entities/&lt;name&gt;_terminal.decl + Co-op Lua.</div>' +
          '<div class="wbhud-actions">' +
            '<button type="button" class="btn st-btn small" id="wbhudGuiDecompBtn">Decompile .bswf</button>' +
            '<button type="button" class="btn st-btn small" id="wbhudGuiSaveBtn">Save GUI Recipe</button>' +
            '<button type="button" class="btn st-btn primary small" id="wbhudGuiCookBtn">1-Click Cook 3D Terminal</button>' +
          '</div>' +
        '</div>' +
      '</div>';

    var q = function (sel) { return el.querySelector(sel); };

    function setTab(tabId) {
      uiState.tab = tabId;
      var tabs = el.querySelectorAll('.wbhud-tab');
      for (var i = 0; i < tabs.length; ++i) {
        tabs[i].classList.toggle('active', tabs[i].getAttribute('data-tab') === tabId);
      }
      q('#wbhudPaneHud').hidden = (tabId !== 'hud');
      q('#wbhudPaneFont').hidden = (tabId !== 'font');
      q('#wbhudPaneGui').hidden = (tabId !== 'gui');
      var badge = q('#wbhudModeBadge');
      if (badge) {
        badge.textContent = (tabId === 'hud')
          ? (uiState.aspect + ' | ' + uiState.telemetryMode)
          : ((tabId === 'font') ? 'idf+ 14B SDF' : 'BSW v23 0x42535717');
      }
    }

    var tabBtns = el.querySelectorAll('.wbhud-tab');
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
            '<input type="text" class="w-id" value="' + escHtml(w.id) + '" title="Widget ID" />' +
            '<select class="w-anc" title="9-Anchor Safe Zone">' + anchorOptsHtml(w.anchor) + '</select>' +
            '<input type="number" class="w-ox" value="' + Number(w.offset_x || 0) + '" title="Offset X" />' +
            '<input type="number" class="w-oy" value="' + Number(w.offset_y || 0) + '" title="Offset Y" />' +
            '<input type="number" class="w-w" value="' + Number(w.w || 160) + '" title="Width" />' +
            '<input type="number" class="w-h" value="' + Number(w.h || 48) + '" title="Height" />' +
            '<button type="button" class="btn st-btn small w-del" title="Remove">x</button>';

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
      /* Safe-zone guide rect */
      parts.push('<rect x="' + asp.safe_x0.toFixed(1) + '" y="' + asp.safe_y0.toFixed(1) +
        '" width="' + Math.max(0, asp.safe_x1 - asp.safe_x0).toFixed(1) +
        '" height="' + Math.max(0, asp.safe_y1 - asp.safe_y0).toFixed(1) +
        '" fill="none" stroke="rgba(90,175,230,0.28)" stroke-width="2" stroke-dasharray="10,8" />');

      /* 16:9 pillar reference lines when previewing 21:9 ultrawide */
      if (vw > vh * 1.85) {
        var w16 = vh * (16.0 / 9.0);
        var px0 = 0.5 * (vw - w16);
        var px1 = vw - px0;
        parts.push('<line x1="' + px0.toFixed(1) + '" y1="0" x2="' + px0.toFixed(1) + '" y2="' + vh +
          '" stroke="rgba(120,200,255,0.24)" stroke-width="2" stroke-dasharray="6,6" />');
        parts.push('<line x1="' + px1.toFixed(1) + '" y1="0" x2="' + px1.toFixed(1) + '" y2="' + vh +
          '" stroke="rgba(120,200,255,0.24)" stroke-width="2" stroke-dasharray="6,6" />');
      }

      var ws = asp.widgets || [];
      for (var i = 0; i < ws.length; ++i) {
        var w = ws[i];
        if (!w.visible || !Array.isArray(w.quad_px) || w.quad_px.length !== 4) continue;
        var pts = w.quad_px.map(function (p) { return p[0].toFixed(1) + ',' + p[1].toFixed(1); }).join(' ');
        var c = Array.isArray(w.rgba) ? w.rgba : [64, 220, 255, 220];
        var bad = (!w.in_bounds || !w.is_convex);
        var fillCol = bad ? 'rgba(255,48,48,0.34)' : ('rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',0.20)');
        var strokeCol = bad ? '#ff3b3b' : ('rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')');
        parts.push('<polygon points="' + pts + '" fill="' + fillCol + '" stroke="' + strokeCol + '" stroke-width="3" />');
        var tx = (w.quad_px[0][0] + w.quad_px[2][0]) * 0.5;
        var ty = (w.quad_px[0][1] + w.quad_px[2][1]) * 0.5 + 8;
        parts.push('<text x="' + tx.toFixed(1) + '" y="' + ty.toFixed(1) +
          '" fill="#e8f6ff" font-size="22" font-family="monospace" text-anchor="middle">' +
          escHtml(w.display_text || w.id) + '</text>');
      }

      svg.innerHTML = parts.join('');
      var hzEl = q('#wbhudHazardBadge');
      if (hzEl) {
        var hc = asp.hazard_count || 0;
        hzEl.textContent = hc === 0
          ? (asp.aspect + ' OK (0 hazards, 100% convex)')
          : (asp.aspect + ' WARNING: ' + hc + ' clipping/overlap hazard(s)');
      }
    }

    function refreshHudPreview() {
      var rec = collectHudRecipe();
      uiState.aspect = q('#wbhudAspectSel').value;
      uiState.telemetryMode = q('#wbhudTelemSel').value;
      var badge = q('#wbhudModeBadge');
      if (badge && uiState.tab === 'hud') {
        badge.textContent = uiState.aspect + ' | ' + uiState.telemetryMode;
      }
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
        var html = '<option value="">(New Visor HUD)</option>';
        for (var i = 0; i < d.huds.length; ++i) {
          var h = d.huds[i];
          html += '<option value="' + escHtml(h.name) + '"' + (h.name === cur ? ' selected' : '') + '>' +
            escHtml(h.name + ' [' + (h.reticle_style || 'chevron') + ']') + '</option>';
        }
        sel.innerHTML = html;
      }).catch(function () {});

      callWbSerial(api, 'bswf', 'list_guis', {}).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (!d || !Array.isArray(d.guis)) return;
        var sel = q('#wbhudGuiSelect');
        var cur = sel.value;
        var html = '<option value="">(New 3D Terminal GUI)</option>';
        for (var i = 0; i < d.guis.length; ++i) {
          var g = d.guis[i];
          html += '<option value="' + escHtml(g.name) + '"' + (g.name === cur ? ' selected' : '') + '>' +
            escHtml(g.name + ' [' + (g.terminal_kind || 'terminal') + ']') + '</option>';
        }
        sel.innerHTML = html;
      }).catch(function () {});
    }

    /* ---- Wire Visor HUD Events ---- */
    q('#wbhudAspectSel').addEventListener('change', refreshHudPreview);
    q('#wbhudTelemSel').addEventListener('change', refreshHudPreview);
    q('#wbhudReticle').addEventListener('change', refreshHudPreview);
    q('#wbhudYaw').addEventListener('change', refreshHudPreview);
    q('#wbhudCurve').addEventListener('change', refreshHudPreview);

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
          q('#wbhudYaw').value = d.recipe.visor_yaw_deg != null ? d.recipe.visor_yaw_deg : 11.5;
          q('#wbhudCurve').value = d.recipe.visor_curvature != null ? d.recipe.visor_curvature : 0.055;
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
      q('#wbhudStatus').textContent = 'Saving HUD recipe...';
      callWbSerial(api, 'hud', 'save_hud_recipe', { recipe: rec }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          q('#wbhudStatus').textContent = 'Saved ' + d.recipe_path;
          if (api.toast) api.toast('Saved HUD recipe: ' + d.name, 'ok');
          refreshCatalogs();
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudStatus').textContent = 'Error: ' + String(e);
      });
    });

    q('#wbhudCookBtn').addEventListener('click', function () {
      var rec = collectHudRecipe();
      q('#wbhudStatus').textContent = 'Cooking Rule-46 HUD + BSW v23 visor movie...';
      callWbSerial(api, 'hud', 'cook_hud', { recipe: rec }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          q('#wbhudStatus').textContent = 'Cooked ' + d.decl_path + ' + ' + d.bswf_path;
          if (api.toast) api.toast('Cooked Visor HUD: ' + d.decl_path, 'ok');
          if (api.requestViewportRefresh) api.requestViewportRefresh();
          refreshCatalogs();
        } else {
          q('#wbhudStatus').textContent = 'Cook HUD failed (check Problems drawer).';
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudStatus').textContent = 'Error: ' + String(e);
      });
    });

    /* ---- Wire idf+ Font Baker Events ---- */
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
      q('#wbhudFontReadout').textContent = 'Baking SDF glyphs via stbtt_GetCodepointSDF...';
      callWbSerial(api, 'hud', 'bake_idf_font', req).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          q('#wbhudFontReadout').textContent =
            'Baked ' + d.dat_path + ' (' + d.binary_bytes + ' B, magic="' + d.magic + '")\n' +
            'pointSize=' + d.point_size + ' ascender=' + d.ascender + ' descender=' + d.descender +
            ' glyphCount=' + d.glyph_count + ' atlas=' + d.atlas_width + 'x' + d.atlas_height + '\n' +
            'Atlas: ' + d.tga_path + ' + ' + d.bimage_path;
          if (api.toast) api.toast('Baked idf+ SDF font: ' + d.dat_path, 'ok');
        } else {
          q('#wbhudFontReadout').textContent = 'bake_idf_font failed (verify .ttf/.otf path exists).';
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudFontReadout').textContent = 'Error: ' + String(e);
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
            'Inspected ' + d.path + ': magic="' + d.magic + '" (' + d.header_bytes + 'B hdr)\n' +
            'glyphs=' + d.glyph_count + ' sorted_ok=' + d.sorted_ok + ' uv_bounds_ok=' + d.uv_bounds_ok +
            ' atlas=' + d.atlas_width + 'x' + d.atlas_height;
        } else {
          q('#wbhudFontReadout').textContent = 'No baked idf+ binary found for ' + req.name + ' @ ' + req.point_size + 'pt.';
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudFontReadout').textContent = 'Error: ' + String(e);
      });
    });

    /* ---- Wire 3D BSW v23 Terminal GUI Events ---- */
    function collectGuiRecipe() {
      return {
        name: (q('#wbhudGuiName').value || 'uac_console').trim(),
        title: (q('#wbhudGuiTitle').value || 'UAC Lazarus Security Console').trim(),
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
          q('#wbhudGuiReadout').textContent = 'Saved GUI recipe: ' + d.recipe_path;
          if (api.toast) api.toast('Saved 3D GUI recipe: ' + d.name, 'ok');
          refreshCatalogs();
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudGuiReadout').textContent = 'Error: ' + String(e);
      });
    });

    q('#wbhudGuiCookBtn').addEventListener('click', function () {
      var rec = collectGuiRecipe();
      q('#wbhudGuiReadout').textContent = 'Cooking BSW v23 .bswf + FMT_DXT5 .bimage + Toybox entity...';
      callWbSerial(api, 'bswf', 'cook_gui_terminal', { recipe: rec }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          var bi = d.bswf_info || {};
          var sbi = d.bimage_info || {};
          q('#wbhudDecompPath').value = d.bswf_path || '';
          q('#wbhudGuiReadout').textContent =
            'Cooked ' + d.bswf_path + ' (' + (bi.magic_hex || '0x42535717') + ') -> ' + d.engine_bswf_path + '\n' +
            'Sprites=' + (bi.count_sprites || 0) + ' EditTexts=' + (bi.count_edittexts || 0) +
            ' Shapes=' + (bi.count_shapes || 0) + ' Atlas=' + (sbi.width || 128) + 'x' + (sbi.height || 4) + ' FMT_DXT5\n' +
            'Entity: ' + d.entity_decl_path + ' | Script: ' + d.lua_script_path;
          if (api.toast) api.toast('Cooked 3D BSW v23 Terminal: ' + d.entity_decl_path, 'ok');
          if (api.requestViewportRefresh) api.requestViewportRefresh();
          refreshCatalogs();
        } else {
          q('#wbhudGuiReadout').textContent = 'cook_gui_terminal failed.';
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudGuiReadout').textContent = 'Error: ' + String(e);
      });
    });

    q('#wbhudGuiDecompBtn').addEventListener('click', function () {
      var bp = (q('#wbhudDecompPath').value || '').trim();
      var nm = (q('#wbhudGuiName').value || 'uac_console').trim();
      callWbSerial(api, 'bswf', 'decompile_bswf', bp ? { bswf_path: bp } : { name: nm }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          var bi = d.bswf_info || {};
          q('#wbhudGuiReadout').textContent =
            'Decompiled ' + d.bswf_path + ' -> ' + d.out_ui_json_path + '\n' +
            'Magic=' + (bi.magic_hex || '0x42535717') + ' Dict=' + (bi.dict_count || 0) +
            ' Sprites=' + (bi.count_sprites || 0) + ' EditTexts=' + (bi.count_edittexts || 0);
          if (api.toast) api.toast('Decompiled BSW v23 to ' + d.out_ui_json_path, 'ok');
        } else {
          q('#wbhudGuiReadout').textContent = 'decompile_bswf failed (cook or select a .bswf first).';
        }
      }).catch(function (e) {
        if (el.isConnected) q('#wbhudGuiReadout').textContent = 'Error: ' + String(e);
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
