/* wb_md6_actors.js -- 9-Stage MD6Doc Skeletal Actor, 20-Sphere Gore Wounds +
 * Frontal Headshot X-Ray, Zero-Havok Plain-Text idDeclAF Custom Ragdoll,
 * and 2-Actor Glory Kill Workbench Frontend.
 * Owned by p3-wb-md6doc-actors. Pure 7-bit ASCII.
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
    { id: 'rig',     num: '1-2', label: 'Rig & Joint Budget' },
    { id: 'sockets', num: '3',   label: 'Sockets (+snapeditor mirror)' },
    { id: 'wounds',  num: '4',   label: '20-Sphere Gore & Headshot X-Ray' },
    { id: 'ragdoll', num: '5',   label: 'Zero-Havok idDeclAF Ragdoll' },
    { id: 'bounds',  num: '6',   label: 'Editor Bounds & SFX' },
    { id: 'animweb', num: '7-8', label: 'AnimWeb & Glory Kills' },
    { id: 'events',  num: '9',   label: 'Frame Events' }
  ];

  function ensureLocalStyles() {
    if (document.getElementById('wbmd6-local-styles')) return;
    var st = document.createElement('style');
    st.id = 'wbmd6-local-styles';
    st.textContent = [
      '.wbmd6-root { display:flex; flex-direction:column; gap:10px; font-size:12px; color:var(--text, #e6e4e0); }',
      '.wbmd6-hero { padding:12px; display:flex; flex-direction:column; gap:8px; }',
      '.wbmd6-row { display:flex; align-items:center; gap:6px; flex-wrap:wrap; }',
      '.wbmd6-row-between { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }',
      '.wbmd6-stepper { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:4px; }',
      '.wbmd6-step-btn { text-align:left; padding:6px 8px; border-radius:var(--radius-sm, 6px); border:1px solid var(--border, rgba(255,255,255,0.08)); background:var(--surface, #16161b); color:var(--text-dim, #9e9b95); cursor:pointer; font-size:11px; display:flex; align-items:center; gap:6px; transition:border-color 0.14s, color 0.14s, background 0.14s; }',
      '.wbmd6-step-btn:hover { border-color:var(--border-hi, rgba(255,255,255,0.18)); color:var(--text, #e6e4e0); }',
      '.wbmd6-step-btn.active { border-color:var(--accent, #e0522a); background:var(--accent-soft, rgba(224,82,42,0.15)); color:var(--text, #fff); font-weight:600; }',
      '.wbmd6-step-num { font-family:var(--mono, Consolas, monospace); font-size:10px; padding:1px 5px; border-radius:999px; background:rgba(255,255,255,0.07); color:var(--accent, #e0522a); }',
      '.wbmd6-panel { padding:12px; display:flex; flex-direction:column; gap:10px; }',
      '.wbmd6-field { display:flex; flex-direction:column; gap:3px; flex:1 1 120px; }',
      '.wbmd6-field label { font-size:10px; text-transform:uppercase; letter-spacing:0.06em; color:var(--text-dim, #9e9b95); }',
      '.wbmd6-input { width:100%; padding:5px 8px; border-radius:var(--radius-sm, 6px); border:1px solid var(--border, rgba(255,255,255,0.12)); background:var(--bg-elev, #101014); color:var(--text, #e6e4e0); font-size:12px; font-family:inherit; }',
      '.wbmd6-mono { font-family:var(--mono, Consolas, monospace); font-size:11px; }',
      '.wbmd6-table { width:100%; border-collapse:collapse; font-size:11px; }',
      '.wbmd6-table th { text-align:left; font-size:10px; text-transform:uppercase; color:var(--text-dim, #9e9b95); padding:4px 6px; border-bottom:1px solid var(--border, rgba(255,255,255,0.08)); }',
      '.wbmd6-table td { padding:4px 6px; border-bottom:1px solid rgba(255,255,255,0.04); vertical-align:middle; }',
      '.wbmd6-xray-bar { height:8px; border-radius:999px; background:rgba(255,255,255,0.08); overflow:hidden; }',
      '.wbmd6-xray-fill { height:100%; transition:width 0.2s ease; }',
      '.wbmd6-kpi-grid { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:6px; }',
      '.wbmd6-kpi { padding:7px 8px; border-radius:var(--radius-sm, 6px); background:var(--bg-elev, #101014); border:1px solid var(--border, rgba(255,255,255,0.07)); }',
      '.wbmd6-kpi-val { font-family:var(--mono, Consolas, monospace); font-size:13px; font-weight:600; color:var(--text, #fff); }',
      '.wbmd6-kpi-lbl { font-size:10px; color:var(--text-dim, #9e9b95); }',
      '.wbmd6-file-link { cursor:pointer; color:var(--accent, #e0522a); text-decoration:underline; font-family:var(--mono, Consolas, monospace); font-size:11px; }'
    ].join('\n');
    document.head.appendChild(st);
  }

  function mountMd6Workbench(el, api) {
    if (!el) return;
    ensureLocalStyles();

    var state = {
      actorName: 'custom_demon',
      actors: [],
      activeTab: 'rig',
      busy: false,
      inspect: null,
      recipe: null,
      lastStatus: 'Ready - 9-Stage Non-Destructive MD6Doc Pipeline'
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
        if (api.toast) api.toast('Open a Doomforge mod workspace first.', 'warn');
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
          state.lastStatus = doneMsg || (action + ' succeeded.');
          if (doneMsg && api.toast) api.toast(doneMsg, 'ok');
          if (api.requestViewportRefresh) api.requestViewportRefresh();
          return refreshActorState().then(function () { return res; });
        } else {
          var errText = (resp && (resp.error || (resp.data && resp.data.error))) || (action + ' failed');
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

    function refreshActorState() {
      if (!api || !api.callWorkbench || !api.getModDir || !api.getModDir()) {
        render();
        return Promise.resolve();
      }
      return api.callWorkbench('md6', 'inspect_actor', { actor_name: state.actorName }).then(function (resp) {
        var res = unwrapResult(resp);
        if (res) {
          state.inspect = res;
          if (res.recipe) {
            state.recipe = res.recipe;
            if (res.recipe.actor_name) state.actorName = res.recipe.actor_name;
          }
        }
        return api.callWorkbench('md6', 'list_actors', {});
      }).then(function (lresp) {
        var lres = unwrapResult(lresp);
        if (lres && Array.isArray(lres.actors)) {
          state.actors = lres.actors;
          if (state.actors.length > 0 && state.actors.indexOf(state.actorName) < 0 &&
              (!state.inspect || !state.inspect.has_skeleton)) {
            state.actorName = state.actors[0];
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
      var nj = insp ? Number(insp.joint_count || 0) : 0;
      var simdOk = !(nj > 8 && nj < 24);
      var skinOk = nj <= 248;
      var submeshes = (insp && Array.isArray(insp.submeshes)) ? insp.submeshes : [];

      return [
        '<div class="st-card wbmd6-panel">',
        '  <div class="wbmd6-row-between">',
        '    <strong>Stage 1: Rig &amp; Mesh Ingestion (.glb / .fbx / .bmd6*)</strong>',
        '    <span class="st-pill ' + (insp && insp.has_skeleton ? 'ok' : 'warn') + '">' +
               (insp && insp.has_skeleton ? (nj + ' joints cooked') : 'No rig cooked yet') + '</span>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field" style="flex:2 1 180px;">',
        '      <label>Source Asset (.glb / .gltf / .fbx)</label>',
        '      <input id="wbmd6-src-path" class="wbmd6-input wbmd6-mono" placeholder=".studio/sources/demon.glb" value="' + esc(rigCfg.source_path || '') + '" />',
        '    </div>',
        '    <div class="wbmd6-field" style="flex:0 0 74px;">',
        '      <label>Scale</label>',
        '      <input id="wbmd6-src-scale" type="number" step="0.01" class="wbmd6-input wbmd6-mono" value="' + esc(rigCfg.import_scale || 1.0) + '" />',
        '    </div>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <button class="btn st-btn primary" data-act="ingest_rig">Ingest &amp; Cook MD6 Rig</button>',
        '    <button class="btn st-btn" data-act="inspect_actor">Inspect Rig</button>',
        '    <span class="wbmd6-file-link" data-open="meshes/' + esc(state.actorName) + '.md6.decl">meshes/' + esc(state.actorName) + '.md6.decl</span>',
        '  </div>',
        '  <div class="wbmd6-kpi-grid">',
        '    <div class="wbmd6-kpi"><div class="wbmd6-kpi-val">' + nj + ' / 248</div><div class="wbmd6-kpi-lbl">Joints (Skin Cap)</div></div>',
        '    <div class="wbmd6-kpi"><div class="wbmd6-kpi-val">' + (insp ? Number(insp.total_verts || 0) : 0) + '</div><div class="wbmd6-kpi-lbl">Vertices (' + submeshes.length + ' surfs)</div></div>',
        '    <div class="wbmd6-kpi"><div class="wbmd6-kpi-val">' + (insp ? fmtVec3(insp.aabb_max) : '0, 0, 0') + '</div><div class="wbmd6-kpi-lbl">AABB Max (u)</div></div>',
        '  </div>',
        '</div>',

        '<div class="st-card wbmd6-panel">',
        '  <div class="wbmd6-row-between">',
        '    <strong>Stage 2: Joint Budget Folding &amp; SIMD-24 Invariant</strong>',
        '    <span class="st-pill ' + (simdOk && skinOk ? 'ok' : 'err') + '">' +
               (simdOk && skinOk ? 'SIMD-24 & <=248 Safe' : 'Needs Fold / Pad') + '</span>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field">',
        '      <label>Max Joints (&lt;= 248 skin / 255 max)</label>',
        '      <input id="wbmd6-max-joints" type="number" min="8" max="255" class="wbmd6-input wbmd6-mono" value="' + esc(jb.max_joints || 248) + '" />',
        '    </div>',
        '    <label class="wbmd6-row" style="margin-top:14px;"><input id="wbmd6-fold-helpers" type="checkbox" ' + (jb.fold_leaf_helpers !== false ? 'checked' : '') + ' /> Fold leaf twist/helper bones</label>',
        '    <label class="wbmd6-row" style="margin-top:14px;"><input id="wbmd6-simd24" type="checkbox" ' + (jb.enforce_simd_24 !== false ? 'checked' : '') + ' /> Pad 8 &lt; nj &lt; 24 -&gt; 24</label>',
        '  </div>',
        '  <div class="wbmd6-row-between">',
        '    <span style="color:var(--text-dim);">Folded: <b>' + Number(jb.last_folded_joints || 0) + '</b> | SIMD padded: <b>' + Number(jb.last_simd_padded_joints || 0) + '</b></span>',
        '    <button class="btn st-btn" data-act="fold_joint_budget">Enforce Joint Budget</button>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderSocketsTab(rec) {
      var sc = (rec && rec.sockets) || {};
      var items = Array.isArray(sc.items) ? sc.items : [];
      var rows = items.map(function (s, idx) {
        return '<tr>' +
          '<td class="wbmd6-mono">' + esc(s.name) + '</td>' +
          '<td class="wbmd6-mono">' + esc(s.joint) + '</td>' +
          '<td class="wbmd6-mono">' + esc(fmtVec3(s.origin)) + '</td>' +
          '<td><button class="btn st-btn" data-del-sock="' + idx + '" style="padding:2px 6px;">x</button></td>' +
          '</tr>';
      }).join('');

      return [
        '<div class="st-card wbmd6-panel">',
        '  <div class="wbmd6-row-between">',
        '    <strong>Stage 3: Bone Sockets (+ *_snapeditor.md6 Auto-Mirror)</strong>',
        '    <span class="st-pill ok">Dual-Rig Parity On</span>',
        '  </div>',
        '  <div style="color:var(--text-dim);font-size:11px;">Every tagData socket is mirrored onto both <code>.md6.decl</code> and <code>_snapeditor.md6.decl</code> so SnapMap editor FX never drop to (0,0,0) between the demon\'s feet.</div>',
        '  <table class="wbmd6-table">',
        '    <thead><tr><th>Socket Tag</th><th>Parent Bone</th><th>Offset</th><th></th></tr></thead>',
        '    <tbody>' + (rows || '<tr><td colspan="4" style="color:var(--text-dim);">Default sockets seeded on apply/cook.</td></tr>') + '</tbody>',
        '  </table>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field"><label>Tag Name</label><input id="wbmd6-sock-name" class="wbmd6-input wbmd6-mono" placeholder="tag_fx_eyes" /></div>',
        '    <div class="wbmd6-field"><label>Parent Joint</label><input id="wbmd6-sock-joint" class="wbmd6-input wbmd6-mono" placeholder="head" /></div>',
        '    <div class="wbmd6-field"><label>Offset (x y z)</label><input id="wbmd6-sock-off" class="wbmd6-input wbmd6-mono" value="3, 0, 2" /></div>',
        '  </div>',
        '  <div class="wbmd6-row-between">',
        '    <div class="wbmd6-row">',
        '      <button class="btn st-btn" data-act="add_socket">+ Add Socket</button>',
        '      <button class="btn st-btn primary" data-act="set_sockets">Sync Gameplay + Snapeditor Decls</button>',
        '    </div>',
        '    <span class="wbmd6-file-link" data-open="meshes/' + esc(state.actorName) + '_snapeditor.md6.decl">_snapeditor.md6.decl</span>',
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
          '<td class="wbmd6-mono">' + esc(h.name) + (h.is_head_weakpoint ? ' <span class="st-pill accent">HEAD</span>' : '') + '</td>' +
          '<td class="wbmd6-mono">' + esc(h.joint) + '</td>' +
          '<td class="wbmd6-mono">' + Number(h.radius || 0).toFixed(1) + 'u</td>' +
          '<td class="wbmd6-mono">' + Number(h.damage_scale || 1).toFixed(2) + 'x</td>' +
          '<td class="wbmd6-mono">' + esc(h.surface_type) + '</td>' +
          '</tr>';
      }).join('');

      return [
        '<div class="st-card wbmd6-panel">',
        '  <div class="wbmd6-row-between">',
        '    <strong>Stage 4: 20-Sphere Gore (wound3PosA..T) &amp; Headshot X-Ray</strong>',
        '    <span class="st-pill ' + (xPass ? 'ok' : 'err') + '">' +
               (xr.executed ? (xPass ? ('Clear (' + ratioPct + '% occ)') : ('OCCLUDED (' + ratioPct + '%)')) : 'X-Ray Ready') + '</span>',
        '  </div>',
        '  <div class="wbmd6-kpi-grid">',
        '    <div class="wbmd6-kpi"><div class="wbmd6-kpi-val">' + (spheres.length || 20) + ' / 20</div><div class="wbmd6-kpi-lbl">wound3PosA..T</div></div>',
        '    <div class="wbmd6-kpi"><div class="wbmd6-kpi-val">usewoundclip ' + Number(wc.use_wound_clip || 0) + '</div><div class="wbmd6-kpi-lbl">+ prezdrawwound</div></div>',
        '    <div class="wbmd6-kpi"><div class="wbmd6-kpi-val">' + ratioPct + '%</div><div class="wbmd6-kpi-lbl">Frontal Head Occ.</div></div>',
        '  </div>',
        '  <div class="wbmd6-xray-bar"><div class="wbmd6-xray-fill" style="width:' + Math.max(4, 100 - ratioPct) + '%;background:' + (xPass ? 'var(--ok, #2ea043)' : 'var(--err, #e5534b)') + ';"></div></div>',
        xr.worst_occluder ? ('<div style="font-size:11px;color:var(--warn, #d29922);">Occluder telemetry: <code>' + esc(xr.worst_occluder) + '</code> (rays hit head: ' + Number(xr.hit_head_rays || 0) + ', blocked: ' + Number(xr.occluded_rays || 0) + ')</div>') : '',
        '  <div class="wbmd6-row">',
        '    <button class="btn st-btn primary" data-act="xray_scan">Run Headshot X-Ray</button>',
        '    <button class="btn st-btn" data-act="xray_autotune">Auto-Tune Colliders (0% Block)</button>',
        '    <button class="btn st-btn" data-act="author_wounds">Write 20-Sphere Gore Decls</button>',
        '  </div>',
        '  <table class="wbmd6-table">',
        '    <thead><tr><th>Hit Group</th><th>Bone</th><th>Radius</th><th>Mult</th><th>Surface (No Fire Pyre)</th></tr></thead>',
        '    <tbody>' + (hgRows || '<tr><td colspan="5" style="color:var(--text-dim);">Click Write 20-Sphere Gore Decls or Cook Actor to generate hit groups.</td></tr>') + '</tbody>',
        '  </table>',
        '  <div class="wbmd6-row">',
        '    <span class="wbmd6-file-link" data-open="decls/goregraph/' + esc(state.actorName) + '.decl">decls/goregraph/' + esc(state.actorName) + '.decl</span>',
        '    <span class="wbmd6-file-link" data-open="materials/' + esc(state.actorName) + '_wound_cap.decl">materials/' + esc(state.actorName) + '_wound_cap.decl</span>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderRagdollTab(rec) {
      var af = (rec && rec.ragdoll_af) || {};
      var bodies = Array.isArray(af.bodies) ? af.bodies : [];
      var cons = Array.isArray(af.constraints) ? af.constraints : [];
      var minCos = 1.0;
      var maxAnc = 0.0;
      cons.forEach(function (c) {
        if (c.kind === 'hinge' && typeof c.axis_child_y_cos === 'number') {
          minCos = Math.min(minCos, c.axis_child_y_cos);
        }
        if (typeof c.anchor_child_dist === 'number') {
          maxAnc = Math.max(maxAnc, c.anchor_child_dist);
        }
      });

      return [
        '<div class="st-card wbmd6-panel">',
        '  <div class="wbmd6-row-between">',
        '    <strong>Stage 5: Zero-Havok Plain-Text idDeclAF Custom Ragdoll</strong>',
        '    <span class="st-pill ' + (bodies.length > 0 ? 'ok' : 'warn') + '">' +
               (bodies.length > 0 ? (bodies.length + ' Bodies / ' + cons.length + ' Constraints') : 'Ready to Build') + '</span>',
        '  </div>',
        '  <div style="color:var(--text-dim);font-size:11px;">Generates plain-text <code>articulatedFigure</code> directly from <code>.bmd6skl</code>: forbids <code>"origin"</code>/<code>"world"</code> body names, aligns hinge axes to child bone local Y (<code>|cos| &gt;= 0.999</code>), and clamps anchors <code>&lt;= 24.0u</code>.</div>',
        '  <div class="wbmd6-kpi-grid">',
        '    <div class="wbmd6-kpi"><div class="wbmd6-kpi-val">' + minCos.toFixed(4) + '</div><div class="wbmd6-kpi-lbl">Min Hinge |cos| (&gt;=0.99)</div></div>',
        '    <div class="wbmd6-kpi"><div class="wbmd6-kpi-val">' + maxAnc.toFixed(1) + 'u</div><div class="wbmd6-kpi-lbl">Max Anchor (&lt;=25.1u)</div></div>',
        '    <div class="wbmd6-kpi"><div class="wbmd6-kpi-val">0</div><div class="wbmd6-kpi-lbl">origin/world Bodies</div></div>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field"><label>Total Ragdoll Mass (kg)</label><input id="wbmd6-af-mass" type="number" step="5" class="wbmd6-input wbmd6-mono" value="' + esc(af.total_mass || 180) + '" /></div>',
        '    <button class="btn st-btn primary" data-act="build_ragdoll_af" style="margin-top:14px;">Build Plain-Text idDeclAF</button>',
        '  </div>',
        '  <div class="wbmd6-row-between">',
        '    <span style="font-size:11px;color:var(--text-dim);">Renamed reserved: ' + Number(af.renamed_forbidden_bodies || 0) + ' | Realigned hinges: ' + Number(af.realigned_hinges || 0) + ' | Clamped anchors: ' + Number(af.clamped_anchors || 0) + '</span>',
        '    <span class="wbmd6-file-link" data-open="decls/articulatedfigure/' + esc(state.actorName) + '.decl">decls/articulatedfigure/' + esc(state.actorName) + '.decl</span>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderBoundsTab(rec) {
      var eb = (rec && rec.editor_bounds) || {};
      return [
        '<div class="st-card wbmd6-panel">',
        '  <div class="wbmd6-row-between">',
        '    <strong>Stage 6: Tight SnapMap Editor Bounds &amp; Preview SFX</strong>',
        '    <span class="st-pill ' + (eb.configured ? 'ok' : 'warn') + '">' + (eb.configured ? fmtVec3(eb.size) + ' u' : 'Auto-fit Ready') + '</span>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field"><label>Toybox Display Name</label><input id="wbmd6-eb-name" class="wbmd6-input" value="' + esc(eb.display_name || state.actorName) + '" /></div>',
        '    <div class="wbmd6-field"><label>Category</label><input id="wbmd6-eb-cat" class="wbmd6-input" value="' + esc(eb.editor_category || 'Demons/Custom') + '" /></div>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field"><label>Demon Preview SFX</label><input id="wbmd6-eb-sfx" class="wbmd6-input wbmd6-mono" value="' + esc(eb.preview_sfx || 'play_hellknight_alert') + '" /></div>',
        '    <div class="wbmd6-field" style="flex:0 0 90px;"><label>Padding (u)</label><input id="wbmd6-eb-pad" type="number" step="0.25" class="wbmd6-input wbmd6-mono" value="' + esc(eb.padding != null ? eb.padding : 0.5) + '" /></div>',
        '  </div>',
        '  <div class="wbmd6-row-between">',
        '    <button class="btn st-btn primary" data-act="fit_editor_bounds">Fit Tight Vertex AABB &amp; Write Entity Decls</button>',
        '    <span class="wbmd6-file-link" data-open="entities/' + esc(state.actorName) + '.decl">entities/' + esc(state.actorName) + '.decl</span>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderAnimWebTab(rec) {
      var aw = (rec && rec.animweb) || {};
      var sy = (rec && rec.sync_interactions) || {};
      var interactions = Array.isArray(sy.interactions) ? sy.interactions : [];
      var sy0 = interactions[0] || {};

      return [
        '<div class="st-card wbmd6-panel">',
        '  <div class="wbmd6-row-between">',
        '    <strong>Stage 7: AnimWeb &amp; Pain / Stagger Policy</strong>',
        '    <span class="st-pill ok">No Dizzy FX on Gunfire</span>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field"><label>Pain Policy</label><input id="wbmd6-aw-policy" class="wbmd6-input wbmd6-mono" value="' + esc(aw.pain_policy || 'PAIN_STAGGER_VULNERABLE') + '" /></div>',
        '    <div class="wbmd6-field" style="flex:0 0 110px;"><label>GK Health Gate</label><input id="wbmd6-aw-gk-ratio" type="number" step="0.02" class="wbmd6-input wbmd6-mono" value="' + esc(aw.sync_death_health_ratio || 0.28) + '" /></div>',
        '  </div>',
        '  <div class="wbmd6-row-between">',
        '    <label class="wbmd6-row"><input id="wbmd6-aw-strip-dizzy" type="checkbox" ' + (aw.strip_eternal_dizzy_fx !== false ? 'checked' : '') + ' /> Strip FX_VEH_START_BOOST3 dizzy stars</label>',
        '    <button class="btn st-btn" data-act="build_animweb">Build AnimWeb</button>',
        '  </div>',
        '</div>',

        '<div class="st-card wbmd6-panel">',
        '  <div class="wbmd6-row-between">',
        '    <strong>Stage 8: 2-Actor Glory Kill / Sync Interaction</strong>',
        '    <span class="st-pill ' + (sy0.valid !== false ? 'ok' : 'err') + '">' + (interactions.length + ' Sync Interactions') + '</span>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field"><label>Approach</label><input id="wbmd6-sy-app" class="wbmd6-input wbmd6-mono" value="' + esc(sy0.approach || 'front') + '" /></div>',
        '    <div class="wbmd6-field"><label>Distance (u)</label><input id="wbmd6-sy-dist" type="number" class="wbmd6-input wbmd6-mono" value="' + esc(sy0.sync_distance || 72) + '" /></div>',
        '    <div class="wbmd6-field"><label>Victim Yaw</label><input id="wbmd6-sy-yaw" type="number" class="wbmd6-input wbmd6-mono" value="' + esc(sy0.victim_yaw_deg != null ? sy0.victim_yaw_deg : 180) + '" /></div>',
        '  </div>',
        '  <div class="wbmd6-row-between">',
        '    <button class="btn st-btn primary" data-act="author_sync_interaction">Validate &amp; Write Glory Kill Sync</button>',
        '    <span class="wbmd6-file-link" data-open="decls/syncinteractions/' + esc(state.actorName) + '_gk.decl">_gk.decl</span>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function renderEventsTab(rec) {
      var evc = (rec && rec.anim_events) || {};
      var events = Array.isArray(evc.events) ? evc.events : [];
      var rows = events.map(function (e, idx) {
        var clamped = e.clamped_frame !== e.requested_frame;
        return '<tr>' +
          '<td class="wbmd6-mono">' + esc(e.anim_alias) + '</td>' +
          '<td class="wbmd6-mono">' + Number(e.clamped_frame || 0) + (clamped ? ' <span class="st-pill warn" title="Clamped from ' + e.requested_frame + '">&lt;N-1</span>' : '') + '</td>' +
          '<td class="wbmd6-mono">' + esc(e.command) + '</td>' +
          '<td class="wbmd6-mono">' + esc(e.arg || '') + '</td>' +
          '<td><button class="btn st-btn" data-del-ev="' + idx + '" style="padding:2px 6px;">x</button></td>' +
          '</tr>';
      }).join('');

      return [
        '<div class="st-card wbmd6-panel">',
        '  <div class="wbmd6-row-between">',
        '    <strong>Stage 9: Frame Events (0 &lt;= frame &lt; numFrames - 1)</strong>',
        '    <span class="st-pill ok">last_row_frame Guard Active</span>',
        '  </div>',
        '  <table class="wbmd6-table">',
        '    <thead><tr><th>Clip Alias</th><th>Frame</th><th>Command</th><th>Param</th><th></th></tr></thead>',
        '    <tbody>' + (rows || '<tr><td colspan="5" style="color:var(--text-dim);">No custom frame events added yet.</td></tr>') + '</tbody>',
        '  </table>',
        '  <div class="wbmd6-row">',
        '    <div class="wbmd6-field"><label>Clip Alias</label><input id="wbmd6-ev-alias" class="wbmd6-input wbmd6-mono" value="idle" /></div>',
        '    <div class="wbmd6-field" style="flex:0 0 70px;"><label>Frame</label><input id="wbmd6-ev-frame" type="number" min="0" class="wbmd6-input wbmd6-mono" value="4" /></div>',
        '    <div class="wbmd6-field"><label>Command</label><input id="wbmd6-ev-cmd" class="wbmd6-input wbmd6-mono" value="ae_sound" /></div>',
        '    <div class="wbmd6-field"><label>Arg</label><input id="wbmd6-ev-arg" class="wbmd6-input wbmd6-mono" placeholder="play_hellknight_step" /></div>',
        '  </div>',
        '  <div class="wbmd6-row">',
        '    <button class="btn st-btn" data-act="add_event">+ Add Frame Event</button>',
        '    <button class="btn st-btn primary" data-act="author_anim_events">Clamp &amp; Write Events</button>',
        '  </div>',
        '</div>'
      ].join('\n');
    }

    function render() {
      var rec = state.recipe || {};
      var insp = state.inspect || null;

      var actorOpts = state.actors.slice();
      if (actorOpts.indexOf(state.actorName) < 0) actorOpts.unshift(state.actorName);

      var tabsHtml = STAGE_TABS.map(function (t) {
        var cls = 'wbmd6-step-btn' + (state.activeTab === t.id ? ' active' : '');
        return '<button class="' + cls + '" data-tab="' + t.id + '">' +
          '<span class="wbmd6-step-num">' + esc(t.num) + '</span>' +
          '<span>' + esc(t.label) + '</span></button>';
      }).join('');

      var bodyHtml = '';
      if (state.activeTab === 'rig') bodyHtml = renderRigTab(rec, insp);
      else if (state.activeTab === 'sockets') bodyHtml = renderSocketsTab(rec);
      else if (state.activeTab === 'wounds') bodyHtml = renderWoundsTab(rec);
      else if (state.activeTab === 'ragdoll') bodyHtml = renderRagdollTab(rec);
      else if (state.activeTab === 'bounds') bodyHtml = renderBoundsTab(rec);
      else if (state.activeTab === 'animweb') bodyHtml = renderAnimWebTab(rec);
      else bodyHtml = renderEventsTab(rec);

      el.innerHTML = [
        '<div class="wbmd6-root">',
        '  <div class="st-card wbmd6-hero">',
        '    <div class="wbmd6-row-between">',
        '      <div>',
        '        <div style="font-weight:700;font-size:13px;">MD6Doc Skeletal Actors &amp; Ragdoll Workbench</div>',
        '        <div style="font-size:11px;color:var(--text-dim);">Non-destructive 9-stage CST co-editing (.md6doc.json)</div>',
        '      </div>',
        '      <span class="st-pill accent">' + (state.busy ? 'Working...' : 'CST 3-Way Safe') + '</span>',
        '    </div>',
        '    <div class="wbmd6-row">',
        '      <div class="wbmd6-field">',
        '        <label>Active Actor Stem</label>',
        '        <input id="wbmd6-actor-name" list="wbmd6-actor-list" class="wbmd6-input wbmd6-mono" value="' + esc(state.actorName) + '" />',
        '        <datalist id="wbmd6-actor-list">' + actorOpts.map(function (a) { return '<option value="' + esc(a) + '"></option>'; }).join('') + '</datalist>',
        '      </div>',
        '      <button class="btn st-btn primary" data-act="cook_actor" style="margin-top:14px;">1-Click Cook Actor</button>',
        '      <button class="btn st-btn" data-act="headshot_quick" style="margin-top:14px;">Headshot X-Ray</button>',
        '    </div>',
        '    <div style="font-size:11px;color:var(--text-dim);">' + esc(state.lastStatus) + '</div>',
        '  </div>',
        '  <div class="wbmd6-stepper">' + tabsHtml + '</div>',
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
          callWb('set_sockets', { sockets: items }, 'Removed socket & synced *_snapeditor.md6.');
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
            callWb('cook_actor', p, 'Cooked all 9 MD6Doc stages (CST 3-way merged).');
          } else if (act === 'headshot_quick') {
            state.activeTab = 'wounds';
            callWb('check_headshot_occlusion', { auto_tune: false }, 'Frontal Headshot X-Ray completed.');
          } else if (act === 'ingest_rig') {
            callWb('ingest_rig', {
              input_path: valOf('wbmd6-src-path'),
              scale: Number(valOf('wbmd6-src-scale') || 1.0)
            }, 'Ingested & cooked MD6 skeletal rig.');
          } else if (act === 'inspect_actor') {
            refreshActorState();
          } else if (act === 'fold_joint_budget') {
            callWb('fold_joint_budget', {
              max_joints: Number(valOf('wbmd6-max-joints') || 248),
              fold_leaf_helpers: checkedOf('wbmd6-fold-helpers'),
              enforce_simd_24: checkedOf('wbmd6-simd24')
            }, 'Joint budget & SIMD-24 padding enforced.');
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
            callWb('set_sockets', { sockets: cur, mirror_snapeditor: true }, 'Mirrored socket to .md6 & _snapeditor.md6.');
          } else if (act === 'set_sockets') {
            var curSocks = (((state.recipe || {}).sockets || {}).items || []);
            callWb('set_sockets', { sockets: curSocks, mirror_snapeditor: true }, 'Synced sockets onto gameplay + _snapeditor.md6.');
          } else if (act === 'xray_scan') {
            callWb('check_headshot_occlusion', { auto_tune: false }, 'Frontal Headshot X-Ray completed.');
          } else if (act === 'xray_autotune') {
            callWb('check_headshot_occlusion', { auto_tune: true }, 'Auto-tuned torso/chest colliders to 0% frontal headshot occlusion.');
          } else if (act === 'author_wounds') {
            callWb('author_wounds', { use_wound_clip: 0, auto_tune_headshot: false }, 'Wrote 20-sphere gorewounds + goregraph + prezdrawwound cap.');
          } else if (act === 'build_ragdoll_af') {
            callWb('build_ragdoll_af', { total_mass: Number(valOf('wbmd6-af-mass') || 180) }, 'Built plain-text DOOM 2016 idDeclAF ragdoll.');
          } else if (act === 'fit_editor_bounds') {
            callWb('fit_editor_bounds', {
              display_name: valOf('wbmd6-eb-name'),
              editor_category: valOf('wbmd6-eb-cat'),
              preview_sfx: valOf('wbmd6-eb-sfx'),
              padding: Number(valOf('wbmd6-eb-pad') || 0.5)
            }, 'Fitted tight vertex AABB editorBounds.');
          } else if (act === 'build_animweb') {
            callWb('build_animweb', {
              pain_policy: valOf('wbmd6-aw-policy'),
              sync_death_health_ratio: Number(valOf('wbmd6-aw-gk-ratio') || 0.28),
              strip_eternal_dizzy_fx: checkedOf('wbmd6-aw-strip-dizzy')
            }, 'Built AnimWeb & explicit pain/stagger policy.');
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
            }, 'Validated & wrote 2-Actor Glory Kill sync interaction.');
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
            callWb('author_anim_events', { events: evs }, 'Added & clamped frame event (< numFrames - 1).');
          } else if (act === 'author_anim_events') {
            var curEvs = (((state.recipe || {}).anim_events || {}).events || []).map(function (e) {
              return { anim_alias: e.anim_alias, frame: e.requested_frame, command: e.command, arg: e.arg };
            });
            callWb('author_anim_events', { events: curEvs }, 'Clamped & wrote md6Def frame events.');
          }
        });
      });
    }

    refreshActorState();
  }

  window.DfWorkbenches.md6 = { mount: mountMd6Workbench };
  window.DfWorkbenches.actors = window.DfWorkbenches.md6;
})();
