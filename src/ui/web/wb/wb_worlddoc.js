/* wb_worlddoc.js -- Phase 4 Lane 1 (p4-wb-worlddoc):
 * 6-Stage Non-Destructive WorldDoc Blueprint Room Workbench, 512x256 4-Yaw Portal Builder,
 * 0x01 Solid vs 0x18 Shoot-Through Surface Rule Table + Interactive Ballistic Raycast Tester,
 * 8-Class AAS2 Off-Mesh Traversal Linker, Volumetric Fog & Skybox Configurator, and
 * Dual-Profile (Vanilla 100% vs Snapmap+ PC Expanded) Un-Swapped 12-Counter Budget Profiler
 * with 1-Click Auto-Optimize.
 * Pure 7-bit ASCII.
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
      id: 'stage_geometry',
      title: 'Stage 1: Geometry, Scale & Sky Cap',
      desc: '52.493438x m / 1.0x u scale, caulk/fire-card strip, _sky_surface cap & material remaps',
      artifactFn: function (r) { return 'map-modules/' + r + '/_combo/_world.bmodel'; }
    },
    {
      num: 2,
      id: 'stage_portals',
      title: 'Stage 2: Playable Bounds & 4-Yaw Portals',
      desc: 'Cardinal 0/90/180/270 deg 512x256 (384x256 clear) doorway CSG & module bounds',
      artifactFn: function (r) { return 'map-modules/' + r + '.decl'; }
    },
    {
      num: 3,
      id: 'stage_collision',
      title: 'Stage 3: Multi-Mask BCM8 Collision',
      desc: '0x01 Solid vs 0x18 Shoot-Through rules, 0x9400 sanitizer & <= 928 B scratch KD-BSP',
      artifactFn: function (r) { return 'map-modules/' + r + '/_combo/world.bcm'; }
    },
    {
      num: 4,
      id: 'stage_navigation',
      title: 'Stage 4: 8-Class AAS2 & Traversals',
      desc: 'All 8 .baas_* classes (numNodes >= 2), off-mesh climb/jump/drop/vault & BFS audit',
      artifactFn: function (r) { return 'map-modules/' + r + '/' + r + '.baas_player'; }
    },
    {
      num: 5,
      id: 'stage_acoustics',
      title: 'Stage 5: Multi-Zone SND v11 .sbsp',
      desc: 'Acoustic room zones, doorway sound portals, reverb bus & gun_environment',
      artifactFn: function (r) { return 'map-modules/' + r + '/' + r + '.sbsp'; }
    },
    {
      num: 6,
      id: 'stage_lighting',
      title: 'Stage 6: Lighting, Fog & Decals',
      desc: 'OIDN/SVGF RNM + 9-band .ambientsh, volumetric fog environments/*.decl & 0.2u decals',
      artifactFn: function (r) { return 'environments/' + r + '_env.decl'; }
    }
  ];

  function ensureLocalStyles() {
    if (document.getElementById('wbwd-local-styles')) return;
    var st = document.createElement('style');
    st.id = 'wbwd-local-styles';
    st.textContent = [
      '.wbwd-root { display:flex; flex-direction:column; gap:10px; font-size:12px; color:var(--text, #e6e4e0); }',
      '.wbwd-card { padding:11px 12px; display:flex; flex-direction:column; gap:8px; background:var(--panel, var(--surface, #16161b)); border:1px solid var(--border, rgba(255,255,255,0.08)); border-radius:var(--radius-sm, 6px); }',
      '.wbwd-row { display:flex; align-items:center; gap:6px; flex-wrap:wrap; }',
      '.wbwd-row-between { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }',
      '.wbwd-stage-grid { display:grid; grid-template-columns:1fr; gap:6px; }',
      '.wbwd-stage-item { padding:8px 10px; border-radius:var(--radius-sm, 6px); background:var(--panel2, var(--bg-elev, #101014)); border:1px solid var(--border, rgba(255,255,255,0.08)); display:flex; flex-direction:column; gap:5px; }',
      '.wbwd-stage-item.done { border-color:rgba(62, 184, 114, 0.45); }',
      '.wbwd-field { display:flex; flex-direction:column; gap:3px; flex:1 1 110px; }',
      '.wbwd-field label { font-size:10px; text-transform:uppercase; letter-spacing:0.06em; color:var(--text-dim, #9e9b95); }',
      '.wbwd-input { width:100%; box-sizing:border-box; padding:5px 7px; border-radius:var(--radius-sm, 6px); border:1px solid var(--border, rgba(255,255,255,0.12)); background:var(--bg, #0c0c10); color:var(--text, #e6e4e0); font-size:11px; font-family:inherit; }',
      '.wbwd-mono { font-family:var(--mono, Consolas, monospace); font-size:11px; }',
      '.wbwd-table { width:100%; border-collapse:collapse; font-size:11px; }',
      '.wbwd-table th { text-align:left; font-size:10px; text-transform:uppercase; color:var(--text-dim, #9e9b95); padding:4px 5px; border-bottom:1px solid var(--border, rgba(255,255,255,0.08)); }',
      '.wbwd-table td { padding:4px 5px; border-bottom:1px solid rgba(255,255,255,0.04); vertical-align:middle; }',
      '.wbwd-meter-grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px; }',
      '.wbwd-bar-track { height:7px; border-radius:999px; background:rgba(255,255,255,0.08); overflow:hidden; margin-top:2px; }',
      '.wbwd-bar-fill { height:100%; border-radius:999px; transition:width 0.18s ease; background:var(--accent, #e0522a); }',
      '.wbwd-bar-fill.ok { background:var(--ok, #3eb872); }',
      '.wbwd-bar-fill.danger { background:var(--danger, #e04646); }',
      '.wbwd-link { cursor:pointer; color:var(--accent, #e0522a); text-decoration:underline; font-family:var(--mono, Consolas, monospace); font-size:10px; }',
      '.wbwd-tabbar { display:flex; gap:4px; flex-wrap:wrap; }',
      '.wbwd-tab { padding:5px 9px; border-radius:var(--radius-sm, 6px); border:1px solid var(--border, rgba(255,255,255,0.1)); background:var(--panel2, #101014); color:var(--text-dim, #9e9b95); cursor:pointer; font-size:11px; }',
      '.wbwd-tab.active { border-color:var(--accent, #e0522a); color:var(--text, #fff); font-weight:600; background:rgba(224,82,42,0.14); }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function mountWorldDocWorkbench(el, api) {
    if (!el) return;
    ensureLocalStyles();

    var state = {
      roomName: 'custom_room',
      rooms: [],
      activeSection: 'pipeline',
      busy: false,
      recipe: null,
      budget: null,
      optReport: null,
      probeStart: '-120, 0, 168',
      probeEnd: '20, 0, 168',
      probeResult: null,
      lastStatus: 'Ready - 6-Stage Non-Destructive WorldDoc Pipeline'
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
        if (api.toast) api.toast('Open a Doomforge mod workspace first.', 'warn');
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
          state.lastStatus = doneMsg || (action + ' completed.');
          if (doneMsg && api.toast) api.toast(doneMsg, 'ok');
          if (api.requestViewportRefresh) api.requestViewportRefresh();
          return refreshRoomState().then(function () { return data; });
        } else {
          var errText = (data && data.error) || (resp && resp.error) || (action + ' failed');
          state.lastStatus = 'Error: ' + errText;
          if (api.toast) api.toast(errText, 'err');
          render();
          return null;
        }
      }).catch(function (err) {
        state.busy = false;
        state.lastStatus = 'RPC error: ' + String(err);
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
          if (state.rooms.length > 0 && state.roomName === 'custom_room') {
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

    function renderMeterCard(prof) {
      if (!prof) return '<div class="wbwd-card">No budget telemetry yet.</div>';
      var bars = [
        { lbl: 'OBJECTS (Swapped: ' + (prof.objects_swapped_driver || 'KB/Ent') + ')', pct: prof.objects_pct },
        { lbl: 'MEMORY (Swapped: RM/Lights/Areas)', pct: prof.memory_pct },
        { lbl: 'NETWORK (' + prof.network_cap + ' cap)', pct: prof.network_pct },
        { lbl: 'DEMONS (' + prof.ai_cap + ' AI cap)', pct: prof.demons_pct },
        { lbl: 'DECALS (' + prof.decals_cap + ' cap)', pct: prof.decals_pct }
      ];
      var html = '<div class="wbwd-stage-item">' +
        '<div class="wbwd-row-between"><strong>' + esc(prof.profile_label) + '</strong>' +
        '<span class="st-pill">' + (prof.exceeds_100_pct ? 'OVER 100%' : 'FITS') + '</span></div>';
      bars.forEach(function (b) {
        var p = Math.max(0, Number(b.pct || 0));
        var cls = p >= 100 ? 'danger' : (p < 50 ? 'ok' : '');
        html += '<div>' +
          '<div class="wbwd-row-between" style="font-size:10px;"><span>' + esc(b.lbl) + '</span>' +
          '<span class="wbwd-mono">' + fmtNum(p, 1) + '%</span></div>' +
          '<div class="wbwd-bar-track pcl-bar"><div class="wbwd-bar-fill ' + cls + '" style="width:' + Math.min(100, p) + '%;"></div></div>' +
          '</div>';
      });
      html += '<div style="font-size:10px;color:var(--text-dim,#9e9b95);margin-top:4px;">' +
        'Un-Swapped True Memory KB: <span class="wbwd-mono">' + fmtNum(prof.true_memory_kb_pct, 1) + '%</span> | ' +
        'True Object Pools: <span class="wbwd-mono">' + fmtNum(prof.true_object_pool_pct, 1) + '%</span></div></div>';
      return html;
    }

    function renderPipelineSection(rec) {
      var completed = (rec && Array.isArray(rec.stages_completed)) ? rec.stages_completed : [false, false, false, false, false, false];
      var geom = (rec && rec.geometry) || {};
      var html = '<div class="wbwd-card st-card">' +
        '<div class="wbwd-row-between"><strong>Stage 1 Source & Scale</strong>' +
        '<span class="st-pill">' + esc(geom.source_units || 'doom_units') + '</span></div>' +
        '<div class="wbwd-row">' +
        '<div class="wbwd-field"><label>Geometry Source (.map/.obj/.glb/.fbx)</label>' +
        '<input id="wbwd-src-path" class="wbwd-input wbwd-mono" value="' + esc(geom.source_path || ('.studio/sources/rooms/' + state.roomName + '.map')) + '"/></div>' +
        '<div class="wbwd-field" style="max-width:145px;"><label>Units</label>' +
        '<select id="wbwd-src-units" class="wbwd-input">' +
        '<option value="doom_units"' + ((geom.source_units || 'doom_units') === 'doom_units' ? ' selected' : '') + '>DOOM Units (1.0x)</option>' +
        '<option value="meters"' + (geom.source_units === 'meters' ? ' selected' : '') + '>Meters (52.493438x)</option>' +
        '</select></div></div>' +
        '<div class="wbwd-row">' +
        '<label><input type="checkbox" id="wbwd-strip-caulk"' + (geom.strip_caulk_nodraw !== false ? ' checked' : '') + '/> Strip caulk/nodraw</label>' +
        '<label><input type="checkbox" id="wbwd-strip-fire"' + (geom.strip_legacy_fire_cards !== false ? ' checked' : '') + '/> Strip 2D Fire Cards -> FX</label>' +
        '<label><input type="checkbox" id="wbwd-sky-cap"' + (geom.build_open_roof_sky_cap ? ' checked' : '') + '/> Open-Roof _sky_surface Cap</label>' +
        '<button id="wbwd-save-geom" class="btn st-btn">Save Source Settings</button>' +
        '</div></div>';

      html += '<div class="wbwd-card st-card"><strong>6-Stage Non-Destructive SceneCompileWindow</strong><div class="wbwd-stage-grid">';
      STAGE_DEFS.forEach(function (sd, idx) {
        var isDone = !!completed[idx];
        var art = sd.artifactFn(state.roomName);
        html += '<div class="wbwd-stage-item' + (isDone ? ' done' : '') + '">' +
          '<div class="wbwd-row-between">' +
          '<strong>' + esc(sd.title) + '</strong>' +
          '<div class="wbwd-row">' +
          '<span class="st-pill">' + (isDone ? 'COOKED' : 'PENDING') + '</span>' +
          '<button class="btn st-btn primary wbwd-run-stage" data-stage="' + sd.num + '"' + (state.busy ? ' disabled' : '') + '>Run</button>' +
          '<button class="btn st-btn wbwd-clear-stage" data-stage="' + sd.num + '"' + (state.busy ? ' disabled' : '') + '>Clear</button>' +
          '</div></div>' +
          '<div style="font-size:11px;color:var(--text-dim,#9e9b95);">' + esc(sd.desc) + '</div>' +
          '<div><span class="wbwd-link wbwd-open-file" data-file="' + esc(art) + '">' + esc(art) + '</span></div>' +
          '</div>';
      });
      html += '</div></div>';
      return html;
    }

    function renderPortalsSection(rec) {
      var ps = (rec && rec.portals_stage) || {};
      var portals = Array.isArray(ps.portals) ? ps.portals : [];
      var rows = portals.map(function (p, idx) {
        return '<tr>' +
          '<td class="wbwd-mono">' + esc(p.id || ('portal_' + idx)) + '</td>' +
          '<td class="wbwd-mono">' + Number(p.yaw_deg || 0) + ' deg</td>' +
          '<td class="wbwd-mono">' + esc(fmtVec3(p.center_xyz)) + '</td>' +
          '<td class="wbwd-mono">' + fmtNum(p.frame_width || 512, 0) + 'x' + fmtNum(p.height || 256, 0) + ' (' + fmtNum(p.clear_width || 384, 0) + ' clear)</td>' +
          '<td>' + (p.cut_csg !== false ? 'CSG Cut' : 'Frame Only') + '</td>' +
          '<td><button class="btn st-btn wbwd-del-portal" data-idx="' + idx + '">Remove</button></td>' +
          '</tr>';
      }).join('');

      return '<div class="wbwd-card st-card">' +
        '<div class="wbwd-row-between"><strong>512x256 Cardinal 4-Yaw Doorway CSG Portal Builder</strong>' +
        '<span class="st-pill">' + portals.length + ' Portals</span></div>' +
        '<table class="wbwd-table"><thead><tr><th>ID</th><th>Yaw</th><th>Center XYZ</th><th>Aperture</th><th>CSG</th><th></th></tr></thead>' +
        '<tbody>' + (rows || '<tr><td colspan="6" style="color:var(--text-dim,#9e9b95);">No portals authored yet.</td></tr>') + '</tbody></table>' +
        '<div class="wbwd-row">' +
        '<div class="wbwd-field"><label>Portal ID</label><input id="wbwd-p-id" class="wbwd-input wbwd-mono" value="portal_east"/></div>' +
        '<div class="wbwd-field"><label>Cardinal Yaw</label><select id="wbwd-p-yaw" class="wbwd-input">' +
        '<option value="0">0 deg - East (+X)</option>' +
        '<option value="90">90 deg - North (+Y)</option>' +
        '<option value="180">180 deg - West (-X)</option>' +
        '<option value="270">270 deg - South (-Y)</option>' +
        '</select></div>' +
        '<div class="wbwd-field"><label>Center XYZ</label><input id="wbwd-p-xyz" class="wbwd-input wbwd-mono" value="768, 0, 0"/></div>' +
        '<button id="wbwd-add-portal" class="btn st-btn primary">Add & Run Stage 2</button>' +
        '</div></div>';
    }

    function renderCollisionProbeSection(rec) {
      var rules = (rec && Array.isArray(rec.surface_rules)) ? rec.surface_rules : [];
      var rrows = rules.map(function (r, idx) {
        return '<tr>' +
          '<td>' + esc(r.match_kind || 'material') + '</td>' +
          '<td class="wbwd-mono">' + esc(r.pattern) + '</td>' +
          '<td><span class="st-pill">' + esc(r.preset) + ' (' + fmtHexMask(r.contents_mask) + ')</span></td>' +
          '<td>' + (r.floor_support ? 'Yes' : 'Auto') + '</td>' +
          '<td><button class="btn st-btn wbwd-del-rule" data-idx="' + idx + '">Remove</button></td>' +
          '</tr>';
      }).join('');

      var pr = state.probeResult;
      var probeHtml = '';
      if (pr) {
        probeHtml = '<div class="wbwd-stage-item" style="margin-top:6px;">' +
          '<div class="wbwd-row-between">' +
          '<span>Bullets / Hitscan LOS (0x01): <strong style="color:' + (pr.blocks_bullets_los ? 'var(--danger,#e04646)' : 'var(--ok,#3eb872)') + ';">' +
          (pr.blocks_bullets_los ? 'BLOCKED' : 'SHOOT-THROUGH PASS') + '</strong></span>' +
          '<span>Player (0x09): <strong>' + (pr.blocks_player ? 'BLOCKED' : 'PASS') + '</strong></span>' +
          '<span>AI (0x11): <strong>' + (pr.blocks_ai ? 'BLOCKED' : 'PASS') + '</strong></span>' +
          '</div>' +
          '<div class="wbwd-mono" style="font-size:11px;color:var(--text-dim,#9e9b95);">' +
          'Hit Mask: ' + fmtHexMask(pr.hit_mask) + ' | Hit Pos: [' + fmtVec3(pr.hit_pos) + '] | Hits: ' + Number(pr.hit_count || 0) +
          '</div></div>';
      }

      return '<div class="wbwd-card st-card">' +
        '<div class="wbwd-row-between"><strong>0x01 Solid vs 0x18 Shoot-Through Surface Rules</strong>' +
        '<span class="st-pill">' + rules.length + ' Rules (Survives Re-Import)</span></div>' +
        '<table class="wbwd-table"><thead><tr><th>Match</th><th>Pattern</th><th>BCM8 Mask</th><th>Floor</th><th></th></tr></thead>' +
        '<tbody>' + (rrows || '<tr><td colspan="5" style="color:var(--text-dim,#9e9b95);">Default 0x01 Solid on opaque geometry. Add 0x18 Shoot-Through rules for railings/bars/grates.</td></tr>') + '</tbody></table>' +
        '<div class="wbwd-row">' +
        '<div class="wbwd-field" style="max-width:110px;"><label>Match Kind</label><select id="wbwd-r-kind" class="wbwd-input">' +
        '<option value="material">material</option><option value="mesh">mesh</option><option value="collection">collection</option><option value="any">any</option></select></div>' +
        '<div class="wbwd-field"><label>Pattern</label><input id="wbwd-r-pat" class="wbwd-input wbwd-mono" value="iron_bar_railing"/></div>' +
        '<div class="wbwd-field"><label>Preset</label><select id="wbwd-r-preset" class="wbwd-input">' +
        '<option value="SHOOT_THROUGH">0x18 Shoot-Through (Clears 0x01)</option>' +
        '<option value="SOLID">0x01 Solid World</option>' +
        '<option value="MONSTER_CLIP">0x10 Monster Clip</option>' +
        '<option value="FLIGHT_VOLUME">0x4000 Flight Volume</option>' +
        '<option value="VISUAL_ONLY">0x00 Visual Only</option>' +
        '</select></div>' +
        '<button id="wbwd-add-rule" class="btn st-btn primary">Paint Rule & Cook BCM8</button>' +
        '</div></div>' +
        '<div class="wbwd-card st-card">' +
        '<strong>Interactive 3D Ballistic vs Actor Raycast Probe</strong>' +
        '<div class="wbwd-row">' +
        '<div class="wbwd-field"><label>Ray Start XYZ</label><input id="wbwd-ray-s" class="wbwd-input wbwd-mono" value="' + esc(state.probeStart) + '"/></div>' +
        '<div class="wbwd-field"><label>Ray End XYZ</label><input id="wbwd-ray-e" class="wbwd-input wbwd-mono" value="' + esc(state.probeEnd) + '"/></div>' +
        '<button id="wbwd-fire-ray" class="btn st-btn primary">Fire Raycast Probe</button>' +
        '</div>' + probeHtml + '</div>';
    }

    function renderNavFogSection(rec) {
      var nav = (rec && rec.navigation) || {};
      var links = Array.isArray(nav.traversal_links) ? nav.traversal_links : [];
      var fg = (rec && rec.lighting_budget && rec.lighting_budget.fog_env) || {};

      var lrows = links.map(function (l, idx) {
        return '<tr>' +
          '<td class="wbwd-mono">' + esc(l.name) + '</td>' +
          '<td><span class="st-pill">' + esc(l.kind) + '</span></td>' +
          '<td class="wbwd-mono">' + esc(fmtVec3(l.start_xyz)) + '</td>' +
          '<td class="wbwd-mono">' + esc(fmtVec3(l.end_xyz)) + '</td>' +
          '<td>' + (l.bidirectional ? 'Bi-Dir' : 'One-Way') + '</td>' +
          '<td><button class="btn st-btn wbwd-del-trav" data-idx="' + idx + '">Remove</button></td>' +
          '</tr>';
      }).join('');

      return '<div class="wbwd-card st-card">' +
        '<div class="wbwd-row-between"><strong>8-Class AAS2 Off-Mesh Traversal Linker</strong>' +
        '<span class="st-pill">monster16..256 + player + botplayer</span></div>' +
        '<table class="wbwd-table"><thead><tr><th>Name</th><th>Kind</th><th>Start XYZ</th><th>End XYZ</th><th>Dir</th><th></th></tr></thead>' +
        '<tbody>' + (lrows || '<tr><td colspan="6" style="color:var(--text-dim,#9e9b95);">No off-mesh traversal links authored.</td></tr>') + '</tbody></table>' +
        '<div class="wbwd-row">' +
        '<div class="wbwd-field"><label>Kind</label><select id="wbwd-t-kind" class="wbwd-input">' +
        '<option value="climb">climb</option><option value="jump">jump</option><option value="drop">drop</option><option value="barricade_vault">barricade_vault</option></select></div>' +
        '<div class="wbwd-field"><label>Start XYZ</label><input id="wbwd-t-s" class="wbwd-input wbwd-mono" value="-400, 480, 128"/></div>' +
        '<div class="wbwd-field"><label>End XYZ</label><input id="wbwd-t-e" class="wbwd-input wbwd-mono" value="-512, 480, 192"/></div>' +
        '<button id="wbwd-add-trav" class="btn st-btn primary">Add Link & Bake 8 AAS</button>' +
        '</div></div>' +
        '<div class="wbwd-card st-card">' +
        '<div class="wbwd-row-between"><strong>Volumetric Height / Inscatter Fog (environments/*.decl)</strong>' +
        '<span class="wbwd-link wbwd-open-file" data-file="' + esc('environments/' + state.roomName + '_env.decl') + '">Open Env Decl</span></div>' +
        '<div class="wbwd-row">' +
        '<div class="wbwd-field"><label>Fog Color RGB</label><input id="wbwd-fg-col" class="wbwd-input wbwd-mono" value="' + esc(fmtVec3(fg.fog_color_rgb || [0.14, 0.16, 0.20])) + '"/></div>' +
        '<div class="wbwd-field"><label>Fog Density</label><input id="wbwd-fg-den" class="wbwd-input wbwd-mono" value="' + esc(fg.fog_density != null ? fg.fog_density : 0.0018) + '"/></div>' +
        '<div class="wbwd-field"><label>Height Fog Density</label><input id="wbwd-fg-hden" class="wbwd-input wbwd-mono" value="' + esc(fg.height_fog_density != null ? fg.height_fog_density : 0.0045) + '"/></div>' +
        '<div class="wbwd-field"><label>Inscatter RGB</label><input id="wbwd-fg-ins" class="wbwd-input wbwd-mono" value="' + esc(fmtVec3(fg.inscatter_color_rgb || [0.85, 0.62, 0.38])) + '"/></div>' +
        '<button id="wbwd-apply-fog" class="btn st-btn primary">Bake Lighting & Fog</button>' +
        '</div></div>';
    }

    function renderBudgetSection() {
      var b = state.budget;
      if (!b) return '<div class="wbwd-card st-card">Run Budget Analysis to inspect 12-counter accounting.</div>';
      var pools = b.physical_pools || {};
      var c12 = b.counters_12 || {};
      var misses = Array.isArray(b.sh_bt_miss_entities) ? b.sh_bt_miss_entities : [];

      var optHtml = '';
      if (state.optReport && state.optReport.before && state.optReport.after) {
        var bf = state.optReport.before.vanilla_100 || {};
        var af = state.optReport.after.vanilla_100 || {};
        var ops = state.optReport.optimizations_applied || {};
        optHtml = '<div class="wbwd-stage-item done">' +
          '<strong>1-Click Auto-Optimization Receipt</strong>' +
          '<div class="wbwd-mono" style="font-size:11px;">' +
          'Vanilla OBJECTS: ' + fmtNum(bf.objects_pct, 1) + '% -> ' + fmtNum(af.objects_pct, 1) + '% | ' +
          'NETWORK: ' + fmtNum(bf.network_pct, 1) + '% -> ' + fmtNum(af.network_pct, 1) + '% | ' +
          'Lights->Static: ' + Number(ops.lights_promoted_to_static || 0) + ', ' +
          'Props Fused: ' + Number(ops.props_fused_into_bmodel || 0) + ', ' +
          'SH_BT_MISS Fixed: ' + Number(ops.sh_bt_miss_templates_generated || 0) + ', ' +
          'Vistas Decimated: ' + Number(ops.distant_vista_meshes_decimated || 0) +
          '</div></div>';
      }

      return '<div class="wbwd-card st-card">' +
        '<div class="wbwd-row-between">' +
        '<strong>Un-Swapped 12-Counter SnapMap 5-Meter Budget Profiler</strong>' +
        '<div class="wbwd-row">' +
        '<button id="wbwd-refresh-budget" class="btn st-btn">Analyze</button>' +
        '<button id="wbwd-auto-opt" class="btn st-btn primary">1-Click Auto-Optimize Room</button>' +
        '</div></div>' +
        optHtml +
        '<div class="wbwd-meter-grid">' +
        renderMeterCard(b.vanilla_100) +
        renderMeterCard(b.snapmap_plus_pc) +
        '</div>' +
        '<div class="wbwd-stage-item">' +
        '<strong>True Physical Engine Hard-Pool Margins (Build 13954591)</strong>' +
        '<div class="wbwd-row wbwd-mono" style="font-size:11px;justify-content:space-between;">' +
        '<span>Entities: ' + Number((pools.entities_16382 || {}).used || 0) + ' / 16,382</span>' +
        '<span>RenderModels: ' + Number((pools.render_models_16384 || {}).used || 0) + ' / 16,384</span>' +
        '<span>RenderLights: ' + Number((pools.render_lights_4096 || {}).used || 0) + ' / 4,096</span>' +
        '<span>Shadow Slices: ' + Number((pools.shadow_slices || {}).used || 0) + ' / 256 (819 GL / 1024 VK)</span>' +
        '</div>' +
        '<div class="wbwd-mono" style="font-size:10px;color:var(--text-dim,#9e9b95);">' +
        '12 Counters: renderKB=' + Number(c12.renderKB || 0) + ', collisionKB=' + Number(c12.collisionKB || 0) +
        ', generalKB=' + Number(c12.generalKB || 0) + ', network=' + Number(c12.network || 0) +
        ', worldAreas=' + Number(c12.worldAreas || 0) + ', thinks=' + Number(c12.thinks || 0) +
        '</div>' +
        (misses.length > 0
          ? '<div style="color:var(--danger,#e04646);font-size:11px;">SH_BT_MISS Leaks: ' + misses.length +
            ' embedded entities burning +1 network each (click 1-Click Auto-Optimize to synthesize networkStatic templates).</div>'
          : '<div style="color:var(--ok,#3eb872);font-size:11px;">0 SH_BT_MISS palette leaks detected.</div>') +
        '</div></div>';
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
        { id: 'pipeline',  label: '6-Stage Pipeline' },
        { id: 'portals',   label: '4-Yaw Portals' },
        { id: 'collision', label: '0x01/0x18 & Raycast' },
        { id: 'navfog',    label: 'AAS2 & Volumetric Fog' },
        { id: 'budget',    label: '12-Counter Budget' }
      ];
      var tabHtml = tabs.map(function (t) {
        return '<button class="wbwd-tab' + (state.activeSection === t.id ? ' active' : '') + '" data-tab="' + t.id + '">' + esc(t.label) + '</button>';
      }).join('');

      var bodyHtml = '';
      if (state.activeSection === 'pipeline') bodyHtml = renderPipelineSection(rec);
      else if (state.activeSection === 'portals') bodyHtml = renderPortalsSection(rec);
      else if (state.activeSection === 'collision') bodyHtml = renderCollisionProbeSection(rec);
      else if (state.activeSection === 'navfog') bodyHtml = renderNavFogSection(rec);
      else bodyHtml = renderBudgetSection();

      el.innerHTML = '<div class="wbwd-root">' +
        '<div class="wbwd-card st-card">' +
        '<div class="wbwd-row-between">' +
        '<div><strong>WorldDoc Blueprint Room Workbench</strong>' +
        '<div style="font-size:10px;color:var(--text-dim,#9e9b95);">' + esc(state.lastStatus) + '</div></div>' +
        '<div class="wbwd-row">' +
        '<select id="wbwd-room-sel" class="wbwd-input wbwd-mono" style="width:150px;">' + roomOpts + '</select>' +
        '<button id="wbwd-cook-all" class="btn st-btn primary"' + (state.busy ? ' disabled' : '') + '>Cook All 6 Stages</button>' +
        '</div></div>' +
        '<div class="wbwd-tabbar">' + tabHtml + '</div>' +
        '</div>' +
        bodyHtml +
        '</div>';

      bindEvents();
    }

    function bindEvents() {
      var sel = el.querySelector('#wbwd-room-sel');
      if (sel) {
        sel.addEventListener('change', function () {
          state.roomName = sel.value || 'custom_room';
          refreshRoomState();
        });
      }
      var cookAll = el.querySelector('#wbwd-cook-all');
      if (cookAll) {
        cookAll.addEventListener('click', function () {
          callWb('cook_room', {}, 'Cooked all 6 WorldDoc stages for ' + state.roomName);
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('.wbwd-tab'), function (btn) {
        btn.addEventListener('click', function () {
          state.activeSection = btn.getAttribute('data-tab') || 'pipeline';
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('.wbwd-open-file'), function (lnk) {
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
          callWb('clear_stage', { stage: st }, 'Stage ' + st + ' cleared.');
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
          }, 'Saved Stage 1 geometry settings.');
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
          callWb('stage_portals', { portals: ps }, 'Updated 4-yaw doorway portals.');
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('.wbwd-del-portal'), function (btn) {
        btn.addEventListener('click', function () {
          var idx = Number(btn.getAttribute('data-idx') || -1);
          var ps = (state.recipe && state.recipe.portals_stage && Array.isArray(state.recipe.portals_stage.portals))
            ? state.recipe.portals_stage.portals.slice() : [];
          if (idx >= 0 && idx < ps.length) {
            ps.splice(idx, 1);
            callWb('stage_portals', { portals: ps }, 'Removed portal.');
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
          callWb('stage_collision', { surface_rules: rules }, 'Applied surface rule & cooked BCM8.');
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
          callWb('probe_raycast', { start_xyz: s, end_xyz: e }, 'Executed 3D BCM8 raycast probe.').then(function (data) {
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
          callWb('stage_navigation', { traversal_links: links }, 'Baked all 8 AAS2 classes with off-mesh traversal.');
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('.wbwd-del-trav'), function (btn) {
        btn.addEventListener('click', function () {
          var idx = Number(btn.getAttribute('data-idx') || -1);
          var links = (state.recipe && state.recipe.navigation && Array.isArray(state.recipe.navigation.traversal_links))
            ? state.recipe.navigation.traversal_links.slice() : [];
          if (idx >= 0 && idx < links.length) {
            links.splice(idx, 1);
            callWb('stage_navigation', { traversal_links: links }, 'Removed traversal link.');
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
          callWb('stage_lighting', { fog_env: fg }, 'Baked world lighting & volumetric fog environment.');
        });
      }

      var refBud = el.querySelector('#wbwd-refresh-budget');
      if (refBud) {
        refBud.addEventListener('click', function () {
          callWb('analyze_budget', {}, 'Updated 12-counter budget analysis.').then(function (data) {
            if (data) { state.budget = data; render(); }
          });
        });
      }

      var autoOpt = el.querySelector('#wbwd-auto-opt');
      if (autoOpt) {
        autoOpt.addEventListener('click', function () {
          callWb('auto_optimize_budget', {}, '1-Click Budget Auto-Optimization complete.').then(function (data) {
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
