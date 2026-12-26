/* wb_worlddoc.js -- Worlds & Custom Room Modules Workbench.
 * Covers 6-stage non-destructive room cooking, doorway portals, solid vs shoot-through
 * surface masks + interactive ballistic probe_raycast tester, AI navigation links,
 * volumetric fog, and dual-profile room budget analysis + auto_optimize_budget.
 * Pure 7-bit ASCII. Styled strictly with studio.css tokens (zero hardcoded hex colors).
 */
(function () {
  'use strict';

  window.DfWorkbenches = window.DfWorkbenches || {};

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmtNum(n, digits) {
    var v = Number(n || 0);
    if (!Number.isFinite(v)) return '0';
    return v.toFixed(digits == null ? 1 : digits);
  }

  function fmtVec3(arr) {
    if (!Array.isArray(arr) || arr.length < 3) return '0, 0, 0';
    return fmtNum(arr[0], 1) + ', ' + fmtNum(arr[1], 1) + ', ' + fmtNum(arr[2], 1);
  }

  function parseVec3(str, fallback) {
    var parts = String(str || '').split(/[\s,]+/).filter(Boolean).map(Number);
    if (parts.length >= 3 && parts.every(Number.isFinite)) {
      return [parts[0], parts[1], parts[2]];
    }
    return fallback || [0, 0, 0];
  }

  function fmtHexMask(m) {
    var v = (Number(m || 0) >>> 0);
    return '0x' + v.toString(16).toUpperCase().padStart(2, '0');
  }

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
      desc: 'Builds solid walls and shoot-through grates or railings.',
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

  function ensureLocalStyles() {
    if (document.getElementById('wbwd-local-styles')) return;
    var st = document.createElement('style');
    st.id = 'wbwd-local-styles';
    st.textContent = [
      '.wbwd-root { display:flex; flex-direction:column; min-width:0; color:var(--text); }',
      '.wbwd-row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }',
      '.wbwd-row-between { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }',
      '.wbwd-grid-2 { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; }',
      '.wbwd-field { display:flex; flex-direction:column; gap:3px; flex:1 1 120px; min-width:0; }',
      '.wbwd-field label { font-size:11px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.wbwd-field input, .wbwd-field select { width:100%; height:26px; min-width:0; }',
      '.wbwd-stage-row { display:flex; align-items:center; justify-content:space-between; gap:10px; padding:8px 0; border-bottom:1px solid var(--border); }',
      '.wbwd-stage-row:last-child { border-bottom:0; }',
      '.wbwd-stage-copy { display:flex; flex-direction:column; gap:2px; min-width:0; flex:1 1 auto; }',
      '.wbwd-stage-title { font-size:11.5px; font-weight:600; color:var(--text); }',
      '.wbwd-stage-actions { display:inline-flex; align-items:center; gap:6px; flex:none; }',
      '.wbwd-meter-cols { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:14px; }',
      '.wbwd-meter-col { display:flex; flex-direction:column; gap:6px; }'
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

  function mountWorldDocWorkbench(el, api) {
    if (!el) return;
    ensureLocalStyles();

    var state = {
      roomName: 'foundry_arena',
      rooms: [],
      activeSection: 'pipeline',
      busy: false,
      recipe: null,
      budget: null,
      optReport: null,
      probeStart: '-120, 0, 168',
      probeEnd: '20, 0, 168',
      probeResult: null,
      lastStatus: 'Ready to compile custom SnapMap rooms and lighting.'
    };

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
        } else {
          var errText = (data && data.error) || (resp && resp.error) || (action + ' failed');
          state.lastStatus = errText;
          if (api.toast) api.toast(errText, 'err');
          render();
          return null;
        }
      }).catch(function (err) {
        state.busy = false;
        state.lastStatus = String(err);
        render();
        return null;
      });
    }

    function refreshRoomState() {
      if (!api || !api.callWorkbench || !api.getModDir || !api.getModDir()) {
        render();
        return Promise.resolve();
      }
      return api.callWorkbench('world', 'list_rooms', {}).then(function (lresp) {
        var ld = unwrap(lresp);
        if (ld && Array.isArray(ld.rooms)) {
          state.rooms = ld.rooms;
          if (state.rooms.length > 0) {
            var found = state.rooms.some(function (r) { return r.room_name === state.roomName; });
            if (!found) state.roomName = state.rooms[0].room_name;
          }
        }
        return api.callWorkbench('world', 'inspect_room', { room_name: state.roomName });
      }).then(function (iresp) {
        var id = unwrap(iresp);
        if (id) {
          if (id.recipe) state.recipe = id.recipe;
          if (id.budget) state.budget = id.budget;
        }
        render();
      }).catch(function () {
        render();
      });
    }

    function renderPipelineSection(rec) {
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
        '    <button type="button" class="btn st-btn small" id="wbwd-save-geom">Save Source</button>',
        '  </div>',
        '  <div class="wbwd-row">',
        '    <div class="wbwd-field" style="flex:2 1 200px;">',
        '      <label for="wbwd-src-path">Source Map or Mesh (.map, .obj, .glb, .fbx)</label>',
        '      <input id="wbwd-src-path" class="mono" type="text" value="' + esc(geom.source_path || ('.studio/sources/rooms/' + state.roomName + '.map')) + '">',
        '    </div>',
        '    <div class="wbwd-field" style="flex:0 0 156px;">',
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
        '  <div class="st-section-head"><h3 class="st-section-title">Build Stages</h3></div>',
        stagesHtml,
        '</div>'
      ].join('\n');
    }

    function renderPortalsSection(rec) {
      var ps = (rec && rec.portals_stage) || {};
      var portals = Array.isArray(ps.portals) ? ps.portals : [];
      var rows = portals.map(function (p, idx) {
        return '<tr>' +
          '<td class="mono">' + esc(p.id || ('portal_' + idx)) + '</td>' +
          '<td class="mono">' + Number(p.yaw_deg || 0) + ' deg</td>' +
          '<td class="mono">' + esc(fmtVec3(p.center_xyz)) + '</td>' +
          '<td><button type="button" class="btn st-btn small danger wbwd-del-portal" data-idx="' + idx + '">Remove</button></td>' +
          '</tr>';
      }).join('');

      return [
        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">SnapMap Connection Doorways (512 x 256)</h3>',
        '    <span class="st-note">' + portals.length + ' configured</span>',
        '  </div>',
        '  <table class="df-flat-table">',
        '    <thead><tr><th>Doorway ID</th><th>Facing</th><th>Center (X, Y, Z)</th><th></th></tr></thead>',
        '    <tbody>' + (rows || '<tr><td colspan="4" class="muted">No doorways configured yet.</td></tr>') + '</tbody>',
        '  </table>',
        '  <div class="wbwd-row">',
        '    <div class="wbwd-field"><label for="wbwd-p-id">Doorway ID</label><input id="wbwd-p-id" class="mono" type="text" value="portal_east"></div>',
        '    <div class="wbwd-field"><label for="wbwd-p-yaw">Cardinal Facing</label><select id="wbwd-p-yaw">' +
        '      <option value="0">East (0 deg)</option>' +
        '      <option value="90">North (90 deg)</option>' +
        '      <option value="180">West (180 deg)</option>' +
        '      <option value="270">South (270 deg)</option>' +
        '    </select></div>',
        '    <div class="wbwd-field"><label for="wbwd-p-xyz">Center (X, Y, Z)</label><input id="wbwd-p-xyz" class="mono" type="text" value="768, 0, 0"></div>',
        '  </div>',
        '  <div class="wbwd-row" style="justify-content:flex-end;">',
        '    <button type="button" class="btn st-btn" id="wbwd-add-portal">Add Doorway</button>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderCollisionProbeSection(rec) {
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
      var probeHtml = '';
      if (pr) {
        probeHtml = '<div class="st-note mono" style="padding:6px 0;">' +
          'Bullets: ' + (pr.blocks_bullets_los ? 'Blocked' : 'Pass-through') +
          '  |  Player: ' + (pr.blocks_player ? 'Blocked' : 'Pass') +
          '  |  Demons: ' + (pr.blocks_ai ? 'Blocked' : 'Pass') +
          '  |  Hit Mask: ' + fmtHexMask(pr.hit_mask) +
        '</div>';
      }

      return [
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Surface Collision Rules</h3></div>',
        '  <p class="st-note">Assign shoot-through masks to grates, cages, and railings so weapons fire cleanly while blocking movement.</p>',
        '  <table class="df-flat-table">',
        '    <thead><tr><th>Match By</th><th>Pattern</th><th>Collision Type</th><th></th></tr></thead>',
        '    <tbody>' + (rrows || '<tr><td colspan="4" class="muted">Opaque surfaces default to Solid Wall.</td></tr>') + '</tbody>',
        '  </table>',
        '  <div class="wbwd-row">',
        '    <div class="wbwd-field" style="max-width:110px;"><label for="wbwd-r-kind">Match By</label><select id="wbwd-r-kind">' +
        '      <option value="material">Material</option><option value="mesh">Mesh</option><option value="collection">Collection</option></select></div>',
        '    <div class="wbwd-field"><label for="wbwd-r-pat">Name Pattern</label><input id="wbwd-r-pat" class="mono" type="text" value="iron_bar_railing"></div>',
        '    <div class="wbwd-field"><label for="wbwd-r-preset">Surface Behavior</label><select id="wbwd-r-preset">' +
        '      <option value="SHOOT_THROUGH">Shoot-Through Grate / Railing</option>' +
        '      <option value="SOLID">Solid Wall / Floor</option>' +
        '      <option value="MONSTER_CLIP">Block Demons Only</option>' +
        '      <option value="FLIGHT_VOLUME">Flying Demon Volume</option>' +
        '      <option value="VISUAL_ONLY">Non-Solid Detail</option>' +
        '    </select></div>',
        '  </div>',
        '  <div class="wbwd-row" style="justify-content:flex-end;">',
        '    <button type="button" class="btn st-btn" id="wbwd-add-rule">Apply Surface Rule</button>',
        '  </div>',
        '</div>',

        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Ballistic Line-of-Sight Raycast Test</h3></div>',
        '  <div class="wbwd-row">',
        '    <div class="wbwd-field"><label for="wbwd-ray-s">Start (X, Y, Z)</label><input id="wbwd-ray-s" class="mono" type="text" value="' + esc(state.probeStart) + '"></div>',
        '    <div class="wbwd-field"><label for="wbwd-ray-e">End (X, Y, Z)</label><input id="wbwd-ray-e" class="mono" type="text" value="' + esc(state.probeEnd) + '"></div>',
        '    <button type="button" class="btn st-btn" id="wbwd-fire-ray" style="margin-top:16px;">Test Raycast</button>',
        '  </div>',
        probeHtml,
        '</div>'
      ].join('\n');
    }

    function renderNavFogSection(rec) {
      var nav = (rec && rec.navigation) || {};
      var links = Array.isArray(nav.traversal_links) ? nav.traversal_links : [];
      var fg = (rec && rec.lighting_budget && rec.lighting_budget.fog_env) || {};

      var lrows = links.map(function (l, idx) {
        return '<tr>' +
          '<td class="mono">' + esc(l.name) + '</td>' +
          '<td>' + esc(l.kind) + '</td>' +
          '<td class="mono">' + esc(fmtVec3(l.start_xyz)) + ' -> ' + esc(fmtVec3(l.end_xyz)) + '</td>' +
          '<td><button type="button" class="btn st-btn small danger wbwd-del-trav" data-idx="' + idx + '">Remove</button></td>' +
          '</tr>';
      }).join('');

      return [
        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">AI Jump &amp; Climb Links</h3></div>',
        '  <table class="df-flat-table">',
        '    <thead><tr><th>Name</th><th>Action</th><th>Path (Start -> End)</th><th></th></tr></thead>',
        '    <tbody>' + (lrows || '<tr><td colspan="4" class="muted">No custom off-mesh links added.</td></tr>') + '</tbody>',
        '  </table>',
        '  <div class="wbwd-row">',
        '    <div class="wbwd-field"><label for="wbwd-t-kind">Link Type</label><select id="wbwd-t-kind">' +
        '      <option value="climb">Climb</option><option value="jump">Jump</option><option value="drop">Drop</option><option value="barricade_vault">Vault</option></select></div>',
        '    <div class="wbwd-field"><label for="wbwd-t-s">Start (X, Y, Z)</label><input id="wbwd-t-s" class="mono" type="text" value="-400, 480, 128"></div>',
        '    <div class="wbwd-field"><label for="wbwd-t-e">End (X, Y, Z)</label><input id="wbwd-t-e" class="mono" type="text" value="-512, 480, 192"></div>',
        '  </div>',
        '  <div class="wbwd-row" style="justify-content:flex-end;">',
        '    <button type="button" class="btn st-btn" id="wbwd-add-trav">Add Link &amp; Bake Navmesh</button>',
        '  </div>',
        '</div>',

        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Atmosphere &amp; Height Fog</h3>',
        '    <button type="button" class="st-link mono" data-file="' + esc('environments/' + state.roomName + '_env.decl') + '">Open Environment</button>',
        '  </div>',
        '  <div class="wbwd-grid-2">',
        '    <div class="wbwd-field"><label for="wbwd-fg-col">Fog Color (R, G, B)</label><input id="wbwd-fg-col" class="mono" type="text" value="' + esc(fmtVec3(fg.fog_color_rgb || [0.14, 0.16, 0.20])) + '"></div>',
        '    <div class="wbwd-field"><label for="wbwd-fg-ins">Light Inscatter (R, G, B)</label><input id="wbwd-fg-ins" class="mono" type="text" value="' + esc(fmtVec3(fg.inscatter_color_rgb || [0.85, 0.62, 0.38])) + '"></div>',
        '    <div class="wbwd-field"><label for="wbwd-fg-den">Distance Density</label><input id="wbwd-fg-den" class="mono" type="text" value="' + esc(fg.fog_density != null ? fg.fog_density : 0.0018) + '"></div>',
        '    <div class="wbwd-field"><label for="wbwd-fg-hden">Height Fog Density</label><input id="wbwd-fg-hden" class="mono" type="text" value="' + esc(fg.height_fog_density != null ? fg.height_fog_density : 0.0045) + '"></div>',
        '  </div>',
        '  <div class="wbwd-row" style="justify-content:flex-end;">',
        '    <button type="button" class="btn st-btn" id="wbwd-apply-fog">Bake Lighting &amp; Fog</button>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderMeterCol(prof) {
      if (!prof) return '<div class="st-note">Click Analyze to compute room budget usage.</div>';
      var bars = [
        { lbl: 'Objects', pct: prof.objects_pct },
        { lbl: 'Memory',  pct: prof.memory_pct },
        { lbl: 'Network', pct: prof.network_pct },
        { lbl: 'Demons',  pct: prof.demons_pct },
        { lbl: 'Decals',  pct: prof.decals_pct }
      ];
      var html = '<div class="wbwd-meter-col"><strong>' + esc(prof.profile_label) + '</strong>';
      bars.forEach(function (b) {
        var p = Math.max(0, Number(b.pct || 0));
        var cls = 'pcl-bar' + (p >= 100 ? ' pcl-over' : (p >= 75 ? ' pcl-warn' : ''));
        html += '<div>' +
          '<div class="wbwd-row-between" style="font-size:10.5px;margin-bottom:2px;"><span class="muted">' + esc(b.lbl) + '</span>' +
          '<span class="mono">' + fmtNum(p, 1) + '%</span></div>' +
          '<div class="' + cls + '"><i style="width:' + Math.min(100, p) + '%"></i></div>' +
        '</div>';
      });
      html += '</div>';
      return html;
    }

    function renderBudgetSection() {
      var b = state.budget;
      var pools = (b && b.physical_pools) || {};

      return [
        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Room Budget Comparison</h3>',
        '    <div class="st-section-actions">',
        '      <button type="button" class="btn st-btn small" id="wbwd-refresh-budget">Analyze</button>',
        '      <button type="button" class="btn st-btn small" id="wbwd-auto-opt">Optimize Room</button>',
        '    </div>',
        '  </div>',
        (b ? ('<div class="wbwd-meter-cols">' + renderMeterCol(b.vanilla_100) + renderMeterCol(b.snapmap_plus_pc) + '</div>')
           : '<div class="st-note">Click Analyze to inspect Vanilla 100% vs Snapmap+ PC Expanded margins.</div>'),
        '</div>',

        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Engine Pool Headroom</h3></div>',
        '  <table class="df-flat-table">',
        '    <thead><tr><th>Pool</th><th>Used</th><th>Hard Cap</th></tr></thead>',
        '    <tbody>',
        '      <tr><td>Entities</td><td class="mono">' + Number((pools.entities_16382 || {}).used || 0) + '</td><td class="mono">16,382</td></tr>',
        '      <tr><td>Render Models</td><td class="mono">' + Number((pools.render_models_16384 || {}).used || 0) + '</td><td class="mono">16,384</td></tr>',
        '      <tr><td>Dynamic Lights</td><td class="mono">' + Number((pools.render_lights_4096 || {}).used || 0) + '</td><td class="mono">4,096</td></tr>',
        '      <tr><td>Shadow Slices</td><td class="mono">' + Number((pools.shadow_slices || {}).used || 0) + '</td><td class="mono">819 OpenGL / 1,024 Vulkan</td></tr>',
        '    </tbody>',
        '  </table>',
        '</div>'
      ].join('\n');
    }

    function render() {
      var rec = state.recipe || {};
      var roomOpts = state.rooms.map(function (r) {
        return '<option value="' + esc(r.room_name) + '"' + (r.room_name === state.roomName ? ' selected' : '') + '>' + esc(r.room_name) + '</option>';
      }).join('');
      if (!roomOpts) {
        roomOpts = '<option value="' + esc(state.roomName) + '" selected>' + esc(state.roomName) + '</option>';
      }

      var tabs = [
        { id: 'pipeline',  label: 'Stages' },
        { id: 'portals',   label: 'Doorways' },
        { id: 'collision', label: 'Collision' },
        { id: 'navfog',    label: 'Nav & Fog' },
        { id: 'budget',    label: 'Budget' }
      ];
      var tabHtml = tabs.map(function (t) {
        return '<button type="button" class="tab' + (state.activeSection === t.id ? ' active' : '') + '" data-tab="' + t.id + '">' + esc(t.label) + '</button>';
      }).join('');

      var bodyHtml = '';
      if (state.activeSection === 'pipeline') bodyHtml = renderPipelineSection(rec);
      else if (state.activeSection === 'portals') bodyHtml = renderPortalsSection(rec);
      else if (state.activeSection === 'collision') bodyHtml = renderCollisionProbeSection(rec);
      else if (state.activeSection === 'navfog') bodyHtml = renderNavFogSection(rec);
      else bodyHtml = renderBudgetSection();

      el.innerHTML = [
        '<div class="wbwd-root">',
        '  <div class="st-section">',
        '    <div class="wbwd-row">',
        '      <div class="wbwd-field" style="flex:1 1 180px;">',
        '        <label for="wbwd-room-sel">Active Room Module</label>',
        '        <select id="wbwd-room-sel" class="mono">' + roomOpts + '</select>',
        '      </div>',
        '      <button type="button" class="btn st-btn primary" id="wbwd-cook-all" style="margin-top:16px;"' + (state.busy ? ' disabled' : '') + '>Cook Room</button>',
        '    </div>',
        '    <div class="st-note">' + esc(state.lastStatus) + '</div>',
        '    <div class="st-tabs" role="tablist">' + tabHtml + '</div>',
        '  </div>',
        bodyHtml,
        '</div>'
      ].join('\n');

      bindEvents();
    }

    function bindEvents() {
      var sel = el.querySelector('#wbwd-room-sel');
      if (sel) {
        sel.addEventListener('change', function () {
          state.roomName = sel.value || 'foundry_arena';
          refreshRoomState();
        });
      }
      var cookAll = el.querySelector('#wbwd-cook-all');
      if (cookAll) {
        cookAll.addEventListener('click', function () {
          callWb('cook_room', {}, 'Cooked all 6 room stages for ' + state.roomName);
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-tab]'), function (btn) {
        btn.addEventListener('click', function () {
          state.activeSection = btn.getAttribute('data-tab') || 'pipeline';
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-file]'), function (lnk) {
        lnk.addEventListener('click', function () {
          var f = lnk.getAttribute('data-file');
          if (f && api && api.openFile) api.openFile(f);
        });
      });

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

      var saveGeom = el.querySelector('#wbwd-save-geom');
      if (saveGeom) {
        saveGeom.addEventListener('click', function () {
          var sp = (el.querySelector('#wbwd-src-path') || {}).value || '';
          var su = (el.querySelector('#wbwd-src-units') || {}).value || 'doom_units';
          var sc = !!((el.querySelector('#wbwd-strip-caulk') || {}).checked);
          var sf = !!((el.querySelector('#wbwd-strip-fire') || {}).checked);
          var sk = !!((el.querySelector('#wbwd-sky-cap') || {}).checked);
          callWb('save_recipe', {
            source_path: sp,
            source_units: su,
            strip_caulk_nodraw: sc,
            strip_legacy_fire_cards: sf,
            build_open_roof_sky_cap: sk
          }, 'Saved room geometry source settings.');
        });
      }

      var addPortal = el.querySelector('#wbwd-add-portal');
      if (addPortal) {
        addPortal.addEventListener('click', function () {
          var ps = (state.recipe && state.recipe.portals_stage && Array.isArray(state.recipe.portals_stage.portals))
            ? state.recipe.portals_stage.portals.slice() : [];
          ps.push({
            id: ((el.querySelector('#wbwd-p-id') || {}).value || ('portal_' + ps.length)),
            yaw_deg: Number((el.querySelector('#wbwd-p-yaw') || {}).value || 0),
            center_xyz: parseVec3((el.querySelector('#wbwd-p-xyz') || {}).value, [768, 0, 0]),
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

      var addRule = el.querySelector('#wbwd-add-rule');
      if (addRule) {
        addRule.addEventListener('click', function () {
          var rules = (state.recipe && Array.isArray(state.recipe.surface_rules))
            ? state.recipe.surface_rules.slice() : [];
          var pat = ((el.querySelector('#wbwd-r-pat') || {}).value || '').trim();
          if (!pat) return;
          rules.push({
            id: 'rule_' + rules.length,
            match_kind: (el.querySelector('#wbwd-r-kind') || {}).value || 'material',
            pattern: pat,
            preset: (el.querySelector('#wbwd-r-preset') || {}).value || 'SHOOT_THROUGH'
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

      var fireRay = el.querySelector('#wbwd-fire-ray');
      if (fireRay) {
        fireRay.addEventListener('click', function () {
          state.probeStart = (el.querySelector('#wbwd-ray-s') || {}).value || state.probeStart;
          state.probeEnd = (el.querySelector('#wbwd-ray-e') || {}).value || state.probeEnd;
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

      var addTrav = el.querySelector('#wbwd-add-trav');
      if (addTrav) {
        addTrav.addEventListener('click', function () {
          var links = (state.recipe && state.recipe.navigation && Array.isArray(state.recipe.navigation.traversal_links))
            ? state.recipe.navigation.traversal_links.slice() : [];
          var kind = (el.querySelector('#wbwd-t-kind') || {}).value || 'climb';
          links.push({
            name: kind + '_' + links.length,
            kind: kind,
            start_xyz: parseVec3((el.querySelector('#wbwd-t-s') || {}).value, [-400, 480, 128]),
            end_xyz: parseVec3((el.querySelector('#wbwd-t-e') || {}).value, [-512, 480, 192]),
            bidirectional: true
          });
          callWb('stage_navigation', { traversal_links: links }, 'Baked AI navigation meshes.');
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('.wbwd-del-trav'), function (btn) {
        btn.addEventListener('click', function () {
          var idx = Number(btn.getAttribute('data-idx') || -1);
          var links = (state.recipe && state.recipe.navigation && Array.isArray(state.recipe.navigation.traversal_links))
            ? state.recipe.navigation.traversal_links.slice() : [];
          if (idx >= 0 && idx < links.length) {
            links.splice(idx, 1);
            callWb('stage_navigation', { traversal_links: links }, 'Removed AI link.');
          }
        });
      });

      var applyFog = el.querySelector('#wbwd-apply-fog');
      if (applyFog) {
        applyFog.addEventListener('click', function () {
          var fg = {
            enabled: true,
            fog_color_rgb: parseVec3((el.querySelector('#wbwd-fg-col') || {}).value, [0.14, 0.16, 0.20]),
            fog_density: Number((el.querySelector('#wbwd-fg-den') || {}).value || 0.0018),
            height_fog_density: Number((el.querySelector('#wbwd-fg-hden') || {}).value || 0.0045),
            inscatter_color_rgb: parseVec3((el.querySelector('#wbwd-fg-ins') || {}).value, [0.85, 0.62, 0.38]),
            skybox_linear_safe: true
          };
          callWb('stage_lighting', { fog_env: fg }, 'Baked world lighting and atmosphere.');
        });
      }

      var refBud = el.querySelector('#wbwd-refresh-budget');
      if (refBud) {
        refBud.addEventListener('click', function () {
          callWb('analyze_budget', {}, 'Updated room budget analysis.').then(function (data) {
            if (data) { state.budget = data; render(); }
          });
        });
      }

      var autoOpt = el.querySelector('#wbwd-auto-opt');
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

    refreshRoomState();
  }

  var descriptor = { mount: mountWorldDocWorkbench };
  window.DfWorkbenches.world = descriptor;
  window.DfWorkbenches.worlddoc = descriptor;
})();
