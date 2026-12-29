/* wb_hud_bswf.js -- Doomforge Three-Route HUD Authoring Studio, 3D World-Screen Designer
 * & Distance-Field Font Baker.
 *
 * Exposes all three player-HUD authoring routes clearly:
 *   Route 1 (Custom Theme): Grid-snapped primitives theme emitting hud.register_theme +
 *     player/huds/<slug>.decl (only active when a Player HUD logic node selects it).
 *   Route 2 (Default HUD): DOOM 2016 native visor bindings for weapons, playable demons,
 *     and equipment (hud.publish_weapon / hud.publish_demon / hud.publish_equipment).
 *   Route 3 (Import UI): Browsable UI element extractor across DOOM Eternal, DOOM 3,
 *     DOOM: The Dark Ages, and raw SWF movies, feeding Route 1 themes and Route 2 slots.
 *
 * Pure 7-bit ASCII. Styled strictly with studio.css custom properties (zero hex literals).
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
    { kind: 'bar',          label: 'Health / Progress Bar',     icon: 'activity',   tone: 'ab-green',  w: 320, h: 68,  anchor: 'bottom_left',  ox: 48,   oy: -40, binding: 'health_armor',     tilt: true },
    { kind: 'radial',       label: 'Radial / Arc Meter',        icon: 'aperture',   tone: 'ab-teal',   w: 112, h: 112, anchor: 'bottom_left',  ox: 384,  oy: -40, binding: 'health_armor',     tilt: true },
    { kind: 'text',         label: 'Text Readout',              icon: 'type',       tone: 'ab-blue',   w: 248, h: 56,  anchor: 'bottom_right', ox: -48,  oy: -40, binding: 'ammo_fuel',        tilt: true },
    { kind: 'image',        label: 'Imported Icon / Sprite',    icon: 'image',      tone: 'ab-gold',   w: 88,  h: 88,  anchor: 'bottom_right', ox: -368, oy: -40, binding: 'equipment_charge', tilt: true },
    { kind: 'reticle',      label: 'Dynamic Reticle',           icon: 'crosshair',  tone: 'ab-rust',   w: 96,  h: 96,  anchor: 'center',       ox: 0,    oy: 0,   binding: 'reticle',          tilt: false },
    { kind: 'boss_bar',     label: 'Objective / Boss Bar',      icon: 'skull',      tone: 'ab-rust',   w: 640, h: 54,  anchor: 'top_center',   ox: 0,    oy: 36,  binding: 'objective',        tilt: false },
    { kind: 'coop_card',    label: 'Co-op Squad Card',          icon: 'users',      tone: 'ab-teal',   w: 268, h: 84,  anchor: 'top_right',    ox: -48,  oy: 40,  binding: 'coop_status',      tilt: true },
    { kind: 'terminal_btn', label: '3D Screen Action Button',   icon: 'terminal',   tone: 'ab-violet', w: 224, h: 72,  anchor: 'center',       ox: 0,    oy: 120, binding: 'tactical_alert',   tilt: false }
  ];

  var DATA_BINDINGS = [
    'health_armor',
    'ammo_fuel',
    'equipment_charge',
    'shield_pip',
    'objective',
    'compass',
    'coop_status',
    'tactical_alert',
    'reticle'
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

  var NATIVE_TARGETS = [
    { id: 'weapon',    label: 'Weapon Visor',    icon: 'crosshair', tone: 'ab-rust' },
    { id: 'demon',     label: 'Playable Demon',  icon: 'skull',     tone: 'ab-violet' },
    { id: 'equipment', label: 'Equipment Slot',  icon: 'backpack',  tone: 'ab-gold' }
  ];

  var IMPORT_GAMES = [
    { id: 'eternal',  label: 'DOOM Eternal' },
    { id: 'doom3',    label: 'DOOM 3' },
    { id: 'darkages', label: 'Dark Ages' },
    { id: 'raw_swf',  label: 'Raw SWF File' }
  ];

  var IMPORT_CATEGORIES = [
    { id: 'all',      label: 'All UI Art' },
    { id: 'icon',     label: 'HUD Icons' },
    { id: 'atlas',    label: 'UI Atlases' },
    { id: 'reticle',  label: 'Reticles' },
    { id: 'swf',      label: 'SWF Movies' },
    { id: 'font',     label: 'Fonts' },
    { id: 'material', label: 'Materials' }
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

  function clampChannel(raw, fallback) {
    var s = String(raw || '').toLowerCase().replace(/[^a-z0-9_]/g, '_').replace(/^_+|_+$/g, '');
    if (!s) s = fallback || 'hud_wpn';
    if (s.length > 14) s = s.slice(0, 14);
    return s;
  }

  function slugFromResource(resPath) {
    var s = String(resPath || '');
    var slash = Math.max(s.lastIndexOf('/'), s.lastIndexOf('\\'));
    if (slash >= 0) s = s.slice(slash + 1);
    var dot = s.lastIndexOf('.');
    if (dot > 0) s = s.slice(0, dot);
    s = s.toLowerCase().replace(/[^a-z0-9_-]/g, '_').replace(/^_+|_+$/g, '');
    if (!s) s = 'imported_ui';
    if (s.length > 26) s = s.slice(0, 26);
    return s;
  }

  function fmtBytes(n) {
    var v = Number(n || 0);
    if (v <= 0) return '0 B';
    if (v < 1024) return v + ' B';
    if (v < 1048576) return (v / 1024).toFixed(1) + ' KB';
    return (v / 1048576).toFixed(2) + ' MB';
  }

  function catVisual(cat) {
    if (cat === 'swf') return { icon: 'film', tone: 'ab-violet', label: 'SWF Movie' };
    if (cat === 'font') return { icon: 'type', tone: 'ab-blue', label: 'SDF Font' };
    if (cat === 'reticle') return { icon: 'crosshair', tone: 'ab-rust', label: 'Reticle' };
    if (cat === 'atlas') return { icon: 'grid', tone: 'ab-teal', label: 'UI Atlas' };
    if (cat === 'material') return { icon: 'swatch-book', tone: 'ab-violet', label: 'HUD Material' };
    return { icon: 'image', tone: 'ab-green', label: 'HUD Icon' };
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
        { id: 'boss_phase_bar', kind: 'boss_bar', label: 'Boss Phase Health', anchor: 'top_center',   binding: 'objective',        offset_x: 0,   offset_y: 36,  w: 680, h: 56, visor_tilt: false, visible: true, locked: false, material: '', font: '' },
        { id: 'weapon_reticle', kind: 'reticle',  label: 'Combat Reticle',    anchor: 'center',       binding: 'reticle',          offset_x: 0,   offset_y: 0,   w: 92,  h: 92, visor_tilt: false, visible: true, locked: false, material: '', font: '' },
        { id: 'vitals_bar',     kind: 'bar',      label: 'Slayer Vitals',     anchor: 'bottom_left',  binding: 'health_armor',     offset_x: 48,  offset_y: -40, w: 320, h: 68, visor_tilt: true,  visible: true, locked: false, material: '', font: '' },
        { id: 'armor_arc',      kind: 'radial',   label: 'Praetor Armor',     anchor: 'bottom_left',  binding: 'health_armor',     offset_x: 384, offset_y: -40, w: 108, h: 108, visor_tilt: true, visible: true, locked: false, material: '', font: '' },
        { id: 'ammo_readout',   kind: 'text',     label: 'Clip & Reserve',    anchor: 'bottom_right', binding: 'ammo_fuel',        offset_x: -48, offset_y: -40, w: 256, h: 68, visor_tilt: true,  visible: true, locked: false, material: '', font: '' }
      ];
    }
    if (tplId === 'arcade_terminal_3d') {
      return [
        { id: 'term_header',    kind: 'text',         label: 'UAC Override Header', anchor: 'top_center',   binding: 'objective',      offset_x: 0,   offset_y: 44,  w: 560, h: 64, visor_tilt: false, visible: true, locked: false, material: '', font: '' },
        { id: 'reactor_gauge',  kind: 'radial',       label: 'Core Pressure',       anchor: 'center_left',  binding: 'ammo_fuel',      offset_x: 96,  offset_y: -20, w: 180, h: 180, visor_tilt: false, visible: true, locked: false, material: '', font: '' },
        { id: 'btn_unlock_bay', kind: 'terminal_btn', label: 'Unlock Airlock [1]',  anchor: 'center_right', binding: 'tactical_alert', offset_x: -96, offset_y: -64, w: 320, h: 84, visor_tilt: false, visible: true, locked: false, material: '', font: '' },
        { id: 'btn_purge_vent', kind: 'terminal_btn', label: 'Vent Plasma [2]',     anchor: 'center_right', binding: 'tactical_alert', offset_x: -96, offset_y: 48,  w: 320, h: 84, visor_tilt: false, visible: true, locked: false, material: '', font: '' }
      ];
    }
    if (tplId === 'coop_squad_hud') {
      return [
        { id: 'squad_card_p2',  kind: 'coop_card', label: 'Co-op Squad Status', anchor: 'top_right',    binding: 'coop_status', offset_x: -48, offset_y: 40,  w: 288, h: 92, visor_tilt: true,  visible: true, locked: false, material: '', font: '' },
        { id: 'mission_text',   kind: 'text',      label: 'Directive Readout',  anchor: 'top_left',     binding: 'objective',   offset_x: 48,  offset_y: 40,  w: 312, h: 56, visor_tilt: true,  visible: true, locked: false, material: '', font: '' },
        { id: 'weapon_reticle', kind: 'reticle',   label: 'Combat Reticle',     anchor: 'center',       binding: 'reticle',     offset_x: 0,   offset_y: 0,   w: 92,  h: 92, visor_tilt: false, visible: true, locked: false, material: '', font: '' },
        { id: 'vitals_bar',     kind: 'bar',       label: 'Slayer Health',      anchor: 'bottom_left',  binding: 'health_armor', offset_x: 48, offset_y: -40, w: 328, h: 72, visor_tilt: true,  visible: true, locked: false, material: '', font: '' },
        { id: 'ammo_readout',   kind: 'text',      label: 'Ammo Counter',       anchor: 'bottom_right', binding: 'ammo_fuel',   offset_x: -48, offset_y: -40, w: 264, h: 72, visor_tilt: true,  visible: true, locked: false, material: '', font: '' }
      ];
    }
    return [
      { id: 'mission_directive', kind: 'text',      label: 'Mission Directive', anchor: 'top_left',     binding: 'objective',        offset_x: 78,   offset_y: 52,  w: 296, h: 56,  visor_tilt: true,  visible: true, locked: false, material: '', font: '' },
      { id: 'coop_squad_card',   kind: 'coop_card', label: 'Squad Telemetry',   anchor: 'top_right',    binding: 'coop_status',      offset_x: -78,  offset_y: 52,  w: 272, h: 76,  visor_tilt: true,  visible: true, locked: false, material: '', font: '' },
      { id: 'weapon_reticle',    kind: 'reticle',   label: 'Dynamic Reticle',   anchor: 'center',       binding: 'reticle',          offset_x: 0,    offset_y: 0,   w: 92,  h: 92,  visor_tilt: false, visible: true, locked: false, material: '', font: '' },
      { id: 'health_bar',        kind: 'bar',       label: 'Slayer Health',     anchor: 'bottom_left',  binding: 'health_armor',     offset_x: 78,   offset_y: -52, w: 328, h: 72,  visor_tilt: true,  visible: true, locked: false, material: '', font: '' },
      { id: 'armor_radial',      kind: 'radial',    label: 'Praetor Armor',     anchor: 'bottom_left',  binding: 'health_armor',     offset_x: 424,  offset_y: -52, w: 108, h: 108, visor_tilt: true,  visible: true, locked: false, material: '', font: '' },
      { id: 'equip_icon',        kind: 'image',     label: 'Equipment Icon',    anchor: 'bottom_right', binding: 'equipment_charge', offset_x: -364, offset_y: -52, w: 78,  h: 72,  visor_tilt: true,  visible: true, locked: false, material: '', font: '' },
      { id: 'ammo_counter',      kind: 'text',      label: 'Clip & Reserve',    anchor: 'bottom_right', binding: 'ammo_fuel',        offset_x: -78,  offset_y: -52, w: 264, h: 72,  visor_tilt: true,  visible: true, locked: false, material: '', font: '' }
    ];
  }

  function defaultNativeBinding(kind) {
    if (kind === 'demon') {
      return {
        name: '',
        title: '',
        target_kind: 'demon',
        channel: '',
        demon_id: '',
        entity_decl: '',
        icon_material: '',
        max_health: 500,
        rune_duration_s: 45,
        ability_1_id: '',
        ability_1_label: '',
        ability_1_bind: 'LMB',
        ability_1_cd: 3.5,
        ability_2_id: '',
        ability_2_label: '',
        ability_2_bind: 'RMB',
        ability_2_cd: 10.0
      };
    }
    if (kind === 'equipment') {
      return {
        name: '',
        title: '',
        target_kind: 'equipment',
        channel: '',
        equipment_id: '',
        slot: 'shoulder',
        icon_material: '',
        max_charges: 2,
        cooldown_s: 16.0,
        bind_hint: 'R'
      };
    }
    return {
      name: '',
      title: '',
      target_kind: 'weapon',
      channel: '',
      weapon_decl: '',
      readout_mode: 'magazine',
      icon_material: '',
      clip_size: 30,
      max_reserve: 120,
      low_threshold: 6,
      alt_label: ''
    };
  }

  function ensureStyles() {
    if (document.getElementById('df-wbhud-styles')) return;
    var st = document.createElement('style');
    st.id = 'df-wbhud-styles';
    st.textContent = [
      '.wbhud-add-pop { left:0; top:26px; min-width:236px; z-index:1950; }',
      '.wbhud-route-note { display:flex; align-items:center; gap:7px; min-height:26px; padding:3px 8px; background:var(--panel2); border-bottom:1px solid var(--border); border-radius:0; font-size:10.5px; color:var(--muted); }',
      '.wbhud-route-note > .ui-icon { width:13px; height:13px; flex:none; }',
      '.wbhud-route-note.is-warn { background:var(--warnBg); color:var(--warnText); }',
      '.wbhud-route-note .wbhud-rn-txt { flex:1 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }',
      '.wbhud-route-note .df-check { margin-left:auto; flex:none; display:inline-flex; align-items:center; gap:4px; color:var(--text); font-size:10.5px; cursor:pointer; }',
      '.wbhud-route-note.is-warn .df-check { color:var(--warnText); }',
      '.wbhud-sim-bar { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:6px; padding:5px 8px; background:var(--panel2); border-bottom:1px solid var(--border); font-size:10.5px; }',
      '.wbhud-sim-cell { display:flex; flex-direction:column; gap:2px; min-width:0; }',
      '.wbhud-sim-lbl { display:flex; justify-content:space-between; color:var(--muted); font-variant-numeric:tabular-nums; }',
      '.wbhud-sim-cell input[type=range] { width:100%; height:16px; margin:0; accent-color:var(--accent); }',
      '.wbhud-sim-cell select { height:20px; font-size:10.5px; padding:0 16px 0 4px; }',
      '.wbhud-readout { font-family:Consolas, "Courier New", monospace; font-size:10.5px; padding:6px 8px; border-left:2px solid var(--border2); background:var(--panel2); color:var(--text); white-space:pre-wrap; }',
      '.wbhud-handle { cursor:nwse-resize; }',
      '.wbhud-imp-stage { display:grid; grid-template-columns:57% 43%; height:316px; min-height:316px; background:var(--panel); border-bottom:1px solid var(--border); border-radius:0; overflow:hidden; }',
      '.wbhud-imp-list { overflow-y:auto; border-right:1px solid var(--border); background:var(--panel); }',
      '.wbhud-imp-row { display:flex; align-items:center; gap:6px; width:100%; min-height:26px; padding:2px 8px; border:0; border-bottom:1px solid var(--border); border-radius:0; background:transparent; color:var(--text); font:inherit; font-size:11px; text-align:left; cursor:pointer; }',
      '.wbhud-imp-row:hover { background:var(--panel2); }',
      '.wbhud-imp-row.selected { background:var(--sel); color:var(--selText); box-shadow:inset 2px 0 0 var(--accent); }',
      '.wbhud-imp-row > .ui-icon { width:13px; height:13px; flex:none; }',
      '.wbhud-imp-name { flex:1 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }',
      '.wbhud-imp-meta { flex:none; color:var(--muted); font-family:Consolas, "Courier New", monospace; font-size:10px; font-variant-numeric:tabular-nums; }',
      '.wbhud-imp-row.selected .wbhud-imp-meta { color:var(--selText); opacity:0.85; }',
      '.wbhud-imp-empty { padding:14px 12px; color:var(--muted); font-size:11px; line-height:1.45; }',
      '.wbhud-imp-prev { display:flex; flex-direction:column; min-width:0; overflow:hidden; background:var(--panel2); }',
      '.wbhud-imp-graphic { flex:1 1 auto; min-height:110px; display:flex; align-items:center; justify-content:center; border-bottom:1px solid var(--border); background:var(--chrome); padding:6px; }',
      '.wbhud-imp-graphic svg { width:100%; height:100%; max-height:142px; }',
      '.wbhud-imp-kv { padding:6px 8px; font-size:10.5px; line-height:1.42; color:var(--muted); overflow-y:auto; flex:none; }',
      '.wbhud-imp-kv b { color:var(--text); font-weight:600; }',
      '.wbhud-imp-kv .mono { color:var(--text); word-break:break-all; }',
      '.wbhud-imp-actions { display:flex; gap:5px; padding:6px 8px; border-top:1px solid var(--border); background:var(--chrome); margin-top:auto; }',
      '.wbhud-imp-actions .btn { flex:1 1 0; justify-content:center; height:22px; font-size:10.5px; padding:0 5px; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function bindingToThemeSlot(binding) {
    var b = String(binding || '').toLowerCase();
    if (b === 'ammo_fuel' || b === 'weapon' || b.indexOf('weapon.') === 0) return 'weapon';
    if (b === 'equipment_charge' || b === 'shield_pip' || b === 'abilities') return 'abilities';
    if (b === 'objective' || b === 'compass' || b.indexOf('boss.') === 0) return 'objectives';
    if (b === 'coop_status' || b.indexOf('squad') >= 0) return 'match';
    if (b === 'tactical_alert' || b.indexOf('keypad') >= 0) return 'comms';
    if (b === 'reticle') return 'crosshair';
    return 'vitals';
  }

  function mountHudBswfWorkbench(el, api, defaultTab) {
    if (!el) return;
    ensureStyles();

    var rawIv = (api && api.initialView) ? String(api.initialView) : '';
    if (rawIv === 'terminal') rawIv = 'kiosk';
    var validTabs = { hud: 1, native: 1, import: 1, gui: 1, kiosk: 1, font: 1 };
    var startTab = validTabs[rawIv] ? rawIv : (defaultTab || 'hud');
    var userChoseTab = Boolean(validTabs[rawIv]);

    var openRel = (api && typeof api.getOpenFile === 'function') ? String(api.getOpenFile() || '') : '';
    var openStem = openRel ? openRel.slice(openRel.lastIndexOf('/') + 1).replace(/\.[a-z0-9.]+$/i, '') : '';
    var openFields = (api && typeof api.getCstFields === 'function') ? (api.getCstFields() || []) : [];
    var openTitle = '';
    for (var ofi = 0; ofi < openFields.length; ofi++) {
      if (String(openFields[ofi].key || '').toLowerCase() === 'name') {
        openTitle = String(openFields[ofi].value || '').replace(/^"|"$/g, '');
        break;
      }
    }

    var uiState = {
      tab: startTab,
      templateId: startTab === 'gui' ? 'arcade_terminal_3d' : 'visor_combat',
      hudName: openStem || '',
      hudTitle: openTitle || '',
      reticleStyle: 'praetor_chevron',
      reticleMaterial: '',
      themeFont: 'tt_supermolot',
      emitPlayerHudDecl: true,
      aspect: '16:9',
      gridSnap: 8,
      visorTilt: true,
      addMenuOpen: false,
      widgets: [],
      selectedId: '',
      guides: [],
      simHp: 100,
      simArmor: 75,
      simAmmo: 30,
      simState: 'combat_nominal',
      codeFormat: 'lua',
      hudsCatalog: [],
      guisCatalog: [],
      nativeCatalog: [],
      nativeDoc: defaultNativeBinding('weapon'),
      nativeSimA: 2,
      nativeSimB: 20,
      nativeSimC: 35,
      nativeSimD: 1,
      impGame: 'eternal',
      impCategory: 'all',
      impSourcePath: '',
      impQuery: '',
      impOutSlug: '',
      impEmitCrosshair: true,
      impCatalog: [],
      impSelectedPath: '',
      impDiagMsg: '',
      impScanning: false,
      impDetected: {},
      modUi: { materials: [], crosshairs: [], fonts: [], layouts: [] },
      guiName: openStem || '',
      guiTitle: openTitle || '',
      guiKind: 'security_console',
      guiFw: 1280,
      guiFh: 720,
      guiWw: 48,
      guiWh: 27,
      decompPath: /\.bswf$/i.test(openRel) ? openRel : '',
      fontTtf: '',
      fontName: /\.ttf$/i.test(openRel) ? openStem : '',
      fontSize: 48,
      fontPad: 4,
      fontLo: 32,
      fontHi: 126,
      fontExtra: '',
      fontReadout: 'Ready to bake signed distance-field font atlas.',
      guiReadout: 'Interactive 3D world screen entity + movie + co-op script.',
      status: 'Route 1: Drag widgets on the stage; switch 16:9 / 16:10 / 21:9 to verify anchors.',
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

    function entryPath(it) {
      return String((it && (it.id || it.resource_path)) || '');
    }
    function entryCategory(it) {
      return String((it && (it.ui_category || it.category)) || 'icon');
    }
    function entryBytes(it) {
      return Number((it && (it.size != null ? it.size : it.uncompressed_size)) || 0);
    }

    function selectedImportEntry() {
      for (var i = 0; i < uiState.impCatalog.length; i++) {
        if (entryPath(uiState.impCatalog[i]) === uiState.impSelectedPath) {
          return uiState.impCatalog[i];
        }
      }
      return uiState.impCatalog[0] || null;
    }

    function buildRoute1Recipe() {
      return {
        name: uiState.hudName,
        title: uiState.hudTitle,
        reticle_style: uiState.reticleStyle,
        reticle_material: uiState.reticleMaterial,
        font_name: uiState.themeFont,
        emit_player_hud_decl: uiState.emitPlayerHudDecl,
        visor_tilt_enabled: uiState.visorTilt,
        visor_yaw_deg: 11.5,
        visor_curvature: 0.055,
        telemetry_mode: uiState.simState,
        widgets: uiState.widgets
      };
    }

    function buildNativeRecipe() {
      var nb = uiState.nativeDoc;
      var rec = {
        name: nb.name || 'native_hud',
        title: nb.title || nb.name || 'Native HUD Binding',
        target_kind: nb.target_kind || 'weapon',
        channel: clampChannel(nb.channel, 'hud_native'),
        icon_material: nb.icon_material || ''
      };
      if (rec.target_kind === 'demon') {
        rec.demon_id = nb.demon_id || nb.name || 'custom_demon';
        rec.entity_decl = nb.entity_decl || ('entities/' + rec.demon_id);
        rec.max_health = Number(nb.max_health) || 500;
        rec.rune_duration_s = Number(nb.rune_duration_s) || 45;
        rec.abilities = [
          {
            id: nb.ability_1_id || 'primary',
            label: nb.ability_1_label || 'Primary Attack',
            bind_hint: nb.ability_1_bind || 'LMB',
            cooldown_s: Number(nb.ability_1_cd) || 3.0,
            icon_material: nb.icon_material || ''
          },
          {
            id: nb.ability_2_id || 'secondary',
            label: nb.ability_2_label || 'Secondary Attack',
            bind_hint: nb.ability_2_bind || 'RMB',
            cooldown_s: Number(nb.ability_2_cd) || 8.0,
            icon_material: nb.icon_material || ''
          }
        ];
      } else if (rec.target_kind === 'equipment') {
        rec.equipment_id = nb.equipment_id || nb.name || 'custom_equip';
        rec.slot = nb.slot || 'throwable';
        rec.max_charges = Number(nb.max_charges) || 1;
        rec.cooldown_s = Number(nb.cooldown_s) || 15.0;
        rec.bind_hint = nb.bind_hint || 'G';
      } else {
        rec.weapon_decl = nb.weapon_decl || ('entities/weapons/' + rec.name);
        rec.readout_mode = nb.readout_mode || 'magazine';
        rec.clip_size = Number(nb.clip_size) || 12;
        rec.max_reserve = Number(nb.max_reserve) || 96;
        rec.low_threshold = Number(nb.low_threshold) || 4;
        rec.alt_label = nb.alt_label || '';
      }
      return rec;
    }

    function generateNativeLuaPreview() {
      var r = buildNativeRecipe();
      if (r.target_kind === 'demon') {
        return [
          'api = 1',
          '-- Route 2: DOOM 2016 Default HUD Playable Demon Binding (' + r.name + ')',
          'local hud = require("hud")',
          'local M = {}',
          '',
          'function M.publish(p, state)',
          '    state = state or {}',
          '    hud.publish_demon(p, {',
          '        active = state.active ~= false,',
          '        demon_id = "' + r.demon_id + '",',
          '        title = "' + r.title + '",',
          '        icon = "' + r.icon_material + '",',
          '        health = state.health or ' + r.max_health + ',',
          '        max_health = state.max_health or ' + r.max_health + ',',
          '        rune_remaining_s = state.rune_remaining_s or ' + r.rune_duration_s + ',',
          '        rune_duration_s = ' + r.rune_duration_s + ',',
          '        abilities = {',
          '            { id = "' + r.abilities[0].id + '", label = "' + r.abilities[0].label + '", bind_hint = "' + r.abilities[0].bind_hint + '", cooldown_max = ' + r.abilities[0].cooldown_s + ' },',
          '            { id = "' + r.abilities[1].id + '", label = "' + r.abilities[1].label + '", bind_hint = "' + r.abilities[1].bind_hint + '", cooldown_max = ' + r.abilities[1].cooldown_s + ' },',
          '        },',
          '    })',
          'end',
          '',
          'return M',
          ''
        ].join('\n');
      }
      if (r.target_kind === 'equipment') {
        return [
          'api = 1',
          '-- Route 2: DOOM 2016 Default HUD Equipment Binding (' + r.name + ')',
          'local hud = require("hud")',
          'local M = {}',
          '',
          'function M.publish(p, state)',
          '    state = state or {}',
          '    hud.publish_equipment(p, {',
          '        slot = "' + r.slot + '",',
          '        id = "' + r.equipment_id + '",',
          '        label = "' + r.title + '",',
          '        icon = "' + r.icon_material + '",',
          '        charges = state.charges or ' + r.max_charges + ',',
          '        max_charges = ' + r.max_charges + ',',
          '        cooldown_remaining = state.cooldown_remaining or 0,',
          '        cooldown_max = ' + r.cooldown_s + ',',
          '        bind_hint = "' + r.bind_hint + '",',
          '    })',
          'end',
          '',
          'return M',
          ''
        ].join('\n');
      }
      return [
        'api = 1',
        '-- Route 2: DOOM 2016 Default HUD Weapon Readout Binding (' + r.name + ')',
        'local hud = require("hud")',
        'local M = {}',
        '',
        'function M.publish(p, state)',
        '    state = state or {}',
        '    hud.publish_weapon(p, "' + r.channel + '", {',
        '        mode = "' + r.readout_mode + '",',
        '        label = "' + r.title + '",',
        '        icon = "' + r.icon_material + '",',
        '        clip = state.clip or ' + r.clip_size + ',',
        '        clip_size = ' + r.clip_size + ',',
        '        reserve = state.reserve or ' + r.max_reserve + ',',
        '        low_threshold = ' + r.low_threshold + ',',
        '        alt_label = "' + r.alt_label + '",',
        '    })',
        'end',
        '',
        'return M',
        ''
      ].join('\n');
    }

    function generateHudCode(format) {
      if (uiState.tab === 'native') {
        if (format === 'json') {
          return JSON.stringify(buildNativeRecipe(), null, 2) + '\n';
        }
        return generateNativeLuaPreview();
      }
      if (uiState.tab === 'import') {
        var entry = selectedImportEntry();
        var slug = uiState.impOutSlug || (entry ? slugFromResource(entryPath(entry)) : 'imported_hud_icon');
        if (format === 'json') {
          return JSON.stringify({
            schema: 'doomforge.imported_ui/1',
            game: uiState.impGame,
            resource_path: entry ? entryPath(entry) : '',
            category: entry ? entryCategory(entry) : 'icon',
            slug: slug,
            material_decl: 'materials/hud/' + slug + '.decl',
            image_bimage: 'images/hud/' + slug + '.bimage'
          }, null, 2) + '\n';
        }
        return [
          '{',
          '    stageprogram guiblend',
          '    transmap "images/hud/' + slug + '.tga"',
          '}',
          ''
        ].join('\n');
      }

      var nm = uiState.tab === 'gui' ? uiState.guiName : uiState.hudName;
      if (format === 'lua') {
        if (uiState.tab === 'gui') {
          return [
            'api = 1',
            '-- 3D World Screen Controller (' + nm + ')',
            'local M = {}',
            'function M.push_screen_state(screen_ent, label_txt)',
            '    if screen_ent and screen_ent.is_valid and screen_ent:is_valid() then',
            '        local mv = ui.movie(screen_ent)',
            '        if mv then mv:set_text("header_txt", tostring(label_txt or "ONLINE")) end',
            '    end',
            'end',
            'return M',
            ''
          ].join('\n');
        }
        var spec = ASPECT_SPECS['16:9'];
        var slotsUsed = {};
        var wRows = uiState.widgets.filter(function (w) { return w.visible !== false; }).map(function (w) {
          var box = widgetBoxFromAnchor(w, spec.width, spec.height);
          var sl = bindingToThemeSlot(w.binding);
          slotsUsed[sl] = true;
          return '    { id = "' + w.id + '", slot = "' + sl + '", kind = "' + (w.kind || 'bar') + '", label = "' +
            (w.label || w.id) + '", material = "' + (w.material || '') + '", font = "' + (w.font || '') +
            '", x = ' + Math.round(box.x) + ', y = ' + Math.round(box.y) + ', w = ' + Math.round(box.w) + ', h = ' + Math.round(box.h) + ' },';
        }).join('\n');
        var slotFns = ['vitals', 'weapon', 'abilities', 'objectives', 'match', 'comms'].filter(function (s) {
          return slotsUsed[s];
        }).map(function (s) {
          return '        ' + s + ' = function(c, st) paint_slot(c, st, "' + s + '") end,';
        }).join('\n');
        return [
          'api = 1',
          '-- Route 1: Primitives HUD Theme (' + nm + ') -- gated by SnapMap Player HUD logic node',
          'local hud = require("hud")',
          'local THEME_FONT = "' + (uiState.themeFont || 'tt_supermolot') + '"',
          'local RETICLE_MAT = "' + (uiState.reticleMaterial || '') + '"',
          '',
          'local WIDGETS = {',
          wRows,
          '}',
          '',
          'local function paint_slot(c, st, slot_name)',
          '    for i = 1, #WIDGETS do',
          '        local w = WIDGETS[i]',
          '        if w.slot == slot_name then',
          '            if w.material ~= "" then',
          '                c:image(w.x, w.y, w.w, w.h, w.material, { 1, 1, 1, 0.95 })',
          '            elseif w.kind == "bar" then',
          '                c:bar(w.x, w.y, w.w, w.h, 0.85, { 0.35, 0.82, 0.56, 0.92 }, { 0.05, 0.08, 0.12, 0.72 })',
          '            else',
          '                c:text(w.x + 8, w.y + 8, w.label, { font = (w.font ~= "" and w.font or THEME_FONT), scale = 1.0, shadow = true })',
          '            end',
          '        end',
          '    end',
          'end',
          '',
          'hud.register_theme("' + nm + '", {',
          '    virtual_size = { 1920, 1080 },',
          '    slots = {',
          slotFns,
          '        crosshair = function(c)',
          '            local cx, cy = c:anchor("center")',
          '            if RETICLE_MAT ~= "" then c:image(cx - 22, cy - 22, 44, 44, RETICLE_MAT, { 1, 1, 1, 0.95 })',
          '            else c:circle(cx, cy, 18, { filled = false, thickness = 2.0 }) end',
          '        end,',
          '    },',
          '})',
          ''
        ].join('\n');
      }
      if (format === 'json') {
        return JSON.stringify(buildRoute1Recipe(), null, 2) + '\n';
      }
      return [
        '{',
        '    type ' + (uiState.tab === 'gui' ? 'prop' : 'hud'),
        '    name "' + (uiState.tab === 'gui' ? uiState.guiTitle : uiState.hudTitle) + '"',
        '}',
        ''
      ].join('\n');
    }

    function simValueForBinding(binding) {
      var b = String(binding || 'health_armor');
      if (b === 'health_armor' || b === 'player.health') {
        return { pct: Math.min(1, uiState.simHp / 100), text: uiState.simHp + ' HP', crit: uiState.simHp <= 25 || uiState.simState === 'low_health_critical' };
      }
      if (b === 'player.armor' || b === 'shield_pip') {
        return { pct: Math.min(1, uiState.simArmor / 100), text: uiState.simArmor + ' AP', crit: false };
      }
      if (b === 'ammo_fuel' || b === 'weapon.clip' || b === 'weapon.reserve') {
        return { pct: Math.min(1, uiState.simAmmo / 60), text: uiState.simAmmo + ' / 180', crit: uiState.simAmmo <= 5 };
      }
      if (b === 'objective' || b === 'boss.hp_pct') {
        return { pct: uiState.simState === 'boss_phase_2' ? 0.42 : 0.78, text: uiState.simState === 'boss_phase_2' ? 'PHASE 2  42%' : 'OBJECTIVE 78%', crit: uiState.simState === 'boss_phase_2' };
      }
      if (b === 'coop_status' || b === 'net.var.squad_hp') {
        return { pct: uiState.simState === 'coop_teammate_downed' ? 0.12 : 0.92, text: uiState.simState === 'coop_teammate_downed' ? 'P2 DOWNED' : 'P2 92 HP', crit: uiState.simState === 'coop_teammate_downed' };
      }
      if (b === 'tactical_alert' || b === 'net.var.keypad_ok') {
        return { pct: 1, text: 'PRESS [USE]', crit: false };
      }
      return { pct: 0.85, text: uiState.simState === 'glory_kill_ready' ? 'GLORY KILL' : 'READY', crit: false };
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
        if (uiState.reticleStyle !== 'hidden' || uiState.reticleMaterial) {
          parts.push('<circle cx="' + rcx.toFixed(1) + '" cy="' + rcy.toFixed(1) + '" r="' + rad.toFixed(1) + '" fill="none" stroke="' + (uiState.reticleMaterial ? 'var(--asset-rust)' : 'var(--accent)') + '" stroke-width="3" />');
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
        parts.push('<rect x="' + box.x.toFixed(1) + '" y="' + box.y.toFixed(1) + '" width="' + box.w.toFixed(1) + '" height="' + box.h.toFixed(1) + '" rx="6" fill="' + fill + '" stroke="' + stroke + '" stroke-width="2.5" />');
        parts.push('<circle cx="' + acx.toFixed(1) + '" cy="' + acy.toFixed(1) + '" r="' + ar.toFixed(1) + '" fill="none" stroke="var(--border2)" stroke-width="8" />');
        parts.push('<circle cx="' + acx.toFixed(1) + '" cy="' + acy.toFixed(1) + '" r="' + ar.toFixed(1) + '" fill="none" stroke="var(--asset-teal)" stroke-width="8" stroke-dasharray="' + dash + ' ' + circ.toFixed(1) + '" transform="rotate(-90 ' + acx.toFixed(1) + ' ' + acy.toFixed(1) + ')" />');
        parts.push('<text x="' + acx.toFixed(1) + '" y="' + (acy + 7).toFixed(1) + '" fill="var(--text)" font-size="20" font-weight="600" font-family="Consolas, monospace" text-anchor="middle">' + esc(sv.text) + '</text>');
      } else if (w.kind === 'image' || w.kind === 'sprite') {
        var scx = box.x + box.w * 0.5;
        var scy = box.y + box.h * 0.5;
        var sr = Math.min(box.w, box.h) * 0.26;
        parts.push('<rect x="' + box.x.toFixed(1) + '" y="' + box.y.toFixed(1) + '" width="' + box.w.toFixed(1) + '" height="' + box.h.toFixed(1) + '" rx="6" fill="' + fill + '" stroke="' + stroke + '" stroke-width="2.5" />');
        parts.push('<polygon points="' + scx.toFixed(1) + ',' + (scy - sr).toFixed(1) + ' ' + (scx + sr).toFixed(1) + ',' + scy.toFixed(1) + ' ' + scx.toFixed(1) + ',' + (scy + sr).toFixed(1) + ' ' + (scx - sr).toFixed(1) + ',' + scy.toFixed(1) + '" fill="color-mix(in srgb, var(--asset-gold) 30%, transparent)" stroke="var(--asset-gold)" stroke-width="2.5" />');
        if (w.material) {
          parts.push('<text x="' + scx.toFixed(1) + '" y="' + (box.y + box.h - 10).toFixed(1) + '" fill="var(--text)" font-size="13" font-family="Consolas, monospace" text-anchor="middle">' + esc(slugFromResource(w.material)) + '</text>');
        }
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

    function paintNativeVisorSvg() {
      var svg = el.querySelector('#wbhudNativeSvg');
      if (!svg) return;
      var nb = uiState.nativeDoc;
      var kind = nb.target_kind || 'weapon';
      var vw = 1920, vh = 1080;
      svg.setAttribute('viewBox', '0 0 ' + vw + ' ' + vh);

      var p = [];
      p.push('<rect x="0" y="0" width="' + vw + '" height="' + vh + '" fill="color-mix(in srgb, var(--chrome) 75%, var(--bg))" stroke="var(--border2)" stroke-width="3" />');
      p.push('<path d="M 48 92 Q 960 22 1872 92" fill="none" stroke="color-mix(in srgb, var(--asset-teal) 32%, transparent)" stroke-width="2.5" />');
      p.push('<path d="M 48 988 Q 960 1058 1872 988" fill="none" stroke="color-mix(in srgb, var(--asset-teal) 32%, transparent)" stroke-width="2.5" />');
      p.push('<text x="76" y="72" fill="var(--muted)" font-size="22" font-family="Consolas, monospace">DOOM 2016 STOCK DEFAULT HUD  |  NATIVE VISOR DRIVER (' + esc(kind.toUpperCase()) + ')</text>');

      /* Center stock reticle */
      p.push('<circle cx="960" cy="540" r="24" fill="none" stroke="var(--border2)" stroke-width="2.5" />');
      p.push('<circle cx="960" cy="540" r="3.5" fill="var(--ok)" />');

      if (kind === 'demon') {
        var maxHp = Math.max(1, Number(nb.max_health) || 500);
        var curHp = Math.min(maxHp, Math.round((uiState.nativeSimA / 100) * maxHp));
        var hpPct = curHp / maxHp;
        var runeMax = Math.max(1, Number(nb.rune_duration_s) || 45);
        var runeRem = Math.min(runeMax, Math.round((uiState.nativeSimB / 100) * runeMax));
        var runePct = runeRem / runeMax;

        /* Top-center Demon Rune Timer */
        p.push('<g transform="translate(640, 118)">');
        p.push('<rect x="0" y="0" width="640" height="74" rx="5" fill="color-mix(in srgb, var(--panel) 90%, transparent)" stroke="var(--asset-violet)" stroke-width="2.5" />');
        p.push('<text x="20" y="28" fill="var(--muted)" font-size="18" font-family="Segoe UI, sans-serif">DEMON RUNE ACTIVE  |  ' + esc(nb.title || nb.demon_id) + '</text>');
        p.push('<text x="620" y="28" fill="var(--text)" font-size="21" font-weight="600" font-family="Consolas, monospace" text-anchor="end">' + runeRem + 's / ' + runeMax + 's</text>');
        p.push('<rect x="20" y="44" width="600" height="16" rx="3" fill="var(--field)" />');
        p.push('<rect x="20" y="44" width="' + Math.max(8, 600 * runePct).toFixed(1) + '" height="16" rx="3" fill="var(--asset-violet)" />');
        p.push('</g>');

        /* Bottom-left Demon Vitals */
        p.push('<g transform="translate(76, 872) skewY(2.4)">');
        p.push('<rect x="0" y="0" width="460" height="118" rx="6" fill="color-mix(in srgb, var(--panel) 92%, transparent)" stroke="var(--asset-rust)" stroke-width="3" />');
        p.push('<text x="22" y="34" fill="var(--muted)" font-size="19" font-family="Segoe UI, sans-serif">DEMON VITALS (' + esc(nb.demon_id || 'demon') + ')</text>');
        p.push('<text x="438" y="42" fill="var(--text)" font-size="34" font-weight="700" font-family="Consolas, monospace" text-anchor="end">' + curHp + ' HP</text>');
        p.push('<rect x="22" y="70" width="416" height="24" rx="3" fill="var(--field)" />');
        p.push('<rect x="22" y="70" width="' + Math.max(10, 416 * hpPct).toFixed(1) + '" height="24" rx="3" fill="var(--asset-rust)" />');
        p.push('</g>');

        /* Bottom-right Demon Ability Cards */
        p.push('<g transform="translate(1270, 868) skewY(-2.4)">');
        p.push('<rect x="0" y="0" width="276" height="122" rx="6" fill="color-mix(in srgb, var(--panel) 92%, transparent)" stroke="var(--accent)" stroke-width="2.5" />');
        p.push('<text x="18" y="32" fill="var(--accentStrongText)" font-size="18" font-family="Consolas, monospace">[' + esc(nb.ability_1_bind || 'LMB') + ']</text>');
        p.push('<text x="18" y="64" fill="var(--text)" font-size="22" font-weight="600" font-family="Segoe UI, sans-serif">' + esc(nb.ability_1_label || 'Primary') + '</text>');
        p.push('<text x="18" y="98" fill="var(--ok)" font-size="17" font-family="Consolas, monospace">READY (' + Number(nb.ability_1_cd || 3.5).toFixed(1) + 's CD)</text>');

        p.push('<rect x="294" y="0" width="276" height="122" rx="6" fill="color-mix(in srgb, var(--panel) 92%, transparent)" stroke="var(--border2)" stroke-width="2.5" />');
        p.push('<text x="312" y="32" fill="var(--muted)" font-size="18" font-family="Consolas, monospace">[' + esc(nb.ability_2_bind || 'RMB') + ']</text>');
        p.push('<text x="312" y="64" fill="var(--text)" font-size="22" font-weight="600" font-family="Segoe UI, sans-serif">' + esc(nb.ability_2_label || 'Secondary') + '</text>');
        var cdPct = Math.min(1, uiState.nativeSimC / 100);
        p.push('<rect x="312" y="84" width="240" height="14" rx="3" fill="var(--field)" />');
        p.push('<rect x="312" y="84" width="' + Math.max(8, 240 * (1 - cdPct)).toFixed(1) + '" height="14" rx="3" fill="var(--asset-gold)" />');
        p.push('</g>');
      } else {
        /* Standard Slayer Vitals on Bottom-Left */
        p.push('<g transform="translate(76, 884) skewY(2.4)">');
        p.push('<rect x="0" y="0" width="412" height="106" rx="6" fill="color-mix(in srgb, var(--panel2) 86%, transparent)" stroke="var(--border2)" stroke-width="2" />');
        p.push('<text x="20" y="34" fill="var(--muted)" font-size="18" font-family="Segoe UI, sans-serif">STOCK SLAYER VITALS</text>');
        p.push('<text x="392" y="36" fill="var(--text)" font-size="24" font-weight="600" font-family="Consolas, monospace" text-anchor="end">100 HP  |  75 AP</text>');
        p.push('<rect x="20" y="56" width="372" height="14" rx="2" fill="var(--ok)" />');
        p.push('<rect x="20" y="76" width="279" height="10" rx="2" fill="var(--asset-teal)" />');
        p.push('</g>');

        if (kind === 'equipment') {
          var maxChg = Math.max(1, Math.min(6, Number(nb.max_charges) || 2));
          var curChg = Math.max(0, Math.min(maxChg, Number(uiState.nativeSimD) || 1));
          var cdRemPct = Math.min(1, uiState.nativeSimC / 100);
          p.push('<g transform="translate(1290, 860) skewY(-2.4)">');
          p.push('<rect x="0" y="0" width="554" height="132" rx="6" fill="color-mix(in srgb, var(--panel) 94%, transparent)" stroke="var(--accent)" stroke-width="3" />');
          p.push('<text x="22" y="32" fill="var(--muted)" font-size="18" font-family="Segoe UI, sans-serif">STOCK EQUIPMENT CELL (' + esc((nb.slot || 'throwable').toUpperCase()) + ')</text>');
          p.push('<text x="532" y="32" fill="var(--accentStrongText)" font-size="20" font-weight="600" font-family="Consolas, monospace" text-anchor="end">[' + esc(nb.bind_hint || 'G') + ']</text>');
          p.push('<text x="22" y="68" fill="var(--text)" font-size="26" font-weight="700" font-family="Segoe UI, sans-serif">' + esc(nb.title || nb.equipment_id) + '</text>');
          p.push('<text x="22" y="96" fill="var(--muted)" font-size="16" font-family="Consolas, monospace">' + esc(nb.icon_material || 'materials/hud/default_equip') + '</text>');
          for (var ci = 0; ci < maxChg; ci++) {
            var px0 = 330 + ci * 36;
            var full = ci < curChg;
            p.push('<rect x="' + px0 + '" y="56" width="28" height="32" rx="4" fill="' + (full ? 'var(--asset-gold)' : 'var(--field)') + '" stroke="var(--border2)" stroke-width="2" />');
          }
          p.push('<rect x="22" y="108" width="510" height="10" rx="2" fill="var(--field)" />');
          p.push('<rect x="22" y="108" width="' + Math.max(8, 510 * (1 - cdRemPct)).toFixed(1) + '" height="10" rx="2" fill="var(--asset-gold)" />');
          p.push('</g>');
        } else {
          /* Weapon Visor Readout */
          var mode = nb.readout_mode || 'magazine';
          var clipMax = Math.max(1, Number(nb.clip_size) || 12);
          var resMax = Math.max(1, Number(nb.max_reserve) || 96);
          var clipVal = Math.min(clipMax, Math.max(0, Number(uiState.nativeSimA) || 0));
          var resVal = Math.min(resMax, Math.max(0, Number(uiState.nativeSimB) || 0));
          var pctVal = Math.min(100, Math.max(0, Number(uiState.nativeSimC) || 0));
          var isLow = (mode === 'magazine' ? (clipVal + resVal) <= Number(nb.low_threshold || 4) : (mode === 'pool' && resVal <= Number(nb.low_threshold || 4)));

          var readoutTxt = 'MELEE';
          var barFrac = 1.0;
          if (mode === 'magazine') { readoutTxt = clipVal + ' / ' + resVal; barFrac = clipVal / clipMax; }
          else if (mode === 'pool') { readoutTxt = String(resVal); barFrac = resVal / resMax; }
          else if (mode === 'heat') { readoutTxt = pctVal + '% HEAT'; barFrac = pctVal / 100; }
          else if (mode === 'charge') { readoutTxt = pctVal + '% CHG'; barFrac = pctVal / 100; }

          p.push('<g transform="translate(1254, 854) skewY(-2.4)">');
          p.push('<rect x="0" y="0" width="590" height="138" rx="6" fill="color-mix(in srgb, var(--panel) 94%, transparent)" stroke="' + (isLow ? 'var(--danger)' : 'var(--accent)') + '" stroke-width="3" />');
          p.push('<text x="22" y="32" fill="var(--muted)" font-size="18" font-family="Segoe UI, sans-serif">' + esc(nb.title || nb.name) + '  |  MODE: ' + esc(mode.toUpperCase()) + '</text>');
          p.push('<text x="568" y="76" fill="' + (isLow ? 'var(--dangerText)' : 'var(--text)') + '" font-size="44" font-weight="700" font-family="Consolas, monospace" text-anchor="end">' + esc(readoutTxt) + '</text>');
          p.push('<text x="22" y="70" fill="var(--asset-teal)" font-size="17" font-family="Consolas, monospace">' + esc(nb.icon_material || 'stock weapon icon') + '</text>');
          if (nb.alt_label) {
            p.push('<text x="22" y="96" fill="var(--muted)" font-size="16" font-family="Consolas, monospace">ALTMOD: ' + esc(nb.alt_label) + '  |  CH: ' + esc(clampChannel(nb.channel, 'hud_wpn')) + '</text>');
          }
          p.push('<rect x="22" y="110" width="546" height="14" rx="3" fill="var(--field)" />');
          p.push('<rect x="22" y="110" width="' + Math.max(8, 546 * Math.max(0.02, barFrac)).toFixed(1) + '" height="14" rx="3" fill="' + (mode === 'heat' ? 'var(--asset-rust)' : (isLow ? 'var(--danger)' : 'var(--accent)')) + '" />');
          p.push('</g>');
        }
      }

      p.push('<text x="1844" y="1054" fill="var(--muted)" font-size="18" font-family="Consolas, monospace" text-anchor="end">hud.publish_' + esc(kind) + '  |  No Player HUD node required</text>');
      svg.innerHTML = p.join('');
    }

    function paintCanvasSvg() {
      if (uiState.tab === 'native') {
        paintNativeVisorSvg();
        return;
      }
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
        esc(spec.label) + ' | hud.register_theme("' + esc(uiState.hudName) + '")</text>');

      svg.innerHTML = parts.join('');
      var hzEl = el.querySelector('#wbhudHazardBadge');
      if (hzEl) {
        hzEl.textContent = hazards === 0 ? (uiState.aspect + ' safe (0 clipping)') : (hazards + ' safe-zone warning(s)');
      }
    }

    function syncBackendPreview() {
      var rec = buildRoute1Recipe();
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

    function runImportCatalogScan() {
      uiState.impScanning = true;
      uiState.impDiagMsg = '';
      render();
      callWbSerial(api, 'hud', 'browse_imported_ui', {
        game: uiState.impGame,
        source_root: uiState.impSourcePath.trim(),
        ui_category: uiState.impCategory === 'all' ? '' : uiState.impCategory,
        filter: uiState.impQuery.trim()
      }).then(function (resp) {
        if (!el.isConnected) return;
        uiState.impScanning = false;
        var d = unwrapResp(resp);
        if (d && d.ok && Array.isArray(d.items)) {
          uiState.impCatalog = d.items;
          if (uiState.impCatalog.length > 0) {
            var stillExists = uiState.impCatalog.some(function (it) { return entryPath(it) === uiState.impSelectedPath; });
            if (!stillExists) {
              uiState.impSelectedPath = entryPath(uiState.impCatalog[0]);
              uiState.impOutSlug = slugFromResource(uiState.impSelectedPath);
            }
            uiState.status = 'Found ' + (d.total_matches || d.total_matched || uiState.impCatalog.length) + ' UI elements in ' + uiState.impGame + '.';
          } else {
            uiState.impSelectedPath = '';
            uiState.impDiagMsg = 'No matching UI elements found for the current filter.';
          }
        } else {
          uiState.impCatalog = [];
          uiState.impSelectedPath = '';
          var errTxt = (resp && resp.diagnostics && resp.diagnostics[0] && resp.diagnostics[0].message)
            ? resp.diagnostics[0].message
            : ((d && d.error) ? d.error : 'Provide a valid game install path or archive to browse UI elements.');
          uiState.impDiagMsg = errTxt;
          uiState.status = errTxt;
        }
        render();
      }).catch(function (e) {
        uiState.impScanning = false;
        uiState.impDiagMsg = String(e);
        render();
      });
    }

    function refreshModUiInventory() {
      if (!api || !api.getModDir || !api.getModDir()) return;
      callWbSerial(api, 'hud', 'list_mod_ui_elements', {}).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok) {
          uiState.modUi = {
            materials: Array.isArray(d.materials) ? d.materials : [],
            crosshairs: Array.isArray(d.crosshairs) ? d.crosshairs : [],
            fonts: Array.isArray(d.fonts) ? d.fonts : [],
            layouts: Array.isArray(d.ui_recipes) ? d.ui_recipes : (Array.isArray(d.layouts) ? d.layouts : [])
          };
          render();
        }
      }).catch(function () {});
    }

    function detectSourcesOnce() {
      callWbSerial(api, 'hud', 'detect_ui_sources', {}).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && d.ok && Array.isArray(d.sources)) {
          var map = {};
          for (var i = 0; i < d.sources.length; i++) {
            map[d.sources[i].game] = d.sources[i];
          }
          uiState.impDetected = map;
          var cur = map[uiState.impGame];
          if (cur && cur.detected && cur.root_path && !uiState.impSourcePath) {
            uiState.impSourcePath = cur.root_path;
          }
          if (uiState.tab === 'import' && uiState.impCatalog.length === 0 && !uiState.impScanning) {
            runImportCatalogScan();
          } else {
            render();
          }
        }
      }).catch(function () {});
    }

    function applyNativeRecipeToState(rc) {
      if (!rc) return;
      var base = defaultNativeBinding(rc.target_kind || 'weapon');
      for (var k in rc) {
        if (Object.prototype.hasOwnProperty.call(rc, k) && k !== 'abilities') base[k] = rc[k];
      }
      if (rc.icon && !rc.icon_material) base.icon_material = rc.icon;
      if (rc.weapon_mode && !rc.readout_mode) base.readout_mode = rc.weapon_mode;
      if (rc.reserve_max != null && rc.max_reserve == null) base.max_reserve = Number(rc.reserve_max) || 0;
      if (rc.aux_label != null && rc.alt_label == null) base.alt_label = rc.aux_label;
      if (rc.equipment_slot && !rc.slot) base.slot = rc.equipment_slot;
      if (rc.timer_duration != null && rc.rune_duration_s == null) base.rune_duration_s = Number(rc.timer_duration) || 45;
      if (rc.cooldown_sec != null && rc.cooldown_s == null) base.cooldown_s = Number(rc.cooldown_sec) || 15;
      if (Array.isArray(rc.abilities) && rc.abilities[0]) {
        base.ability_1_id = rc.abilities[0].id || base.ability_1_id;
        base.ability_1_label = rc.abilities[0].label || base.ability_1_label;
        base.ability_1_bind = rc.abilities[0].bind_hint || base.ability_1_bind;
        base.ability_1_cd = rc.abilities[0].cooldown_s || rc.abilities[0].cooldown_sec || base.ability_1_cd;
      }
      if (Array.isArray(rc.abilities) && rc.abilities[1]) {
        base.ability_2_id = rc.abilities[1].id || base.ability_2_id;
        base.ability_2_label = rc.abilities[1].label || base.ability_2_label;
        base.ability_2_bind = rc.abilities[1].bind_hint || base.ability_2_bind;
        base.ability_2_cd = rc.abilities[1].cooldown_s || rc.abilities[1].cooldown_sec || base.ability_2_cd;
      }
      uiState.nativeDoc = base;
    }

    function loadNativeBindings(autoInspectFirst) {
      if (!api || !api.getModDir || !api.getModDir()) return;
      callWbSerial(api, 'hud', 'list_native_bindings', {}).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && Array.isArray(d.bindings)) {
          uiState.nativeCatalog = d.bindings;
          if (d.bindings.length > 0 && autoInspectFirst) {
            callWbSerial(api, 'hud', 'inspect_native_binding', { name: d.bindings[0].name }).then(function (r2) {
              if (!el.isConnected) return;
              var d2 = unwrapResp(r2);
              if (d2 && d2.ok && d2.recipe) {
                applyNativeRecipeToState(d2.recipe);
                render();
              }
            }).catch(function () {});
          }
          render();
        }
      }).catch(function () {});
    }

    function loadGuisCatalog() {
      if (!api || !api.getModDir || !api.getModDir()) return;
      callWbSerial(api, 'bswf', 'list_guis', {}).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d && Array.isArray(d.guis)) {
          uiState.guisCatalog = d.guis.map(function (g) { return g.name; });
          render();
        }
      }).catch(function () {});
    }

    function dispatchTabLoaders() {
      if (uiState.tab === 'import') {
        uiState.status = 'Route 3: Browse and extract real UI assets from DOOM Eternal, DOOM 3, Dark Ages, or raw SWF.';
        if (uiState.impCatalog.length === 0 && !uiState.impScanning) runImportCatalogScan();
        refreshModUiInventory();
        detectSourcesOnce();
        loadNativeBindings(false);
        loadGuisCatalog();
      } else if (uiState.tab === 'native') {
        uiState.status = 'Route 2: Publishes DOOM 2016 Default HUD telemetry via hud.publish_* (no Player HUD node needed).';
        loadNativeBindings(true);
        refreshModUiInventory();
        detectSourcesOnce();
        loadGuisCatalog();
      } else {
        refreshModUiInventory();
        syncBackendPreview();
        loadNativeBindings(true);
        loadGuisCatalog();
        detectSourcesOnce();
      }
    }

    function refreshCatalogs() {
      if (api && api.post) api.post({ cmd: 'composerList', domain: 'hud' });
      if (!api || !api.getModDir || !api.getModDir()) {
        detectSourcesOnce();
        return;
      }
      callWbSerial(api, 'hud', 'list_huds', { bootstrap: true, tab: uiState.tab }).then(function (resp) {
        if (!el.isConnected) return;
        var d = unwrapResp(resp);
        if (d) {
          if (Array.isArray(d.huds)) {
            uiState.hudsCatalog = d.huds.map(function (h) { return h.name; });
          }
          if (!userChoseTab && d.default_route && validTabs[d.default_route] && d.default_route !== uiState.tab) {
            uiState.tab = d.default_route;
          }
          if (Array.isArray(d.native_bindings)) {
            uiState.nativeCatalog = d.native_bindings;
          }
          if (d.first_native_recipe) {
            applyNativeRecipeToState(d.first_native_recipe);
          }
          if (d.mod_ui) {
            uiState.modUi = {
              materials: Array.isArray(d.mod_ui.materials) ? d.mod_ui.materials : [],
              crosshairs: Array.isArray(d.mod_ui.crosshairs) ? d.mod_ui.crosshairs : [],
              fonts: Array.isArray(d.mod_ui.fonts) ? d.mod_ui.fonts : [],
              layouts: Array.isArray(d.mod_ui.ui_recipes) ? d.mod_ui.ui_recipes : []
            };
          }
          if (Array.isArray(d.sources)) {
            var map = {};
            for (var i = 0; i < d.sources.length; i++) map[d.sources[i].game] = d.sources[i];
            uiState.impDetected = map;
            var cur = map[uiState.impGame];
            if (cur && cur.detected && cur.root_path && !uiState.impSourcePath) {
              uiState.impSourcePath = cur.root_path;
            }
          }
          if (d.import_catalog && Array.isArray(d.import_catalog.items)) {
            uiState.impScanning = false;
            uiState.impCatalog = d.import_catalog.items;
            if (uiState.impCatalog.length > 0) {
              uiState.impSelectedPath = entryPath(uiState.impCatalog[0]);
              uiState.impOutSlug = slugFromResource(uiState.impSelectedPath);
            }
          }
        }
        if (uiState.tab === 'import') {
          uiState.status = uiState.impCatalog.length > 0
            ? ('Found ' + uiState.impCatalog.length + ' UI elements in ' + uiState.impGame + '.')
            : 'Route 3: Browse and extract real UI assets from DOOM Eternal, DOOM 3, Dark Ages, or raw SWF.';
          if (uiState.impCatalog.length === 0 && !uiState.impScanning) runImportCatalogScan();
        } else if (uiState.tab === 'native') {
          uiState.status = 'Route 2: Publishes DOOM 2016 Default HUD telemetry via hud.publish_' + (uiState.nativeDoc.target_kind || 'weapon') + ' (no Player HUD node needed).';
        } else {
          syncBackendPreview();
        }
        loadGuisCatalog();
        render();
      }).catch(function () {
        dispatchTabLoaders();
      });
    }

    function renderDatalistsHtml() {
      var matList = uiState.modUi.materials.map(function (m) {
        return m.replace(/\.decl$/i, '');
      });
      var fontList = ['tt_supermolot', 'eternal_bold', 'eternal_numerals', 'id_tactical'].concat(
        uiState.modUi.fonts.map(function (f) { return slugFromResource(f); })
      );
      return '<datalist id="wbhudModMatsList">' + matList.map(function (m) { return '<option value="' + esc(m) + '"></option>'; }).join('') + '</datalist>' +
             '<datalist id="wbhudModFontsList">' + fontList.map(function (f) { return '<option value="' + esc(f) + '"></option>'; }).join('') + '</datalist>';
    }

    function renderRoute1AndGuiSection(isGui) {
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
          '    <div class="p7-pg-lbl">9-Point Anchor</div>',
          '    <div class="p7-pg-ctl">',
          '      <div class="p7-pin-grid" role="group" aria-label="9-point responsive anchor">' + pinGridHtml + '</div>',
          '      <select id="wbhud-w-anc"' + dis + '>' +
                   ANCHORS.map(function (a) { return '<option value="' + a + '"' + (sel.anchor === a ? ' selected' : '') + '>' + a + '</option>'; }).join('') +
          '      </select>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Offset &amp; Size</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="number" class="mono" id="wbhud-w-ox" value="' + Math.round(sel.offset_x || 0) + '" title="Offset X"' + dis + '>',
          '      <input type="number" class="mono" id="wbhud-w-oy" value="' + Math.round(sel.offset_y || 0) + '" title="Offset Y"' + dis + '>',
          '      <input type="number" class="mono" id="wbhud-w-w" value="' + Math.round(sel.w || 160) + '" min="24" title="Width"' + dis + '>',
          '      <input type="number" class="mono" id="wbhud-w-h" value="' + Math.round(sel.h || 48) + '" min="24" title="Height"' + dis + '>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Telemetry Slot</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" class="mono" id="wbhud-w-bind" list="wbhud-bind-list" value="' + esc(sel.binding || 'health_armor') + '"' + dis + '>',
          '      <datalist id="wbhud-bind-list">' + bindOpts.map(function (b) { return '<option value="' + esc(b) + '"></option>'; }).join('') + '</datalist>',
          '    </div>',
          '  </div>',
          (!isGui ? [
            '  <div class="p7-pg-row">',
            '    <div class="p7-pg-lbl">Imported Art &amp; Font</div>',
            '    <div class="p7-pg-ctl">',
            '      <input type="text" class="mono" id="wbhud-w-mat" list="wbhudModMatsList" value="' + esc(sel.material || '') + '" placeholder="materials/hud/..." title="Imported HUD material"' + dis + '>',
            '      <input type="text" class="mono" id="wbhud-w-font" list="wbhudModFontsList" value="' + esc(sel.font || uiState.themeFont || '') + '" placeholder="tt_supermolot" title="Widget or theme font"' + dis + '>',
            '    </div>',
            '  </div>',
            '  <div class="p7-pg-row">',
            '    <div class="p7-pg-lbl">Reticle &amp; Tilt</div>',
            '    <div class="p7-pg-ctl">',
            '      <select id="wbhudReticle">' + RETICLE_STYLES.map(function (r) { return '<option value="' + r.id + '"' + (uiState.reticleStyle === r.id ? ' selected' : '') + '>' + esc(r.label) + '</option>'; }).join('') + '</select>',
            '      <input type="text" class="mono" id="wbhudReticleMat" list="wbhudModMatsList" value="' + esc(uiState.reticleMaterial || '') + '" placeholder="Reticle material">',
            '      <label class="df-check" title="Praetor 2.5D visor curvature"><input type="checkbox" id="wbhudTiltChk"' + (uiState.visorTilt ? ' checked' : '') + '><span>Tilt</span></label>',
            '    </div>',
            '  </div>'
          ].join('\n') : [
            '  <div class="p7-pg-row">',
            '    <div class="p7-pg-lbl">Screen Header &amp; Kind</div>',
            '    <div class="p7-pg-ctl">',
            '      <input type="text" id="wbhudGuiTitle" value="' + esc(uiState.guiTitle) + '">',
            '      <select id="wbhudGuiKind">' + TERMINAL_KINDS.map(function (k) { return '<option value="' + k.id + '"' + (uiState.guiKind === k.id ? ' selected' : '') + '>' + esc(k.label) + '</option>'; }).join('') + '</select>',
            '    </div>',
            '  </div>',
            '  <div class="p7-pg-row">',
            '    <div class="p7-pg-lbl">Resolution &amp; World (u)</div>',
            '    <div class="p7-pg-ctl">',
            '      <input type="number" class="mono" id="wbhudGuiFw" value="' + uiState.guiFw + '" title="Pixel Width">',
            '      <input type="number" class="mono" id="wbhudGuiFh" value="' + uiState.guiFh + '" title="Pixel Height">',
            '      <input type="number" class="mono" id="wbhudGuiWw" value="' + uiState.guiWw + '" title="World Width (u)">',
            '      <input type="number" class="mono" id="wbhudGuiWh" value="' + uiState.guiWh + '" title="World Height (u)">',
            '    </div>',
            '  </div>',
            '  <div class="p7-pg-row">',
            '    <div class="p7-pg-lbl">Decompile Movie</div>',
            '    <div class="p7-pg-ctl">',
            '      <input type="text" class="mono" id="wbhudDecompPath" value="' + esc(uiState.decompPath) + '">',
            '      <button type="button" class="btn st-btn small" id="wbhudGuiDecompBtn">Decompile</button>',
            '    </div>',
            '  </div>'
          ].join('\n')),
          '</div>'
        ].join('\n');
      }

      var routeBanner = '';
      if (!isGui) {
        var warn = !uiState.emitPlayerHudDecl;
        routeBanner = '<div class="wbhud-route-note' + (warn ? ' is-warn' : '') + '">' +
          iconUse(warn ? 'triangle-alert' : 'circle-info', warn ? '' : 'ab-violet') +
          '<span class="wbhud-rn-txt">' +
            (warn
              ? ('Player HUD decl disabled: theme "' + esc(uiState.hudName) + '" cannot be selected in SnapMap.')
              : 'Requires a Player HUD logic node in SnapMap. On Default HUD, custom primitives stay inactive.') +
          '</span>' +
          '<label class="df-check" title="Emit player/huds/' + esc(uiState.hudName) + '.decl">' +
            '<input type="checkbox" id="wbhudEmitDeclChk"' + (uiState.emitPlayerHudDecl ? ' checked' : '') + '><span>Player HUD Decl</span>' +
          '</label>' +
        '</div>';
      }

      return [
        routeBanner,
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
        '<div class="p7-stage p7-hud-stage" id="wbhudStageWrap">',
        '  <svg class="p7-hud-svg" id="wbhudSvg" viewBox="0 0 1920 1080" preserveAspectRatio="xMidYMid meet"></svg>',
        '</div>',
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
        '<div class="p7-cat-head">' + iconUse('layers', 'ab-violet') + '<span>Widget Layers</span><span class="p7-cat-meta">' + uiState.widgets.length + ' widgets</span></div>',
        '<div class="p7-outliner" style="max-height:120px;">' + layersHtml + '</div>',
        inspHtml
      ].join('\n');
    }

    function renderRoute2NativeSection() {
      var nb = uiState.nativeDoc;
      var kind = nb.target_kind || 'weapon';
      var savedOpts = uiState.nativeCatalog.map(function (b) {
        return '<option value="' + esc(b.name) + '"' + (b.name === nb.name ? ' selected' : '') + '>' + esc(b.name) + ' (' + esc(b.target_kind) + ')</option>';
      }).join('');
      if (!savedOpts) {
        savedOpts = '<option value="' + esc(nb.name) + '">' + esc(nb.name) + ' (unsaved)</option>';
      }

      var specificRows = '';
      if (kind === 'demon') {
        specificRows = [
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Demon ID &amp; Entity</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" class="mono" id="wbhudNatDemonId" value="' + esc(nb.demon_id || '') + '" placeholder="marauder">',
          '      <input type="text" class="mono" id="wbhudNatEntity" value="' + esc(nb.entity_decl || '') + '" placeholder="entities/playable_marauder">',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Max HP &amp; Rune (s)</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="number" class="mono" id="wbhudNatMaxHp" value="' + Number(nb.max_health || 500) + '" min="1">',
          '      <input type="number" class="mono" id="wbhudNatRuneSec" value="' + Number(nb.rune_duration_s || 45) + '" min="1">',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Primary Ability</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" id="wbhudNatAb1Lbl" value="' + esc(nb.ability_1_label || '') + '" placeholder="Ability 1">',
          '      <input type="text" class="mono" id="wbhudNatAb1Bind" value="' + esc(nb.ability_1_bind || 'LMB') + '" style="max-width:54px;">',
          '      <input type="number" class="mono" id="wbhudNatAb1Cd" value="' + Number(nb.ability_1_cd || 3.5) + '" step="0.5" style="max-width:58px;" title="Cooldown (s)">',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Secondary Ability</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" id="wbhudNatAb2Lbl" value="' + esc(nb.ability_2_label || '') + '" placeholder="Ability 2">',
          '      <input type="text" class="mono" id="wbhudNatAb2Bind" value="' + esc(nb.ability_2_bind || 'RMB') + '" style="max-width:54px;">',
          '      <input type="number" class="mono" id="wbhudNatAb2Cd" value="' + Number(nb.ability_2_cd || 10.0) + '" step="0.5" style="max-width:58px;" title="Cooldown (s)">',
          '    </div>',
          '  </div>'
        ].join('\n');
      } else if (kind === 'equipment') {
        specificRows = [
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Equipment ID &amp; Slot</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" class="mono" id="wbhudNatEquipId" value="' + esc(nb.equipment_id || '') + '" placeholder="flame_belch">',
          '      <select id="wbhudNatSlot">' +
                   [['throwable', 'Throwable'], ['shoulder', 'Shoulder Launcher'], ['aux', 'Auxiliary']].map(function (s) {
                     return '<option value="' + s[0] + '"' + (nb.slot === s[0] ? ' selected' : '') + '>' + s[1] + '</option>';
                   }).join('') +
          '      </select>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Charges, CD &amp; Bind</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="number" class="mono" id="wbhudNatCharges" value="' + Number(nb.max_charges || 2) + '" min="1" max="6" title="Max charges">',
          '      <input type="number" class="mono" id="wbhudNatEquipCd" value="' + Number(nb.cooldown_s || 16) + '" step="0.5" title="Cooldown (s)">',
          '      <input type="text" class="mono" id="wbhudNatBindHint" value="' + esc(nb.bind_hint || 'G') + '" style="max-width:58px;" title="Keybind hint">',
          '    </div>',
          '  </div>'
        ].join('\n');
      } else {
        specificRows = [
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Weapon Entity Decl</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" class="mono" id="wbhudNatWpnDecl" value="' + esc(nb.weapon_decl || '') + '" placeholder="entities/weapons/...">',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Readout Mode</div>',
          '    <div class="p7-pg-ctl">',
          '      <select id="wbhudNatMode">' +
                   [
                     ['magazine', 'Magazine (Clip / Reserve)'],
                     ['pool',     'Ammo Pool Only'],
                     ['heat',     'Heat / Overheat Gauge'],
                     ['charge',   'Charge Meter'],
                     ['none',     'Melee / No Counter']
                   ].map(function (m) {
                     return '<option value="' + m[0] + '"' + (nb.readout_mode === m[0] ? ' selected' : '') + '>' + m[1] + '</option>';
                   }).join('') +
          '      </select>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Clip, Pool &amp; Low</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="number" class="mono" id="wbhudNatClip" value="' + Number(nb.clip_size || 2) + '" min="0" title="Clip size">',
          '      <input type="number" class="mono" id="wbhudNatPool" value="' + Number(nb.max_reserve || 24) + '" min="0" title="Max reserve">',
          '      <input type="number" class="mono" id="wbhudNatLow" value="' + Number(nb.low_threshold || 4) + '" min="0" title="Low ammo warning">',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Alt-Fire Mod Label</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" id="wbhudNatAlt" value="' + esc(nb.alt_label || '') + '" placeholder="Optional mod readout label">',
          '    </div>',
          '  </div>'
        ].join('\n');
      }

      return [
        '<div class="wbhud-route-note">' +
          iconUse('circle-info', 'ab-teal') +
          '<span class="wbhud-rn-txt">Drives DOOM 2016 native Default HUD widgets via hud.publish_' + esc(kind) + ' (no Player HUD node needed).</span>' +
        '</div>',
        '<div class="p7-subbar">',
        '  <label>Bindings<select id="wbhudNativeSavedSel">' + savedOpts + '</select></label>',
        '  <button type="button" class="btn st-btn small" id="wbhudNativePickImportBtn">Pick Imported Icon</button>',
        '  <span class="spacer"></span>',
        '  <span class="p7-unit">Channel: ' + esc(clampChannel(nb.channel, 'hud_native')) + '</span>',
        '</div>',
        '<div class="p7-stage p7-hud-stage" id="wbhudStageWrap">',
        '  <svg class="p7-hud-svg" id="wbhudNativeSvg" viewBox="0 0 1920 1080" preserveAspectRatio="xMidYMid meet"></svg>',
        '</div>',
        '<div class="wbhud-sim-bar">',
        '  <div class="wbhud-sim-cell"><div class="wbhud-sim-lbl"><span>' + (kind === 'demon' ? 'HP %' : 'Clip') + '</span><b id="wbhudNatSimALbl">' + uiState.nativeSimA + '</b></div><input type="range" id="wbhudNatSimA" min="0" max="100" value="' + uiState.nativeSimA + '"></div>',
        '  <div class="wbhud-sim-cell"><div class="wbhud-sim-lbl"><span>' + (kind === 'demon' ? 'Rune %' : 'Reserve') + '</span><b id="wbhudNatSimBLbl">' + uiState.nativeSimB + '</b></div><input type="range" id="wbhudNatSimB" min="0" max="100" value="' + uiState.nativeSimB + '"></div>',
        '  <div class="wbhud-sim-cell"><div class="wbhud-sim-lbl"><span>' + (kind === 'weapon' ? 'Heat/Chg' : 'Cooldown %') + '</span><b id="wbhudNatSimCLbl">' + uiState.nativeSimC + '</b></div><input type="range" id="wbhudNatSimC" min="0" max="100" value="' + uiState.nativeSimC + '"></div>',
        '  <div class="wbhud-sim-cell"><div class="wbhud-sim-lbl"><span>Charges</span><b id="wbhudNatSimDLbl">' + uiState.nativeSimD + '</b></div><input type="range" id="wbhudNatSimD" min="0" max="6" value="' + uiState.nativeSimD + '"></div>',
        '</div>',
        '<div class="p7-cat-head">' + iconUse('sliders', 'ab-teal') + '<span>Native Default-HUD Binding</span><span class="p7-cat-meta">scripts/hud_native_' + esc(nb.name) + '.lua</span></div>',
        '<div class="p7-pg">',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Display Title &amp; Ch</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="text" id="wbhudNatTitle" value="' + esc(nb.title || '') + '" placeholder="Display title">',
        '      <input type="text" class="mono" id="wbhudNatChan" value="' + esc(clampChannel(nb.channel, 'hud_native')) + '" maxlength="14" style="max-width:112px;" title="Network channel (1..14 chars)">',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">HUD Icon Material</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="text" class="mono" id="wbhudNatIcon" list="wbhudModMatsList" value="' + esc(nb.icon_material || '') + '" placeholder="materials/hud/...">',
        '    </div>',
        '  </div>',
        specificRows,
        '</div>'
      ].join('\n');
    }

    function renderImportPreviewGraphicSvg(entry) {
      if (!entry) {
        return '<svg viewBox="0 0 320 150"><rect x="1" y="1" width="318" height="148" fill="none" stroke="var(--border)" /><text x="160" y="79" fill="var(--muted)" font-size="12" font-family="Segoe UI, sans-serif" text-anchor="middle">Select a UI element to preview</text></svg>';
      }
      var cat = entryCategory(entry);
      var shortNm = slugFromResource(entryPath(entry));
      if (cat === 'reticle') {
        return '<svg viewBox="0 0 320 150">' +
          '<rect x="4" y="4" width="312" height="142" fill="color-mix(in srgb, var(--panel) 84%, var(--bg))" stroke="var(--border2)" />' +
          '<circle cx="160" cy="72" r="34" fill="none" stroke="var(--asset-rust)" stroke-width="2.5" />' +
          '<circle cx="160" cy="72" r="14" fill="none" stroke="var(--accent)" stroke-width="1.8" stroke-dasharray="5 3" />' +
          '<circle cx="160" cy="72" r="3" fill="var(--ok)" />' +
          '<line x1="112" y1="72" x2="132" y2="72" stroke="var(--text)" stroke-width="2" />' +
          '<line x1="188" y1="72" x2="208" y2="72" stroke="var(--text)" stroke-width="2" />' +
          '<line x1="160" y1="26" x2="160" y2="44" stroke="var(--text)" stroke-width="2" />' +
          '<line x1="160" y1="100" x2="160" y2="118" stroke="var(--text)" stroke-width="2" />' +
          '<text x="160" y="138" fill="var(--muted)" font-size="11" font-family="Consolas, monospace" text-anchor="middle">' + esc(shortNm) + ' (BIM -> DXT5 + crosshair decl)</text>' +
        '</svg>';
      }
      if (cat === 'font') {
        return '<svg viewBox="0 0 320 150">' +
          '<rect x="4" y="4" width="312" height="142" fill="color-mix(in srgb, var(--panel) 84%, var(--bg))" stroke="var(--border2)" />' +
          '<text x="160" y="66" fill="var(--text)" font-size="34" font-weight="700" font-family="Consolas, monospace" text-anchor="middle">Aa 0129</text>' +
          '<text x="160" y="96" fill="var(--asset-blue)" font-size="13" font-family="Consolas, monospace" text-anchor="middle">SDF GLYPH ATLAS + METRICS</text>' +
          '<text x="160" y="134" fill="var(--muted)" font-size="11" font-family="Consolas, monospace" text-anchor="middle">fonts/' + esc(shortNm) + '.json + .png</text>' +
        '</svg>';
      }
      if (cat === 'swf') {
        return '<svg viewBox="0 0 320 150">' +
          '<rect x="4" y="4" width="312" height="142" fill="color-mix(in srgb, var(--panel) 84%, var(--bg))" stroke="var(--border2)" />' +
          '<rect x="34" y="22" width="252" height="90" rx="4" fill="none" stroke="var(--asset-violet)" stroke-width="2" />' +
          '<rect x="48" y="76" width="112" height="22" rx="2" fill="color-mix(in srgb, var(--asset-violet) 26%, var(--panel))" stroke="var(--asset-violet)" />' +
          '<circle cx="236" cy="64" r="22" fill="none" stroke="var(--asset-teal)" stroke-width="3" />' +
          '<text x="52" y="46" fill="var(--text)" font-size="13" font-family="Consolas, monospace">idSWF Sprites &amp; Shapes</text>' +
          '<text x="160" y="134" fill="var(--muted)" font-size="11" font-family="Consolas, monospace" text-anchor="middle">.studio/huds/' + esc(shortNm) + '.ui.json</text>' +
        '</svg>';
      }
      return '<svg viewBox="0 0 320 150">' +
        '<rect x="4" y="4" width="312" height="142" fill="color-mix(in srgb, var(--panel) 84%, var(--bg))" stroke="var(--border2)" />' +
        '<rect x="96" y="20" width="128" height="88" rx="5" fill="color-mix(in srgb, var(--asset-green) 18%, var(--panel))" stroke="var(--asset-green)" stroke-width="2" />' +
        '<polygon points="160,34 188,64 160,94 132,64" fill="color-mix(in srgb, var(--asset-gold) 28%, transparent)" stroke="var(--asset-gold)" stroke-width="2" />' +
        '<text x="160" y="134" fill="var(--muted)" font-size="11" font-family="Consolas, monospace" text-anchor="middle">materials/hud/' + esc(shortNm) + '.decl</text>' +
      '</svg>';
    }

    function renderRoute3ImportSection() {
      var det = uiState.impDetected[uiState.impGame];
      var detTxt = 'Custom path / manual archive';
      if (det) {
        if (det.detected) {
          detTxt = det.root_path + (uiState.impGame === 'eternal' ? (det.oodle_available ? ' (Oodle codec ready)' : ' (Oodle DLL missing)') : '');
        } else if (uiState.impGame !== 'raw_swf') {
          detTxt = 'Not auto-detected on this PC (set path above)';
        }
      }

      var listRowsHtml = '';
      if (uiState.impScanning) {
        listRowsHtml = '<div class="wbhud-imp-empty">Scanning ' + esc(uiState.impGame) + ' UI catalog...</div>';
      } else if (uiState.impCatalog.length === 0) {
        listRowsHtml = '<div class="wbhud-imp-empty">' + esc(uiState.impDiagMsg || 'Click Scan to list UI elements from the selected game.') + '</div>';
      } else {
        listRowsHtml = uiState.impCatalog.map(function (it) {
          var cat = entryCategory(it);
          var cv = catVisual(cat);
          var rp = entryPath(it);
          var isSel = (rp === uiState.impSelectedPath);
          var slash = rp.lastIndexOf('/');
          var base = slash >= 0 ? rp.slice(slash + 1) : rp;
          return '<button type="button" class="wbhud-imp-row' + (isSel ? ' selected' : '') + '" data-imp-path="' + esc(rp) + '" title="' + esc(rp) + '">' +
            iconUse(cv.icon, cv.tone) +
            '<span class="wbhud-imp-name">' + esc(base) + '</span>' +
            '<span class="wbhud-imp-meta">' + esc(cat) + ' | ' + esc(fmtBytes(entryBytes(it))) + '</span>' +
          '</button>';
        }).join('');
      }

      var sel = selectedImportEntry();
      var selCat = sel ? entryCategory(sel) : 'icon';
      var selPath = sel ? entryPath(sel) : '';
      var outSlug = uiState.impOutSlug || (sel ? slugFromResource(selPath) : 'imported_ui');
      var destLine = 'materials/hud/' + outSlug + '.decl';
      if (sel && selCat === 'font') destLine = 'fonts/' + outSlug + '.json + .png';
      else if (sel && selCat === 'swf') destLine = '.studio/huds/' + outSlug + '.ui.json';
      else if (sel && selCat === 'reticle' && uiState.impEmitCrosshair) destLine = 'materials/hud/' + outSlug + '.decl + player/crosshairs/' + outSlug + '.decl';

      var invItems = [];
      uiState.modUi.materials.forEach(function (m) { invItems.push({ kind: 'material', path: m, icon: 'image', tone: 'ab-green' }); });
      uiState.modUi.crosshairs.forEach(function (c) { invItems.push({ kind: 'crosshair', path: c, icon: 'crosshair', tone: 'ab-rust' }); });
      uiState.modUi.fonts.forEach(function (f) { invItems.push({ kind: 'font', path: f, icon: 'type', tone: 'ab-blue' }); });
      uiState.modUi.layouts.forEach(function (l) { invItems.push({ kind: 'layout', path: l, icon: 'film', tone: 'ab-violet' }); });

      var invHtml = invItems.length === 0
        ? '<div class="wbhud-imp-empty" style="padding:8px 10px;">No imported UI elements in this mod yet.</div>'
        : invItems.map(function (iv) {
            return '<div class="p7-outliner-row" data-inv-path="' + esc(iv.path) + '" data-inv-kind="' + esc(iv.kind) + '">' +
              iconUse(iv.icon, iv.tone) +
              '<span class="p7-outliner-name mono">' + esc(iv.path) + '</span>' +
              '<button type="button" class="btn st-btn small" data-inv-r1="' + esc(iv.path) + '" data-inv-kind="' + esc(iv.kind) + '" style="height:19px;font-size:10px;padding:0 6px;">Route 1</button>' +
              (iv.kind === 'material' ? '<button type="button" class="btn st-btn small" data-inv-r2="' + esc(iv.path) + '" style="height:19px;font-size:10px;padding:0 6px;">Route 2</button>' : '') +
            '</div>';
          }).join('');

      return [
        '<div class="wbhud-route-note">' +
          iconUse('circle-info', 'ab-green') +
          '<span class="wbhud-rn-txt">Extracts real UI textures, reticles, SDF fonts, and SWF movies into your mod (sources staged in .studio/sources/).</span>' +
        '</div>',
        '<div class="p7-subbar">',
        '  <input type="text" class="mono" id="wbhudImpPath" value="' + esc(uiState.impSourcePath) + '" placeholder="Auto-detected install or .swf/.pk4 path" style="flex:1 1 130px;">',
        '  <input type="text" id="wbhudImpQuery" value="' + esc(uiState.impQuery) + '" placeholder="Filter reticle, dash, font..." style="flex:1 1 110px;">',
        '  <button type="button" class="btn st-btn small" id="wbhudImpScanBtn">Scan</button>',
        '</div>',
        '<div class="wbhud-imp-stage" id="wbhudStageWrap">',
        '  <div class="wbhud-imp-list">' + listRowsHtml + '</div>',
        '  <div class="wbhud-imp-prev">',
        '    <div class="wbhud-imp-graphic">' + renderImportPreviewGraphicSvg(sel) + '</div>',
        '    <div class="wbhud-imp-kv">' +
               (sel ? [
                 '<div><b>Resource:</b> <span class="mono">' + esc(selPath) + '</span></div>',
                 '<div><b>Source:</b> <span class="mono">' + esc(sel.res_type || sel.container || uiState.impGame) + '</span> (' + esc(fmtBytes(entryBytes(sel))) + ')</div>',
                 '<div><b>Target:</b> <span class="mono">' + esc(destLine) + '</span></div>'
               ].join('') : '<div>Select any catalog item on the left to inspect its target Rule-46 paths.</div>') +
        '    </div>',
        '    <div class="wbhud-imp-actions">',
        '      <button type="button" class="btn st-btn small" id="wbhudImpToR1Btn"' + (sel ? '' : ' disabled') + '>Import to Route 1</button>',
        '      <button type="button" class="btn st-btn small" id="wbhudImpToR2Btn"' + (sel && selCat !== 'font' && selCat !== 'swf' ? '' : ' disabled') + '>Import to Route 2</button>',
        '    </div>',
        '  </div>',
        '</div>',
        '<div class="p7-pg">',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Output Slug &amp; Reticle</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="text" class="mono" id="wbhudImpSlug" value="' + esc(outSlug) + '" placeholder="output_slug">',
        '      <label class="df-check" title="Also emit player/crosshairs/<slug>.decl"><input type="checkbox" id="wbhudImpCrossChk"' + (uiState.impEmitCrosshair ? ' checked' : '') + '><span>Crosshair Decl</span></label>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Detected Source</div>',
        '    <div class="p7-pg-ctl"><span class="mono" style="font-size:10.5px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + esc(detTxt) + '</span></div>',
        '  </div>',
        '</div>',
        '<div class="p7-cat-head">' + iconUse('package', 'ab-green') + '<span>Mod Imported UI Inventory</span><span class="p7-cat-meta">' + invItems.length + ' cooked</span></div>',
        '<div class="p7-outliner" style="max-height:96px;">' + invHtml + '</div>'
      ].join('\n');
    }

    function renderFontTab() {
      return [
        '<div class="p7-pad-body">',
        '  <div class="st-section">',
        '    <div class="st-section-head"><h3 class="st-section-title">Signed Distance-Field Font Baker</h3></div>',
        '    <p class="st-note">Converts any TrueType or OpenType font into a crisp scalable DOOM 2016 HUD and 3D terminal font atlas.</p>',
        '    <div class="p7-pg" style="border-top:1px solid var(--border);">',
        '      <div class="p7-pg-row"><div class="p7-pg-lbl">Source Font</div><div class="p7-pg-ctl"><input type="text" class="mono" id="wbhudFontTtf" value="' + esc(uiState.fontTtf) + '"></div></div>',
        '      <div class="p7-pg-row"><div class="p7-pg-lbl">Font Atlas Name</div><div class="p7-pg-ctl"><input type="text" class="mono" id="wbhudFontName" value="' + esc(uiState.fontName) + '"></div></div>',
        '      <div class="p7-pg-row"><div class="p7-pg-lbl">Point Size &amp; Padding</div><div class="p7-pg-ctl"><input type="number" id="wbhudFontSize" value="' + uiState.fontSize + '" min="8" max="160"><input type="number" id="wbhudFontPad" value="' + uiState.fontPad + '" min="1" max="16"></div></div>',
        '      <div class="p7-pg-row"><div class="p7-pg-lbl">Codepoint Range</div><div class="p7-pg-ctl"><input type="number" id="wbhudFontLo" value="' + uiState.fontLo + '" min="1"><input type="number" id="wbhudFontHi" value="' + uiState.fontHi + '" min="32"></div></div>',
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
      var tab = uiState.tab;
      var isGui = (tab === 'gui');
      var isFont = (tab === 'font');
      var isKiosk = (tab === 'kiosk');
      var isNative = (tab === 'native');
      var isImport = (tab === 'import');

      var tabsHtml = [
        { id: 'hud',    label: 'Custom Theme', icon: 'shapes',       tone: 'ab-violet' },
        { id: 'native', label: 'Default HUD',  icon: 'sliders',      tone: 'ab-teal' },
        { id: 'import', label: 'Import UI',    icon: 'download',     tone: 'ab-green' },
        { id: 'gui',    label: '3D Screen',    icon: 'monitor',      tone: 'ab-blue' },
        { id: 'kiosk',  label: 'Terminals',    icon: 'clapperboard', tone: 'ab-gold' },
        { id: 'font',   label: 'Fonts',        icon: 'type',         tone: 'ab-blue' }
      ].map(function (t) {
        return '<button type="button" role="tab" aria-selected="' + (tab === t.id ? 'true' : 'false') + '" class="p7-modetab' + (tab === t.id ? ' active' : '') + '" data-tab="' + t.id + '">' +
          iconUse(t.icon, tab === t.id ? t.tone : '') + '<span>' + esc(t.label) + '</span></button>';
      }).join('');

      var leftToolbarHtml = '';
      if (isImport) {
        leftToolbarHtml =
          '<select id="wbhudImpGameSel" class="df-tool-select" style="flex:1 1 104px;max-width:128px;" title="Source game">' +
            IMPORT_GAMES.map(function (g) { return '<option value="' + g.id + '"' + (uiState.impGame === g.id ? ' selected' : '') + '>' + esc(g.label) + '</option>'; }).join('') +
          '</select>' +
          '<select id="wbhudImpCatSel" class="df-tool-select" style="flex:1 1 92px;max-width:112px;" title="UI element category">' +
            IMPORT_CATEGORIES.map(function (c) { return '<option value="' + c.id + '"' + (uiState.impCategory === c.id ? ' selected' : '') + '>' + esc(c.label) + '</option>'; }).join('') +
          '</select>';
      } else if (isNative) {
        var natNames = uiState.nativeCatalog.map(function (b) { return b.name; });
        if (natNames.indexOf(uiState.nativeDoc.name) < 0) natNames.unshift(uiState.nativeDoc.name);
        leftToolbarHtml =
          '<input type="text" class="mono" id="wbhudDocName" list="wbhudDocList" value="' + esc(uiState.nativeDoc.name) + '" style="flex:1 1 88px;max-width:122px;" title="Binding slug">' +
          '<datalist id="wbhudDocList">' + natNames.map(function (n) { return '<option value="' + esc(n) + '"></option>'; }).join('') + '</datalist>' +
          '<select id="wbhudNativeKindSel" class="df-tool-select" style="flex:1 1 96px;max-width:126px;" title="DOOM 2016 Default HUD target">' +
            NATIVE_TARGETS.map(function (t) { return '<option value="' + t.id + '"' + (uiState.nativeDoc.target_kind === t.id ? ' selected' : '') + '>' + esc(t.label) + '</option>'; }).join('') +
          '</select>';
      } else {
        var activeDocName = isGui ? uiState.guiName : uiState.hudName;
        var catList = (isGui ? uiState.guisCatalog : uiState.hudsCatalog).slice();
        if (catList.indexOf(activeDocName) < 0) catList.unshift(activeDocName);
        var tplOpts = [
          ['visor_combat',       'Visor Combat'],
          ['boss_arena_hud',     'Boss Arena HUD'],
          ['coop_squad_hud',     'Co-op Squad HUD'],
          ['arcade_terminal_3d', '3D Security Screen']
        ].map(function (t) {
          return '<option value="' + t[0] + '"' + (uiState.templateId === t[0] ? ' selected' : '') + '>' + esc(t[1]) + '</option>';
        }).join('');
        leftToolbarHtml =
          '<input type="text" class="mono" id="wbhudDocName" list="wbhudDocList" value="' + esc(activeDocName) + '" style="flex:1 1 82px;max-width:116px;" title="Active HUD or 3D Screen slug">' +
          '<datalist id="wbhudDocList">' + catList.map(function (n) { return '<option value="' + esc(n) + '"></option>'; }).join('') + '</datalist>' +
          '<select id="wbhudTplSel" class="df-tool-select" style="flex:1 1 96px;max-width:128px;" title="Starter preset">' + tplOpts + '</select>';
      }

      var codeOptsHtml = '';
      if (isNative) {
        if (uiState.codeFormat === 'decl') uiState.codeFormat = 'lua';
        codeOptsHtml =
          '<option value="lua"' + (uiState.codeFormat === 'lua' ? ' selected' : '') + '>Driver Lua</option>' +
          '<option value="json"' + (uiState.codeFormat === 'json' ? ' selected' : '') + '>Recipe JSON</option>';
      } else if (isImport) {
        codeOptsHtml =
          '<option value="decl"' + (uiState.codeFormat === 'decl' ? ' selected' : '') + '>Material Decl</option>' +
          '<option value="json"' + (uiState.codeFormat === 'json' ? ' selected' : '') + '>Import JSON</option>';
      } else {
        codeOptsHtml =
          '<option value="lua"' + (uiState.codeFormat === 'lua' ? ' selected' : '') + '>Theme Lua</option>' +
          '<option value="decl"' + (uiState.codeFormat === 'decl' ? ' selected' : '') + '>HUD Decl</option>' +
          '<option value="json"' + (uiState.codeFormat === 'json' ? ' selected' : '') + '>Recipe JSON</option>';
      }

      var ctaLabel = 'Compile Theme';
      if (isNative) ctaLabel = 'Compile Binding';
      else if (isImport) ctaLabel = 'Import Element';
      else if (isGui) ctaLabel = 'Compile Screen';

      var bodyHtml = '';
      if (isKiosk) bodyHtml = '<div id="wbhud-p8-kiosk-host"></div>';
      else if (isFont) bodyHtml = renderFontTab();
      else if (isNative) bodyHtml = renderRoute2NativeSection();
      else if (isImport) bodyHtml = renderRoute3ImportSection();
      else bodyHtml = renderRoute1AndGuiSection(isGui);

      el.innerHTML = [
        '<div class="p7-studio wbhud-root" data-wb="hud">',
        renderDatalistsHtml(),
        (!isKiosk ? [
          '  <div class="p7-toolbar">',
          leftToolbarHtml,
          '    <span class="spacer"></span>',
          '    <select id="wbhudCodeKind" class="df-tool-select" title="Generated file preview" style="width:94px;padding:0 18px 0 6px;">' + codeOptsHtml + '</select>',
          '    <button type="button" class="btn st-btn small" id="wbhudViewCodeBtn">View HUD Code</button>',
          (!isFont ? ('    <button type="button" class="btn st-btn small primary" id="wbhudCookBtn">' + esc(ctaLabel) + '</button>') : ''),
          '  </div>'
        ].join('\n') : ''),
        '  <div class="p7-modebar" role="tablist">' + tabsHtml + '</div>',
        bodyHtml,
        (!isKiosk ? ('  <div class="p7-strip"><span id="wbhudStatus">' + esc(isGui ? uiState.guiReadout : uiState.status) + '</span></div>') : ''),
        '</div>'
      ].join('\n');

      if (isKiosk && window.DoomforgeFrontierStudios) {
        var kh = el.querySelector('#wbhud-p8-kiosk-host');
        if (kh) window.DoomforgeFrontierStudios.mountStudio3Kiosk(kh, api);
      } else if (!isFont && !isKiosk && !isImport) {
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

    function executeImportSelected(handoffRoute) {
      var sel = selectedImportEntry();
      if (!sel) {
        uiState.status = 'Select a UI element from the catalog before importing.';
        render();
        return;
      }
      if (!api || !api.getModDir || !api.getModDir()) {
        uiState.status = 'Open a mod folder first to import UI elements.';
        render();
        return;
      }
      var selPath = entryPath(sel);
      var selCat = entryCategory(sel);
      var slug = (uiState.impOutSlug || slugFromResource(selPath)).trim();
      uiState.status = 'Importing ' + selPath + ' -> ' + slug + '...';
      render();
      callWbSerial(api, 'hud', 'import_ui_element', {
        game: uiState.impGame,
        source_root: uiState.impSourcePath.trim(),
        asset_id: selPath,
        as_name: slug,
        emit_crosshair_decl: uiState.impEmitCrosshair
      }).then(function (resp) {
        var d = unwrapResp(resp);
        if (d && d.ok) {
          var rawMat = d.material_path || d.material_decl_path || '';
          var matRef = rawMat ? rawMat.replace(/\.decl$/i, '') : ('materials/hud/' + slug);
          uiState.status = 'Imported ' + (rawMat || d.font_id || d.ui_recipe_rel || slug);
          if (api.toast) api.toast(uiState.status, 'ok');
          refreshModUiInventory();
          if (handoffRoute === 1) {
            if (selCat === 'font') {
              uiState.themeFont = d.font_id || slug;
            } else if (selCat === 'reticle') {
              uiState.reticleMaterial = matRef;
            } else {
              var w = selectedWidget();
              if (w) { w.material = matRef; w.kind = 'image'; }
            }
            uiState.tab = 'hud';
            userChoseTab = true;
          } else if (handoffRoute === 2) {
            uiState.nativeDoc.icon_material = matRef;
            uiState.tab = 'native';
            userChoseTab = true;
          }
        } else {
          var diag = (resp && resp.diagnostics && resp.diagnostics[0]) ? resp.diagnostics[0].message : 'UI import failed.';
          uiState.status = diag;
          if (api.toast) api.toast(diag, 'err');
        }
        render();
      }).catch(function (e) {
        uiState.status = String(e);
        render();
      });
    }

    function bindEvents() {
      var q = function (s) { return el.querySelector(s); };

      Array.prototype.forEach.call(el.querySelectorAll('[data-tab]'), function (btn) {
        btn.addEventListener('click', function () {
          var next = btn.getAttribute('data-tab') || 'hud';
          uiState.tab = next;
          userChoseTab = true;
          uiState.addMenuOpen = false;
          if (next === 'import' && uiState.impCatalog.length === 0 && !uiState.impScanning) {
            var det = uiState.impDetected[uiState.impGame];
            if (det && det.detected && det.root_path && !uiState.impSourcePath) {
              uiState.impSourcePath = det.root_path;
            }
            runImportCatalogScan();
            return;
          }
          render();
        });
      });

      var docInp = q('#wbhudDocName');
      if (docInp) {
        docInp.addEventListener('change', function () {
          var v = docInp.value.trim();
          if (!v) return;
          if (uiState.tab === 'native') {
            uiState.nativeDoc.name = v;
            uiState.nativeDoc.channel = clampChannel('hud_' + v, 'hud_native');
            render();
            return;
          }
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
          } else {
            uiState.hudName = v;
            if (api && api.getModDir && api.getModDir()) {
              callWbSerial(api, 'hud', 'inspect_hud', { name: v }).then(function (resp) {
                var d = unwrapResp(resp);
                if (d && d.ok && d.recipe && Array.isArray(d.recipe.widgets) && d.recipe.widgets.length) {
                  uiState.hudTitle = d.recipe.title || v;
                  uiState.reticleStyle = d.recipe.reticle_style || 'praetor_chevron';
                  uiState.reticleMaterial = d.recipe.reticle_material || '';
                  uiState.themeFont = d.recipe.font_name || 'tt_supermolot';
                  uiState.emitPlayerHudDecl = d.recipe.emit_player_hud_decl !== false;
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

      var natKindSel = q('#wbhudNativeKindSel');
      if (natKindSel) {
        natKindSel.addEventListener('change', function () {
          uiState.nativeDoc = defaultNativeBinding(natKindSel.value || 'weapon');
          render();
        });
      }

      var codeKindSel = q('#wbhudCodeKind');
      if (codeKindSel) {
        codeKindSel.addEventListener('change', function () { uiState.codeFormat = codeKindSel.value || 'lua'; });
      }

      var viewCodeBtn = q('#wbhudViewCodeBtn');
      if (viewCodeBtn) {
        viewCodeBtn.addEventListener('click', function () {
          var fmt = uiState.codeFormat;
          var rel = '';
          var natSlug = uiState.nativeDoc.name || 'native_hud';
          if (uiState.tab === 'native') {
            rel = fmt === 'json'
              ? ('.studio/recipes/hud_native/' + natSlug + '.native_hud.json')
              : ('scripts/hud_native_' + natSlug + '.lua');
          } else if (uiState.tab === 'import') {
            var sl = uiState.impOutSlug || 'imported_ui';
            rel = fmt === 'json' ? ('.studio/huds/' + sl + '.ui.json') : ('materials/hud/' + sl + '.decl');
          } else {
            var nm = (uiState.tab === 'gui' ? uiState.guiName : uiState.hudName) || 'custom_hud';
            rel = fmt === 'lua'
              ? ('scripts/hud_' + nm + '.lua')
              : (fmt === 'json'
                  ? ('.studio/recipes/huds/' + nm + '.hud.json')
                  : (uiState.tab === 'gui' ? ('entities/' + nm + '_terminal.decl') : ('player/huds/' + nm + '.decl')));
          }
          var code = generateHudCode(fmt);
          if (api && api.viewGeneratedCode) api.viewGeneratedCode(rel, code, fmt);
          else if (api && api.openFile) api.openFile(rel, code);
        });
      }

      var cookBtn = q('#wbhudCookBtn');
      if (cookBtn) {
        cookBtn.addEventListener('click', function () {
          if (uiState.tab === 'import') {
            executeImportSelected(0);
            return;
          }
          if (uiState.tab === 'native') {
            if (!api || !api.getModDir || !api.getModDir()) {
              uiState.status = 'Prepared Default HUD binding ' + uiState.nativeDoc.name + ' (open a mod folder to write script).';
              render();
              return;
            }
            var nrec = buildNativeRecipe();
            uiState.status = 'Compiling Default HUD binding ' + nrec.name + '...';
            render();
            callWbSerial(api, 'hud', 'cook_native_hud', { recipe: nrec }).then(function (resp) {
              var d = unwrapResp(resp);
              if (d && d.ok) {
                uiState.status = 'Compiled ' + d.lua_script_path + ' (Default HUD ' + d.target_kind + ' binding).';
                if (api.toast) api.toast('Compiled ' + d.lua_script_path, 'ok');
                refreshCatalogs();
              }
              render();
            }).catch(function () {});
            return;
          }

          var nm = uiState.tab === 'gui' ? uiState.guiName : uiState.hudName;
          if (api && api.post) {
            api.post({
              cmd: 'composerSaveCompile',
              domain: 'hud',
              relPath: '.studio/recipes/huds/' + nm + '.hud.json',
              content: generateHudCode('json')
            });
          }
          if (!api || !api.getModDir || !api.getModDir()) {
            uiState.status = 'Prepared HUD theme ' + nm + ' (open a mod workspace to write cooked assets).';
            render();
            return;
          }
          if (uiState.tab === 'gui') {
            uiState.guiReadout = 'Compiling 3D screen ' + nm + '...';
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
            uiState.status = 'Compiling custom HUD theme ' + nm + '...';
            render();
            callWbSerial(api, 'hud', 'cook_hud', {
              recipe: buildRoute1Recipe()
            }).then(function (resp) {
              var d = unwrapResp(resp);
              if (d && d.ok) {
                uiState.status = uiState.emitPlayerHudDecl
                  ? ('Compiled ' + d.decl_path + ' + ' + d.lua_script_path + ' (select via Player HUD node).')
                  : ('Compiled ' + d.lua_script_path + ' (warning: player/huds/' + nm + '.decl omitted).');
                if (api.toast) api.toast(uiState.status, uiState.emitPlayerHudDecl ? 'ok' : 'warn');
                if (api.requestViewportRefresh) api.requestViewportRefresh();
                refreshCatalogs();
              }
              render();
            }).catch(function () {});
          }
        });
      }

      /* Font tab events */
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

      /* Route 2 (Default HUD) events */
      if (uiState.tab === 'native') {
        var savedSel = q('#wbhudNativeSavedSel');
        if (savedSel) {
          savedSel.addEventListener('change', function () {
            var nm = savedSel.value;
            if (!nm || !api || !api.getModDir || !api.getModDir()) return;
            callWbSerial(api, 'hud', 'inspect_native_binding', { name: nm }).then(function (resp) {
              var d = unwrapResp(resp);
              if (d && d.ok && d.recipe) {
                applyNativeRecipeToState(d.recipe);
                render();
              }
            }).catch(function () {});
          });
        }
        var pickImpBtn = q('#wbhudNativePickImportBtn');
        if (pickImpBtn) {
          pickImpBtn.addEventListener('click', function () {
            uiState.tab = 'import';
            userChoseTab = true;
            if (uiState.impCatalog.length === 0 && !uiState.impScanning) runImportCatalogScan();
            else render();
          });
        }
        var bindNatSim = function (id, lblId, prop) {
          var sl = q(id);
          if (!sl) return;
          sl.addEventListener('input', function () {
            uiState[prop] = Number(sl.value) || 0;
            var lb = q(lblId);
            if (lb) lb.textContent = String(uiState[prop]);
            paintNativeVisorSvg();
          });
        };
        bindNatSim('#wbhudNatSimA', '#wbhudNatSimALbl', 'nativeSimA');
        bindNatSim('#wbhudNatSimB', '#wbhudNatSimBLbl', 'nativeSimB');
        bindNatSim('#wbhudNatSimC', '#wbhudNatSimCLbl', 'nativeSimC');
        bindNatSim('#wbhudNatSimD', '#wbhudNatSimDLbl', 'nativeSimD');

        var commitNative = function () {
          var nb = uiState.nativeDoc;
          if (q('#wbhudNatTitle')) nb.title = q('#wbhudNatTitle').value;
          if (q('#wbhudNatChan')) nb.channel = clampChannel(q('#wbhudNatChan').value, 'hud_native');
          if (q('#wbhudNatIcon')) nb.icon_material = q('#wbhudNatIcon').value.trim();
          if (q('#wbhudNatWpnDecl')) nb.weapon_decl = q('#wbhudNatWpnDecl').value.trim();
          if (q('#wbhudNatMode')) nb.readout_mode = q('#wbhudNatMode').value;
          if (q('#wbhudNatClip')) nb.clip_size = Number(q('#wbhudNatClip').value) || 0;
          if (q('#wbhudNatPool')) nb.max_reserve = Number(q('#wbhudNatPool').value) || 0;
          if (q('#wbhudNatLow')) nb.low_threshold = Number(q('#wbhudNatLow').value) || 0;
          if (q('#wbhudNatAlt')) nb.alt_label = q('#wbhudNatAlt').value;
          if (q('#wbhudNatDemonId')) nb.demon_id = q('#wbhudNatDemonId').value.trim();
          if (q('#wbhudNatEntity')) nb.entity_decl = q('#wbhudNatEntity').value.trim();
          if (q('#wbhudNatMaxHp')) nb.max_health = Number(q('#wbhudNatMaxHp').value) || 500;
          if (q('#wbhudNatRuneSec')) nb.rune_duration_s = Number(q('#wbhudNatRuneSec').value) || 45;
          if (q('#wbhudNatAb1Lbl')) nb.ability_1_label = q('#wbhudNatAb1Lbl').value;
          if (q('#wbhudNatAb1Bind')) nb.ability_1_bind = q('#wbhudNatAb1Bind').value.trim();
          if (q('#wbhudNatAb1Cd')) nb.ability_1_cd = Number(q('#wbhudNatAb1Cd').value) || 3.5;
          if (q('#wbhudNatAb2Lbl')) nb.ability_2_label = q('#wbhudNatAb2Lbl').value;
          if (q('#wbhudNatAb2Bind')) nb.ability_2_bind = q('#wbhudNatAb2Bind').value.trim();
          if (q('#wbhudNatAb2Cd')) nb.ability_2_cd = Number(q('#wbhudNatAb2Cd').value) || 10.0;
          if (q('#wbhudNatEquipId')) nb.equipment_id = q('#wbhudNatEquipId').value.trim();
          if (q('#wbhudNatSlot')) nb.slot = q('#wbhudNatSlot').value;
          if (q('#wbhudNatCharges')) nb.max_charges = Number(q('#wbhudNatCharges').value) || 1;
          if (q('#wbhudNatEquipCd')) nb.cooldown_s = Number(q('#wbhudNatEquipCd').value) || 15;
          if (q('#wbhudNatBindHint')) nb.bind_hint = q('#wbhudNatBindHint').value.trim();
          render();
        };
        ['#wbhudNatTitle', '#wbhudNatChan', '#wbhudNatIcon', '#wbhudNatWpnDecl', '#wbhudNatMode', '#wbhudNatClip',
         '#wbhudNatPool', '#wbhudNatLow', '#wbhudNatAlt', '#wbhudNatDemonId', '#wbhudNatEntity', '#wbhudNatMaxHp',
         '#wbhudNatRuneSec', '#wbhudNatAb1Lbl', '#wbhudNatAb1Bind', '#wbhudNatAb1Cd', '#wbhudNatAb2Lbl',
         '#wbhudNatAb2Bind', '#wbhudNatAb2Cd', '#wbhudNatEquipId', '#wbhudNatSlot', '#wbhudNatCharges',
         '#wbhudNatEquipCd', '#wbhudNatBindHint'].forEach(function (sid) {
          var inp = q(sid);
          if (inp) inp.addEventListener('change', commitNative);
        });
        return;
      }

      /* Route 3 (Import UI) events */
      if (uiState.tab === 'import') {
        var gameSel = q('#wbhudImpGameSel');
        if (gameSel) {
          gameSel.addEventListener('change', function () {
            uiState.impGame = gameSel.value || 'eternal';
            var det = uiState.impDetected[uiState.impGame];
            uiState.impSourcePath = (det && det.detected && det.root_path) ? det.root_path : '';
            runImportCatalogScan();
          });
        }
        var catSel = q('#wbhudImpCatSel');
        if (catSel) {
          catSel.addEventListener('change', function () {
            uiState.impCategory = catSel.value || 'all';
            runImportCatalogScan();
          });
        }
        var scanBtn = q('#wbhudImpScanBtn');
        if (scanBtn) {
          scanBtn.addEventListener('click', function () {
            if (q('#wbhudImpPath')) uiState.impSourcePath = q('#wbhudImpPath').value;
            if (q('#wbhudImpQuery')) uiState.impQuery = q('#wbhudImpQuery').value;
            runImportCatalogScan();
          });
        }
        var qInp = q('#wbhudImpQuery');
        if (qInp) {
          qInp.addEventListener('keydown', function (ev) {
            if (ev.key === 'Enter') {
              uiState.impQuery = qInp.value;
              if (q('#wbhudImpPath')) uiState.impSourcePath = q('#wbhudImpPath').value;
              runImportCatalogScan();
            }
          });
        }
        var pInp = q('#wbhudImpPath');
        if (pInp) {
          pInp.addEventListener('change', function () { uiState.impSourcePath = pInp.value; });
        }
        var slugInp = q('#wbhudImpSlug');
        if (slugInp) {
          slugInp.addEventListener('change', function () { uiState.impOutSlug = slugInp.value.trim(); render(); });
        }
        var crossChk = q('#wbhudImpCrossChk');
        if (crossChk) {
          crossChk.addEventListener('change', function () { uiState.impEmitCrosshair = !!crossChk.checked; render(); });
        }
        Array.prototype.forEach.call(el.querySelectorAll('[data-imp-path]'), function (row) {
          row.addEventListener('click', function () {
            var rp = row.getAttribute('data-imp-path') || '';
            uiState.impSelectedPath = rp;
            uiState.impOutSlug = slugFromResource(rp);
            render();
          });
        });
        var toR1Btn = q('#wbhudImpToR1Btn');
        if (toR1Btn) toR1Btn.addEventListener('click', function () { executeImportSelected(1); });
        var toR2Btn = q('#wbhudImpToR2Btn');
        if (toR2Btn) toR2Btn.addEventListener('click', function () { executeImportSelected(2); });

        Array.prototype.forEach.call(el.querySelectorAll('[data-inv-r1]'), function (btn) {
          btn.addEventListener('click', function (ev) {
            ev.stopPropagation();
            var p = btn.getAttribute('data-inv-r1') || '';
            var k = btn.getAttribute('data-inv-kind') || '';
            if (k === 'font') {
              uiState.themeFont = slugFromResource(p);
            } else if (k === 'crosshair') {
              uiState.reticleMaterial = 'materials/hud/' + slugFromResource(p);
            } else {
              var w = selectedWidget();
              if (w) { w.material = p.replace(/\.decl$/i, ''); w.kind = 'image'; }
            }
            uiState.tab = 'hud';
            userChoseTab = true;
            render();
          });
        });
        Array.prototype.forEach.call(el.querySelectorAll('[data-inv-r2]'), function (btn) {
          btn.addEventListener('click', function (ev) {
            ev.stopPropagation();
            var p = btn.getAttribute('data-inv-r2') || '';
            uiState.nativeDoc.icon_material = p.replace(/\.decl$/i, '');
            uiState.tab = 'native';
            userChoseTab = true;
            render();
          });
        });
        return;
      }

      /* Route 1 & 3D Screen events */
      var emitDeclChk = q('#wbhudEmitDeclChk');
      if (emitDeclChk) {
        emitDeclChk.addEventListener('change', function () {
          uiState.emitPlayerHudDecl = !!emitDeclChk.checked;
          render();
        });
      }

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
            locked: false,
            material: '',
            font: ''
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
          uiState.status = 'Switched stage to ' + uiState.aspect + ' (9-point anchors active).';
          syncBackendPreview();
          render();
        });
      }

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
        if (q('#wbhud-w-bind')) sel.binding = q('#wbhud-w-bind').value.trim() || 'health_armor';
        if (q('#wbhud-w-mat')) sel.material = q('#wbhud-w-mat').value.trim();
        if (q('#wbhud-w-font')) {
          sel.font = q('#wbhud-w-font').value.trim();
          if (sel.font) uiState.themeFont = sel.font;
        }
        if (q('#wbhudReticle')) uiState.reticleStyle = q('#wbhudReticle').value;
        if (q('#wbhudReticleMat')) uiState.reticleMaterial = q('#wbhudReticleMat').value.trim();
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
      ['#wbhud-w-id', '#wbhud-w-lbl', '#wbhud-w-anc', '#wbhud-w-ox', '#wbhud-w-oy', '#wbhud-w-w', '#wbhud-w-h',
       '#wbhud-w-bind', '#wbhud-w-mat', '#wbhud-w-font', '#wbhudReticle', '#wbhudReticleMat', '#wbhudTiltChk',
       '#wbhudGuiTitle', '#wbhudGuiKind', '#wbhudGuiFw', '#wbhudGuiFh', '#wbhudGuiWw', '#wbhudGuiWh'].forEach(function (sid) {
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
  }

  window.DfWorkbenches.hud = {
    mount: function (el, api) { mountHudBswfWorkbench(el, api, 'hud'); }
  };
  window.DfWorkbenches.bswf = {
    mount: function (el, api) { mountHudBswfWorkbench(el, api, 'gui'); }
  };
})();
