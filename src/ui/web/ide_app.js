/* ide_app.js -- Main Doomforge Desktop IDE Shell frontend controller & automated
 * headless_smoke end-to-end UI verifier.
 * Reuses /shared/{studio.css,schema_slice.js,decl_language.js,typed_inspector.js,
 * timeline_canvas.js,page_keys.js,publishing_key.js}. Pure 7-bit ASCII.
 */
(function () {
  'use strict';

  function byId(id) { return document.getElementById(id); }

  function post(payload) {
    if (window.chrome && window.chrome.webview && window.chrome.webview.postMessage) {
      window.chrome.webview.postMessage(payload);
    }
  }

  function escapeHtml(s) {
    return String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function toast(text, tone) {
    var host = byId('toastHost');
    if (!host || !text) return;
    var el = document.createElement('div');
    el.className = 'toast ' + (tone || 'ok');
    var sp = document.createElement('span');
    sp.textContent = String(text);
    el.appendChild(sp);
    host.appendChild(el);
    requestAnimationFrame(function () { el.classList.add('show'); });
    setTimeout(function () {
      el.classList.remove('show');
      setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 320);
    }, 3400);
  }

  /* Shared Snapmap+ Decl tokenizer/highlighter & schema engine */
  var declSvc = (typeof SnapmapDecl !== 'undefined' && SnapmapDecl.create)
    ? SnapmapDecl.create(typeof DECL_SCHEMA !== 'undefined' ? DECL_SCHEMA : null)
    : null;

  var viewport = DfIdeViewport.create({ canvas: byId('viewportCanvas') });
  var modals = DfIdeModals.create({ byId: byId, post: post, toast: toast });

  var state = {
    theme: document.documentElement.classList.contains('dark') ? 'dark' : 'light',
    headlessSmoke: false,
    hasScreenshotTarget: false,
    modDir: '',
    modName: '',
    modSalt: '',
    undoCount: 0,
    files: [],
    installedMods: [],
    stockItems: [],
    leftTab: 'project',
    searchFilter: '',
    openRelPath: '',
    openCategory: 'text',
    openEditable: false,
    savedContent: '',
    dirty: false,
    cstFields: [],
    typedInspectorInst: null,
    lastVerify: null,
    problemFilter: 'all',
    proposals: [],
    activeDomain: 'scene',
    tlView: null,
    eventWaiters: {}
  };

  var DOMAIN_META = {
    scene:    { title: 'Scene & Decl Authoring Workbench', desc: 'Orbit with Left-Drag, Pan with Right-Drag or Shift+Drag, Zoom with Wheel. CST edits preserve every comment.' },
    material: { title: 'Material & Virtual Texture Workbench', desc: 'Inspect Graphics SDK 7 .rp shader families (layered, softsurface, particle, hair, ribbon, modelframes, refraction) & .mega2 tiles.' },
    md6:      { title: 'MD6Doc Skeletal Actor & Socket Workbench', desc: 'Inspect .bmd6skl joints, attachment socket triads, meshKits, and frame-accurate .bmd6anim clip events.' },
    weapons:  { title: 'First-Person Weapons & Player Skins Workbench', desc: 'Preview 1P fp_hands_mp subweb alignment, tag_flash muzzle pitch rays, and multiplayer armor skins.' },
    audio:    { title: 'Audio & Wwise v113 Soundbank Workbench', desc: 'Verify post-order HIRC Sound -> ActorMixer -> Action -> Event topology and 48 kHz WEM streams.' },
    fx:       { title: 'FX & SnapMap Timeline Graph Workbench', desc: 'Author FX_RENDERPARM emissive curves, particle stages, and chronological event node graphs.' },
    gameplay: { title: 'Gameplay, Ragdolls & 20-Sphere Gore Wounds', desc: 'Validate idDeclAF child-local-Y hinge axes (<= 25.1 u anchor) and wound3PosA..T living wound volumes.' },
    world:    { title: 'WorldDoc Blueprint Room Module Workbench', desc: 'Inspect 512x256 portal sockets, BCM8 shoot-through grate masks, 8 AAS2 nav classes, and SBSP lighting.' },
    hud:      { title: 'Visor HUD & BSW v23 Flash Movie Workbench', desc: 'Author 1920x1080 BSW v23 HUD vector timelines, companion DXT5 atlases, and Lua HUD data bindings.' }
  };

  /* Event promise helpers for deterministic UI actions & headless_smoke */
  function waitForKind(kind, timeoutMs) {
    return new Promise(function (resolve, reject) {
      var timer = setTimeout(function () {
        var arr = state.eventWaiters[kind] || [];
        var idx = arr.indexOf(onHit);
        if (idx >= 0) arr.splice(idx, 1);
        reject(new Error('Timeout waiting for host message kind: ' + kind));
      }, timeoutMs || 8000);

      function onHit(msg) {
        clearTimeout(timer);
        resolve(msg);
      }
      if (!state.eventWaiters[kind]) state.eventWaiters[kind] = [];
      state.eventWaiters[kind].push(onHit);
    });
  }

  function notifyWaiters(msg) {
    if (!msg || !msg.kind) return;
    var arr = state.eventWaiters[msg.kind];
    if (!arr || !arr.length) return;
    var copy = arr.slice();
    arr.length = 0;
    for (var i = 0; i < copy.length; i++) copy[i](msg);
  }

  /* Theme Sync (studio.css :root vs :root.dark + Win32 DWM titlebar) */
  function applyThemeUi(themeName, notifyHost) {
    var isDark = (themeName !== 'light');
    state.theme = isDark ? 'dark' : 'light';
    document.documentElement.classList.toggle('dark', isDark);
    var iconEl = byId('themeIconSvg');
    if (iconEl) {
      iconEl.innerHTML = '<use href="' + (isDark ? '#icon-sun' : '#icon-moon') + '"></use>';
    }
    if (notifyHost) {
      post({ cmd: 'setTheme', theme: state.theme });
    }
    viewport.requestFrame();
  }

  /* Project Switcher & File Tree Renderer */
  function renderProjectSwitcher() {
    var sel = byId('projectSelect');
    if (!sel) return;
    sel.innerHTML = '';
    var foundActive = false;
    for (var i = 0; i < state.installedMods.length; i++) {
      var m = state.installedMods[i];
      var opt = document.createElement('option');
      opt.value = m.dir;
      opt.textContent = m.name + (m.salt ? ' [' + m.salt + ']' : '');
      if (state.modDir && m.dir.toLowerCase() === state.modDir.toLowerCase()) {
        opt.selected = true;
        foundActive = true;
      }
      sel.appendChild(opt);
    }
    if (state.modDir && !foundActive) {
      var cur = document.createElement('option');
      cur.value = state.modDir;
      cur.textContent = (state.modName || 'Active Workspace') + (state.modSalt ? ' [' + state.modSalt + ']' : '');
      cur.selected = true;
      sel.insertBefore(cur, sel.firstChild);
    } else if (!state.modDir && sel.options.length === 0) {
      var empty = document.createElement('option');
      empty.value = '';
      empty.textContent = '(No project open)';
      sel.appendChild(empty);
    }

    var saltPill = byId('modSaltPill');
    if (saltPill) saltPill.textContent = state.modSalt || 'no-salt';
    var pathSt = byId('activeModPathStatus');
    if (pathSt) pathSt.textContent = state.modDir || '';
    var undoPill = byId('undoCountPill');
    if (undoPill) undoPill.textContent = state.undoCount + ' tx';
  }

  function iconForCategory(cat) {
    if (cat === 'decl') return '#icon-braces';
    if (cat === 'lua') return '#icon-file-code';
    if (cat === 'model' || cat === 'source') return '#icon-box';
    if (cat === 'image') return '#icon-image';
    if (cat === 'audio') return '#icon-volume-2';
    if (cat === 'world') return '#icon-layers';
    return '#icon-file';
  }

  function renderProjectTree() {
    var host = byId('projectTree');
    var badge = byId('projectFileCount');
    if (badge) badge.textContent = String(state.files.length);
    if (!host) return;

    var q = state.searchFilter.toLowerCase();
    var filtered = state.files.filter(function (f) {
      return !q || f.path.toLowerCase().indexOf(q) !== -1;
    });

    if (!filtered.length) {
      host.innerHTML = '<div class="list-empty">' + (state.modDir ? 'No matching files in workspace.' : 'Open or create a mod workspace.') + '</div>';
      return;
    }

    /* Group by top-level directory (or "(root)" for top-level files like mod.json) */
    var groups = Object.create(null);
    var groupOrder = [];
    for (var i = 0; i < filtered.length; i++) {
      var f = filtered[i];
      var slash = f.path.indexOf('/');
      var gname = slash > 0 ? f.path.slice(0, slash) : '(root)';
      if (gname === '.studio') {
        var s2 = f.path.indexOf('/', 8);
        if (s2 > 0) gname = f.path.slice(0, s2);
      }
      if (!groups[gname]) {
        groups[gname] = [];
        groupOrder.push(gname);
      }
      groups[gname].push(f);
    }

    host.innerHTML = '';
    for (var gi = 0; gi < groupOrder.length; gi++) {
      var g = groupOrder[gi];
      var items = groups[g];
      var folderDiv = document.createElement('div');
      folderDiv.className = 'pf-folder pf-open';

      var head = document.createElement('div');
      head.className = 'pf-folder-head';
      head.innerHTML =
        '<span class="pf-caret"><svg class="ui-icon"><use href="#icon-chevron-down"></use></svg></span>' +
        '<span class="tree-icon"><svg class="ui-icon"><use href="#icon-folder"></use></svg></span>' +
        '<span class="pf-fname">' + escapeHtml(g) + '</span>' +
        '<span class="pf-fcount">' + items.length + '</span>';
      head.addEventListener('click', (function (fd) {
        return function () { fd.classList.toggle('pf-open'); };
      })(folderDiv));

      var body = document.createElement('div');
      body.className = 'pf-folder-body';

      for (var fi = 0; fi < items.length; fi++) {
        var file = items[fi];
        var shortLabel = (g === '(root)') ? file.path : file.path.slice(g.length + 1);
        var row = document.createElement('div');
        row.className = 'pf-item' + (file.path === state.openRelPath ? ' selected' : '');
        row.setAttribute('data-rel-path', file.path);
        row.innerHTML =
          '<span class="tree-icon"><svg class="ui-icon"><use href="' + iconForCategory(file.category) + '"></use></svg></span>' +
          '<span class="pf-label" title="' + escapeHtml(file.path) + '">' + escapeHtml(shortLabel) + '</span>' +
          '<span class="pf-kind">' + escapeHtml(file.category) + '</span>';
        row.addEventListener('click', (function (relPath) {
          return function () { post({ cmd: 'readFile', relPath: relPath }); };
        })(file.path));
        body.appendChild(row);
      }

      folderDiv.appendChild(head);
      folderDiv.appendChild(body);
      host.appendChild(folderDiv);
    }
  }

  function renderStockList(hasInstall) {
    var notice = byId('stockInstallNotice');
    var host = byId('stockTree');
    if (notice) {
      notice.textContent = hasInstall
        ? 'DOOM 2016 gameresources mounted (' + state.stockItems.length + ' results)'
        : 'Offline stock reference catalog (' + state.stockItems.length + ' entries)';
    }
    if (!host) return;
    if (!state.stockItems.length) {
      host.innerHTML = '<div class="list-empty">No matching stock DOOM 2016 resources.</div>';
      return;
    }
    host.innerHTML = '';
    for (var i = 0; i < state.stockItems.length; i++) {
      var resPath = state.stockItems[i];
      var row = document.createElement('div');
      row.className = 'pf-item';
      row.innerHTML =
        '<span class="tree-icon"><svg class="ui-icon"><use href="#icon-hard-drive"></use></svg></span>' +
        '<span class="pf-label" title="' + escapeHtml(resPath) + '">' + escapeHtml(resPath) + '</span>';
      row.addEventListener('click', (function (rp) {
        return function () { post({ cmd: 'stockInspect', resourcePath: rp }); };
      })(resPath));
      host.appendChild(row);
    }
  }

  /* Comment-Preserving Code Editor (.code-editor + decl_language.js) & Typed CST Inspector */
  function syncEditorHighlightAndGutter() {
    var ta = byId('codeTextarea');
    var pre = byId('codeHighlight');
    var gut = byId('codeGutter');
    if (!ta || !pre || !gut) return;

    var val = ta.value || '';
    var lines = val.split('\n');
    var nums = [];
    for (var i = 1; i <= lines.length; i++) nums.push(i);
    gut.textContent = nums.join('\n');

    var digits = String(lines.length).length;
    var gw = Math.max(30, 14 + digits * 8);
    var wrap = byId('codeEditorWrap');
    if (wrap) wrap.style.setProperty('--ceGutterW', gw + 'px');

    if (declSvc && (state.openCategory === 'decl' || state.openCategory === 'json')) {
      var toks = declSvc.tokenize(val);
      for (var ti = 0; ti < toks.length; ti++) {
        var tk = toks[ti];
        var nx = toks[ti + 1];
        if (tk.type === 'ident') {
          if (tk.text === 'true' || tk.text === 'false' || tk.text === 'yes' || tk.text === 'no') {
            tk.isBool = true;
          } else if ((nx && (nx.text === '=' || nx.text === '{')) ||
                     (ti === 0 || toks[ti - 1].line < tk.line || toks[ti - 1].text === '{')) {
            tk.isKey = true;
          }
        } else if (tk.type === 'str' && nx && (nx.text === ':' || nx.text === '=' || nx.text === '{')) {
          tk.isKey = true;
        }
      }
      pre.innerHTML = declSvc.highlight(val, toks, []) + '\n';
    } else {
      pre.innerHTML = escapeHtml(val) + '\n';
    }
  }

  function setDirtyState(isDirty) {
    state.dirty = !!isDirty;
    var hint = byId('editorDirtyHint');
    var saveBtn = byId('btnSaveFile');
    if (hint) hint.textContent = state.dirty ? 'Unsaved changes' : '';
    if (saveBtn) saveBtn.disabled = !state.openEditable || !state.openRelPath;
  }

  function mountCstTypedInspector(fields) {
    var host = byId('cstInspectorHost');
    var pill = byId('cstFieldCountPill');
    if (pill) pill.textContent = (fields ? fields.length : 0) + ' keys';
    if (!host) return;

    if (state.typedInspectorInst && state.typedInspectorInst.destroy) {
      state.typedInspectorInst.destroy();
      state.typedInspectorInst = null;
    }
    host.innerHTML = '';

    if (!fields || !fields.length) {
      host.innerHTML = '<div class="ti-empty">Open a .decl or .json file to edit CST properties while preserving all comments, or type any dotted key above.</div>';
      return;
    }

    if (typeof SnapmapTypedInspector !== 'undefined' && SnapmapTypedInspector.mount) {
      var schemaFields = [];
      var valuesMap = {};
      for (var i = 0; i < fields.length; i++) {
        var f = fields[i];
        var t = (f.type === 'number') ? 'float' : (f.type === 'bool' ? 'bool' : 'string');
        var initVal = f.value;
        if (t === 'bool') initVal = (f.value === 'true' || f.value === 'yes' || f.value === '1');
        else if (t === 'float') initVal = parseFloat(f.value) || 0;
        schemaFields.push({
          key: f.key,
          label: f.key,
          type: t,
          group: f.key.indexOf('.') !== -1 ? 'Nested Blocks' : 'Top-Level Properties',
          defaultValue: initVal
        });
        valuesMap[f.key] = initVal;
      }

      state.typedInspectorInst = SnapmapTypedInspector.mount(host, {
        fields: schemaFields,
        values: valuesMap,
        defaults: valuesMap,
        showReset: false,
        onChange: function (key, newVal) {
          var serializedVal = String(newVal);
          if (typeof newVal === 'boolean') {
            /* Preserve yes/no style for SDK decl keys like toybox/collision */
            var orig = fields.find(function (x) { return x.key === key; });
            if (orig && (orig.value === 'yes' || orig.value === 'no')) {
              serializedVal = newVal ? 'yes' : 'no';
            } else {
              serializedVal = newVal ? 'true' : 'false';
            }
          }
          post({
            cmd: 'cstSetKey',
            relPath: state.openRelPath,
            keyPath: key,
            value: serializedVal
          });
        }
      });
    }
  }

  /* 5-Meter SnapMap HUD Budget Bar + 7-Layer Problems & 1-Click Quick-Fix Drawer */
  function updateBudgetMeter(name, pct) {
    var v = Math.max(0, Number(pct) || 0);
    var valEl = byId('valBudget' + name);
    var barEl = byId('barBudget' + name);
    var fillEl = byId('fillBudget' + name);
    if (valEl) valEl.textContent = v.toFixed(1) + '%';
    if (barEl) {
      barEl.className = 'pcl-bar' + (v >= 100.0 ? ' pcl-over' : (v >= 75.0 ? ' pcl-warn' : ''));
    }
    if (fillEl) fillEl.style.width = Math.min(100.0, v).toFixed(1) + '%';
  }

  function renderVerifyResult(res) {
    state.lastVerify = res;
    state.undoCount = typeof res.undoCount === 'number' ? res.undoCount : state.undoCount;
    var undoPill = byId('undoCountPill');
    if (undoPill) undoPill.textContent = state.undoCount + ' tx';

    /* Timing pill */
    var tPill = byId('verifyTimingPill');
    if (tPill) {
      tPill.className = 'st-pill ' + (res.passed ? 'ok' : 'danger');
      tPill.textContent = (res.passed ? 'PASS ' : 'FAIL ') +
        'Cold ' + Number(res.coldMs || 0).toFixed(1) + ' ms | Warm ' + Number(res.warmMs || 0).toFixed(1) + ' ms';
    }

    /* 5-Meter SnapMap Budget Strip */
    var b = res.budget || {};
    updateBudgetMeter('Network', b.networkPct);
    updateBudgetMeter('Objects', b.objectsPct);
    updateBudgetMeter('Memory', b.memoryPct);
    updateBudgetMeter('Demons', b.demonsPct);
    updateBudgetMeter('Decals', b.decalsPct);

    var gpuPill = byId('budgetGpuPill');
    if (gpuPill) {
      gpuPill.className = 'st-pill' + (b.exceedsGlShadow819 ? ' danger' : '');
      gpuPill.textContent = 'Models ' + (b.renderModels || 0) +
        ' | Lights ' + (b.dynamicLights || 0) +
        ' | Shadows ' + (b.shadowAtlasSlices || 0) + '/819';
    }

    /* 7-Layer status badges */
    var layers = res.layers || [];
    for (var i = 0; i < layers.length; i++) {
      var l = layers[i];
      var pill = document.querySelector('[data-layer-pill="' + l.layer + '"]');
      if (pill) {
        pill.className = 'st-pill ' + (l.errors > 0 ? 'danger' : (l.warnings > 0 ? 'warn' : 'ok'));
        pill.title = 'Layer ' + l.layer + ': ' + l.name + ' (' + l.errors + ' errors, ' + l.warnings + ' warnings)';
      }
    }

    /* Sim summary badge */
    var sim = res.sim || {};
    var simPill = byId('simSummaryPill');
    if (simPill) {
      simPill.className = 'st-pill ' + (sim.passed !== false ? 'ok' : 'danger');
      simPill.textContent = 'Co-op Sim: ' + (sim.ticksExecuted || 0) + ' ticks (' + Number(sim.elapsedMs || 0).toFixed(1) + ' ms)';
    }

    renderProblemsList();
  }

  function renderProblemsList() {
    var host = byId('problemsList');
    var res = state.lastVerify;
    if (!host || !res) return;

    var diags = res.diagnostics || [];
    var errCnt = 0, warnCnt = 0, fixCnt = 0;
    for (var i = 0; i < diags.length; i++) {
      if (diags[i].severity === 'error') errCnt++;
      else if (diags[i].severity === 'warning') warnCnt++;
      if (diags[i].hasFix) fixCnt++;
    }

    if (byId('cntProbAll')) byId('cntProbAll').textContent = '(' + diags.length + ')';
    if (byId('cntProbErr')) byId('cntProbErr').textContent = '(' + errCnt + ')';
    if (byId('cntProbWarn')) byId('cntProbWarn').textContent = '(' + warnCnt + ')';
    if (byId('cntProbFix')) byId('cntProbFix').textContent = '(' + fixCnt + ')';
    if (byId('btnFixAll')) byId('btnFixAll').disabled = (fixCnt === 0);

    var visible = diags.filter(function (d) {
      if (state.problemFilter === 'error') return d.severity === 'error';
      if (state.problemFilter === 'warning') return d.severity === 'warning';
      if (state.problemFilter === 'fixable') return !!d.hasFix;
      return true;
    });

    if (!visible.length) {
      host.innerHTML = '<div class="list-empty">' +
        (diags.length === 0
          ? 'All 7 offline idTech 6 layers and 2-peer Lua co-op checks passed with 0 diagnostics.'
          : 'No diagnostics match the active severity filter.') +
        '</div>';
      return;
    }

    host.innerHTML = '';
    for (var vi = 0; vi < visible.length; vi++) {
      var d = visible[vi];
      var row = document.createElement('div');
      row.className = 'df-prob-row';
      row.setAttribute('data-diag-code', d.code || '');

      var sevCls = d.severity === 'error' ? 'err' : (d.severity === 'warning' ? 'warn' : 'info');
      var sevIcon = d.severity === 'error' ? '#icon-triangle-alert' : '#icon-circle-info';
      var locText = (d.file ? d.file : '(workspace)') + (d.line > 0 ? ':' + d.line : '');

      var html =
        '<span class="df-prob-sev ' + sevCls + '"><svg class="ui-icon"><use href="' + sevIcon + '"></use></svg></span>' +
        '<span class="st-pill ' + (d.severity === 'error' ? 'danger' : 'warn') + '">L' + d.layer + '</span>' +
        '<span class="df-prob-code">' + escapeHtml(d.code) + '</span>' +
        '<span class="df-prob-msg" title="' + escapeHtml(d.message) + '">' + escapeHtml(d.message) + '</span>' +
        '<button type="button" class="st-link df-prob-loc" data-open-file="' + escapeHtml(d.file || '') + '" data-open-line="' + (d.line || 1) + '">' + escapeHtml(locText) + '</button>';

      if (d.hasFix) {
        html += '<button type="button" class="btn st-btn small primary btn-quick-fix" data-fix-idx="' + d.index + '" title="' +
                escapeHtml((d.fix && d.fix.summary) || 'Apply deterministic repair') + '">' +
                '<svg class="ui-icon"><use href="#icon-zap"></use></svg><span>1-Click Quick-Fix</span></button>';
      }

      row.innerHTML = html;
      host.appendChild(row);
    }
  }

  /* AI Proposal Review Banner */
  function renderProposals(list) {
    state.proposals = Array.isArray(list) ? list : [];
    var banner = byId('proposalBanner');
    var idleNote = byId('proposalIdleNote');
    if (idleNote) idleNote.textContent = 'AI Proposals: ' + state.proposals.length;
    if (!banner) return;

    if (!state.proposals.length) {
      banner.hidden = true;
      viewport.setSplitPreview(false);
      return;
    }

    var top = state.proposals[0];
    banner.hidden = false;
    if (byId('proposalCountPill')) byId('proposalCountPill').textContent = state.proposals.length + ' pending';
    if (byId('proposalMetaText')) {
      byId('proposalMetaText').textContent = '[' + (top.authorAgent || 'agent') + '] ' +
        (top.relPath || '') + ' -- ' + (top.rationale || '');
    }
    if (byId('proposalBeforePre')) byId('proposalBeforePre').textContent = top.beforeText || '(new file)';
    if (byId('proposalAfterPre')) byId('proposalAfterPre').textContent = top.afterText || top.diff || '';
  }

  /* Workbench Domain Tabs + Interactive timelineCanvas mount on FX & Timeline */
  function switchDomainWorkbench(domain) {
    state.activeDomain = domain || 'scene';
    var tabs = document.querySelectorAll('#domainTabstrip [data-domain]');
    for (var i = 0; i < tabs.length; i++) {
      var on = tabs[i].getAttribute('data-domain') === state.activeDomain;
      tabs[i].classList.toggle('active', on);
      tabs[i].setAttribute('aria-selected', on ? 'true' : 'false');
      tabs[i].setAttribute('tabindex', on ? '0' : '-1');
    }
    var meta = DOMAIN_META[state.activeDomain] || DOMAIN_META.scene;
    if (byId('wbDomainTitle')) byId('wbDomainTitle').textContent = meta.title;
    if (byId('wbDomainDesc')) byId('wbDomainDesc').textContent = meta.desc;

    var tlHost = byId('fxTimelineMount');
    if (tlHost) {
      var showTl = (state.activeDomain === 'fx');
      tlHost.hidden = !showTl;
      if (showTl && !state.tlView && typeof timelineCanvas !== 'undefined' && timelineCanvas.createView) {
        var sampleModel = timelineCanvas.prepare({
          root: { x: 20, y: 30 },
          tabs: [
            {
              label: 'fx_driver',
              events: [
                { ev: 'StartFX', time: '0', args: [] },
                { ev: 'SetRenderParm', time: '250', args: [] }
              ]
            }
          ]
        });
        timelineCanvas.autoLayout(sampleModel);
        state.tlView = timelineCanvas.createView({
          model: function () { return sampleModel; },
          title: function () { return 'FX Timeline'; },
          onChange: function () {}
        });
        state.tlView.mount({ tlCanvas: tlHost });
        state.tlView.load();
      }
      viewport.requestFrame();
    }

    var wbMount = byId('workbenchMount');
    if (wbMount) {
      var wbs = window.DfWorkbenches || {};
      var wbMod = wbs[state.activeDomain];
      if (state.activeDomain !== 'scene' && wbMod && typeof wbMod.mount === 'function') {
        wbMount.hidden = false;
        wbMod.mount(wbMount, {
          getModDir: function () { return state.modDir; },
          getOpenFile: function () { return state.openRelPath; },
          openFile: function (rel) { post({ cmd: 'openFile', relPath: rel }); },
          toast: toast,
          callWorkbench: function (wbId, action, paramsObj) {
            var reqId = wbId + '_' + Date.now() + '_' + Math.floor(Math.random() * 10000);
            post({
              cmd: 'workbenchAction',
              workbench: wbId,
              action: action,
              reqId: reqId,
              paramsJson: JSON.stringify(paramsObj || {})
            });
            return waitForKind('workbenchResult', 10000);
          },
          requestViewportRefresh: function () { viewport.requestFrame(); }
        });
      } else {
        wbMount.hidden = true;
      }
    }
  }

  /* Save current open file action */
  function saveOpenFile() {
    if (!state.openEditable || !state.openRelPath) return;
    var ta = byId('codeTextarea');
    if (!ta) return;
    post({
      cmd: 'saveFile',
      relPath: state.openRelPath,
      content: ta.value
    });
  }

  /* Automated End-to-End Headless UI Smoke Suite (opts->headless_smoke != 0) */
  async function runHeadlessSmokeSuite() {
    var receipt = {
      cmd: 'headlessSmokeDone',
      ok: false,
      theme: state.theme,
      modDir: state.modDir,
      sharedGlobals: {},
      domPanes: {},
      computedTokens: {},
      initialAudit: null,
      quickFix: null,
      postFixAudit: null,
      cstEditUndo: null,
      proposalFlow: null,
      viewportModes: [],
      modalsChecked: false,
      error: ''
    };

    try {
      /* 1. Verify shared snapmap-plus JS globals */
      receipt.sharedGlobals = {
        declSchema: typeof DECL_SCHEMA === 'object' && !!DECL_SCHEMA,
        snapmapDecl: typeof SnapmapDecl === 'object' && !!SnapmapDecl,
        typedInspector: typeof SnapmapTypedInspector === 'object' && !!SnapmapTypedInspector,
        timelineCanvas: typeof timelineCanvas === 'object' && !!timelineCanvas,
        pageKeys: typeof pageKeys === 'object' && !!pageKeys,
        publishingKey: typeof publishingKey === 'object' && !!publishingKey
      };
      for (var gk in receipt.sharedGlobals) {
        if (!receipt.sharedGlobals[gk]) {
          throw new Error('Missing shared Studio JS module: ' + gk);
        }
      }

      /* 2. Verify all required DOM panes exist with non-zero layout bounds */
      var requiredIds = [
        'topCommandBar', 'domainTabstrip', 'budgetStrip', 'leftSidebar',
        'viewportPanel', 'viewportCanvas', 'editorPanel', 'codeEditorWrap',
        'cstInspectorDrawer', 'problemsDrawer', 'ideStatusbar'
      ];
      for (var i = 0; i < requiredIds.length; i++) {
        var el = byId(requiredIds[i]);
        var rc = el ? el.getBoundingClientRect() : null;
        var valid = !!(el && rc && rc.width > 20 && rc.height > 16);
        receipt.domPanes[requiredIds[i]] = {
          present: !!el,
          width: rc ? Math.round(rc.width) : 0,
          height: rc ? Math.round(rc.height) : 0,
          valid: valid
        };
        if (!valid) {
          throw new Error('DOM pane missing or zero-sized: ' + requiredIds[i]);
        }
      }

      /* 3. Verify studio.css computed dark/light design tokens & button styling */
      var rootCs = getComputedStyle(document.documentElement);
      var verifyBtnCs = getComputedStyle(byId('btnVerify'));
      receipt.computedTokens = {
        htmlHasDarkClass: document.documentElement.classList.contains('dark'),
        bg: rootCs.getPropertyValue('--bg').trim(),
        chrome: rootCs.getPropertyValue('--chrome').trim(),
        panel: rootCs.getPropertyValue('--panel').trim(),
        panel2: rootCs.getPropertyValue('--panel2').trim(),
        border: rootCs.getPropertyValue('--border').trim(),
        text: rootCs.getPropertyValue('--text').trim(),
        accent: rootCs.getPropertyValue('--accent').trim(),
        danger: rootCs.getPropertyValue('--danger').trim(),
        ok: rootCs.getPropertyValue('--ok').trim(),
        accentStrongText: rootCs.getPropertyValue('--accentStrongText').trim(),
        primaryBtnColor: verifyBtnCs.color,
        primaryBtnBorder: verifyBtnCs.borderTopColor
      };

      if (state.theme === 'dark' && receipt.computedTokens.bg.toLowerCase() !== '#191a1d') {
        throw new Error('Dark theme --bg mismatch: got ' + receipt.computedTokens.bg);
      }
      if (state.theme === 'light' && receipt.computedTokens.bg.toLowerCase() !== '#eef0f3') {
        throw new Error('Light theme --bg mismatch: got ' + receipt.computedTokens.bg);
      }

      /* 4. Render initial 3D viewport frame & run 7-Layer Build-Check via UI button click */
      await viewport.setDebugMode(0);

      var verifyP = waitForKind('verifyResult', 12000);
      byId('btnVerify').click();
      var v1 = await verifyP;
      receipt.initialAudit = {
        passed: !!v1.passed,
        layersExecuted: v1.layersExecuted,
        errorCount: v1.errorCount,
        warningCount: v1.warningCount,
        coldMs: v1.coldMs,
        warmMs: v1.warmMs,
        budget: v1.budget
      };

      /* Capture full-window 1440x900 PNG screenshot if requested while UI shows populated mod,
       * 3D Lit PBR viewport, syntax-highlighted .decl + CST inspector, 5-meter budget bar, and Problems drawer! */
      if (state.hasScreenshotTarget) {
        await new Promise(function (r) { setTimeout(r, 80); });
        var shotP = waitForKind('screenshotCaptured', 8000);
        post({ cmd: 'captureScreenshot' });
        await shotP;
      }

      /* 5. Click 1-Click Quick-Fix in Problems drawer if fixable diagnostics exist */
      var fixBtns = document.querySelectorAll('#problemsList .btn-quick-fix');
      if (fixBtns.length > 0) {
        var fixDoneP = waitForKind('quickFixResult', 10000);
        if (fixBtns.length === 1) {
          fixBtns[0].click();
        } else {
          byId('btnFixAll').click();
        }
        var qf = await fixDoneP;
        receipt.quickFix = {
          clicked: true,
          fixesApplied: qf.fixesApplied,
          passedAfter: qf.passedAfter,
          warmMs: qf.warmMs
        };
        receipt.postFixAudit = {
          passed: !!(state.lastVerify && state.lastVerify.passed),
          errorCount: state.lastVerify ? state.lastVerify.errorCount : -1,
          warmMs: state.lastVerify ? state.lastVerify.warmMs : 0
        };
        if (!receipt.postFixAudit.passed || receipt.postFixAudit.errorCount !== 0) {
          throw new Error('Expected 0 errors after 1-Click Quick-Fix, got ' + receipt.postFixAudit.errorCount);
        }
      } else {
        receipt.quickFix = { clicked: false, fixesApplied: 0, passedAfter: v1.passed, warmMs: v1.warmMs };
        receipt.postFixAudit = receipt.initialAudit;
      }

      /* 6. CST comment-preserving property edit + Ctrl+Z Undo round-trip */
      var targetDecl = '';
      for (var fi = 0; fi < state.files.length; fi++) {
        if (/\.decl$/i.test(state.files[fi].path)) {
          targetDecl = state.files[fi].path;
          break;
        }
      }
      if (targetDecl) {
        if (state.openRelPath !== targetDecl) {
          var loadP = waitForKind('fileLoaded', 5000);
          post({ cmd: 'readFile', relPath: targetDecl });
          await loadP;
        }
        var originalText = byId('codeTextarea').value;
        var hadComment = originalText.indexOf('//') !== -1;

        var patchLoadP = waitForKind('fileLoaded', 5000);
        byId('cstKeyInput').value = 'name';
        byId('cstValInput').value = 'Doomforge Verified Asset';
        byId('btnApplyCstKey').click();
        var patchedMsg = await patchLoadP;
        var patchedText = patchedMsg.content || '';
        var commentKept = !hadComment || (patchedText.indexOf('//') !== -1);
        var valApplied = patchedText.indexOf('Doomforge Verified Asset') !== -1;

        var undoLoadP = waitForKind('fileLoaded', 5000);
        byId('btnUndo').click();
        var undoneMsg = await undoLoadP;
        var restoredExact = (undoneMsg.content === originalText);

        receipt.cstEditUndo = {
          file: targetDecl,
          valApplied: valApplied,
          commentsPreserved: commentKept,
          undoRestoredExact: restoredExact
        };
        if (!valApplied || !commentKept || !restoredExact) {
          throw new Error('CST edit + Undo round-trip failed on ' + targetDecl);
        }
      }

      /* 7. If any AI Proposal is staged in .studio/local/proposals/, verify banner + Accept + Undo */
      if (state.proposals.length > 0) {
        var bannerVisible = !byId('proposalBanner').hidden;
        byId('btnToggleProposalDiff').click();
        var diffVisible = !byId('proposalDiffPane').hidden;
        var propResP = waitForKind('proposalResolved', 5000);
        byId('btnAcceptProposal').click();
        var propRes = await propResP;
        receipt.proposalFlow = {
          bannerVisible: bannerVisible,
          diffVisible: diffVisible,
          acceptedOk: !!propRes.ok,
          remainingProposals: (propRes.proposals || []).length
        };
      } else {
        receipt.proposalFlow = { bannerVisible: false, testedEmptyState: true };
      }

      /* 8. Switch 3D Viewport debug pass modes (0 -> 1 -> 5 -> 0) and assert non-blank pixel rendering */
      var modesToTest = [0, 1, 5];
      for (var mi = 0; mi < modesToTest.length; mi++) {
        var stMode = await viewport.setDebugMode(modesToTest[mi]);
        receipt.viewportModes.push(stMode);
        if (!stMode.nonBlank) {
          throw new Error('Viewport rendered blank frame in debug mode ' + modesToTest[mi]);
        }
      }
      await viewport.setDebugMode(0);

      /* 9. Verify New Mod Wizard (7 templates) & Publish modal open/close cleanly */
      modals.openNewModModal();
      var tplCount = byId('nmTemplate') ? byId('nmTemplate').options.length : 0;
      modals.closeNewModModal();
      if (tplCount !== 7) {
        throw new Error('Expected 7 templates in New Mod Wizard, got ' + tplCount);
      }
      receipt.modalsChecked = true;

      receipt.ok = true;
    } catch (err) {
      receipt.ok = false;
      receipt.error = String(err && err.message ? err.message : err);
    }

    post(receipt);
  }

  /* Bridge Incoming Message Handler */
  var smokeStarted = false;

  function onHostMessage(msg) {
    if (!msg || typeof msg !== 'object') return;

    if (msg.kind === 'initState') {
      state.headlessSmoke = !!msg.headlessSmoke;
      state.hasScreenshotTarget = !!msg.hasScreenshotTarget;
      state.installedMods = msg.installedMods || [];
      applyThemeUi(msg.theme || 'dark', false);
      modals.setTemplates(msg.templates || []);

      if (byId('verText')) byId('verText').textContent = 'Doomforge ' + (msg.version || '');
      if (byId('doomInstallStatus')) {
        byId('doomInstallStatus').textContent = msg.hasDoomInstall
          ? 'DOOM 2016: Mounted (' + msg.doomRoot + ')'
          : 'DOOM 2016: Offline Schema Mode';
      }
      var llPill = byId('livelinkPill');
      if (llPill) {
        llPill.className = 'st-pill' + (msg.livelinkOnline ? ' ok' : '');
        llPill.textContent = msg.livelinkOnline ? 'DOOM: Online' : 'DOOM: Offline';
      }
      if (msg.publishingKey && modals.pubKey && modals.pubKey.noteKey) {
        modals.pubKey.noteKey(msg.publishingKey);
      }
      renderProjectSwitcher();
      viewport.requestFrame();
    }
    else if (msg.kind === 'projectOpened' || msg.kind === 'projectTreeUpdated') {
      state.modDir = msg.modDir || '';
      state.modName = msg.modName || '';
      state.modSalt = msg.modSalt || '';
      state.undoCount = msg.undoCount || 0;
      state.files = msg.files || [];
      renderProjectSwitcher();
      renderProjectTree();
      if (Array.isArray(msg.proposals)) renderProposals(msg.proposals);
      viewport.requestFrame();

      if (state.headlessSmoke && !smokeStarted && msg.kind === 'projectOpened') {
        smokeStarted = true;
        setTimeout(runHeadlessSmokeSuite, 80);
      }
    }
    else if (msg.kind === 'projectCreated') {
      if (msg.ok) {
        modals.closeNewModModal();
        toast('Created ' + msg.template + ' mod workspace.', 'ok');
      } else {
        var st = byId('nmStatus');
        if (st) { st.textContent = msg.error || 'Creation failed.'; st.className = 'st-modal-status err'; }
      }
    }
    else if (msg.kind === 'fileLoaded') {
      state.openRelPath = msg.relPath || '';
      state.openCategory = msg.category || 'text';
      state.openEditable = !!msg.editable;
      state.savedContent = msg.content || '';
      state.cstFields = msg.cstFields || [];

      if (byId('editorFilePath')) byId('editorFilePath').textContent = state.openRelPath || 'No File Selected';
      if (byId('editorCategoryPill')) byId('editorCategoryPill').textContent = state.openCategory;
      var ta = byId('codeTextarea');
      if (ta) {
        ta.value = state.savedContent;
        ta.readOnly = !state.openEditable;
      }
      setDirtyState(false);
      syncEditorHighlightAndGutter();
      mountCstTypedInspector(state.cstFields);
      renderProjectTree();
      viewport.setTargetAsset(state.openRelPath);
    }
    else if (msg.kind === 'fileSaved' || msg.kind === 'cstPatchResult') {
      state.undoCount = typeof msg.undoCount === 'number' ? msg.undoCount : state.undoCount;
      if (byId('undoCountPill')) byId('undoCountPill').textContent = state.undoCount + ' tx';
      if (msg.ok) {
        setDirtyState(false);
        if (!state.headlessSmoke) toast('Saved ' + (msg.relPath || ''), 'ok');
      } else if (msg.error) {
        toast(msg.error, 'err');
      }
    }
    else if (msg.kind === 'undoRedoResult') {
      state.undoCount = typeof msg.undoCount === 'number' ? msg.undoCount : state.undoCount;
      if (byId('undoCountPill')) byId('undoCountPill').textContent = state.undoCount + ' tx';
      if (!state.headlessSmoke) {
        toast(msg.ok ? ((msg.op === 'undo' ? 'Reverted ' : 'Redid ') + (msg.relPath || 'transaction')) : (msg.message || 'Nothing to ' + msg.op), msg.ok ? 'ok' : 'warn');
      }
    }
    else if (msg.kind === 'verifyResult') {
      renderVerifyResult(msg);
    }
    else if (msg.kind === 'quickFixResult') {
      if (!state.headlessSmoke && msg.ok) {
        toast('Applied ' + msg.fixesApplied + ' Quick-Fix(es) (warm check ' + Number(msg.warmMs || 0).toFixed(1) + ' ms).', 'ok');
      }
    }
    else if (msg.kind === 'stockSearchResult') {
      state.stockItems = msg.items || [];
      renderStockList(!!msg.hasDoomInstall);
    }
    else if (msg.kind === 'stockInspectResult') {
      state.openRelPath = '[stock] ' + (msg.resourcePath || '');
      state.openCategory = 'decl';
      state.openEditable = false;
      if (byId('editorFilePath')) byId('editorFilePath').textContent = state.openRelPath;
      if (byId('editorCategoryPill')) byId('editorCategoryPill').textContent = msg.container || 'stock';
      var sta = byId('codeTextarea');
      if (sta) {
        sta.value = (msg.sha256 ? '// Container: ' + msg.container + ' | SHA-256: ' + msg.sha256 + ' | Bytes: ' + msg.size + '\n' : '') + (msg.preview || '');
        sta.readOnly = true;
      }
      setDirtyState(false);
      syncEditorHighlightAndGutter();
      mountCstTypedInspector([]);
    }
    else if (msg.kind === 'renderSheetResult' || msg.kind === 'bakeIconResult') {
      toast(msg.message || (msg.ok ? 'Saved ' + msg.outPng : 'Operation unavailable'), msg.ok ? 'ok' : 'warn');
    }
    else if (msg.kind === 'workbenchResult' || msg.kind === 'importerResult') {
      if (msg.error && !state.headlessSmoke) toast(msg.error, 'err');
    }
    else if (msg.kind === 'livelinkStatus') {
      var pill = byId('livelinkPill');
      if (pill) {
        pill.className = 'st-pill' + (msg.online ? ' ok' : '');
        pill.textContent = msg.online ? 'DOOM: Online' : 'DOOM: Offline';
      }
    }
    else if (msg.kind === 'reloadLiveResult') {
      var rpill = byId('livelinkPill');
      if (rpill) {
        rpill.className = 'st-pill' + (msg.connected ? ' ok' : '');
        rpill.textContent = msg.connected ? 'DOOM: Online' : 'DOOM: Offline';
      }
      toast(msg.connected ? 'Sent hot-reload frame to live DOOM 2016.' : 'Live DOOM 2016 is offline (pipe not open).', msg.connected ? 'ok' : 'warn');
    }
    else if (msg.kind === 'proposalsUpdated') {
      renderProposals(msg.proposals || []);
    }
    else if (msg.kind === 'proposalResolved') {
      renderProposals(msg.proposals || []);
      if (!state.headlessSmoke && msg.ok) {
        toast(msg.accepted ? 'AI proposal accepted into Undo Journal.' : 'AI proposal rejected.', 'ok');
      }
    }
    else if (msg.kind === 'publishPreflightResult') {
      modals.onPublishPreflightResult(msg);
    }
    else if (msg.kind === 'modsResult' && msg.action === 'publishingKey') {
      if (modals.pubKey && modals.pubKey.onResult) modals.pubKey.onResult(msg);
    }
    else if (msg.kind === 'hostShortcut') {
      handleShortcutName(msg.key);
    }
    else if (msg.kind === 'toast') {
      toast(msg.message, msg.tone || 'info');
    }

    notifyWaiters(msg);
  }

  function handleShortcutName(name) {
    if (name === 'Ctrl+S') saveOpenFile();
    else if (name === 'Ctrl+Z') post({ cmd: 'undo' });
    else if (name === 'Ctrl+Y') post({ cmd: 'redo' });
    else if (name === 'Ctrl+B') post({ cmd: 'runVerify', checkCoop: true });
    else if (name === 'F5') post({ cmd: 'reloadLive' });
  }

  /* Wire UI Controls */
  function bindUi() {
    byId('projectSelect').addEventListener('change', function () {
      if (this.value) post({ cmd: 'openProject', modDir: this.value });
    });
    byId('btnNewMod').addEventListener('click', function () { modals.openNewModModal(); });
    byId('btnOpenFolder').addEventListener('click', function () {
      modals.openPathPrompt('Open Mod Workspace', 'Full path to Snapmap+ mod folder', 'C:\\path\\to\\mod', state.modDir, function (dir) {
        post({ cmd: 'openProject', modDir: dir });
      });
    });
    byId('btnNewFile').addEventListener('click', function () {
      modals.openPathPrompt('Create File in Mod', 'Relative Rule-46 path (e.g. entities/imp_custom.decl)', 'entities/new_asset.decl', 'entities/new_asset.decl', function (rel) {
        var starter = /\.lua$/i.test(rel) ? 'api = 1\n\nlocal M = {}\nreturn M\n' : '{\n    name "New Asset"\n}\n';
        post({ cmd: 'createFile', relPath: rel, content: starter });
      });
    });

    byId('btnUndo').addEventListener('click', function () { post({ cmd: 'undo' }); });
    byId('btnRedo').addEventListener('click', function () { post({ cmd: 'redo' }); });
    byId('btnVerify').addEventListener('click', function () { post({ cmd: 'runVerify', checkCoop: true }); });
    byId('btnRenderSheet').addEventListener('click', function () { post({ cmd: 'renderSheet', targetName: state.openRelPath, debugMode: viewport.getStats().debugMode }); });
    byId('btnBakeIcon').addEventListener('click', function () { post({ cmd: 'bakeIcon', targetName: state.openRelPath }); });
    byId('btnReloadLive').addEventListener('click', function () { post({ cmd: 'reloadLive' }); });
    byId('btnPublish').addEventListener('click', function () { modals.openPublishModal(); });
    byId('btnThemeToggle').addEventListener('click', function () {
      applyThemeUi(state.theme === 'dark' ? 'light' : 'dark', true);
    });

    /* Workbench domain switcher */
    byId('domainTabstrip').addEventListener('click', function (e) {
      var tab = e.target && e.target.closest ? e.target.closest('[data-domain]') : null;
      if (tab) switchDomainWorkbench(tab.getAttribute('data-domain'));
    });

    /* Left sidebar Project vs Stock 2016 tabs + search */
    function setLeftTab(which) {
      state.leftTab = which;
      byId('tabLeftProject').classList.toggle('active', which === 'project');
      byId('tabLeftStock').classList.toggle('active', which === 'stock');
      byId('projectTreePane').hidden = (which !== 'project');
      byId('stockBrowserPane').hidden = (which !== 'stock');
      if (which === 'stock' && state.stockItems.length === 0) {
        post({ cmd: 'stockSearch', query: state.searchFilter, limit: 150 });
      }
    }
    byId('tabLeftProject').addEventListener('click', function () { setLeftTab('project'); });
    byId('tabLeftStock').addEventListener('click', function () { setLeftTab('stock'); });

    byId('leftSearchInput').addEventListener('input', function () {
      state.searchFilter = (this.value || '').trim();
      if (state.leftTab === 'project') {
        renderProjectTree();
      } else {
        post({ cmd: 'stockSearch', query: state.searchFilter, limit: 150 });
      }
    });

    /* Code editor input, scroll sync & cursor line/col */
    var ta = byId('codeTextarea');
    var pre = byId('codeHighlight');
    var gut = byId('codeGutter');
    ta.addEventListener('input', function () {
      setDirtyState(ta.value !== state.savedContent);
      syncEditorHighlightAndGutter();
    });
    ta.addEventListener('scroll', function () {
      pre.scrollTop = ta.scrollTop;
      pre.scrollLeft = ta.scrollLeft;
      gut.parentNode.scrollTop = ta.scrollTop;
    });
    function syncCursorReadout() {
      var pos = ta.selectionStart || 0;
      var head = ta.value.slice(0, pos);
      var lines = head.split('\n');
      var ln = lines.length;
      var col = lines[lines.length - 1].length + 1;
      if (byId('cursorLineCol')) byId('cursorLineCol').textContent = 'Ln ' + ln + ', Col ' + col;
    }
    ta.addEventListener('keyup', syncCursorReadout);
    ta.addEventListener('click', syncCursorReadout);

    byId('btnSaveFile').addEventListener('click', saveOpenFile);

    /* Direct CST dotted key-path setter */
    byId('btnApplyCstKey').addEventListener('click', function () {
      var k = (byId('cstKeyInput').value || '').trim();
      var v = byId('cstValInput').value || '';
      if (!k || !state.openRelPath) return;
      post({ cmd: 'cstSetKey', relPath: state.openRelPath, keyPath: k, value: v });
    });

    /* Problems drawer filters, click-to-open line, and 1-Click Quick-Fix buttons */
    byId('problemFilterGroup').addEventListener('click', function (e) {
      var btn = e.target && e.target.closest ? e.target.closest('[data-sev-filter]') : null;
      if (!btn) return;
      state.problemFilter = btn.getAttribute('data-sev-filter');
      var all = document.querySelectorAll('#problemFilterGroup [data-sev-filter]');
      for (var i = 0; i < all.length; i++) all[i].classList.toggle('active', all[i] === btn);
      renderProblemsList();
    });

    byId('btnFixAll').addEventListener('click', function () {
      post({ cmd: 'applyQuickFix', fixAll: true });
    });

    byId('problemsList').addEventListener('click', function (e) {
      var fixBtn = e.target && e.target.closest ? e.target.closest('.btn-quick-fix') : null;
      if (fixBtn) {
        var idx = parseInt(fixBtn.getAttribute('data-fix-idx'), 10);
        post({ cmd: 'applyQuickFix', diagIndex: idx, fixAll: false });
        return;
      }
      var locBtn = e.target && e.target.closest ? e.target.closest('[data-open-file]') : null;
      if (locBtn) {
        var f = locBtn.getAttribute('data-open-file');
        var ln = parseInt(locBtn.getAttribute('data-open-line') || '1', 10);
        if (f) {
          waitForKind('fileLoaded', 3000).then(function () {
            var lines = ta.value.split('\n');
            var off = 0;
            for (var i = 0; i < Math.min(ln - 1, lines.length); i++) off += lines[i].length + 1;
            ta.focus();
            ta.setSelectionRange(off, off + (lines[ln - 1] ? lines[ln - 1].length : 0));
            syncCursorReadout();
          }).catch(function () {});
          post({ cmd: 'readFile', relPath: f });
        }
      }
    });

    /* AI Proposal Review controls */
    byId('btnToggleProposalDiff').addEventListener('click', function () {
      var dp = byId('proposalDiffPane');
      dp.hidden = !dp.hidden;
      viewport.setSplitPreview(!dp.hidden);
    });
    byId('btnAcceptProposal').addEventListener('click', function () {
      if (state.proposals.length > 0) {
        post({ cmd: 'resolveProposal', proposalId: state.proposals[0].proposalId, accept: true });
      }
    });
    byId('btnRejectProposal').addEventListener('click', function () {
      if (state.proposals.length > 0) {
        post({ cmd: 'resolveProposal', proposalId: state.proposals[0].proposalId, accept: false });
      }
    });

    /* Global IDE Keyboard Shortcuts (Ctrl+S, Ctrl+Z, Ctrl+Y, Ctrl+B, F5) */
    document.addEventListener('keydown', function (e) {
      var ctrl = e.ctrlKey || e.metaKey;
      var inDialog = modals.dialogs && modals.dialogs.count() > 0;
      if (inDialog) return;

      if (ctrl && !e.altKey && (e.key === 's' || e.key === 'S')) {
        e.preventDefault();
        saveOpenFile();
      } else if (ctrl && !e.altKey && (e.key === 'b' || e.key === 'B')) {
        e.preventDefault();
        post({ cmd: 'runVerify', checkCoop: true });
      } else if (!ctrl && !e.altKey && e.key === 'F5') {
        e.preventDefault();
        post({ cmd: 'reloadLive' });
      } else if (ctrl && !e.altKey && (e.key === 'z' || e.key === 'Z') && !e.shiftKey) {
        if (typeof pageKeys !== 'undefined' && pageKeys.belongsToControl(e.target)) return;
        e.preventDefault();
        post({ cmd: 'undo' });
      } else if (ctrl && !e.altKey && ((e.key === 'y' || e.key === 'Y') || ((e.key === 'z' || e.key === 'Z') && e.shiftKey))) {
        if (typeof pageKeys !== 'undefined' && pageKeys.belongsToControl(e.target)) return;
        e.preventDefault();
        post({ cmd: 'redo' });
      }
    });

    document.addEventListener('contextmenu', function (e) { e.preventDefault(); });
  }

  bindUi();

  window.addEventListener('error', function (ev) {
    if (state.headlessSmoke) {
      post({ cmd: 'headlessSmokeDone', ok: false, error: 'JS Error: ' + (ev.message || 'unknown') + ' at ' + (ev.filename || '') + ':' + (ev.lineno || 0) });
    }
  });
  window.addEventListener('unhandledrejection', function (ev) {
    if (state.headlessSmoke) {
      post({ cmd: 'headlessSmokeDone', ok: false, error: 'Unhandled Promise Rejection: ' + String(ev.reason || '') });
    }
  });

  if (window.chrome && window.chrome.webview) {
    window.chrome.webview.addEventListener('message', function (e) {
      onHostMessage(e.data);
    });
  }

  post({ cmd: 'appReady' });
})();
