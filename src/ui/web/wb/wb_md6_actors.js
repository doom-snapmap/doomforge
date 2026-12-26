/* wb_md6_actors.js -- Actors, Hit Zones, Ragdoll Physics, and Animations Workbench.
 * Pure 7-bit ASCII. Styled strictly with studio.css tokens (zero hardcoded hex colors,
 * flat hairline .st-section hierarchy, single primary CTA per view).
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

  function fmtVec3(arr) {
    if (!Array.isArray(arr) || arr.length < 3) return '0, 0, 0';
    return Number(arr[0] || 0).toFixed(1) + ', ' +
           Number(arr[1] || 0).toFixed(1) + ', ' +
           Number(arr[2] || 0).toFixed(1);
  }

  function parseVec3(str, fallback) {
    var parts = String(str || '').split(/[\s,]+/).filter(Boolean).map(Number);
    if (parts.length >= 3 && parts.every(Number.isFinite)) {
      return [parts[0], parts[1], parts[2]];
    }
    return fallback || [0, 0, 0];
  }

  var STAGE_TABS = [
    { id: 'rig',     label: 'Rig & Mesh' },
    { id: 'sockets', label: 'Sockets' },
    { id: 'wounds',  label: 'Hit Zones' },
    { id: 'ragdoll', label: 'Ragdoll' },
    { id: 'anims',   label: 'Animations' }
  ];

  function ensureLocalStyles() {
    if (document.getElementById('wbmd6-local-styles')) return;
    var st = document.createElement('style');
    st.id = 'wbmd6-local-styles';
    st.textContent = [
      '.wbmd6-root { display:flex; flex-direction:column; min-width:0; color:var(--text); }',
      '.wbmd6-row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }',
      '.wbmd6-row-between { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }',
      '.wbmd6-grid-2 { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; }',
      '.wbmd6-grid-3 { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:8px; }',
      '.wbmd6-field { display:flex; flex-direction:column; gap:3px; flex:1 1 120px; min-width:0; }',
      '.wbmd6-field label { font-size:11px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }',
      '.wbmd6-field input, .wbmd6-field select { width:100%; height:26px; }',
      '.wbmd6-metrics { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:10px; padding:6px 0 2px; border-top:1px solid var(--border); border-bottom:1px solid var(--border); font-variant-numeric:tabular-nums; }',
      '.wbmd6-metric { display:flex; flex-direction:column; gap:1px; }',
      '.wbmd6-metric strong { font-size:12.5px; font-weight:600; color:var(--text); font-family:Consolas, "Courier New", monospace; }',
      '.wbmd6-metric span { font-size:10.5px; color:var(--muted); }',
      '.wbmd6-xray-bar { height:6px; border-radius:999px; background:var(--border); overflow:hidden; }',
      '.wbmd6-xray-fill { height:100%; background:var(--accent); transition:width 0.2s ease; }',
      '.wbmd6-xray-fill.bad { background:var(--danger); }'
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

  function mountMd6Workbench(el, api) {
    if (!el) return;
    ensureLocalStyles();

    var state = {
      actorName: 'sentinel_demon',
      actors: [],
      activeTab: 'rig',
      busy: false,
      inspect: null,
      recipe: null,
      lastStatus: 'Ready to import, tune, and cook custom characters or demons.'
    };

    function unwrapResult(resp) {
      if (!resp) return null;
      if (resp.data && resp.data.result) return resp.data.result;
      if (resp.result) return resp.result;
      return resp.data || resp;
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
      var payload = Object.assign({ actor_name: state.actorName }, params || {});
      return api.callWorkbench('md6', action, payload).then(function (resp) {
        state.busy = false;
        var res = unwrapResult(resp);
        if (isOk(resp)) {
          state.lastStatus = doneMsg || 'Actor updated.';
          if (doneMsg && api.toast) api.toast(doneMsg, 'ok');
          if (api.requestViewportRefresh) api.requestViewportRefresh();
          return refreshActorState().then(function () { return res; });
        } else {
          var errText = (resp && (resp.error || (resp.data && resp.data.error))) || (action + ' failed');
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

    function refreshActorState() {
      if (!api || !api.callWorkbench || !api.getModDir || !api.getModDir()) {
        render();
        return Promise.resolve();
      }
      return api.callWorkbench('md6', 'list_actors', {}).then(function (lresp) {
        var lres = unwrapResult(lresp);
        if (lres && Array.isArray(lres.actors)) {
          state.actors = lres.actors;
          if (state.actors.length > 0 && state.actors.indexOf(state.actorName) < 0) {
            state.actorName = state.actors[0];
          }
        }
        return api.callWorkbench('md6', 'inspect_actor', { actor_name: state.actorName });
      }).then(function (resp) {
        var res = unwrapResult(resp);
        if (res) {
          state.inspect = res;
          if (res.recipe) {
            state.recipe = res.recipe;
            if (res.recipe.actor_name) state.actorName = res.recipe.actor_name;
          }
        }
        render();
      }).catch(function () {
        render();
      });
    }

    function renderRigTab(rec, insp) {
      var rigCfg = (rec && rec.rig) || {};
      var jb = (rec && rec.joint_budget) || {};
      var eb = (rec && rec.editor_bounds) || {};
      var nj = insp ? Number(insp.joint_count || 0) : 0;
      var submeshes = (insp && Array.isArray(insp.submeshes)) ? insp.submeshes : [];

      return [
        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Skeleton &amp; Mesh Source</h3>',
        '    <button type="button" class="st-link mono" data-open="entities/' + esc(state.actorName) + '.decl">entities/' + esc(state.actorName) + '.decl</button>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field" style="flex:2 1 200px;">',
        '      <label for="wbmd6-src-path">Model File (.glb, .gltf, .fbx)</label>',
        '      <input id="wbmd6-src-path" class="mono" type="text" placeholder=".studio/sources/models/actor.glb" value="' + esc(rigCfg.source_path || '') + '">',
        '    </div>',
        '    <div class="wbmd6-field" style="flex:0 0 84px;">',
        '      <label for="wbmd6-src-scale">Import Scale</label>',
        '      <input id="wbmd6-src-scale" class="mono" type="number" step="0.01" value="' + esc(rigCfg.import_scale || 1.0) + '">',
        '    </div>',
        '  </div>',
        '  <div class="wbmd6-metrics">',
        '    <div class="wbmd6-metric"><strong>' + nj + ' / 248</strong><span>Skinned Joints</span></div>',
        '    <div class="wbmd6-metric"><strong>' + (insp ? Number(insp.total_verts || 0) : 0) + '</strong><span>Vertices (' + submeshes.length + ' surfaces)</span></div>',
        '    <div class="wbmd6-metric"><strong>' + (insp ? fmtVec3(insp.aabb_max) : '0, 0, 0') + '</strong><span>Bounds Max (units)</span></div>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <button type="button" class="btn st-btn" data-act="ingest_rig">Import Rig</button>',
        '    <button type="button" class="btn st-btn" data-act="fold_joint_budget">Trim Helper Bones</button>',
        '  </div>',
        toggleRowHtml('wbmd6-fold-helpers', 'Fold leaf helper and twist bones automatically', jb.fold_leaf_helpers !== false),
        toggleRowHtml('wbmd6-simd24', 'Pad small rigs to hardware SIMD bone count', jb.enforce_simd_24 !== false),
        '  <input type="hidden" id="wbmd6-max-joints" value="' + esc(jb.max_joints || 248) + '">',
        '</div>',

        '<div class="st-section">',
        '  <div class="st-section-head"><h3 class="st-section-title">Toybox Display &amp; Selection Bounds</h3></div>',
        '  <div class="wbmd6-grid-2">',
        '    <div class="wbmd6-field"><label for="wbmd6-eb-name">Toybox Name</label><input id="wbmd6-eb-name" type="text" value="' + esc(eb.display_name || state.actorName) + '"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-eb-cat">Toybox Category</label><input id="wbmd6-eb-cat" type="text" value="' + esc(eb.editor_category || 'Demons/Custom') + '"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-eb-sfx">Preview Sound</label><input id="wbmd6-eb-sfx" class="mono" type="text" value="' + esc(eb.preview_sfx || 'play_hellknight_alert') + '"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-eb-pad">Bounds Padding (units)</label><input id="wbmd6-eb-pad" class="mono" type="number" step="0.25" value="' + esc(eb.padding != null ? eb.padding : 0.5) + '"></div>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <button type="button" class="btn st-btn" data-act="fit_editor_bounds">Fit Selection Bounds</button>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderSocketsTab(rec) {
      var sc = (rec && rec.sockets) || {};
      var items = Array.isArray(sc.items) ? sc.items : [];
      var rows = items.map(function (s, idx) {
        return '<tr>' +
          '<td class="mono">' + esc(s.name) + '</td>' +
          '<td class="mono">' + esc(s.joint) + '</td>' +
          '<td class="mono">' + esc(fmtVec3(s.origin)) + '</td>' +
          '<td><button type="button" class="btn st-btn small danger" data-del-sock="' + idx + '">Remove</button></td>' +
          '</tr>';
      }).join('');

      return [
        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Attachment Sockets</h3>',
        '    <span class="st-note">Mirrored to SnapMap editor preview mesh</span>',
        '  </div>',
        '  <table class="df-flat-table">',
        '    <thead><tr><th>Socket Name</th><th>Parent Bone</th><th>Offset (X, Y, Z)</th><th></th></tr></thead>',
        '    <tbody>' + (rows || '<tr><td colspan="4" class="muted">Default sockets are generated on cook.</td></tr>') + '</tbody>',
        '  </table>',
        '  <div class="wbmd6-grid-3">',
        '    <div class="wbmd6-field"><label for="wbmd6-sock-name">Socket Name</label><input id="wbmd6-sock-name" class="mono" type="text" placeholder="tag_fx_eyes"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-sock-joint">Parent Bone</label><input id="wbmd6-sock-joint" class="mono" type="text" placeholder="head"></div>',
        '    <div class="wbmd6-field"><label for="wbmd6-sock-off">Offset</label><input id="wbmd6-sock-off" class="mono" type="text" value="3, 0, 2"></div>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <button type="button" class="btn st-btn" data-act="add_socket">Add Socket</button>',
        '    <button type="button" class="btn st-btn" data-act="set_sockets">Sync Sockets</button>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderWoundsTab(rec) {
      var wc = (rec && rec.wounds) || {};
      var spheres = Array.isArray(wc.spheres) ? wc.spheres : [];
      var hgs = Array.isArray(wc.hit_groups) ? wc.hit_groups : [];
      var xr = wc.headshot_xray || {};
      var ratioPct = Math.min(100, Math.round(Number(xr.occlusion_ratio || 0) * 1000) / 10);
      var xPass = xr.executed ? !!xr.passed : true;

      var hgRows = hgs.map(function (h) {
        return '<tr>' +
          '<td class="mono">' + esc(h.name) + '</td>' +
          '<td class="mono">' + esc(h.joint) + '</td>' +
          '<td class="mono">' + Number(h.radius || 0).toFixed(1) + '</td>' +
          '<td class="mono">' + Number(h.damage_scale || 1).toFixed(2) + 'x</td>' +
          '</tr>';
      }).join('');

      return [
        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Hit Zones, Gore Volumes &amp; Headshot Check</h3>',
        (!xPass ? '<span class="st-pill danger">Occluded ' + ratioPct + '%</span>' : '<span class="st-note">' + (spheres.length || 20) + ' wound volumes</span>'),
        '  </div>',
        '  <div class="wbmd6-xray-bar"><div class="wbmd6-xray-fill' + (xPass ? '' : ' bad') + '" style="width:' + Math.max(4, 100 - ratioPct) + '%;"></div></div>',
        '  <div class="wbmd6-row">',
        '    <button type="button" class="btn st-btn" data-act="xray_scan">Check Headshot Line-of-Sight</button>',
        '    <button type="button" class="btn st-btn" data-act="xray_autotune">Auto-Tune Hitboxes</button>',
        '    <button type="button" class="btn st-btn" data-act="author_wounds">Write Hit Zones</button>',
        '  </div>',
        '  <table class="df-flat-table">',
        '    <thead><tr><th>Hit Zone</th><th>Bone</th><th>Radius</th><th>Damage</th></tr></thead>',
        '    <tbody>' + (hgRows || '<tr><td colspan="4" class="muted">Click Write Hit Zones or Cook Actor to generate hit groups.</td></tr>') + '</tbody>',
        '  </table>',
        '</div>'
      ].join('\n');
    }

    function renderRagdollTab(rec) {
      var af = (rec && rec.ragdoll_af) || {};
      var bodies = Array.isArray(af.bodies) ? af.bodies : [];
      var cons = Array.isArray(af.constraints) ? af.constraints : [];

      return [
        '<div class="st-section">',
        '  <div class="st-section-head">',
        '    <h3 class="st-section-title">Ragdoll Physics</h3>',
        '    <span class="st-note">' + bodies.length + ' bodies, ' + cons.length + ' joints</span>',
        '  </div>',
        '  <p class="st-note">Builds articulated ragdoll physics directly from the actor skeleton with safe hinge axes and joint anchor limits.</p>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field" style="max-width:180px;"><label for="wbmd6-af-mass">Total Mass (kg)</label><input id="wbmd6-af-mass" class="mono" type="number" step="5" value="' + esc(af.total_mass || 180) + '"></div>',
        '    <button type="button" class="btn st-btn" data-act="build_ragdoll_af" style="margin-top:16px;">Generate Ragdoll</button>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderAnimsTab(rec) {
      var aw = (rec && rec.animweb) || {};
      var sy = (rec && rec.sync_interactions) || {};
      var interactions = Array.isArray(sy.interactions) ? sy.interactions : [];
      var sy0 = interactions[0] || {};
      var evc = (rec && rec.anim_events) || {};
      var events = Array.isArray(evc.events) ? evc.events : [];

      var evRows = events.map(function (e, idx) {
        return '<tr>' +
          '<td class="mono">' + esc(e.anim_alias) + '</td>' +
          '<td class="mono">' + Number(e.clamped_frame || 0) + '</td>' +
          '<td class="mono">' + esc(e.command) + '</td>' +
          '<td class="mono">' + esc(e.arg || '') + '</td>' +
          '<td><button type="button" class="btn st-btn small danger" data-del-ev="' + idx + '">Remove</button></td>' +
          '</tr>';
      }).join('');

      return [
        '<div class="st-section">',
          '<div class="st-section-head"><h3 class="st-section-title">Pain, Stagger &amp; Glory Kills</h3></div>',
          '<div class="wbmd6-grid-2">',
            '<div class="wbmd6-field"><label for="wbmd6-aw-policy">Pain Behavior</label><input id="wbmd6-aw-policy" class="mono" type="text" value="' + esc(aw.pain_policy || 'PAIN_STAGGER_VULNERABLE') + '"></div>',
            '<div class="wbmd6-field"><label for="wbmd6-aw-gk-ratio">Stagger Health Threshold</label><input id="wbmd6-aw-gk-ratio" class="mono" type="number" step="0.02" value="' + esc(aw.sync_death_health_ratio || 0.28) + '"></div>',
          '</div>',
          toggleRowHtml('wbmd6-aw-strip-dizzy', 'Suppress overhead dizzy stars on regular gunfire', aw.strip_eternal_dizzy_fx !== false),
          '<div class="wbmd6-grid-3">',
            '<div class="wbmd6-field"><label for="wbmd6-sy-app">Takedown Angle</label><input id="wbmd6-sy-app" class="mono" type="text" value="' + esc(sy0.approach || 'front') + '"></div>',
            '<div class="wbmd6-field"><label for="wbmd6-sy-dist">Sync Distance</label><input id="wbmd6-sy-dist" class="mono" type="number" value="' + esc(sy0.sync_distance || 72) + '"></div>',
            '<div class="wbmd6-field"><label for="wbmd6-sy-yaw">Victim Yaw (deg)</label><input id="wbmd6-sy-yaw" class="mono" type="number" value="' + esc(sy0.victim_yaw_deg != null ? sy0.victim_yaw_deg : 180) + '"></div>',
          '</div>',
          '<div class="wbmd6-row">',
            '<button type="button" class="btn st-btn" data-act="build_animweb">Update State Graph</button>',
            '<button type="button" class="btn st-btn" data-act="author_sync_interaction">Write Glory Kill</button>',
          '</div>',
        '</div>',

        '<div class="st-section">',
          '<div class="st-section-head"><h3 class="st-section-title">Animation Frame Events</h3></div>',
          '<table class="df-flat-table">',
            '<thead><tr><th>Clip</th><th>Frame</th><th>Event</th><th>Parameter</th><th></th></tr></thead>',
            '<tbody>' + (evRows || '<tr><td colspan="5" class="muted">No custom frame events added.</td></tr>') + '</tbody>',
          '</table>',
          '<div class="wbmd6-grid-2">',
            '<div class="wbmd6-field"><label for="wbmd6-ev-alias">Clip Name</label><input id="wbmd6-ev-alias" class="mono" type="text" value="idle"></div>',
            '<div class="wbmd6-field"><label for="wbmd6-ev-frame">Frame</label><input id="wbmd6-ev-frame" class="mono" type="number" min="0" value="4"></div>',
            '<div class="wbmd6-field"><label for="wbmd6-ev-cmd">Event Command</label><input id="wbmd6-ev-cmd" class="mono" type="text" value="ae_sound"></div>',
            '<div class="wbmd6-field"><label for="wbmd6-ev-arg">Argument</label><input id="wbmd6-ev-arg" class="mono" type="text" placeholder="play_hellknight_step"></div>',
          '</div>',
          '<div class="wbmd6-row">',
            '<button type="button" class="btn st-btn" data-act="add_event">Add Event</button>',
          '</div>',
        '</div>'
      ].join('\n');
    }

    function render() {
      var rec = state.recipe || {};
      var insp = state.inspect || null;

      var actorOpts = state.actors.slice();
      if (actorOpts.indexOf(state.actorName) < 0) actorOpts.unshift(state.actorName);

      var tabsHtml = STAGE_TABS.map(function (t) {
        return '<button type="button" class="tab' + (state.activeTab === t.id ? ' active' : '') + '" data-tab="' + t.id + '">' + esc(t.label) + '</button>';
      }).join('');

      var bodyHtml = '';
      if (state.activeTab === 'rig') bodyHtml = renderRigTab(rec, insp);
      else if (state.activeTab === 'sockets') bodyHtml = renderSocketsTab(rec);
      else if (state.activeTab === 'wounds') bodyHtml = renderWoundsTab(rec);
      else if (state.activeTab === 'ragdoll') bodyHtml = renderRagdollTab(rec);
      else bodyHtml = renderAnimsTab(rec);

      el.innerHTML = [
        '<div class="wbmd6-root">',
        '  <div class="st-section">',
        '    <div class="wbmd6-row">',
        '      <div class="wbmd6-field" style="flex:1 1 180px;">',
        '        <label for="wbmd6-actor-name">Active Actor</label>',
        '        <input id="wbmd6-actor-name" list="wbmd6-actor-list" class="mono" type="text" value="' + esc(state.actorName) + '">',
        '        <datalist id="wbmd6-actor-list">' + actorOpts.map(function (a) { return '<option value="' + esc(a) + '"></option>'; }).join('') + '</datalist>',
        '      </div>',
        '      <button type="button" class="btn st-btn" data-act="inspect_actor" style="margin-top:16px;">Refresh</button>',
        '      <button type="button" class="btn st-btn primary" data-act="cook_actor" style="margin-top:16px;"' + (state.busy ? ' disabled' : '') + '>Cook Actor</button>',
        '    </div>',
        '    <div class="st-note">' + esc(state.lastStatus) + '</div>',
        '    <div class="st-tabs" role="tablist">' + tabsHtml + '</div>',
        '  </div>',
        bodyHtml,
        '</div>'
      ].join('\n');

      bindEvents();
    }

    function valOf(id) {
      var n = el.querySelector('#' + id);
      return n ? n.value : '';
    }

    function checkedOf(id) {
      var n = el.querySelector('#' + id);
      return !!(n && n.checked);
    }

    function bindEvents() {
      var actorInp = el.querySelector('#wbmd6-actor-name');
      if (actorInp) {
        actorInp.addEventListener('change', function () {
          var v = actorInp.value.trim();
          if (v) {
            state.actorName = v;
            refreshActorState();
          }
        });
      }

      Array.prototype.forEach.call(el.querySelectorAll('[data-tab]'), function (btn) {
        btn.addEventListener('click', function () {
          state.activeTab = btn.getAttribute('data-tab') || 'rig';
          render();
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-open]'), function (lnk) {
        lnk.addEventListener('click', function () {
          var rel = lnk.getAttribute('data-open');
          if (rel && api && api.openFile) api.openFile(rel);
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-del-sock]'), function (btn) {
        btn.addEventListener('click', function () {
          var idx = Number(btn.getAttribute('data-del-sock'));
          var items = (((state.recipe || {}).sockets || {}).items || []).slice();
          items.splice(idx, 1);
          callWb('set_sockets', { sockets: items }, 'Removed socket.');
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-del-ev]'), function (btn) {
        btn.addEventListener('click', function () {
          var idx = Number(btn.getAttribute('data-del-ev'));
          var evs = (((state.recipe || {}).anim_events || {}).events || []).slice().map(function (e) {
            return { anim_alias: e.anim_alias, frame: e.clamped_frame, command: e.command, arg: e.arg };
          });
          evs.splice(idx, 1);
          callWb('author_anim_events', { events: evs }, 'Updated frame events.');
        });
      });

      Array.prototype.forEach.call(el.querySelectorAll('[data-act]'), function (btn) {
        btn.addEventListener('click', function () {
          if (state.busy) return;
          var act = btn.getAttribute('data-act');
          if (act === 'cook_actor') {
            var src = valOf('wbmd6-src-path');
            var p = {};
            if (src) p.input_path = src;
            callWb('cook_actor', p, 'Cooked actor declarations and assets.');
          } else if (act === 'ingest_rig') {
            callWb('ingest_rig', {
              input_path: valOf('wbmd6-src-path'),
              scale: Number(valOf('wbmd6-src-scale') || 1.0)
            }, 'Imported skeletal rig.');
          } else if (act === 'inspect_actor') {
            refreshActorState();
          } else if (act === 'fold_joint_budget') {
            callWb('fold_joint_budget', {
              max_joints: Number(valOf('wbmd6-max-joints') || 248),
              fold_leaf_helpers: checkedOf('wbmd6-fold-helpers'),
              enforce_simd_24: checkedOf('wbmd6-simd24')
            }, 'Updated joint limits.');
          } else if (act === 'add_socket') {
            var sname = valOf('wbmd6-sock-name').trim();
            if (!sname) return;
            var cur = (((state.recipe || {}).sockets || {}).items || []).slice();
            cur.push({
              name: sname,
              joint: valOf('wbmd6-sock-joint').trim() || 'head',
              origin: parseVec3(valOf('wbmd6-sock-off'), [0, 0, 2]),
              angles: [0, 0, 0]
            });
            callWb('set_sockets', { sockets: cur, mirror_snapeditor: true }, 'Added attachment socket.');
          } else if (act === 'set_sockets') {
            var curSocks = (((state.recipe || {}).sockets || {}).items || []);
            callWb('set_sockets', { sockets: curSocks, mirror_snapeditor: true }, 'Synced attachment sockets.');
          } else if (act === 'xray_scan') {
            callWb('check_headshot_occlusion', { auto_tune: false }, 'Completed headshot line-of-sight check.');
          } else if (act === 'xray_autotune') {
            callWb('check_headshot_occlusion', { auto_tune: true }, 'Auto-tuned hitboxes for clear headshots.');
          } else if (act === 'author_wounds') {
            callWb('author_wounds', { use_wound_clip: 0, auto_tune_headshot: false }, 'Wrote hit zones and gore volumes.');
          } else if (act === 'build_ragdoll_af') {
            callWb('build_ragdoll_af', { total_mass: Number(valOf('wbmd6-af-mass') || 180) }, 'Generated ragdoll declaration.');
          } else if (act === 'fit_editor_bounds') {
            callWb('fit_editor_bounds', {
              display_name: valOf('wbmd6-eb-name'),
              editor_category: valOf('wbmd6-eb-cat'),
              preview_sfx: valOf('wbmd6-eb-sfx'),
              padding: Number(valOf('wbmd6-eb-pad') || 0.5)
            }, 'Updated Toybox display and selection bounds.');
          } else if (act === 'build_animweb') {
            callWb('build_animweb', {
              pain_policy: valOf('wbmd6-aw-policy'),
              sync_death_health_ratio: Number(valOf('wbmd6-aw-gk-ratio') || 0.28),
              strip_eternal_dizzy_fx: checkedOf('wbmd6-aw-strip-dizzy')
            }, 'Updated animation state graph.');
          } else if (act === 'author_sync_interaction') {
            var dist = Number(valOf('wbmd6-sy-dist') || 72);
            callWb('author_sync_interaction', {
              auto_align: true,
              interactions: [{
                name: state.actorName + '_gk_front',
                approach: valOf('wbmd6-sy-app') || 'front',
                sync_distance: dist,
                attacker_offset: [dist, 0, 0],
                victim_yaw_deg: Number(valOf('wbmd6-sy-yaw') || 180)
              }]
            }, 'Wrote glory kill sync declaration.');
          } else if (act === 'add_event') {
            var evs = (((state.recipe || {}).anim_events || {}).events || []).slice().map(function (e) {
              return { anim_alias: e.anim_alias, frame: e.clamped_frame, command: e.command, arg: e.arg };
            });
            evs.push({
              anim_alias: valOf('wbmd6-ev-alias').trim() || 'idle',
              frame: Number(valOf('wbmd6-ev-frame') || 0),
              command: valOf('wbmd6-ev-cmd').trim() || 'ae_sound',
              arg: valOf('wbmd6-ev-arg').trim()
            });
            callWb('author_anim_events', { events: evs }, 'Added animation frame event.');
          }
        });
      });
    }

    refreshActorState();
  }

  window.DfWorkbenches.md6 = { mount: mountMd6Workbench };
  window.DfWorkbenches.actors = window.DfWorkbenches.md6;
})();
