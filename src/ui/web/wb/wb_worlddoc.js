/* wb_worlddoc.js -- Phase 7 From-Scratch 3D World & Terrain Studio + 6-Stage Room Pipeline.
 * Modes: Blockout & Volumes | Terrain | Pipeline & Budgets.
 * Exact DOOM 2016 physical scale constants (1m = 52.4934u, Slayer 83u eye / 56x56x92u hull,
 * <=18u max step, 112u jump, 512x256 SnapMap connection doorways, <=46 deg walkable slope).
 * Pure 7-bit ASCII. Styled strictly with studio.css tokens (zero hardcoded hex colors).
 */
(function () {
  'use strict';

  window.DfWorkbenches = window.DfWorkbenches || {};

  var UNITS_PER_METER = 52.4934;
  var WALKABLE_MAX_DEG = 46.0;

  var GEOM_BRUSH_TOOLS = [
    { shape: 'hollow_room',     label: 'Hollow Room',     icon: 'box',       tone: 'ab-module', size: [1024, 1024, 384], mat: 'world/uac_foundry_wall' },
    { shape: 'box',             label: 'Solid Block',     icon: 'square',    tone: 'ab-blue',   size: [256, 256, 128],   mat: 'world/uac_concrete_trim' },
    { shape: 'stairs',          label: 'Stairs <=18u',    icon: 'layers',    tone: 'ab-module', size: [256, 192, 128],   mat: 'world/uac_stairs_tread', steps: 8 },
    { shape: 'ramp',            label: 'Ramp',            icon: 'spline',    tone: 'ab-green',  size: [320, 192, 128],   mat: 'world/uac_ramp_plate' },
    { shape: 'arch',            label: 'Arch / Pillar',   icon: 'shapes',    tone: 'ab-violet', size: [128, 128, 256],   mat: 'world/hell_basalt_pillar' },
    { shape: 'doorway_512x256', label: 'Doorway 512x256', icon: 'door-open', tone: 'ab-gold',   size: [64, 512, 256],    mat: 'world/snapmap_portal_frame' }
  ];

  var VOLUME_TOOLS = [
    { kind: 'collision_shoot_through', label: 'Shoot-Through 0x18', icon: 'crosshair',  tone: 'ab-teal', mask: '0x18', size: [16, 256, 128], mat: 'collision/grate_shoot_through' },
    { kind: 'collision_player_clip',   label: 'Player/AI Clip',     icon: 'shield',     tone: 'ab-teal', mask: '0x10', size: [128, 128, 192], mat: 'collision/player_ai_clip' },
    { kind: 'collision_solid',         label: 'Solid 0x19',         icon: 'package',    tone: 'ab-rust', mask: '0x19', size: [128, 128, 128], mat: 'collision/solid_structural' },
    { kind: 'traversal_climb',         label: 'Climb / Jump Link',  icon: 'navigation', tone: 'ab-green', mask: '0x00', size: [64, 64, 128],  mat: 'ai/traversal_link' },
    { kind: 'traversal_flight',        label: '3D Flight Zone',     icon: 'wind',       tone: 'ab-blue', mask: '0x4000', size: [512, 512, 320], mat: 'ai/flight_volume' },
    { kind: 'fog_bounds',              label: 'Fog & Bounds',       icon: 'cloud-fog',  tone: 'ab-teal', mask: '0x00', size: [1536, 1536, 512], mat: 'environments/height_fog_volume' },
    { kind: 'light_point',             label: 'Scene Light',        icon: 'sun',        tone: 'ab-gold', mask: '0x00', size: [48, 48, 48],    mat: 'lights/uac_warm_spot' }
  ];

  var SCULPT_TOOLS = [
    { op: 'raise',       label: 'Raise',             icon: 'arrow-up',    tone: 'ab-module' },
    { op: 'lower',       label: 'Lower',             icon: 'arrow-down',  tone: 'ab-blue' },
    { op: 'flatten',     label: 'Flatten',           icon: 'minus',       tone: 'ab-teal' },
    { op: 'smooth',      label: 'Smooth',            icon: 'sparkles',    tone: 'ab-violet' },
    { op: 'ramp_grade',  label: 'Walkable Ramp Grade', icon: 'spline',    tone: 'ab-green' },
    { op: 'noise_crags', label: 'Hell Crags Noise',  icon: 'mountain',    tone: 'ab-rust' },
    { op: 'paint_layer', label: 'Paint Layer: Rock / Ash / Tech / Lava', icon: 'swatch-book', tone: 'ab-gold' }
  ];

  var PAINT_LAYERS = [
    { id: 0, label: '0: Basalt Rock' },
    { id: 1, label: '1: Hell Ash & Dirt' },
    { id: 2, label: '2: UAC Tech Grating' },
    { id: 3, label: '3: Molten Lava' }
  ];

  var MANNEQUIN_DEFS = [
    { id: 'slayer_83u', label: 'Slayer 83u Eye (56x56x92u)' },
    { id: 'monster48',  label: 'Imp (monster48)' },
    { id: 'monster96',  label: 'Mancubus (monster96)' },
    { id: 'monster128', label: 'Baron (monster128)' }
  ];

  var STAGE_DEFS = [
    {
      num: 1,
      title: '1. Geometry & Scale',
      desc: 'Imports .map, .obj, .glb, or .fbx brushwork, strips helper faces, and remaps materials.',
      artifactFn: function (r) { return 'map-modules/' + r + '/_combo/_world.bmodel'; }
    },
    {
      num: 2,
      title: '2. Playable Bounds & Doorways',
      desc: 'Cuts 512x256 SnapMap connection doorways across cardinal rotations.',
      artifactFn: function (r) { return 'map-modules/' + r + '.decl'; }
    },
    {
      num: 3,
      title: '3. Collision Surfaces',
      desc: 'Builds solid walls (0x19) and shoot-through grates or railings (0x18).',
      artifactFn: function (r) { return 'map-modules/' + r + '/_combo/world.bcm'; }
    },
    {
      num: 4,
      title: '4. AI Navigation Meshes',
      desc: 'Bakes walkable navigation across all 8 demon size classes and off-mesh jump links.',
      artifactFn: function (r) { return 'map-modules/' + r + '/' + r + '.baas_player'; }
    },
    {
      num: 5,
      title: '5. Room Acoustics',
      desc: 'Generates acoustic portal zones and reverb environment data.',
      artifactFn: function (r) { return 'map-modules/' + r + '/' + r + '.sbsp'; }
    },
    {
      num: 6,
      title: '6. Lighting, Fog & Decals',
      desc: 'Bakes denoised irradiance, ambient probes, and volumetric height fog.',
      artifactFn: function (r) { return 'environments/' + r + '_env.decl'; }
    }
  ];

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

  function fmtNum(n, digits) {
    var v = Number(n || 0);
    if (!Number.isFinite(v)) return '0';
    return v.toFixed(digits == null ? 1 : digits);
  }

  function fmtVec3(arr, digits) {
    if (!Array.isArray(arr) || arr.length < 3) return '0, 0, 0';
    var d = digits == null ? 0 : digits;
    return fmtNum(arr[0], d) + ', ' + fmtNum(arr[1], d) + ', ' + fmtNum(arr[2], d);
  }

  function parseVec3(str, fallback) {
    var parts = String(str || '').split(/[\s,]+/).filter(Boolean).map(Number);
    if (parts.length >= 3 && parts.every(Number.isFinite)) {
      return [parts[0], parts[1], parts[2]];
    }
    return fallback ? fallback.slice() : [0, 0, 0];
  }

  function fmtHexMask(m) {
    if (typeof m === 'string' && /^0x[0-9a-f]+$/i.test(m.trim())) return m.trim();
    var v = (Number(m || 0) >>> 0);
    return '0x' + v.toString(16).toUpperCase().padStart(2, '0');
  }

  function snapVal(v, g) {
    var step = Math.max(1, Number(g) || 16);
    return Math.round(Number(v || 0) / step) * step;
  }

  function unitsToMetersStr(u) {
    return (Number(u || 0) / UNITS_PER_METER).toFixed(2) + 'm';
  }

  function ensureLocalStyles() {
    if (document.getElementById('wbwd-local-styles')) return;
    var st = document.createElement('style');
    st.id = 'wbwd-local-styles';
    st.textContent = [
      '.wbwd-row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }',
      '.wbwd-row-between { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }',
      '.wbwd-grid-2 { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; }',
      '.wbwd-field { display:flex; flex-direction:column; gap:3px; flex:1 1 120px; min-width:0; }',
      '.wbwd-field label { font-size:11px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.wbwd-field input, .wbwd-field select { width:100%; height:25px; min-width:0; }',
      '.wbwd-stage-row { display:flex; align-items:center; justify-content:space-between; gap:10px; padding:7px 0; border-bottom:1px solid var(--border); }',
      '.wbwd-stage-row:last-child { border-bottom:0; }',
      '.wbwd-stage-copy { display:flex; flex-direction:column; gap:2px; min-width:0; flex:1 1 auto; }',
      '.wbwd-stage-title { font-size:11.5px; font-weight:600; color:var(--text); }',
      '.wbwd-stage-actions { display:inline-flex; align-items:center; gap:5px; flex:none; }',
      '.wbwd-meter-cols { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:14px; }',
      '.wbwd-meter-col { display:flex; flex-direction:column; gap:6px; }',
      '.wbwd-ter-stage { height:196px; cursor:crosshair; user-select:none; touch-action:none; }',
      '.wbwd-man-pop { right:0; left:auto; top:26px; min-width:228px; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function toggleRowHtml(id, label, checked) {
    return '<div class="df-wb-toggle-row">' +
      '<span>' + esc(label) + '</span>' +
      '<label class="ti-toggle">' +
        '<input type="checkbox" class="ti-toggle-input" id="' + id + '"' + (checked ? ' checked' : '') + '>' +
        '<span class="ti-toggle-track"></span>' +
      '</label>' +
    '</div>';
  }

  function makeHeightGrid(cols, rows, preset) {
    var z = [];
    var splat = [];
    for (var y = 0; y < rows; y++) {
      for (var x = 0; x < cols; x++) {
        var nx = (x / Math.max(1, cols - 1)) * 2 - 1;
        var ny = (y / Math.max(1, rows - 1)) * 2 - 1;
        var h = 0;
        var sp = 0;
        if (preset === 'canyon') {
          var ridge = Math.max(0, Math.abs(nx) - 0.32) * 260;
          var wave = Math.sin(nx * 4.2) * Math.cos(ny * 3.6) * 28;
          h = Math.round(ridge + wave);
          sp = Math.abs(nx) < 0.22 ? 3 : (ridge > 90 ? 0 : 1);
        } else {
          h = Math.round(Math.sin(nx * 2.5) * Math.cos(ny * 2.5) * 18);
          sp = 0;
        }
        z.push(h);
        splat.push(sp);
      }
    }
    return { z: z, splat: splat };
  }

  function buildTemplateScene(templateId) {
    if (templateId === 'outdoor_canyon') {
      var cg = makeHeightGrid(24, 24, 'canyon');
      return {
        templateId: 'outdoor_canyon',
        items: [
          { id: 'b_canyon_bounds', category: 'brush', shape: 'hollow_room', name: 'Sky Canyon Shell', mins: [-1536, -1536, -32], maxs: [1536, 1536, 768], material: 'world/hell_sky_rock', mask: '0x19', visible: true, locked: false },
          { id: 'b_bridge_deck',   category: 'brush', shape: 'box',         name: 'UAC Catwalk Bridge', mins: [-256, -640, 128], maxs: [256, 640, 160], material: 'world/uac_catwalk_deck', mask: '0x19', visible: true, locked: false },
          { id: 'v_grate_rail',    category: 'volume', kind: 'collision_shoot_through', name: 'Bridge Railing Grate', mins: [-256, -640, 160], maxs: [-240, 640, 224], material: 'collision/grate_shoot_through', mask: '0x18', visible: true, locked: false },
          { id: 'b_door_north',    category: 'brush', shape: 'doorway_512x256', name: 'North SnapMap Doorway', mins: [-256, 1472, 0], maxs: [256, 1536, 256], material: 'world/snapmap_portal_frame', mask: '0x19', visible: true, locked: false },
          { id: 'v_jump_ledge',    category: 'volume', kind: 'traversal_climb', name: 'Canyon Ledge Jump', mins: [-96, -192, 0], maxs: [96, -64, 160], target_xyz: [0, -128, 160], material: 'ai/traversal_link', mask: '0x00', visible: true, locked: false },
          { id: 'v_flight_air',    category: 'volume', kind: 'traversal_flight', name: 'Cacodemon Airspace', mins: [-1280, -1280, 192], maxs: [1280, 1280, 640], material: 'ai/flight_volume', mask: '0x4000', visible: true, locked: false },
          { id: 'l_lava_glow',     category: 'light', kind: 'light_point', name: 'Lava Chasm Key Light', mins: [-32, -32, 220], maxs: [32, 32, 284], light_radius: 768, light_intensity: 3.4, material: 'lights/hell_lava_glow', mask: '0x00', visible: true, locked: false }
        ],
        terrains: [
          { id: 'terrain_canyon_1', name: 'Hell Canyon Heightfield (3072u)', size_u: 3072, cols: 24, rows: 24, origin: [-1536, -1536, 0], z: cg.z, splat: cg.splat, visible: true, locked: false }
        ]
      };
    }
    if (templateId === 'two_floor_facility') {
      var fg = makeHeightGrid(20, 20, 'flat');
      return {
        templateId: 'two_floor_facility',
        items: [
          { id: 'b_main_hall',     category: 'brush', shape: 'hollow_room', name: 'Two-Floor Facility Shell', mins: [-1024, -1024, 0], maxs: [1024, 1024, 512], material: 'world/uac_facility_wall', mask: '0x19', visible: true, locked: false },
          { id: 'b_mezzanine',     category: 'brush', shape: 'box',         name: 'Upper Mezzanine Slab', mins: [-1024, 128, 192], maxs: [1024, 1024, 224], material: 'world/uac_mezzanine_floor', mask: '0x19', visible: true, locked: false },
          { id: 'b_stairs_up',     category: 'brush', shape: 'stairs',      name: 'Mezzanine Stairs (16u step)', mins: [-512, -256, 0], maxs: [-256, 128, 192], step_count: 12, material: 'world/uac_stairs_tread', mask: '0x19', visible: true, locked: false },
          { id: 'v_mezz_grate',    category: 'volume', kind: 'collision_shoot_through', name: 'Mezzanine Grate Railing', mins: [-256, 128, 224], maxs: [1024, 144, 288], material: 'collision/grate_shoot_through', mask: '0x18', visible: true, locked: false },
          { id: 'b_door_east',     category: 'brush', shape: 'doorway_512x256', name: 'East Doorway 512x256', mins: [960, -256, 0], maxs: [1024, 256, 256], material: 'world/snapmap_portal_frame', mask: '0x19', visible: true, locked: false },
          { id: 'v_climb_shaft',   category: 'volume', kind: 'traversal_climb', name: 'Demon Mezzanine Vault', mins: [256, 64, 0], maxs: [384, 160, 224], target_xyz: [320, 224, 224], material: 'ai/traversal_link', mask: '0x00', visible: true, locked: false },
          { id: 'l_hall_spot',     category: 'light', kind: 'light_point', name: 'Atrium Overhead Rig', mins: [-32, -32, 416], maxs: [32, 32, 480], light_radius: 640, light_intensity: 2.8, material: 'lights/uac_cool_bay', mask: '0x00', visible: true, locked: false }
        ],
        terrains: [
          { id: 'terrain_subfloor', name: 'Subfloor Trench Patch (2048u)', size_u: 2048, cols: 20, rows: 20, origin: [-1024, -1024, -32], z: fg.z, splat: fg.splat, visible: true, locked: false }
        ]
      };
    }
    if (templateId === 'empty_grid') {
      var eg = makeHeightGrid(20, 20, 'flat');
      return {
        templateId: 'empty_grid',
        items: [
          { id: 'b_floor_pad', category: 'brush', shape: 'box', name: 'Starter Floor Pad', mins: [-512, -512, -32], maxs: [512, 512, 0], material: 'world/uac_grid_floor', mask: '0x19', visible: true, locked: false }
        ],
        terrains: [
          { id: 'terrain_grid_1', name: 'Base Heightfield (2048u)', size_u: 2048, cols: 20, rows: 20, origin: [-1024, -1024, 0], z: eg.z, splat: eg.splat, visible: true, locked: false }
        ]
      };
    }
    var ag = makeHeightGrid(20, 20, 'flat');
    return {
      templateId: 'arena_starter',
      items: [
        { id: 'b_arena_shell',   category: 'brush', shape: 'hollow_room', name: 'Foundry Arena Shell', mins: [-768, -768, 0], maxs: [768, 768, 384], material: 'world/uac_foundry_wall', mask: '0x19', visible: true, locked: false },
        { id: 'b_center_dais',   category: 'brush', shape: 'box',         name: 'Combat Center Platform', mins: [-192, -192, 0], maxs: [192, 192, 64], material: 'world/uac_platform_trim', mask: '0x19', visible: true, locked: false },
        { id: 'b_dais_stairs',   category: 'brush', shape: 'stairs',      name: 'Platform Steps (16u <=18u)', mins: [-320, -96, 0], maxs: [-192, 96, 64], step_count: 4, material: 'world/uac_stairs_tread', mask: '0x19', visible: true, locked: false },
        { id: 'b_door_east',     category: 'brush', shape: 'doorway_512x256', name: 'East Doorway 512x256', mins: [704, -256, 0], maxs: [768, 256, 256], material: 'world/snapmap_portal_frame', mask: '0x19', visible: true, locked: false },
        { id: 'b_door_west',     category: 'brush', shape: 'doorway_512x256', name: 'West Doorway 512x256', mins: [-768, -256, 0], maxs: [-704, 256, 256], material: 'world/snapmap_portal_frame', mask: '0x19', visible: true, locked: false },
        { id: 'v_cage_grate',    category: 'volume', kind: 'collision_shoot_through', name: 'Observation Grate 0x18', mins: [-192, 176, 64], maxs: [192, 192, 160], material: 'collision/grate_shoot_through', mask: '0x18', visible: true, locked: false },
        { id: 'v_mantle_link',   category: 'volume', kind: 'traversal_climb', name: 'Platform AI Climb Link', mins: [192, -48, 0], maxs: [256, 48, 64], target_xyz: [160, 0, 64], material: 'ai/traversal_link', mask: '0x00', visible: true, locked: false },
        { id: 'v_arena_fog',     category: 'volume', kind: 'fog_bounds',  name: 'Playable Bounds & Height Fog', mins: [-768, -768, 0], maxs: [768, 768, 384], material: 'environments/foundry_fog', mask: '0x00', visible: true, locked: false },
        { id: 'l_key_forge',     category: 'light', kind: 'light_point', name: 'Forge Overhead Light', mins: [-32, -32, 288], maxs: [32, 32, 352], light_radius: 512, light_intensity: 3.1, material: 'lights/uac_warm_spot', mask: '0x00', visible: true, locked: false }
      ],
      terrains: [
        { id: 'terrain_patch_1', name: 'Exterior Courtyard Patch (2048u)', size_u: 2048, cols: 20, rows: 20, origin: [-1024, -1024, 0], z: ag.z, splat: ag.splat, visible: true, locked: false }
      ]
    };
  }

  function itemVisual(it) {
    if (!it) return { icon: 'box', tone: 'ab-blue' };
    if (it.category === 'terrain') return { icon: 'mountain', tone: 'ab-module' };
    if (it.category === 'light' || it.kind === 'light_point') return { icon: 'sun', tone: 'ab-gold' };
    if (it.shape === 'doorway_512x256') return { icon: 'door-open', tone: 'ab-gold' };
    if (it.shape === 'stairs') return { icon: 'layers', tone: 'ab-module' };
    if (it.shape === 'ramp') return { icon: 'spline', tone: 'ab-green' };
    if (it.shape === 'arch') return { icon: 'shapes', tone: 'ab-violet' };
    if (it.shape === 'hollow_room') return { icon: 'box', tone: 'ab-module' };
    if (it.kind === 'collision_shoot_through') return { icon: 'crosshair', tone: 'ab-teal' };
    if (it.kind === 'collision_player_clip') return { icon: 'shield', tone: 'ab-teal' };
    if (it.kind === 'collision_solid') return { icon: 'package', tone: 'ab-rust' };
    if (it.kind === 'traversal_climb') return { icon: 'navigation', tone: 'ab-green' };
    if (it.kind === 'traversal_flight') return { icon: 'wind', tone: 'ab-blue' };
    if (it.kind === 'fog_bounds') return { icon: 'cloud-fog', tone: 'ab-teal' };
    return { icon: 'square', tone: 'ab-blue' };
  }

  function brushPlanesValve220(mins, maxs, mat) {
    var x0 = Math.round(mins[0]), y0 = Math.round(mins[1]), z0 = Math.round(mins[2]);
    var x1 = Math.round(maxs[0]), y1 = Math.round(maxs[1]), z1 = Math.round(maxs[2]);
    var m = mat || 'world/uac_foundry_wall';
    return [
      '  {',
      '    ( ' + x0 + ' ' + y0 + ' ' + z0 + ' ) ( ' + x0 + ' ' + y1 + ' ' + z0 + ' ) ( ' + x0 + ' ' + y0 + ' ' + z1 + ' ) ' + m + ' [ 0 1 0 0 ] [ 0 0 -1 0 ] 0 1 1',
      '    ( ' + x1 + ' ' + y0 + ' ' + z0 + ' ) ( ' + x1 + ' ' + y0 + ' ' + z1 + ' ) ( ' + x1 + ' ' + y1 + ' ' + z0 + ' ) ' + m + ' [ 0 1 0 0 ] [ 0 0 -1 0 ] 0 1 1',
      '    ( ' + x0 + ' ' + y0 + ' ' + z0 + ' ) ( ' + x0 + ' ' + y0 + ' ' + z1 + ' ) ( ' + x1 + ' ' + y0 + ' ' + z0 + ' ) ' + m + ' [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1',
      '    ( ' + x0 + ' ' + y1 + ' ' + z0 + ' ) ( ' + x1 + ' ' + y1 + ' ' + z0 + ' ) ( ' + x0 + ' ' + y1 + ' ' + z1 + ' ) ' + m + ' [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1',
      '    ( ' + x0 + ' ' + y0 + ' ' + z0 + ' ) ( ' + x1 + ' ' + y0 + ' ' + z0 + ' ) ( ' + x0 + ' ' + y1 + ' ' + z0 + ' ) ' + m + ' [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1',
      '    ( ' + x0 + ' ' + y0 + ' ' + z1 + ' ) ( ' + x0 + ' ' + y1 + ' ' + z1 + ' ) ( ' + x1 + ' ' + y0 + ' ' + z1 + ' ) ' + m + ' [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1',
      '  }'
    ].join('\n');
  }

  function mountWorldDocWorkbench(el, api) {
    if (!el) return;
    ensureLocalStyles();

    var initMode = 'blockout';
    if (api && (api.initialView === 'terrain' || api.initialView === 'pipeline' || api.initialView === 'blockout')) {
      initMode = api.initialView;
    }

    function parseMapBrushesFromText(mapTxt) {
      var parsed = [];
      var src = String(mapTxt || '');
      if (!src) return parsed;
      var brushBlocks = src.match(/\{\s*(?:\(\s*-?\d+[^}]*)\}/g) || [];
      for (var bi = 0; bi < brushBlocks.length; bi++) {
        var blk = brushBlocks[bi];
        var ptRe = /\(\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*\)/g;
        var m, minX = 1e9, minY = 1e9, minZ = 1e9, maxX = -1e9, maxY = -1e9, maxZ = -1e9, count = 0;
        while ((m = ptRe.exec(blk)) !== null) {
          var px = parseFloat(m[1]), py = parseFloat(m[2]), pz = parseFloat(m[3]);
          if (px < minX) minX = px; if (px > maxX) maxX = px;
          if (py < minY) minY = py; if (py > maxY) maxY = py;
          if (pz < minZ) minZ = pz; if (pz > maxZ) maxZ = pz;
          count++;
        }
        var matM = /\)\s+([a-zA-Z0-9_\/.\-]+)\s+\[/.exec(blk);
        if (count >= 3 && maxX > minX && maxY > minY && maxZ > minZ) {
          parsed.push({
            id: 'b_map_' + (bi + 1),
            category: 'brush',
            shape: 'box',
            name: 'Brush ' + (bi + 1),
            mins: [Math.round(minX), Math.round(minY), Math.round(minZ)],
            maxs: [Math.round(maxX), Math.round(maxY), Math.round(maxZ)],
            material: matM ? matM[1] : 'world/uac_grid_floor',
            mask: '0x19',
            visible: true,
            locked: false
          });
        }
      }
      return parsed;
    }

    var openRel = (api && typeof api.getOpenFile === 'function') ? String(api.getOpenFile() || '') : '';
    var isOpenRoom = /(\.map|\.world\.json|^map-modules\/)/i.test(openRel);
    var openRoomStem = isOpenRoom ? openRel.slice(openRel.lastIndexOf('/') + 1).replace(/\.(world\.json|map|decl)$/i, '') : '';
    var openMapItems = (/\.map$/i.test(openRel) && api && typeof api.getOpenContent === 'function')
      ? parseMapBrushesFromText(api.getOpenContent())
      : [];

    var state = {
      roomName: openRoomStem || '',
      rooms: [],
      templateId: 'arena_starter',
      worldMode: initMode,
      pipelineTab: 'pipeline',
      gridSnap: 16,
      nudgeSign: 1,
      navHull: 'monster48',
      mannequins: { slayer_83u: true, monster48: true, monster96: false, monster128: false },
      manMenuOpen: false,
      walkEyeActive: false,
      items: openMapItems,
      terrains: [],
      selectedId: openMapItems[0] ? openMapItems[0].id : '',
      activeTerrainId: '',
      sculptOp: 'raise',
      sculptRadius: 256,
      sculptStrength: 24,
      flattenZ: 64,
      paintLayer: 0,
      slopeOverlay: true,
      navPolysCount: openMapItems.length > 0 ? 12 : 0,
      steepCellsCount: 0,
      busy: false,
      recipe: null,
      budget: null,
      optReport: null,
      probeStart: '-120, 0, 168',
      probeEnd: '20, 0, 168',
      probeResult: null,
      idSeq: 20,
      lastStatus: 'Ready to block out 3D brushwork, sculpt heightfields, and cook 6-stage SnapMap rooms.'
    };

    function activeTerrain() {
      for (var i = 0; i < state.terrains.length; i++) {
        if (state.terrains[i].id === state.activeTerrainId) return state.terrains[i];
      }
      return state.terrains[0] || null;
    }

    function computeSteepCells(ter) {
      if (!ter || !Array.isArray(ter.z)) return { steep: 0, flags: [] };
      var cellU = (ter.size_u || 2048) / Math.max(1, (ter.cols || 20) - 1);
      var flags = [];
      var steep = 0;
      for (var y = 0; y < ter.rows; y++) {
        for (var x = 0; x < ter.cols; x++) {
          var idx = y * ter.cols + x;
          var hC = ter.z[idx] || 0;
          var hR = ter.z[y * ter.cols + Math.min(ter.cols - 1, x + 1)] || hC;
          var hU = ter.z[Math.min(ter.rows - 1, y + 1) * ter.cols + x] || hC;
          var gx = (hR - hC) / cellU;
          var gy = (hU - hC) / cellU;
          var deg = Math.atan(Math.sqrt(gx * gx + gy * gy)) * (180 / Math.PI);
          var bad = deg > WALKABLE_MAX_DEG;
          if (bad) steep++;
          flags.push(bad);
        }
      }
      return { steep: steep, flags: flags };
    }

    function generateValve220Map() {
      var lines = [
        '// Doomforge Phase 7 Valve-220 Room Source (.studio/sources/rooms/' + state.roomName + '.map)',
        '// Physical scale: 1m = 52.4934u | Slayer Eye = 83u | Max Step = 18u | SnapMap Doorway = 512x256u',
        '{',
        '  "classname" "worldspawn"',
        '  "room_name" "' + state.roomName + '"',
        '  "mapversion" "220"',
        '  "grid_snap" "' + state.gridSnap + '"'
      ];
      var entities = [];
      for (var i = 0; i < state.items.length; i++) {
        var it = state.items[i];
        if (it.visible === false) continue;
        if (it.category === 'brush' || (it.category === 'volume' && it.kind.indexOf('collision_') === 0)) {
          lines.push('  // ' + it.name + ' (' + (it.shape || it.kind) + ', mask ' + (it.mask || '0x19') + ')');
          lines.push(brushPlanesValve220(it.mins, it.maxs, it.material));
          if (it.shape === 'doorway_512x256') {
            var cx = Math.round((it.mins[0] + it.maxs[0]) * 0.5);
            var cy = Math.round((it.mins[1] + it.maxs[1]) * 0.5);
            entities.push([
              '{',
              '  "classname" "info_snapmap_portal"',
              '  "targetname" "' + it.id + '"',
              '  "origin" "' + cx + ' ' + cy + ' ' + Math.round(it.mins[2]) + '"',
              '  "portal_size" "512 256"',
              '}'
            ].join('\n'));
          }
        } else if (it.kind === 'traversal_climb' || it.kind === 'traversal_flight' || it.kind === 'fog_bounds') {
          var ox = Math.round((it.mins[0] + it.maxs[0]) * 0.5);
          var oy = Math.round((it.mins[1] + it.maxs[1]) * 0.5);
          var oz = Math.round(it.mins[2]);
          var tgt = it.target_xyz || [ox, oy, Math.round(it.maxs[2])];
          entities.push([
            '{',
            '  "classname" "df_' + it.kind + '"',
            '  "targetname" "' + it.id + '"',
            '  "origin" "' + ox + ' ' + oy + ' ' + oz + '"',
            '  "mins" "' + Math.round(it.mins[0]) + ' ' + Math.round(it.mins[1]) + ' ' + Math.round(it.mins[2]) + '"',
            '  "maxs" "' + Math.round(it.maxs[0]) + ' ' + Math.round(it.maxs[1]) + ' ' + Math.round(it.maxs[2]) + '"',
            '  "target_xyz" "' + Math.round(tgt[0]) + ' ' + Math.round(tgt[1]) + ' ' + Math.round(tgt[2]) + '"',
            '}'
          ].join('\n'));
        } else if (it.category === 'light' || it.kind === 'light_point') {
          var lx = Math.round((it.mins[0] + it.maxs[0]) * 0.5);
          var ly = Math.round((it.mins[1] + it.maxs[1]) * 0.5);
          var lz = Math.round((it.mins[2] + it.maxs[2]) * 0.5);
          entities.push([
            '{',
            '  "classname" "light"',
            '  "targetname" "' + it.id + '"',
            '  "origin" "' + lx + ' ' + ly + ' ' + lz + '"',
            '  "light" "' + Math.round(it.light_radius || 512) + '"',
            '  "_intensity" "' + fmtNum(it.light_intensity || 3.0, 2) + '"',
            '}'
          ].join('\n'));
        }
      }
      for (var ti = 0; ti < state.terrains.length; ti++) {
        var ter = state.terrains[ti];
        lines.push('  // Terrain Heightfield Patch: ' + ter.name + ' (' + ter.cols + 'x' + ter.rows + ', ' + ter.size_u + 'u)');
        lines.push(brushPlanesValve220([ter.origin[0], ter.origin[1], -32], [ter.origin[0] + ter.size_u, ter.origin[1] + ter.size_u, 0], 'world/terrain_splat_base'));
      }
      lines.push('}');
      if (entities.length) lines.push(entities.join('\n'));
      return lines.join('\n') + '\n';
    }

    function buildViewportPreviewPayload() {
      var scaleRefs = [];
      Object.keys(state.mannequins).forEach(function (k) {
        if (state.mannequins[k]) scaleRefs.push(k);
      });
      return {
        ok: true,
        roomName: state.roomName,
        gridSnap: state.gridSnap,
        navHull: state.navHull,
        walkEye83u: state.walkEyeActive,
        slopeOverlay: state.slopeOverlay,
        scale_refs: scaleRefs,
        brushes: state.items.filter(function (x) { return x.category === 'brush' && x.visible !== false; }),
        volumes: state.items.filter(function (x) { return x.category !== 'brush' && x.visible !== false; }),
        terrains: state.terrains.filter(function (t) { return t.visible !== false; }),
        nav_polys_count: state.navPolysCount
      };
    }

    function syncViewportScene(toolOverride, toolOpts) {
      var vp = window.DoomforgeViewport;
      var payload = buildViewportPreviewPayload();
      if (vp) {
        if (typeof vp.setWorldScene === 'function') vp.setWorldScene(payload);
        if (toolOverride && typeof vp.setWorldTool === 'function') {
          vp.setWorldTool(toolOverride, toolOpts || payload);
        } else if (typeof vp.requestFrame === 'function') {
          vp.requestFrame();
        }
      } else if (api && api.requestViewportRefresh) {
        api.requestViewportRefresh();
      }
    }

    function postWorldOp(opObj) {
      if (api && api.post) {
        api.post({
          cmd: 'worldeditMutate',
          roomName: state.roomName,
          op: opObj,
          navHull: state.navHull
        });
      }
      syncViewportScene('blockout', { grid: state.gridSnap, selectedId: state.selectedId });
    }

    if (api && api.onHostMessage) {
      api.onHostMessage(function (msg) {
        if (!msg || !msg.kind) return;
        if (msg.kind === 'worldeditScene' && msg.ok) {
          if (msg.doc && Array.isArray(msg.doc.brushes) && msg.doc.brushes.length > 0) {
            state.items = msg.doc.brushes.concat(msg.doc.volumes || []);
            if (Array.isArray(msg.doc.terrains) && msg.doc.terrains.length > 0) {
              state.terrains = msg.doc.terrains;
            }
          }
          if (msg.preview && typeof msg.preview.walkable_nav_polys === 'number') {
            state.navPolysCount = msg.preview.walkable_nav_polys;
          }
          render();
        } else if (msg.kind === 'worldeditExportResult') {
          state.busy = false;
          if (msg.ok && msg.report) {
            state.lastStatus = 'Exported ' + (msg.report.map_source_path || (state.roomName + '.map')) +
              ' and cooked 6-stage SnapMap module (' + (msg.report.walkable_nav_polys || state.navPolysCount) + ' nav polys).';
            if (api.toast) api.toast('Exported room module ' + state.roomName, 'ok');
          }
          render();
        }
      });
    }

    function unwrap(resp) {
      if (!resp) return null;
      if (resp.data && resp.data.ok !== undefined) return resp.data;
      return resp;
    }

    function isOk(resp) {
      if (!resp || !resp.ok) return false;
      if (resp.data && resp.data.ok === false) return false;
      return true;
    }

    function callWb(action, params, doneMsg) {
      if (!api || !api.callWorkbench) return Promise.resolve(null);
      if (!api.getModDir || !api.getModDir()) {
        if (api.toast) api.toast('Open a mod workspace first.', 'warn');
        return Promise.resolve(null);
      }
      state.busy = true;
      state.lastStatus = 'Running ' + action + '...';
      render();
      var payload = Object.assign({ room_name: state.roomName }, params || {});
      return api.callWorkbench('world', action, payload).then(function (resp) {
        state.busy = false;
        var data = unwrap(resp);
        if (isOk(resp)) {
          state.lastStatus = doneMsg || 'Room updated.';
          if (doneMsg && api.toast) api.toast(doneMsg, 'ok');
          if (api.requestViewportRefresh) api.requestViewportRefresh();
          return refreshRoomState().then(function () { return data; });
        }
        var errText = (data && data.error) || (resp && resp.error) || (action + ' failed');
        state.lastStatus = errText;
        if (api.toast) api.toast(errText, 'err');
        render();
        return null;
      }).catch(function (err) {
        state.busy = false;
        state.lastStatus = String(err);
        render();
        return null;
      });
    }

    function refreshRoomState() {
      if (state.roomName && api && api.post) {
        api.post({ cmd: 'worldeditLoad', roomName: state.roomName });
      }
      if (!api || !api.callWorkbench || !api.getModDir || !api.getModDir()) {
        syncViewportScene();
        render();
        return Promise.resolve();
      }
      return api.callWorkbench('world', 'list_rooms', {}).then(function (lresp) {
        var ld = unwrap(lresp);
        if (ld && Array.isArray(ld.rooms)) {
          state.rooms = ld.rooms;
          if (!state.roomName && state.rooms.length > 0) {
            state.roomName = state.rooms[0].room_name;
          }
        }
        if (!state.roomName) {
          syncViewportScene();
          render();
          return null;
        }
        return api.callWorkbench('world', 'inspect_room', { room_name: state.roomName });
      }).then(function (iresp) {
        var id = unwrap(iresp);
        if (id) {
          if (id.recipe) state.recipe = id.recipe;
          if (id.budget) state.budget = id.budget;
        }
        syncViewportScene();
        render();
      }).catch(function () {
        syncViewportScene();
        render();
      });
    }

    function findSelectedItem() {
      for (var i = 0; i < state.items.length; i++) {
        if (state.items[i].id === state.selectedId) return state.items[i];
      }
      for (var t = 0; t < state.terrains.length; t++) {
        if (state.terrains[t].id === state.selectedId) return state.terrains[t];
      }
      return state.items[0] || null;
    }

    function renderBlockoutMode() {
      var brushCells = GEOM_BRUSH_TOOLS.map(function (b) {
        return '<button type="button" class="p7-tool-cell" data-add-brush="' + esc(b.shape) + '" title="Add ' + esc(b.label) + ' snapped to ' + state.gridSnap + 'u grid">' +
          iconUse(b.icon, b.tone) + '<span>' + esc(b.label) + '</span></button>';
      }).join('');

      var volCells = VOLUME_TOOLS.map(function (v) {
        return '<button type="button" class="p7-tool-cell" data-add-vol="' + esc(v.kind) + '" title="Add ' + esc(v.label) + ' (' + esc(v.mask) + ')">' +
          iconUse(v.icon, v.tone) + '<span>' + esc(v.label) + '</span></button>';
      }).join('');

      var activeManCount = 0;
      var manItemsHtml = MANNEQUIN_DEFS.map(function (m) {
        var on = !!state.mannequins[m.id];
        if (on) activeManCount++;
        return '<button type="button" role="menuitemcheckbox" aria-checked="' + (on ? 'true' : 'false') + '" data-man-toggle="' + esc(m.id) + '">' +
          iconUse(on ? 'check' : 'user') + '<span>' + esc(m.label) + '</span></button>';
      }).join('');

      var allOutliner = state.items.concat(state.terrains.map(function (t) {
        return {
          id: t.id,
          category: 'terrain',
          name: t.name,
          mins: [t.origin[0], t.origin[1], 0],
          maxs: [t.origin[0] + t.size_u, t.origin[1] + t.size_u, 128],
          visible: t.visible !== false,
          locked: !!t.locked,
          _terrainRef: t
        };
      }));

      var outlinerHtml = allOutliner.map(function (it) {
        var vis = itemVisual(it);
        var sel = (it.id === state.selectedId);
        var dims = [
          Math.abs((it.maxs[0] || 0) - (it.mins[0] || 0)),
          Math.abs((it.maxs[1] || 0) - (it.mins[1] || 0)),
          Math.abs((it.maxs[2] || 0) - (it.mins[2] || 0))
        ];
        var meta = Math.round(dims[0]) + 'x' + Math.round(dims[1]) + 'x' + Math.round(dims[2]) + 'u';
        if (it.mask && it.mask !== '0x00' && it.category === 'volume') meta = it.mask + '  ' + meta;
        return '<div class="p7-outliner-row' + (sel ? ' selected' : '') + (it.visible === false ? ' is-hidden' : '') + '" data-sel-item="' + esc(it.id) + '">' +
          iconUse(vis.icon, vis.tone) +
          '<span class="p7-outliner-name">' + esc(it.name) + '</span>' +
          '<span class="p7-outliner-meta">' + esc(meta) + '</span>' +
          '<button type="button" class="p7-mini-btn' + (it.visible !== false ? ' on' : '') + '" data-vis-item="' + esc(it.id) + '" title="Toggle visibility">' +
            iconUse(it.visible !== false ? 'eye' : 'eye-off') + '</button>' +
          '<button type="button" class="p7-mini-btn' + (it.locked ? ' on' : '') + '" data-lock-item="' + esc(it.id) + '" title="Toggle lock">' +
            iconUse(it.locked ? 'lock' : 'unlock') + '</button>' +
        '</div>';
      }).join('');

      var sel = findSelectedItem();
      var inspectorHtml = '';
      if (sel && sel.mins && sel.maxs) {
        var dx = Math.abs(sel.maxs[0] - sel.mins[0]);
        var dy = Math.abs(sel.maxs[1] - sel.mins[1]);
        var dz = Math.abs(sel.maxs[2] - sel.mins[2]);
        var stepStr = (state.nudgeSign > 0 ? '+' : '-') + state.gridSnap + 'u';
        var disAttr = sel.locked ? ' disabled' : '';

        var extraRow = '';
        if (sel.kind === 'traversal_climb' || sel.kind === 'traversal_jump') {
          var txyz = sel.target_xyz || [sel.maxs[0], sel.maxs[1], sel.maxs[2]];
          extraRow =
            '<div class="p7-pg-row">' +
              '<div class="p7-pg-lbl">Traversal Target</div>' +
              '<div class="p7-pg-ctl">' +
                '<input type="text" class="mono" id="wbwd-insp-target" value="' + esc(fmtVec3(txyz, 0)) + '"' + disAttr + '>' +
                '<span class="p7-unit">' + esc(unitsToMetersStr(Math.abs(txyz[2] - sel.mins[2]))) + ' dZ</span>' +
              '</div>' +
            '</div>';
        } else if (sel.category === 'light' || sel.kind === 'light_point') {
          extraRow =
            '<div class="p7-pg-row">' +
              '<div class="p7-pg-lbl">Light Radius / HDR</div>' +
              '<div class="p7-pg-ctl">' +
                '<input type="number" class="mono" id="wbwd-insp-lrad" value="' + Math.round(sel.light_radius || 512) + '" step="32"' + disAttr + '>' +
                '<input type="number" class="mono" id="wbwd-insp-lint" value="' + fmtNum(sel.light_intensity || 3.0, 1) + '" step="0.2"' + disAttr + '>' +
                '<span class="p7-unit">u / x</span>' +
              '</div>' +
            '</div>';
        }

        inspectorHtml = [
          '<div class="p7-cat-head">',
          '  ' + iconUse('move', 'ab-module') + '<span>6-Face Push-Pull &amp; Brush Inspector</span>',
          '  <span class="p7-cat-meta">' + (sel.locked ? 'Locked' : ('Step ' + stepStr)) + '</span>',
          '</div>',
          '<div class="p7-nudge-bar">',
          '  <button type="button" class="btn st-btn small" id="wbwd-nudge-dir" title="Switch Push (expand) vs Pull (shrink)">' + (state.nudgeSign > 0 ? 'Push (+' + state.gridSnap + 'u)' : 'Pull (-' + state.gridSnap + 'u)') + '</button>',
          '  <button type="button" class="p7-nudge-btn" data-face="-x"' + disAttr + '>-X</button>',
          '  <button type="button" class="p7-nudge-btn" data-face="+x"' + disAttr + '>+X</button>',
          '  <button type="button" class="p7-nudge-btn" data-face="-y"' + disAttr + '>-Y</button>',
          '  <button type="button" class="p7-nudge-btn" data-face="+y"' + disAttr + '>+Y</button>',
          '  <button type="button" class="p7-nudge-btn" data-face="-z"' + disAttr + '>-Z</button>',
          '  <button type="button" class="p7-nudge-btn" data-face="+z"' + disAttr + '>+Z</button>',
          '  <span class="spacer"></span>',
          '  <button type="button" class="p7-mini-btn" id="wbwd-dup-item" title="Duplicate selected"' + disAttr + '>' + iconUse('copy') + '</button>',
          '  <button type="button" class="p7-mini-btn" id="wbwd-del-item" title="Delete selected"' + disAttr + '>' + iconUse('trash-2') + '</button>',
          '</div>',
          '<div class="p7-pg">',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Name</div>',
          '    <div class="p7-pg-ctl"><input type="text" id="wbwd-insp-name" value="' + esc(sel.name) + '"' + disAttr + '></div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Dimensions (1m=52.5u)</div>',
          '    <div class="p7-pg-ctl"><span class="p7-unit">' +
                 Math.round(dx) + ' x ' + Math.round(dy) + ' x ' + Math.round(dz) + ' u  (' +
                 unitsToMetersStr(dx) + ' x ' + unitsToMetersStr(dy) + ' x ' + unitsToMetersStr(dz) + ')</span></div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Mins (X, Y, Z)</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" class="mono" id="wbwd-insp-mins" value="' + esc(fmtVec3(sel.mins, 0)) + '"' + disAttr + '>',
          '      <span class="p7-unit">' + esc(unitsToMetersStr(sel.mins[2])) + ' Z</span>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Maxs (X, Y, Z)</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" class="mono" id="wbwd-insp-maxs" value="' + esc(fmtVec3(sel.maxs, 0)) + '"' + disAttr + '>',
          '      <span class="p7-unit">' + esc(unitsToMetersStr(sel.maxs[2])) + ' Z</span>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Material</div>',
          '    <div class="p7-pg-ctl">',
          '      <input type="text" class="mono" id="wbwd-insp-mat" list="wbwd-mat-list" value="' + esc(sel.material || 'world/uac_foundry_wall') + '"' + disAttr + '>',
          '      <datalist id="wbwd-mat-list">',
          '        <option value="world/uac_foundry_wall"></option>',
          '        <option value="world/uac_concrete_trim"></option>',
          '        <option value="world/uac_stairs_tread"></option>',
          '        <option value="world/hell_basalt_pillar"></option>',
          '        <option value="world/snapmap_portal_frame"></option>',
          '        <option value="collision/grate_shoot_through"></option>',
          '      </datalist>',
          '    </div>',
          '  </div>',
          '  <div class="p7-pg-row">',
          '    <div class="p7-pg-lbl">Collision Mask</div>',
          '    <div class="p7-pg-ctl">',
          '      <select id="wbwd-insp-mask"' + disAttr + '>' +
                   [
                     ['0x19', '0x19 Solid World & AI'],
                     ['0x18', '0x18 Shoot-Through Grate / Rail'],
                     ['0x10', '0x10 Player / Demon Clip'],
                     ['0x01', '0x01 Bullet Stopper Only'],
                     ['0x4000', '0x4000 3D Flight Volume'],
                     ['0x00', '0x00 Non-Solid Trigger / Light']
                   ].map(function ( opt) {
                     return '<option value="' + opt[0] + '"' + ((sel.mask || '0x19') === opt[0] ? ' selected' : '') + '>' + esc(opt[1]) + '</option>';
                   }).join('') +
          '      </select>',
          '    </div>',
          '  </div>',
          extraRow,
          '</div>'
        ].join('\n');
      }

      return [
        /* Grid & DOOM Scale Reference Bar */
        '<div class="p7-subbar">',
        '  <label>Snap<select id="wbwd-grid-sel" class="mono">' +
             [8, 16, 32, 64, 128].map(function (g) {
               return '<option value="' + g + '"' + (state.gridSnap === g ? ' selected' : '') + '>' + g + 'u</option>';
             }).join('') +
        '  </select></label>',
        '  <div class="df-menu-anchor">',
        '    <button type="button" class="btn st-btn small" id="wbwd-man-btn" aria-haspopup="menu" aria-expanded="' + (state.manMenuOpen ? 'true' : 'false') + '">Mannequins (' + activeManCount + ')</button>',
        '    <div class="menu-popup df-menu-popup wbwd-man-pop" id="wbwd-man-menu" role="menu"' + (state.manMenuOpen ? '' : ' hidden') + '>' + manItemsHtml + '</div>',
        '  </div>',
        '  <button type="button" class="btn st-btn small' + (state.walkEyeActive ? ' active' : '') + '" id="wbwd-walk-cam" aria-pressed="' + (state.walkEyeActive ? 'true' : 'false') + '" title="Preview camera at DOOM Slayer 83u eye height">Walk 83u Eye</button>',
        '  <span class="spacer"></span>',
        '  <select id="wbwd-nav-hull" class="mono" style="max-width:96px;" title="AAS2 Demon Navigation Hull">' +
             [
               ['monster48', 'monster48'],
               ['monster96', 'monster96'],
               ['monster128', 'monster128'],
               ['botplayer', 'botplayer']
             ].map(function (h) {
               return '<option value="' + h[0] + '"' + (state.navHull === h[0] ? ' selected' : '') + '>' + esc(h[1]) + '</option>';
             }).join('') +
        '  </select>',
        '  <button type="button" class="btn st-btn small" id="wbwd-gen-nav" title="Bake live 3D AAS2 walkable navmesh &amp; parabolic climb arcs">Generate 3D Navmesh</button>',
        '</div>',

        /* Categorized Creation Bar: Geometry Brushes & Functional Volumes */
        '<div class="p7-cat-head">' + iconUse('box', 'ab-module') + '<span>Geometry Brushes</span><span class="p7-cat-meta">Snapped to ' + state.gridSnap + 'u</span></div>',
        '<div class="p7-tool-grid">' + brushCells + '</div>',

        '<div class="p7-cat-head">' + iconUse('shield', 'ab-teal') + '<span>Functional Volumes &amp; Lights</span><span class="p7-cat-meta">Collision, AI &amp; Lighting</span></div>',
        '<div class="p7-tool-grid">' + volCells + '</div>',

        /* Scene Outliner */
        '<div class="p7-cat-head">' + iconUse('list', 'ab-blue') + '<span>Scene Outliner</span><span class="p7-cat-meta">' + allOutliner.length + ' items | ' + state.navPolysCount + ' nav polys</span></div>',
        '<div class="p7-outliner">' + outlinerHtml + '</div>',

        inspectorHtml
      ].join('\n');
    }

    function renderTerrainSvg(ter) {
      if (!ter) return '<div class="list-empty">Click + Add Terrain Patch to create a 3D heightfield.</div>';
      var slopeInfo = computeSteepCells(ter);
      state.steepCellsCount = slopeInfo.steep;
      var vw = 440, vh = 196;
      var padX = 0, padY = 0;
      var gw = vw - padX * 2;
      var gh = vh - padY * 2;
      var cw = gw / ter.cols;
      var ch = gh / ter.rows;

      var parts = [];
      for (var y = 0; y < ter.rows; y++) {
        for (var x = 0; x < ter.cols; x++) {
          var idx = y * ter.cols + x;
          var h = ter.z[idx] || 0;
          var sp = ter.splat[idx] || 0;
          var steep = state.slopeOverlay && slopeInfo.flags[idx];
          var fill = 'var(--panel2)';
          if (steep) {
            fill = 'var(--dangerBg)';
          } else if (sp === 3) {
            fill = 'color-mix(in srgb, var(--asset-rust) 34%, var(--field))';
          } else if (sp === 2) {
            fill = 'color-mix(in srgb, var(--asset-blue) 26%, var(--field))';
          } else if (sp === 1) {
            fill = 'color-mix(in srgb, var(--asset-gold) 22%, var(--field))';
          } else {
            var norm = Math.max(0, Math.min(1, (h + 64) / 320));
            var pct = Math.round(10 + norm * 42);
            fill = 'color-mix(in srgb, var(--asset-module) ' + pct + '%, var(--field))';
          }
          var stroke = steep ? 'var(--dangerText)' : 'color-mix(in srgb, var(--border2) 50%, transparent)';
          parts.push('<rect x="' + (padX + x * cw).toFixed(1) + '" y="' + (padY + y * ch).toFixed(1) +
            '" width="' + (cw + 0.3).toFixed(1) + '" height="' + (ch + 0.3).toFixed(1) +
            '" fill="' + fill + '" stroke="' + stroke + '" stroke-width="' + (steep ? '1' : '0.45') + '" />');
        }
      }
      var radRatio = Math.min(0.45, (state.sculptRadius / Math.max(512, ter.size_u)));
      var rPx = Math.max(10, radRatio * gw);
      parts.push('<circle id="wbwd-ter-cursor" cx="' + (vw * 0.5).toFixed(1) + '" cy="' + (vh * 0.5).toFixed(1) +
        '" r="' + rPx.toFixed(1) + '" fill="none" stroke="var(--accent)" stroke-width="1.4" stroke-dasharray="4 3" pointer-events="none" />');
      parts.push('<text x="' + (padX + 4) + '" y="' + (vh - 14) + '" fill="var(--text)" font-size="10" font-family="Consolas, monospace" pointer-events="none">' +
        esc(ter.name) + ' | ' + (state.slopeOverlay ? (slopeInfo.steep + ' steep (>46 deg) cells') : 'Walkability overlay off') + '</text>');

      return '<svg class="p7-vis-svg" id="wbwd-terrain-svg" viewBox="0 0 ' + vw + ' ' + vh + '" preserveAspectRatio="none">' +
        parts.join('') + '</svg>';
    }

    function renderTerrainMode() {
      var ter = activeTerrain();
      var patchOpts = state.terrains.map(function (t) {
        return '<option value="' + esc(t.id) + '"' + (ter && t.id === ter.id ? ' selected' : '') + '>' + esc(t.name) + '</option>';
      }).join('');

      var sculptCells = SCULPT_TOOLS.map(function (t) {
        var on = (state.sculptOp === t.op);
        return '<button type="button" class="p7-tool-cell' + (on ? ' active' : '') + '" data-sculpt-op="' + esc(t.op) + '">' +
          iconUse(t.icon, t.tone) + '<span>' + esc(t.label) + '</span></button>';
      }).join('');

      return [
        '<div class="p7-subbar">',
        '  <select id="wbwd-ter-patch-sel">' + (patchOpts || '<option value="">No patch</option>') + '</select>',
        '  <label>Size<select id="wbwd-ter-size" class="mono">',
        '    <option value="1024">1024u (19.5m)</option>',
        '    <option value="2048" selected>2048u (39.0m)</option>',
        '    <option value="4096">4096u (78.0m)</option>',
        '    <option value="8192">8192u (156m)</option>',
        '  </select></label>',
        '  <button type="button" class="btn st-btn small" id="wbwd-add-terrain">+ Add Terrain Patch</button>',
        '</div>',

        '<div class="p7-cat-head">' + iconUse('mountain', 'ab-module') + '<span>Sculpt &amp; Splat Paint Brushes</span><span class="p7-cat-meta">Drag on heightfield or 3D viewport</span></div>',
        '<div class="p7-tool-grid cols-2">' + sculptCells + '</div>',

        '<div class="p7-stage wbwd-ter-stage" id="wbwd-ter-stage-wrap">' + renderTerrainSvg(ter) + '</div>',

        '<div class="p7-pg">',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Brush Radius</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="range" id="wbwd-sc-rad" min="64" max="1024" step="16" value="' + state.sculptRadius + '">',
        '      <span class="p7-unit" id="wbwd-sc-rad-lbl">' + state.sculptRadius + 'u (' + unitsToMetersStr(state.sculptRadius) + ')</span>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Brush Strength</div>',
        '    <div class="p7-pg-ctl">',
        '      <input type="range" id="wbwd-sc-str" min="4" max="96" step="2" value="' + state.sculptStrength + '">',
        '      <span class="p7-unit" id="wbwd-sc-str-lbl">' + state.sculptStrength + 'u</span>',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Paint Layer / Target Z</div>',
        '    <div class="p7-pg-ctl">',
        '      <select id="wbwd-paint-layer">' +
                 PAINT_LAYERS.map(function (pl) {
                   return '<option value="' + pl.id + '"' + (state.paintLayer === pl.id ? ' selected' : '') + '>' + esc(pl.label) + '</option>';
                 }).join('') +
        '      </select>',
        '      <input type="number" class="mono" id="wbwd-flat-z" value="' + state.flattenZ + '" step="16" style="max-width:68px;" title="Flatten target elevation (u)">',
        '    </div>',
        '  </div>',
        '  <div class="p7-pg-row">',
        '    <div class="p7-pg-lbl">Slope &gt; 46 deg Walkability Overlay</div>',
        '    <div class="p7-pg-ctl">',
        '      <label class="ti-toggle" style="margin-left:auto;">',
        '        <input type="checkbox" class="ti-toggle-input" id="wbwd-slope-overlay"' + (state.slopeOverlay ? ' checked' : '') + '>',
        '        <span class="ti-toggle-track"></span>',
        '      </label>',
        '    </div>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderPipelineStages(rec) {
      var completed = (rec && Array.isArray(rec.stages_completed)) ? rec.stages_completed : [false, false, false, false, false, false];
      var geom = (rec && rec.geometry) || {};
      var stagesHtml = STAGE_DEFS.map(function (sd, idx) {
        var isDone = !!completed[idx];
        var art = sd.artifactFn(state.roomName);
        return '<div class="wbwd-stage-row">' +
          '<div class="wbwd-stage-copy">' +
            '<div class="wbwd-stage-title">' + esc(sd.title) + '</div>' +
            '<div class="st-note">' + esc(sd.desc) + '</div>' +
            '<button type="button" class="st-link mono" style="font-size:10.5px;" data-file="' + esc(art) + '">' + esc(art) + '</button>' +
          '</div>' +
          '<div class="wbwd-stage-actions">' +
            '<span class="st-note">' + (isDone ? 'Cooked' : 'Pending') + '</span>' +
            '<button type="button" class="btn st-btn small wbwd-run-stage" data-stage="' + sd.num + '"' + (state.busy ? ' disabled' : '') + '>Run</button>' +
            '<button type="button" class="btn st-btn small wbwd-clear-stage" data-stage="' + sd.num + '"' + (state.busy ? ' disabled' : '') + '>Reset</button>' +
          '</div>' +
        '</div>';
      }).join('');

      return [
        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Room Geometry Source</h3>',
        '    <div class="st-section-actions">',
        '      <button type="button" class="btn st-btn small" id="wbwd-save-geom">Save Source</button>',
        '      <button type="button" class="btn st-btn small" id="wbwd-cook-all"' + (state.busy ? ' disabled' : '') + '>Cook All 6 Stages</button>',
        '    </div>',
        '  </div>',
        '  <div class="wbwd-row">',
        '    <div class="wbwd-field" style="flex:2 1 200px;">',
        '      <label for="wbwd-src-path">Source Map or Mesh (.map, .obj, .glb, .fbx)</label>',
        '      <input id="wbwd-src-path" class="mono" type="text" value="' + esc(geom.source_path || ('.studio/sources/rooms/' + state.roomName + '.map')) + '">',
        '    </div>',
        '    <div class="wbwd-field" style="flex:0 0 152px;">',
        '      <label for="wbwd-src-units">Measurement Units</label>',
        '      <select id="wbwd-src-units">' +
        '        <option value="doom_units"' + ((geom.source_units || 'doom_units') === 'doom_units' ? ' selected' : '') + '>DOOM Units (1.0x)</option>' +
        '        <option value="meters"' + (geom.source_units === 'meters' ? ' selected' : '') + '>Meters (52.49x)</option>' +
        '      </select>',
        '    </div>',
        '  </div>',
        toggleRowHtml('wbwd-strip-caulk', 'Strip caulk and nodraw helper faces', geom.strip_caulk_nodraw !== false),
        toggleRowHtml('wbwd-strip-fire', 'Convert legacy 2D fire cards to native particle anchors', geom.strip_legacy_fire_cards !== false),
        toggleRowHtml('wbwd-sky-cap', 'Add sky ceiling cap on open-air outdoor arenas', !!geom.build_open_roof_sky_cap),
        '</div>',
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">6-Stage Room Compiler</h3></div>',
        stagesHtml,
        '</div>'
      ].join('\n');
    }

    function renderPortalsCollision(rec) {
      var ps = (rec && rec.portals_stage) || {};
      var portals = Array.isArray(ps.portals) ? ps.portals : [];
      var prows = portals.map(function (p, idx) {
        return '<tr>' +
          '<td class="mono">' + esc(p.id || ('portal_' + idx)) + '</td>' +
          '<td class="mono">' + Number(p.yaw_deg || 0) + ' deg</td>' +
          '<td class="mono">' + esc(fmtVec3(p.center_xyz, 1)) + '</td>' +
          '<td><button type="button" class="btn st-btn small danger wbwd-del-portal" data-idx="' + idx + '">Remove</button></td>' +
          '</tr>';
      }).join('');

      var rules = (rec && Array.isArray(rec.surface_rules)) ? rec.surface_rules : [];
      var rrows = rules.map(function (r, idx) {
        return '<tr>' +
          '<td>' + esc(r.match_kind || 'material') + '</td>' +
          '<td class="mono">' + esc(r.pattern) + '</td>' +
          '<td>' + esc(r.preset) + ' (' + fmtHexMask(r.contents_mask) + ')</td>' +
          '<td><button type="button" class="btn st-btn small danger wbwd-del-rule" data-idx="' + idx + '">Remove</button></td>' +
          '</tr>';
      }).join('');

      var pr = state.probeResult;
      var probeHtml = pr ? ('<div class="st-note mono" style="padding:6px 0;">' +
        'Bullets: ' + (pr.blocks_bullets_los ? 'Blocked' : 'Pass-through') +
        '  |  Player: ' + (pr.blocks_player ? 'Blocked' : 'Pass') +
        '  |  Demons: ' + (pr.blocks_ai ? 'Blocked' : 'Pass') +
        '  |  Hit Mask: ' + fmtHexMask(pr.hit_mask) +
        '</div>') : '';

      return [
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">SnapMap Connection Doorways (512 x 256)</h3><span class="st-note">' + portals.length + ' configured</span></div>',
        '  <table class="df-flat-table"><thead><tr><th>Doorway ID</th><th>Facing</th><th>Center (X, Y, Z)</th><th></th></tr></thead>',
        '  <tbody>' + (prows || '<tr><td colspan="4" class="muted">Doorway 512x256 brushes export automatically; add explicit portal overrides below.</td></tr>') + '</tbody></table>',
        '  <div class="wbwd-row">',
        '    <div class="wbwd-field"><label for="wbwd-p-id">Doorway ID</label><input id="wbwd-p-id" class="mono" type="text" value="portal_east"></div>',
        '    <div class="wbwd-field"><label for="wbwd-p-yaw">Cardinal Facing</label><select id="wbwd-p-yaw"><option value="0">East (0 deg)</option><option value="90">North (90 deg)</option><option value="180">West (180 deg)</option><option value="270">South (270 deg)</option></select></div>',
        '    <div class="wbwd-field"><label for="wbwd-p-xyz">Center (X, Y, Z)</label><input id="wbwd-p-xyz" class="mono" type="text" value="768, 0, 0"></div>',
        '    <button type="button" class="btn st-btn" id="wbwd-add-portal" style="margin-top:16px;">Add Doorway</button>',
        '  </div>',
        '</div>',
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Surface Collision Rules &amp; Ballistic Raycast Tester</h3></div>',
        '  <table class="df-flat-table"><thead><tr><th>Match</th><th>Pattern</th><th>Collision Type</th><th></th></tr></thead>',
        '  <tbody>' + (rrows || '<tr><td colspan="4" class="muted">Opaque surfaces default to Solid Wall (0x19).</td></tr>') + '</tbody></table>',
        '  <div class="wbwd-row">',
        '    <div class="wbwd-field" style="max-width:104px;"><label for="wbwd-r-kind">Match By</label><select id="wbwd-r-kind"><option value="material">Material</option><option value="mesh">Mesh</option><option value="collection">Collection</option></select></div>',
        '    <div class="wbwd-field"><label for="wbwd-r-pat">Pattern</label><input id="wbwd-r-pat" class="mono" type="text" value="iron_bar_railing"></div>',
        '    <div class="wbwd-field"><label for="wbwd-r-preset">Behavior</label><select id="wbwd-r-preset"><option value="SHOOT_THROUGH">Shoot-Through (0x18)</option><option value="SOLID">Solid Wall (0x19)</option><option value="MONSTER_CLIP">Demon Clip (0x10)</option><option value="FLIGHT_VOLUME">3D Flight (0x4000)</option><option value="VISUAL_ONLY">Non-Solid</option></select></div>',
        '    <button type="button" class="btn st-btn" id="wbwd-add-rule" style="margin-top:16px;">Apply</button>',
        '  </div>',
        '  <div class="wbwd-row" style="margin-top:6px;">',
        '    <div class="wbwd-field"><label for="wbwd-ray-s">Ray Start (X, Y, Z)</label><input id="wbwd-ray-s" class="mono" type="text" value="' + esc(state.probeStart) + '"></div>',
        '    <div class="wbwd-field"><label for="wbwd-ray-e">Ray End (X, Y, Z)</label><input id="wbwd-ray-e" class="mono" type="text" value="' + esc(state.probeEnd) + '"></div>',
        '    <button type="button" class="btn st-btn" id="wbwd-fire-ray" style="margin-top:16px;">Test Raycast</button>',
        '  </div>',
        probeHtml,
        '</div>'
      ].join('\n');
    }

    function renderNavFogBudget(rec) {
      var fg = (rec && rec.lighting_budget && rec.lighting_budget.fog_env) || {};
      var b = state.budget;
      var pools = (b && b.physical_pools) || {};

      function renderMeterCol(prof) {
        if (!prof) return '';
        var bars = [
          { lbl: 'Objects', pct: prof.objects_pct },
          { lbl: 'Memory',  pct: prof.memory_pct },
          { lbl: 'Network', pct: prof.network_pct },
          { lbl: 'Demons',  pct: prof.demons_pct },
          { lbl: 'Decals',  pct: prof.decals_pct }
        ];
        var html = '<div class="wbwd-meter-col"><strong>' + esc(prof.profile_label) + '</strong>';
        bars.forEach(function (bar) {
          var p = Math.max(0, Number(bar.pct || 0));
          var cls = 'pcl-bar' + (p >= 100 ? ' pcl-over' : (p >= 75 ? ' pcl-warn' : ''));
          html += '<div><div class="wbwd-row-between" style="font-size:10.5px;margin-bottom:2px;"><span class="muted">' + esc(bar.lbl) + '</span><span class="mono">' + fmtNum(p, 1) + '%</span></div>' +
            '<div class="' + cls + '"><i style="width:' + Math.min(100, p) + '%"></i></div></div>';
        });
        return html + '</div>';
      }

      return [
        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Dual-Profile 12-Counter Budget Profiler</h3>',
        '    <div class="st-section-actions">',
        '      <button type="button" class="btn st-btn small" id="wbwd-refresh-budget">Analyze</button>',
        '      <button type="button" class="btn st-btn small" id="wbwd-auto-opt">Optimize Room</button>',
        '    </div>',
        '  </div>',
        (b ? ('<div class="wbwd-meter-cols">' + renderMeterCol(b.vanilla_100) + renderMeterCol(b.snapmap_plus_pc) + '</div>')
           : '<div class="st-note">Click Analyze to compare Vanilla 100% vs Snapmap+ PC Expanded 12-counter margins.</div>'),
        '  <table class="df-flat-table" style="margin-top:6px;">',
        '    <thead><tr><th>Engine Pool</th><th>Used</th><th>Hard Cap</th></tr></thead>',
        '    <tbody>',
        '      <tr><td>Entities</td><td class="mono">' + Number((pools.entities_16382 || {}).used || state.items.length) + '</td><td class="mono">16,382</td></tr>',
        '      <tr><td>Render Models</td><td class="mono">' + Number((pools.render_models_16384 || {}).used || (state.items.length + state.terrains.length)) + '</td><td class="mono">16,384</td></tr>',
        '      <tr><td>Dynamic Lights</td><td class="mono">' + Number((pools.render_lights_4096 || {}).used || state.items.filter(function (x) { return x.category === 'light'; }).length) + '</td><td class="mono">4,096</td></tr>',
        '      <tr><td>Shadow Slices</td><td class="mono">' + Number((pools.shadow_slices || {}).used || (state.items.filter(function (x) { return x.category === 'light'; }).length * 6)) + '</td><td class="mono">819 OpenGL / 1,024 Vulkan</td></tr>',
        '    </tbody>',
        '  </table>',
        '</div>',
        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Volumetric Atmosphere &amp; Height Fog</h3>',
        '    <button type="button" class="st-link mono" data-file="' + esc('environments/' + state.roomName + '_env.decl') + '">environments/' + esc(state.roomName) + '_env.decl</button>',
        '  </div>',
        '  <div class="wbwd-grid-2">',
        '    <div class="wbwd-field"><label for="wbwd-fg-col">Fog Color (R, G, B)</label><input id="wbwd-fg-col" class="mono" type="text" value="' + esc(fmtVec3(fg.fog_color_rgb || [0.14, 0.16, 0.20], 2)) + '"></div>',
        '    <div class="wbwd-field"><label for="wbwd-fg-ins">Light Inscatter (R, G, B)</label><input id="wbwd-fg-ins" class="mono" type="text" value="' + esc(fmtVec3(fg.inscatter_color_rgb || [0.85, 0.62, 0.38], 2)) + '"></div>',
        '    <div class="wbwd-field"><label for="wbwd-fg-den">Distance Density</label><input id="wbwd-fg-den" class="mono" type="text" value="' + esc(fg.fog_density != null ? fg.fog_density : 0.0018) + '"></div>',
        '    <div class="wbwd-field"><label for="wbwd-fg-hden">Height Fog Density</label><input id="wbwd-fg-hden" class="mono" type="text" value="' + esc(fg.height_fog_density != null ? fg.height_fog_density : 0.0045) + '"></div>',
        '  </div>',
        '  <div class="wbwd-row" style="justify-content:flex-end;margin-top:6px;">',
        '    <button type="button" class="btn st-btn" id="wbwd-apply-fog">Bake Lighting &amp; Fog</button>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderPipelineMode() {
      var rec = state.recipe || {};
      var subTabs = [
        { id: 'pipeline', label: '6 Cook Stages' },
        { id: 'portals',  label: 'Doorways & Raycast' },
        { id: 'budget',   label: 'Budgets & Fog' }
      ];
      var subHtml = subTabs.map(function (t) {
        return '<button type="button" class="tab' + (state.pipelineTab === t.id ? ' active' : '') + '" data-ptab="' + t.id + '">' + esc(t.label) + '</button>';
      }).join('');

      var inner = state.pipelineTab === 'portals'
        ? renderPortalsCollision(rec)
        : (state.pipelineTab === 'budget' ? renderNavFogBudget(rec) : renderPipelineStages(rec));

      return '<div class="p7-pad-body"><div class="st-tabs" role="tablist" style="margin-bottom:8px;">' + subHtml + '</div>' + inner + '</div>';
    }

    function render() {
      if (!el.isConnected) return;
      var roomList = state.rooms.map(function (r) { return r.room_name; });
      if (roomList.indexOf(state.roomName) < 0) roomList.unshift(state.roomName);
      var roomOpts = roomList.map(function (rn) {
        return '<option value="' + esc(rn) + '"' + (rn === state.roomName ? ' selected' : '') + '>' + esc(rn) + '</option>';
      }).join('');

      var tplOpts = [
        ['arena_starter',      'Arena Starter'],
        ['outdoor_canyon',     'Outdoor Hell Canyon'],
        ['two_floor_facility', 'Two-Floor Facility'],
        ['empty_grid',         'Empty Grid']
      ].map(function (t) {
        return '<option value="' + t[0] + '"' + (state.templateId === t[0] ? ' selected' : '') + '>' + esc(t[1]) + '</option>';
      }).join('');

      var modeTabs = [
        { id: 'blockout', label: 'Blockout & Volumes', icon: 'box' },
        { id: 'terrain',  label: 'Terrain',            icon: 'mountain' },
        { id: 'pipeline', label: 'Pipeline & Budgets', icon: 'layers' }
      ].map(function (m) {
        return '<button type="button" class="p7-modetab' + (state.worldMode === m.id ? ' active' : '') + '" data-wmode="' + m.id + '">' +
          iconUse(m.icon) + '<span>' + esc(m.label) + '</span></button>';
      }).join('');

      var bodyHtml = state.worldMode === 'terrain'
        ? renderTerrainMode()
        : (state.worldMode === 'pipeline' ? renderPipelineMode() : renderBlockoutMode());

      el.innerHTML = [
        '<div class="p7-studio wbwd-root">',
        '  <div class="p7-toolbar">',
        '    <select id="wbwd-room-sel" class="df-tool-select mono" title="Active room module">' + roomOpts + '</select>',
        '    <select id="wbwd-tpl-sel" class="df-tool-select" title="Starter room template">' + tplOpts + '</select>',
        '    <button type="button" class="btn st-btn small" id="wbwd-apply-tpl" title="Initialize room from selected starter template">Starter</button>',
        '    <span class="spacer"></span>',
        '    <button type="button" class="btn st-btn small" id="wbwd-view-map" title="Open generated Valve-220 .map brushwork in Code tab">View .map</button>',
        '    <button type="button" class="btn st-btn small primary" id="wbwd-export-mod"' + (state.busy ? ' disabled' : '') + ' title="Export .map and cook all 6 SnapMap room stages">Export Module</button>',
        '  </div>',
        '  <div class="p7-modebar" role="tablist" aria-label="World Studio modes">' + modeTabs + '</div>',
        bodyHtml,
        '  <div class="p7-strip"><span>' + esc(state.lastStatus) + '</span></div>',
        '</div>'
      ].join('\n');

      bindEvents();
    }

    function applyTerrainStrokeAt(ter, normX, normY, commitStroke) {
      if (!ter) return;
      var cx = (ter.origin[0] || -1024) + normX * ter.size_u;
      var cy = (ter.origin[1] || -1024) + normY * ter.size_u;
      var rad = state.sculptRadius;
      var str = state.sculptStrength;
      var cellU = ter.size_u / Math.max(1, ter.cols - 1);

      for (var y = 0; y < ter.rows; y++) {
        for (var x = 0; x < ter.cols; x++) {
          var wx = (ter.origin[0] || -1024) + x * cellU;
          var wy = (ter.origin[1] || -1024) + y * cellU;
          var dist = Math.sqrt((wx - cx) * (wx - cx) + (wy - cy) * (wy - cy));
          if (dist > rad) continue;
          var w = 1 - (dist / Math.max(1, rad));
          var falloff = w * w * (3 - 2 * w);
          var idx = y * ter.cols + x;
          var cur = ter.z[idx] || 0;

          if (state.sculptOp === 'raise') {
            ter.z[idx] = Math.round(cur + str * 0.45 * falloff);
          } else if (state.sculptOp === 'lower') {
            ter.z[idx] = Math.round(cur - str * 0.45 * falloff);
          } else if (state.sculptOp === 'flatten') {
            ter.z[idx] = Math.round(cur + (state.flattenZ - cur) * Math.min(1, 0.5 * falloff));
          } else if (state.sculptOp === 'smooth') {
            var nL = ter.z[y * ter.cols + Math.max(0, x - 1)] || cur;
            var nR = ter.z[y * ter.cols + Math.min(ter.cols - 1, x + 1)] || cur;
            var nD = ter.z[Math.max(0, y - 1) * ter.cols + x] || cur;
            var nU = ter.z[Math.min(ter.rows - 1, y + 1) * ter.cols + x] || cur;
            var avg = (nL + nR + nD + nU) * 0.25;
            ter.z[idx] = Math.round(cur + (avg - cur) * 0.65 * falloff);
          } else if (state.sculptOp === 'ramp_grade') {
            var maxDelta = cellU * Math.tan(42 * Math.PI / 180);
            var nPrev = ter.z[y * ter.cols + Math.max(0, x - 1)] || 0;
            var clamped = Math.max(nPrev - maxDelta, Math.min(nPrev + maxDelta, cur + str * 0.2 * falloff));
            ter.z[idx] = Math.round(clamped);
          } else if (state.sculptOp === 'noise_crags') {
            var crag = Math.sin(wx * 0.021 + wy * 0.017) * Math.cos(wx * 0.013 - wy * 0.029) * str;
            ter.z[idx] = Math.round(cur + crag * falloff);
          } else if (state.sculptOp === 'paint_layer') {
            if (falloff > 0.28) ter.splat[idx] = state.paintLayer;
          }
        }
      }

      var strokeReq = {
        op: state.sculptOp,
        terrain_id: ter.id,
        center_xy: [Math.round(cx), Math.round(cy)],
        end_xy: [Math.round(cx + rad * 0.5), Math.round(cy)],
        radius: rad,
        strength: str,
        target_z: state.flattenZ,
        paint_layer: state.paintLayer,
        seed: 2016
      };
      if (api && api.post) {
        api.post({ cmd: 'worldeditSculpt', roomName: state.roomName, stroke: strokeReq, commit: !!commitStroke });
      }
      syncViewportScene('terrainSculpt', { stroke: strokeReq, slopeOverlay: state.slopeOverlay });
      var wrap = el.querySelector('#wbwd-ter-stage-wrap');
      if (wrap) {
        wrap.innerHTML = renderTerrainSvg(ter);
        bindTerrainCanvasEvents();
      }
    }

    function bindTerrainCanvasEvents() {
      var svg = el.querySelector('#wbwd-terrain-svg');
      var ter = activeTerrain();
      if (!svg || !ter) return;
      var painting = false;

      function ptNorm(ev) {
        var rc = svg.getBoundingClientRect();
        var nx = Math.max(0, Math.min(1, (ev.clientX - rc.left) / Math.max(1, rc.width)));
        var ny = Math.max(0, Math.min(1, (ev.clientY - rc.top) / Math.max(1, rc.height)));
        var cur = svg.querySelector('#wbwd-ter-cursor');
        if (cur) {
          cur.setAttribute('cx', (nx * 440).toFixed(1));
          cur.setAttribute('cy', (ny * 196).toFixed(1));
        }
        return { x: nx, y: ny };
      }

      svg.addEventListener('pointerdown', function (ev) {
        if (ev.button !== 0 || ter.locked) return;
        painting = true;
        try { svg.setPointerCapture(ev.pointerId); } catch (e) {}
        var p = ptNorm(ev);
        applyTerrainStrokeAt(ter, p.x, p.y, false);
      });
      svg.addEventListener('pointermove', function (ev) {
        var p = ptNorm(ev);
        if (painting) applyTerrainStrokeAt(ter, p.x, p.y, false);
      });
      function finish(ev) {
        if (!painting) return;
        painting = false;
        var p = ptNorm(ev);
        applyTerrainStrokeAt(ter, p.x, p.y, true);
        state.lastStatus = 'Applied ' + state.sculptOp + ' stroke on ' + ter.name + ' (' + state.steepCellsCount + ' steep >46 deg cells).';
      }
      svg.addEventListener('pointerup', finish);
      svg.addEventListener('pointercancel', function () { painting = false; });
    }

    function bindEvents() {
      var q = function (s) { return el.querySelector(s); };

      var roomSel = q('#wbwd-room-sel');
      if (roomSel) {
        roomSel.addEventListener('change', function () {
          state.roomName = roomSel.value || '';
          refreshRoomState();
        });
      }

      var tplSel = q('#wbwd-tpl-sel');
      if (tplSel) {
        tplSel.addEventListener('change', function () { state.templateId = tplSel.value; });
      }

      var applyTpl = q('#wbwd-apply-tpl');
      if (applyTpl) {
        applyTpl.addEventListener('click', function () {
          if (!state.roomName) state.roomName = 'new_room';
          var sc = buildTemplateScene(state.templateId);
          state.items = sc.items;
          state.terrains = sc.terrains;
          state.selectedId = sc.items[0] ? sc.items[0].id : '';
          state.activeTerrainId = sc.terrains[0] ? sc.terrains[0].id : '';
          state.lastStatus = 'Initialized ' + state.roomName + ' from starter template ' + state.templateId + '.';
          if (api && api.post) {
            api.post({ cmd: 'worldeditInit', roomName: state.roomName, templateId: state.templateId });
          }
          syncViewportScene();
          render();
        });
      }

      var viewMapBtn = q('#wbwd-view-map');
      if (viewMapBtn) {
        viewMapBtn.addEventListener('click', function () {
          var rel = '.studio/sources/rooms/' + state.roomName + '.map';
          var mapTxt = generateValve220Map();
          if (api && api.viewGeneratedCode) api.viewGeneratedCode(rel, mapTxt, 'text');
          else if (api && api.openFile) api.openFile(rel, mapTxt);
        });
      }

      var exportBtn = q('#wbwd-export-mod');
      if (exportBtn) {
        exportBtn.addEventListener('click', function () {
          if (api && api.post) {
            api.post({ cmd: 'worldeditExport', roomName: state.roomName });
          }
          if (api && api.getModDir && api.getModDir()) {
            callWb('cook_room', {}, 'Exported .map and cooked all 6 SnapMap room stages for ' + state.roomName);
          } else {
            state.lastStatus = 'Prepared Valve-220 .map export for ' + state.roomName + '.';
            render();
          }
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-wmode]'), function (btn) {
        btn.addEventListener('click', function () {
          state.worldMode = btn.getAttribute('data-wmode') || 'blockout';
          if (state.worldMode === 'terrain') {
            syncViewportScene('terrainSculpt', { op: state.sculptOp, radius: state.sculptRadius, strength: state.sculptStrength, slopeOverlay: state.slopeOverlay });
          } else {
            syncViewportScene('blockout', { grid: state.gridSnap });
          }
          render();
        });
      });

      /* Blockout & Volumes bindings */
      var gridSel = q('#wbwd-grid-sel');
      if (gridSel) {
        gridSel.addEventListener('change', function () {
          state.gridSnap = Number(gridSel.value) || 16;
          syncViewportScene('blockout', { grid: state.gridSnap });
          render();
        });
      }

      var manBtn = q('#wbwd-man-btn');
      if (manBtn) {
        manBtn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          state.manMenuOpen = !state.manMenuOpen;
          render();
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-man-toggle]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var mid = btn.getAttribute('data-man-toggle');
          state.mannequins[mid] = !state.mannequins[mid];
          postWorldOp({ op: 'add_volume', kind: 'scale_ref', mannequin: mid, enabled: !!state.mannequins[mid] });
          render();
        });
      });

      var walkBtn = q('#wbwd-walk-cam');
      if (walkBtn) {
        walkBtn.addEventListener('click', function () {
          state.walkEyeActive = !state.walkEyeActive;
          var targetCam = state.walkEyeActive ? 'walk' : 'perspective';
          var camSel = document.getElementById('viewportCameraSelect');
          if (camSel) camSel.value = targetCam;
          if (api && api.setCameraView) api.setCameraView(targetCam);
          else if (window.DoomforgeViewport && window.DoomforgeViewport.setCameraView) window.DoomforgeViewport.setCameraView(targetCam);
          state.lastStatus = state.walkEyeActive
            ? 'Camera set to Slayer 83u eye height (56x56x92u hull, 18u max step).'
            : 'Camera returned to 3D orbit perspective.';
          render();
        });
      }

      var navHullSel = q('#wbwd-nav-hull');
      if (navHullSel) {
        navHullSel.addEventListener('change', function () { state.navHull = navHullSel.value || 'monster48'; });
      }

      var genNavBtn = q('#wbwd-gen-nav');
      if (genNavBtn) {
        genNavBtn.addEventListener('click', function () {
          var walkableBrushes = state.items.filter(function (x) { return x.category === 'brush' && x.visible !== false; }).length;
          var hullFactor = state.navHull === 'monster128' ? 5 : (state.navHull === 'monster96' ? 7 : 9);
          state.navPolysCount = Math.max(8, walkableBrushes * hullFactor + state.terrains.length * 16);
          state.lastStatus = 'Generated 3D AAS2 walkable navmesh for ' + state.navHull + ' (' + state.navPolysCount + ' walkable polys).';
          postWorldOp({ op: 'bake_nav_preview', hull: state.navHull });
          if (window.DoomforgeViewport && typeof window.DoomforgeViewport.setWorldTool === 'function') {
            window.DoomforgeViewport.setWorldTool('navmeshPreview', { hull: state.navHull, polys: state.navPolysCount });
          }
          render();
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-add-brush]'), function (btn) {
        btn.addEventListener('click', function () {
          var shape = btn.getAttribute('data-add-brush');
          var def = GEOM_BRUSH_TOOLS[0];
          for (var i = 0; i < GEOM_BRUSH_TOOLS.length; i++) {
            if (GEOM_BRUSH_TOOLS[i].shape === shape) { def = GEOM_BRUSH_TOOLS[i]; break; }
          }
          var id = 'b_' + shape + '_' + (++state.idSeq);
          var off = snapVal((state.idSeq % 5) * 64 - 128, state.gridSnap);
          var hx = snapVal(def.size[0] * 0.5, state.gridSnap);
          var hy = snapVal(def.size[1] * 0.5, state.gridSnap);
          var mins = [off - hx, off - hy, 0];
          var maxs = [off + hx, off + hy, snapVal(def.size[2], state.gridSnap)];
          var item = {
            id: id,
            category: 'brush',
            shape: shape,
            name: def.label + ' #' + state.idSeq,
            mins: mins,
            maxs: maxs,
            step_count: def.steps || 8,
            material: def.mat,
            mask: '0x19',
            visible: true,
            locked: false
          };
          state.items.push(item);
          state.selectedId = id;
          state.lastStatus = 'Added ' + item.name + ' on ' + state.gridSnap + 'u grid.';
          postWorldOp({ op: 'add_brush', id: id, shape: shape, mins: mins, maxs: maxs, material: def.mat, step_count: item.step_count, wall_thickness: 32 });
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-add-vol]'), function (btn) {
        btn.addEventListener('click', function () {
          var kind = btn.getAttribute('data-add-vol');
          var def = VOLUME_TOOLS[0];
          for (var i = 0; i < VOLUME_TOOLS.length; i++) {
            if (VOLUME_TOOLS[i].kind === kind) { def = VOLUME_TOOLS[i]; break; }
          }
          var id = 'v_' + kind + '_' + (++state.idSeq);
          var hx = snapVal(def.size[0] * 0.5, state.gridSnap);
          var hy = snapVal(def.size[1] * 0.5, state.gridSnap);
          var z0 = kind === 'light_point' ? 224 : 0;
          var mins = [-hx, -hy, z0];
          var maxs = [hx, hy, z0 + snapVal(def.size[2], state.gridSnap)];
          var item = {
            id: id,
            category: kind === 'light_point' ? 'light' : 'volume',
            kind: kind,
            name: def.label + ' #' + state.idSeq,
            mins: mins,
            maxs: maxs,
            target_xyz: [hx + 64, 0, maxs[2]],
            light_radius: 512,
            light_intensity: 3.0,
            material: def.mat,
            mask: def.mask,
            visible: true,
            locked: false
          };
          state.items.push(item);
          state.selectedId = id;
          state.lastStatus = 'Added ' + item.name + ' (' + def.mask + ').';
          postWorldOp({ op: 'add_volume', id: id, kind: kind, mins: mins, maxs: maxs, mask: def.mask, material: def.mat });
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-sel-item]'), function (row) {
        row.addEventListener('click', function () {
          state.selectedId = row.getAttribute('data-sel-item');
          state.manMenuOpen = false;
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-vis-item]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var id = btn.getAttribute('data-vis-item');
          state.items.concat(state.terrains).forEach(function (it) {
            if (it.id === id) it.visible = (it.visible === false);
          });
          syncViewportScene();
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-lock-item]'), function (btn) {
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var id = btn.getAttribute('data-lock-item');
          state.items.concat(state.terrains).forEach(function (it) {
            if (it.id === id) it.locked = !it.locked;
          });
          render();
        });
      });

      var nudgeDir = q('#wbwd-nudge-dir');
      if (nudgeDir) {
        nudgeDir.addEventListener('click', function () {
          state.nudgeSign = -state.nudgeSign;
          render();
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-face]'), function (btn) {
        btn.addEventListener('click', function () {
          var sel = findSelectedItem();
          if (!sel || sel.locked || !sel.mins || !sel.maxs) return;
          var face = btn.getAttribute('data-face');
          var d = state.gridSnap * state.nudgeSign;
          var axis = face.charAt(1) === 'x' ? 0 : (face.charAt(1) === 'y' ? 1 : 2);
          if (face.charAt(0) === '+') {
            sel.maxs[axis] = Math.max(sel.mins[axis] + state.gridSnap, sel.maxs[axis] + d);
          } else {
            sel.mins[axis] = Math.min(sel.maxs[axis] - state.gridSnap, sel.mins[axis] - d);
          }
          state.lastStatus = 'Extruded ' + face.toUpperCase() + ' face of ' + sel.name + ' by ' + (d > 0 ? '+' : '') + d + 'u.';
          postWorldOp({ op: 'extrude_face', id: sel.id, face: face, delta: d, grid: state.gridSnap });
          render();
        });
      });

      var dupBtn = q('#wbwd-dup-item');
      if (dupBtn) {
        dupBtn.addEventListener('click', function () {
          var sel = findSelectedItem();
          if (!sel || sel._terrainRef) return;
          var copy = JSON.parse(JSON.stringify(sel));
          copy.id = sel.id + '_c' + (++state.idSeq);
          copy.name = sel.name + ' Copy';
          copy.mins = [sel.mins[0] + state.gridSnap * 2, sel.mins[1] + state.gridSnap * 2, sel.mins[2]];
          copy.maxs = [sel.maxs[0] + state.gridSnap * 2, sel.maxs[1] + state.gridSnap * 2, sel.maxs[2]];
          state.items.push(copy);
          state.selectedId = copy.id;
          postWorldOp({ op: copy.category === 'brush' ? 'add_brush' : 'add_volume', id: copy.id, shape: copy.shape, kind: copy.kind, mins: copy.mins, maxs: copy.maxs, material: copy.material, mask: copy.mask });
          render();
        });
      }

      var delBtn = q('#wbwd-del-item');
      if (delBtn) {
        delBtn.addEventListener('click', function () {
          var id = state.selectedId;
          if (!id) return;
          state.items = state.items.filter(function (x) { return x.id !== id; });
          state.terrains = state.terrains.filter(function (x) { return x.id !== id; });
          state.selectedId = state.items[0] ? state.items[0].id : (state.terrains[0] ? state.terrains[0].id : '');
          postWorldOp({ op: 'delete_item', id: id });
          render();
        });
      }

      function commitInspectorEdits() {
        var sel = findSelectedItem();
        if (!sel || sel.locked || !sel.mins) return;
        if (q('#wbwd-insp-name')) sel.name = q('#wbwd-insp-name').value.trim() || sel.name;
        if (q('#wbwd-insp-mins')) sel.mins = parseVec3(q('#wbwd-insp-mins').value, sel.mins);
        if (q('#wbwd-insp-maxs')) sel.maxs = parseVec3(q('#wbwd-insp-maxs').value, sel.maxs);
        for (var a = 0; a < 3; a++) {
          if (sel.maxs[a] < sel.mins[a] + 4) sel.maxs[a] = sel.mins[a] + 4;
        }
        if (q('#wbwd-insp-mat')) sel.material = q('#wbwd-insp-mat').value.trim() || sel.material;
        if (q('#wbwd-insp-mask')) sel.mask = q('#wbwd-insp-mask').value;
        if (q('#wbwd-insp-target')) sel.target_xyz = parseVec3(q('#wbwd-insp-target').value, sel.target_xyz);
        if (q('#wbwd-insp-lrad')) sel.light_radius = Math.max(32, Number(q('#wbwd-insp-lrad').value) || 512);
        if (q('#wbwd-insp-lint')) sel.light_intensity = Math.max(0.1, Number(q('#wbwd-insp-lint').value) || 3.0);
        postWorldOp({ op: 'update_item', id: sel.id, name: sel.name, mins: sel.mins, maxs: sel.maxs, material: sel.material, mask: sel.mask, target_xyz: sel.target_xyz });
        render();
      }
      ['#wbwd-insp-name', '#wbwd-insp-mins', '#wbwd-insp-maxs', '#wbwd-insp-mat', '#wbwd-insp-mask', '#wbwd-insp-target', '#wbwd-insp-lrad', '#wbwd-insp-lint'].forEach(function (sid) {
        var inp = q(sid);
        if (inp) inp.addEventListener('change', commitInspectorEdits);
      });

      /* Terrain Mode bindings */
      var addTerBtn = q('#wbwd-add-terrain');
      if (addTerBtn) {
        addTerBtn.addEventListener('click', function () {
          var sz = Number((q('#wbwd-ter-size') || {}).value) || 2048;
          var grid = makeHeightGrid(24, 24, 'flat');
          var tid = 'terrain_patch_' + (++state.idSeq);
          var half = Math.round(sz * 0.5);
          var patch = { id: tid, name: 'Terrain Patch ' + sz + 'u #' + state.idSeq, size_u: sz, cols: 24, rows: 24, origin: [-half, -half, 0], z: grid.z, splat: grid.splat, visible: true, locked: false };
          state.terrains.push(patch);
          state.activeTerrainId = tid;
          state.lastStatus = 'Added ' + sz + 'u x ' + sz + 'u 3D heightfield terrain patch.';
          postWorldOp({ op: 'add_terrain', id: tid, origin: patch.origin, size: [sz, sz], cells_x: 24, cells_y: 24 });
          render();
        });
      }

      var patchSel = q('#wbwd-ter-patch-sel');
      if (patchSel) {
        patchSel.addEventListener('change', function () {
          state.activeTerrainId = patchSel.value;
          render();
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-sculpt-op]'), function (btn) {
        btn.addEventListener('click', function () {
          state.sculptOp = btn.getAttribute('data-sculpt-op') || 'raise';
          syncViewportScene('terrainSculpt', { op: state.sculptOp, radius: state.sculptRadius, strength: state.sculptStrength, paintLayer: state.paintLayer, slopeOverlay: state.slopeOverlay });
          render();
        });
      });

      var scRad = q('#wbwd-sc-rad');
      if (scRad) {
        scRad.addEventListener('input', function () {
          state.sculptRadius = Number(scRad.value) || 256;
          var lbl = q('#wbwd-sc-rad-lbl');
          if (lbl) lbl.textContent = state.sculptRadius + 'u (' + unitsToMetersStr(state.sculptRadius) + ')';
          syncViewportScene('terrainSculpt', { op: state.sculptOp, radius: state.sculptRadius, strength: state.sculptStrength });
        });
      }

      var scStr = q('#wbwd-sc-str');
      if (scStr) {
        scStr.addEventListener('input', function () {
          state.sculptStrength = Number(scStr.value) || 24;
          var lbl = q('#wbwd-sc-str-lbl');
          if (lbl) lbl.textContent = state.sculptStrength + 'u';
          syncViewportScene('terrainSculpt', { op: state.sculptOp, radius: state.sculptRadius, strength: state.sculptStrength });
        });
      }

      var pLayer = q('#wbwd-paint-layer');
      if (pLayer) {
        pLayer.addEventListener('change', function () {
          state.paintLayer = Number(pLayer.value) || 0;
          if (state.sculptOp !== 'paint_layer') {
            state.sculptOp = 'paint_layer';
            render();
          }
        });
      }

      var flatZ = q('#wbwd-flat-z');
      if (flatZ) flatZ.addEventListener('change', function () { state.flattenZ = Number(flatZ.value) || 0; });

      var slopeChk = q('#wbwd-slope-overlay');
      if (slopeChk) {
        slopeChk.addEventListener('change', function () {
          state.slopeOverlay = !!slopeChk.checked;
          syncViewportScene('terrainSculpt', { op: state.sculptOp, slopeOverlay: state.slopeOverlay });
          render();
        });
      }

      bindTerrainCanvasEvents();

      /* Pipeline & Budgets bindings */
      Array.prototype.forEach.call(el.querySelectorAll('[data-ptab]'), function (btn) {
        btn.addEventListener('click', function () {
          state.pipelineTab = btn.getAttribute('data-ptab') || 'pipeline';
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-file]'), function (lnk) {
        lnk.addEventListener('click', function () {
          var f = lnk.getAttribute('data-file');
          if (f && api && api.openFile) api.openFile(f);
        });
      });

      var cookAll = q('#wbwd-cook-all');
      if (cookAll) {
        cookAll.addEventListener('click', function () {
          callWb('cook_room', {}, 'Cooked all 6 room stages for ' + state.roomName);
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('.wbwd-run-stage'), function (btn) {
        btn.addEventListener('click', function () {
          var st = Number(btn.getAttribute('data-stage') || 1);
          callWb('run_stage', { stage: st }, 'Stage ' + st + ' cooked.');
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('.wbwd-clear-stage'), function (btn) {
        btn.addEventListener('click', function () {
          var st = Number(btn.getAttribute('data-stage') || 1);
          callWb('clear_stage', { stage: st }, 'Stage ' + st + ' reset.');
        });
      });

      var saveGeom = q('#wbwd-save-geom');
      if (saveGeom) {
        saveGeom.addEventListener('click', function () {
          callWb('save_recipe', {
            source_path: (q('#wbwd-src-path') || {}).value || '',
            source_units: (q('#wbwd-src-units') || {}).value || 'doom_units',
            strip_caulk_nodraw: !!((q('#wbwd-strip-caulk') || {}).checked),
            strip_legacy_fire_cards: !!((q('#wbwd-strip-fire') || {}).checked),
            build_open_roof_sky_cap: !!((q('#wbwd-sky-cap') || {}).checked)
          }, 'Saved room geometry source settings.');
        });
      }

      var addPortal = q('#wbwd-add-portal');
      if (addPortal) {
        addPortal.addEventListener('click', function () {
          var ps = (state.recipe && state.recipe.portals_stage && Array.isArray(state.recipe.portals_stage.portals))
            ? state.recipe.portals_stage.portals.slice() : [];
          ps.push({
            id: ((q('#wbwd-p-id') || {}).value || ('portal_' + ps.length)),
            yaw_deg: Number((q('#wbwd-p-yaw') || {}).value || 0),
            center_xyz: parseVec3((q('#wbwd-p-xyz') || {}).value, [768, 0, 0]),
            frame_width: 512,
            clear_width: 384,
            height: 256,
            cut_csg: true
          });
          callWb('stage_portals', { portals: ps }, 'Updated doorway portals.');
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('.wbwd-del-portal'), function (btn) {
        btn.addEventListener('click', function () {
          var idx = Number(btn.getAttribute('data-idx') || -1);
          var ps = (state.recipe && state.recipe.portals_stage && Array.isArray(state.recipe.portals_stage.portals))
            ? state.recipe.portals_stage.portals.slice() : [];
          if (idx >= 0 && idx < ps.length) {
            ps.splice(idx, 1);
            callWb('stage_portals', { portals: ps }, 'Removed doorway.');
          }
        });
      });

      var addRule = q('#wbwd-add-rule');
      if (addRule) {
        addRule.addEventListener('click', function () {
          var rules = (state.recipe && Array.isArray(state.recipe.surface_rules))
            ? state.recipe.surface_rules.slice() : [];
          var pat = ((q('#wbwd-r-pat') || {}).value || '').trim();
          if (!pat) return;
          rules.push({
            id: 'rule_' + rules.length,
            match_kind: (q('#wbwd-r-kind') || {}).value || 'material',
            pattern: pat,
            preset: (q('#wbwd-r-preset') || {}).value || 'SHOOT_THROUGH'
          });
          callWb('stage_collision', { surface_rules: rules }, 'Applied surface rule and cooked collision.');
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('.wbwd-del-rule'), function (btn) {
        btn.addEventListener('click', function () {
          var idx = Number(btn.getAttribute('data-idx') || -1);
          var rules = (state.recipe && Array.isArray(state.recipe.surface_rules))
            ? state.recipe.surface_rules.slice() : [];
          if (idx >= 0 && idx < rules.length) {
            rules.splice(idx, 1);
            callWb('stage_collision', { surface_rules: rules }, 'Removed surface rule.');
          }
        });
      });

      var fireRay = q('#wbwd-fire-ray');
      if (fireRay) {
        fireRay.addEventListener('click', function () {
          state.probeStart = (q('#wbwd-ray-s') || {}).value || state.probeStart;
          state.probeEnd = (q('#wbwd-ray-e') || {}).value || state.probeEnd;
          var s = parseVec3(state.probeStart, [-120, 0, 168]);
          var e = parseVec3(state.probeEnd, [20, 0, 168]);
          callWb('probe_raycast', { start_xyz: s, end_xyz: e }, 'Completed raycast test.').then(function (data) {
            if (data) {
              state.probeResult = data.result || data;
              render();
            }
          });
        });
      }

      var applyFog = q('#wbwd-apply-fog');
      if (applyFog) {
        applyFog.addEventListener('click', function () {
          var fg = {
            enabled: true,
            fog_color_rgb: parseVec3((q('#wbwd-fg-col') || {}).value, [0.14, 0.16, 0.20]),
            fog_density: Number((q('#wbwd-fg-den') || {}).value || 0.0018),
            height_fog_density: Number((q('#wbwd-fg-hden') || {}).value || 0.0045),
            inscatter_color_rgb: parseVec3((q('#wbwd-fg-ins') || {}).value, [0.85, 0.62, 0.38]),
            skybox_linear_safe: true
          };
          callWb('stage_lighting', { fog_env: fg }, 'Baked world lighting and atmosphere.');
        });
      }

      var refBud = q('#wbwd-refresh-budget');
      if (refBud) {
        refBud.addEventListener('click', function () {
          callWb('analyze_budget', {}, 'Updated room budget analysis.').then(function (data) {
            if (data) { state.budget = data; render(); }
          });
        });
      }

      var autoOpt = q('#wbwd-auto-opt');
      if (autoOpt) {
        autoOpt.addEventListener('click', function () {
          callWb('auto_optimize_budget', {}, 'Optimized room budget.').then(function (data) {
            if (data) {
              state.optReport = data;
              if (data.after) state.budget = data.after;
              render();
            }
          });
        });
      }
    }

    syncViewportScene();
    render();
    refreshRoomState();
  }

  var descriptor = { mount: mountWorldDocWorkbench };
  window.DfWorkbenches.world = descriptor;
  window.DfWorkbenches.worlddoc = descriptor;
})();
