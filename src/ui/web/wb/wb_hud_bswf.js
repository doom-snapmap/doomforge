/* wb_hud_bswf.js -- Phase 7 Interactive Grid-Snapped WYSIWYG HUD & 3D World-Screen Designer
 * + Signed Distance-Field ("idf+") Font Baker.
 * Features a 316px interactive 16:9 / 16:10 / 21:9 visor & 3D touchscreen stage with
 * + Add Widget (8 widget archetypes), 4px/8px/16px Grid Snap + Smart Alignment Guides,
 * 8 resize handles, 9-Point Responsive Anchor Pins (with visual anchor pin line),
 * layer reorder/hide/lock, two-column data-binding inspector, Live Telemetry Simulator,
 * Compile HUD, and View HUD Code.
 * Pure 7-bit ASCII. Styled strictly with studio.css tokens (zero hardcoded hex colors).
 */
(function () {
  'use strict';

  window.DfWorkbenches = window.DfWorkbenches || {};

  var ANCHORS = [
    'top_left', 'top_center', 'top_right',
    'center_left', 'center', 'center_right',
    'bottom_left', 'bottom_center', 'bottom_right'
  ];

  var ASPECT_SPECS = {
    '16:9':  { width: 1920, height: 1080, label: '16:9 (1920x1080)' },
    '16:10': { width: 1920, height: 1200, label: '16:10 (1920x1200)' },
    '21:9':  { width: 2560, height: 1080, label: '21:9 Ultrawide (2560x1080)' }
  };

  var WIDGET_ARCHETYPES = [
    { kind: 'bar',          label: 'Health / Progress Bar',     icon: 'activity',   tone: 'ab-green',  w: 320, h: 68,  anchor: 'bottom_left',  ox: 48,   oy: -40, binding: 'player.health',    tilt: true },
    { kind: 'radial',       label: 'Radial / Arc Meter',        icon: 'aperture',   tone: 'ab-teal',   w: 112, h: 112, anchor: 'bottom_left',  ox: 384,  oy: -40, binding: 'player.armor',     tilt: true },
    { kind: 'text',         label: 'SDF Text Readout',          icon: 'type',       tone: 'ab-blue',   w: 240, h: 56,  anchor: 'top_left',     ox: 48,   oy: 40,  binding: 'weapon.clip',      tilt: true },
    { kind: 'sprite',       label: 'Icon / Flipbook Sprite',    icon: 'image',      tone: 'ab-gold',   w: 88,  h: 88,  anchor: 'bottom_right', ox: -368, oy: -40, binding: 'weapon.equipment', tilt: true },
    { kind: 'reticle',      label: 'Dynamic Reticle',           icon: 'crosshair',  tone: 'ab-rust',   w: 96,  h: 96,  anchor: 'center',       ox: 0,    oy: 0,   binding: 'weapon.spread',    tilt: false },
    { kind: 'boss_bar',     label: 'Boss Phase Bar',            icon: 'skull',      tone: 'ab-rust',   w: 640, h: 54,  anchor: 'top_center',   ox: 0,    oy: 36,  binding: 'boss.hp_pct',      tilt: false },
    { kind: 'coop_card',    label: 'Co-op Squad Card',          icon: 'users',      tone: 'ab-teal',   w: 268, h: 84,  anchor: 'top_right',    ox: -48,  oy: 40,  binding: 'net.var.squad_hp', tilt: true },
    { kind: 'terminal_btn', label: '3D Terminal Button / Keypad', icon: 'terminal', tone: 'ab-violet', w: 224, h: 72,  anchor: 'center',       ox: 0,    oy: 120, binding: 'net.var.keypad_ok', tilt: false }
  ];

  var DATA_BINDINGS = [
    'player.health',
    'player.armor',
    'weapon.clip',
    'weapon.reserve',
    'weapon.equipment',
    'weapon.spread',
    'boss.hp_pct',
    'net.var.squad_hp',
    'net.var.objective',
    'net.var.keypad_ok'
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

  var HANDLE_DIRS = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'];

  var rpcChain = Promise.resolve();
  function callWbSerial(api, wbId, action, params) {
    if (!api || !api.callWorkbench) return Promise.resolve(null);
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

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function iconUse(name, toneCls) {
    return '<svg class="ui-icon' + (toneCls ? ' ' + toneCls : '') + '" aria-hidden="true"><use href="#icon-' + name + '"></use></svg>';
  }

  function snapTo(v, grid) {
    var g = Number(grid || 0);
    if (g <= 1) return Math.round(v);
    return Math.round(v / g) * g;
  }

  function anchorOrigin(anchor, vw, vh) {
    var ax = vw * 0.5, ay = vh * 0.5;
    if (anchor.indexOf('left') >= 0) ax = 0;
    else if (anchor.indexOf('right') >= 0) ax = vw;
    if (anchor.indexOf('top') === 0) ay = 0;
    else if (anchor.indexOf('bottom') === 0) ay = vh;
    return [ax, ay];
  }

  function widgetBoxFromAnchor(w, vw, vh) {
    var orig = anchorOrigin(w.anchor || 'top_left', vw, vh);
    var ox = Number(w.offset_x || 0);
    var oy = Number(w.offset_y || 0);
    var ww = Math.max(24, Number(w.w || 160));
    var wh = Math.max(24, Number(w.h || 48));
    var x = orig[0] + ox;
    var y = orig[1] + oy;
    if ((w.anchor || '').indexOf('right') >= 0) x = orig[0] + ox - ww;
    else if ((w.anchor || '') === 'top_center' || (w.anchor || '') === 'center' || (w.anchor || '') === 'bottom_center') x = orig[0] + ox - ww * 0.5;
    if ((w.anchor || '').indexOf('bottom') === 0) y = orig[1] + oy - wh;
    else if ((w.anchor || '').indexOf('center') === 0) y = orig[1] + oy - wh * 0.5;
    return { x: x, y: y, w: ww, h: wh, ax: orig[0], ay: orig[1] };
  }

  function offsetsFromWidgetBox(anchor, x, y, ww, wh, vw, vh) {
    var orig = anchorOrigin(anchor || 'top_left', vw, vh);
    var ox = x - orig[0];
    var oy = y - orig[1];
    if (anchor.indexOf('right') >= 0) ox = (x + ww) - orig[0];
    else if (anchor === 'top_center' || anchor === 'center' || anchor === 'bottom_center') ox = (x + ww * 0.5) - orig[0];
    if (anchor.indexOf('bottom') === 0) oy = (y + wh) - orig[1];
    else if (anchor.indexOf('center') === 0) oy = (y + wh * 0.5) - orig[1];
    return { ox: Math.round(ox), oy: Math.round(oy) };
  }

  function buildTemplateWidgets(tplId) {
    if (tplId === 'boss_arena_hud') {
      return [
        { id: 'boss_phase_bar',    kind: 'boss_bar',  label: 'Cyber-Baron Health', anchor: 'top_center',   binding: 'boss.hp_pct',      offset_x: 0,   offset_y: 36,  w: 680, h: 56, visor_tilt: false, visible: true, locked: false },
        { id: 'weapon_reticle',    kind: 'reticle',   label: 'Combat Reticle',     anchor: 'center',       binding: 'weapon.spread',    offset_x: 0,   offset_y: 0,   w: 92,  h: 92, visor_tilt: false, visible: true, locked: false },
        { id: 'vitals_bar',        kind: 'bar',       label: 'Slayer Health',      anchor: 'bottom_left',  binding: 'player.health',    offset_x: 48,  offset_y: -40, w: 320, h: 68, visor_tilt: true,  visible: true, locked: false },
        { id: 'armor_arc',         kind: 'radial',    label: 'Praetor Armor',      anchor: 'bottom_left',  binding: 'player.armor',     offset_x: 384, offset_y: -40, w: 108, h: 108, visor_tilt: true, visible: true, locked: false },
        { id: 'ammo_readout',      kind: 'text',      label: 'Clip & Reserve',     anchor: 'bottom_right', binding: 'weapon.clip',      offset_x: -48, offset_y: -40, w: 256, h: 68, visor_tilt: true,  visible: true, locked: false }
      ];
    }
    if (tplId === 'arcade_terminal_3d') {
      return [
        { id: 'term_header',       kind: 'text',         label: 'UAC Override Header', anchor: 'top_center',   binding: 'net.var.objective', offset_x: 0,    offset_y: 44,  w: 560, h: 64, visor_tilt: false, visible: true, locked: false },
        { id: 'reactor_gauge',     kind: 'radial',       label: 'Core Pressure',       anchor: 'center_left',  binding: 'boss.hp_pct',       offset_x: 96,   offset_y: -20, w: 180, h: 180, visor_tilt: false, visible: true, locked: false },
        { id: 'btn_unlock_bay',    kind: 'terminal_btn', label: 'Unlock Airlock [1]',  anchor: 'center_right', binding: 'net.var.keypad_ok', offset_x: -96,  offset_y: -64, w: 320, h: 84, visor_tilt: false, visible: true, locked: false },
        { id: 'btn_purge_vent',    kind: 'terminal_btn', label: 'Vent Plasma [2]',     anchor: 'center_right', binding: 'net.var.keypad_ok', offset_x: -96,  offset_y: 48,  w: 320, h: 84, visor_tilt: false, visible: true, locked: false }
      ];
    }
    if (tplId === 'coop_squad_hud') {
      return [
        { id: 'squad_card_p2',     kind: 'coop_card', label: 'Co-op Squad Status', anchor: 'top_right',    binding: 'net.var.squad_hp', offset_x: -48, offset_y: 40,  w: 288, h: 92, visor_tilt: true,  visible: true, locked: false },
        { id: 'mission_text',      kind: 'text',      label: 'Directive Readout',  anchor: 'top_left',     binding: 'net.var.objective', offset_x: 48, offset_y: 40,  w: 312, h: 56, visor_tilt: true,  visible: true, locked: false },
        { id: 'weapon_reticle',    kind: 'reticle',   label: 'Combat Reticle',     anchor: 'center',       binding: 'weapon.spread',    offset_x: 0,   offset_y: 0,   w: 92,  h: 92, visor_tilt: false, visible: true, locked: false },
        { id: 'vitals_bar',        kind: 'bar',       label: 'Slayer Health',      anchor: 'bottom_left',  binding: 'player.health',    offset_x: 48,  offset_y: -40, w: 328, h: 72, visor_tilt: true,  visible: true, locked: false },
        { id: 'ammo_readout',      kind: 'text',      label: 'Ammo Counter',       anchor: 'bottom_right', binding: 'weapon.clip',      offset_x: -48, offset_y: -40, w: 264, h: 72, visor_tilt: true,  visible: true, locked: false }
      ];
    }
    return [
      { id: 'mission_directive', kind: 'text',      label: 'Mission Directive',  anchor: 'top_left',     binding: 'net.var.objective', offset_x: 78,   offset_y: 52,  w: 296, h: 56,  visor_tilt: true,  visible: true, locked: false },
      { id: 'coop_squad_card',   kind: 'coop_card', label: 'Squad Telemetry',    anchor: 'top_right',    binding: 'net.var.squad_hp',  offset_x: -78,  offset_y: 52,  w: 272, h: 76,  visor_tilt: true,  visible: true, locked: false },
      { id: 'weapon_reticle',    kind: 'reticle',   label: 'Dynamic Reticle',    anchor: 'center',       binding: 'weapon.spread',     offset_x: 0,    offset_y: 0,   w: 92,  h: 92,  visor_tilt: false, visible: true, locked: false },
      { id: 'health_bar',        kind: 'bar',       label: 'Slayer Health',      anchor: 'bottom_left',  binding: 'player.health',     offset_x: 78,   offset_y: -52, w: 328, h: 72,  visor_tilt: true,  visible: true, locked: false },
      { id: 'armor_radial',      kind: 'radial',    label: 'Praetor Armor',      anchor: 'bottom_left',  binding: 'player.armor',      offset_x: 424,  offset_y: -52, w: 108, h: 108, visor_tilt: true,  visible: true, locked: false },
      { id: 'equip_icon',        kind: 'sprite',    label: 'Equipment',          anchor: 'bottom_right', binding: 'weapon.equipment',  offset_x: -364, offset_y: -52, w: 78,  h: 72,  visor_tilt: true,  visible: true, locked: false },
      { id: 'ammo_counter',      kind: 'text',      label: 'Clip & Reserve',     anchor: 'bottom_right', binding: 'weapon.clip',       offset_x: -78,  offset_y: -52, w: 264, h: 72,  visor_tilt: true,  visible: true, locked: false }
    ];
  }

  function ensureStyles() {
    if (document.getElementById('df-wbhud-styles')) return;
    var st = document.createElement('style');
    st.id = 'df-wbhud-styles';
    st.textContent = [
      '.wbhud-add-pop { left:0; top:26px; min-width:236px; z-index:1950; }',
      '.wbhud-sim-bar { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:6px; padding:5px 8px; background:var(--panel2); border-bottom:1px solid var(--border); font-size:10.5px; }',
      '.wbhud-sim-cell { display:flex; flex-direction:column; gap:2px; min-width:0; }',
      '.wbhud-sim-lbl { display:flex; justify-content:space-between; color:var(--muted); font-variant-numeric:tabular-nums; }',
      '.wbhud-sim-cell input[type=range] { width:100%; height:16px; margin:0; accent-color:var(--accent); }',
      '.wbhud-sim-cell select { height:20px; font-size:10.5px; padding:0 16px 0 4px; }',
      '.wbhud-readout { font-family:Consolas, "Courier New", monospace; font-size:10.5px; padding:6px 8px; border-left:2px solid var(--border2); background:var(--panel2); color:var(--text); white-space:pre-wrap; }',
      '.wbhud-handle { cursor:nwse-resize; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function mountHudBswfWorkbench(el, api, defaultTab) {
    if (!el) return;
    ensureStyles();

    var rawIv = (api && api.initialView) ? String(api.initialView) : '';
    if (rawIv === 'terminal') rawIv = 'kiosk';
    var startTab = (rawIv === 'hud' || rawIv === 'gui' || rawIv === 'font' || rawIv === 'kiosk')
      ? rawIv
      : (defaultTab || 'hud');

    var uiState = {
      tab: startTab,
      templateId: startTab === 'gui' ? 'arcade_terminal_3d' : 'visor_combat',
      hudName: 'praetor_visor',
      hudTitle: 'Praetor Tactical Visor',
      reticleStyle: 'praetor_chevron',
      aspect: '16:9',
      gridSnap: 8,
      visorTilt: true,
      addMenuOpen: false,
      widgets: buildTemplateWidgets(startTab === 'gui' ? 'arcade_terminal_3d' : 'visor_combat'),
      selectedId: 'health_bar',
      guides: [],
      simHp: 100,
      simArmor: 75,
      simAmmo: 30,
      simState: 'combat_nominal',
      codeFormat: 'decl',
      hudsCatalog: [],
      guisCatalog: [],
      guiName: 'uac_console',
      guiTitle: 'UAC Security Console',
      guiKind: 'security_console',
      guiFw: 1280,
      guiFh: 720,
      guiWw: 48,
      guiWh: 27,
      decompPath: 'movies/uac_console.bswf',
      fontTtf: 'C:\\Windows\\Fonts\\consola.ttf',
      fontName: 'uac_mono',
      fontSize: 48,
      fontPad: 4,
      fontLo: 32,
      fontHi: 126,
      fontExtra: '',
      fontReadout: 'Ready to bake signed distance-field (idf+) font atlas.',
      guiReadout: 'Interactive 3D world touchscreen entity + BSW v23 movie + co-op script.',
      status: 'Drag widgets on the snap-grid stage; switch 16:9 / 16:10 / 21:9 to verify responsive anchors.',
      idSeq: 10
    };
    if (uiState.widgets[0] && !uiState.widgets.some(function (w) { return w.id === uiState.selectedId; })) {
      uiState.selectedId = uiState.widgets[0].id;
    }

    function selectedWidget() {
      for (var i = 0; i < uiState.widgets.length; i++) {
        if (uiState.widgets[i].id === uiState.selectedId) return uiState.widgets[i];
      }
      return uiState.widgets[0] || null;
    }

    function generateHudCode(format) {
      var nm = uiState.tab === 'gui' ? uiState.guiName : uiState.hudName;
      if (format === 'lua') {
        var bindLines = uiState.widgets.map(function (w) {
          return '  hud.set_widget("' + w.id + '", { binding = "' + (w.binding || 'player.health') + '", visible = ' + (w.visible !== false ? 'true' : 'false') + ' })';
        }).join('\n');
        return [
          'api = 1',
          '-- Generated by Doomforge Phase 7 HUD & 3D Screen Designer (' + nm + ')',
          'local M = {}',
          '',
          'on.player_spawn(function(p)',
          '  if net.is_host() then',
          '    net.set_var("squad_hp", 100)',
          '  end',
          bindLines,
          'end)',
          '',
          'return M',
          ''
        ].join('\n');
      }
      if (format === 'json') {
        return JSON.stringify({
          schema: 'doomforge.hud/1',
          name: nm,
          title: uiState.tab === 'gui' ? uiState.guiTitle : uiState.hudTitle,
          mode: uiState.tab === 'gui' ? 'world_screen_3d' : 'visor_hud',
          aspect_verified: ['16:9', '16:10', '21:9'],
          grid_snap_px: uiState.gridSnap,
          visor_tilt: uiState.visorTilt,
          reticle_style: uiState.reticleStyle,
          widgets: uiState.widgets
        }, null, 2) + '\n';
      }
      var wBlocks = uiState.widgets.map(function (w) {
        return [
          '    ' + w.id + ' {',
          '        archetype "' + (w.kind || 'bar') + '"',
          '        label "' + (w.label || w.id) + '"',
          '        anchor "' + (w.anchor || 'top_left') + '"',
          '        binding "' + (w.binding || 'player.health') + '"',
          '        offset { ' + Math.round(w.offset_x || 0) + ', ' + Math.round(w.offset_y || 0) + ' }',
          '        size { ' + Math.round(w.w || 160) + ', ' + Math.round(w.h || 48) + ' }',
          '        visorTilt ' + (w.visor_tilt ? 'yes' : 'no'),
          '    }'
        ].join('\n');
      }).join('\n');
      return [
        '// Doomforge Phase 7 HUD & 3D Screen Declaration (' + nm + ')',
        '{',
        '    type "' + (uiState.tab === 'gui' ? 'gui_terminal_3d' : 'hud') + '"',
        '    name "' + (uiState.tab === 'gui' ? uiState.guiTitle : uiState.hudTitle) + '"',
        '    swf "movies/' + nm + (uiState.tab === 'gui' ? '.bswf' : '_hud.bswf') + '"',
        '    reticle "' + uiState.reticleStyle + '"',
        '    widgets {',
        wBlocks,
        '    }',
        '}',
        ''
      ].join('\n');
    }

    function simValueForBinding(binding) {
      var b = String(binding || 'player.health');
      if (b === 'player.health') return { pct: Math.min(1, uiState.simHp / 100), text: uiState.simHp + ' HP', crit: uiState.simHp <= 25 || uiState.simState === 'low_health_critical' };
      if (b === 'player.armor') return { pct: Math.min(1, uiState.simArmor / 100), text: uiState.simArmor + ' AP', crit: false };
      if (b === 'weapon.clip' || b === 'weapon.reserve') return { pct: Math.min(1, uiState.simAmmo / 60), text: uiState.simAmmo + ' / 180', crit: uiState.simAmmo <= 5 };
      if (b === 'boss.hp_pct') return { pct: uiState.simState === 'boss_phase_2' ? 0.42 : 0.78, text: uiState.simState === 'boss_phase_2' ? 'PHASE 2  42%' : '78%', crit: uiState.simState === 'boss_phase_2' };
      if (b === 'net.var.squad_hp') return { pct: uiState.simState === 'coop_teammate_downed' ? 0.12 : 0.92, text: uiState.simState === 'coop_teammate_downed' ? 'P2 DOWNED' : 'P2 92 HP', crit: uiState.simState === 'coop_teammate_downed' };
      if (b === 'net.var.keypad_ok') return { pct: 1, text: 'PRESS [USE]', crit: false };
      return { pct: 0.85, text: uiState.simState === 'glory_kill_ready' ? 'GLORY KILL' : 'ACTIVE', crit: false };
    }

    function renderWidgetGlyphSvg(w, box, isSel, vw, vh) {
      var sv = simValueForBinding(w.binding);
      var outOfSafe = (box.x < vw * 0.03 || box.y < vh * 0.03 || (box.x + box.w) > vw * 0.97 || (box.y + box.h) > vh * 0.97);
      var stroke = outOfSafe ? 'var(--dangerText)' : (isSel ? 'var(--accent)' : (sv.crit ? 'var(--danger)' : 'var(--border2)'));
      var fill = sv.crit ? 'color-mix(in srgb, var(--dangerBg) 78%, var(--panel))'
        : (isSel ? 'color-mix(in srgb, var(--accentBg) 68%, var(--panel))' : 'color-mix(in srgb, var(--panel2) 86%, transparent)');

      var skew = '';
      if (uiState.visorTilt && w.visor_tilt && uiState.tab === 'hud') {
        var normX = ((box.x + box.w * 0.5) / vw) - 0.5;
        var skewDeg = (-normX * 4.8).toFixed(2);
        var cx = (box.x + box.w * 0.5).toFixed(1);
        var cy = (box.y + box.h * 0.5).toFixed(1);
        skew = ' transform="translate(' + cx + ',' + cy + ') skewY(' + skewDeg + ') translate(-' + cx + ',-' + cy + ')"';
      }

      var parts = [];
      parts.push('<g class="wbhud-w-node" data-wid="' + esc(w.id) + '"' + skew + ' style="cursor:' + (w.locked ? 'not-allowed' : 'move') + ';">');

      if (w.kind === 'reticle') {
        var rcx = box.x + box.w * 0.5;
        var rcy = box.y + box.h * 0.5;
        var rad = Math.min(box.w, box.h) * 0.36 + (1 - sv.pct) * 8;
        parts.push('<rect x="' + box.x.toFixed(1) + '" y="' + box.y.toFixed(1) + '" width="' + box.w.toFixed(1) + '" height="' + box.h.toFixed(1) + '" fill="transparent" stroke="' + (isSel ? 'var(--accent)' : 'transparent') + '" stroke-width="2" stroke-dasharray="6 4" />');
        if (uiState.reticleStyle !== 'hidden') {
          parts.push('<circle cx="' + rcx.toFixed(1) + '" cy="' + rcy.toFixed(1) + '" r="' + rad.toFixed(1) + '" fill="none" stroke="var(--accent)" stroke-width="3" />');
          parts.push('<circle cx="' + rcx.toFixed(1) + '" cy="' + rcy.toFixed(1) + '" r="3.5" fill="var(--ok)" />');
          parts.push('<line x1="' + (rcx - rad - 12).toFixed(1) + '" y1="' + rcy.toFixed(1) + '" x2="' + (rcx - rad + 4).toFixed(1) + '" y2="' + rcy.toFixed(1) + '" stroke="var(--text)" stroke-width="2.5" />');
          parts.push('<line x1="' + (rcx + rad - 4).toFixed(1) + '" y1="' + rcy.toFixed(1) + '" x2="' + (rcx + rad + 12).toFixed(1) + '" y2="' + rcy.toFixed(1) + '" stroke="var(--text)" stroke-width="2.5" />');
        }
      } else if (w.kind === 'radial') {
        var acx = box.x + box.w * 0.5;
        var acy = box.y + box.h * 0.5;
        var ar = Math.max(12, Math.min(box.w, box.h) * 0.38);
        var circ = 2 * Math.PI * ar;
        var dash = (circ * Math.max(0.04, sv.pct)).toFixed(1);
        parts.push('<rect x="' + box.x.toFixed(1) + '" y="' + box.y.toFixed(1) + '" width="' + box.w.toFixed(1) + '" height="' + box.h.toFixed(1) + '" rx="8" fill="' + fill + '" stroke="' + stroke + '" stroke-width="2.5" />');
        parts.push('<circle cx="' + acx.toFixed(1) + '" cy="' + acy.toFixed(1) + '" r="' + ar.toFixed(1) + '" fill="none" stroke="var(--border2)" stroke-width="8" />');
        parts.push('<circle cx="' + acx.toFixed(1) + '" cy="' + acy.toFixed(1) + '" r="' + ar.toFixed(1) + '" fill="none" stroke="var(--asset-teal)" stroke-width="8" stroke-dasharray="' + dash + ' ' + circ.toFixed(1) + '" transform="rotate(-90 ' + acx.toFixed(1) + ' ' + acy.toFixed(1) + ')" />');
        parts.push('<text x="' + acx.toFixed(1) + '" y="' + (acy + 7).toFixed(1) + '" fill="var(--text)" font-size="20" font-weight="600" font-family="Consolas, monospace" text-anchor="middle">' + esc(sv.text) + '</text>');
      } else if (w.kind === 'sprite') {
        var scx = box.x + box.w * 0.5;
        var scy = box.y + box.h * 0.5;
        var sr = Math.min(box.w, box.h) * 0.28;
        parts.push('<rect x="' + box.x.toFixed(1) + '" y="' + box.y.toFixed(1) + '" width="' + box.w.toFixed(1) + '" height="' + box.h.toFixed(1) + '" rx="6" fill="' + fill + '" stroke="' + stroke + '" stroke-width="2.5" />');
        parts.push('<polygon points="' + scx.toFixed(1) + ',' + (scy - sr).toFixed(1) + ' ' + (scx + sr).toFixed(1) + ',' + scy.toFixed(1) + ' ' + scx.toFixed(1) + ',' + (scy + sr).toFixed(1) + ' ' + (scx - sr).toFixed(1) + ',' + scy.toFixed(1) + '" fill="color-mix(in srgb, var(--asset-gold) 30%, transparent)" stroke="var(--asset-gold)" stroke-width="2.5" />');
      } else {
        parts.push('<rect x="' + box.x.toFixed(1) + '" y="' + box.y.toFixed(1) + '" width="' + box.w.toFixed(1) + '" height="' + box.h.toFixed(1) + '" rx="6" fill="' + fill + '" stroke="' + stroke + '" stroke-width="2.5" />');
        if (w.kind === 'bar' || w.kind === 'boss_bar') {
          var barH = Math.max(10, box.h * 0.28);
          var barY = box.y + box.h - barH - 10;
          var barW = Math.max(8, (box.w - 24) * Math.max(0.03, sv.pct));
          var barCol = w.kind === 'boss_bar' ? 'var(--asset-rust)' : (sv.crit ? 'var(--danger)' : 'var(--ok)');
          parts.push('<rect x="' + (box.x + 12).toFixed(1) + '" y="' + barY.toFixed(1) + '" width="' + Math.max(8, box.w - 24).toFixed(1) + '" height="' + barH.toFixed(1) + '" rx="3" fill="var(--field)" />');
          parts.push('<rect x="' + (box.x + 12).toFixed(1) + '" y="' + barY.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + barH.toFixed(1) + '" rx="3" fill="' + barCol + '" />');
        } else if (w.kind === 'terminal_btn') {
          parts.push('<rect x="' + (box.x + 8).toFixed(1) + '" y="' + (box.y + 8).toFixed(1) + '" width="' + Math.max(8, box.w - 16).toFixed(1) + '" height="' + Math.max(8, box.h - 16).toFixed(1) + '" rx="4" fill="none" stroke="var(--asset-violet)" stroke-width="2" />');
        }
        parts.push('<text x="' + (box.x + 14).toFixed(1) + '" y="' + (box.y + 24).toFixed(1) + '" fill="var(--muted)" font-size="17" font-family="Segoe UI, sans-serif">' + esc(w.label || w.id) + '</text>');
        parts.push('<text x="' + (box.x + box.w - 14).toFixed(1) + '" y="' + (box.y + 26).toFixed(1) + '" fill="var(--text)" font-size="21" font-weight="600" font-family="Consolas, monospace" text-anchor="end">' + esc(sv.text) + '</text>');
      }
      parts.push('</g>');

      if (isSel) {
        var px = box.x + box.w * 0.5;
        var py = box.y + box.h * 0.5;
        if (w.anchor.indexOf('left') >= 0) px = box.x;
        else if (w.anchor.indexOf('right') >= 0) px = box.x + box.w;
        if (w.anchor.indexOf('top') === 0) py = box.y;
        else if (w.anchor.indexOf('bottom') === 0) py = box.y + box.h;

        parts.push('<line x1="' + box.ax.toFixed(1) + '" y1="' + box.ay.toFixed(1) + '" x2="' + px.toFixed(1) + '" y2="' + py.toFixed(1) + '" stroke="var(--accent)" stroke-width="2.2" stroke-dasharray="7 5" pointer-events="none" />');
        parts.push('<circle cx="' + box.ax.toFixed(1) + '" cy="' + box.ay.toFixed(1) + '" r="7" fill="var(--accent)" pointer-events="none" />');

        if (!w.locked) {
          var hs = 14;
          var hCoords = {
            nw: [box.x, box.y],
            n:  [box.x + box.w * 0.5, box.y],
            ne: [box.x + box.w, box.y],
            e:  [box.x + box.w, box.y + box.h * 0.5],
            se: [box.x + box.w, box.y + box.h],
            s:  [box.x + box.w * 0.5, box.y + box.h],
            sw: [box.x, box.y + box.h],
            w:  [box.x, box.y + box.h * 0.5]
          };
          for (var hi = 0; hi < HANDLE_DIRS.length; hi++) {
            var hd = HANDLE_DIRS[hi];
            var hc = hCoords[hd];
            parts.push('<rect class="wbhud-handle" data-hdir="' + hd + '" data-wid="' + esc(w.id) + '" x="' + (hc[0] - hs * 0.5).toFixed(1) + '" y="' + (hc[1] - hs * 0.5).toFixed(1) + '" width="' + hs + '" height="' + hs + '" rx="2" fill="var(--panel)" stroke="var(--accent)" stroke-width="2.5" />');
          }
        }
      }
      return { svg: parts.join(''), hazard: outOfSafe ? 1 : 0 };
    }

    function paintCanvasSvg() {
      var svg = el.querySelector('#wbhudSvg');
      if (!svg) return;
      var isGui = (uiState.tab === 'gui');
      var spec = isGui
        ? { width: Math.max(320, uiState.guiFw || 1280), height: Math.max(240, uiState.guiFh || 720), label: '3D World Screen (' + uiState.guiFw + 'x' + uiState.guiFh + 'px | ' + uiState.guiWw + 'x' + uiState.guiWh + 'u)' }
        : (ASPECT_SPECS[uiState.aspect] || ASPECT_SPECS['16:9']);

      var vw = spec.width;
      var vh = spec.height;
      svg.setAttribute('viewBox', '0 0 ' + vw + ' ' + vh);

      var parts = [];
      parts.push('<rect x="0" y="0" width="' + vw + '" height="' + vh + '" fill="color-mix(in srgb, var(--chrome) 72%, var(--bg))" stroke="var(--border2)" stroke-width="3" />');

      var gStep = Math.max(64, (uiState.gridSnap || 8) * 12);
      for (var gx = gStep; gx < vw; gx += gStep) {
        parts.push('<line x1="' + gx + '" y1="0" x2="' + gx + '" y2="' + vh + '" stroke="color-mix(in srgb, var(--border) 55%, transparent)" stroke-width="1.2" />');
      }
      for (var gy = gStep; gy < vh; gy += gStep) {
        parts.push('<line x1="0" y1="' + gy + '" x2="' + vw + '" y2="' + gy + '" stroke="color-mix(in srgb, var(--border) 55%, transparent)" stroke-width="1.2" />');
      }

      if (uiState.visorTilt && !isGui) {
        parts.push('<path d="M 36 88 Q ' + (vw * 0.5) + ' 20 ' + (vw - 36) + ' 88" fill="none" stroke="color-mix(in srgb, var(--accent) 26%, transparent)" stroke-width="2" />');
        parts.push('<path d="M 36 ' + (vh - 88) + ' Q ' + (vw * 0.5) + ' ' + (vh - 20) + ' ' + (vw - 36) + ' ' + (vh - 88) + '" fill="none" stroke="color-mix(in srgb, var(--accent) 26%, transparent)" stroke-width="2" />');
      }

      var sx0 = vw * 0.035, sy0 = vh * 0.04;
      parts.push('<rect x="' + sx0.toFixed(1) + '" y="' + sy0.toFixed(1) + '" width="' + (vw - sx0 * 2).toFixed(1) + '" height="' + (vh - sy0 * 2).toFixed(1) + '" fill="none" stroke="var(--border2)" stroke-width="2" stroke-dasharray="12 8" />');
      parts.push('<line x1="' + (vw * 0.5) + '" y1="' + (vh * 0.5 - 32) + '" x2="' + (vw * 0.5) + '" y2="' + (vh * 0.5 + 32) + '" stroke="var(--border2)" stroke-width="1.5" />');
      parts.push('<line x1="' + (vw * 0.5 - 32) + '" y1="' + (vh * 0.5) + '" x2="' + (vw * 0.5 + 32) + '" y2="' + (vh * 0.5) + '" stroke="var(--border2)" stroke-width="1.5" />');

      var hazards = 0;
      for (var i = 0; i < uiState.widgets.length; i++) {
        var w = uiState.widgets[i];
        if (w.visible === false) continue;
        var box = widgetBoxFromAnchor(w, vw, vh);
        var res = renderWidgetGlyphSvg(w, box, w.id === uiState.selectedId, vw, vh);
        parts.push(res.svg);
        hazards += res.hazard;
      }

      for (var gi = 0; gi < uiState.guides.length; gi++) {
        var gd = uiState.guides[gi];
        if (gd.axis === 'x') {
          parts.push('<line x1="' + gd.pos.toFixed(1) + '" y1="0" x2="' + gd.pos.toFixed(1) + '" y2="' + vh + '" stroke="var(--accent)" stroke-width="2.5" stroke-dasharray="8 4" pointer-events="none" />');
        } else {
          parts.push('<line x1="0" y1="' + gd.pos.toFixed(1) + '" x2="' + vw + '" y2="' + gd.pos.toFixed(1) + '" stroke="var(--accent)" stroke-width="2.5" stroke-dasharray="8 4" pointer-events="none" />');
        }
      }

      parts.push('<text x="' + (vw - sx0 - 8).toFixed(1) + '" y="' + (vh - 14) + '" fill="var(--muted)" font-size="18" font-family="Consolas, monospace" text-anchor="end" pointer-events="none">' +
        esc(spec.label) + ' | Snap ' + (uiState.gridSnap ? (uiState.gridSnap + 'px') : 'Off') + '</text>');

      svg.innerHTML = parts.join('');
      var hzEl = el.querySelector('#wbhudHazardBadge');
      if (hzEl) {
        hzEl.textContent = hazards === 0 ? (uiState.aspect + ' safe (0 clipping)') : (hazards + ' safe-zone warning(s)');
      }
    }

    function syncBackendPreview() {
      var rec = {
        name: uiState.hudName,
        title: uiState.hudTitle,
        reticle_style: uiState.reticleStyle,
        visor_tilt_enabled: uiState.visorTilt,
        visor_yaw_deg: 11.5,
        visor_curvature: 0.055,
        telemetry_mode: uiState.simState,
        widgets: uiState.widgets
      };
      if (api && api.post) {
        api.post({ cmd: 'composerPreview', domain: 'hud', docJson: JSON.stringify(rec) });
      }
      if (api && api.getModDir && api.getModDir()) {
        callWbSerial(api, 'hud', 'evaluate_hud_layout', {
          recipe: rec,
          telemetry_mode: uiState.simState
        }).catch(function () {});
      }
    }

    function refreshCatalogs() {
      if (api && api.post) api.post({ cmd: 'composerList', domain: 'hud' });
      if (!api || !api.getModDir || !api.getModDir()) return;
      callWbSerial(api, 'hud', 'list_huds', {}).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && Array.isArray(d.huds)) {
          uiState.hudsCatalog = d.huds.map(function (h) { return h.name; });
          render();
        }
      }).catch(function () {});
      callWbSerial(api, 'bswf', 'list_guis', {}).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && Array.isArray(d.guis)) {
          uiState.guisCatalog = d.guis.map(function (g) { return g.name; });
          render();
        }
      }).catch(function () {});
    }

    function renderCanvasAndInspectorSection(isGui) {
      var addMenuHtml = WIDGET_ARCHETYPES.map(function (a) {
        return '<button type="button" role="menuitem" data-add-wkind="' + esc(a.kind) + '">' +
          iconUse(a.icon, a.tone) + '<span>' + esc(a.label) + '</span></button>';
      }).join('');

      var layersHtml = uiState.widgets.map(function (w, idx) {
        var arch = WIDGET_ARCHETYPES[0];
        for (var i = 0; i < WIDGET_ARCHETYPES.length; i++) {
          if (WIDGET_ARCHETYPES[i].kind === w.kind) { arch = WIDGET_ARCHETYPES[i]; break; }
        }
        var sel = (w.id === uiState.selectedId);
        return '<div class="p7-outliner-row' + (sel ? ' selected' : '') + (w.visible === false ? ' is-hidden' : '') + '" data-sel-wid="' + esc(w.id) + '">' +
          iconUse(arch.icon, arch.tone) +
          '<span class="p7-outliner-name">' + esc(w.label || w.id) + '</span>' +
          '<span class="p7-outliner-meta">' + esc(w.anchor) + '</span>' +
          '<button type="button" class="p7-mini-btn" data-move-wid="' + idx + '" data-dir="-1" title="Move layer up">' + iconUse('arrow-up') + '</button>' +
          '<button type="button" class="p7-mini-btn" data-move-wid="' + idx + '" data-dir="1" title="Move layer down">' + iconUse('arrow-down') + '</button>' +
          '<button type="button" class="p7-mini-btn' + (w.visible !== false ? ' on' : '') + '" data-vis-wid="' + esc(w.id) + '" title="Toggle visibility">' + iconUse(w.visible !== false ? 'eye' : 'eye-off') + '</button>' +
          '<button type="button" class="p7-mini-btn' + (w.locked ? ' on' : '') + '" data-lock-wid="' + esc(w.id) + '" title="Toggle lock">' + iconUse(w.locked ? 'lock' : 'unlock') + '</button>' +
          '<button type="button" class="p7-mini-btn" data-del-wid="' + esc(w.id) + '" title="Delete widget">' + iconUse('trash-2') + '</button>' +
        '</div>';
      }).join('');

      var sel = selectedWidget();
      var inspHtml = '';
      if (sel) {
        var dis = sel.locked ? ' disabled' : '';
        var pinGridHtml = ANCHORS.map(function (a) {
          return '<button type="button" class="p7-pin-btn' + (sel.anchor === a ? ' active' : '') + '" data-pin-anc="' + a + '" title="Pin to ' + a + '"' + dis + '></button>';
        }).join('');
        var bindOpts = DATA_BINDINGS.slice();
        if (sel.binding && bindOpts.indexOf(sel.binding) < 0) bindOpts.unshift(sel.binding);

        inspHtml = [
          '<div class="p7-cat-head">' + iconUse('sliders', 'ab-violet') + '<span>Selected Widget Inspector</span><span class="p7-cat-meta">' + esc(sel.id) + '</span></div>',
          '<div class="p7-pg">',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">ID &amp; Label</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" class="mono" id="wbhud-w-id" value="' + esc(sel.id) + '"' + dis + '>',
          '      <input type="text" id="wbhud-w-lbl" value="' + esc(sel.label || '') + '"' + dis + '>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">9-Point Anchor Pin</div>',
          '    <div class="p7-pg-ctl">',
          '      <div class="p7-pin-grid" role="group" aria-label="9-point responsive anchor">' + pinGridHtml + '</div>',
          '      <select id="wbhud-w-anc"' + dis + '>' +
                   ANCHORS.map(function (a) { return '<option value="' + a + '"' + (sel.anchor === a ? ' selected' : '') + '>' + a + '</option>'; }).join('') +
          '      </select>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Offset X / Y &amp; W / H</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="number" class="mono" id="wbhud-w-ox" value="' + Math.round(sel.offset_x || 0) + '" title="Offset X"' + dis + '>',
          '      <input type="number" class="mono" id="wbhud-w-oy" value="' + Math.round(sel.offset_y || 0) + '" title="Offset Y"' + dis + '>',
          '      <input type="number" class="mono" id="wbhud-w-w" value="' + Math.round(sel.w || 160) + '" min="24" title="Width"' + dis + '>',
          '      <input type="number" class="mono" id="wbhud-w-h" value="' + Math.round(sel.h || 48) + '" min="24" title="Height"' + dis + '>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Data Binding</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" class="mono" id="wbhud-w-bind" list="wbhud-bind-list" value="' + esc(sel.binding || 'player.health') + '"' + dis + '>',
          '      <datalist id="wbhud-bind-list">' + bindOpts.map(function (b) { return '<option value="' + esc(b) + '"></option>'; }).join('') + '</datalist>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">' + (isGui ? 'Screen Header &amp; Kind' : 'Reticle &amp; Visor Tilt') + '</div>',
          '    <div class="p7-pg-ctl">' +
                 (isGui
                   ? ('<input type="text" id="wbhudGuiTitle" value="' + esc(uiState.guiTitle) + '">' +
                      '<select id="wbhudGuiKind">' + TERMINAL_KINDS.map(function (k) { return '<option value="' + k.id + '"' + (uiState.guiKind === k.id ? ' selected' : '') + '>' + esc(k.label) + '</option>'; }).join('') + '</select>')
                   : ('<select id="wbhudReticle">' + RETICLE_STYLES.map(function (r) { return '<option value="' + r.id + '"' + (uiState.reticleStyle === r.id ? ' selected' : '') + '>' + esc(r.label) + '</option>'; }).join('') + '</select>' +
                      '<label class="df-check" title="Praetor 2.5D visor curvature"><input type="checkbox" id="wbhudTiltChk"' + (uiState.visorTilt ? ' checked' : '') + '><span>Tilt</span></label>')) +
          '    </div>',
          '  </div>',
          (isGui ? (
            '  <div class="p7-pg-row">' +
            '    <div class="p7-pg-lbl">Resolution &amp; World (u)</div>' +
            '    <div class="p7-pg-ctl">' +
            '      <input type="number" class="mono" id="wbhudGuiFw" value="' + uiState.guiFw + '" title="Pixel Width">' +
            '      <input type="number" class="mono" id="wbhudGuiFh" value="' + uiState.guiFh + '" title="Pixel Height">' +
            '      <input type="number" class="mono" id="wbhudGuiWw" value="' + uiState.guiWw + '" title="World Width (u)">' +
            '      <input type="number" class="mono" id="wbhudGuiWh" value="' + uiState.guiWh + '" title="World Height (u)">' +
            '    </div>' +
            '  </div>' +
            '  <div class="p7-pg-row">' +
            '    <div class="p7-pg-lbl">Decompile .bswf</div>' +
            '    <div class="p7-pg-ctl">' +
            '      <input type="text" class="mono" id="wbhudDecompPath" value="' + esc(uiState.decompPath) + '">' +
            '      <button type="button" class="btn st-btn small" id="wbhudGuiDecompBtn">Decompile</button>' +
            '    </div>' +
            '  </div>'
          ) : ''),
          '</div>'
        ].join('\n');
      }

      return [
        /* Stage Toolbar */
        '<div class="p7-subbar">',
        '  <div class="df-menu-anchor">',
        '    <button type="button" class="btn st-btn small" id="wbhudAddWidgetBtn" aria-haspopup="menu" aria-expanded="' + (uiState.addMenuOpen ? 'true' : 'false') + '">+ Add Widget</button>',
        '    <div class="menu-popup df-menu-popup wbhud-add-pop" id="wbhudAddWidgetMenu" role="menu"' + (uiState.addMenuOpen ? '' : ' hidden') + '>' + addMenuHtml + '</div>',
        '  </div>',
        '  <label>Snap<select id="wbhudSnapSel" class="mono">' +
             [[4, '4px'], [8, '8px'], [16, '16px'], [0, 'Off']].map(function (s) {
               return '<option value="' + s[0] + '"' + (uiState.gridSnap === s[0] ? ' selected' : '') + '>' + s[1] + '</option>';
             }).join('') +
        '  </select></label>',
        (!isGui ? (
          '  <label>Aspect<select id="wbhudAspectSel">' +
               [['16:9', '16:9'], ['16:10', '16:10'], ['21:9', '21:9 Ultrawide']].map(function (a) {
                 return '<option value="' + a[0] + '"' + (uiState.aspect === a[0] ? ' selected' : '') + '>' + a[1] + '</option>';
               }).join('') +
          '  </select></label>'
        ) : '<span class="p7-unit">Surface ' + uiState.guiWw + 'u x ' + uiState.guiWh + 'u</span>'),
        '  <span class="spacer"></span>',
        '  <span class="p7-unit" id="wbhudHazardBadge">' + esc(uiState.aspect) + ' safe</span>',
        '</div>',

        /* Spacious 316px Interactive Snap-to-Grid Stage */
        '<div class="p7-stage p7-hud-stage" id="wbhudStageWrap">',
        '  <svg class="p7-hud-svg" id="wbhudSvg" viewBox="0 0 1920 1080" preserveAspectRatio="xMidYMid meet"></svg>',
        '</div>',

        /* Live Telemetry Simulator Scrubber Strip */
        '<div class="wbhud-sim-bar">',
        '  <div class="wbhud-sim-cell"><div class="wbhud-sim-lbl"><span>HP</span><b id="wbhudSimHpLbl">' + uiState.simHp + '</b></div><input type="range" id="wbhudSimHp" min="0" max="200" value="' + uiState.simHp + '"></div>',
        '  <div class="wbhud-sim-cell"><div class="wbhud-sim-lbl"><span>Armor</span><b id="wbhudSimArLbl">' + uiState.simArmor + '</b></div><input type="range" id="wbhudSimAr" min="0" max="150" value="' + uiState.simArmor + '"></div>',
        '  <div class="wbhud-sim-cell"><div class="wbhud-sim-lbl"><span>Ammo</span><b id="wbhudSimAmLbl">' + uiState.simAmmo + '</b></div><input type="range" id="wbhudSimAm" min="0" max="180" value="' + uiState.simAmmo + '"></div>',
        '  <div class="wbhud-sim-cell"><div class="wbhud-sim-lbl"><span>State</span></div><select id="wbhudSimState">' +
             [
               ['combat_nominal', 'Nominal'],
               ['low_health_critical', 'Low Health'],
               ['glory_kill_ready', 'Glory Kill'],
               ['boss_phase_2', 'Boss Phase 2'],
               ['coop_teammate_downed', 'Co-op Downed']
             ].map(function (st) {
               return '<option value="' + st[0] + '"' + (uiState.simState === st[0] ? ' selected' : '') + '>' + st[1] + '</option>';
             }).join('') +
        '  </select></div>',
        '</div>',

        /* Layer Stack */
        '<div class="p7-cat-head">' + iconUse('layers', 'ab-violet') + '<span>Widget Layers</span><span class="p7-cat-meta">' + uiState.widgets.length + ' widgets</span></div>',
        '<div class="p7-outliner" style="max-height:132px;">' + layersHtml + '</div>',

        inspHtml
      ].join('\n');
    }

    function renderFontTab() {
      return [
        '<div class="p7-pad-body">',
        '  <div class="st-section">',
        '    <div class="st-section-head"><h3 class="st-section-title">Signed Distance-Field Font Baker ("idf+")</h3></div>',
        '    <p class="st-note">Converts any TrueType (.ttf) or OpenType (.otf) font into a crisp scalable DOOM 2016 HUD and 3D terminal font atlas.</p>',
        '    <div class="p7-pg" style="border-top:1px solid var(--border);">',
        '      <div class="p7-pg-row"><div class="p7-pg-lbl">Source Font (.ttf/.otf)</div><div class="p7-pg-ctl"><input type="text" class="mono" id="wbhudFontTtf" value="' + esc(uiState.fontTtf) + '"></div></div>',
        '      <div class="p7-pg-row"><div class="p7-pg-lbl">Font Atlas Name</div><div class="p7-pg-ctl"><input type="text" class="mono" id="wbhudFontName" value="' + esc(uiState.fontName) + '"></div></div>',
        '      <div class="p7-pg-row"><div class="p7-pg-lbl">Point Size &amp; Padding</div><div class="p7-pg-ctl"><input type="number" id="wbhudFontSize" value="' + uiState.fontSize + '" min="8" max="160"><input type="number" id="wbhudFontPad" value="' + uiState.fontPad + '" min="1" max="16"></div></div>',
        '      <div class="p7-pg-row"><div class="p7-pg-lbl">Glyph Codepoint Range</div><div class="p7-pg-ctl"><input type="number" id="wbhudFontLo" value="' + uiState.fontLo + '" min="1"><input type="number" id="wbhudFontHi" value="' + uiState.fontHi + '" min="32"></div></div>',
        '      <div class="p7-pg-row"><div class="p7-pg-lbl">Extra Glyphs</div><div class="p7-pg-ctl"><input type="text" id="wbhudFontExtra" value="' + esc(uiState.fontExtra) + '" placeholder="Optional extra glyphs"></div></div>',
        '    </div>',
        '    <div class="wbhud-readout" id="wbhudFontReadout" style="margin-top:8px;">' + esc(uiState.fontReadout) + '</div>',
        '    <div style="display:flex;justify-content:flex-end;gap:6px;margin-top:8px;">',
        '      <button type="button" class="btn st-btn" id="wbhudFontInspectBtn">Inspect Font</button>',
        '      <button type="button" class="btn st-btn primary" id="wbhudFontBakeBtn">Bake Font</button>',
        '    </div>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function render() {
      if (!el.isConnected) return;
      var isGui = (uiState.tab === 'gui');
      var isFont = (uiState.tab === 'font');
      var isKiosk = (uiState.tab === 'kiosk');
      var activeDocName = isGui ? uiState.guiName : uiState.hudName;
      var catList = (isGui ? uiState.guisCatalog : uiState.hudsCatalog).slice();
      if (catList.indexOf(activeDocName) < 0) catList.unshift(activeDocName);

      var tplOpts = [
        ['visor_combat',       'Visor Combat'],
        ['boss_arena_hud',     'Boss Arena HUD'],
        ['coop_squad_hud',     'Co-op Squad HUD'],
        ['arcade_terminal_3d', '3D Security Terminal']
      ].map(function (t) {
        return '<option value="' + t[0] + '"' + (uiState.templateId === t[0] ? ' selected' : '') + '>' + esc(t[1]) + '</option>';
      }).join('');

      var tabsHtml = [
        { id: 'hud',   label: 'HUD Canvas',                  icon: 'film' },
        { id: 'gui',   label: '3D World Screen',             icon: 'monitor' },
        { id: 'kiosk', label: '3D Terminals, Kiosks & Video', icon: 'clapperboard' },
        { id: 'font',  label: 'Font Baker (idf+)',           icon: 'type' }
      ].map(function (t) {
        return '<button type="button" class="p7-modetab' + (uiState.tab === t.id ? ' active' : '') + '" data-tab="' + t.id + '">' +
          iconUse(t.icon) + '<span>' + esc(t.label) + '</span></button>';
      }).join('');

      el.innerHTML = [
        '<div class="p7-studio wbhud-root" data-wb="hud">',
        (!isKiosk ? [
          '  <div class="p7-toolbar">',
          '    <input type="text" class="mono" id="wbhudDocName" list="wbhudDocList" value="' + esc(activeDocName) + '" style="flex:1 1 82px;max-width:110px;" title="Active HUD or 3D Screen name">',
          '    <datalist id="wbhudDocList">' + catList.map(function (n) { return '<option value="' + esc(n) + '"></option>'; }).join('') + '</datalist>',
          '    <select id="wbhudTplSel" class="df-tool-select" style="flex:1 1 96px;max-width:128px;" title="Starter HUD / Screen template">' + tplOpts + '</select>',
          '    <span class="spacer"></span>',
          '    <select id="wbhudCodeKind" class="df-tool-select" title="Low-level code representation" style="width:58px;padding:0 16px 0 5px;">',
          '      <option value="decl"' + (uiState.codeFormat === 'decl' ? ' selected' : '') + '>.decl</option>',
          '      <option value="json"' + (uiState.codeFormat === 'json' ? ' selected' : '') + '>.json</option>',
          '      <option value="lua"' + (uiState.codeFormat === 'lua' ? ' selected' : '') + '>.lua</option>',
          '    </select>',
          '    <button type="button" class="btn st-btn small" id="wbhudViewCodeBtn">View HUD Code</button>',
          (!isFont ? ('    <button type="button" class="btn st-btn small primary" id="wbhudCookBtn">' + (isGui ? 'Compile Screen' : 'Compile HUD') + '</button>') : ''),
          '  </div>'
        ].join('\n') : ''),
        '  <div class="p7-modebar" role="tablist">' + tabsHtml + '</div>',
        (isKiosk ? '<div id="wbhud-p8-kiosk-host"></div>' : (isFont ? renderFontTab() : renderCanvasAndInspectorSection(isGui))),
        (!isKiosk ? ('  <div class="p7-strip"><span id="wbhudStatus">' + esc(isGui ? uiState.guiReadout : uiState.status) + '</span></div>') : ''),
        '</div>'
      ].join('\n');

      if (isKiosk && window.DoomforgeFrontierStudios) {
        var kh = el.querySelector('#wbhud-p8-kiosk-host');
        if (kh) window.DoomforgeFrontierStudios.mountStudio3Kiosk(kh, api);
      } else if (!isFont && !isKiosk) {
        paintCanvasSvg();
      }
      bindEvents();
    }

    function bindCanvasPointerInteraction() {
      var svg = el.querySelector('#wbhudSvg');
      if (!svg) return;
      var drag = null;

      function currentStageSpec() {
        if (uiState.tab === 'gui') return { width: Math.max(320, uiState.guiFw || 1280), height: Math.max(240, uiState.guiFh || 720) };
        return ASPECT_SPECS[uiState.aspect] || ASPECT_SPECS['16:9'];
      }

      function toStageXY(ev) {
        var spec = currentStageSpec();
        var rc = svg.getBoundingClientRect();
        var sx = spec.width / Math.max(1, rc.width);
        var sy = spec.height / Math.max(1, rc.height);
        var scale = Math.max(sx, sy);
        var drawW = spec.width / scale;
        var drawH = spec.height / scale;
        var padX = (rc.width - drawW) * 0.5;
        var padY = (rc.height - drawH) * 0.5;
        return {
          x: ((ev.clientX - rc.left) - padX) * scale,
          y: ((ev.clientY - rc.top) - padY) * scale,
          vw: spec.width,
          vh: spec.height
        };
      }

      svg.addEventListener('pointerdown', function (ev) {
        if (ev.button !== 0) return;
        uiState.addMenuOpen = false;
        var hEl = ev.target && ev.target.closest ? ev.target.closest('.wbhud-handle') : null;
        var wEl = ev.target && ev.target.closest ? ev.target.closest('.wbhud-w-node') : null;
        var wid = hEl ? hEl.getAttribute('data-wid') : (wEl ? wEl.getAttribute('data-wid') : '');
        if (!wid) return;
        uiState.selectedId = wid;
        var w = selectedWidget();
        if (!w || w.locked) { render(); return; }

        var pt = toStageXY(ev);
        var box = widgetBoxFromAnchor(w, pt.vw, pt.vh);
        drag = {
          mode: hEl ? 'resize' : 'move',
          dir: hEl ? hEl.getAttribute('data-hdir') : '',
          widget: w,
          startPt: pt,
          startBox: box
        };
        try { svg.setPointerCapture(ev.pointerId); } catch (e) {}
        paintCanvasSvg();
      });

      svg.addEventListener('pointermove', function (ev) {
        if (!drag) return;
        var pt = toStageXY(ev);
        var dx = pt.x - drag.startPt.x;
        var dy = pt.y - drag.startPt.y;
        var w = drag.widget;
        var nx = drag.startBox.x;
        var ny = drag.startBox.y;
        var nw = drag.startBox.w;
        var nh = drag.startBox.h;
        var guides = [];

        if (drag.mode === 'move') {
          nx = snapTo(drag.startBox.x + dx, uiState.gridSnap);
          ny = snapTo(drag.startBox.y + dy, uiState.gridSnap);
          var snapThresh = 14;
          var cx = nx + nw * 0.5;
          var cy = ny + nh * 0.5;
          if (Math.abs(cx - pt.vw * 0.5) <= snapThresh) {
            nx = pt.vw * 0.5 - nw * 0.5;
            guides.push({ axis: 'x', pos: pt.vw * 0.5 });
          }
          if (Math.abs(cy - pt.vh * 0.5) <= snapThresh) {
            ny = pt.vh * 0.5 - nh * 0.5;
            guides.push({ axis: 'y', pos: pt.vh * 0.5 });
          }
          for (var i = 0; i < uiState.widgets.length; i++) {
            var sib = uiState.widgets[i];
            if (sib.id === w.id || sib.visible === false) continue;
            var sb = widgetBoxFromAnchor(sib, pt.vw, pt.vh);
            if (Math.abs(nx - sb.x) <= snapThresh) { nx = sb.x; guides.push({ axis: 'x', pos: sb.x }); }
            else if (Math.abs((nx + nw) - (sb.x + sb.w)) <= snapThresh) { nx = sb.x + sb.w - nw; guides.push({ axis: 'x', pos: sb.x + sb.w }); }
            if (Math.abs(ny - sb.y) <= snapThresh) { ny = sb.y; guides.push({ axis: 'y', pos: sb.y }); }
            else if (Math.abs((ny + nh) - (sb.y + sb.h)) <= snapThresh) { ny = sb.y + sb.h - nh; guides.push({ axis: 'y', pos: sb.y + sb.h }); }
          }
        } else if (w.kind === 'sprite') {
        var scx = box.x + box.w * 0.5;
        var scy = box.y + box.h * 0.5;
        var sr = Math.min(box.w, box.h) * 0.28;
        parts.push('<rect x="' + box.x.toFixed(1) + '" y="' + box.y.toFixed(1) + '" width="' + box.w.toFixed(1) + '" height="' + box.h.toFixed(1) + '" rx="6" fill="' + fill + '" stroke="' + stroke + '" stroke-width="2.5" />');
        parts.push('<polygon points="' + scx.toFixed(1) + ',' + (scy - sr).toFixed(1) + ' ' + (scx + sr).toFixed(1) + ',' + scy.toFixed(1) + ' ' + scx.toFixed(1) + ',' + (scy + sr).toFixed(1) + ' ' + (scx - sr).toFixed(1) + ',' + scy.toFixed(1) + '" fill="color-mix(in srgb, var(--asset-gold) 30%, transparent)" stroke="var(--asset-gold)" stroke-width="2.5" />');
      } else {
          var d = drag.dir;
          if (d.indexOf('e') >= 0) nw = Math.max(32, snapTo(drag.startBox.w + dx, uiState.gridSnap));
          if (d.indexOf('s') >= 0) nh = Math.max(24, snapTo(drag.startBox.h + dy, uiState.gridSnap));
          if (d.indexOf('w') >= 0) {
            var right = drag.startBox.x + drag.startBox.w;
            nx = Math.min(right - 32, snapTo(drag.startBox.x + dx, uiState.gridSnap));
            nw = right - nx;
          }
          if (d.indexOf('n') >= 0) {
            var bottom = drag.startBox.y + drag.startBox.h;
            ny = Math.min(bottom - 24, snapTo(drag.startBox.y + dy, uiState.gridSnap));
            nh = bottom - ny;
          }
        }

        var offs = offsetsFromWidgetBox(w.anchor, nx, ny, nw, nh, pt.vw, pt.vh);
        w.offset_x = offs.ox;
        w.offset_y = offs.oy;
        w.w = Math.round(nw);
        w.h = Math.round(nh);
        uiState.guides = guides;
        paintCanvasSvg();
      });

      function endDrag() {
        if (!drag) return;
        drag = null;
        uiState.guides = [];
        syncBackendPreview();
        render();
      }
      svg.addEventListener('pointerup', endDrag);
      svg.addEventListener('pointercancel', endDrag);
    }

    function bindEvents() {
      var q = function (s) { return el.querySelector(s); };

      Array.prototype.forEach.call(el.querySelectorAll('[data-tab]'), function (btn) {
        btn.addEventListener('click', function () {
          uiState.tab = btn.getAttribute('data-tab') || 'hud';
          uiState.addMenuOpen = false;
          render();
        });
      });

      var docInp = q('#wbhudDocName');
      if (docInp) {
        docInp.addEventListener('change', function () {
          var v = docInp.value.trim();
          if (!v) return;
          if (uiState.tab === 'gui') {
            uiState.guiName = v;
            if (api && api.getModDir && api.getModDir()) {
              callWbSerial(api, 'bswf', 'inspect_gui', { name: v }).then(function (resp) {
                var d = unwrapResp(resp);
                if (d && d.ok && d.recipe) {
                  uiState.guiTitle = d.recipe.title || v;
                  uiState.guiKind = d.recipe.terminal_kind || 'security_console';
                  uiState.guiFw = d.recipe.frame_width || 1280;
                  uiState.guiFh = d.recipe.frame_height || 720;
                  uiState.guiWw = d.recipe.world_width || 48;
                  uiState.guiWh = d.recipe.world_height || 27;
                  render();
                }
              }).catch(function () {});
            }
          } else if (w.kind === 'sprite') {
        var scx = box.x + box.w * 0.5;
        var scy = box.y + box.h * 0.5;
        var sr = Math.min(box.w, box.h) * 0.28;
        parts.push('<rect x="' + box.x.toFixed(1) + '" y="' + box.y.toFixed(1) + '" width="' + box.w.toFixed(1) + '" height="' + box.h.toFixed(1) + '" rx="6" fill="' + fill + '" stroke="' + stroke + '" stroke-width="2.5" />');
        parts.push('<polygon points="' + scx.toFixed(1) + ',' + (scy - sr).toFixed(1) + ' ' + (scx + sr).toFixed(1) + ',' + scy.toFixed(1) + ' ' + scx.toFixed(1) + ',' + (scy + sr).toFixed(1) + ' ' + (scx - sr).toFixed(1) + ',' + scy.toFixed(1) + '" fill="color-mix(in srgb, var(--asset-gold) 30%, transparent)" stroke="var(--asset-gold)" stroke-width="2.5" />');
      } else {
            uiState.hudName = v;
            if (api && api.getModDir && api.getModDir()) {
              callWbSerial(api, 'hud', 'inspect_hud', { name: v }).then(function (resp) {
                var d = unwrapResp(resp);
                if (d && d.ok && d.recipe && Array.isArray(d.recipe.widgets) && d.recipe.widgets.length) {
                  uiState.hudTitle = d.recipe.title || v;
                  uiState.reticleStyle = d.recipe.reticle_style || 'praetor_chevron';
                  uiState.widgets = d.recipe.widgets;
                  uiState.selectedId = uiState.widgets[0].id;
                  render();
                }
              }).catch(function () {});
            }
          }
        });
      }

      var tplSel = q('#wbhudTplSel');
      if (tplSel) {
        tplSel.addEventListener('change', function () {
          uiState.templateId = tplSel.value;
          uiState.widgets = buildTemplateWidgets(uiState.templateId);
          uiState.selectedId = uiState.widgets[0] ? uiState.widgets[0].id : '';
          if (uiState.templateId === 'arcade_terminal_3d') uiState.tab = 'gui';
          else if (uiState.tab === 'font') uiState.tab = 'hud';
          if (api && api.post) {
            api.post({ cmd: 'composerInit', domain: 'hud', name: uiState.hudName, templateId: uiState.templateId });
          }
          syncBackendPreview();
          render();
        });
      }

      var codeKindSel = q('#wbhudCodeKind');
      if (codeKindSel) {
        codeKindSel.addEventListener('change', function () { uiState.codeFormat = codeKindSel.value || 'decl'; });
      }

      var viewCodeBtn = q('#wbhudViewCodeBtn');
      if (viewCodeBtn) {
        viewCodeBtn.addEventListener('click', function () {
          var nm = uiState.tab === 'gui' ? uiState.guiName : uiState.hudName;
          var fmt = uiState.codeFormat;
          var rel = fmt === 'lua'
            ? ('scripts/hud_' + nm + '.lua')
            : (fmt === 'json' ? ('.studio/huds/' + nm + '.hud.json') : (uiState.tab === 'gui' ? ('entities/' + nm + '_terminal.decl') : ('player/huds/' + nm + '.decl')));
          var code = generateHudCode(fmt);
          if (api && api.viewGeneratedCode) api.viewGeneratedCode(rel, code, fmt);
          else if (api && api.openFile) api.openFile(rel, code);
        });
      }

      var cookBtn = q('#wbhudCookBtn');
      if (cookBtn) {
        cookBtn.addEventListener('click', function () {
          var nm = uiState.tab === 'gui' ? uiState.guiName : uiState.hudName;
          if (api && api.post) {
            api.post({
              cmd: 'composerSaveCompile',
              domain: 'hud',
              relPath: '.studio/huds/' + nm + '.hud.json',
              content: generateHudCode('json')
            });
          }
          if (!api || !api.getModDir || !api.getModDir()) {
            uiState.status = 'Prepared HUD package for ' + nm + ' (open a mod workspace to write cooked assets).';
            render();
            return;
          }
          if (uiState.tab === 'gui') {
            uiState.guiReadout = 'Compiling 3D terminal ' + nm + '...';
            render();
            callWbSerial(api, 'bswf', 'cook_gui_terminal', {
              recipe: {
                name: uiState.guiName,
                title: uiState.guiTitle,
                terminal_kind: uiState.guiKind,
                frame_width: uiState.guiFw,
                frame_height: uiState.guiFh,
                world_width: uiState.guiWw,
                world_height: uiState.guiWh
              }
            }).then(function (resp) {
              var d = unwrapResp(resp);
              if (d && d.ok) {
                uiState.decompPath = d.bswf_path || ('movies/' + nm + '.bswf');
                uiState.guiReadout = 'Compiled ' + d.entity_decl_path + ' + ' + d.lua_script_path;
                if (api.toast) api.toast('Compiled 3D screen ' + d.entity_decl_path, 'ok');
                if (api.requestViewportRefresh) api.requestViewportRefresh();
                refreshCatalogs();
              }
              render();
            }).catch(function () {});
          } else {
            uiState.status = 'Compiling HUD ' + nm + '...';
            render();
            callWbSerial(api, 'hud', 'cook_hud', {
              recipe: {
                name: uiState.hudName,
                title: uiState.hudTitle,
                reticle_style: uiState.reticleStyle,
                visor_tilt_enabled: uiState.visorTilt,
                visor_yaw_deg: 11.5,
                visor_curvature: 0.055,
                telemetry_mode: uiState.simState,
                widgets: uiState.widgets
              }
            }).then(function (resp) {
              var d = unwrapResp(resp);
              if (d && d.ok) {
                uiState.status = 'Compiled ' + d.decl_path + ' + BSW v23 movie + co-op HUD script.';
                if (api.toast) api.toast('Compiled HUD ' + d.decl_path, 'ok');
                if (api.requestViewportRefresh) api.requestViewportRefresh();
                refreshCatalogs();
              }
              render();
            }).catch(function () {});
          }
        });
      }

      if (uiState.tab === 'font') {
        var bakeBtn = q('#wbhudFontBakeBtn');
        if (bakeBtn) {
          bakeBtn.addEventListener('click', function () {
            uiState.fontTtf = (q('#wbhudFontTtf') || {}).value || uiState.fontTtf;
            uiState.fontName = (q('#wbhudFontName') || {}).value || uiState.fontName;
            uiState.fontSize = Number((q('#wbhudFontSize') || {}).value) || 48;
            uiState.fontPad = Number((q('#wbhudFontPad') || {}).value) || 4;
            uiState.fontLo = Number((q('#wbhudFontLo') || {}).value) || 32;
            uiState.fontHi = Number((q('#wbhudFontHi') || {}).value) || 126;
            uiState.fontExtra = (q('#wbhudFontExtra') || {}).value || '';
            uiState.fontReadout = 'Baking distance-field font atlas...';
            render();
            callWbSerial(api, 'hud', 'bake_idf_font', {
              ttf_path: uiState.fontTtf.trim(),
              name: uiState.fontName.trim(),
              point_size: uiState.fontSize,
              padding: uiState.fontPad,
              range_start: uiState.fontLo,
              range_end: uiState.fontHi,
              extra_chars: uiState.fontExtra
            }).then(function (resp) {
              var d = unwrapResp(resp);
              uiState.fontReadout = (d && d.ok)
                ? ('Baked ' + d.dat_path + ' (' + d.glyph_count + ' glyphs, ' + d.atlas_width + 'x' + d.atlas_height + ')')
                : 'Font bake failed (verify .ttf/.otf path exists on disk).';
              if (d && d.ok && api.toast) api.toast('Baked font ' + d.dat_path, 'ok');
              render();
            }).catch(function (e) { uiState.fontReadout = String(e); render(); });
          });
        }
        var inspFontBtn = q('#wbhudFontInspectBtn');
        if (inspFontBtn) {
          inspFontBtn.addEventListener('click', function () {
            uiState.fontName = (q('#wbhudFontName') || {}).value || uiState.fontName;
            uiState.fontSize = Number((q('#wbhudFontSize') || {}).value) || 48;
            callWbSerial(api, 'hud', 'inspect_idf_font', { name: uiState.fontName.trim(), point_size: uiState.fontSize }).then(function (resp) {
              var d = unwrapResp(resp);
              uiState.fontReadout = (d && d.ok)
                ? ('Inspected ' + d.path + ': ' + d.glyph_count + ' glyphs (' + d.atlas_width + 'x' + d.atlas_height + ')')
                : ('No baked font found for ' + uiState.fontName + ' at ' + uiState.fontSize + 'pt.');
              render();
            }).catch(function () {});
          });
        }
        return;
      }

      /* Canvas toolbar & Add Widget */
      var addBtn = q('#wbhudAddWidgetBtn');
      if (addBtn) {
        addBtn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          uiState.addMenuOpen = !uiState.addMenuOpen;
          render();
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-add-wkind]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var kind = btn.getAttribute('data-add-wkind');
          var def = WIDGET_ARCHETYPES[0];
          for (var i = 0; i < WIDGET_ARCHETYPES.length; i++) {
            if (WIDGET_ARCHETYPES[i].kind === kind) { def = WIDGET_ARCHETYPES[i]; break; }
          }
          var id = kind + '_' + (++uiState.idSeq);
          uiState.widgets.push({
            id: id,
            kind: def.kind,
            label: def.label,
            anchor: def.anchor,
            binding: def.binding,
            offset_x: def.ox,
            offset_y: def.oy,
            w: def.w,
            h: def.h,
            visor_tilt: def.tilt,
            visible: true,
            locked: false
          });
          uiState.selectedId = id;
          uiState.addMenuOpen = false;
          uiState.status = 'Added ' + def.label + ' pinned to ' + def.anchor + '.';
          syncBackendPreview();
          render();
        });
      });

      var snapSel = q('#wbhudSnapSel');
      if (snapSel) {
        snapSel.addEventListener('change', function () {
          uiState.gridSnap = Number(snapSel.value) || 0;
          paintCanvasSvg();
        });
      }

      var aspSel = q('#wbhudAspectSel');
      if (aspSel) {
        aspSel.addEventListener('change', function () {
          uiState.aspect = aspSel.value || '16:9';
          uiState.status = 'Switched live viewport stage to ' + uiState.aspect + ' (responsive 9-point anchors active, zero stretching).';
          syncBackendPreview();
          render();
        });
      }

      /* Live Telemetry Simulator */
      var bindSimSlider = function (id, lblId, prop) {
        var sl = q(id);
        if (!sl) return;
        sl.addEventListener('input', function () {
          uiState[prop] = Number(sl.value) || 0;
          var lb = q(lblId);
          if (lb) lb.textContent = String(uiState[prop]);
          paintCanvasSvg();
        });
      };
      bindSimSlider('#wbhudSimHp', '#wbhudSimHpLbl', 'simHp');
      bindSimSlider('#wbhudSimAr', '#wbhudSimArLbl', 'simArmor');
      bindSimSlider('#wbhudSimAm', '#wbhudSimAmLbl', 'simAmmo');

      var simSt = q('#wbhudSimState');
      if (simSt) {
        simSt.addEventListener('change', function () {
          uiState.simState = simSt.value || 'combat_nominal';
          if (uiState.simState === 'low_health_critical') uiState.simHp = 14;
          else if (uiState.simState === 'combat_nominal' && uiState.simHp < 30) uiState.simHp = 100;
          syncBackendPreview();
          render();
        });
      }

      /* Layer Stack actions */
      Array.prototype.forEach.call(el.querySelectorAll('[data-sel-wid]'), function (row) {
        row.addEventListener('click', function () {
          uiState.selectedId = row.getAttribute('data-sel-wid');
          uiState.addMenuOpen = false;
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-move-wid]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var idx = Number(btn.getAttribute('data-move-wid'));
          var dir = Number(btn.getAttribute('data-dir'));
          var dst = idx + dir;
          if (dst < 0 || dst >= uiState.widgets.length) return;
          var tmp = uiState.widgets[idx];
          uiState.widgets[idx] = uiState.widgets[dst];
          uiState.widgets[dst] = tmp;
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-vis-wid]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var id = btn.getAttribute('data-vis-wid');
          uiState.widgets.forEach(function (w) { if (w.id === id) w.visible = (w.visible === false); });
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-lock-wid]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var id = btn.getAttribute('data-lock-wid');
          uiState.widgets.forEach(function (w) { if (w.id === id) w.locked = !w.locked; });
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-del-wid]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var id = btn.getAttribute('data-del-wid');
          if (uiState.widgets.length <= 1) return;
          uiState.widgets = uiState.widgets.filter(function (w) { return w.id !== id; });
          if (uiState.selectedId === id) uiState.selectedId = uiState.widgets[0].id;
          syncBackendPreview();
          render();
        });
      });

      /* Selected-widget inspector */
      Array.prototype.forEach.call(el.querySelectorAll('[data-pin-anc]'), function (btn) {
        btn.addEventListener('click', function () {
          var sel = selectedWidget();
          if (!sel || sel.locked) return;
          var spec = uiState.tab === 'gui' ? { width: uiState.guiFw, height: uiState.guiFh } : (ASPECT_SPECS[uiState.aspect] || ASPECT_SPECS['16:9']);
          var curBox = widgetBoxFromAnchor(sel, spec.width, spec.height);
          var nextAnc = btn.getAttribute('data-pin-anc');
          var nextOff = offsetsFromWidgetBox(nextAnc, curBox.x, curBox.y, curBox.w, curBox.h, spec.width, spec.height);
          sel.anchor = nextAnc;
          sel.offset_x = nextOff.ox;
          sel.offset_y = nextOff.oy;
          syncBackendPreview();
          render();
        });
      });

      var commitWidgetInspector = function () {
        var sel = selectedWidget();
        if (!sel || sel.locked) return;
        if (q('#wbhud-w-id')) {
          var nid = q('#wbhud-w-id').value.trim();
          if (nid) { sel.id = nid; uiState.selectedId = nid; }
        }
        if (q('#wbhud-w-lbl')) sel.label = q('#wbhud-w-lbl').value;
        if (q('#wbhud-w-anc')) sel.anchor = q('#wbhud-w-anc').value;
        if (q('#wbhud-w-ox')) sel.offset_x = Number(q('#wbhud-w-ox').value) || 0;
        if (q('#wbhud-w-oy')) sel.offset_y = Number(q('#wbhud-w-oy').value) || 0;
        if (q('#wbhud-w-w')) sel.w = Math.max(24, Number(q('#wbhud-w-w').value) || 160);
        if (q('#wbhud-w-h')) sel.h = Math.max(24, Number(q('#wbhud-w-h').value) || 48);
        if (q('#wbhud-w-bind')) sel.binding = q('#wbhud-w-bind').value.trim() || 'player.health';
        if (q('#wbhudReticle')) uiState.reticleStyle = q('#wbhudReticle').value;
        if (q('#wbhudTiltChk')) uiState.visorTilt = !!q('#wbhudTiltChk').checked;
        if (q('#wbhudGuiTitle')) uiState.guiTitle = q('#wbhudGuiTitle').value;
        if (q('#wbhudGuiKind')) uiState.guiKind = q('#wbhudGuiKind').value;
        if (q('#wbhudGuiFw')) uiState.guiFw = Math.max(320, Number(q('#wbhudGuiFw').value) || 1280);
        if (q('#wbhudGuiFh')) uiState.guiFh = Math.max(240, Number(q('#wbhudGuiFh').value) || 720);
        if (q('#wbhudGuiWw')) uiState.guiWw = Math.max(8, Number(q('#wbhudGuiWw').value) || 48);
        if (q('#wbhudGuiWh')) uiState.guiWh = Math.max(8, Number(q('#wbhudGuiWh').value) || 27);
        syncBackendPreview();
        render();
      };
      ['#wbhud-w-id', '#wbhud-w-lbl', '#wbhud-w-anc', '#wbhud-w-ox', '#wbhud-w-oy', '#wbhud-w-w', '#wbhud-w-h', '#wbhud-w-bind',
       '#wbhudReticle', '#wbhudTiltChk', '#wbhudGuiTitle', '#wbhudGuiKind', '#wbhudGuiFw', '#wbhudGuiFh', '#wbhudGuiWw', '#wbhudGuiWh'].forEach(function (sid) {
        var inp = q(sid);
        if (inp) inp.addEventListener('change', commitWidgetInspector);
      });

      var decompBtn = q('#wbhudGuiDecompBtn');
      if (decompBtn) {
        decompBtn.addEventListener('click', function () {
          uiState.decompPath = (q('#wbhudDecompPath') || {}).value || uiState.decompPath;
          var bp = uiState.decompPath.trim();
          callWbSerial(api, 'bswf', 'decompile_bswf', bp ? { bswf_path: bp } : { name: uiState.guiName }).then(function (resp) {
            var d = unwrapResp(resp);
            uiState.guiReadout = (d && d.ok)
              ? ('Decompiled ' + d.bswf_path + ' -> ' + d.out_ui_json_path)
              : 'Decompile failed (compile or select a .bswf movie file first).';
            if (d && d.ok && api.toast) api.toast('Decompiled to ' + d.out_ui_json_path, 'ok');
            render();
          }).catch(function () {});
        });
      }

      bindCanvasPointerInteraction();
    }

    render();
    refreshCatalogs();
    syncBackendPreview();
  }

  window.DfWorkbenches.hud = {
    mount: function (el, api) { mountHudBswfWorkbench(el, api, 'hud'); }
  };
  window.DfWorkbenches.bswf = {
    mount: function (el, api) { mountHudBswfWorkbench(el, api, 'gui'); }
  };
})();
